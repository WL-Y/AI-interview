"""Deterministic scoring, grounded evidence and focus-practice regression tests."""
import asyncio
import json
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import pytest

from app.agent import scoring
from app.agent.live import evaluator
from app.agent.post import agent as post
from app.api import interview
from app.core.config import settings
from app.main import app
from app.models.interview import (
    AnswerRecord, CompetencyDimension as Dim, DimensionScore, EvaluatorOutput,
    InterviewContext, PhaseEnum,
)
from app.services.question_bank import catalogue
from app.services.session_store import SessionStore


def test_review_material_covers_every_banked_question():
    assert len(catalogue()) == len(scoring.guides()) == 1150
    for item in catalogue().values():
        ctx = InterviewContext(current_bank_id=item.id, current_phase=item.phase)
        guide = scoring.guide_for(ctx, item.text)
        assert guide.specific and len(guide.points) == 2 and sum(guide.criteria.values()) == 100
        assert all(point.strip() for point in guide.points)
        assert not scoring.guide_for(ctx, "模型追问了另一个问题").specific


def test_public_bank_and_focus_practice(monkeypatch):
    for name in ("deepseek_api_key", "qwen_api_key", "volcano_tts_token"):
        monkeypatch.setattr(settings, name, "")
    store = SessionStore()
    monkeypatch.setattr(interview, "sessions", store)
    with TestClient(app) as client:
        path = "/api/interview/"
        rows = client.get(path + "questions").raise_for_status().json()
        assert len(rows) == 1150 and all("points" not in q for q in rows)
        assert client.post(path + "create", data={"focus_question_id":"bogus"}).status_code == 400
        assert {row["id"] for row in rows} == set(catalogue())
        for qid, item in catalogue().items():
            client.cookies.clear()
            ctx = client.post(path + "create", data={"focus_question_id": qid}).raise_for_status().json()
            base = path + ctx["session_id"]
            current = client.post(base + "/start").json()
            assert current["total_questions"] == 1
            assert current["transcript"][0]["content"] == item.text
            assert current["current_phase"] == item.phase
            answered = client.post(base + "/send", json={"content": "先结合业务条件讨论适用范围。"}).json()
            assert answered["status"] == "post" and "review" not in answered["answer_records"][0]
            report = client.post(base + "/finish").raise_for_status().json()
            record = report["answer_records"][0]
            assert record["bank_id"] == qid
            assert record["review"]["specific"]
            assert record["review"]["points"] == scoring.guides()[qid][1]
            assert record["source_url"] == item.url
            assert report["scorecard"]["role"] == item.role
            assert report["scorecard"]["is_estimate"]
            assert len(report["scorecard"]["dimension_scores"]) == 1
    store.db.close()


def test_role_weights_normalize_missing_and_zero_coverage():
    assert all(sum(row) == 100 for row in scoring.PROFILES.values())
    _, pm = scoring.role_profile(InterviewContext(target_position="AI 产品经理"))
    _, algo = scoring.role_profile(InterviewContext(target_position="算法工程师"))
    rows = [DimensionScore(dimension=Dim.TECH_DEPTH, score=5, comment="专业"),
            DimensionScore(dimension=Dim.COMMUNICATION, score=1, comment="表达")]
    assert scoring.overall(rows, pm) == 2.5
    assert scoring.overall(rows, algo) == 4.0
    assert scoring.overall(rows[:1], pm) == 5
    assert scoring.overall([], pm) is None
    assert scoring.overall(rows, dict.fromkeys(Dim, 0)) is None


def test_phase_uses_its_own_criteria():
    scores = EvaluatorOutput(communication=4, reasoning=4)
    scores_by_phase = {phase: scoring.draft_score(scores, scoring.guide_for(
        InterviewContext(current_phase=phase), "问")) for phase in PhaseEnum}
    assert scores_by_phase[PhaseEnum.INTRODUCTION] == scores_by_phase[PhaseEnum.Q_AND_A] == 5
    assert scores_by_phase[PhaseEnum.TECH_FOUNDATION] == 2


