"""M11 deterministic regressions. No model credentials or external calls."""
import asyncio
import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from app.agent.evidence import locate, review_records
from app.agent.live import agent as live
from app.agent.live.followup_policy import allowance, rejection
from app.api.interview import public_state
from app.services.interview_flow import InterviewFlow, MessageRequest
from app.services.learning import LearningStore
from app.services.session_store import SessionStore
from app.agent.post import agent as post
from app.models.interview import (
    AdaptiveState, EvalAction, EvaluatorOutput, InterviewContext, InterviewStatus,
    PhaseEnum, RoleEnum, Turn, SkillEstimate,
)

PHASE = PhaseEnum.PROJECT_DEEP_DIVE
QUESTION = "优化前后的延迟分别是多少？"
TAIL = "原来 800ms，后来 320ms。"
ANSWER = "甲" * 710 + "按同一小时的 P95 比较，" + TAIL
REPEAT = "你能再说一次优化前和优化后的延迟吗？"
MULTI = "你用了什么方案？为什么这样选？最后提升多少？"


def context(**kwargs):
    ctx = InterviewContext(current_phase=PHASE, target_position="后端工程师",
                           current_question_id="q1", status=InterviewStatus.LIVE,
                           adaptive_state=AdaptiveState(current_topic="project_experience"), **kwargs)
    ctx.transcript.append(Turn(role=RoleEnum.INTERVIEWER, phase=PHASE, content=QUESTION, question_id="q1"))
    return ctx


def setup(monkeypatch, proposal=MULTI):
    agent = live.LiveAgent()
    model = AsyncMock(return_value=proposal)
    monkeypatch.setattr(live, "has_real_llm", lambda: True)
    monkeypatch.setattr(live, "llm_invoke", model)
    monkeypatch.setattr(agent._evaluator, "evaluate", AsyncMock(return_value=EvaluatorOutput(
        recommended_action=EvalAction.DEEPEN, recommended_probe="解释实现原理", strong_evidence=[TAIL],
        correctness=3, reasoning=3, depth=3, practicality=3, communication=3)))
    return agent, model


def submit(ctx, agent, answer=ANSWER):
    ctx.transcript.append(Turn(role=RoleEnum.CANDIDATE, phase=ctx.current_phase, content=answer,
                               question_id=ctx.current_question_id))
    reply = asyncio.run(agent.on_candidate_message(ctx, answer))
    ctx.transcript.append(reply)
    return reply


def final_row(record, quote=TAIL):
    return json.dumps({"dimension_scores": [{"question_id": record.question_id,
                      "dimension": record.dimension.value, "quote": quote,
                      "score": 4, "comment": "明确对比了两项数据"}]})


def test_r1_forced_advance_bypasses_generation(monkeypatch):
    ctx = context()
    ctx.adaptive_state.turns_on_topic = 4
    agent, model = setup(monkeypatch, REPEAT)
    assert submit(ctx, agent).content != REPEAT
    assert ctx.current_bank_id
    model.assert_not_awaited()


def test_r2_only_one_question(monkeypatch):
    ctx = context()
    agent, model = setup(monkeypatch)
    assert submit(ctx, agent).content.count("？") == 1
    model.assert_awaited_once()


def test_r3_verified_quote_after_character_700(monkeypatch):
    ctx = context()
    submit(ctx, setup(monkeypatch)[0])
    assert TAIL in json.dumps(post._transcript(ctx.answer_records), ensure_ascii=False)
    assert post._validate(final_row(ctx.answer_records[0]), ctx)[0].quote == TAIL


