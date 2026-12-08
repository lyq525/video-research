"""组合根（Composition Root）。

所有适配器只在这里组装一次：
- 上层服务不知道 SQLite / NumPy / OpenCV 的具体实现；
- 测试可以替换任意端口（假编码器、临时数据库、冻结时钟），无需触碰业务代码。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .config import Settings
from .core.cache import TTLCache
from .encoder.text import Lexicon
from .encoder.visual import VisualFeatureExtractor
from .encoder.openclip import OpenClipFeatureExtractor
from .repository.audit import AuditRepository
from .repository.db import Database
from .repository.feedback import FeedbackRepository
from .repository.index_store import IndexStore
from .repository.jobs import JobRepository
from .repository.videos import VideoRepository
from .services.events import EventBus
from .services.clip_signal import ClipSignal
from .services.enrichment import EnrichmentService
from .services.indexing import IndexService, IngestService
from .services.jobs import JobQueue
from .services.media import MediaService
from .services.model_provider import ModelProvider
from .services.retrieval import RetrievalService
from .services.system import SystemService
from .services.text_signals import RapidOcr, VoskAsr

logger = logging.getLogger(__name__)


@dataclass
class Container:
    settings: Settings
    lexicon: Lexicon
    extractor: VisualFeatureExtractor
    db: Database
    videos: VideoRepository
    jobs_repo: JobRepository
    feedback: FeedbackRepository
    audit: AuditRepository
    index_store: IndexStore
    media: MediaService
    provider: ModelProvider
    index: IndexService
    ingest: IngestService
    enrichment: EnrichmentService
    clip_signal: ClipSignal
    queue: JobQueue
    retrieval: RetrievalService
    system: SystemService
    events: EventBus


def build_container(settings: Settings) -> Container:
    settings.ensure_dirs()
    lexicon = Lexicon(settings.lexicon_path)
    db = Database(settings.db_path)
    db.initialize()
    videos = VideoRepository(db)
    jobs_repo = JobRepository(db)
    feedback = FeedbackRepository(db)
    audit = AuditRepository(db)
    events = EventBus()
    store = IndexStore(
        settings.index_dir, settings.index_bundle_path, settings.index_meta_path, settings.backups_dir
    )
    provider = ModelProvider(settings, lexicon)
    extractor = (OpenClipFeatureExtractor(provider) if settings.encoder_backend == "openclip"
                 else VisualFeatureExtractor(settings.frame_size))
    media = MediaService(settings, extractor)
    index = IndexService(settings, store, videos, provider, lexicon)
    ingest = IngestService(settings, videos, media, provider, index, events)
    asr = VoskAsr(settings)
    ocr = RapidOcr(settings)
    enrichment = EnrichmentService(settings, videos, media, provider, index, asr, ocr)
    queue = JobQueue(
        settings,
        jobs_repo,
        {"ingest": ingest.process, "enrich": enrichment.process},
        events,
    )
    clip_signal = ClipSignal(settings)
    retrieval = RetrievalService(settings, videos, feedback, index, provider, lexicon,
                                 clip_signal if settings.encoder_backend == "local" else None)
    system = SystemService(
        settings, db, videos, jobs_repo, index, provider, queue, feedback, audit, enrichment,
        clip_signal if settings.encoder_backend == "local" else None,
    )
    _register_webhook(settings, events)
    return Container(
        settings=settings,
        lexicon=lexicon,
        extractor=extractor,
        db=db,
        videos=videos,
        jobs_repo=jobs_repo,
        feedback=feedback,
        audit=audit,
        index_store=store,
        media=media,
        provider=provider,
        index=index,
        ingest=ingest,
        enrichment=enrichment,
        clip_signal=clip_signal,
        queue=queue,
        retrieval=retrieval,
        system=system,
        events=events,
    )


def _register_webhook(settings: Settings, events: EventBus) -> None:
    """可选的作业完成回调：失败只记日志，绝不阻塞主流程。"""
    if not settings.webhook_url:
        return
    import json
    import threading
    import urllib.request

    def handler(payload: dict) -> None:
        def send() -> None:
            try:
                data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                request = urllib.request.Request(
                    settings.webhook_url,
                    data=data,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                urllib.request.urlopen(request, timeout=3)
            except Exception:
                logger.warning("webhook delivery failed", exc_info=False)

        threading.Thread(target=send, daemon=True).start()

    events.subscribe("video.ready", handler)
