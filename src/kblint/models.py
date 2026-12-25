"""kblint 的核心数据模型（pydantic v2）。

所有规则、连接器、判官、报告模块共享这些模型；字段名与 JSON key 保持英文，
面向用户的文案由上层填写中文。
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1"

CATEGORIES = [
    "duplicate",
    "stale",
    "chunking",
    "noise",
    "metadata",
    "sensitive",
    "conflict",
]


class Severity(str, Enum):
    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"


class Status(str, Enum):
    CONFIRMED = "confirmed"
    UNVERIFIED = "unverified"
    DISMISSED = "dismissed"


class Issue(BaseModel):
    id: str = ""
    rule_id: str
    category: str
    severity: Severity
    status: Status = Status.CONFIRMED
    message: str
    suggestion: str = ""
    action: str = ""
    chunk_ids: list[str] = Field(default_factory=list)
    document_id: str | None = None
    document_title: str | None = None
    evidence: dict = Field(default_factory=dict)


class Chunk(BaseModel):
    id: str
    document_id: str
    text: str
    position: int = 0
    title: str | None = None
    source: str | None = None
    section: str | None = None
    page: int | str | None = None
    url: str | None = None
    date: str | None = None
    version: str | None = None
    metadata: dict = Field(default_factory=dict)


class Document(BaseModel):
    id: str
    title: str | None = None
    text: str
    chunks: list[Chunk] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict)
    available_fields: list[str] = Field(default_factory=list)


class Candidate(BaseModel):
    kind: Literal["conflict", "paraphrase"]
    a_chunk_id: str
    b_chunk_id: str
    a_snippet: str
    b_snippet: str
    a_value: str = ""
    b_value: str = ""
    similarity: float = 0.0
    involves_amount_or_date: bool = False


class JudgeMeta(BaseModel):
    enabled: bool = False
    model: str | None = None
    prompt_version: str = "v1"
    pairs_judged: int = 0
    pairs_failed: int = 0
    pairs_unreviewed: int = 0
    stale_judged: int = 0
    stale_failed: int = 0
    duration_s: float = 0.0
    cache_hits: int = 0


class RunStats(BaseModel):
    documents: int = 0
    chunks: int = 0
    confirmed: int = 0
    unverified: int = 0
    counts_by_severity: dict[str, int] = Field(default_factory=dict)
    counts_by_category: dict[str, int] = Field(default_factory=dict)
    candidate_pairs_total: int = 0
    candidate_pairs_listed: int = 0
    candidate_pairs_truncated: int = 0


class Report(BaseModel):
    schema_version: str = SCHEMA_VERSION
    tool_version: str
    source_label: str
    created_at: str
    score: int
    confirmed_penalty: float = 0.0
    unverified_penalty: float = 0.0
    category_scores: dict[str, int] = Field(default_factory=dict)
    issues: list[Issue] = Field(default_factory=list)
    stats: RunStats
    judge_meta: JudgeMeta
    gate_passed: bool | None = None
    gate_reasons: list[str] = Field(default_factory=list)
