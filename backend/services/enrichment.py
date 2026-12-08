"""文本增强：OCR + ASR → 文本 → 概念向量。

质量属性：
- 可用性：任一模型缺失只降低文本质量，不阻塞视频入库；
- 性能：离线任务，查询路径只读 text_vecs；
- 能源：ASR 只处理前 N 秒，OCR 只处理少量关键帧，结果缓存到 data/text；
- 安全：音频临时文件用完即删；文本只落本地；
- 可测试性：ASR/OCR 都是可替换对象，测试可注入假实现。
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from ..config import Settings
from ..core.errors import ValidationError
from ..domain.models import Job, VideoStatus
from .indexing import IndexService
from .jobs import JobCancelled
from .media import MediaService
from .metadata import encode_title
from .model_provider import ModelProvider
from .text_signals import RapidOcr, TextExtraction, VoskAsr
from ..repository.videos import VideoRepository

logger = logging.getLogger(__name__)


class EnrichmentService:
    def __init__(
        self,
        settings: Settings,
        videos: VideoRepository,
        media: MediaService,
        provider: ModelProvider,
        index: IndexService,
        asr: VoskAsr,
        ocr: RapidOcr,
    ) -> None:
        self.settings = settings
        self.videos = videos
        self.media = media
        self.provider = provider
        self.index = index
        self.asr = asr
        self.ocr = ocr

    @property
    def status(self) -> dict:
        if self.settings.encoder_backend == "openclip":
            return {"asr": {"available": False}, "ocr": {"available": False},
                    "enabled": {"asr": False, "ocr": False}, "reason": "legacy concept enrichment disabled for OpenCLIP"}
        return {
            "asr": {"available": self.asr.available, "provider": self.asr.name},
            "ocr": {"available": self.ocr.available, "provider": self.ocr.name},
            "enabled": {"asr": self.settings.enable_asr, "ocr": self.settings.enable_ocr},
        }

    def load(self, video_id: str) -> dict | None:
        path = self.settings.text_dir / f"{video_id}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def process(self, job: Job, progress, cancelled) -> dict:
        if self.settings.encoder_backend == "openclip":
            raise ValidationError("OpenCLIP 基线使用图文特征；OCR/ASR 概念增强仅支持 legacy local 模式")
        if not job.video_id:
            raise ValidationError("enrich job missing video_id")
        video = self.videos.get(job.video_id)
        if video is None:
            raise ValidationError("视频不存在")
        path = self.settings.data_dir / video.rel_path
        if not path.exists():
            raise ValidationError("源视频文件丢失")
        self.videos.set_text_status(video.id, "processing")
        progress(0.05)

        extracted = self.media.extract(path, n_frames=self.settings.ocr_frames)
        if cancelled():
            raise JobCancelled()
        progress(0.3)

        ocr = self.ocr.read(extracted.frames, [float(t) for t in extracted.times])
        progress(0.55)
        if cancelled():
            raise JobCancelled()
        asr = self.asr.transcribe(path)
        progress(0.85)

        combined = "\n".join(part for part in (video.title, ocr.text, asr.text) if part).strip()
        status = self._status(ocr, asr)
        payload = {
            "video_id": video.id,
            "title": video.title,
            "combined": combined,
            "status": status,
            "ocr": ocr.as_dict(),
            "asr": asr.as_dict(),
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        target = self.settings.text_dir / f"{video.id}.json"
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        encoder = self.provider.get()
        if encoder is not None and combined:
            vector = encode_title(encoder, combined, len(encoder.concept_ids))
            self.index.update_text(video.id, vector)
        self.videos.set_text_status(video.id, status)
        progress(1.0)
        logger.info("text enrichment done", extra={"video_id": video.id})
        return {
            "status": status,
            "asr_status": asr.status,
            "ocr_status": ocr.status,
            "chars": len(combined),
        }

    @staticmethod
    def _status(ocr: TextExtraction, asr: TextExtraction) -> str:
        statuses = {ocr.status, asr.status}
        if statuses == {"ok"}:
            return "ok"
        if "ok" in statuses or "partial" in statuses:
            return "partial"
        if "failed" in statuses:
            return "failed"
        return "unavailable"
