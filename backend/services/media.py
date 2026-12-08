"""媒体安全入库与抽帧。

防护性设计：
- 扩展名白名单 + 文件头魔数校验（不信任 Content-Type）；
- 边读边写并强制大小上限，防止磁盘被写满；
- 文件名清洗，物理路径由服务端生成（彻底消除路径穿越）；
- 校验失败的文件进入隔离区，不进入正式库；
- SHA-256 内容寻址，天然去重。
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Callable

import cv2
import numpy as np

from ..config import Settings
from ..core.errors import UnsafeMediaError, ValidationError
from ..encoder.visual import VisualFeatureExtractor

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
_CHUNK = 1024 * 1024


@dataclass
class StoredUpload:
    video_id: str
    temp_path: Path
    final_path: Path
    original_name: str
    title: str
    sha256: str
    size_bytes: int
    duration_s: float
    width: int
    height: int
    fps: float


@dataclass
class ExtractedFeatures:
    features: np.ndarray
    times: np.ndarray
    meta: dict
    thumbs: list[bytes]
    frames: list[np.ndarray] = field(default_factory=list)


class MediaService:
    def __init__(self, settings: Settings, extractor: VisualFeatureExtractor) -> None:
        self.settings = settings
        self.extractor = extractor
        (settings.data_dir / "tmp").mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ 上传入库
    async def store_upload(self, upload_file, *, declared_size: int | None = None) -> StoredUpload:
        """流式落盘 → 校验 → 探测 → 生成正式文件名。

        注意：调用方负责关闭 UploadFile。
        """
        original_name = self._sanitize_name(upload_file.filename or "video.mp4")
        suffix = Path(original_name).suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise UnsafeMediaError(
                f"不支持的文件类型 {suffix or '(无扩展名)'}",
                hint=f"允许的类型: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
            )
        limit = self.settings.max_upload_mb * 1024 * 1024
        if declared_size is not None and declared_size > limit:
            raise ValidationError(f"文件超过 {self.settings.max_upload_mb}MB 上限")

        video_id = f"vid_{uuid.uuid4().hex[:12]}"
        temp_path = self.settings.data_dir / "tmp" / f"{video_id}{suffix}"
        digest = hashlib.sha256()
        size = 0
        head = b""
        try:
            with temp_path.open("wb") as handle:
                while True:
                    chunk = await upload_file.read(_CHUNK)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > limit:
                        raise ValidationError(f"文件超过 {self.settings.max_upload_mb}MB 上限")
                    if len(head) < 16:
                        head += chunk[: 16 - len(head)]
                    digest.update(chunk)
                    handle.write(chunk)
            if size == 0:
                raise ValidationError("上传文件为空")
            if not _looks_like_video(head):
                raise UnsafeMediaError(
                    "文件内容不是受支持的视频容器",
                    hint="仅接受 MP4/MOV/MKV/WEBM/AVI 容器",
                )
            probe = self._probe(temp_path)
            if probe["duration_s"] > self.settings.max_duration_s:
                raise ValidationError(
                    f"视频时长 {probe['duration_s']:.1f}s 超过上限 {self.settings.max_duration_s}s"
                )
            if probe["duration_s"] < self.settings.min_duration_s:
                raise ValidationError("视频过短，无法建立有效索引")
            final_path = self.settings.videos_dir / f"{video_id}{suffix}"
            shutil.move(str(temp_path), str(final_path))
        except Exception:
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)
            raise

        return StoredUpload(
            video_id=video_id,
            temp_path=temp_path,
            final_path=final_path,
            original_name=original_name,
            title=self._title_from_name(original_name),
            sha256=digest.hexdigest(),
            size_bytes=size,
            duration_s=probe["duration_s"],
            width=probe["width"],
            height=probe["height"],
            fps=probe["fps"],
        )

    def quarantine(self, path: Path, reason: str) -> Path | None:
        """把问题文件移入隔离区，保留证据但不再参与检索。"""
        try:
            if not path.exists():
                return None
            target = self.settings.quarantine_dir / f"{path.stem}-{uuid.uuid4().hex[:6]}{path.suffix}"
            shutil.move(str(path), str(target))
            (self.settings.quarantine_dir / f"{target.stem}.reason.txt").write_text(reason, encoding="utf-8")
            return target
        except OSError:
            return None

    # ------------------------------------------------------------ 特征提取
    def extract(
        self,
        path: Path,
        *,
        n_frames: int | None = None,
        on_progress: Callable[[float], None] | None = None,
    ) -> ExtractedFeatures:
        n = n_frames or self.settings.frames_per_video
        features, times, meta, frames = self.extractor.extract_video(
            str(path),
            n,
            collect_frames=True,
            on_progress=on_progress,
        )
        thumbs: list[bytes] = []
        if frames:
            picks = _evenly_spaced(len(frames), self.settings.thumbnail_count)
            for index in picks:
                ok, buffer = cv2.imencode(".jpg", frames[index], [cv2.IMWRITE_JPEG_QUALITY, 82])
                if ok:
                    thumbs.append(buffer.tobytes())
        return ExtractedFeatures(
            features=features.astype(np.float32), times=times, meta=meta, thumbs=thumbs, frames=frames
        )

    def save_thumbnails(self, video_id: str, thumbs: list[bytes]) -> int:
        for index, data in enumerate(thumbs):
            (self.settings.thumbs_dir / f"{video_id}_{index}.jpg").write_bytes(data)
        return len(thumbs)

    def save_features(self, video_id: str, extracted: ExtractedFeatures) -> Path:
        path = self.settings.features_dir / f"{video_id}.npz"
        tmp = path.with_suffix(".tmp.npz")
        extra = {}
        if self.settings.encoder_backend == "openclip":
            from .reranker import normalize_vectors
            extra["video"] = normalize_vectors(normalize_vectors(extracted.features).mean(axis=0))
        np.savez(
            tmp,
            frames=extracted.features,
            encoder_version=np.asarray([extracted.meta.get("encoder_version", "")]),
            times=extracted.times,
            meta=np.asarray([_json_dumps(extracted.meta)], dtype=str),
            **extra,
        )
        os.replace(tmp, path)
        return path

    def load_features(self, video_id: str) -> ExtractedFeatures | None:
        path = self.settings.features_dir / f"{video_id}.npz"
        if not path.exists():
            return None
        try:
            with np.load(path, allow_pickle=False) as data:
                return ExtractedFeatures(
                    features=np.asarray(data["frames"], dtype=np.float32),
                    times=np.asarray(data["times"], dtype=np.float32),
                    meta={},
                    thumbs=[],
                    frames=[],
                )
        except (OSError, ValueError, KeyError):
            return None

    def remove_artifacts(self, video_id: str) -> None:
        for path in self.settings.features_dir.glob(f"{video_id}.npz"):
            path.unlink(missing_ok=True)
        for path in self.settings.thumbs_dir.glob(f"{video_id}_*.jpg"):
            path.unlink(missing_ok=True)
        (self.settings.text_dir / f"{video_id}.json").unlink(missing_ok=True)

    # ------------------------------------------------------------ 内部工具
    def _probe(self, path: Path) -> dict:
        cap = cv2.VideoCapture(str(path))
        if not cap.isOpened():
            cap.release()
            raise UnsafeMediaError("无法解析视频文件", hint="文件可能损坏或编码不受支持")
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            count = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            if width <= 0 or height <= 0 or fps <= 0 or count <= 0:
                raise UnsafeMediaError("视频元数据无效", hint="无法读取分辨率、帧率或帧数")
            ok, frame = cap.read()
            if not ok or frame is None:
                raise UnsafeMediaError("视频无法解码首帧", hint="文件可能被截断")
            duration = count / fps
        finally:
            cap.release()
        return {"duration_s": duration, "width": width, "height": height, "fps": fps}

    @staticmethod
    def _sanitize_name(name: str) -> str:
        base = Path(name.replace("\\", "/")).name
        base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip()
        base = re.sub(r"\s+", " ", base)
        return base[:120] or "video.mp4"

    @staticmethod
    def _title_from_name(name: str) -> str:
        stem = Path(name).stem
        title = re.sub(r"[_\-]+", " ", stem).strip()
        return (title or "未命名视频")[:80]


def _looks_like_video(head: bytes) -> bool:
    if len(head) < 12:
        return False
    if head[4:8] == b"ftyp":
        return True
    if head[:4] == b"\x1aE\xdf\xa3":
        return True
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return True
    return False


def _evenly_spaced(total: int, count: int) -> list[int]:
    if total <= 0 or count <= 0:
        return []
    count = min(count, total)
    return sorted({int(round(i * (total - 1) / max(1, count - 1))) for i in range(count)})


def _json_dumps(value: dict) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)
