"""两阶段语义检索。

阶段一（粗排）：在视频级概念向量上做精确内积，取 Top-N 候选；
阶段二（精排）：对候选视频的每一帧计算相似度并取最大值，再与粗排分数线性融合。

性能战术：向量化 NumPy、候选集上限、查询缓存；
能源效率：默认只对少量候选做帧级精排，ECO 模式进一步减半；
可解释性：返回查询概念、视频概念与最佳匹配时刻，用户能看懂"为什么是它"。
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import replace
from typing import Iterable

import numpy as np

from ..config import Settings
from ..core.cache import TTLCache
from ..core.errors import ValidationError
from ..core.metrics import metrics
from ..domain.models import ConceptScore, SearchHit, SearchOutcome
from ..encoder.model import LocalDualEncoder
from ..encoder.text import Lexicon
from ..repository.feedback import FeedbackRepository
from ..repository.index_store import IndexBundle
from ..repository.videos import VideoRepository
from .explain import build_search_reasons, build_signals, build_similar_reasons
from .indexing import IndexService
from .model_provider import ModelProvider

# 能耗估算：以 15W 的 CPU 封装功耗为保守估计（仅用于相对比较，不作为精确计量）
CPU_WATTS = 15.0


class RetrievalService:
    def __init__(
        self,
        settings: Settings,
        videos: VideoRepository,
        feedback: FeedbackRepository,
        index: IndexService,
        provider: ModelProvider,
        lexicon: Lexicon,
        clip_signal=None,
    ) -> None:
        self.settings = settings
        self.videos = videos
        self.feedback = feedback
        self.index = index
        self.provider = provider
        self.lexicon = lexicon
        self.clip_signal = clip_signal
        self.cache = TTLCache(settings.query_cache_size, settings.query_cache_ttl_s)

    # ------------------------------------------------------------------ 检索
    def search(
        self,
        query: str,
        *,
        k: int | None = None,
        mode: str = "two_stage",
        alpha: float | None = None,
        use_cache: bool = True,
    ) -> SearchOutcome:
        if not query or not query.strip():
            raise ValidationError("查询不能为空", hint="请输入一句自然语言描述")
        if len(query) > self.settings.max_query_len:
            raise ValidationError(
                f"查询过长（>{self.settings.max_query_len} 字符）", hint="请精简描述"
            )
        k = min(max(1, k or self.settings.default_top_k), self.settings.max_top_k)
        mode = "single" if mode == "single" else "two_stage"
        alpha_value = self.settings.alpha if alpha is None else min(0.95, max(0.05, alpha))

        started = time.perf_counter()
        cpu_started = time.process_time()
        encoder = self.provider.require()
        bundle = self.index.ensure_loaded()
        if bundle is None or bundle.size == 0:
            return self._empty(query, k, mode, alpha_value, started, "索引为空，请先导入视频并训练模型")

        feedback_rows = self.feedback.for_query(query, limit=30)
        feedback_key = hashlib.md5(
            repr([(row["video_id"], row["label"]) for row in feedback_rows]).encode()
        ).hexdigest()[:8]
        ready_videos = {video.id: video for video in self.videos.all_ready()}
        tag_key = hashlib.md5(
            repr(sorted((vid, tuple(v.manual_tags)) for vid, v in ready_videos.items() if v.manual_tags)).encode()
        ).hexdigest()[:8]
        clip_version = self.clip_signal.version if self.clip_signal is not None else ""
        cache_key = (
            " ".join(query.lower().split()), k, mode, round(alpha_value, 3),
            bundle.version, feedback_key, tag_key, clip_version,
            round(self.settings.manual_tag_weight, 3), round(self.settings.text_signal_weight, 3),
            round(self.settings.clip_signal_weight, 3),
        )
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached is not None:
                metrics.incr("search_total")
                metrics.incr("search_cache_hits")
                elapsed_ms = (time.perf_counter() - started) * 1000
                metrics.observe("search_latency_seconds", elapsed_ms / 1000)
                return replace(cached, cached=True, took_ms=elapsed_ms)

        encoding = encoder.encode_query(query)
        qvec = encoding.vector
        if float(np.linalg.norm(qvec)) == 0.0:
            return self._empty(
                query, k, mode, alpha_value, started,
                "未能识别查询语义，请尝试更具体的描述（如“海边日落”“打篮球”）",
                encoding=encoding,
            )

        index_of = {video_id: i for i, video_id in enumerate(bundle.video_ids)}
        qvec = self._apply_feedback(qvec, feedback_rows, bundle, index_of)
        tag_bonus = self._manual_tag_bonus(qvec, ready_videos, bundle, encoder.concept_ids)
        text_scores = _text_scores(bundle, qvec)
        clip_scores = (
            self.clip_signal.scores(qvec, bundle.video_ids)
            if self.clip_signal is not None
            else np.zeros(bundle.size, dtype=np.float32)
        )
        scores = bundle.video_vecs @ qvec
        candidate_k = min(bundle.size, max(k, self.settings.candidate_k))
        order = np.argsort(-scores)[:candidate_k]

        fine_scores = np.zeros_like(scores)
        degraded = False
        if mode == "two_stage":
            try:
                for idx in order:
                    frames = bundle.frame_vecs[idx]
                    if frames.size:
                        fine_scores[idx] = float(np.max(frames @ qvec))
            except Exception:
                # 降级战术：精排阶段异常时退回单阶段，保证核心检索仍可用
                degraded = True
                fine_scores[:] = 0.0
        fused = scores.copy() if (mode == "single" or degraded) else (
            alpha_value * scores + (1.0 - alpha_value) * fine_scores
        )
        # 人工标签与标题信号作为独立信号叠加：纠错/元数据即时生效，不需要重训
        fused = (
            fused
            + self.settings.manual_tag_weight * tag_bonus
            + self.settings.text_signal_weight * text_scores
            + self.settings.clip_signal_weight * clip_scores
        )
        ranked = np.argsort(-fused)[:k]
        hits: list[SearchHit] = []
        for idx in ranked:
            video_id = bundle.video_ids[int(idx)]
            video = ready_videos.get(video_id)
            if video is None:
                continue
            if float(fused[idx]) < self.settings.min_score:
                continue
            frames = bundle.frame_vecs[int(idx)]
            if mode == "two_stage" and frames.size:
                frame_scores = frames @ qvec
                best_frame = int(np.argmax(frame_scores))
                best_time = float(bundle.frame_times[int(idx)][best_frame])
            else:
                best_frame = 0
                best_time = 0.0
            video_concepts = _top_concepts(bundle.video_vecs[int(idx)], encoder.concept_ids, 4)
            matched = _merge_manual_matches(
                _matched_concepts(qvec, bundle.video_vecs[int(idx)], encoder.concept_ids, 4),
                qvec,
                encoder.concept_ids,
                video.manual_tags,
            )
            signals = build_signals(
                coarse=float(scores[int(idx)]),
                fine=float(fine_scores[int(idx)]),
                title=float(text_scores[int(idx)]),
                manual=float(tag_bonus[int(idx)]),
                clip=float(clip_scores[int(idx)]),
                final=float(fused[int(idx)]),
            )
            reasons = build_search_reasons(
                matched,
                title_score=float(text_scores[int(idx)]),
                manual_tags=video.manual_tags,
                best_time_s=best_time,
                label=self.lexicon.label,
                clip_score=float(clip_scores[int(idx)]),
            )
            hits.append(
                SearchHit(
                    video_id=video_id,
                    title=video.title,
                    score=float(min(1.0, fused[idx])),
                    coarse_score=float(scores[int(idx)]),
                    fine_score=float(fine_scores[int(idx)]),
                    duration_s=video.duration_s,
                    thumb_url=f"/api/videos/{video_id}/thumb/1",
                    stream_url=f"/api/videos/{video_id}/stream",
                    best_frame_index=best_frame,
                    best_time_s=best_time,
                    concepts=tuple(video_concepts),
                    matched_concepts=tuple(matched),
                    manual_tags=tuple(video.manual_tags),
                    text_score=float(text_scores[int(idx)]),
                    signals=signals,
                    reasons=reasons,
                )
            )

        took_ms = (time.perf_counter() - started) * 1000
        cpu_s = time.process_time() - cpu_started
        notes: list[str] = list(encoding.notes)
        if degraded:
            notes.append("帧级精排暂不可用，已降级为视频级检索")
        if feedback_rows:
            notes.append(f"已应用 {len(feedback_rows)} 条用户反馈")
        if not hits:
            notes.append("没有超过阈值的结果，可尝试降低 min_score 或更换描述")

        outcome = SearchOutcome(
            query=query,
            normalized_query=" ".join(query.lower().split()),
            hits=hits,
            total_candidates=bundle.size,
            took_ms=took_ms,
            mode=mode,
            alpha=alpha_value,
            index_version=bundle.version,
            cached=False,
            query_concepts=encoding.concepts,
            notes=tuple(notes),
        )
        metrics.incr("search_total")
        metrics.observe("search_latency_seconds", took_ms / 1000.0)
        metrics.observe("search_cpu_seconds", cpu_s)
        metrics.incr("search_energy_joules", cpu_s * CPU_WATTS)
        metrics.gauge("last_search_ms", took_ms)
        self.cache.set(cache_key, outcome)
        return outcome

    def similar(self, video_id: str, k: int = 6) -> list[SearchHit]:
        encoder = self.provider.require()
        bundle = self.index.ensure_loaded()
        if bundle is None or bundle.size == 0:
            return []
        index_of = {vid: i for i, vid in enumerate(bundle.video_ids)}
        if video_id not in index_of:
            return []
        base = bundle.video_vecs[index_of[video_id]]
        scores = bundle.video_vecs @ base
        order = np.argsort(-scores)
        ready = {video.id: video for video in self.videos.all_ready()}
        hits: list[SearchHit] = []
        for idx in order:
            vid = bundle.video_ids[int(idx)]
            if vid == video_id or vid not in ready:
                continue
            video = ready[vid]
            score = float(scores[int(idx)])
            shared = _matched_concepts(base, bundle.video_vecs[int(idx)], encoder.concept_ids, 3)
            hits.append(
                SearchHit(
                    video_id=vid,
                    title=video.title,
                    score=score,
                    coarse_score=score,
                    fine_score=0.0,
                    duration_s=video.duration_s,
                    thumb_url=f"/api/videos/{vid}/thumb/1",
                    stream_url=f"/api/videos/{vid}/stream",
                    best_frame_index=0,
                    best_time_s=0.0,
                    concepts=tuple(_top_concepts(bundle.video_vecs[int(idx)], encoder.concept_ids, 4)),
                    matched_concepts=tuple(shared),
                    manual_tags=tuple(video.manual_tags),
                    text_score=0.0,
                    signals=build_signals(coarse=score, fine=0.0, title=0.0, manual=0.0, final=score),
                    reasons=build_similar_reasons(shared, score=score, label=self.lexicon.label),
                )
            )
            if len(hits) >= k:
                break
        return hits

    # ------------------------------------------------------------------ 内部
    def _manual_tag_bonus(
        self,
        qvec: np.ndarray,
        ready_videos: dict,
        bundle: IndexBundle,
        concept_ids: list[str],
    ) -> np.ndarray:
        """人工标签与查询概念的余弦重合度；只对已标注视频生效。"""
        bonus = np.zeros(bundle.size, dtype=np.float32)
        tagged = [video for video in ready_videos.values() if video.manual_tags]
        if not tagged:
            return bonus
        index_of = {video_id: i for i, video_id in enumerate(bundle.video_ids)}
        concept_index = {concept: i for i, concept in enumerate(concept_ids)}
        for video in tagged:
            position = index_of.get(video.id)
            if position is None:
                continue
            vector = np.zeros(len(concept_ids), dtype=np.float32)
            for tag in video.manual_tags:
                index = concept_index.get(tag)
                if index is not None:
                    vector[index] = 1.0
            norm = float(np.linalg.norm(vector))
            if norm > 0:
                bonus[position] = float((vector / norm) @ qvec)
        return bonus

    def _apply_feedback(
        self,
        qvec: np.ndarray,
        rows: Iterable[dict],
        bundle: IndexBundle,
        index_of: dict[str, int],
    ) -> np.ndarray:
        positives: list[np.ndarray] = []
        negatives: list[np.ndarray] = []
        for row in rows:
            idx = index_of.get(row["video_id"])
            if idx is None:
                continue
            (positives if row["label"] > 0 else negatives).append(bundle.video_vecs[idx])
        if not positives and not negatives:
            return qvec
        adjusted = qvec.astype(np.float32).copy()
        if positives:
            adjusted = adjusted + 0.30 * np.mean(np.stack(positives), axis=0)
        if negatives:
            adjusted = adjusted - 0.18 * np.mean(np.stack(negatives), axis=0)
        norm = float(np.linalg.norm(adjusted))
        return adjusted / norm if norm > 0 else qvec

    def _empty(
        self,
        query: str,
        k: int,
        mode: str,
        alpha: float,
        started: float,
        note: str,
        encoding=None,
    ) -> SearchOutcome:
        return SearchOutcome(
            query=query,
            normalized_query=" ".join(query.lower().split()),
            hits=[],
            total_candidates=0,
            took_ms=(time.perf_counter() - started) * 1000,
            mode=mode,
            alpha=alpha,
            index_version="",
            cached=False,
            query_concepts=encoding.concepts if encoding else (),
            notes=(note,),
        )

    def stats(self) -> dict:
        return {"cache": self.cache.stats()}


def _text_scores(bundle: IndexBundle, query: np.ndarray) -> np.ndarray:
    """标题信号：索引中预计算的标题概念向量与查询的余弦相似度。"""
    if bundle.text_vecs is None or bundle.text_vecs.shape[0] != bundle.size:
        return np.zeros(bundle.size, dtype=np.float32)
    return (bundle.text_vecs @ query).astype(np.float32)


def _top_concepts(vector: np.ndarray, concept_ids: list[str], top: int) -> list[ConceptScore]:
    order = np.argsort(-vector)[: top * 2]
    out: list[ConceptScore] = []
    for idx in order:
        score = float(vector[int(idx)])
        if score < 0.03:
            break
        out.append(ConceptScore(concept_ids[int(idx)], score))
        if len(out) >= top:
            break
    return out


def _merge_manual_matches(
    matched: list[ConceptScore],
    query_vec: np.ndarray,
    concept_ids: list[str],
    manual_tags: Iterable[str],
) -> list[ConceptScore]:
    if not manual_tags:
        return matched
    index = {concept: i for i, concept in enumerate(concept_ids)}
    merged = {item.concept: item for item in matched}
    for tag in manual_tags:
        position = index.get(tag)
        if position is None:
            continue
        score = max(0.35, float(query_vec[position]))
        if tag not in merged or merged[tag].score < score:
            merged[tag] = ConceptScore(tag, score)
    return sorted(merged.values(), key=lambda item: item.score, reverse=True)[:4]


def _matched_concepts(
    query_vec: np.ndarray, video_vec: np.ndarray, concept_ids: list[str], top: int
) -> list[ConceptScore]:
    product = query_vec * video_vec
    order = np.argsort(-product)[: top * 2]
    out: list[ConceptScore] = []
    for idx in order:
        value = float(product[int(idx)])
        if value < 0.01:
            break
        out.append(ConceptScore(concept_ids[int(idx)], value))
        if len(out) >= top:
            break
    return out