def test_root_and_parent_identity_survive_pause_and_snapshot(monkeypatch):
    agent, model = setup(monkeypatch)
    ctx = context()
    ev = agent._evaluator.evaluate.return_value
    ev.skill_updates["system_design"] = SkillEstimate(score=80, confidence=.85)
    first = submit(ctx, agent)
    assert ctx.pending.follow_up_index == 1 and ctx.decisions[-1].rejection == "compound_or_invalid"
    assert TAIL in model.await_args.args[0]
    agent.pause(ctx)
    ctx = InterviewContext.model_validate_json(ctx.model_dump_json())
    agent.resume(ctx)
    ev.recommended_probe = "举例"
    second = submit(ctx, agent)
    assert ctx.pending.follow_up_index == 2
    submit(ctx, agent)
    root, a, b = ctx.answer_records
    assert len({root.question_id, first.question_id, second.question_id, ctx.current_question_id}) == 4
    assert a.parent_question_id == b.root_question_id == root.question_id
    assert b.parent_question_id == a.question_id == first.question_id
    assert not a.bank_id and not b.bank_id and not a.source_url
    assert ctx.decisions[-1].reason == "root_limit" and ctx.current_bank_id
    assert ctx.adaptive_state.skills["system_design"].evidence_count == 1
    assert model.await_count == 2
    assert agent.get_progress(ctx)["main_question_number"] == 2
    assert ctx.decisions[-1].remaining == 1


@pytest.mark.parametrize("duration,maximum", [(10,2),(15,2),(24,2),(25,3),(39,3),(40,5),(60,5)])
def test_duration_budgets(duration, maximum):
    assert allowance(duration) == maximum


@pytest.mark.parametrize("answer,action,expected", [
    ("这个我不会，先跳过。", "DEEPEN", False),
    ("我不会。", "DEEPEN", False),
    ("我不太确定其他方法，但我用过分区。", "DEEPEN", True),
    ("能给我一点提示吗？", "HINT", True),
    ("这里用的是分区。", "HINT", False),
    ("这里用的是分区。", "END", False),
    ("这里用的是分区。", "EASIER", False),
])
def test_intent_priority(monkeypatch, answer, action, expected):
    ctx = context()
    agent, model = setup(monkeypatch)
    ev = agent._evaluator.evaluate.return_value
    ev.strong_evidence = [answer]
    ev.recommended_action = EvalAction(action)
    submit(ctx, agent, answer)
    assert bool(ctx.pending.follow_up_index) == expected
    assert model.await_count == int(expected) and ctx.status == InterviewStatus.LIVE


def test_phase_capacity_and_no_evidence(monkeypatch):
    for ctx in [context(phase_answers=2, duration_minutes=15), context(followups_enabled=False), context()]:
        agent, model = setup(monkeypatch)
        if not ctx.phase_answers and ctx.followups_enabled:
            agent._evaluator.evaluate.return_value.is_estimate = True
        submit(ctx, agent)
        assert not ctx.pending.follow_up_index
        model.assert_not_awaited()


@pytest.mark.parametrize("question", [MULTI, REPEAT, "为什么选择这个方案，如何验证？",
                                      "为什么要用 Redis？", "正确做法是使用索引，为什么？"])
def test_generator_guard(monkeypatch, question):
    ctx = context()
    agent, model = setup(monkeypatch, question)
    turn = submit(ctx, agent)
    assert question != turn.content and ctx.decisions[-1].rejection
    assert rejection(ctx, question, "mechanism")
    model.assert_awaited_once()


@pytest.mark.parametrize("style", ["professional", "guided", "challenging"])
def test_style_only_reaches_interviewer(monkeypatch, style):
    ctx = context(interviewer_style=style)
    agent, model = setup(monkeypatch)
    model.side_effect = TimeoutError
    turn = submit(ctx, agent)
    assert turn.content.startswith(live.STYLE[ctx.interviewer_style])
    assert ctx.decisions[-1].action == EvalAction.DEEPEN and ctx.decisions[-1].remaining == 2
    assert style not in str(agent._evaluator.evaluate.await_args.kwargs)
    assert ctx.answer_records[0].draft_score == 4
    state = public_state(ctx)
    assert state["interviewer_style"] == style and state["progress"]["follow_up_index"] == 1
    for private in ("draft_score", "confidence", "gap", "decisions", "evidence", "objective", "review"):
        assert private not in json.dumps(state)


