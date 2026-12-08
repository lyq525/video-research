"""Synthetic CPU task: synchronous work vs persistent SQLite JobQueue.

This is a queue architecture experiment, NOT an upload API or model benchmark.
"""
from __future__ import annotations
import argparse
import tempfile
import time
from pathlib import Path
import numpy as np
from backend.config import Settings
from backend.domain.models import JobKind
from backend.repository.db import Database
from backend.repository.jobs import JobRepository
from backend.services.jobs import JobQueue
from backend.services.events import EventBus
from .common import timings, write_report


def benchmark(tasks=8, matrix_size=64, iterations=20):
    if not 1 <= tasks <= 100 or not 8 <= matrix_size <= 512 or not 1 <= iterations <= 100:
        raise ValueError("simulation workload out of bounds")
    matrix = np.random.default_rng(42).normal(size=(matrix_size, matrix_size)).astype(np.float32)
    def work(job=None, progress=None, cancelled=None):
        for _ in range(iterations):
            value = float(np.linalg.norm(matrix @ matrix.T))
        return {"checksum": value, "synthetic": True}
    rows = []
    for i in range(tasks):
        start = time.perf_counter(); work(); elapsed = (time.perf_counter() - start) * 1000
        rows.append({"mode": "synchronous", "task": i, "response_ms": elapsed, "total_ms": elapsed})
    with tempfile.TemporaryDirectory(prefix="vidscope-queue-") as directory:
        settings = Settings(data_dir=Path(directory), workers=1, job_poll_interval_s=.001)
        db = Database(settings.db_path); db.initialize()
        jobs = JobRepository(db)
        queue = JobQueue(settings, jobs, {"ingest": work}, EventBus())
        queue.start()
        try:
            for i in range(tasks):
                start = time.perf_counter(); job = queue.submit(JobKind.INGEST, None)
                response = (time.perf_counter() - start) * 1000
                deadline = time.monotonic() + 20
                while jobs.get(job.id).status.value not in {"DONE", "FAILED"}:
                    if time.monotonic() > deadline: raise TimeoutError("queue benchmark timed out")
                    time.sleep(.001)
                final = jobs.get(job.id)
                if final.status.value != "DONE": raise RuntimeError(final.error)
                rows.append({"mode": "asynchronous", "task": i, "response_ms": response,
                             "total_ms": (time.perf_counter() - start) * 1000})
        finally:
            queue.stop()
    summary = {mode: {field: timings([r[field] for r in rows if r["mode"] == mode])
                      for field in ("response_ms", "total_ms")} for mode in ("synchronous", "asynchronous")}
    return {"experiment": "queue-latency", "synthetic": True, "workload": {"tasks": tasks, "matrix_size": matrix_size, "iterations": iterations},
            "results": summary, "notes": ["Response means direct compute vs queue.submit, excluding HTTP/upload/network.",
            "Total async time includes SQLite, scheduling and 1ms completion polling. No inference speed claim."]}, rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--tasks", type=int, default=8)
    args = parser.parse_args()
    summary, rows = benchmark(tasks=args.tasks)
    print(write_report(args.output, summary, rows))
