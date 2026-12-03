"""任务查询与取消。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ..core.errors import NotFoundError
from ..core.security import client_key
from ..domain.schemas import JobListOut, JobOut
from .deps import get_container

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _out(job) -> JobOut:
    return JobOut(
        id=job.id,
        kind=job.kind.value,
        video_id=job.video_id,
        status=job.status.value,
        progress=round(job.progress, 3),
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        error=job.error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        finished_at=job.finished_at,
        result=job.result,
    )


@router.get("", response_model=JobListOut)
def list_jobs(
    limit: int = Query(20, ge=1, le=100),
    status: str | None = Query(None, max_length=20),
    container=Depends(get_container),
):
    return JobListOut(items=[_out(job) for job in container.jobs_repo.list(limit=limit, status=status)])


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: str, container=Depends(get_container)):
    job = container.jobs_repo.get(job_id)
    if job is None:
        raise NotFoundError("任务不存在")
    return _out(job)


@router.post("/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: str, request: Request, container=Depends(get_container)):
    job = container.jobs_repo.get(job_id)
    if job is None:
        raise NotFoundError("任务不存在")
    container.jobs_repo.cancel(job_id)
    container.audit.log(actor=client_key(request), action="job.cancel", target=job_id)
    refreshed = container.jobs_repo.get(job_id)
    assert refreshed is not None
    return _out(refreshed)
