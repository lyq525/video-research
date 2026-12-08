"""视频管理与媒体服务接口。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from ..core.errors import ConflictError, NotFoundError, ValidationError
from ..core.metrics import metrics
from ..core.security import client_key, limiter, require_write_key
from ..domain.models import JobKind, VideoStatus
from ..domain.schemas import JobOut, TagUpdateIn, UploadOut, VideoListOut, VideoOut
from .deps import get_container
from .serializers import hit_out, job_out

router = APIRouter(prefix="/api/videos", tags=["videos"])


def _video_out(container, video) -> VideoOut:
    return VideoOut(
        id=video.id,
        title=video.title,
        duration_s=round(video.duration_s, 2),
        width=video.width,
        height=video.height,
        fps=round(video.fps, 2),
        status=video.status.value,
        error=video.error,
        thumb_url=f"/api/videos/{video.id}/thumb/1",
        stream_url=f"/api/videos/{video.id}/stream",
        concepts=[c.as_dict() for c in video.concepts],
        manual_tags=list(video.manual_tags),
        text_status=video.text_status,
        created_at=video.created_at,
    )


@router.get("", response_model=VideoListOut)
def list_videos(
    page: int = Query(1, ge=1, le=10000),
    page_size: int = Query(24, ge=1, le=100),
    status: str | None = Query(None, max_length=20),
    q: str | None = Query(None, max_length=80),
    container=Depends(get_container),
):
    items, total = container.videos.list(status=status, q=q, page=page, page_size=page_size)
    return VideoListOut(
        items=[_video_out(container, v) for v in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/export")
def export_videos(container=Depends(get_container)):
    """导出元数据（JSON），便于与外部评测/标注工具集成。"""
    items, total = container.videos.list(page_size=1000)
    payload = {
        "version": 1,
        "count": total,
        "items": [
            {
                "id": v.id,
                "title": v.title,
                "duration_s": v.duration_s,
                "width": v.width,
                "height": v.height,
                "fps": v.fps,
                "status": v.status.value,
                "label": v.label,
                "concepts": [c.as_dict() for c in v.concepts],
            }
            for v in items
        ],
    }
    return JSONResponse(payload, headers={"Content-Disposition": 'attachment; filename="videos.json"'})


@router.get("/{video_id}", response_model=VideoOut)
def get_video(video_id: str, container=Depends(get_container)):
    video = container.videos.get(video_id)
    if video is None:
        raise NotFoundError("视频不存在")
    return _video_out(container, video)


@router.post("", response_model=UploadOut, status_code=202)
async def upload_video(
    request: Request,
    file: UploadFile = File(...),
    _: None = Depends(require_write_key),
    container=Depends(get_container),
):
    if container.settings.encoder_backend == "openclip":
        container.provider.require()  # reject before writing an upload without weights
    retry_after = limiter.check(f"upload:{client_key(request)}", container.settings.rate_upload_per_min)
    if retry_after is not None:
        from ..core.errors import RateLimitError

        raise RateLimitError("上传过于频繁", details={"retry_after": retry_after})

    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > container.settings.max_upload_mb * 1024 * 1024 + 1024 * 1024:
        raise ValidationError(f"文件超过 {container.settings.max_upload_mb}MB 上限")

    stored = await container.media.store_upload(file)
    try:
        existing = container.videos.get_by_sha(stored.sha256)
        if existing is not None:
            Path(stored.final_path).unlink(missing_ok=True)
            latest = container.jobs_repo.list(limit=20)
            job = next((j for j in latest if j.video_id == existing.id), None)
            status = existing.status.value
            return UploadOut(
                video_id=existing.id,
                job_id=job.id if job else "",
                status=status,
                deduplicated=True,
            )

        video = container.videos.create(
            video_id=stored.video_id,
            title=stored.title,
            original_name=stored.original_name,
            rel_path=str(Path("videos") / Path(stored.final_path).name),
            sha256=stored.sha256,
            size_bytes=stored.size_bytes,
            duration_s=stored.duration_s,
            width=stored.width,
            height=stored.height,
            fps=stored.fps,
            status=VideoStatus.QUEUED,
        )
        job = container.queue.submit(JobKind.INGEST, video.id, {"source": "upload"})
        container.audit.log(
            actor=client_key(request),
            action="video.upload",
            target=video.id,
            detail=f"{stored.original_name} ({stored.size_bytes}B)",
        )
        metrics.incr("uploads_total")
        return UploadOut(video_id=video.id, job_id=job.id, status=video.status.value)
    except Exception:
        Path(stored.final_path).unlink(missing_ok=True)
        raise


@router.post("/{video_id}/retry", response_model=UploadOut, status_code=202)
def retry_video(
    video_id: str,
    request: Request,
    _: None = Depends(require_write_key),
    container=Depends(get_container),
):
    video = container.videos.get(video_id)
    if video is None:
        raise NotFoundError("视频不存在")
    if video.status not in {VideoStatus.FAILED, VideoStatus.QUARANTINED}:
        raise ConflictError("只有失败的视频才能重试")
    container.videos.update_status(video_id, VideoStatus.QUEUED)
    job = container.queue.submit(JobKind.INGEST, video_id, {"source": "retry"})
    container.audit.log(actor=client_key(request), action="video.retry", target=video_id)
    return UploadOut(video_id=video_id, job_id=job.id, status=VideoStatus.QUEUED.value)


@router.post("/{video_id}/enrich", response_model=JobOut, status_code=202)
def enrich_video(
    video_id: str,
    request: Request,
    _: None = Depends(require_write_key),
    container=Depends(get_container),
):
    """触发 OCR/ASR 文本增强（后台任务）。"""
    video = container.videos.get(video_id)
    if video is None:
        raise NotFoundError("视频不存在")
    if video.status not in {VideoStatus.READY}:
        raise ConflictError("只有已入库的视频才能提取文本")
    job = container.queue.submit(JobKind.ENRICH, video_id, {"source": "api"})
    container.audit.log(actor=client_key(request), action="video.enrich", target=video_id)
    return job_out(job)


@router.get("/{video_id}/text")
def get_text(video_id: str, container=Depends(get_container)):
    """返回 OCR/ASR 结果（段落 + 时间戳）。"""
    if container.videos.get(video_id) is None:
        raise NotFoundError("视频不存在")
    payload = container.enrichment.load(video_id)
    if payload is None:
        raise NotFoundError("该视频还没有文本提取结果")
    return payload


@router.get("/{video_id}/similar")
def similar_videos(
    video_id: str,
    k: int = Query(6, ge=1, le=24),
    container=Depends(get_container),
):
    """与给定视频最相似的其他视频（视觉相似 + 共同概念解释）。"""
    if container.videos.get(video_id) is None:
        raise NotFoundError("视频不存在")
    return [hit_out(hit) for hit in container.retrieval.similar(video_id, k=k)]


@router.put("/{video_id}/tags", response_model=VideoOut)
def update_tags(
    video_id: str,
    payload: TagUpdateIn,
    request: Request,
    _: None = Depends(require_write_key),
    container=Depends(get_container),
):
    """人工标签：即时影响检索排序，不需要重训或重建索引。"""
    video = container.videos.get(video_id)
    if video is None:
        raise NotFoundError("视频不存在")
    if video.status not in {VideoStatus.READY}:
        raise ConflictError("只有已入库的视频才能编辑标签")
    tags: list[str] = []
    for concept_id in payload.concepts:
        if concept_id not in container.lexicon.index:
            raise ValidationError(
                f"未知概念：{concept_id}", hint="请从 /api/system/concepts 返回的概念中选择"
            )
        if concept_id not in tags:
            tags.append(concept_id)
    container.videos.set_manual_tags(video_id, tags)
    container.audit.log(
        actor=client_key(request),
        action="video.tags",
        target=video_id,
        detail=",".join(tags)[:400],
    )
    refreshed = container.videos.get(video_id)
    assert refreshed is not None
    return _video_out(container, refreshed)


@router.delete("/{video_id}", status_code=200)
def delete_video(
    video_id: str,
    request: Request,
    _: None = Depends(require_write_key),
    container=Depends(get_container),
):
    video = container.videos.get(video_id)
    if video is None:
        raise NotFoundError("视频不存在")
    source = (container.settings.data_dir / video.rel_path).resolve()
    # Publish the cached removal before deleting source artifacts. An index
    # write failure must not leave a READY row whose source is already gone.
    container.index.remove(video_id)
    if source.is_relative_to(container.settings.data_dir.resolve()):
        source.unlink(missing_ok=True)
    container.media.remove_artifacts(video_id)
    container.videos.delete(video_id)
    container.audit.log(actor=client_key(request), action="video.delete", target=video_id)
    metrics.incr("deletions_total")
    return {"ok": True, "video_id": video_id}


@router.get("/{video_id}/stream")
def stream_video(video_id: str, container=Depends(get_container)):
    video = container.videos.get(video_id)
    if video is None:
        raise NotFoundError("视频不存在")
    path = (container.settings.data_dir / video.rel_path).resolve()
    if not str(path).startswith(str(container.settings.data_dir.resolve())) or not path.exists():
        raise NotFoundError("视频文件缺失")
    suffix = path.suffix.lower()
    media_type = {
        ".mp4": "video/mp4",
        ".mov": "video/quicktime",
        ".webm": "video/webm",
        ".mkv": "video/x-matroska",
        ".avi": "video/x-msvideo",
    }.get(suffix, "application/octet-stream")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "public, max-age=3600"})


@router.get("/{video_id}/thumb/{index}")
def thumb(video_id: str, index: int, container=Depends(get_container)):
    path = container.settings.thumbs_dir / f"{video_id}_{max(0, min(index, 9))}.jpg"
    if not path.exists():
        fallback = container.settings.thumbs_dir / f"{video_id}_0.jpg"
        path = fallback if fallback.exists() else path
    if not path.exists():
        raise NotFoundError("缩略图不存在")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
