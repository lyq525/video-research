"""本地双编码器：视觉特征 ↔ 概念空间 ↔ 文本查询。

训练目标（离线，一次）：
    X_video (视觉特征)  --PCA-->  (岭回归) --> 概念分布
    X_text  (字符 n-gram)        --> 概念分布
检索时两路映射到同一概念空间，用余弦相似度比较。
全部参数由本仓库数据训练得到，不加载任何外部大模型权重。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..domain.models import ConceptScore, QueryEncoding
from .text import CharNgramEncoder, Lexicon, TextModel, normalize_text

MODEL_FORMAT = 2


class ModelNotReadyError(RuntimeError):
    pass


def softmax(logits: np.ndarray, temperature: float = 0.12) -> np.ndarray:
    z = np.asarray(logits, dtype=np.float32).ravel() / max(1e-3, temperature)
    z = z - float(z.max())
    exp = np.exp(z)
    total = float(exp.sum())
    return exp / total if total > 0 else exp


@dataclass
class ModelMeta:
    version: str
    trained_at: str
    n_videos: int
    pca_dim: int
    feature_dim: int
    concept_ids: list[str]
    train_top1: float = 0.0
    train_top5: float = 0.0
    notes: str = ""

    def as_dict(self) -> dict:
        return {
            "version": self.version,
            "trained_at": self.trained_at,
            "n_videos": self.n_videos,
            "pca_dim": self.pca_dim,
            "feature_dim": self.feature_dim,
            "train_top1": round(self.train_top1, 4),
            "train_top5": round(self.train_top5, 4),
            "notes": self.notes,
            "encoder": "local-dual-encoder (handcrafted visual features + concept ridge)",
        }


class LocalDualEncoder:
    """线程安全（只读参数）的本地编码器。"""

    name = "local-dual-encoder"

    def __init__(
        self,
        model_path: Path | str,
        lexicon: Lexicon,
        temperature: float = 0.12,
        index_version: str = "",
    ) -> None:
        self.model_path = Path(model_path)
        self.lexicon = lexicon
        self.temperature = temperature
        self.index_version = index_version
        if not self.model_path.exists():
            raise ModelNotReadyError(
                "语义模型尚未训练。请先运行 python scripts/train_model.py 构建索引模型。"
            )
        data = np.load(self.model_path, allow_pickle=False)
        self.pca_mean = np.asarray(data["pca_mean"], dtype=np.float32)
        self.pca_components = np.asarray(data["pca_components"], dtype=np.float32)
        self.w_video = np.asarray(data["w_video"], dtype=np.float32)
        self.w_frame = np.asarray(data["w_frame"], dtype=np.float32)
        self.text_weights = np.asarray(data["text_weights"], dtype=np.float32)
        self.text_dim = int(data["text_dim"][0]) if "text_dim" in data else self.text_weights.shape[0]
        self.concept_ids = [str(x) for x in data["concept_ids"].tolist()]
        self.meta = ModelMeta(
            version=str(data["version"][0]) if "version" in data else "unknown",
            trained_at=str(data["trained_at"][0]) if "trained_at" in data else "",
            n_videos=int(data["n_videos"][0]) if "n_videos" in data else 0,
            pca_dim=int(self.pca_components.shape[0]),
            feature_dim=int(self.pca_mean.shape[0]),
            concept_ids=self.concept_ids,
            train_top1=float(data["train_top1"][0]) if "train_top1" in data else 0.0,
            train_top5=float(data["train_top5"][0]) if "train_top5" in data else 0.0,
            notes=str(data["notes"][0]) if "notes" in data else "",
        )
        if self.concept_ids != lexicon.concept_ids:
            # 词典演进后允许维度一致但顺序不同：以模型为准重排映射
            missing = [c for c in self.concept_ids if c not in lexicon.index]
            if missing:
                raise ModelNotReadyError(f"模型概念与词典不一致，缺少: {missing[:3]}")
        self.ngram = CharNgramEncoder(self.text_dim)
        self._text_model = TextModel(weights=self.text_weights, encoder=self.ngram)
        self._concept_index = {c: i for i, c in enumerate(self.concept_ids)}

    # ------------------------------------------------------------ 视觉编码
    def project(self, features: np.ndarray) -> np.ndarray:
        features = np.asarray(features, dtype=np.float32)
        if features.ndim == 1:
            features = features[None, :]
        if features.shape[1] != self.pca_mean.shape[0]:
            raise ValueError(
                f"特征维度不匹配: 期望 {self.pca_mean.shape[0]}，实际 {features.shape[1]}"
            )
        return (features - self.pca_mean) @ self.pca_components.T

    def encode_frames(self, features: np.ndarray) -> np.ndarray:
        pca = self.project(features)
        norms = np.linalg.norm(pca, axis=1, keepdims=True)
        pca = pca / np.maximum(norms, 1e-8)
        logits = pca @ self.w_frame
        return np.stack([softmax(row, self.temperature) for row in logits]).astype(np.float32)

    def encode_video(self, features: np.ndarray) -> np.ndarray:
        pca = self.project(features)
        norms = np.linalg.norm(pca, axis=1, keepdims=True)
        pca = pca / np.maximum(norms, 1e-8)
        video = pca.mean(axis=0)
        video = video / max(1e-8, float(np.linalg.norm(video)))
        logits = video @ self.w_video
        return softmax(logits, self.temperature)

    # ------------------------------------------------------------ 文本编码
    def encode_query(self, text: str) -> QueryEncoding:
        normalized = normalize_text(text)
        scores, terms = self.lexicon.match(text)
        lex_vec = self.lexicon.vector(scores)
        text_vec = self._text_model.predict(text)
        text_norm = float(np.linalg.norm(text_vec))
        if text_norm > 0:
            text_vec = text_vec / text_norm
        notes: list[str] = []
        if lex_vec.any() and text_vec.any():
            vector = 0.72 * lex_vec + 0.28 * text_vec
            method = "lexicon+ngram"
        elif lex_vec.any():
            vector = lex_vec
            method = "lexicon"
        elif text_vec.any():
            vector = text_vec
            method = "ngram"
            notes.append("词典未命中，使用字符 n-gram 兜底")
        else:
            return QueryEncoding(
                vector=np.zeros(len(self.concept_ids), dtype=np.float32),
                concepts=(),
                tokens=tuple(normalized.split()),
                method="empty",
                notes=("未能从查询中识别出概念，请尝试更具体的描述",),
            )
        norm = float(np.linalg.norm(vector))
        vector = vector / norm if norm > 0 else vector
        concepts = self.explain(vector, top=6)
        return QueryEncoding(
            vector=vector.astype(np.float32),
            concepts=tuple(concepts),
            tokens=tuple(normalized.split()),
            method=method,
            notes=tuple(notes),
        )

    def explain(self, vector: np.ndarray, top: int = 4) -> list[ConceptScore]:
        vec = np.asarray(vector, dtype=np.float32).ravel()
        if vec.size != len(self.concept_ids):
            return []
        order = np.argsort(-vec)[:top]
        return [
            ConceptScore(self.concept_ids[i], float(vec[i]))
            for i in order
            if float(vec[i]) > 0.02
        ]

    def concept_label(self, concept_id: str) -> str:
        return self.lexicon.label(concept_id)

    def info(self) -> dict:
        return {
            **self.meta.as_dict(),
            "temperature": self.temperature,
            "concepts": len(self.concept_ids),
            "model_bytes": self.model_path.stat().st_size if self.model_path.exists() else 0,
        }
