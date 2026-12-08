"""检索反馈：用于在线 Rocchio 重排（本地学习，无外部服务）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..core.errors import NotFoundError
from ..core.security import client_key, require_write_key
from ..domain.schemas import FeedbackIn, FeedbackOut
from .deps import get_container

router = APIRouter(prefix="/api/feedback", tags=["feedback"])


@router.post("", response_model=FeedbackOut)
def add_feedback(
    payload: FeedbackIn,
    request: Request,
    _: None = Depends(require_write_key),
    container=Depends(get_container),
):
    if container.videos.get(payload.video_id) is None:
        raise NotFoundError("视频不存在")
    container.feedback.add(
        query=payload.query,
        video_id=payload.video_id,
        label=payload.label,
        rank=payload.rank,
    )
    container.audit.log(
        actor=client_key(request),
        action="feedback",
        target=payload.video_id,
        detail=f"{payload.label} for {payload.query[:40]}",
    )
    return FeedbackOut(
        ok=True,
        applied=container.settings.encoder_backend == "local",
        message=("反馈已保存供评估；OpenCLIP 纯向量基线不在线改变排序"
                 if container.settings.encoder_backend == "openclip" else
                 "感谢反馈：相同或相近查询的排序会即时调整"),
    )
