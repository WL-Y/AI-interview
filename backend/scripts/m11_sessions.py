"""Paid, synthetic M11 tests. Only the CLI opts in to a live provider."""
import argparse
import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path

from app.agent.evidence import verified
from app.agent.live.agent import LiveAgent
from app.agent.live.followup_policy import allowance
from app.agent.post.agent import PostAgent
from app.core.config import settings
from app.models.interview import InterviewContext, InterviewStatus, RoleEnum, Turn
from app.services import llm_service
from scripts.m11_compare import _before, _after, _current, development, VERSIONS
from scripts.m11_deepseek import Meter

SIMULATOR = """你扮演有两年经验的虚构求职者。输入是岗位、之前的问答和当前问题，仅用中文作答。
以第一人称自然口述，保持同一项目事实，项目选用在线订购服务。每次只答当前问题，40到90字。
初次提及项目时概括团队做法，追问时补充相应的具体个人操作、例子或数据。专业题结合自己的经验回答。
不了解的问题直接说不知道。反问环节问一个具体问题。不要写真实个人信息、评分、点评或标题。"""


def context(role, version, minutes=15):
    return InterviewContext(target_position=role, duration_minutes=minutes, evaluator_version=version,
                            conservative_probes=version == VERSIONS[1], followups_enabled=True,
                            clarification_mode="on")


def checks(ctx):
    seen = set()
    errors = []
    links = {}
    for r in ctx.answer_records:
        if r.question_id in links:
            errors.append("duplicate_id")
        if r.follow_up_index:
            parent = links.get(r.parent_question_id)
            if (not parent or parent.root_question_id != r.root_question_id
                    or parent.follow_up_index + 1 != r.follow_up_index or not r.objective):
                errors.append("bad_link")
            key = (r.root_question_id, r.objective)
            if key in seen:
                errors.append("repeated_target")
            seen.add(key)
        elif r.question_id != r.root_question_id:
            errors.append("bad_root")
        if any(not verified(r, q) for q in r.evidence):
            errors.append("bad_quote")
        links[r.question_id] = r
    if sum(bool(r.follow_up_index) for r in ctx.answer_records) > allowance(ctx.duration_minutes):
        errors.append("over_budget")
    if any(d.question_id not in links or links[d.question_id].follow_up_index
           for d in ctx.scorecard.dimension_scores if d.question_id):
        errors.append("followup_scored")
    if len(ctx.decisions) != len(links) or ctx.decisions[-1].action.value != "END":
        errors.append("incomplete")
    return errors


async def interview(role):
    agent = LiveAgent()
    ctx = context(role, VERSIONS[1])
    history = []
    q = await agent.on_start(ctx)
    ctx.transcript.append(q)
    for _ in range(12):
        request = {"role": role, "history": [[t["question"], t["answer"]] for t in history],
                   "question": q.content}
        answer = await llm_service.llm_invoke(json.dumps(request, ensure_ascii=False),
                                              system_prompt=SIMULATOR, timeout=25)
        ctx.transcript.append(Turn(role=RoleEnum.CANDIDATE, content=answer,
                                   question_id=q.question_id, phase=q.phase))
        reply = await agent.on_candidate_message(ctx, answer)
        r, d = ctx.answer_records[-1], ctx.decisions[-1]
        history.append({"phase": q.phase, "question": q.content, "answer": answer,
                        "id": r.question_id, "root": r.root_question_id, "parent": r.parent_question_id,
                        "index": r.follow_up_index, "objective": r.objective, "evidence": r.evidence,
                        "covered": list(r.covered), "score": None if r.is_estimate else r.draft_score,
                        "issue": ctx.last_evaluation.issue, "next": d.model_dump(mode="json")})
        ctx.transcript.append(reply)
        if ctx.status == InterviewStatus.POST:
            break
        q = reply
    if ctx.status != InterviewStatus.POST:
        raise RuntimeError("Interview exceeded the fixed 15-minute configuration")
    await PostAgent().run(ctx)
    return {"role": role, "turns": history, "errors": checks(ctx),
            "report": ctx.scorecard.model_dump(mode="json")}


async def measured(item, task, cap):
    meter = Meter(cap)
    token = _current.set(meter)
    try:
        result = await task(item)
    except Exception as exc:
        result = {"error": type(exc).__name__}
    finally:
        _current.reset(token)
    return {**result, "calls": meter.calls}


async def run(items, task, output, cap, metadata):
    if not settings.deepseek_api_key or settings.deepseek_base_url.rstrip("/") not in (
            "https://api.deepseek.com", "https://api.deepseek.com/v1"):
        raise SystemExit("Official DeepSeek API configuration required")
    if output.exists() or output.suffix != ".json":
        raise ValueError("Choose a fresh JSON filename")
    limits = [cap(item) if callable(cap) else cap for item in items]
    report = {"started": datetime.now(timezone(timedelta(hours=8))).isoformat(),
              "model": settings.deepseek_model, "synthetic": True, "clarification": "on",
              "max_calls": sum(limits), **metadata, "rows": []}
    previous = settings.qwen_api_key
    try:
        settings.qwen_api_key = ""
        async with llm_service.llm_pool() as client:
            client.event_hooks["request"].append(_before)
            client.event_hooks["response"].append(_after)
            for i in range(0, len(items), 3):
                batch = await asyncio.gather(*(measured(item, task, limits[j]) for j,item in enumerate(items[i:i+3], i)))
                report["rows"].extend(batch)
                with output.open("x" if not i else "w", encoding="utf8") as f:
                    json.dump(report, f, ensure_ascii=False, indent=2)
                print(len(report["rows"]), "finished", sum(len(r["calls"]) for r in report["rows"]), "requests", flush=True)
                if any("error" in r or not r["calls"] or any(
                        c["status"] != 200 or c.get("model") != report["model"] for c in r["calls"]) for r in batch):
                    raise SystemExit("Stopped on service or simulation error, see partial report")
    finally:
        settings.qwen_api_key = previous


def arguments(indexed_option=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--output", type=Path, required=True)
    if indexed_option:
        parser.add_argument("--indexed", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    args = arguments()
    roles = sorted({row["role"] for row in development()[0]})
    # At most 12 answers, 12 evaluations, 2 probes and one final evaluation per role.
    asyncio.run(run(roles, interview, args.output, 27, {
        "kind": "full_simulation", "duration_minutes": 15, "version": VERSIONS[1],
        "guarded": True, "simulator_sha256": sha256(SIMULATOR.encode()).hexdigest()}))