METRIC = "订单查询优化后，周一 10 点到 11 点生产环境 P95 是 320 毫秒。"


def metrics(agent, ctx, *answers):
    ev = agent._evaluator.evaluate.return_value
    ev.recommended_action = EvalAction.ADVANCE
    for answer in answers:
        ev.strong_evidence = [answer]
        submit(ctx, agent, answer)


@pytest.mark.parametrize("value,change,expected", [
    ("180 毫秒", ("P95", "P95"), True),
    ("0.32 秒", ("P95", "P95"), False),
    ("180 毫秒", ("P95", "均值"), False),
    ("180 毫秒", ("生产", "测试"), False),
    ("180 毫秒", ("优化后", "优化前"), False),
    ("180 毫秒", ("周一", "周二"), False),
    ("180 毫秒", ("订单", "商品"), False),
    ("约 180 毫秒", ("P95", "P95"), False),
])
def test_comparable_facts_only(monkeypatch, value, change, expected):
    ctx = context(clarification_mode="on")
    agent, model = setup(monkeypatch)
    updated = METRIC.replace("320 毫秒", value).replace(*change)
    metrics(agent, ctx, METRIC, updated)
    assert (ctx.pending.objective == "scope") == expected
    if expected:
        assert "180 毫秒" in ctx.transcript[-1].content and "320 毫秒" in ctx.transcript[-1].content
        metrics(agent, ctx, METRIC)
        assert not ctx.pending.follow_up_index
    model.assert_not_awaited()


def test_observe_and_exhausted_budget_never_ask(monkeypatch):
    agent, _ = setup(monkeypatch)
    ctx = context()
    metrics(agent, ctx, METRIC, METRIC.replace("320", "180"))
    assert ctx.decisions[-1].conflict_question_id == "q1" and not ctx.pending.follow_up_index
    assert ctx.decisions[-1].reason == "covered"
    ctx = context(duration_minutes=15, clarification_mode="on")
    # Simulate two completed probes from earlier groups in the session.
    metrics(agent, ctx, "前一轮回答", "另一轮回答")
    for record in ctx.answer_records:
        record.follow_up_index = 1
    ctx.current_phase = PhaseEnum.TECH_FOUNDATION
    ctx.phase_answers = 0
    metrics(agent, ctx, METRIC, METRIC.replace("320", "180"))
    assert ctx.decisions[-1].reason == "session_limit" and not ctx.pending.follow_up_index


def test_correction_disallows_obsolete_claim(monkeypatch):
    ctx = context(clarification_mode="on")
    agent, _ = setup(monkeypatch)
    metrics(agent, ctx, METRIC, "更正一下，" + METRIC.replace("320", "180"))
    assert ctx.decisions[-1].reason == "explicit_correction"
    assert ctx.answer_records[0].corrected_by == ctx.answer_records[1].question_id
    with pytest.raises(ValueError):
        post._validate(final_row(ctx.answer_records[0], "320 毫秒"), ctx)
    assert not review_records(ctx)[0]["evidence"]


def test_quotes_exact_unambiguous_and_visible(monkeypatch):
    text = "🐍\n我没有使用缓存。第１行。"
    assert locate(text, "我没有使用缓存").start == 2
    assert not locate(text, "使用缓存")
    assert not locate(text, "第1行")
    assert not locate("未优化，未优化", "未优化")
    assert not locate("变化 -1.25%", "1.25%")
    ctx = context()
    submit(ctx, setup(monkeypatch)[0], "甲" * 1600 + "未传递原话" + "乙" * 5200)
    with pytest.raises(ValueError):
        post._validate(final_row(ctx.answer_records[0], "未传递原话"), ctx)


