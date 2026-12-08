"""编码器端口（Port）。

可修改性/可集成性核心：上层只依赖这些 Protocol，
新增"CLIP 适配器""ONNX 适配器"或"云端适配器"时无需修改检索服务。
"""

from __future__ import annotations

from typing import Protocol, Sequence

import numpy as np

from ..domain.models import QueryEncoding, ConceptScore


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


class EncoderVersionPort(Protocol):
    version: str  # model + preprocessing implementation + weight fingerprint


class ImageTextEncoderPort(Protocol):
    """A/B contract for the OpenCLIP path, distinct from concept encoders.

    Images arrive as OpenCV BGR arrays. Cached frame embeddings are (T, 512)
    float32 unit vectors; video is normalize(mean(unit_frames)). Query shares
    exactly the same model/version and dimension. concept_ids stays empty.
    """
    name: str
    dim: int
    concept_ids: list[str]
    meta: EncoderVersionPort

    def encode_images(self, frames: list[np.ndarray], batch_size: int = 8) -> np.ndarray: ...
    def encode_frames(self, features: np.ndarray) -> np.ndarray: ...
    def encode_video(self, features: np.ndarray) -> np.ndarray: ...
    def encode_query(self, text: str) -> QueryEncoding: ...
    def explain(self, vector: np.ndarray, top: int = 4) -> list[ConceptScore]: ...
