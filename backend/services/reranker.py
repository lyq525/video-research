"""Model-independent cosine retrieval; no encoder, database or downloads.

Rows are bound to video_ids for the lifetime of this snapshot. Zero frame rows
are padding, not observations (important when every real similarity is negative).
"""

from __future__ import annotations

from dataclasses import dataclass
from numbers import Integral
from typing import Iterable

import numpy as np


def normalize_vectors(values: np.ndarray) -> np.ndarray:
    """Copy into contiguous float32; keep zero rows for optional signals/padding."""
    array = np.array(values, dtype=np.float32, order="C", copy=True)
    if not np.isfinite(array).all():
        raise ValueError("vectors must be finite")
    norms = np.linalg.norm(array.astype(np.float64), axis=-1, keepdims=True)
    return np.ascontiguousarray(array / np.where(norms > 0, norms, 1), dtype=np.float32)


@dataclass(frozen=True)
class VectorHit:
    video_id: str
    row: int
    coarse_score: float
    fine_score: float
    score: float
    best_frame_index: int  # -1 means no valid frame or single-stage search


class VectorRetriever:
    """Exact IP coarse search + max-frame reranking for any shared dimension.

    backend='auto' uses FAISS IndexFlatIP when already installed, otherwise
    NumPy. Explicit backend='faiss' fails if unavailable; it never installs it.
    FAISS is derived from the persisted vectors and rebuilt once per snapshot.
    """

    def __init__(self, video_ids, video_vectors, frame_vectors, *, backend="auto", faiss_index=None):
        self.video_ids = tuple(video_ids)
        if any(not isinstance(vid, str) or not vid for vid in self.video_ids):
            raise ValueError("video_ids must be nonempty strings")
        if len(set(self.video_ids)) != len(self.video_ids):
            raise ValueError("duplicate video_id")
        self.videos = normalize_vectors(video_vectors)
        self.frames = normalize_vectors(frame_vectors)
        if self.videos.ndim != 2 or self.videos.shape[1] == 0:
            raise ValueError("video_vectors must have shape (N, D), D > 0")
        n, self.dim = self.videos.shape
        if len(self.video_ids) != n or self.frames.ndim != 3 or self.frames.shape[::2] != (n, self.dim):
            raise ValueError("video/frame rows and dimensions must match video_ids")
        if n and np.any(np.linalg.norm(self.videos, axis=1) == 0):
            raise ValueError("video vectors must be nonzero")
        self.valid_frames = np.any(self.frames != 0, axis=-1)
        if backend not in {"auto", "numpy", "faiss"}:
            raise ValueError("unknown vector backend")
        self.backend = "numpy"
        self._index = None
        if backend != "numpy":
            try:
                import faiss
            except ImportError:
                if backend == "faiss":
                    raise
            else:
                if faiss_index is not None:
                    if faiss_index.d != self.dim or faiss_index.ntotal != n:
                        raise ValueError("persisted FAISS shape does not match vectors")
                    self._index = faiss_index
                else:
                    self._index = faiss.IndexFlatIP(self.dim)
                    self._index.add(self.videos)
                self.backend = "faiss"

    def search(self, query, *, top_k=5, candidate_k=20, rerank=True, alpha=0.4,
               eligible_ids: Iterable[str] | None = None, bonuses=None,
               candidate_ids: Iterable[str] | None = None) -> list[VectorHit]:
        for name, value in (("top_k", top_k), ("candidate_k", candidate_k)):
            if isinstance(value, bool) or not isinstance(value, Integral) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if not np.isfinite(alpha) or not 0 <= alpha <= 1:
            raise ValueError("alpha must be finite and in [0, 1]")
        query = np.asarray(query)
        if query.shape == (1, self.dim):
            query = query[0]
        if query.shape != (self.dim,):
            raise ValueError("query dimension does not match index")
        q = normalize_vectors(query)
        if not np.any(q):
            return []
        allowed = set(self.video_ids) if eligible_ids is None else set(eligible_ids)
        eligible = np.array([vid in allowed for vid in self.video_ids], dtype=bool)
        bonus = np.zeros(len(self.video_ids), dtype=np.float32) if bonuses is None else np.asarray(bonuses)
        if bonus.shape != (len(self.video_ids),) or not np.isfinite(bonus).all():
            raise ValueError("bonuses must be finite and aligned with video_ids")

        pairs: list[tuple[int, float]] = []
        if candidate_ids is not None:
            # Candidate union supplied by the service (visual u title u CLIP u tags).
            # Its size is managed by the caller; do not silently shrink it here.
            selected = set(candidate_ids)
            rows = np.array(
                [index for index, video_id in enumerate(self.video_ids)
                 if video_id in selected and eligible[index]],
                dtype=np.int64,
            )
            if rows.size == 0:
                return []
            coarse_values = self.videos[rows] @ q
            pairs = [(int(row), float(value)) for row, value in zip(rows, coarse_values)]
        else:
            count = min(int(eligible.sum()), max(top_k, candidate_k))
            if not count:
                return []
            if self._index is None:
                scores = self.videos @ q
                rows = np.flatnonzero(eligible)
            else:
                # Include room for excluded IDs and one boundary tie probe.
                fetch = min(len(self.video_ids), count + int((~eligible).sum()) + 1)
                distances, positions = self._index.search(q[None, :], fetch)
                scores = np.full(len(self.video_ids), -np.inf, dtype=np.float32)
                scores[positions[0]] = distances[0]
                rows = positions[0][eligible[positions[0]]]
                # IndexFlatIP does not specify ordering among equal scores. Resolve
                # cutoff ties using the stable video ID, as the NumPy backend does.
                if len(rows) > count and scores[rows[count - 1]] == scores[rows[count]]:
                    scores = self.videos @ q
                    rows = np.flatnonzero(eligible)
            rows = sorted(rows, key=lambda row: (-float(scores[row]), self.video_ids[row]))[:count]
            pairs = [(int(row), float(scores[int(row)])) for row in rows]

        hits = []
        for row, coarse in pairs:
            fine, best = coarse, -1
            if rerank and self.valid_frames[row].any():
                similarities = self.frames[row] @ q
                similarities[~self.valid_frames[row]] = -np.inf
                best = int(np.argmax(similarities))
                fine = float(similarities[best])
            score = alpha * coarse + (1 - alpha) * fine if rerank else coarse
            hits.append(VectorHit(self.video_ids[row], int(row), coarse,
                                  fine if rerank else 0.0, score + float(bonus[row]), best))
        return sorted(hits, key=lambda hit: (-hit.score, hit.video_id))[:top_k]
