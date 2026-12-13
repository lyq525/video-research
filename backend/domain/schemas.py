"""HTTP 契约（Pydantic v2）。

对外 schema 与内部模型解耦：内部字段变化不会意外破坏 API 兼容性（可集成性）。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ConceptOut(BaseModel):
    concept: str
    score: float


class SignalOut(BaseModel):
    name: str
    value: float


class VideoOut(BaseModel):
    id: str
    title: str
    duration_s: float
    width: int
    height: int
    fps: float
    status: str
    error: str = ""
    thumb_url: str
    stream_url: str
    concepts: list[ConceptOut] = Field(default_factory=list)
    manual_tags: list[str] = Field(default_factory=list)
    text_status: str = ""
    created_at: str = ""


class VideoListOut(BaseModel):
    items: list[VideoOut]
    total: int
    page: int
    page_size: int


class UploadOut(BaseModel):
    video_id: str
    job_id: str
    status: str
    deduplicated: bool = False


class JobOut(BaseModel):
    id: str
    kind: str
    video_id: str | None
    status: str
    progress: float
    attempts: int
    max_attempts: int
    error: str = ""
    created_at: str = ""
    updated_at: str = ""
    finished_at: str = ""
    result: dict[str, Any] = Field(default_factory=dict)


class JobListOut(BaseModel):
    items: list[JobOut]


class HitOut(BaseModel):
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
    concepts: list[ConceptOut]
    matched_concepts: list[ConceptOut]
    manual_tags: list[str] = Field(default_factory=list)
    text_score: float = 0.0
    signals: list[SignalOut] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class SearchOut(BaseModel):
    query: str
    normalized_query: str
    retrieval_query: str = ""
    mode: str
    alpha: float
    k: int
    took_ms: float
    total_candidates: int
    index_version: str
    cached: bool
    query_concepts: list[ConceptOut]
    notes: list[str] = Field(default_factory=list)
    results: list[HitOut]


class TagUpdateIn(BaseModel):
    concepts: list[str] = Field(default_factory=list, max_length=12)


class FeedbackIn(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    video_id: str = Field(min_length=1, max_length=64)
    label: Literal["relevant", "irrelevant"]
    rank: int = 0


class FeedbackOut(BaseModel):
    ok: bool
    applied: bool
    message: str


class ConceptInfoOut(BaseModel):
    id: str
    label_zh: str
    label_en: str
    aliases: list[str]
    parents: list[str]


class HealthOut(BaseModel):
    status: Literal["ok", "degraded", "down"]
    ready: bool = True
    checks: dict[str, Any]
    version: str
    uptime_s: float


class StatsOut(BaseModel):
    videos: dict[str, int]
    index: dict[str, Any]
    jobs: dict[str, int]
    metrics: dict[str, Any]
    model: dict[str, Any]
    energy: dict[str, Any]
    feedback: dict[str, Any] = Field(default_factory=dict)
    disk: dict[str, Any] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)
