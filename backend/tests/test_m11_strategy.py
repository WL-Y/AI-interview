"""Offline strategy isolation, calibration and follow-up regressions."""
import asyncio
from datetime import datetime
import json
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.agent.live import agent as live, evaluator
from app.agent.live.followup_policy import decide, fallback, rejection
from app.agent.live.rubrics import by_question, calibrate, RUBRICS
from app.agent.post import agent as post
from app.agent.scoring import draft_score, guide_for
from app.agent.strategy import configure
from app.api.interview import public_state
from app.core.config import Settings
from app.models.interview import (
    AdaptiveState, AnswerRecord, EvaluatorOutput, InterviewContext, InterviewStatus, PhaseEnum, RoleEnum, Turn,
)
from app.models.strategy import Strategy
from app.services.learning import LearningStore, report_data
from app.services.session_store import SessionStore
from app.services.training import practice_item

TECH = PhaseEnum.TECH_FOUNDATION
PROJECT = PhaseEnum.PROJECT_DEEP_DIVE
ANSWER = "我用缓存减少数据库读取，峰值延迟下降了。"


def session(**kwargs):
    ctx = InterviewContext(current_phase=TECH, current_question_id="one", status=InterviewStatus.LIVE,
                           target_position="后端工程师", adaptive_state=AdaptiveState(current_topic="database"))
    configure(ctx, Settings(_env_file=None, **kwargs))
    ctx.transcript.append(Turn(role=RoleEnum.INTERVIEWER, phase=TECH, content="如何改善查询性能？", question_id="one"))
    return ctx


def signal(value=2, **updates):
    data = dict(correctness=value, depth=value, reasoning=value, practicality=value, communication=value,
                issue="incomplete", recommended_action="DEEPEN", target="mechanism",
                recommended_probe="解释原理", strong_evidence=["我用缓存减少数据库读取"])
    return EvaluatorOutput(**{**data, **updates})


def record(text=ANSWER, **updates):
    info = dict(question_id="one", root_question_id="one", question_text="如何改善查询性能？",
                candidate_answer=text, answer_summary="", dimension="tech_depth", phase=TECH,
                draft_score=3, evidence=[text])
    return AnswerRecord(**{**info, **updates})


def test_session_strategy_is_frozen_and_legacy_loads():
    ctx = session(m11_followup_policy="v2.2", m11_fact_matcher="scoped-v1",
                  m11_shadow_scorer="turn-v3.1", m11_shadow_percent=100)
    with pytest.raises(ValidationError):
        ctx.strategy.facts = "legacy"
    store = SessionStore()
    store.create(ctx, "owner")
    restored = store.load(ctx.session_id, "owner")
    assert restored.policy == ctx.policy and restored.policy.shadow_scorer == "turn-v3.1"
    assert restored.evaluator_version == "turn-v2" and restored.policy.review == "review-v3"
    assert session(m11_official_scorer="turn-v3.1").policy == Strategy()
    legacy = InterviewContext.model_validate({"evaluator_version":"turn-v3","conservative_probes":True})
    assert legacy.policy == Strategy(followup="v2.1", facts="scoped-v1", review="review-v3.2")
    store.db.close()


@pytest.mark.parametrize("field,value", [("m11_shadow_percent",-1), ("m11_shadow_percent",101),
                                         ("m11_followup_policy","random"), ("m11_final_review","other")])
def test_invalid_settings_rejected(field, value):
    with pytest.raises(ValidationError):
        session(**{field:value})


def test_unused_comparisons_do_not_call_provider(monkeypatch):
    agent = live.LiveAgent()
    mock = AsyncMock(return_value=signal(recommended_action="ADVANCE"))
    monkeypatch.setattr(agent._evaluator, "evaluate", mock)
    for rate, version in [(0,"turn-v3.1"),(100,"turn-v2")]:
        ctx = session(m11_shadow_percent=rate,m11_shadow_scorer=version)
        asyncio.run(agent.on_candidate_message(ctx, ANSWER))
        assert not ctx.comparisons and ctx.policy.shadow_scorer is None
    assert mock.await_count == 2


