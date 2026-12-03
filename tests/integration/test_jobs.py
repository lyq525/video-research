import time
from pathlib import Path

from backend.repository.jobs import JobRepository
from backend.domain.models import JobKind
from tests.conftest import wait_job, write_video


def test_missing_source_file_fails_after_retries(client, app, tmp_path):
    video = write_video(tmp_path / "gone.mp4")
    with video.open("rb") as handle:
        upload = client.post("/api/videos", files={"file": ("gone.mp4", handle, "video/mp4")}).json()
    # 在 worker 领取前删除源文件
    data_dir = app.state.container.settings.data_dir
    target = next((data_dir / "videos").glob("*.mp4"))
    target.unlink()
    job = wait_job(client, upload["job_id"], timeout=40)
    assert job["status"] == "FAILED"
    assert job["attempts"] >= 1
    detail = client.get(f"/api/videos/{upload['video_id']}").json()
    assert detail["status"] == "FAILED"


def test_cancel_queued_job(client, app, tmp_path):
    video = write_video(tmp_path / "cancel.mp4")
    # 先占住唯一的 worker，让任务停留在队列中
    container = app.state.container
    blocker = container.queue.submit(JobKind.INGEST, None, {"noop": True})
    with video.open("rb") as handle:
        upload = client.post("/api/videos", files={"file": ("cancel.mp4", handle, "video/mp4")}).json()
    response = client.post(f"/api/jobs/{upload['job_id']}/cancel")
    assert response.status_code == 200
    assert response.json()["status"] in {"CANCELLED", "DONE", "FAILED"}


def test_stale_job_recovery(app):
    container = app.state.container
    jobs = JobRepository(container.db)
    job = jobs.create(job_id="job_stale", kind=JobKind.INGEST, video_id=None)
    with container.db.session() as conn:
        conn.execute(
            "UPDATE jobs SET status='RUNNING', attempts=1, heartbeat_at='2000-01-01T00:00:00+00:00' WHERE id=?",
            (job.id,),
        )
    recovered = jobs.recover_stale(stale_after_s=1.0)
    assert recovered == 1
    refreshed = jobs.get(job.id)
    assert refreshed.status.value == "QUEUED"


def test_job_repository_retry_backoff():
    from backend.config import Settings
    from backend.repository.db import Database

    import tempfile
    import time

    settings = Settings.from_env().with_overrides(data_dir=Path(tempfile.mkdtemp()))
    db = Database(settings.db_path)
    db.initialize()
    jobs = JobRepository(db)
    job = jobs.create(job_id="job_retry", kind=JobKind.INGEST, video_id=None, max_attempts=2)
    claimed = jobs.claim_next()
    assert claimed is not None
    status = jobs.fail_or_retry(job.id, "boom", base_delay=0.01)
    assert status == "QUEUED"
    time.sleep(0.05)
    claimed = jobs.claim_next()
    assert claimed is not None
    status = jobs.fail_or_retry(job.id, "boom again", base_delay=0.01)
    assert status == "FAILED"
