"""One-shot synthetic multi-turn validation. No expected objectives or proof labels are read here."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path

from app.agent.live.agent import LiveAgent
from app.models.interview import InterviewStatus, PhaseEnum, QuestionLink, RoleEnum, Turn
from app.services import llm_service
from scripts.m11_calibration import POLICY
from scripts.m11_prefixes import prepare
from scripts.m11_replay import DATA
from scripts.m11_sessions import arguments, context, run

INPUT = DATA / "多轮独立输入48.json"
LABELS = DATA / "多轮独立参考48.json"
RESPOND = """模拟一位中文求职者，输入仅为问答材料。你手头只有已答内容和一条备用事实。
只回答实际追问。只有追问明确询问了备用事实涉及的内容时，才使用它作答，尽量原样保留关键表述。
不相关时回答“这个细节我没有更多信息”，不要编造或主动补答其他问题。只输出一句话，不要提到材料。"""


def cases():
    data = json.loads(INPUT.read_bytes())
    rows = data["cases"]
    if (not data["synthetic"] or len(rows) != 48 or len({r["id"] for r in rows}) != 48
            or any(set(r) & {"goal", "quote", "expected", "score"} for r in rows)):
        raise ValueError("Invalid inputs")
    return rows


def candidate(ctx, answer):
    ctx.transcript.append(Turn(role=RoleEnum.CANDIDATE, content=answer, phase=ctx.current_phase,
                               question_id=ctx.current_question_id))


async def probe(case):
    agent = LiveAgent()
    ctx = context(case["role"], "turn-v3.1", 25)
    ctx.strategy = POLICY
    ctx.status = InterviewStatus.LIVE
    ctx.current_phase = PhaseEnum(case["phase"])
    ctx.current_question_id = case["id"]
    ctx.pending = QuestionLink(root_question_id=case["id"])
    ctx.adaptive_state = agent._init_adaptive_state(ctx)
    ctx.transcript.append(Turn(role=RoleEnum.INTERVIEWER, phase=ctx.current_phase, content=case["question"],
                               question_id=case["id"]))
    candidate(ctx, case["answer"])
    q = await agent.on_candidate_message(ctx, case["answer"])
    d = ctx.decisions[-1]
    row = {"id": case["id"], "role": case["role"], "first_estimate": ctx.answer_records[0].is_estimate,
           "decision": d.model_dump(mode="json"), "probe": q.content if ctx.pending.follow_up_index else None}
    if not row["probe"]:
        return row
    # Only the separate simulated respondent sees the reserved fact after the decision.
    message = {k: case[k] for k in ("role","question","answer","extra")}
    message["followup"] = q.content
    reply = await llm_service.llm_invoke(json.dumps(message, ensure_ascii=False),
                                          system_prompt=RESPOND, timeout=25)
    ctx.transcript.append(q)
    candidate(ctx, reply)
    await agent.on_candidate_message(ctx, reply)
    r = ctx.answer_records[-1]
    row.update(reply=reply, evidence=r.evidence, estimate=r.is_estimate, root=r.root_question_id,
               objective=r.objective, index=r.follow_up_index, next=ctx.decisions[-1].objective)
    return row


async def prefix(case):
    agent = LiveAgent()
    ctx = prepare(case, "turn-v3", agent)
    ctx.evaluator_version = "turn-v3.1"
    ctx.strategy = POLICY
    reply = await agent.on_candidate_message(ctx, case["turns"][-1])
    d = ctx.decisions[-1]
    return {"id": case["id"], "role": case["role"], "decision": d.model_dump(mode="json"),
            "estimate": ctx.answer_records[-1].is_estimate,
            "corrected": ctx.answer_records[0].corrected_by == ctx.answer_records[-1].question_id,
            "pending": any(r.pending_clarification for r in ctx.answer_records),
            "probe": reply.content if ctx.pending.follow_up_index else None}


async def evaluate(case):
    return await (probe(case) if case["kind"] == "probe" else prefix(case))


if __name__ == "__main__":
    args = arguments()
    rows = cases()
    # Only the digest of the separate labels is used during the run.
    asyncio.run(run(rows, evaluate, args.output, lambda c: 5 if c["kind"] == "probe" else 2, {
        "kind":"independent_multiturn", "version":"turn-v3.1", "policy":POLICY.model_dump(),
        "input_sha256":sha256(INPUT.read_bytes()).hexdigest(), "labels_sha256":sha256(LABELS.read_bytes()).hexdigest(),
        "script_sha256":sha256(Path(__file__).read_bytes()).hexdigest()}))
