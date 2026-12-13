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
import threading
from dataclasses import replace
from typing import Iterable

import numpy as np

from ..config import Settings
from ..core.cache import TTLCache
from ..core.errors import ServiceUnavailableError, ValidationError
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
from .reranker import VectorRetriever, normalize_vectors

# 能耗估算：以 15W 的 CPU 封装功耗为保守估计（仅用于相对比较，不作为精确计量）
CPU_WATTS = 15.0

# 标题信号只在视觉不确定时生效，避免视觉已很确定时被标题噪声带偏。
# 阈值针对 L2 归一化后的视觉余弦分数。
TEXT_GATE_LOW = 0.45
TEXT_GATE_HIGH = 0.65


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
        self._snapshot_key = None
        self._snapshot = None
        self._snapshot_lock = threading.Lock()

    # ------------------------------------------------------------------ 检索
    def search(
        self,
        query: str,
        *,
        k: int | None = None,
        mode: str = "two_stage",
        alpha: float | None = None,
        use_cache: bool = True,
        candidate_k: int | None = None,
        rerank: bool | None = None,
        pure: bool = False,
    ) -> SearchOutcome:
        if not query or not query.strip():
            raise ValidationError("查询不能为空", hint="请输入一句自然语言描述")
        if len(query) > self.settings.max_query_len:
            raise ValidationError(
                f"查询过长（>{self.settings.max_query_len} 字符）", hint="请精简描述"
            )
        k = self.settings.default_top_k if k is None else k
        candidate_k = self.settings.candidate_k if candidate_k is None else candidate_k
        if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= self.settings.max_top_k:
            raise ValidationError(f"k 必须为 1 到 {self.settings.max_top_k} 的整数")
        if isinstance(candidate_k, bool) or not isinstance(candidate_k, int) or candidate_k < 1:
            raise ValidationError("candidate_k 必须为正整数")
        if mode not in {"single", "two_stage"}:
            raise ValidationError("mode 必须为 single 或 two_stage")
        if rerank is not None:
            mode = "two_stage" if rerank else "single"
        alpha_value = self.settings.alpha if alpha is None else alpha
        if not np.isfinite(alpha_value) or not 0 <= alpha_value <= 1:
            raise ValidationError("alpha 必须是 [0, 1] 内的有限数值")

        started = time.perf_counter()
        cpu_started = time.process_time()
        encoder = self.provider.require()
        is_openclip = getattr(encoder, "name", "") == "openclip"
        # The course OpenCLIP baseline uses only shared image/text embeddings.
        # Legacy concept/tag/ONNX projection signals belong to another space.
        pure = pure or is_openclip
        bundle = self.index.ensure_loaded()
        if bundle is None or bundle.size == 0:
            return self._empty(query, k, mode, alpha_value, started,
                               "索引为空，请先导入视频并建立 OpenCLIP 索引" if is_openclip else
                               "索引为空，请先导入视频并训练模型")

        if bundle.concept_ids != encoder.concept_ids or (
            (is_openclip or bundle.model_version) and bundle.model_version != encoder.meta.version
        ):
            raise ServiceUnavailableError("模型与索引不一致", hint="请使用当前模型重新建立索引")
        snapshot = self._vector_snapshot(bundle)
        feedback_rows = [] if pure else self.feedback.for_query(query, limit=30)
        feedback_key = hashlib.md5(
            repr([(row["video_id"], row["label"]) for row in feedback_rows]).encode()
        ).hexdigest()[:8]
        ready_videos = {video.id: video for video in self.videos.all_ready()}
        tag_key = hashlib.md5(
            repr(sorted((vid, tuple(v.manual_tags)) for vid, v in ready_videos.items() if v.manual_tags)).encode()
        ).hexdigest()[:8]
        clip_version = self.clip_signal.version if self.clip_signal is not None and not pure else ""
        cache_key = (
            " ".join((query if is_openclip else query.lower()).split()), k, mode, alpha_value, candidate_k, pure,
            bundle.version, feedback_key, tag_key, clip_version,
            tuple(sorted(ready_videos)), encoder.meta.version,
            getattr(encoder, "query_version", encoder.meta.version),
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
                return replace(cached, query=query, cached=True, took_ms=elapsed_ms)

        encoding = encoder.encode_query(query)
        try:
            qvec = normalize_vectors(encoding.vector)
        except ValueError as exc:
            raise ServiceUnavailableError("编码器返回了无效查询特征") from exc
        if qvec.shape != (snapshot.dim,):
            raise ServiceUnavailableError("查询特征维度与索引不一致", hint="请重新建立索引")
        if float(np.linalg.norm(qvec)) == 0.0:
            return self._empty(
                query, k, mode, alpha_value, started,
                "未能识别查询语义，请尝试更具体的描述（如“海边日落”“打篮球”）",
                encoding=encoding,
            )

        index_of = {video_id: i for i, video_id in enumerate(bundle.video_ids)}
        qvec = self._apply_feedback(qvec, feedback_rows, bundle, index_of, snapshot.videos)
        tag_bonus = (np.zeros(bundle.size, dtype=np.float32) if pure else
                     self._manual_tag_bonus(qvec, ready_videos, bundle, encoder.concept_ids))
        text_scores = np.zeros(bundle.size, dtype=np.float32) if pure else _text_scores(bundle, qvec)
        clip_scores = (
            self.clip_signal.scores(qvec, bundle.video_ids)
            if self.clip_signal is not None and not pure
            else np.zeros(bundle.size, dtype=np.float32)
        )
        # 候选集：视觉 Top-N ∪ 标题 Top-N ∪ CLIP Top-N ∪ 标签 Top-N。
        # 这样附加信号仍能"召回"视觉候选外的视频，而不是只能在 Top-N 内重排。
        visual_candidates = snapshot.search(
            qvec, top_k=candidate_k, candidate_k=candidate_k, rerank=False,
            alpha=1.0, eligible_ids=ready_videos,
        )
        visual_ids = {item.video_id for item in visual_candidates}
        if pure:
            candidate_ids = None
            total_candidates = min(len(set(bundle.video_ids) & ready_videos.keys()), max(k, candidate_k))
        else:
            candidate_ids = set(visual_ids)
            if self.settings.text_signal_weight > 0:
                candidate_ids.update(_top_signal_ids(text_scores, candidate_k, bundle.video_ids, ready_videos))
            if self.settings.clip_signal_weight > 0:
                candidate_ids.update(_top_signal_ids(clip_scores, candidate_k, bundle.video_ids, ready_videos))
            if self.settings.manual_tag_weight > 0 and np.any(tag_bonus > 0):
                candidate_ids.update(_top_signal_ids(tag_bonus, candidate_k, bundle.video_ids, ready_videos))
            total_candidates = len(candidate_ids)
        text_gate = np.ones(bundle.size, dtype=np.float32)
        if not pure and self.settings.text_signal_weight > 0 and candidate_ids:
            candidate_rows = [index_of[video_id] for video_id in candidate_ids if video_id in index_of]
            if candidate_rows:
                coarse_candidate = snapshot.videos[candidate_rows] @ qvec
                text_gate = np.zeros(bundle.size, dtype=np.float32)
                text_gate[candidate_rows] = np.clip(
                    (TEXT_GATE_HIGH - coarse_candidate) / (TEXT_GATE_HIGH - TEXT_GATE_LOW),
                    0.0,
                    1.0,
                ).astype(np.float32)
        bonus = (self.settings.manual_tag_weight * tag_bonus
            + self.settings.text_signal_weight * text_scores * text_gate
            + self.settings.clip_signal_weight * clip_scores
        )
        ranked = snapshot.search(qvec, top_k=k, candidate_k=candidate_k,
                                 rerank=mode == "two_stage", alpha=alpha_value,
                                 eligible_ids=ready_videos, bonuses=bonus,
                                 candidate_ids=candidate_ids)
        max_final = max((item.score for item in ranked if item.video_id in ready_videos), default=0.0)
        hits: list[SearchHit] = []
        for item in ranked:
            idx = item.row
            video_id = item.video_id
            video = ready_videos.get(video_id)
            if video is None:
                continue
            if item.score < self.settings.min_score:
                continue
            if item.best_frame_index >= 0:
                best_frame = item.best_frame_index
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
                coarse=item.coarse_score,
                fine=item.fine_score,
                title=float(text_scores[int(idx)]),
                manual=float(tag_bonus[int(idx)]),
                clip=float(clip_scores[int(idx)]),
                final=item.score,
            )
            reasons = build_search_reasons(
                matched,
                title_score=float(text_scores[int(idx)]),
                manual_tags=video.manual_tags,
                best_time_s=best_time,
                label=getattr(self.lexicon, "label", str),
                clip_score=float(clip_scores[int(idx)]),
            )
            hits.append(
                SearchHit(
                    video_id=video_id,
                    title=video.title,
                    score=item.score if is_openclip else (
                        max(0.0, min(1.0, item.score / max_final))
                        if max_final > 0
                        else 0.0
                    ),
                    coarse_score=item.coarse_score,
                    fine_score=item.fine_score,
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
        if mode == "two_stage" and any(item.best_frame_index < 0 for item in ranked):
            notes.append("部分视频无有效帧，使用视频级分数")
        if pure:
            notes.append("纯向量对照：已关闭标题、标签、Chinese-CLIP 概念投影附加分及反馈重排")
        if is_openclip:
            notes.append("OpenCLIP ViT-B/32；图文共享特征，英文直接编码，中文先在本地翻译")
        if feedback_rows:
            notes.append(f"已应用 {len(feedback_rows)} 条用户反馈")
        if not hits:
            notes.append("没有超过阈值的结果，可尝试降低 min_score 或更换描述")

        outcome = SearchOutcome(
            query=query,
            retrieval_query=encoding.encoded_text or query,
            normalized_query=" ".join(query.lower().split()),
            hits=hits,
            total_candidates=total_candidates,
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
        if use_cache:
            self.cache.set(cache_key, outcome)
        return outcome

    def _vector_snapshot(self, bundle: IndexBundle) -> VectorRetriever:
        key = (id(bundle), bundle.version, self.settings.enable_faiss)
        with self._snapshot_lock:
            if self._snapshot_key != key:
                try:
                    bundle.validate()
                    snapshot = VectorRetriever(bundle.video_ids, bundle.video_vecs, bundle.frame_vecs,
                                               backend="auto" if self.settings.enable_faiss else "numpy",
                                               faiss_index=bundle.faiss_index)
                except ValueError as exc:
                    raise ServiceUnavailableError("索引特征或 ID 映射不合法", hint="请重新建立索引") from exc
                self._snapshot = snapshot
                self._snapshot_key = key
            return self._snapshot

    def similar(self, video_id: str, k: int = 6) -> list[SearchHit]:
        encoder = self.provider.require()
        bundle = self.index.ensure_loaded()
        if bundle is None or bundle.size == 0:
            return []
        index_of = {vid: i for i, vid in enumerate(bundle.video_ids)}
        if video_id not in index_of:
            return []
        snapshot = self._vector_snapshot(bundle)
        base = snapshot.videos[index_of[video_id]]
        scores = snapshot.videos @ base
        order = sorted(range(bundle.size), key=lambda row: (-float(scores[row]), bundle.video_ids[row]))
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
                    reasons=build_similar_reasons(shared, score=score, label=getattr(self.lexicon, "label", str)),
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
        video_vectors: np.ndarray | None = None,
    ) -> np.ndarray:
        positives: list[np.ndarray] = []
        negatives: list[np.ndarray] = []
        for row in rows:
            idx = index_of.get(row["video_id"])
            if idx is None:
                continue
            vectors = bundle.video_vecs if video_vectors is None else video_vectors
            (positives if row["label"] > 0 else negatives).append(vectors[idx])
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
        return {"cache": self.cache.stats(),
                "vector_backend": self._snapshot.backend if self._snapshot is not None else "not_loaded"}


def _top_signal_ids(
    scores: np.ndarray,
    k: int,
    video_ids: list[str],
    ready_videos: dict,
) -> list[str]:
    """按附加信号取 Top-k，只返回已就绪且在索引中的视频。"""
    pairs = [
        (float(scores[index]), video_ids[index])
        for index in range(min(len(video_ids), len(scores)))
        if scores[index] > 0 and video_ids[index] in ready_videos
    ]
    pairs.sort(key=lambda item: (-item[0], item[1]))
    return [video_id for _, video_id in pairs[:k]]


def _text_scores(bundle: IndexBundle, query: np.ndarray) -> np.ndarray:
    """标题信号：索引中预计算的标题概念向量与查询的余弦相似度。"""
    if bundle.text_vecs is None or bundle.text_vecs.shape[0] != bundle.size:
        return np.zeros(bundle.size, dtype=np.float32)
    return (normalize_vectors(bundle.text_vecs) @ query).astype(np.float32)


def _top_concepts(vector: np.ndarray, concept_ids: list[str], top: int) -> list[ConceptScore]:
    if len(concept_ids) != len(vector):
        return []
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
    if len(concept_ids) != len(video_vec):
        return []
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
