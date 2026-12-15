"""Paired final-review diagnostic on the saved synthetic interviews only."""
import asyncio
from hashlib import sha256
import json

from app.agent.post import agent as post
from app.agent.scoring import guide_for, STAGES
from app.models.interview import AnswerRecord, PhaseEnum
from app.services.question_bank import items
from app.services.json_utils import extract_json
from scripts.m11_sessions import arguments, context, run, VERSIONS
from scripts.m11_replay import DATA


CANDIDATE_REVIEW = post.POST_SCORING_SYSTEM + """
输出前按 dimensions 合并题目。每个维度只返回一个对象，每个维度名只能出现一次。
禁止逐题列出分数。若没有 JD，禁止增加 role_fit。若输入三个维度，dimension_scores 必须恰好三项。
每项选择一个属于此维度的代表性题号，完整复制 question_id。quote 仅复制该题回答中连续的一句或半句，
保留原文标点、空格、数字及大小写，不要拼接或使用省略号。每项 comment 控制在 80 字以内。"""


def restore(row):
    ctx = context(row["role"], VERSIONS[1])
    for turn in row["turns"]:
        if turn["index"]:
            continue
        phase = ctx.current_phase = PhaseEnum(turn["phase"])
        ctx.current_bank_id = next((q.id for q in items() if q.text == turn["question"]
                                    and q.role in ("", row["role"]) and q.phase == phase), "")
        ctx.answer_records.append(AnswerRecord(
            question_id=turn["id"], root_question_id=turn["id"], phase=phase,
            question_text=turn["question"], candidate_answer=turn["answer"],
            answer_summary=turn["answer"][:200], dimension=STAGES[phase][0],
            draft_score=turn["score"], evidence=turn["evidence"], review=guide_for(ctx, turn["question"])))
    return ctx


async def indexed_check(row):
    ctx = restore(row)
    ctx.conservative_probes = True
    await post.PostAgent().run(ctx)
    return {"role": row["role"], "roots": len(ctx.answer_records),
            "entries": len(post.evidence_index(ctx)), "report": ctx.scorecard.model_dump(mode="json")}


async def compare(indexed):
    i, row = indexed
    ctx = restore(row)
    prompt = post.review_prompt(ctx, row["role"])
    result = {"role": row["role"], "roots": len(ctx.answer_records),
              "prompt_sha256": sha256(prompt.encode()).hexdigest()}
    prompts = [("review-v3", post.POST_SCORING_SYSTEM), ("review-v3.1", CANDIDATE_REVIEW)]
    for name, system in (prompts[::-1] if i % 2 else prompts):
        raw = await post.llm_invoke(prompt, system_prompt=system, timeout=25)
        parsed = extract_json(raw)
        scores = parsed.get("dimension_scores") if isinstance(parsed, dict) else None
        report = result[name] = {"dimensions": [r.get("dimension") for r in scores if isinstance(r, dict)]
                                 if isinstance(scores, list) else []}
        try:
            report["validated"] = [d.model_dump(mode="json") for d in post._validate(raw, ctx)]
        except (ValueError, TypeError) as exc:
            report["error"] = str(exc) if type(exc) is ValueError else type(exc).__name__
    return result


if __name__ == "__main__":
    args = arguments(indexed_option=True)
    raw = (DATA / "DeepSeek-sessions.json").read_bytes()
    source = json.loads(raw)
    if source.get("synthetic") is not True or source["kind"] != "full_simulation" or len(source["rows"]) != 6:
        raise ValueError("Expected six synthetic sessions")
    if args.indexed:
        asyncio.run(run(source["rows"], indexed_check, args.output, 1, {
            "kind": "indexed_final_review", "input_sha256": sha256(raw).hexdigest(),
            "system_sha256": sha256(post.INDEXED_REVIEW.encode()).hexdigest()}))
        raise SystemExit(0)
    asyncio.run(run(list(enumerate(source["rows"])), compare, args.output, 2, {
        "kind": "paired_final_review", "input_sha256": sha256(raw).hexdigest(),
        "systems": [sha256(p.encode()).hexdigest() for p in [post.POST_SCORING_SYSTEM, CANDIDATE_REVIEW]]}))
