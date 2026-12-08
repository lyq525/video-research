"""Queue/storage acceptance without FastAPI or model dependencies."""
from concurrent.futures import ThreadPoolExecutor
import pytest
from backend.config import Settings
from backend.domain.models import JobKind
from backend.repository.db import Database
from backend.repository.jobs import JobRepository


def repository(directory):
    settings = Settings(data_dir=directory)
    db = Database(settings.db_path); db.initialize()
    return JobRepository(db)


def test_concurrent_claims_never_assign_one_job_twice(tmp_path):
    jobs = repository(tmp_path)
    for i in range(12): jobs.create(job_id=f"j{i}", kind=JobKind.INGEST, video_id=None)
    with ThreadPoolExecutor(max_workers=4) as workers:
        claimed = list(workers.map(lambda _: jobs.claim_next(), range(20)))
    ids = [job.id for job in claimed if job is not None]
    assert len(ids) == len(set(ids)) == 12


def test_job_states_survive_repository_reopen_and_stale_recovery(tmp_path):
    jobs = repository(tmp_path)
    jobs.create(job_id="j", kind=JobKind.INGEST, video_id=None, max_attempts=2)
    assert jobs.claim_next().status.value == "RUNNING"
    with jobs.db.session() as connection:
        connection.execute("UPDATE jobs SET heartbeat_at='2000-01-01T00:00:00+00:00' WHERE id='j'")
    reopened = repository(tmp_path)
    assert reopened.recover_stale(stale_after_s=1) == 1
    assert reopened.get("j").status.value == "QUEUED"
    assert reopened.claim_next().attempts == 2
    assert reopened.fail_or_retry("j", "bad input", base_delay=0) == "FAILED"
    assert repository(tmp_path).get("j").error == "bad input"


def test_cancelled_pending_job_is_not_claimed(tmp_path):
    jobs = repository(tmp_path)
    jobs.create(job_id="j", kind=JobKind.INGEST, video_id=None)
    jobs.cancel("j")
    assert jobs.claim_next() is None
    assert repository(tmp_path).get("j").status.value == "CANCELLED"
