"""Candidate-only development run. Never load the holdout or send answers from user sessions."""
import asyncio
from hashlib import sha256
from pathlib import Path

from app.agent.evidence import verified
from app.agent.live import rubrics, followup_policy, evaluator
from app.agent.live.agent import LiveAgent
from app.agent.scoring import draft_score
from app.models.strategy import Strategy
from scripts.m11_compare import development
from scripts.m11_deepseek import prepare
from scripts.m11_sessions import arguments, run

POLICY = Strategy(followup="v2.2", facts="scoped-v1", review="review-v3.2")


async def evaluate_case(case):
    agent = LiveAgent()
    ctx = prepare({**case, "duration_minutes": 25, "mode": "full", "style": "professional",
                   "followups_used_on_root": 0, "followups_used_in_session": 0}, agent)
    ctx.evaluator_version = "turn-v3.1"
    ctx.strategy = POLICY
    ctx.clarification_mode = "observe"
    reply = await agent.on_candidate_message(ctx, case["answer"])
    record, decision, ev = ctx.answer_records[-1], ctx.decisions[-1], ctx.last_evaluation
    raw = draft_score(ev.model_copy(update={"boundary": None}), record.review)
    return {"id": case["id"], "role": case["role"], "category": case["category"],
            "expected": case["expected"]["action"], "action": decision.action,
            "match": decision.action == case["expected"]["action"], "reason": decision.reason,
            "issue": ev.issue, "objective": decision.objective, "guard": decision.rejection,
            "question": reply.content if ctx.pending.follow_up_index else None,
            "raw": None if record.is_estimate else raw, "boundary": ev.boundary,
            "score": None if record.is_estimate else record.draft_score,
            "specific_rubric": record.question_text in rubrics.by_question(),
            "evidence": record.evidence, "covered": list(record.covered),
            "verified": bool(record.evidence) and all(verified(record, q) for q in record.evidence)}


if __name__ == "__main__":
    args = arguments()
    cases, digest = development()
    asyncio.run(run(cases, evaluate_case, args.output, 2, {
        "kind": "development_calibration", "scorer": "turn-v3.1", "policy": POLICY.model_dump(),
        "clarification": "observe", "sample_sha256": digest, "labels": "synthetic_unreviewed",
        "source_sha256": {m.__name__: sha256(Path(m.__file__).read_bytes()).hexdigest()
                          for m in (rubrics, followup_policy, evaluator)}}))
