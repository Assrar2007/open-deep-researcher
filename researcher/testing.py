"""Deterministic fixture providers for TESTS and OFFLINE EVALUATION only.

They replay canned search results and build reports mechanically from the
supplied excerpts. Output from these providers is never research. The server
never uses them; only tests and ``evals/run_eval.py --mode offline`` do.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .providers import ProviderError

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "evals" / "fixtures"


class FixtureSearchProvider:
    """Replays ``evals/fixtures/search.json``. Entries may simulate errors."""

    def __init__(self, path: Path | None = None):
        self._entries = json.loads((path or FIXTURE_DIR / "search.json").read_text(encoding="utf-8"))
        self.calls = 0

    def search(self, query: str, max_results: int = 5, depth: str = "basic", timeout: float = 35) -> list[dict[str, Any]]:
        self.calls += 1
        lowered = query.lower()
        for entry in self._entries:
            if entry["match"] in lowered:
                if entry.get("error") == "rate_limit":
                    raise ProviderError("Provider rate limit reached (simulated fixture).", retryable=True)
                if entry.get("error") == "outage":
                    raise ProviderError("Could not reach the configured provider (simulated fixture).", retryable=True)
                return [dict(item) for item in entry["results"][:max_results]]
        return []


class FixtureModelProvider:
    """Builds briefs, gap checks and reports from the payload, without a model.

    ``bad_quote`` adds a claim whose quote is not in any excerpt, to prove the
    citation validator removes it.
    """

    def __init__(self, bad_quote: bool = False, follow_ups: list[str] | None = None):
        self.bad_quote = bad_quote
        self.follow_ups = follow_ups or []
        self.calls = 0

    def complete_json(self, system_prompt: str, user_payload: dict[str, Any], timeout: float = 35) -> dict[str, Any]:
        self.calls += 1
        if system_prompt.startswith("You plan research"):
            question = user_payload["request"]["question"]
            return {"title": question[:100], "scope": "", "subquestions": [question], "search_queries": [question]}
        if system_prompt.startswith("Assess"):
            return {"missing_topics": [], "follow_up_queries": self.follow_ups}
        sources = user_payload["sources"]
        findings = []
        for source in sources:
            first_sentence = re.split(r"(?<=[.!?])\s", source["excerpt"].strip(), maxsplit=1)[0]
            findings.append({
                "heading": source["title"][:60],
                "claim": f"{source['publisher']} reports: {first_sentence}",
                "citations": [{"source_id": source["id"], "quote": first_sentence}],
            })
        if self.bad_quote and sources:
            findings.append({
                "heading": "Fabricated",
                "claim": "An invented statistic.",
                "citations": [{"source_id": sources[0]["id"], "quote": "This sentence is not in any excerpt."}],
            })
        disagreements = []
        if len(sources) >= 2:
            disagreements.append({
                "heading": "Different conclusions",
                "claim": "The two sources reach different conclusions.",
                "citations": [
                    {"source_id": s["id"], "quote": re.split(r"(?<=[.!?])\s", s["excerpt"].strip(), maxsplit=1)[0]}
                    for s in sources[:2]
                ],
            })
        return {"findings": findings, "disagreements": disagreements, "unanswered_questions": ["What remains unmeasured?"]}