@pytest.mark.parametrize("score,estimate,added", [(2,False,True),(3,False,False),(1,True,False)])
def test_archive_and_grading_only_count_main(monkeypatch, score, estimate, added):
    ctx = context()
    agent, _ = setup(monkeypatch)
    monkeypatch.setattr(post, "has_real_llm", lambda: False)
    submit(ctx, agent)
    submit(ctx, agent)
    root, child = ctx.answer_records
    root.draft_score, root.is_estimate, child.draft_score = score, estimate, 1
    assert len(post._transcript(ctx.answer_records)) == 1
    with pytest.raises(ValueError):
        post._validate(final_row(child), ctx)
    asyncio.run(post.PostAgent().run(ctx))
    assert ctx.scorecard.overall_score == score
    assert len(public_state(ctx)["answer_records"]) == 1
    store = LearningStore(":memory:")
    profile, _ = store.authenticate("tester", "test-password", True, "")
    ctx.learner_id, ctx.completed_at = profile["id"], datetime.now()
    store.archive(ctx)
    store.archive(ctx)
    saved = store.report(ctx.learner_id, ctx.session_id)["answer_records"]
    assert len(saved) == 1 and saved[0]["follow_ups"][0]["question_id"] == child.question_id
    assert "practice_id" not in saved[0]["follow_ups"][0]
    assert store.db.execute("SELECT count(*) FROM attempts").fetchone()[0] == 1
    assert bool(store.overview(ctx.learner_id)["mistakes"]) == added
    store.mark(ctx.learner_id, ctx.session_id, child.question_id, "pending")
    note = store.overview(ctx.learner_id)["mistakes"][0]
    assert note["question_id"] == root.question_id
    assert store.replay(ctx.learner_id, note["practice_id"])[1].question_id == root.question_id
    store.db.close()


def test_retry_and_deadline_discard_unsent_probe(monkeypatch):
    ctx = context(started_at=datetime.now())
    agent, model = setup(monkeypatch)
    store = SessionStore()
    store.create(ctx, "owner")
    flow = InterviewFlow(store, agent, post.PostAgent(), ctx.session_id, "owner")
    original = agent.sync_clock

    def deadline(snapshot, **kwargs):
        if model.await_count:
            snapshot.started_at -= timedelta(hours=1)
        return original(snapshot, **kwargs)

    monkeypatch.setattr(agent, "sync_clock", deadline)
    payload = MessageRequest(question_id="q1", submission_id="attempt", content=ANSWER)

    async def retry():
        await flow.submit(payload)
        return await flow.submit(payload)

    saved = asyncio.run(retry())
    assert len(saved.answer_records) == 1 and saved.status == InterviewStatus.POST
    assert saved.decisions[-1].remaining == 3 and saved.decisions[-1].reason == "deadline"
    assert saved.pending.follow_up_index == 0 and not saved.current_question_id
    model.assert_awaited_once()
    store.db.close()


def test_synthetic_replay_and_shadow_validation():
    from scripts.m11_replay import DATA, read, run, shadow

    groups = read(DATA / "综合评分样例.json")
    replay = run(read(DATA / "试评样例.json"), read(DATA / "模拟评估信号.json"), groups)
    assert len(replay["roles"]) == 6
    assert replay["totals"] == {"planned_ok": [12, 12], "action_ok": [12, 12],
                                 "quote_ok": [12, 12], "blocked": [2, 2]}
    example = groups[0]
    assert shadow(example) == dict(id=example["id"], first=2, shadow=3, status="offline_only")
    assert shadow({**example, "basis": {}})["shadow"] is None
    assert shadow({**example, "updated": {**example["updated"], "depth": True}})["shadow"] is None
    example["basis"]["depth"]["turn"] = 0
    assert shadow(example)["shadow"] is None


def test_pre_m11_snapshot_keeps_original_mode():
    store = SessionStore()
    ctx = context()
    store.create(ctx, "owner")
    with store.db:
        store.db.execute("UPDATE sessions SET snapshot=json_remove(snapshot, '$.followups_enabled', '$.pending')")
    restored = store.load(ctx.session_id, "owner")
    assert restored.legacy_questioning and not restored.followups_enabled
    assert not restored.pending.follow_up_index
    store.db.close()


