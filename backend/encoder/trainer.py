"""可复用的训练组件：PCA、岭回归、视频/帧投影与交叉验证。

放进 `backend/encoder/` 而不是脚本里，是为了：
- 可测试性：训练逻辑可被单元测试直接调用；
- 可修改性：更换分类器只需改这一处；
- 可复现性：训练脚本与评测脚本共用同一套数学。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np

from .text import Lexicon

PARENT_WEIGHT = 0.35


def fit_pca(frames: np.ndarray, k: int = 128) -> tuple[np.ndarray, np.ndarray]:
    """随机化 PCA：只用小矩阵的 SVD，训练时间从数秒降到数十毫秒。

    对于 8 万维以下、数千样本的课程规模数据，随机化 SVD 与精确 SVD 的
    前 k 个主成分几乎一致，而代价低一个数量级（能源效率 + 可测试性）。
    """
    frames = np.asarray(frames, dtype=np.float32)
    mean = frames.mean(axis=0)
    X = frames - mean
    n, d = X.shape
    k = max(1, min(k, n, d))
    rng = np.random.default_rng(20260101)
    oversample = min(d, k + 20)
    omega = rng.standard_normal((d, oversample)).astype(np.float32)
    Y = X @ omega
    for _ in range(2):  # 幂迭代，提升子空间精度
        Y, _ = np.linalg.qr(Y)
        Y = X @ (X.T @ Y)
    Q, _ = np.linalg.qr(Y)
    B = Q.T @ X
    _, _, vt = np.linalg.svd(B, full_matrices=False)
    components = vt[:k]
    norms = np.linalg.norm(components, axis=1, keepdims=True)
    components = components / np.maximum(norms, 1e-8)
    return mean.astype(np.float32), components.astype(np.float32)


def project(frames: np.ndarray, mean: np.ndarray, components: np.ndarray) -> np.ndarray:
    frames = np.asarray(frames, dtype=np.float32)
    pca = (frames - mean) @ components.T
    norms = np.linalg.norm(pca, axis=1, keepdims=True)
    return (pca / np.maximum(norms, 1e-8)).astype(np.float32)


def video_embedding(frames: np.ndarray, mean: np.ndarray, components: np.ndarray) -> np.ndarray:
    pca = project(frames, mean, components)
    video = pca.mean(axis=0)
    return (video / max(1e-8, float(np.linalg.norm(video)))).astype(np.float32)


def concept_targets(lexicon: Lexicon, concept_ids: Sequence[str], label: str) -> np.ndarray:
    index = {cid: i for i, cid in enumerate(concept_ids)}
    target = np.zeros(len(concept_ids), dtype=np.float32)
    if label in index:
        target[index[label]] = 1.0
    concept = lexicon.by_id.get(label)
    if concept:
        for parent in concept.parents:
            if parent in index:
                target[index[parent]] = max(target[index[parent]], PARENT_WEIGHT)
    norm = float(np.linalg.norm(target))
    return target / norm if norm > 0 else target


def fit_ridge(X: np.ndarray, Y: np.ndarray, ridge: float = 1.0) -> np.ndarray:
    K = X @ X.T
    K.flat[:: K.shape[0] + 1] += ridge
    alpha = np.linalg.solve(K, Y)
    return (X.T @ alpha).astype(np.float32)


def softmax_rows(logits: np.ndarray, temperature: float) -> np.ndarray:
    z = np.asarray(logits, dtype=np.float32) / max(1e-3, temperature)
    z -= z.max(axis=1, keepdims=True)
    exp = np.exp(z)
    return exp / np.maximum(exp.sum(axis=1, keepdims=True), 1e-8)


@dataclass
class TrainedEncoder:
    mean: np.ndarray
    components: np.ndarray
    w_video: np.ndarray
    w_frame: np.ndarray
    concept_ids: list[str]
    pca_dim: int
    feature_dim: int
    train_top1: float
    train_top5: float
    n_videos: int


def train(
    items: Sequence[tuple[str, str, np.ndarray]],
    lexicon: Lexicon,
    *,
    pca_dim: int = 128,
    ridge_video: float = 1.0,
    ridge_frame: float = 1.0,
) -> TrainedEncoder:
    """items: [(video_id, label, frames)]，frames 形如 (T, D)。"""
    if len(items) < 4:
        raise ValueError("训练样本不足（至少 4 段带标签视频）")
    concept_ids = list(lexicon.concept_ids)
    frames = np.concatenate([item[2] for item in items], axis=0)
    mean, components = fit_pca(frames, pca_dim)

    X_video, X_frames, Y = [], [], []
    for _, label, frame_features in items:
        pca = project(frame_features, mean, components)
        video = pca.mean(axis=0)
        video /= max(1e-8, float(np.linalg.norm(video)))
        X_video.append(video)
        X_frames.append(pca)
        Y.append(concept_targets(lexicon, concept_ids, label))

    X_video = np.stack(X_video).astype(np.float32)
    Y = np.stack(Y).astype(np.float32)
    w_video = fit_ridge(X_video, Y, ridge_video)

    flat_frames = np.concatenate(X_frames, axis=0)
    flat_targets = np.repeat(Y, [len(f) for f in X_frames], axis=0)
    w_frame = fit_ridge(flat_frames, flat_targets, ridge_frame)

    primary = {cid: i for i, cid in enumerate(concept_ids)}
    scores = X_video @ w_video
    top1 = top5 = 0
    for row, (_, label, _) in enumerate(items):
        order = np.argsort(-scores[row])[:5]
        target = primary.get(label, -1)
        if target in order:
            top5 += 1
        if order[0] == target:
            top1 += 1
    n = max(1, len(items))
    return TrainedEncoder(
        mean=mean,
        components=components,
        w_video=w_video,
        w_frame=w_frame,
        concept_ids=concept_ids,
        pca_dim=int(components.shape[0]),
        feature_dim=int(mean.shape[0]),
        train_top1=top1 / n,
        train_top5=top5 / n,
        n_videos=len(items),
    )


def encode_video_with(encoder: TrainedEncoder, frames: np.ndarray, temperature: float = 0.12) -> np.ndarray:
    video = video_embedding(frames, encoder.mean, encoder.components)
    return softmax_rows((video @ encoder.w_video)[None, :], temperature)[0]


def encode_frames_with(encoder: TrainedEncoder, frames: np.ndarray, temperature: float = 0.12) -> np.ndarray:
    pca = project(frames, encoder.mean, encoder.components)
    return softmax_rows(pca @ encoder.w_frame, temperature)