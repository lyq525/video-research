"""系统状态、指标与维护接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..core.security import client_key, require_write_key
from ..domain.schemas import ConceptInfoOut, HealthOut, StatsOut
from .deps import get_container

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/health", response_model=HealthOut)
def health(container=Depends(get_container)):
    data = container.system.health()
    return HealthOut(**data)


@router.get("/stats", response_model=StatsOut)
def stats(container=Depends(get_container)):
    return StatsOut(**container.system.stats())


@router.get("/concepts", response_model=list[ConceptInfoOut])
def concepts(container=Depends(get_container)):
    if container.settings.encoder_backend == "openclip":
        return []
    return [ConceptInfoOut(**item) for item in container.lexicon.info()]


@router.get("/examples")
def examples(container=Depends(get_container)):
    return {
        "groups": [
            {
                "label": "场景",
                "items": [
                    {"zh": "海边日落", "en": "sunset over the beach"},
                    {"zh": "雪山航拍", "en": "aerial view of snowy mountains"},
                    {"zh": "下着雨的城市街道", "en": "rainy city street"},
                    {"zh": "夜晚的城市车流", "en": "night city traffic"},
                ],
            },
            {
                "label": "动作",
                "items": [
                    {"zh": "一个人打羽毛球", "en": "a person playing badminton"},
                    {"zh": "篮球比赛中的跳投", "en": "a basketball game"},
                    {"zh": "冲浪者乘浪", "en": "a surfer riding a wave"},
                    {"zh": "在森林中跑步", "en": "running in the forest"},
                ],
            },
            {
                "label": "主体",
                "items": [
                    {"zh": "一只狗在草地上奔跑", "en": "a dog running on grass"},
                    {"zh": "厨师在厨房做饭", "en": "a chef cooking in the kitchen"},
                    {"zh": "咖啡师制作拿铁", "en": "a barista making latte"},
                    {"zh": "街头小吃摊", "en": "street food market"},
                ],
            },
        ],
        "tips": ("中英文描述均可；中文需要本地 OPUS-MT 翻译模型，英文直接检索" if container.settings.encoder_backend == "openclip"
                 else "支持中英文，可组合主体、场景与动作"),
    }


@router.get("/audit")
def audit(limit: int = 20, container=Depends(get_container)):
    return {"items": container.audit.recent(limit=min(limit, 100))}


@router.post("/maintenance/{action}")
def maintenance(
    action: str,
    request: Request,
    _: None = Depends(require_write_key),
    container=Depends(get_container),
):
    return container.system.maintenance(action, actor=client_key(request))
