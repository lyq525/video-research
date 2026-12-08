"""共享测试夹具。

可测试性设计：
- 每个测试使用独立的临时 data_dir（数据库、特征、索引完全隔离）；
- 提供一个合成视频工厂，避免测试依赖外部素材；
- TestClient 驱动真实 FastAPI 生命周期（含后台工作线程）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402


def write_video(path: Path, *, seconds: float = 2.0, color=(30, 120, 200), moving: bool = True) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    width, height, fps = 320, 240, 20
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    frames = int(seconds * fps)
    for index in range(frames):
        frame = np.zeros((height, width, 3), np.uint8)
        frame[:] = color
        if moving:
            x = int(30 + (width - 60) * index / max(1, frames - 1))
            cv2.circle(frame, (x, height // 2), 26, (240, 240, 240), -1)
        writer.write(frame)
    writer.release()
    return path


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings.from_env().with_overrides(
        data_dir=tmp_path / "data",
        encoder_backend="local",
        frames_per_video=16,
        workers=1,
        job_poll_interval_s=0.02,
        job_heartbeat_s=0.2,
        job_stale_after_s=1.0,
        rate_search_per_min=1000,
        rate_upload_per_min=1000,
        log_level="ERROR",
    )


@pytest.fixture()
def app(settings: Settings):
    from backend.main import create_app

    return create_app(settings)


@pytest.fixture()
def client(app):
    from fastapi.testclient import TestClient

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def sample_video(tmp_path: Path) -> Path:
    return write_video(tmp_path / "sample.mp4")


def wait_job(client, job_id: str, timeout: float = 30.0) -> dict:
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"DONE", "FAILED", "CANCELLED"}:
            return job
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not finish in {timeout}s")
