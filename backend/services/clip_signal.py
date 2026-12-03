"""CLIP 视觉信号：Chinese-CLIP 图像塔 + 线性概念投影。

为什么不用 CLIP 文本塔做查询？
- ONNX 文本塔在本机导出的特征区分度不足（不同中文查询余弦 0.9+）；
- 图像塔 + 在 157 段语料上训练的 ridge 投影，5 折留出 Hit@1 0.755；
- 查询侧继续用现有中文概念编码器，索引仍是 42 维，检索主链路不变。

质量属性：
- 查询只做 42 维内积，无模型推理（性能/能源）；
- 投影/索引缺失时 available=False，融合权重自动为 0（可用性/降级）；
- 投影离线训练、索引离线构建（可部署性）；
- 模型文件本地、不执行远程代码（安全性）。
"""

from __future__ import annotations

import threading

import numpy as np

from ..config import Settings
from ..encoder.trainer import softmax_rows


class ClipSignal:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = threading.Lock()
        self._index = None
        self._error = ""

    @property
    def projection_path(self):
        return self.settings.data_dir / "clip" / "projection.npz"

    @property
    def available(self) -> bool:
        return self.settings.clip_index_path.exists() and self.projection_path.exists()

    @property
    def version(self) -> str:
        index = self._load()
        return str(index.get("version", "")) if index else ""

    @property
    def status(self) -> dict:
        index = self._load()
        return {
            "available": index is not None,
            "videos": int(len(index["video_ids"])) if index else 0,
            "version": str(index.get("version", "")) if index else "",
            "model": "chinese-clip-vit-b16-onnx + ridge",
            "error": self._error,
        }

    def _load(self):
        if self._index is not None:
            return self._index
        if not self.settings.clip_index_path.exists() or not self.projection_path.exists():
            return None
        with self._lock:
            if self._index is not None:
                return self._index
            try:
                with np.load(self.settings.clip_index_path, allow_pickle=False) as data:
                    ids = [str(item) for item in data["video_ids"].tolist()]
                    vectors = np.asarray(data["video_vecs"], dtype=np.float32)
                    version = str(data["version"][0]) if "version" in data else ""
                with np.load(self.projection_path, allow_pickle=False) as data:
                    weights = np.asarray(data["weights"], dtype=np.float32)
                    projection_version = str(data["version"][0]) if "version" in data else ""
                if vectors.ndim != 2 or weights.ndim != 2 or vectors.shape[1] != weights.shape[0]:
                    raise ValueError("clip index/projection shape mismatch")
                concepts = softmax_rows(vectors @ weights, 0.12).astype(np.float32)
                self._index = {
                    "video_ids": ids,
                    "concepts": concepts,
                    "position": {video_id: index for index, video_id in enumerate(ids)},
                    "version": version + "|" + projection_version,
                }
            except Exception as exc:
                self._error = type(exc).__name__ + ": " + str(exc)
                self._index = None
            return self._index

    def scores(self, query_vector: np.ndarray, video_ids: list[str]) -> np.ndarray:
        out = np.zeros(len(video_ids), dtype=np.float32)
        index = self._load()
        if index is None:
            return out
        vector = np.asarray(query_vector, dtype=np.float32).ravel()
        if vector.size != index["concepts"].shape[1]:
            return out
        norm = float(np.linalg.norm(vector))
        if norm == 0:
            return out
        vector = vector / norm
        positions = np.fromiter(
            (index["position"].get(video_id, -1) for video_id in video_ids),
            dtype=np.int64,
            count=len(video_ids),
        )
        valid = positions >= 0
        if valid.any():
            out[valid] = (index["concepts"][positions[valid]] @ vector).astype(np.float32)
        return out