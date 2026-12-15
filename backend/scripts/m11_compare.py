"""Paired DeepSeek comparison on development inputs only. Never reads blind data."""
import argparse
import asyncio
from collections import Counter
from contextvars import ContextVar
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
from pathlib import Path

from app.agent.live.evaluator import CANDIDATE_VERSION, EVALUATOR_VERSION, EVALUATOR_SYSTEM, CANDIDATE_SYSTEM
from app.core.config import settings
from app.services import llm_service
from scripts.m11_deepseek import Meter, evaluate, summarize
from scripts.m11_replay import DATA

VERSIONS = (EVALUATOR_VERSION, CANDIDATE_VERSION)
_current = ContextVar("meter")


async def _before(request):
    await _current.get().before(request)


async def _after(response):
    await _current.get().after(response)


def development():
    raw = (DATA / "开发集.json").read_bytes()
    data = json.loads(raw)
    cases = data["cases"]
    if (data["status"] != "synthetic_unreviewed" or data["split"] != "development"
            or len(cases) != 36 or len({c["id"] for c in cases}) != 36
            or set(Counter(c["role"] for c in cases).values()) != {6}):
        raise ValueError("Expected the six-role synthetic development split")
    return cases, sha256(raw).hexdigest()


def stats(rows):
    summary = summarize(rows)
    summary["by_role"] = {}
    summary["by_category"] = {}
    for field in ("category", "role"):
        for key in sorted({r[field] for r in rows}):
            items = [r for r in rows if r[field] == key]
            summary["by_" + field][key] = [sum(r["match"] for r in items), len(items)]
    summary["verified_excerpts"] = sum(len(r["evidence"]) for r in rows if r["verified"])
    summary["guards"] = dict(Counter(r["guard"] for r in rows if r["guard"]))
    summary["probes"] = sum(bool(r["question"]) for r in rows)
    return summary


async def pair(case, reverse, guarded=False):
    result = {}
    for version in (VERSIONS[::-1] if reverse else VERSIONS):
        meter = Meter(2)
        token = _current.set(meter)
        try:
            row = await evaluate({**case, "version": version, "duration_minutes": 25, "mode": "full",
                                  "conservative_probes": guarded and version == CANDIDATE_VERSION,
                                  "style": "professional", "followups_used_on_root": 0,
                                  "followups_used_in_session": 0}, meter)
        finally:
            _current.reset(token)
        row["category"] = case["category"]
        result[version] = row
        if not meter.calls or any(c["status"] in (400,401,402,403,404,429) for c in meter.calls):
            break
    return result


async def compare(output, limit=36, guarded=False):
    cases, digest = development()
    if not 1 <= limit <= 36 or output.exists() or output.suffix != ".json":
        raise ValueError("Choose 1–36 development cases and a new JSON report")
    if not settings.deepseek_api_key or settings.deepseek_base_url.rstrip("/") not in (
            "https://api.deepseek.com", "https://api.deepseek.com/v1"):
        raise SystemExit("Official DeepSeek API configuration required")
    if not settings.m11_followups:
        raise SystemExit("Follow-ups are disabled")
    report = {"started": datetime.now(timezone(timedelta(hours=8))).isoformat(),
              "labels": "synthetic_unreviewed", "split": "development", "sample_sha256": digest,
              "prompt_sha256": {v: sha256(p.encode()).hexdigest() for v,p in
                                zip(VERSIONS, (EVALUATOR_SYSTEM, CANDIDATE_SYSTEM), strict=True)},
              "clarification": settings.m11_clarification, "model": settings.deepseek_model,
              "guarded": guarded, "max_calls": limit * 4, "limit": limit, "workers": 3, "rows": [], "summary": {}}
    output.parent.mkdir(exist_ok=True, parents=True)
    previous = settings.qwen_api_key
    try:
        settings.qwen_api_key = ""
        async with llm_service.llm_pool():
            client = llm_service._clients[asyncio.get_running_loop()]
            client.event_hooks["request"].append(_before)
            client.event_hooks["response"].append(_after)
            for i in range(0, limit, 3):
                batch = await asyncio.gather(*(pair(cases[j], j % 2, guarded) for j in range(i, min(i + 3, limit))))
                report["rows"].extend(batch)
                for v in VERSIONS:
                    rows = [p[v] for p in report["rows"] if v in p]
                    if rows:
                        report["summary"][v] = stats(rows)
                output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(len(report["rows"]), "pairs", {v: s["matched"] for v,s in report["summary"].items()}, flush=True)
                if (any(len(p) != 2 for p in batch)
                        or any(c["status"] in (400,401,402,403,404,429)
                               for p in batch for row in p.values() for c in row["calls"])
                        or all(row["estimate"] for p in batch for row in p.values())):
                    raise SystemExit("Stopped after errors. Partial results saved.")
    finally:
        settings.qwen_api_key = previous
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True, help="Allow paid DeepSeek requests")
    parser.add_argument("--limit", type=int, choices=range(1, 37), default=36)
    parser.add_argument("--guarded", action="store_true", help="Test the post-pilot coverage stop rule")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(compare(args.output, args.limit, args.guarded))
