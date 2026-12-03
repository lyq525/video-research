"""标题/元数据信号：把视频标题投影到概念空间。

设计要点（质量属性）：
- 预计算：索引构建/入库时算一次，查询只做一次矩阵乘（性能/能源）；
- 可选：权重为 0 时完全退化为纯视觉检索（可修改性/渐进发布）；
- 容错：标题缺失、占位标题（mixkit-123）或编码异常时返回零向量（可用性）；
- 无副作用：标题只是数据，不执行、不拼接 SQL（安全性）。
"""

from __future__ import annotations

import re

import numpy as np

_PLACEHOLDER = re.compile(r"^(mixkit[-_ ]?\d+|vid_[0-9a-f]+|\d+|untitled|未命名视频?)$", re.IGNORECASE)


def encode_title(encoder, title: str, dim: int | None = None) -> np.ndarray:
    """把标题编码为概念向量；无法提供信号时返回零向量。"""
    size = dim or len(encoder.concept_ids)
    text = (title or "").strip()[:200]
    if len(text) < 4 or _PLACEHOLDER.match(text):
        return np.zeros(size, dtype=np.float32)
    try:
        vector = np.asarray(encoder.encode_query(text).vector, dtype=np.float32).ravel()
    except Exception:
        return np.zeros(size, dtype=np.float32)
    if vector.size != size or not np.isfinite(vector).all():
        return np.zeros(size, dtype=np.float32)
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm > 0 else np.zeros(size, dtype=np.float32)