@pytest.mark.parametrize("bad", [False, -1, 5, "4", 2.8])
def test_invalid_turn_scores_are_not_coerced(bad):
    raw = json.dumps(dict(correctness=bad, depth=1, reasoning=1, communication=1, practicality=1))
    with pytest.raises(ValueError):
        evaluator.EvaluatorAgent()._parse_result(raw, None)


def test_only_exact_answer_excerpts_are_counted(monkeypatch):
    model = AsyncMock()
    monkeypatch.setattr(evaluator, "llm_invoke", model)
    monkeypatch.setattr(evaluator, "has_real_llm", lambda: True)
    body = dict(correctness=2, depth=1, reasoning=1, communication=1, practicality=1,
                strong_evidence=["本人实现了批处理", "延迟减少九成"])
    model.return_value = json.dumps(body)
    ev = evaluator.EvaluatorAgent()
    verified = asyncio.run(ev.evaluate("问题", "本人实现了批处理。", "", None))
    assert verified.strong_evidence == ["本人实现了批处理"] and not verified.is_estimate
    rejected = asyncio.run(ev.evaluate("问题", "没有这段经历。", "", None))
    assert rejected.is_estimate and not rejected.strong_evidence


@pytest.mark.parametrize("invalid", ["none", "quote", "requirement", "id", "wrong_dimension", "boolean"])
def test_final_review_requires_verifiable_jd_and_answer(monkeypatch, invalid):
    ctx = InterviewContext(target_position="算法工程师", job_description="负责模型部署和推理优化")
    for i, dim in enumerate((Dim.TECH_DEPTH, Dim.PROJECT_EXPERIENCE, Dim.COMMUNICATION)):
        ctx.answer_records.append(AnswerRecord(question_id=str(i), dimension=dim,
            question_text="题目", candidate_answer=f"第{i}题我做了模型部署和推理优化", answer_summary="", draft_score=3))
    rows = [dict(dimension=dim.value, question_id=str(i%3), score=4, comment="有具体例子",
                 quote=f"第{i%3}题我做了模型部署", requirement="负责模型部署" if dim==Dim.ROLE_FIT else "")
            for i, dim in enumerate(Dim)]
    if invalid=="quote":
        rows[-1]["quote"] = "模型并未得到的证据"
    if invalid=="requirement":
        rows[-1]["requirement"] = "简历以外的新岗位"
    if invalid=="id":
        rows[-1]["question_id"] = "other"
    if invalid=="wrong_dimension":
        rows[0]["dimension"], rows[1]["dimension"] = rows[1]["dimension"], rows[0]["dimension"]
    if invalid=="boolean":
        rows[0]["score"] = True
    monkeypatch.setattr(post, "has_real_llm", lambda: True)
    monkeypatch.setattr(post, "llm_invoke", AsyncMock(return_value=json.dumps(
        {"dimension_scores": rows, "overall_score": 1})))
    asyncio.run(post.PostAgent().run(ctx))
    assert ctx.scorecard.is_estimate == (invalid != "none")
    if invalid == "none":
        assert ctx.scorecard.overall_score == 4 and ctx.scorecard.missing == []
        assert ctx.scorecard.readiness == "可以挑战下一轮"
    else:
        assert ctx.scorecard.missing == [Dim.ROLE_FIT]
        assert not ctx.scorecard.strengths


def test_long_review_keeps_every_question_and_prep_preserves_tail(monkeypatch):
    from app.agent.prep.agent import PrepAgent
    monkeypatch.setattr(settings, "deepseek_api_key", "")
    monkeypatch.setattr(settings, "qwen_api_key", "")
    summary = asyncio.run(PrepAgent()._summarise_resume("工作经历" * 500 + "使用 PyTorch 训练模型"))
    assert "PyTorch" in summary
    rows = [AnswerRecord(question_id=str(i), question_text="问题", candidate_answer="长" * 8000,
                         dimension=Dim.TECH_DEPTH, answer_summary="") for i in range(27)]
    packed = post._transcript(rows)
    assert len(packed)==27 and packed[0]["question_id"]=="0" and packed[-1]["question_id"]=="26"
