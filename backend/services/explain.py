"""把检索分数翻译成用户能理解的理由。

单独成模块的原因：
- 可测试性：不依赖 FastAPI / NumPy 之外的状态；
- 可修改性：解释口径变化不影响排序；
- 可集成性：API 只需序列化 signals/reasons。
"""

from __future__ import annotations

from typing import Callable, Iterable

from ..domain.models import ConceptScore, ScoreSignal

SIGNAL_ORDER = ("coarse", "fine", "title", "manual", "final")


def build_signals(
    *, coarse: float, fine: float, title: float, manual: float, final: float, clip: float = 0.0
) -> tuple[ScoreSignal, ...]:
    return (
        ScoreSignal("coarse", round(float(coarse), 4)),
        ScoreSignal("fine", round(float(fine), 4)),
        ScoreSignal("title", round(float(title), 4)),
        ScoreSignal("manual", round(float(manual), 4)),
        ScoreSignal("clip", round(float(clip), 4)),
        ScoreSignal("final", round(float(final), 4)),
    )


def build_search_reasons(
    matched: Iterable[ConceptScore],
    *,
    title_score: float,
    manual_tags: Iterable[str],
    best_time_s: float,
    label: Callable[[str], str],
    clip_score: float = 0.0,
) -> tuple[str, ...]:
    reasons: list[str] = []
    matched_list = list(matched)[:3]
    if matched_list:
        reasons.append(
            "概念匹配：" + "、".join(f"{label(item.concept)} {item.score:.2f}" for item in matched_list)
        )
    if title_score >= 0.2:
        reasons.append(f"标题匹配 {title_score:.2f}")
    if clip_score >= 0.1:
        reasons.append(f"CLIP 语义 {clip_score:.2f}")
    tags = list(manual_tags)[:3]
    if tags:
        reasons.append("人工标签：" + "、".join(label(tag) for tag in tags))
    if best_time_s > 0.2:
        reasons.append(f"最佳匹配 {best_time_s:.1f}s")
    return tuple(reasons)


def build_similar_reasons(
    shared: Iterable[ConceptScore],
    *,
    score: float,
    label: Callable[[str], str],
) -> tuple[str, ...]:
    reasons: list[str] = []
    shared_list = list(shared)[:3]
    if shared_list:
        reasons.append("共同概念：" + "、".join(label(item.concept) for item in shared_list))
    reasons.append(f"视觉相似度 {score:.2f}")
    return tuple(reasons)