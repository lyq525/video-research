"""索引构建与增量维护。

性能/能源效率：
- 特征在入库时一次性计算并持久化；重建索引只做轻量矩阵映射；
- 索引常驻内存，检索零磁盘 I/O；
- 以"原子替换 + 版本号"的方式整体重建，保证读写一致性（小规模场景比增量补丁更简单可靠）。
"""

from __future__ import annotations

import logging
from dataclasses import replace
import threading
from typing import Callable

import numpy as np

from ..config import Settings
from ..core.errors import ValidationError
from ..core.metrics import metrics
from ..domain.models import ConceptScore, Job, VideoStatus
from ..encoder.text import Lexicon
from ..repository.index_store import IndexBundle, IndexStore
from ..repository.videos import VideoRepository
from .events import EventBus
from .jobs import JobCancelled
from .media import MediaService
from .metadata import encode_title
from .model_provider import ModelProvider

logger = logging.getLogger(__name__)


class IndexService:
    def __init__(
        self,
        settings: Settings,
        store: IndexStore,
        videos: VideoRepository,
        provider: ModelProvider,
        lexicon: Lexicon,
    ) -> None:
        self.settings = settings
        self.store = store
        self.videos = videos
        self.provider = provider
        self.lexicon = lexicon
        self._bundle: IndexBundle | None = None
        self._lock = threading.Lock()
        self.last_build_ms = 0.0
        self.last_error = ""

    def _empty(self, concepts=None):
        ids = ([] if self.settings.encoder_backend == "openclip" else self.lexicon.concept_ids) if concepts is None else concepts
        return IndexBundle.empty(ids, self.settings.embedding_dim if not ids else len(ids))

    # ------------------------------------------------------------------ 读取
    def get_bundle(self) -> IndexBundle | None:
        return self._bundle

    def ensure_loaded(self) -> IndexBundle | None:
        if self._bundle is not None:
            return self._bundle
        with self._lock:
            if self._bundle is not None:
                return self._bundle
            bundle, reason = self.store.load()
            if bundle is not None:
                self._bundle = bundle
                metrics.gauge("index_videos", bundle.size)
                logger.info("index loaded", extra={"event": "index_loaded"})
                return bundle
            logger.warning("index not loaded: %s", reason)
            if self.videos.ready_ids():
                self._rebuild_locked()
            else:
                self._bundle = self._empty()
            return self._bundle

    # ------------------------------------------------------------------ 重建
    def rebuild(self, reason: str = "manual") -> IndexBundle:
        with self._lock:
            return self._rebuild_locked(reason=reason)

    def _rebuild_locked(self, reason: str = "auto") -> IndexBundle:
        import time

        started = time.perf_counter()
        encoder = self.provider.get()
        ready = self.videos.all_ready()
        if encoder is None:
            # Never overwrite a usable persisted index when weights are absent.
            if self.settings.encoder_backend == "openclip":
                self.provider.require()
            bundle = self._empty()
            self._bundle = bundle
            metrics.gauge("index_videos", 0)
            return bundle

        ids: list[str] = []
        video_vecs: list[np.ndarray] = []
        frame_vecs: list[np.ndarray] = []
        frame_times: list[np.ndarray] = []
        text_vecs: list[np.ndarray] = []
        skipped = 0
        for video in ready:
            path = self.settings.features_dir / f"{video.id}.npz"
            if not path.exists():
                skipped += 1
                continue
            try:
                with np.load(path, allow_pickle=False) as data:
                    frames = np.asarray(data["frames"], dtype=np.float32)
                    times = np.asarray(data["times"], dtype=np.float32)
                    if self.settings.encoder_backend == "openclip" and (
                        "encoder_version" not in data or str(data["encoder_version"][0]) != encoder.meta.version
                    ):
                        raise ValueError("Cached features use different weights; re-extract this video")
                if frames.size == 0:
                    skipped += 1
                    continue
                video_vec = encoder.encode_video(frames)
                frame_vec = encoder.encode_frames(frames)
                text_vec = (np.zeros(512, dtype=np.float32) if self.settings.encoder_backend == "openclip"
                            else encode_title(encoder, video.title, len(encoder.concept_ids)))
                # 模型更新后重建索引时，同步刷新自动标注，避免 UI 展示过期概念
                self.videos.set_concepts(video.id, encoder.explain(video_vec, top=6))
            except Exception:
                logger.exception("skip video while rebuilding index", extra={"video_id": video.id})
                skipped += 1
                continue
            ids.append(video.id)
            video_vecs.append(video_vec.astype(np.float32))
            frame_vecs.append(frame_vec.astype(np.float32))
            frame_times.append(times.astype(np.float32))
            text_vecs.append(text_vec.astype(np.float32))

        if ids:
            bundle = IndexBundle(
                video_ids=ids,
                video_vecs=np.stack(video_vecs),
                frame_vecs=_pad_frames(frame_vecs),
                frame_times=_pad_times(frame_times),
                text_vecs=np.stack(text_vecs).astype(np.float32),
                concept_ids=list(encoder.concept_ids),
                model_version=encoder.meta.version,
            )
        else:
            if skipped and self.settings.encoder_backend == "openclip":
                raise ValidationError("没有可用的 OpenCLIP 缓存，请重新提取视频特征；旧索引未覆盖")
            bundle = self._empty(encoder.concept_ids)
        self.last_error = f"skipped_features:{skipped}" if skipped else ""
        version = self.store.save(bundle)
        self._bundle = bundle
        self.last_build_ms = (time.perf_counter() - started) * 1000
        metrics.gauge("index_videos", bundle.size)
        metrics.observe("index_build_seconds", self.last_build_ms / 1000.0)
        logger.info(
            "index rebuilt",
            extra={
                "event": "index_rebuilt",
                "duration_ms": round(self.last_build_ms, 1),
                "video_count": bundle.size,
            },
        )
        logger.info("index rebuild reason=%s skipped=%s version=%s", reason, skipped, version)
        return bundle

    def add(
        self,
        *,
        video_id: str,
        video_vec: np.ndarray,
        frame_vec: np.ndarray,
        times: np.ndarray,
        concept_ids: list[str],
        model_version: str,
        text_vec: np.ndarray | None = None,
    ) -> IndexBundle:
        """增量追加：上传完成后 O(N) 轻量拼接，避免每次重编码全库（性能/能耗）。"""
        with self._lock:
            current = self._bundle
            if current is None:
                current, _ = self.store.load()
            current = current or IndexBundle.empty(concept_ids, int(video_vec.shape[0]))
            if current.size and (current.concept_ids != concept_ids or current.model_version != model_version):
                raise ValueError("model/concept mapping changed; rebuild index before adding vectors")
            dim = int(video_vec.shape[0])
            ids = list(current.video_ids)
            video_vecs = [row for row in current.video_vecs] if current.size else []
            frame_vecs = [row for row in current.frame_vecs] if current.size else []
            frame_times = [row for row in current.frame_times] if current.size else []
            if current.text_vecs is not None and current.size:
                text_vecs = [row for row in current.text_vecs]
            else:
                text_vecs = [np.zeros(dim, dtype=np.float32) for _ in range(current.size)]
            incoming_text = np.zeros(dim, dtype=np.float32) if text_vec is None else text_vec.astype(np.float32)
            if video_id in ids:
                position = ids.index(video_id)
                video_vecs[position] = video_vec.astype(np.float32)
                frame_vecs[position] = frame_vec.astype(np.float32)
                frame_times[position] = times.astype(np.float32)
                text_vecs[position] = incoming_text
            else:
                ids.append(video_id)
                video_vecs.append(video_vec.astype(np.float32))
                frame_vecs.append(frame_vec.astype(np.float32))
                frame_times.append(times.astype(np.float32))
                text_vecs.append(incoming_text)
            max_t = max(row.shape[0] for row in frame_vecs) if frame_vecs else 0
            video_matrix = np.stack(video_vecs).astype(np.float32) if video_vecs else np.zeros((0, dim), dtype=np.float32)
            frame_matrix = np.zeros((len(frame_vecs), max_t, dim), dtype=np.float32)
            time_matrix = np.zeros((len(frame_times), max_t), dtype=np.float32)
            for index, (frames, stamps) in enumerate(zip(frame_vecs, frame_times)):
                frame_matrix[index, : frames.shape[0]] = frames[:max_t]
                time_matrix[index, : stamps.shape[0]] = stamps[:max_t]
            bundle = IndexBundle(
                video_ids=ids,
                video_vecs=video_matrix,
                frame_vecs=frame_matrix,
                frame_times=time_matrix,
                text_vecs=np.stack(text_vecs).astype(np.float32) if text_vecs else np.zeros((0, dim), dtype=np.float32),
                concept_ids=list(concept_ids),
                model_version=model_version,
            )
            version = self.store.save(bundle)
            self._bundle = bundle
            metrics.gauge("index_videos", bundle.size)
            logger.info("index appended", extra={"event": "index_appended", "video_id": video_id})
            logger.info("index append version=%s size=%s", version, bundle.size)
            return bundle

    def remove(self, video_id: str) -> IndexBundle | None:
        """Remove cached vectors without requiring model weights."""
        with self._lock:
            bundle = self._bundle
            if bundle is None:
                bundle, _ = self.store.load()
            if bundle is None or video_id not in bundle.video_ids:
                return bundle
            keep = [i for i, vid in enumerate(bundle.video_ids) if vid != video_id]
            updated = replace(
                bundle, video_ids=[bundle.video_ids[i] for i in keep],
                video_vecs=bundle.video_vecs[keep].copy(),
                frame_vecs=bundle.frame_vecs[keep].copy(),
                frame_times=bundle.frame_times[keep].copy(),
                text_vecs=None if bundle.text_vecs is None else bundle.text_vecs[keep].copy(),
                faiss_index=None,
            )
            self.store.save(updated)
            self._bundle = updated
            metrics.gauge("index_videos", updated.size)
            return updated

    def update_text(self, video_id: str, text_vec: np.ndarray) -> IndexBundle | None:
        """文本管道完成后只替换该视频的标题/文本向量，O(N) 保存，不重编码视觉。"""
        with self._lock:
            bundle = self._bundle
            if bundle is None or video_id not in bundle.video_ids:
                return bundle
            position = bundle.video_ids.index(video_id)
            if text_vec.shape != (bundle.dim,) or not np.isfinite(text_vec).all():
                raise ValueError("text vector must be finite and match index dimension")
            text_vecs = (np.zeros((bundle.size, bundle.dim), dtype=np.float32)
                         if bundle.text_vecs is None else bundle.text_vecs.copy())
            text_vecs[position] = text_vec.astype(np.float32)
            updated = replace(bundle, text_vecs=text_vecs)
            self.store.save(updated)
            self._bundle = updated
            logger.info("text vector updated", extra={"event": "text_index_updated", "video_id": video_id})
            return updated

    def stats(self) -> dict:
        bundle = self._bundle
        return {
            "loaded": bundle is not None,
            "videos": bundle.size if bundle else 0,
            "dim": bundle.dim if bundle else 0,
            "version": bundle.version if bundle else "",
            "built_at": bundle.built_at if bundle else "",
            "backends": ["numpy-flat-ip"],
            "text_signal": bool(bundle and bundle.text_vecs is not None and float(np.abs(bundle.text_vecs).sum()) > 0),
            "last_build_ms": round(self.last_build_ms, 1),
            "last_error": self.last_error,
            "faiss_persistence": self.store.faiss_status,
        }


