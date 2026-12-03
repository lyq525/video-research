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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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

    @property
    def size(self) -> int:
        return len(self.video_ids)

    @property
    def dim(self) -> int:
        return int(self.video_vecs.shape[1]) if self.video_vecs.ndim == 2 else 0

    @classmethod
    def empty(cls, concept_ids: list[str]) -> "IndexBundle":
        return cls(
            video_ids=[],
            video_vecs=np.zeros((0, max(1, len(concept_ids))), dtype=np.float32),
            frame_vecs=np.zeros((0, 0, max(1, len(concept_ids))), dtype=np.float32),
            frame_times=np.zeros((0, 0), dtype=np.float32),
            concept_ids=list(concept_ids),
            text_vecs=np.zeros((0, max(1, len(concept_ids))), dtype=np.float32),
        )


class IndexStore:
    def __init__(self, index_dir: Path, bundle_path: Path, meta_path: Path, backups_dir: Path) -> None:
        self.index_dir = Path(index_dir)
        self.bundle_path = Path(bundle_path)
        self.meta_path = Path(meta_path)
        self.backups_dir = Path(backups_dir)
        self._lock = threading.Lock()
        self.index_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)

    def save(self, bundle: IndexBundle, *, keep_backups: int = 3) -> str:
        with self._lock:
            version = f"{int(time.time())}-{bundle.size}"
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

            if self.bundle_path.exists():
                backup = self.backups_dir / f"index-{version}.npz"
                try:
                    shutil.copy2(self.bundle_path, backup)
                except OSError:
                    pass
                self._prune_backups(keep_backups)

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
            return version

    def load(self) -> tuple[IndexBundle | None, str]:
        """返回 (bundle, reason)。reason 用于健康检查说明加载失败原因。"""
        if not self.bundle_path.exists() or not self.meta_path.exists():
            return None, "index_missing"
        try:
            meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None, "meta_corrupt"
        expected = meta.get("sha256", "")
        if expected and _sha256(self.bundle_path) != expected:
            return None, "checksum_mismatch"
        try:
            with np.load(self.bundle_path, allow_pickle=False) as data:
                bundle = IndexBundle(
                    video_ids=[str(item) for item in data["video_ids"].tolist()],
                    video_vecs=np.asarray(data["video_vecs"], dtype=np.float32),
                    frame_vecs=np.asarray(data["frame_vecs"], dtype=np.float32),
                    frame_times=np.asarray(data["frame_times"], dtype=np.float32),
                    text_vecs=(
                        np.asarray(data["text_vecs"], dtype=np.float32)
                        if "text_vecs" in data
                        else np.zeros(
                            (len(data["video_ids"]), len(meta.get("concept_ids", []))), dtype=np.float32
                        )
                    ),
                    concept_ids=list(meta.get("concept_ids", [])),
                    model_version=meta.get("model_version", ""),
                    version=meta.get("version", ""),
                    built_at=meta.get("built_at", ""),
                    meta=dict(meta.get("meta", {})),
                )
        except (OSError, ValueError, KeyError) as exc:
            return None, f"load_error:{type(exc).__name__}"
        if bundle.video_vecs.shape[0] != len(bundle.video_ids):
            return None, "shape_mismatch"
        if bundle.text_vecs is not None and bundle.text_vecs.shape[0] != len(bundle.video_ids):
            return None, "text_shape_mismatch"
        return bundle, "ok"

    def _prune_backups(self, keep: int) -> None:
        backups = sorted(self.backups_dir.glob("index-*.npz"), key=lambda p: p.stat().st_mtime)
        for path in backups[: max(0, len(backups) - keep)]:
            try:
                path.unlink()
            except OSError:
                pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()