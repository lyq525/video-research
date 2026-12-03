"""任务仓储：SQLite 队列 + 原子领取 + 指数退避重试。

可用性设计：
- 领取使用 BEGIN IMMEDIATE，避免同一任务被两个 worker 重复执行；
- 心跳 + 过期检测：进程崩溃后，卡在 RUNNING 的任务会被自动重新排队；
- 尝试次数上限，避免毒任务无限重试。
"""

from __future__ import annotations

import json
import sqlite3
import time
from typing import Any

from ..domain.models import Job, JobKind, JobStatus
from .db import Database, now_iso


def _row_to_job(row: sqlite3.Row) -> Job:
    return Job(
        id=row["id"],
        kind=JobKind(row["kind"]),
        video_id=row["video_id"],
        status=JobStatus(row["status"]),
        progress=row["progress"],
        attempts=row["attempts"],
        max_attempts=row["max_attempts"],
        error=row["error"],
        payload=json.loads(row["payload"] or "{}"),
        result=json.loads(row["result"] or "{}"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        heartbeat_at=row["heartbeat_at"],
        next_run_at=row["next_run_at"],
    )


class JobRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(
        self,
        *,
        job_id: str,
        kind: JobKind,
        video_id: str | None,
        payload: dict[str, Any] | None = None,
        max_attempts: int = 3,
    ) -> Job:
        ts = now_iso()
        with self.db.session() as conn:
            conn.execute(
                """INSERT INTO jobs(id, kind, video_id, status, progress, attempts, max_attempts,
                   error, payload, result, created_at, updated_at, next_run_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    job_id, kind.value, video_id, JobStatus.QUEUED.value, 0.0, 0, max_attempts,
                    "", json.dumps(payload or {}, ensure_ascii=False), "{}", ts, ts, time.time(),
                ),
            )
        job = self.get(job_id)
        assert job is not None
        return job

    def get(self, job_id: str) -> Job | None:
        with self.db.session() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return _row_to_job(row) if row else None

    def list(self, limit: int = 50, status: str | None = None) -> list[Job]:
        with self.db.session() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE status=? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
        return [_row_to_job(r) for r in rows]

    def claim_next(self) -> Job | None:
        """原子领取一个到期任务；无任务返回 None。"""
        ts = now_iso()
        now = time.time()
        with self.db.session() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM jobs WHERE status=? AND next_run_at<=? ORDER BY created_at LIMIT 1",
                (JobStatus.QUEUED.value, now),
            ).fetchone()
            if row is None:
                return None
            updated = conn.execute(
                """UPDATE jobs SET status=?, attempts=attempts+1, updated_at=?, heartbeat_at=?,
                   started_at=CASE WHEN started_at='' THEN ? ELSE started_at END
                   WHERE id=? AND status=?""",
                (
                    JobStatus.RUNNING.value, ts, ts, ts, row["id"], JobStatus.QUEUED.value,
                ),
            )
            if updated.rowcount != 1:
                return None
        claimed = self.get(row["id"])
        return claimed

    def heartbeat(self, job_id: str) -> None:
        ts = now_iso()
        with self.db.session() as conn:
            conn.execute(
                "UPDATE jobs SET heartbeat_at=?, updated_at=? WHERE id=? AND status=?",
                (ts, ts, job_id, JobStatus.RUNNING.value),
            )

    def set_progress(self, job_id: str, progress: float) -> None:
        with self.db.session() as conn:
            conn.execute(
                "UPDATE jobs SET progress=?, heartbeat_at=?, updated_at=? WHERE id=? AND status=?",
                (max(0.0, min(1.0, progress)), now_iso(), now_iso(), job_id, JobStatus.RUNNING.value),
            )

    def finish(self, job_id: str, result: dict[str, Any] | None = None) -> None:
        ts = now_iso()
        with self.db.session() as conn:
            conn.execute(
                "UPDATE jobs SET status=?, progress=1.0, result=?, updated_at=?, finished_at=? WHERE id=?",
                (JobStatus.DONE.value, json.dumps(result or {}, ensure_ascii=False), ts, ts, job_id),
            )

    def fail_or_retry(self, job_id: str, error: str, *, base_delay: float = 1.0) -> str:
        """失败时按指数退避重排队；超过上限则终态失败。返回新状态。"""
        with self.db.session() as conn:
            row = conn.execute("SELECT attempts, max_attempts FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row is None:
                return JobStatus.FAILED.value
            attempts, max_attempts = int(row["attempts"]), int(row["max_attempts"])
            ts = now_iso()
            if attempts < max_attempts:
                delay = base_delay * (2 ** max(0, attempts - 1))
                conn.execute(
                    "UPDATE jobs SET status=?, error=?, next_run_at=?, updated_at=? WHERE id=?",
                    (JobStatus.QUEUED.value, error[:1000], time.time() + delay, ts, job_id),
                )
                return JobStatus.QUEUED.value
            conn.execute(
                "UPDATE jobs SET status=?, error=?, updated_at=?, finished_at=? WHERE id=?",
                (JobStatus.FAILED.value, error[:1000], ts, ts, job_id),
            )
            return JobStatus.FAILED.value

    def cancel(self, job_id: str) -> bool:
        with self.db.session() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status=?, updated_at=?, finished_at=? WHERE id=? AND status IN (?,?)",
                (
                    JobStatus.CANCELLED.value, now_iso(), now_iso(), job_id,
                    JobStatus.QUEUED.value, JobStatus.RUNNING.value,
                ),
            )
        return cur.rowcount > 0

    def is_cancelled(self, job_id: str) -> bool:
        with self.db.session() as conn:
            row = conn.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
        return bool(row and row["status"] == JobStatus.CANCELLED.value)

    def recover_stale(self, stale_after_s: float) -> int:
        """将心跳超时的 RUNNING 任务重新排队（或标记失败）。"""
        cutoff = now_iso()
        import datetime as _dt

        threshold = (
            _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(seconds=stale_after_s)
        ).isoformat(timespec="seconds")
        with self.db.session() as conn:
            rows = conn.execute(
                "SELECT id, attempts, max_attempts FROM jobs WHERE status=? AND heartbeat_at<>'' AND heartbeat_at<?",
                (JobStatus.RUNNING.value, threshold),
            ).fetchall()
            recovered = 0
            for row in rows:
                if int(row["attempts"]) < int(row["max_attempts"]):
                    conn.execute(
                        "UPDATE jobs SET status=?, error=?, next_run_at=?, updated_at=? WHERE id=?",
                        (
                            JobStatus.QUEUED.value, "worker heartbeat lost; requeued", time.time(),
                            cutoff, row["id"],
                        ),
                    )
                else:
                    conn.execute(
                        "UPDATE jobs SET status=?, error=?, updated_at=?, finished_at=? WHERE id=?",
                        (
                            JobStatus.FAILED.value, "worker heartbeat lost; attempts exhausted",
                            cutoff, cutoff, row["id"],
                        ),
                    )
                recovered += 1
        return recovered

    def counts(self) -> dict[str, int]:
        with self.db.session() as conn:
            rows = conn.execute("SELECT status, COUNT(*) AS c FROM jobs GROUP BY status").fetchall()
        out = {s.value: 0 for s in JobStatus}
        for r in rows:
            out[r["status"]] = int(r["c"])
        return out

    def queue_depth(self) -> int:
        with self.db.session() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM jobs WHERE status IN (?,?)",
                (JobStatus.QUEUED.value, JobStatus.RUNNING.value),
            ).fetchone()
        return int(row["c"])
