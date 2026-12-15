"""Fixed multi-turn prefixes. Only the last reply is evaluated live, with clarification enabled."""
import asyncio
from hashlib import sha256
import json

from app.agent.live.agent import LiveAgent
from app.agent.live.facts import reconcile
from app.agent.live.scoped_facts import reconcile as scoped
from app.agent.scoring import STAGES
from app.models.interview import AnswerRecord, InterviewStatus, PhaseEnum, QuestionLink, RoleEnum, Turn
from scripts.m11_compare import VERSIONS
from scripts.m11_replay import DATA
from scripts.m11_sessions import arguments, context, run

PROMPTS = ("请说明你参与的一个项目中的做法或结果。", "请补充这个项目的具体细节或测量结果。",
           "你两次提到的数据分别采用了什么统计口径？")


def prefixes():
    raw = (DATA / "盲测输入.json").read_bytes()
    cases = json.loads(raw)["multi"]
    if len(cases) != 24 or any(len(c["turns"]) not in (2, 3) for c in cases):
        raise ValueError("Expected 24 bundled multi-turn cases")
    return cases, sha256(raw).hexdigest()


def prepare(case, version, agent):
    ctx = context(case["role"], version, 25)
    ctx.status = InterviewStatus.LIVE
    phase = ctx.current_phase = PhaseEnum.PROJECT_DEEP_DIVE
    ctx.adaptive_state = agent._init_adaptive_state(ctx)
    ctx.adaptive_state.current_topic = "project_experience"
    root = case["id"] + "-0"
    for i, answer in enumerate(case["turns"]):
        qid = f"{case['id']}-{i}"
        link = QuestionLink(root_question_id=root, parent_question_id=ctx.current_question_id if i else "",
                            follow_up_index=i, objective=("", "clarify", "scope")[i])
        ctx.current_question_id, ctx.pending = qid, link
        for role, text in [(RoleEnum.INTERVIEWER, PROMPTS[i]), (RoleEnum.CANDIDATE, answer)]:
            ctx.transcript.append(Turn(role=role, phase=phase, content=text, question_id=qid))
        if i == len(case["turns"]) - 1:
            break
        record = AnswerRecord(**link.model_dump(), question_id=qid, question_text=PROMPTS[i],
                              candidate_answer=answer, answer_summary="", dimension=STAGES[phase][0],
                              phase=phase)
        ctx.answer_records.append(record)
        conflict, _ = (scoped if version == VERSIONS[1] else reconcile)(ctx.answer_records)
        if conflict:
            conflict.previous.pending_clarification = record.pending_clarification = True
    n = len(ctx.answer_records)
    ctx.adaptive_state.turns_on_topic = ctx.phase_answers = ctx.answered_questions = n
    return ctx


async def pair(indexed):
    index, case = indexed
    results = {"id": case["id"], "role": case["role"]}
    for version in (VERSIONS[::-1] if index % 2 else VERSIONS):
        agent = LiveAgent()
        ctx = prepare(case, version, agent)
        reply = await agent.on_candidate_message(ctx, case["turns"][-1])
        d = ctx.decisions[-1]
        current = ctx.answer_records[-1]
        results[version] = {
            "decision": d.model_dump(mode="json"),
            "conflict": bool(d.conflict_question_id),
            "corrected": any(r.corrected_by == current.question_id for r in ctx.answer_records[:-1]),
            "pending": [r.question_id for r in ctx.answer_records if r.pending_clarification],
            "estimate": current.is_estimate, "evidence": current.evidence,
            "question": reply.content if ctx.pending.follow_up_index else None}
    return results


if __name__ == "__main__":
    args = arguments()
    cases, digest = prefixes()
    asyncio.run(run(list(enumerate(cases)), pair, args.output, 4, {
        "kind": "paired_fixed_prefix", "input_sha256": digest, "prompts": PROMPTS,
        "versions": VERSIONS, "guarded_candidate": True}))
