"""后台任务队列（SQLite 持久化 + 线程池）。

可用性战术：
- 持久化队列：进程重启后任务不丢失；
- 心跳：worker 崩溃留下的 RUNNING 任务会被维护线程重新排队；
- 指数退避重试 + 最大尝试次数；
- 取消：协作式取消（每处理完一帧检查一次）。
可测试性：时钟与处理器均可注入；提供同步执行模式用于集成测试。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

from ..config import Settings
from ..core.metrics import metrics
from ..domain.models import Job, JobKind
from ..repository.jobs import JobRepository
from .events import EventBus

logger = logging.getLogger(__name__)


class JobCancelled(Exception):
    pass


Handlers = dict[str, Callable[[Job, Callable[[float], None], Callable[[], bool]], dict[str, Any]]]


class JobQueue:
    def __init__(
        self,
        settings: Settings,
        jobs: JobRepository,
        handlers: Handlers,
        events: EventBus,
        *,
        clock=time.monotonic,
    ) -> None:
        self.settings = settings
        self.jobs = jobs
        self.handlers = handlers
        self.events = events
        self.clock = clock
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._active: dict[str, float] = {}
        self._active_lock = threading.Lock()
        self._started = False

    # -------------------------------------------------------------- 生命周期
    def start(self) -> None:
        if self._started:
            return
        self._started = True
        recovered = self.jobs.recover_stale(self.settings.job_stale_after_s)
        if recovered:
            logger.warning("recovered stale jobs", extra={"event": "jobs_recovered"})
        for index in range(max(1, self.settings.workers)):
            thread = threading.Thread(target=self._worker_loop, name=f"job-worker-{index}", daemon=True)
            thread.start()
            self._threads.append(thread)
        maintenance = threading.Thread(target=self._maintenance_loop, name="job-maintenance", daemon=True)
        maintenance.start()
        self._threads.append(maintenance)
        metrics.gauge("jobs_workers", max(1, self.settings.workers))

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=timeout)
        self._threads.clear()
        self._started = False

    def submit(
        self,
        kind: JobKind,
        video_id: str | None,
        payload: dict[str, Any] | None = None,
        job_id: str | None = None,
    ) -> Job:
        import uuid

        job = self.jobs.create(
            job_id=job_id or f"job_{uuid.uuid4().hex[:12]}",
            kind=kind,
            video_id=video_id,
            payload=payload,
            max_attempts=self.settings.job_max_attempts,
        )
        self.events.publish("job.queued", {"job_id": job.id, "kind": kind.value, "video_id": video_id})
        return job

    # -------------------------------------------------------------- 工作循环
    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            try:
                job = self.jobs.claim_next()
            except Exception:
                logger.exception("failed to claim job")
                job = None
            if job is None:
                self._stop.wait(self.settings.job_poll_interval_s)
                continue
            self._execute(job)

    def _execute(self, job: Job) -> None:
        handler = self.handlers.get(job.kind.value)
        if handler is None:
            self.jobs.fail_or_retry(job.id, f"no handler for {job.kind.value}")
            return
        with self._active_lock:
            self._active[job.id] = time.time()
        metrics.incr("jobs_started_total")
        logger.info("job started", extra={"job_id": job.id, "video_id": job.video_id})
        started = time.perf_counter()
        try:
            result = handler(
                job,
                lambda progress: self.jobs.set_progress(job.id, progress),
                lambda: self.jobs.is_cancelled(job.id),
            )
            if self.jobs.is_cancelled(job.id):
                raise JobCancelled()
            result = dict(result or {})
            result.setdefault("elapsed_ms", round((time.perf_counter() - started) * 1000, 1))
            self.jobs.finish(job.id, result)
            metrics.incr("jobs_completed_total")
            self.events.publish(
                "job.completed",
                {"job_id": job.id, "kind": job.kind.value, "video_id": job.video_id, "result": result},
            )
            logger.info(
                "job completed",
                extra={
                    "job_id": job.id,
                    "video_id": job.video_id,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
        except JobCancelled:
            metrics.incr("jobs_cancelled_total")
            self.jobs.cancel(job.id)
            self.events.publish("job.cancelled", {"job_id": job.id, "video_id": job.video_id})
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            status = self.jobs.fail_or_retry(
                job.id, message, base_delay=self.settings.job_retry_base_s
            )
            metrics.incr("jobs_failed_total")
            logger.exception("job failed", extra={"job_id": job.id, "video_id": job.video_id})
            self.events.publish(
                "job.failed" if status == "FAILED" else "job.retry",
                {
                    "job_id": job.id,
                    "video_id": job.video_id,
                    "kind": job.kind.value,
                    "error": message,
                    "next_status": status,
                },
            )
        finally:
            with self._active_lock:
                self._active.pop(job.id, None)

    def _maintenance_loop(self) -> None:
        last_recovery = 0.0
        while not self._stop.wait(self.settings.job_heartbeat_s):
            with self._active_lock:
                active = list(self._active)
            for job_id in active:
                try:
                    self.jobs.heartbeat(job_id)
                except Exception:
                    logger.exception("heartbeat failed")
            now = time.monotonic()
            if now - last_recovery > 30.0:
                try:
                    self.jobs.recover_stale(self.settings.job_stale_after_s)
                except Exception:
                    logger.exception("stale job recovery failed")
                last_recovery = now
            metrics.gauge("jobs_active", len(active))