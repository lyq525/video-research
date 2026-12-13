"""领域模型。

刻意不依赖 FastAPI / SQLite / OpenCV：
- 可测试性：领域对象可直接在单元测试中构造；
- 可修改性：存储或 Web 框架替换时，领域层无需改动。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class VideoStatus(str, Enum):
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    READY = "READY"
    FAILED = "FAILED"
    QUARANTINED = "QUARANTINED"
    DELETED = "DELETED"


class JobStatus(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class JobKind(str, Enum):
    INGEST = "ingest"
    ENRICH = "enrich"
    REINDEX = "reindex"


@dataclass(frozen=True)
class ConceptScore:
    concept: str
    score: float

    def as_dict(self) -> dict[str, Any]:
        return {"concept": self.concept, "score": round(self.score, 4)}


@dataclass
class Video:
    id: str
    title: str
    original_name: str
    rel_path: str
    sha256: str
    size_bytes: int
    duration_s: float
    width: int
    height: int
    fps: float
    status: VideoStatus
    label: str = ""
    manual_tags: list[str] = field(default_factory=list)
    text_status: str = ""
    error: str = ""
    created_at: str = ""
    updated_at: str = ""
    ready_at: str = ""
    concepts: list[ConceptScore] = field(default_factory=list)

    @property
    def is_ready(self) -> bool:
        return self.status == VideoStatus.READY


@dataclass
class Job:
    id: str
    kind: JobKind
    video_id: str | None
    status: JobStatus
    progress: float = 0.0
    attempts: int = 0
    max_attempts: int = 3
    error: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
    started_at: str = ""
    finished_at: str = ""
    heartbeat_at: str = ""
    next_run_at: float = 0.0


@dataclass(frozen=True)
class QueryEncoding:
    """查询的语义表示：概念空间向量 + 可解释的命中依据。"""

    vector: Any  # np.ndarray，避免领域层强依赖 numpy 类型注解
    concepts: tuple[ConceptScore, ...]
    tokens: tuple[str, ...]
    method: str
    notes: tuple[str, ...] = ()
    encoded_text: str = ""


@dataclass(frozen=True)
class ScoreSignal:
    """一个可解释的分数来源（粗排/精排/标题/人工标签/最终）。"""

    name: str
    value: float


@dataclass(frozen=True)
class SearchHit:
    video_id: str
    title: str
    score: float
    coarse_score: float
    fine_score: float
    duration_s: float
    thumb_url: str
    stream_url: str
    best_frame_index: int
    best_time_s: float
    concepts: tuple[ConceptScore, ...]
    matched_concepts: tuple[ConceptScore, ...]
    manual_tags: tuple[str, ...] = ()
    text_score: float = 0.0
    signals: tuple[ScoreSignal, ...] = ()
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class SearchOutcome:
    query: str
    normalized_query: str
    hits: list[SearchHit]
    total_candidates: int
    took_ms: float
    mode: str
    alpha: float
    index_version: str
    cached: bool
    query_concepts: tuple[ConceptScore, ...]
    notes: tuple[str, ...] = ()
    retrieval_query: str = ""
