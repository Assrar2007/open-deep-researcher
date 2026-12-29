"""Typed data contracts shared by the research workflow and API."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class ResearchBrief:
    question: str
    title: str
    scope: str
    depth: str
    date_from: str
    date_to: str
    source_types: list[str]
    subquestions: list[str]
    search_queries: list[str]


@dataclass
class Source:
    id: str
    url: str
    title: str
    publisher: str
    retrieved_at: str
    published_at: str
    excerpt: str
    search_score: float
    recency_score: float
    quality_score: float
    rank_score: float
    rank_factors: dict[str, float]
    queries: list[str] = field(default_factory=list)
    # Transparent caveats, e.g. "undated", "possible_injection". Never a credibility verdict.
    flags: list[str] = field(default_factory=list)


@dataclass
class Evidence:
    id: str
    source_id: str
    excerpt: str
    location: str
    query: str


@dataclass
class Citation:
    source_id: str
    quote: str


@dataclass
class Finding:
    heading: str
    claim: str
    context: str
    citations: list[Citation]


@dataclass
class Report:
    findings: list[Finding]
    disagreements: list[Finding]
    unanswered_questions: list[str]
    limitations: list[str]
    generated_at: str
    omitted_claims: int = 0


@dataclass
class RunState:
    id: str
    status: str
    stage: str
    message: str
    brief: ResearchBrief
    sources: list[Source] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    report: Report | None = None
    warnings: list[str] = field(default_factory=list)
    progress: dict[str, int] = field(
        default_factory=lambda: {"completed": 0, "total": 0}
    )
    error: str = ""
    created_at: str = ""
    updated_at: str = ""
    cancel_requested: bool = False
    # Observable run accounting (shown in the UI and used by evals).
    usage: dict[str, int] = field(
        default_factory=lambda: {
            "search_calls": 0,
            "failed_searches": 0,
            "model_calls": 0,
            "raw_results": 0,
            "duplicate_results": 0,
            "rejected_results": 0,
        }
    )

    def public_dict(self) -> dict[str, Any]:
        """Return API-safe state without internal cancellation controls."""
        payload = asdict(self)
        payload.pop("cancel_requested", None)
        return payload
