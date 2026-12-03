"""检索接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ..core.errors import RateLimitError
from ..core.security import client_key, limiter
from ..domain.schemas import ConceptOut, HitOut, SearchOut
from .deps import get_container
from .serializers import hit_out

router = APIRouter(prefix="/api", tags=["search"])


def _to_schema(outcome) -> SearchOut:
    return SearchOut(
        query=outcome.query,
        normalized_query=outcome.normalized_query,
        mode=outcome.mode,
        alpha=round(outcome.alpha, 3),
        k=len(outcome.hits),
        took_ms=round(outcome.took_ms, 2),
        total_candidates=outcome.total_candidates,
        index_version=outcome.index_version,
        cached=outcome.cached,
        query_concepts=[ConceptOut(concept=c.concept, score=round(c.score, 4)) for c in outcome.query_concepts],
        notes=list(outcome.notes),
        results=[hit_out(hit) for hit in outcome.hits],
    )


@router.get("/search", response_model=SearchOut)
def search(
    request: Request,
    q: str = Query(..., min_length=1, max_length=200, description="自然语言描述，中英文均可"),
    k: int = Query(8, ge=1, le=48),
    mode: str = Query("two_stage", pattern="^(two_stage|single)$"),
    alpha: float | None = Query(None, ge=0.05, le=0.95, description="粗排权重；越大越偏向视频级分数"),
    container=Depends(get_container),
):
    retry_after = limiter.check(f"search:{client_key(request)}", container.settings.rate_search_per_min)
    if retry_after is not None:
        raise RateLimitError("搜索过于频繁，请稍后再试", details={"retry_after": retry_after})
    outcome = container.retrieval.search(q, k=k, mode=mode, alpha=alpha)
    return _to_schema(outcome)


@router.get("/search/similar/{video_id}", response_model=list[HitOut])
def similar(video_id: str, k: int = Query(6, ge=1, le=24), container=Depends(get_container)):
    hits = container.retrieval.similar(video_id, k=k)
    return [hit_out(hit) for hit in hits]