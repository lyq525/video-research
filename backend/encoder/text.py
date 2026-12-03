"""文本侧编码：双语概念词典 + 字符 n-gram 投影。

不依赖任何预训练语言模型：
- 词典负责精确、可解释的概念命中（中英文别名、同义词、上下位关系）；
- 字符 n-gram + 岭回归负责词形变化、拼写差异与词典未覆盖表达；
- 两者线性融合，输出概念空间中的查询向量。
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np

_CJK = re.compile(r"[\u3400-\u9fff]")
_LATIN_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_PUNCT = re.compile(r"[^0-9a-z\u3400-\u9fff]+")

STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "to", "with", "and", "or", "for",
    "video", "videos", "clip", "clips", "footage", "scene", "show", "showing",
    "some", "this", "that", "is", "are", "be", "it", "its", "there", "here", "where",
    "的", "视频", "画面", "片段", "一个", "一些", "正在", "有关", "关于",
}


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").strip().lower()
    text = _PUNCT.sub(" ", text)
    return " ".join(text.split())


@dataclass(frozen=True)
class ConceptDef:
    id: str
    zh: str
    en: str
    aliases: tuple[str, ...]
    parents: tuple[str, ...]
    color: str = "#64748b"
    description: str = ""

    @property
    def label(self) -> str:
        return f"{self.zh} / {self.en}"


class Lexicon:
    """概念本体与查询匹配器。"""

    def __init__(self, path: Path | str) -> None:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.version = int(data.get("version", 1))
        self.defs: list[ConceptDef] = []
        for item in data["concepts"]:
            aliases = tuple(dict.fromkeys([a for a in item.get("aliases", []) if a.strip()]))
            self.defs.append(
                ConceptDef(
                    id=item["id"],
                    zh=item.get("zh", item["id"]),
                    en=item.get("en", item["id"]),
                    aliases=aliases,
                    parents=tuple(item.get("parents", [])),
                    color=item.get("color", "#64748b"),
                    description=item.get("description", ""),
                )
            )
        self.by_id = {d.id: d for d in self.defs}
        self.concept_ids = [d.id for d in self.defs]
        self.index = {i: idx for idx, i in enumerate(self.concept_ids)}
        self._build_alias_index()

    # ---------------------------------------------------------------- 构建
    def _build_alias_index(self) -> None:
        df: dict[str, int] = {}
        for concept in self.defs:
            seen = {normalize_text(alias) for alias in concept.aliases}
            seen.discard("")
            for alias in seen:
                df[alias] = df.get(alias, 0) + 1
        total = max(1, len(self.defs))
        self._alias_records: list[tuple[str, str, bool, float]] = []
        for concept in self.defs:
            for alias in concept.aliases:
                norm = normalize_text(alias)
                if not norm or norm in STOPWORDS:
                    continue
                weight = 1.0 + math.log((total + 1) / (df.get(norm, 1) + 1))
                is_cjk = bool(_CJK.search(norm))
                if " " in norm:
                    weight *= 1.15
                self._alias_records.append((norm, concept.id, is_cjk, weight))

    # ---------------------------------------------------------------- 匹配
    def match(self, text: str, *, top: int = 8) -> tuple[dict[str, float], dict[str, list[str]]]:
        normalized = normalize_text(text)
        if not normalized:
            return {}, {}
        tokens = set(_LATIN_TOKEN.findall(normalized))
        padded = f" {normalized} "
        scores: dict[str, float] = {}
        matched_terms: dict[str, list[str]] = {}
        for alias, concept_id, is_cjk, weight in self._alias_records:
            hit = False
            if is_cjk:
                hit = alias in normalized
            elif " " in alias:
                hit = f" {alias} " in padded
            else:
                hit = alias in tokens
            if not hit:
                continue
            scores[concept_id] = scores.get(concept_id, 0.0) + weight
            matched_terms.setdefault(concept_id, [])
            if alias not in matched_terms[concept_id]:
                matched_terms[concept_id].append(alias)

        # 一次父概念传播：让"海边"也能召回户外/自然类视频
        expanded: dict[str, float] = dict(scores)
        for concept_id, score in scores.items():
            concept = self.by_id.get(concept_id)
            if not concept:
                continue
            for parent in concept.parents:
                if parent in expanded:
                    continue
                expanded[parent] = max(expanded.get(parent, 0.0), score * 0.42)

        if not expanded:
            return {}, {}
        ordered = sorted(expanded.items(), key=lambda kv: kv[1], reverse=True)[:top]
        return dict(ordered), matched_terms

    def vector(self, scores: dict[str, float]) -> np.ndarray:
        vec = np.zeros(len(self.defs), dtype=np.float32)
        for concept_id, score in scores.items():
            idx = self.index.get(concept_id)
            if idx is not None:
                vec[idx] = score
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm > 0 else vec

    def label(self, concept_id: str) -> str:
        concept = self.by_id.get(concept_id)
        return concept.zh if concept else concept_id

    def info(self) -> list[dict]:
        return [
            {
                "id": c.id,
                "label_zh": c.zh,
                "label_en": c.en,
                "aliases": list(c.aliases),
                "parents": list(c.parents),
                "color": c.color,
                "description": c.description,
            }
            for c in self.defs
        ]

    def template_queries(self) -> Iterable[tuple[str, list[str]]]:
        """为文本投影模型生成弱监督样本（概念名 + 别名 + 模板）。"""
        for concept in self.defs:
            names = [concept.zh, concept.en, *concept.aliases]
            for name in names:
                yield name, [concept.id]
            for name in (concept.zh, concept.en):
                yield f"一段关于{name}的视频", [concept.id]
                yield f"a video of {name}", [concept.id]
                yield f"{name} 画面", [concept.id]
                yield f"{name} footage clip", [concept.id]


class CharNgramEncoder:
    """字符 n-gram 哈希编码（无需词表，跨中英文、抗拼写噪声）。"""

    def __init__(self, dim: int = 1 << 14) -> None:
        self.dim = dim

    def encode(self, text: str) -> np.ndarray:
        normalized = f" {normalize_text(text)} "
        if not normalized.strip():
            return np.zeros(self.dim, dtype=np.float32)
        counts: dict[int, float] = {}
        for n in (2, 3, 4):
            for i in range(0, max(0, len(normalized) - n + 1)):
                gram = normalized[i : i + n]
                if gram.strip() == "":
                    continue
                code = zlib.crc32(gram.encode("utf-8")) % self.dim
                counts[code] = counts.get(code, 0.0) + 1.0
        vec = np.zeros(self.dim, dtype=np.float32)
        for code, count in counts.items():
            vec[code] = 1.0 + math.log(count)
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm > 0 else vec


@dataclass
class TextModel:
    """字符 n-gram 到概念空间的岭回归投影。"""

    weights: np.ndarray  # (ngram_dim, C)
    encoder: CharNgramEncoder

    def predict(self, text: str) -> np.ndarray:
        x = self.encoder.encode(text)
        # 稀疏化：只对非零 n-gram 做投影（16384 维全乘是浪费）
        nonzero = np.nonzero(x)[0]
        if nonzero.size == 0:
            return np.zeros(self.weights.shape[1], dtype=np.float32)
        logits = x[nonzero] @ self.weights[nonzero]
        return np.maximum(logits, 0.0)

    @classmethod
    def train(
        cls,
        pairs: list[tuple[str, np.ndarray]],
        dim: int = 1 << 14,
        ridge: float = 1.0,
    ) -> "TextModel":
        encoder = CharNgramEncoder(dim)
        X = np.stack([encoder.encode(text) for text, _ in pairs]).astype(np.float32)
        Y = np.stack([target for _, target in pairs]).astype(np.float32)
        # 原空间维度过高，使用对偶形式求解 (K = X X^T)
        K = X @ X.T
        K.flat[:: K.shape[0] + 1] += ridge
        alpha = np.linalg.solve(K, Y)
        weights = X.T @ alpha
        return cls(weights=weights.astype(np.float32), encoder=encoder)