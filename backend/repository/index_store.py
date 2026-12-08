"""向量索引的持久化（原子写入 + 校验和 + 版本 + 备份）。

可用性战术：
- 原子替换（写临时文件后 os.replace），避免半写坏索引；
- SHA-256 校验，损坏时拒绝加载并触发重建；
- 保留最近 3 个备份，支持快速回滚。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from .faiss_store import FaissStore

import numpy as np


@dataclass
class IndexBundle:
    video_ids: list[str]
    video_vecs: np.ndarray            # (N, C) float32
    frame_vecs: np.ndarray            # (N, T, C) float32
    frame_times: np.ndarray           # (N, T) float32
    concept_ids: list[str]
    text_vecs: np.ndarray | None = None  # (N, C) 标题/元数据信号，旧索引可为 None
    model_version: str = ""
    version: str = ""
    built_at: str = ""
    meta: dict[str, Any] = field(default_factory=dict)
    faiss_index: Any = field(default=None, repr=False, compare=False)

    @property
    def size(self) -> int:
        return len(self.video_ids)

    @property
    def dim(self) -> int:
        return int(self.video_vecs.shape[1]) if self.video_vecs.ndim == 2 else 0

    def validate(self) -> None:
        """Reject inconsistent mappings before saving or exposing a snapshot."""
        n, d = self.size, self.dim
        if any(not isinstance(vid, str) or not vid for vid in self.video_ids):
            raise ValueError("invalid_video_id")
        if len(set(self.video_ids)) != n:
            raise ValueError("duplicate_video_id")
        if d == 0 or self.video_vecs.shape != (n, d):
            raise ValueError("shape_mismatch")
        if self.concept_ids and (len(self.concept_ids) != d or len(set(self.concept_ids)) != d):
            raise ValueError("concept_mapping_mismatch")
        if self.frame_vecs.ndim != 3 or self.frame_vecs.shape[::2] != (n, d):
            raise ValueError("frame_shape_mismatch")
        if self.frame_times.shape != self.frame_vecs.shape[:2]:
            raise ValueError("time_shape_mismatch")
        if self.text_vecs is not None and self.text_vecs.shape != (n, d):
            raise ValueError("text_shape_mismatch")
        for array in (self.video_vecs, self.frame_vecs, self.frame_times, self.text_vecs):
            if array is not None and not np.isfinite(array).all():
                raise ValueError("nonfinite_vectors")

    @classmethod
    def empty(cls, concept_ids: list[str], dim: int | None = None) -> "IndexBundle":
        dimension = dim or max(1, len(concept_ids))
        return cls(
            video_ids=[],
            video_vecs=np.zeros((0, dimension), dtype=np.float32),
            frame_vecs=np.zeros((0, 0, dimension), dtype=np.float32),
            frame_times=np.zeros((0, 0), dtype=np.float32),
            concept_ids=list(concept_ids),
            text_vecs=np.zeros((0, dimension), dtype=np.float32),
        )


class IndexStore:
    def __init__(self, index_dir: Path, bundle_path: Path, meta_path: Path, backups_dir: Path) -> None:
        self.index_dir = Path(index_dir)
        self.bundle_path = Path(bundle_path)
        self.meta_path = Path(meta_path)
        self.backups_dir = Path(backups_dir)
        self._lock = threading.RLock()
        self.faiss_store = FaissStore(self.index_dir / "faiss")
        self.faiss_status = "not_loaded"
        self.index_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)

    def save(self, bundle: IndexBundle, *, keep_backups: int = 3) -> str:
        bundle.validate()
        with self._lock:
            # Same-size rebuilds within one second must invalidate query caches.
            version = f"{time.time_ns()}-{uuid.uuid4().hex[:8]}-{bundle.size}"
            # 注意：np.savez 会给不带 .npz 后缀的路径追加后缀，因此临时名必须以 .npz 结尾
            tmp = self.bundle_path.with_name(f"index.tmp-{os.getpid()}.npz")
            np.savez(
                tmp,
                video_ids=np.asarray(bundle.video_ids, dtype=str),
                video_vecs=bundle.video_vecs.astype(np.float32),
                frame_vecs=bundle.frame_vecs.astype(np.float32),
                frame_times=bundle.frame_times.astype(np.float32),
                text_vecs=(
                    bundle.text_vecs.astype(np.float32)
                    if bundle.text_vecs is not None
                    else np.zeros((bundle.size, max(1, bundle.dim)), dtype=np.float32)
                ),
            )
            digest = _sha256(tmp)
            os.replace(tmp, self.bundle_path)

            payload = {
                "version": version,
                "sha256": digest,
                "count": bundle.size,
                "dim": bundle.dim,
                "concept_ids": bundle.concept_ids,
                "model_version": bundle.model_version,
                "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "meta": bundle.meta,
            }
            tmp_meta = self.meta_path.with_suffix(f".tmp-{os.getpid()}")
            tmp_meta.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp_meta, self.meta_path)
            bundle.version = version
            bundle.built_at = payload["built_at"]
            # Retain matching vectors, ID mapping, metadata and checksum.
            # Interrupted live replacement is detected; recovery is explicit.
            try:
                shutil.copy2(self.bundle_path, self.backups_dir / f"index-{version}.npz")
                shutil.copy2(self.meta_path, self.backups_dir / f"index-{version}.json")
                self._prune_backups(keep_backups)
            except OSError:
                pass
            try:
                bundle.faiss_index, self.faiss_status = self.faiss_store.publish(bundle)
            except (OSError, ValueError, RuntimeError):
                # Auxiliary index export cannot invalidate a valid NPZ snapshot.
                bundle.faiss_index, self.faiss_status = None, "export_failed"
            return version

    def load(self) -> tuple[IndexBundle | None, str]:
        # Readers in this process never observe the two-file save half-way.
        with self._lock:
            return self._load_locked()

    def _load_locked(self, bundle_path=None, meta_path=None) -> tuple[IndexBundle | None, str]:
        """返回 (bundle, reason)。reason 用于健康检查说明加载失败原因。"""
        bundle_path = bundle_path or self.bundle_path
        meta_path = meta_path or self.meta_path
        if not bundle_path.exists() or not meta_path.exists():
            return None, "index_missing"
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(meta, dict):
                return None, "meta_corrupt"
        except (OSError, json.JSONDecodeError):
            return None, "meta_corrupt"
        expected = meta.get("sha256", "")
        if not isinstance(expected, str) or len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
            return None, "meta_corrupt"
        try:
            if expected and _sha256(bundle_path) != expected:
                return None, "checksum_mismatch"
            with np.load(bundle_path, allow_pickle=False) as data:
                bundle = IndexBundle(
                    video_ids=[str(item) for item in data["video_ids"].tolist()],
                    video_vecs=np.asarray(data["video_vecs"], dtype=np.float32),
                    frame_vecs=np.asarray(data["frame_vecs"], dtype=np.float32),
                    frame_times=np.asarray(data["frame_times"], dtype=np.float32),
                    text_vecs=(
                        np.asarray(data["text_vecs"], dtype=np.float32)
                        if "text_vecs" in data
                        else np.zeros(
                            data["video_vecs"].shape, dtype=np.float32
                        )
                    ),
                    concept_ids=list(meta.get("concept_ids", [])),
                    model_version=meta.get("model_version", ""),
                    version=meta.get("version", ""),
                    built_at=meta.get("built_at", ""),
                    meta=dict(meta.get("meta", {})),
                )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return None, f"load_error:{type(exc).__name__}"
        try:
            bundle.validate()
        except ValueError as exc:
            return None, str(exc)
        if meta.get("count", bundle.size) != bundle.size or meta.get("dim", bundle.dim) != bundle.dim:
            return None, "meta_shape_mismatch"
        bundle.faiss_index, self.faiss_status = self.faiss_store.load(bundle)
        return bundle, "ok"

    def restore(self, version: str) -> str:
        """Explicit, checked restore; publish a fresh cache version."""
        if not version or any(c not in "0123456789abcdefghijklmnopqrstuvwxyz-" for c in version):
            raise ValueError("invalid_backup_version")
        with self._lock:
            bundle, reason = self._load_locked(
                self.backups_dir / f"index-{version}.npz",
                self.backups_dir / f"index-{version}.json",
            )
            if bundle is None:
                raise ValueError(f"backup_unusable:{reason}")
            return self.save(bundle)

    def _prune_backups(self, keep: int) -> None:
        backups = sorted(self.backups_dir.glob("index-*.npz"), key=lambda p: p.stat().st_mtime)
        for path in backups[: max(0, len(backups) - keep)]:
            try:
                path.unlink()
                path.with_suffix(".json").unlink(missing_ok=True)
            except OSError:
                pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
