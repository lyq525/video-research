"""编码器端口（Port）。

可修改性/可集成性核心：上层只依赖这些 Protocol，
新增"CLIP 适配器""ONNX 适配器"或"云端适配器"时无需修改检索服务。
"""

from __future__ import annotations

from typing import Protocol, Sequence

import numpy as np

from ..domain.models import QueryEncoding


class FrameFeatureExtractorPort(Protocol):
    dim: int

    def extract_video(self, path: str, n_frames: int, **kwargs) -> tuple: ...


class EncoderPort(Protocol):
    name: str
    version: str
    concept_ids: list[str]

    def encode_frames(self, frame_features: np.ndarray) -> np.ndarray: ...

    def encode_video(self, frame_features: np.ndarray) -> np.ndarray: ...

    def encode_query(self, text: str) -> QueryEncoding: ...

    def explain(self, vector: np.ndarray, top: int = 4) -> list[tuple[str, float]]: ...


class TextEncoderPort(Protocol):
    def encode(self, text: str) -> QueryEncoding: ...


class VectorIndexPort(Protocol):
    def search(self, query: np.ndarray, k: int) -> tuple[list[float], list[int]]: ...