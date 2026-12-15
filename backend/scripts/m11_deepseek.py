"""Opt-in DeepSeek pilot on the bundled synthetic data only. Run from backend/."""
import argparse
import asyncio
import hashlib
import json
from datetime import datetime, timezone, timedelta
from math import ceil
from pathlib import Path
from time import perf_counter

from app.agent.evidence import verified
from app.agent.live.agent import LiveAgent
from app.agent.live.evaluator import EVALUATOR_VERSION
from app.agent.live.facts import reconcile
from app.agent.live.scoped_facts import reconcile as reconcile_scoped
from app.agent.live.followup_policy import decide
from app.agent.scoring import STAGES
from app.core.config import settings
from app.models.interview import (
    AnswerRecord, InterviewContext, InterviewStatus, QuestionLink, RoleEnum, Turn,
)
from app.services import llm_service
from app.services.training import practice_item
from scripts.m11_replay import DATA


def samples():
    source = (DATA / "试评样例.json").read_bytes()
    data = json.loads(source)
    if data["status"] != "synthetic_unreviewed" or len(data["cases"]) != 12:
        raise ValueError("Expected the 12 synthetic pilot cases")
    return [{**data["defaults"], **case} for case in data["cases"]], hashlib.sha256(source).hexdigest()


def prepare(case, agent):
    item = practice_item(case["bank_id"])
    if not item or item.role != case["role"]:
        raise ValueError("Unexpected bank item")
    ctx = InterviewContext(session_id="pilot-" + case["id"], status=InterviewStatus.LIVE,
                           target_position=item.role, current_phase=item.phase, current_bank_id=item.id,
                           current_question_id=case["id"], duration_minutes=case["duration_minutes"],
                           interviewer_style=case["style"], clarification_mode=settings.m11_clarification,
                           followups_enabled=settings.m11_followups,
                           focus_question_id=item.id if case["mode"] == "single" else "")
    ctx.adaptive_state = agent._init_adaptive_state(ctx)
    ctx.adaptive_state.current_topic = item.skill

    def prior(qid, text, answer, root="", index=0):
        ctx.answer_records.append(AnswerRecord(
            question_id=qid, question_text=text, candidate_answer=answer, answer_summary="",
            dimension=STAGES[item.phase][0], phase=item.phase, root_question_id=root or qid,
            follow_up_index=index))

    if case.get("prior_answer"):
        prior("prior", "请说明此前的指标口径。", case["prior_answer"])
    # OPS01 has a budget fixture, not a full transcript. Never invent scored answers.
    used = case["followups_used_on_root"]
    if used != case["followups_used_in_session"]:
        raise ValueError("Unsupported fixture")
    if used:
        prior("root", item.text, "")
        for n in range(1, used):
            prior(f"child-{n}", "此前追问（仅模拟额度）", "", "root", n)
        ctx.pending = QuestionLink(root_question_id="root", follow_up_index=used,
                                   parent_question_id=f"child-{used-1}" if used > 1 else "root")
        ctx.current_bank_id = ""
    ctx.phase_answers = ctx.answered_questions = len(ctx.answer_records)
    for role, content in [(RoleEnum.INTERVIEWER, item.text), (RoleEnum.CANDIDATE, case["answer"])]:
        ctx.transcript.append(Turn(role=role, phase=item.phase, content=content,
                                   question_id=ctx.current_question_id))
    return ctx


class Meter:
    def __init__(self, limit):
        self.limit = limit
        self.calls = []

    async def before(self, request):
        if str(request.url) not in ("https://api.deepseek.com/chat/completions",
                                     "https://api.deepseek.com/v1/chat/completions"):
            raise ValueError("Unexpected endpoint")
        if len(self.calls) >= self.limit:
            raise RuntimeError("Call limit reached")
        self.calls.append({"status": None})
        self.start = perf_counter()

    async def after(self, response):
        call = self.calls[-1]
        call["status"] = response.status_code
        await response.aread()
        call["ms"] = round((perf_counter() - self.start) * 1000)
        if not response.is_success:
            return
        payload = response.json()
        usage = payload.get("usage") or {}
        call["model"] = payload.get("model")
        for key in ("prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens", "total_tokens"):
            call[key] = usage.get(key)


