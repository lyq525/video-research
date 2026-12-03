"""HTTP 序列化：把领域对象转为对外 schema。

集中在一处，避免 search / videos 两个路由各自维护一份字段映射。
"""

from __future__ import annotations

from ..domain.models import SearchHit
from ..domain.schemas import ConceptOut, HitOut, JobOut, SignalOut


def concept_out(item) -> ConceptOut:
    return ConceptOut(concept=item.concept, score=round(float(item.score), 4))


def hit_out(hit: SearchHit) -> HitOut:
    return HitOut(
        video_id=hit.video_id,
        title=hit.title,
        score=round(hit.score, 4),
        coarse_score=round(hit.coarse_score, 4),
        fine_score=round(hit.fine_score, 4),
        duration_s=round(hit.duration_s, 2),
        thumb_url=hit.thumb_url,
        stream_url=hit.stream_url,
        best_frame_index=hit.best_frame_index,
        best_time_s=round(hit.best_time_s, 2),
        concepts=[concept_out(item) for item in hit.concepts],
        matched_concepts=[concept_out(item) for item in hit.matched_concepts],
        manual_tags=list(hit.manual_tags),
        text_score=round(hit.text_score, 4),
        signals=[SignalOut(name=item.name, value=item.value) for item in hit.signals],
        reasons=list(hit.reasons),
    )

def job_out(job) -> JobOut:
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