def test_followup_signal_reused_without_overwriting_archive(monkeypatch):
    ctx = session(m11_followup_policy="v2.2",m11_shadow_scorer="turn-v3.1",m11_shadow_percent=100)
    store = LearningStore(":memory:")
    ctx.learner_id = store.authenticate("tester", "test-password", True, "")[0]["id"]
    calls = []

    async def evaluate(**kw):
        calls.append(kw["version"])
        if kw["version"] == "turn-v2":
            return signal(2, recommended_action="ADVANCE", strong_evidence=["峰值延迟下降了"])
        return signal(1, detected_gap="内部候选建议", covered={"example":"峰值延迟下降了"})

    agent = live.LiveAgent()
    monkeypatch.setattr(agent._evaluator,"evaluate",evaluate)
    monkeypatch.setattr(live,"has_real_llm",lambda:False)
    monkeypatch.setattr(post,"has_real_llm",lambda:False)
    reply = asyncio.run(agent.on_candidate_message(ctx,ANSWER))
    assert sorted(calls) == ["turn-v2","turn-v3.1"]
    assert "我用缓存减少数据库读取" in reply.content and ctx.pending.follow_up_index == 1
    assert ctx.decisions[-1].version == "followup-v2.2"
    assert ctx.last_evaluation.strong_evidence == ["峰值延迟下降了"]
    assert ctx.answer_records[0].covered == {}
    assert ctx.probe_coverage["one"] == {"example":"峰值延迟下降了"}
    assert ctx.answer_records[0].draft_score == 3 and ctx.comparisons[0].candidate_score == 2
    assert ctx.comparisons[0].crosses_three
    asyncio.run(post.PostAgent().run(ctx))
    ctx.completed_at = datetime.now()
    public = json.dumps([public_state(ctx), report_data(ctx)],ensure_ascii=False)
    for value in ["comparisons", "内部候选建议", "turn-v3.1", "candidate_score", "probe_coverage"]:
        assert value not in public
    assert store.archive(ctx) == "saved"
    assert store.overview(ctx.learner_id)["mistakes"] == []
    store.db.close()


def test_failed_shadow_is_never_a_grade(monkeypatch):
    ctx = session(m11_shadow_scorer="turn-v3.1",m11_shadow_percent=100)
    agent = live.LiveAgent()

    async def evaluate(**kw):
        if kw["version"] == "turn-v3.1":
            raise TimeoutError
        return signal(1,recommended_action="ADVANCE")

    monkeypatch.setattr(agent._evaluator,"evaluate",evaluate)
    asyncio.run(agent.on_candidate_message(ctx,ANSWER))
    assert ctx.answer_records[0].draft_score == 2
    assert ctx.comparisons[0].candidate_score is None and ctx.comparisons[0].crosses_three is None


def test_independent_post_review_and_shadow(monkeypatch):
    ctx = session(m11_shadow_review="review-v3.2",m11_shadow_percent=100)
    ctx.answer_records = [record()]

    async def invoke(prompt,system_prompt,**kwargs):
        indexed = system_prompt == post.INDEXED_REVIEW
        ref = {"evidence_id":"E1"} if indexed else {"question_id":"one","quote":ANSWER}
        return json.dumps({"dimension_scores":[dict(dimension="tech_depth",score=2 if indexed else 4,
                                                    comment="内部" if indexed else "正式",**ref)]})

    monkeypatch.setattr(post,"has_real_llm",lambda:True)
    monkeypatch.setattr(post,"llm_invoke",invoke)
    asyncio.run(post.PostAgent().run(ctx))
    assert ctx.scorecard.overall_score == 4 and ctx.scorecard.prompt_version == "review-v3"
    assert ctx.comparisons[0].candidate_score == 2 and ctx.comparisons[0].question_id is None
    assert "内部" not in ctx.scorecard.model_dump_json()


def test_calibration_only_on_versioned_exact_question(monkeypatch):
    assert len(RUBRICS) == 19
    assert len(by_question()) == 19 + 865 + 173
    question = practice_item("local:806238072713c300").text
    text = "Flexbox 适合一维排列，Grid 适合同时管理行和列。"
    data = dict(correctness=2,depth=1,reasoning=1,practicality=1,communication=2,
                strong_evidence=[text],issue="adequate",basis=["Flexbox 适合一维排列","Grid 适合同时管理行和列"])
    mock = AsyncMock(return_value=json.dumps(data))
    monkeypatch.setattr(evaluator,"llm_invoke",mock)
    monkeypatch.setattr(evaluator,"has_real_llm",lambda:True)
    for q,version,score in [(question,"turn-v3",2),(question,"turn-v3.1",3),(question+"补充","turn-v3.1",2)]:
        guide = guide_for(session(),q)
        ev = asyncio.run(evaluator.EvaluatorAgent().evaluate(q,text,"",None,version=version,guide=guide))
        assert draft_score(ev,guide) == score
        assert ("Flexbox适于单轴分布" in mock.await_args.args[0]) == (score==3)


@pytest.mark.parametrize("basis,expected", [([None,"我用缓存减少数据库读取"],2),
                                           (["伪造",None],3), ([None,None],3), (["?",None],3), ([],3)])
def test_missing_requires_supported_partial_answer(basis,expected):
    ev = signal()
    calibrate(ev,RUBRICS["local:806238072713c300"],basis,ANSWER)
    assert draft_score(ev,guide_for(session(),"问题")) == expected


def test_reserved_technical_budget_and_specific_fallback():
    ctx = session(m11_followup_policy="v2.2")
    ctx.duration_minutes = 15
    ctx.answer_records = [record(question_id="prior",root_question_id="prior",phase=PROJECT),
                          record(question_id="follow",root_question_id="prior",follow_up_index=1,phase=PROJECT),
                          record()]
    ctx.current_phase = PROJECT
    assert decide(ctx,signal(),4).reason == "reserve_technical"
    ctx.current_phase = TECH
    assert decide(ctx,signal(),4).objective == "mechanism"
    assert rejection(ctx,"刚才的方案为什么能起作用？","mechanism") == "generic"
    q = fallback(ctx,"mechanism")
    assert "缓存" in q and not rejection(ctx,q,"mechanism")