def _pad_frames(frame_vecs: list[np.ndarray]) -> np.ndarray:
    max_t = max(v.shape[0] for v in frame_vecs)
    dim = frame_vecs[0].shape[1]
    out = np.zeros((len(frame_vecs), max_t, dim), dtype=np.float32)
    for i, vec in enumerate(frame_vecs):
        out[i, : vec.shape[0]] = vec
    return out


def _pad_times(times: list[np.ndarray]) -> np.ndarray:
    max_t = max(t.shape[0] for t in times)
    out = np.zeros((len(times), max_t), dtype=np.float32)
    for i, value in enumerate(times):
        out[i, : value.shape[0]] = value
    return out


class IngestService:
    """把一个视频从"文件"变成"可检索条目"。"""

    def __init__(
        self,
        settings: Settings,
        videos: VideoRepository,
        media: MediaService,
        provider: ModelProvider,
        index: IndexService,
        events: EventBus,
    ) -> None:
        self.settings = settings
        self.videos = videos
        self.media = media
        self.provider = provider
        self.index = index
        self.events = events

    def process(
        self,
        job: Job,
        progress: Callable[[float], None],
        cancelled: Callable[[], bool],
        *,
        rebuild_index: bool = True,
    ) -> dict:
        if not job.video_id:
            raise ValidationError("ingest job missing video_id")
        video = self.videos.get(job.video_id)
        if video is None:
            raise ValidationError("视频不存在或已被删除")
        path = self.settings.data_dir / video.rel_path
        if not _inside(path, self.settings.data_dir) or not path.exists():
            self.videos.update_status(video.id, VideoStatus.FAILED, "源文件丢失")
            raise ValidationError("源视频文件丢失")
        self.videos.update_status(video.id, VideoStatus.PROCESSING)
        progress(0.05)

        def on_frame(ratio: float) -> None:
            if cancelled():
                raise JobCancelled()
            progress(0.05 + 0.65 * ratio)

        extracted = self.media.extract(path, on_progress=on_frame)
        if cancelled():
            raise JobCancelled()
        progress(0.75)
        self.media.save_thumbnails(video.id, extracted.thumbs)
        self.media.save_features(video.id, extracted)
        progress(0.82)

        concepts: list[ConceptScore] = []
        encoder = self.provider.get()
        video_vec = None
        frame_vec = None
        text_vec = None
        if encoder is not None:
            try:
                video_vec = encoder.encode_video(extracted.features)
                frame_vec = encoder.encode_frames(extracted.features)
                concepts = encoder.explain(video_vec, top=6)
                self.videos.set_concepts(video.id, concepts)
                text_vec = (np.zeros(512, dtype=np.float32) if self.settings.encoder_backend == "openclip"
                            else encode_title(encoder, video.title, len(encoder.concept_ids)))
            except Exception:
                logger.exception("concept encoding failed", extra={"video_id": video.id})
                if self.settings.encoder_backend == "openclip":
                    raise
                video_vec = frame_vec = None
        progress(0.9)

        if cancelled():
            raise JobCancelled()
        self.videos.update_status(video.id, VideoStatus.READY)
        if rebuild_index and encoder is not None and video_vec is not None and frame_vec is not None:
            try:
                bundle = self.index.add(
                    video_id=video.id,
                    video_vec=video_vec,
                    frame_vec=frame_vec,
                    times=extracted.times,
                    concept_ids=encoder.concept_ids,
                    model_version=encoder.meta.version,
                    text_vec=text_vec,
                )
            except Exception as exc:
                self.videos.update_status(video.id, VideoStatus.FAILED, f"索引更新失败: {exc}")
                raise
        elif rebuild_index:
            try:
                bundle = self.index.rebuild(reason=f"ingest:{video.id}")
            except Exception as exc:
                self.videos.update_status(video.id, VideoStatus.FAILED, f"索引构建失败: {exc}")
                raise
        else:
            # 批量导入时由调用方在最后统一重建，避免每个视频触发一次全量索引
            bundle = self.index.get_bundle()
            if bundle is None:
                from ..repository.index_store import IndexBundle

                bundle = self.index._empty()
        progress(1.0)
        self.events.publish(
            "video.ready",
            {
                "video_id": video.id,
                "concepts": [c.as_dict() for c in concepts],
                "index_version": bundle.version,
            },
        )
        return {
            "concepts": [c.as_dict() for c in concepts],
            "frames": int(extracted.features.shape[0]),
            "index_version": bundle.version,
            "index_size": bundle.size,
        }


def _inside(path, root) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False