async def evaluate(case, meter):
    agent = LiveAgent()
    ctx = prepare(case, agent)
    ctx.evaluator_version = case.get("version", EVALUATOR_VERSION)
    ctx.conservative_probes = case.get("conservative_probes", False)
    before = len(meter.calls)
    start = perf_counter()
    reply = await agent.on_candidate_message(ctx, case["answer"])
    ms = round((perf_counter() - start) * 1000)
    decision, record = ctx.decisions[-1], ctx.answer_records[-1]
    # Replay only the policy switch locally. No second completion or fabricated response.
    alternative = decision.action
    if decision.conflict_question_id and ctx.clarification_mode == "observe":
        copy = ctx.model_copy(deep=True)
        copy.clarification_mode = "on"
        matcher = reconcile_scoped if ctx.evaluator_version == "turn-v3" else reconcile
        conflict, correction = matcher(copy.answer_records)
        alternative = decide(copy, copy.last_evaluation,
                             agent._phase_limit(copy, record.phase) - copy.phase_answers,
                             conflict=conflict, correction=correction).action
    expected = case["expected"]["action"]
    formal = not record.is_estimate
    return {
        "id": case["id"], "role": case["role"], "bank_id": case["bank_id"],
        "issue": ctx.last_evaluation.issue, "version": record.prompt_version,
        "expected": expected, "suggested": decision.suggested if formal else None,
        "action": decision.action, "match": decision.action == expected,
        "clarification_on": alternative, "reason": decision.reason,
        "guard": decision.rejection, "objective": decision.objective,
        "question": reply.content if ctx.pending.follow_up_index and reply.question_id else None,
        "score": record.draft_score if formal else None, "estimate": record.is_estimate,
        "fallback_reason": record.fallback_reason, "gap": record.gap,
        "evidence": record.evidence,
        "verified": bool(record.evidence) and all(verified(record, q) for q in record.evidence),
        "target_cited": any(case["quote"] in q for q in record.evidence),
        "ms": ms, "calls": meter.calls[before:],
    }


def summarize(rows):
    times = sorted(row["ms"] for row in rows)
    calls = [c for r in rows for c in r["calls"]]
    formal = [r for r in rows if not r["estimate"]]
    return {
        "cases": len(rows), "formal": len(formal), "estimates": len(rows) - len(formal),
        "matched": sum(r["match"] for r in rows),
        "matched_formal": sum(r["match"] for r in formal),
        "verified_formal": sum(r["verified"] for r in formal),
        "target_cited": sum(r["target_cited"] for r in formal),
        "calls": len(calls), "http_200": sum(c["status"] == 200 for c in calls),
        "usage_known": sum(c.get("total_tokens") is not None for c in calls),
        "usage": {k: sum(c.get(k) or 0 for c in calls) for k in (
            "prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens", "total_tokens")},
        "p50_ms": times[ceil(len(times) * .5) - 1], "p95_ms": times[ceil(len(times) * .95) - 1],
    }


async def run(limit, output):
    if not 1 <= limit <= 12:
        raise ValueError("Use a limit between 1 and 12")
    previous = settings.qwen_api_key
    try:
        settings.qwen_api_key = ""
        await _run(limit, output)
    finally:
        settings.qwen_api_key = previous


async def _run(limit, output):
    cases, digest = samples()
    if not settings.deepseek_api_key or settings.deepseek_base_url.rstrip("/") not in (
            "https://api.deepseek.com", "https://api.deepseek.com/v1"):
        raise SystemExit("Official DeepSeek endpoint and key required")
    if not output.name.endswith(".json") or output.exists():
        raise SystemExit("Choose a fresh JSON report filename")
    output.parent.mkdir(exist_ok=True, parents=True)
    meter = Meter(2 * limit)
    rows = []
    report = {"started": datetime.now(timezone(timedelta(hours=8))).isoformat(),
              "provider": "DeepSeek", "model": settings.deepseek_model, "prompt": EVALUATOR_VERSION,
              "sample_sha256": digest, "labels": "synthetic_unreviewed",
              "clarification_mode": settings.m11_clarification, "limit": limit,
              "max_calls": meter.limit, "rows": rows}
    async with llm_service.llm_pool():
        client = llm_service._clients[asyncio.get_running_loop()]
        client.event_hooks["request"].append(meter.before)
        client.event_hooks["response"].append(meter.after)
        for case in cases[:limit]:
            row = await evaluate(case, meter)
            rows.append(row)
            report["summary"] = summarize(rows)
            output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(row["id"], row["score"], row["action"], row["ms"],
                  [c["status"] for c in row["calls"]], flush=True)
            if not row["calls"] or any(c["status"] in (400, 401, 402, 403, 404, 429) for c in row["calls"]):
                break
            if len(rows) >= 2 and all(r["estimate"] for r in rows[-2:]):
                break
    print(json.dumps(report["summary"]))
    if len(rows) != limit or any(r["estimate"] for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True, help="Allow billable calls")
    parser.add_argument("--limit", type=int, choices=range(1, 13), default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(run(args.limit, args.output))