@pytest.mark.parametrize("policy, scorer", [("v1", "turn-v2"), ("v2.2", "turn-v3.1")])
def test_m11_api_retries_and_voice_share_one_pending_question(monkeypatch, policy, scorer):
    from fastapi.testclient import TestClient
    from app.api import interview
    from app.core.config import settings
    from app.main import app

    for name in ("deepseek_api_key", "qwen_api_key", "volcano_tts_token"):
        monkeypatch.setattr(settings, name, "")
    store = SessionStore()
    monkeypatch.setattr(interview, "sessions", store)
    monkeypatch.setattr(settings, "m11_followups", True)
    monkeypatch.setattr(settings, "m11_styles", True)
    monkeypatch.setattr(settings, "m11_followup_policy", policy)
    monkeypatch.setattr(settings, "m11_official_scorer", scorer)
    with TestClient(app) as client:
        path = "/api/interview/"
        assert client.post(path + "create", data={"interviewer_style": "untrusted"}).status_code == 422
        data = {"duration_minutes": 15, "position": "后端工程师", "interviewer_style": "challenging"}
        state = client.post(path + "create", data=data, files={
            "resume": ("sample.txt", b"Java Spring Boot SQL " * 15)}).raise_for_status().json()
        assert state["interviewer_style"] == "challenging"
        monkeypatch.setattr(settings, "m11_followups", False)
        path += state["session_id"]
        current = client.post(path + "/start").raise_for_status().json()
        for _ in range(2):
            current = client.post(path + "/send", json={"content": "我负责开发订单查询服务。"}).json()
        assert current["current_phase"] == PHASE.value
        agent, model = setup(monkeypatch, "为什么 P95 会下降？" if policy == "v2.2" else "为什么刚才的方案能起作用？")
        monkeypatch.setattr(interview, "_live_agent", agent)
        payload = dict(content=ANSWER, question_id=current["current_question_id"], submission_id="probe",
                       revision=current["revision"])
        state = client.post(path + "/voice/send", json=payload).raise_for_status().json()
        assert state["progress"]["follow_up_index"] == 1 and state["delta"]
        assert state["text"] == model.return_value and "draft_score" not in state["answer_records"][0]
        retry = client.post(path + "/send", json=payload).raise_for_status().json()
        assert retry["current_question_id"] == state["current_question_id"]
        client.post(path + "/pause").raise_for_status()
        assert client.get(path).json()["progress"]["follow_up_index"] == 1
        resumed = client.post(path + "/resume").raise_for_status().json()
        assert resumed["current_question_id"] == state["current_question_id"]
        client.post(path + "/send", json={"content": "我不知道，跳过。"}).raise_for_status()
        model.assert_awaited_once()
        saved = client.post(path + "/finish").raise_for_status().json()
        assert len(saved["answer_records"]) == 3
        assert saved["answer_records"][-1]["follow_ups"][0]["question_id"] == state["current_question_id"]
        expected = "practice-v1-first" if scorer == "turn-v2" else "practice-v1-first-turn-v3.1"
        assert saved["scorecard"]["rules_version"] == expected
    store.db.close()


def test_generating_near_phase_deadline_skips_probe(monkeypatch):
    ctx = context(duration_minutes=15, elapsed_seconds=355)
    agent, model = setup(monkeypatch)
    submit(ctx, agent)
    assert ctx.decisions[-1].reason == "time_limit"
    model.assert_not_awaited()


def test_observation_does_not_change_normal_followup(monkeypatch):
    agent, _ = setup(monkeypatch)
    ctx = context()
    metrics(agent, ctx, METRIC)
    ev = agent._evaluator.evaluate.return_value
    ev.strong_evidence = ["P95 是 180 毫秒"]
    ev.recommended_action = EvalAction.DEEPEN
    submit(ctx, agent, METRIC.replace("320", "180"))
    assert ctx.decisions[-1].conflict_question_id == "q1"
    assert ctx.pending.objective == "mechanism"
    assert not any(r.pending_clarification for r in ctx.answer_records)
