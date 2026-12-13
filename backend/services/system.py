"""健康检查、运行统计与维护动作（可监控性 / 可运维性）。"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from ..config import Settings
from ..core.metrics import metrics
from ..repository.audit import AuditRepository
from ..repository.db import Database
from ..repository.feedback import FeedbackRepository
from ..repository.jobs import JobRepository
from ..repository.videos import VideoRepository
from .indexing import IndexService
from .jobs import JobQueue
from .model_provider import ModelProvider
from .retrieval import CPU_WATTS


class SystemService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        videos: VideoRepository,
        jobs: JobRepository,
        index: IndexService,
        provider: ModelProvider,
        queue: JobQueue,
        feedback: FeedbackRepository,
        audit: AuditRepository,
        enrichment=None,
        clip_signal=None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.videos = videos
        self.jobs = jobs
        self.index = index
        self.provider = provider
        self.queue = queue
        self.feedback = feedback
        self.audit = audit
        self.enrichment = enrichment
        self.clip_signal = clip_signal
        self._started = time.time()

    def health(self) -> dict:
        checks: dict = {}
        checks["database"] = {"ok": self.db.healthy()}
        model = self.provider.status
        checks["model"] = {"ok": bool(model["ready"]), **model}
        bundle = self.index.get_bundle()
        compatible = bool(bundle and (not bundle.model_version or bundle.model_version == model.get("model_version")))
        checks["index"] = {
            "ok": bool(bundle and bundle.size > 0 and compatible),
            "compatible": compatible,
            "error": "model_index_version_mismatch" if bundle and bundle.size and not compatible else "",
            "videos": bundle.size if bundle else 0,
            "version": bundle.version if bundle else "",
        }
        try:
            usage = shutil.disk_usage(self.settings.data_dir)
            checks["disk"] = {
                "ok": usage.free > 200 * 1024 * 1024,
                "free_mb": round(usage.free / 1024 / 1024, 1),
                "total_mb": round(usage.total / 1024 / 1024, 1),
            }
        except OSError:
            checks["disk"] = {"ok": False}
        if self.enrichment is not None:
            checks["text"] = {"ok": True, **self.enrichment.status}
        if self.clip_signal is not None:
            clip_status = self.clip_signal.status
            checks["clip"] = {"ok": True, **clip_status}
        checks["queue"] = {
            "ok": True,
            "depth": self.jobs.queue_depth(),
            "workers": max(1, self.settings.workers),
        }
        required_ok = checks["database"]["ok"] and checks["model"]["ok"] and checks["index"]["ok"]
        status = "ok" if required_ok else ("degraded" if checks["database"]["ok"] else "down")
        return {
            "status": status,
            "ready": required_ok,
            "checks": checks,
            "version": self.settings.version,
            "uptime_s": round(time.time() - self._started, 1),
        }

    def stats(self) -> dict:
        bundle = self.index.get_bundle()
        model = self.provider.get()
        model_info = model.info() if model else {"ready": False, "error": self.provider.status["error"]}
        energy = {
            "cpu_seconds": round(metrics.counter_value("search_energy_joules") / CPU_WATTS, 4),
            "estimated_joules": round(metrics.counter_value("search_energy_joules"), 3),
            "assumption_watts": CPU_WATTS,
            "index_build_ms": self.index.stats()["last_build_ms"],
            "model_bytes": model.info()["model_bytes"] if model else 0,
            "frames_per_video": self.settings.frames_per_video,
        }
        return {
            "videos": self.videos.counts(),
            "index": self.index.stats(),
            "jobs": self.jobs.counts(),
            "metrics": metrics.snapshot(),
            "model": model_info,
            "energy": energy,
            "feedback": self.feedback.stats(),
            "text_pipeline": self.enrichment.status if self.enrichment else {},
            "clip_signal": self.clip_signal.status if self.clip_signal else {},
            "disk": _disk(self.settings.data_dir),
            "config": {
                "encoder_backend": self.settings.encoder_backend,
                "embedding_dim": self.settings.embedding_dim,
                "query_language": model_info.get("language", "en")
                    if self.settings.encoder_backend == "openclip" else "zh,en",
                "query_translation": model_info.get("query_translation", {}),
                "alpha": self.settings.alpha,
                "candidates": self.settings.candidate_k,
                "frames_per_video": self.settings.frames_per_video,
                "top_k": self.settings.default_top_k,
                "cache": {"size": self.settings.query_cache_size, "ttl_s": self.settings.query_cache_ttl_s},
                "rate_search_per_min": self.settings.rate_search_per_min,
                "rate_upload_per_min": self.settings.rate_upload_per_min,
                "max_upload_mb": self.settings.max_upload_mb,
                "api_key_enabled": bool(self.settings.api_key),
                "max_query_len": self.settings.max_query_len,
                "text_signal_weight": self.settings.text_signal_weight,
                "manual_tag_weight": self.settings.manual_tag_weight,
                "clip_signal_weight": self.settings.clip_signal_weight,
            },
        }

    def maintenance(self, action: str, actor: str = "system") -> dict:
        if action == "reindex":
            bundle = self.index.rebuild(reason=f"api:{actor}")
            self.audit.log(actor=actor, action="reindex", target="index", detail=str(bundle.size))
            return {"ok": True, "videos": bundle.size, "version": bundle.version}
        if action == "backup":
            stamp = time.strftime("%Y%m%d-%H%M%S")
            target = self.settings.backups_dir / f"app-{stamp}.db"
            shutil.copy2(self.settings.db_path, target)
            self.audit.log(actor=actor, action="backup", target=str(target.name))
            return {"ok": True, "path": str(target)}
        return {"ok": False, "message": f"unknown action: {action}"}


def _disk(path: Path) -> dict:
    try:
        usage = shutil.disk_usage(path)
        return {
            "free_mb": round(usage.free / 1024 / 1024, 1),
            "used_mb": round(usage.used / 1024 / 1024, 1),
        }
    except OSError:
        return {}