def test_proven_ownership_is_not_asked_again():
    ctx = session(m11_followup_policy="v2.2")
    ctx.current_phase = PROJECT
    ctx.answer_records = [record("我决定将入口改为单页提交。",phase=PROJECT)]
    assert decide(ctx,signal(target="ownership"),4).reason == "covered"


def test_passing_score_does_not_block_a_missing_example():
    ctx = session(m11_followup_policy="v2.2")
    ctx.answer_records = [record()]
    ev = signal(target="example",boundary="meets")
    assert decide(ctx,ev,4).objective == "example"
    assert decide(ctx,signal(issue="insufficient",target="example"),4).action == "CLARIFY"


def test_repeated_basis_cannot_raise_a_score():
    ev = signal(1, correctness=2)
    calibrate(ev,RUBRICS["local:806238072713c300"],[ANSWER,ANSWER],ANSWER)
    assert ev.boundary is None and draft_score(ev,guide_for(session(),"问题")) == 2


def test_quoted_compound_claim_gets_a_safe_single_challenge():
    ctx = session(m11_followup_policy="v2.2")
    answer = "只要部署更多实例就能同时保证一致性和可用性。"
    ctx.answer_records = [record(answer)]
    ev = signal(issue="incorrect", problematic_evidence=[answer])
    ctx.last_evaluation = ev
    assert decide(ctx, ev, 4).action == "CHALLENGE"
    q = fallback(ctx, "boundary")
    assert "同时" not in q and not rejection(ctx, q, "boundary")


def test_shadow_metrics_are_read_only_private_and_expire(tmp_path):
    from app.models.strategy import Comparison
    from scripts.m11_shadow import read_active
    db = tmp_path / "本地诊断.sqlite3"
    store = SessionStore(str(db))
    ctx = session()
    ctx.comparisons = [Comparison.compare("turn-v2","turn-v3.1",3,2,question_id="private-id"),
                       Comparison.compare("turn-v2","turn-v3.1",1,None,question_id="private-2"),
                       Comparison.compare("review-v3","review-v3.2",2.8,3.1)]
    store.create(ctx, "owner")
    result = read_active(db)
    assert "private" not in json.dumps(result)
    assert result["turn/turn-v2/turn-v3.1"]["mean_absolute_difference"] == 1
    assert result["turn/turn-v2/turn-v3.1"]["crossings"] == 1
    assert result["turn/turn-v2/turn-v3.1"]["candidate_unavailable"] == 1
    assert result["review/review-v3/review-v3.2"]["crossings"] is None
    with store.db:
        store.db.execute("UPDATE sessions SET expires=0")
    assert read_active(db) == {}
    store.db.close()


@pytest.mark.parametrize("role", ["前端工程师","后端工程师","算法工程师","产品经理","数据分析师","DevOps/SRE"])
def test_full_session_reserves_one_technical_probe_per_role(role, monkeypatch):
    """Exercise the production loop with fixed evaluator signals, not a quality measurement."""
    ctx = InterviewContext(target_position=role, duration_minutes=15)
    configure(ctx, Settings(_env_file=None, m11_followup_policy="v2.2", m11_fact_matcher="scoped-v1",
                            m11_shadow_percent=100, m11_shadow_scorer="turn-v3.1"))
    agent = live.LiveAgent()
    monkeypatch.setattr(live, "has_real_llm", lambda: False)
    monkeypatch.setattr(post, "has_real_llm", lambda: False)

    async def grade(**kw):
        data = {"strong_evidence": [kw["candidate_answer"]]}
        if kw["version"] == "turn-v2":
            return signal(2, recommended_action="ADVANCE", **data)
        if ctx.pending.follow_up_index:
            return signal(3, issue="adequate", recommended_action="ADVANCE", **data)
        return signal(1, target="example", **data)

    monkeypatch.setattr(agent._evaluator, "evaluate", grade)

    async def interview():
        ctx.transcript.append(await agent.on_start(ctx))
        for i in range(12):
            text = ("我采用分批交付降低发布风险" if ctx.current_phase == PROJECT
                    else "我会在本地对比不同方案的效果")
            ctx.transcript.append(Turn(role=RoleEnum.CANDIDATE,phase=ctx.current_phase,
                                       question_id=ctx.current_question_id,content=text))
            ctx.transcript.append(await agent.on_candidate_message(ctx,text))
            if ctx.status == InterviewStatus.POST:
                break
        assert ctx.status == InterviewStatus.POST
        await post.PostAgent().run(ctx)

    asyncio.run(interview())
    probes = [r.phase for r in ctx.answer_records if r.follow_up_index]
    assert probes == [PROJECT, TECH]
    assert any(d.reason == "reserve_technical" for d in ctx.decisions)
    assert len(ctx.comparisons) == len(ctx.answer_records) - len(probes)
    assert all(r.draft_score == 3 and r.prompt_version == "turn-v2" for r in ctx.answer_records)
    assert ctx.scorecard.overall_score == 3 and ctx.scorecard.prompt_version == "review-v3"
