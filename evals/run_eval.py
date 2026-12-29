"""Run the evaluation set and write metrics. See evals/README.md for definitions.

    python evals/run_eval.py --mode offline            # fixtures, deterministic, no network
    python evals/run_eval.py --mode live --limit 2     # real providers: costs money, sends data

Offline results test pipeline mechanics only and are never research results.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from researcher.models import ResearchBrief  # noqa: E402
from researcher.providers import ResearchLimits, Settings  # noqa: E402
from researcher.workflow import ResearchRegistry, create_brief  # noqa: E402

TERMINAL = {"completed", "failed", "cancelled"}


def load(mode: str, limit: int | None) -> list[dict]:
    rows = [json.loads(line) for line in (ROOT / "dataset.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [row for row in rows if row["mode"] == mode]
    return rows[:limit] if limit else rows


def run_item(registry: ResearchRegistry, brief: ResearchBrief, max_seconds: int):
    run = registry.start(brief)
    deadline = time.monotonic() + max_seconds + 30
    while time.monotonic() < deadline:
        current = registry.get(run.id)
        if current.status in TERMINAL:
            return current
        time.sleep(0.05)
    registry.control(run.id, "cancel")
    return registry.get(run.id)


def metrics(item: dict, run, seconds: float) -> dict:
    report = run.report
    publishers = {s.publisher for s in run.sources}
    expected = item.get("expected_domains", [])
    findings = report.findings if report else []
    kept_claims = len(findings) + (len(report.disagreements) if report else 0)
    omitted = report.omitted_claims if report else 0
    usage = run.usage
    source_ids = {s.id for s in run.sources}
    cited = [c.source_id for f in (findings + (report.disagreements if report else [])) for c in f.citations]
    return {
        "id": item["id"],
        "status": run.status,
        "citation_resolution_rate": (sum(c in source_ids for c in cited) / len(cited)) if cited else None,
        "omitted_claim_rate": (omitted / (len(findings) + omitted)) if report and (len(findings) + omitted) else None,
        "claims_kept": kept_claims,
        "domain_recall": (sum(any(p == e or p.endswith("." + e) for p in publishers) for e in expected) / len(expected)) if expected else None,
        "duplicate_rate": (usage["duplicate_results"] / usage["raw_results"]) if usage["raw_results"] else 0.0,
        "sources": len(run.sources),
        "search_calls": usage["search_calls"],
        "failed_searches": usage["failed_searches"],
        "model_calls": usage["model_calls"],
        "runtime_s": round(seconds, 2),
        "failure_behaviour_ok": (run.status == "failed" and report is None) == item.get("expect_failure", False),
        "disagreement_found": bool(report and report.disagreements),
        "expect_disagreement": item.get("expect_disagreement", False),
        "warnings": run.warnings,
    }


def annotation_rows(item: dict, run) -> list[list[str]]:
    if not run.report:
        return []
    by_id = {s.id: s for s in run.sources}
    rows = []
    for finding in run.report.findings + run.report.disagreements:
        rows.append([
            item["id"], finding.claim,
            " | ".join(by_id[c.source_id].url for c in finding.citations if c.source_id in by_id),
            " | ".join(c.quote for c in finding.citations), "", "",
        ])
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--out", default=str(ROOT / "results"))
    args = parser.parse_args()

    if args.mode == "offline":
        from researcher.testing import FixtureModelProvider, FixtureSearchProvider

        search, model, limits = FixtureSearchProvider(), FixtureModelProvider(bad_quote=True), ResearchLimits()
    else:
        from researcher.providers import OpenAICompatibleProvider, TavilySearchProvider

        settings = Settings.from_env()
        if not (settings.search_configured and settings.model_configured):
            print("Live mode needs TAVILY_API_KEY and OPENAI_API_KEY (or a local model).", file=sys.stderr)
            return 2
        search = TavilySearchProvider(settings.tavily_api_key)
        model = OpenAICompatibleProvider(settings.model_api_key, settings.model_base_url, settings.model_name)
        limits = settings.limits

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    results, sheet = [], []
    for item in load(args.mode, args.limit):
        registry = ResearchRegistry(search, model, limits)
        started = time.monotonic()
        try:
            brief = create_brief({"question": item["question"], "scope": "", "depth": "balanced",
                                  "date_from": "", "date_to": "", "source_types": []}, model)
        except Exception as error:  # record and continue
            results.append({"id": item["id"], "crashed": f"brief: {type(error).__name__}: {error}"})
            continue
        run = run_item(registry, brief, limits.max_run_seconds)
        result = metrics(item, run, time.monotonic() - started)
        results.append(result)
        sheet += annotation_rows(item, run)
        print(json.dumps({k: v for k, v in result.items() if k != "warnings"}))

    def mean(key):
        values = [r[key] for r in results if isinstance(r.get(key), (int, float)) and not isinstance(r.get(key), bool)]
        return round(sum(values) / len(values), 3) if values else None

    summary = {
        "mode": args.mode,
        "label": "TEST FIXTURES - pipeline mechanics only, not research quality" if args.mode == "offline" else "LIVE providers",
        "n": len(results),
        "crashes": sum("crashed" in r for r in results),
        "failure_behaviour_ok": sum(bool(r.get("failure_behaviour_ok")) for r in results),
        **{f"mean_{k}": mean(k) for k in ["citation_resolution_rate", "omitted_claim_rate", "domain_recall",
                                           "duplicate_rate", "search_calls", "model_calls", "runtime_s"]},
        "items": results,
    }
    sheet_path = out_dir / f"{args.mode}-{stamp}-annotations.csv"
    with sheet_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["question_id", "claim", "cited_urls", "cited_quotes", "label(supported|partial|unsupported)", "notes"])
        writer.writerows(sheet)
    summary["annotation_sheet"] = str(sheet_path)
    path = out_dir / f"{args.mode}-{stamp}.json"
    path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "items"}, indent=2))
    return 0 if summary["crashes"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
