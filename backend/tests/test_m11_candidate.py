"""Candidate policy, evidence handling, split isolation and mock-only pair execution."""
import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app.agent.live import evaluator
from app.agent.live.agent import LiveAgent
from app.agent.live.followup_policy import decide, sufficient_detail
from app.agent.live.scoped_facts import facts, reconcile
from app.core.config import settings
from app.models.interview import (
    AnswerIssue, AnswerRecord, CompetencyDimension, EvalAction, EvaluatorOutput,
    InterviewContext, PhaseEnum, RoleEnum, Turn,
)
from app.services import llm_service
from scripts.m11_audit import audit, review_forms
from scripts.m11_compare import compare


def record(text, qid="one", **kwargs):
    return AnswerRecord(question_id=qid, root_question_id="one", question_text="你是如何处理这个问题的？",
                        candidate_answer=text, answer_summary="", phase=PhaseEnum.PROJECT_DEEP_DIVE,
                        dimension=CompetencyDimension.PROJECT_EXPERIENCE, evidence=[text], **kwargs)


def candidate(*records):
    return InterviewContext(current_phase=PhaseEnum.PROJECT_DEEP_DIVE, evaluator_version="turn-v3",
                            answer_records=list(records), conservative_probes=True)


def signal(text, **kwargs):
    data = dict(strong_evidence=[text], recommended_action=EvalAction.DEEPEN, issue=AnswerIssue.INCOMPLETE,
                target="example", recommended_probe="请举例")
    ev = EvaluatorOutput(**{**data, **kwargs})
    evaluator.validate_signals(ev, text)
    return ev


def test_default_and_candidate_independent(monkeypatch):
    text = "用版本号检查更新"
    response = json.dumps(dict(correctness=3, depth=2, reasoning=2, practicality=2, communication=3,
                               strong_evidence=[text], issue="knowledge_gap", target="example",
                               detected_gap="他只会背诵答案", covered={"example": "不存在的原话", "mechanism": text}))
    invoke = AsyncMock(return_value=response)
    monkeypatch.setattr(evaluator, "has_real_llm", lambda: True)
    monkeypatch.setattr(evaluator, "llm_invoke", invoke)
    agent = evaluator.EvaluatorAgent()
    ctx = InterviewContext()
    assert ctx.evaluator_version == "turn-v2"
    for version in ["turn-v2", "turn-v3"]:
        ev = asyncio.run(agent.evaluate("原理", text, "", None, version=version,
                                         group_context=[{"answer":["组内历史"]}]))
        prompt = invoke.await_args.args[0]
        assert not ev.is_estimate
        if version == "turn-v2":
            assert "组内历史" not in prompt and not ev.covered and ev.issue is None
        else:
            assert "组内历史" in prompt and ev.covered == {"mechanism": text}
            assert ev.issue == AnswerIssue.INCOMPLETE and "背诵" not in ev.detected_gap
            assert "knowledge_gap" in invoke.await_args.kwargs["system_prompt"]


@pytest.mark.parametrize("text,issue,target,expected", [
    ("我们组实现了索引改造", "insufficient", "measurement", "VERIFY_EXPERIENCE"),
    ("我改了缓存，预测速度更快了", "insufficient", "measurement", "CLARIFY"),
    ("我不知道如何选择，但了解基本流程", "knowledge_gap", "mechanism", "DEEPEN"),
    ("这道题已经答完了", "adequate", "boundary", "ADVANCE"),
    ("索引一定会加快所有操作", "incorrect", "mechanism", "CHALLENGE"),
])
def test_action_priority(text, issue, target, expected):
    ev = signal(text, issue=issue, target=target, problematic_evidence=[text] if issue=="incorrect" else [])
    assert decide(candidate(record(text)), ev, 4).action == expected


def test_unsupported_error_and_hint():
    answer = "数据库支持事务"
    ctx = candidate(record(answer))
    ev = signal(answer, issue="incorrect", target="boundary")
    assert ev.issue == AnswerIssue.INSUFFICIENT and not ev.target
    assert decide(ctx, ev, 4).action == EvalAction.ADVANCE
    ev = signal(answer, target="hint", recommended_action=EvalAction.HINT, recommended_probe="提示")
    assert decide(ctx, ev, 4).action == EvalAction.ADVANCE


def test_covered_targets_and_retracted_spans():
    old = record("例如用户表使用了覆盖索引", covered={"mechanism":"使用了覆盖索引"})
    now = record("而且监控了耗时", "two", follow_up_index=1)
    ctx = candidate(old, now)
    ev = signal(now.candidate_answer, target="mechanism")
    assert decide(ctx, ev, 3).reason == "covered"
    old.covered.clear()
    assert decide(ctx, ev, 3).action == EvalAction.DEEPEN
    assert decide(ctx, signal(now.candidate_answer), 3).reason == "covered"


def test_detail_guard_requires_independent_quotes_and_no_challenge():
    text = "有条件地读取缓存，再检查记录是否失效。"
    quotes = ["有条件地读取缓存", "检查记录是否失效"]
    assert sufficient_detail(EvalAction.DEEPEN, 4, text, quotes)
    assert not sufficient_detail(EvalAction.DEEPEN, 4, text, [quotes[0], "读取缓存"])
    assert not sufficient_detail(EvalAction.DEEPEN, 3, text, quotes)
    assert not sufficient_detail(EvalAction.CHALLENGE, 4, text, quotes)


BASE = "报表接口优化后，周一 9 点到 10 点生产环境 P95 为 200 毫秒。"


@pytest.mark.parametrize("changed,conflict", [
    ("报表接口优化后，星期一 09:00 至 10:00 线上 P95 为 0.3 秒。", True),
    ("报表接口优化后，星期一 09:00 至 10:00 线上 P95 为 0.2 秒。", False),
    ("报表接口优化后，周一 9 点到 10 点生产环境中位数为 120ms。", False),
    ("报表接口优化后，周一 9 点到 10 点测试环境 P95 为 80ms。", False),
    ("报表接口优化后，周一 10 点到 11 点生产环境 P95 为 80ms。", False),
    ("报表接口优化后，周一 9 点到 10 点生产环境 P95 约为 310ms。", False),
    ("另一个请求 P95 为 120ms。", False),
])
def test_match_equal_scope(changed, conflict):
    result, corrected = reconcile([record(BASE), record(changed, "two")])
    assert bool(result) == conflict and not corrected


def test_rates_and_correction_are_scope_local():
    one = record("结算流程上线后，周六 11 点到 12 点生产环境成功率为 80%。")
    two = record(one.candidate_answer.replace("80%", "90％"), "two")
    assert reconcile([one, two])[0]
    one.pending_clarification = two.pending_clarification = True
    third = record("更正一下，" + one.candidate_answer, "three")
    assert reconcile([one, two, third]) == (None, True)
    assert not one.corrected_by and two.corrected_by == "three" and not facts(two)
    assert not one.pending_clarification and not two.pending_clarification
    other = record(one.candidate_answer.replace("80%", "5 个百分点"), "four")
    assert reconcile([one, other]) == (None, False)


def test_correction_does_not_hide_other_claims():
    old = record("活跃率的分母是注册用户。取消率的分母是下单人数。" + BASE)
    now = record("更正一下，活跃率的分母是登录用户。" + BASE.replace("200", "100"), "two")
    conflict, corrected = reconcile([old, now])
    assert conflict and not corrected and len(old.superseded) == 1
    stale = old.superseded[0]
    assert old.candidate_answer[stale.start:stale.end] == "活跃率的分母是注册用户"


def test_interviewer_uses_fixed_question_for_verified_misconception(monkeypatch):
    text = "事务永远不会回滚"
    ctx = candidate()
    ctx.current_question_id = "a"
    ctx.transcript = [Turn(role=RoleEnum.INTERVIEWER, content="事务如何处理失败？", phase=ctx.current_phase)]
    ev = signal(text, issue="incorrect", problematic_evidence=[text])
    agent = LiveAgent()
    monkeypatch.setattr(agent._evaluator, "evaluate", AsyncMock(return_value=ev))
    generator = AsyncMock()
    monkeypatch.setattr("app.agent.live.agent.llm_invoke", generator)
    reply = asyncio.run(agent.on_candidate_message(ctx, text))
    assert "不成立" in reply.content and ctx.decisions[-1].action == EvalAction.CHALLENGE
    assert ctx.answer_records[0].prompt_version == "turn-v3"
    generator.assert_not_awaited()


def test_splits_and_blinded_forms():
    assert audit() == {"development":36,"single":72,"multi":24,"blind_families":22,"overlap":0}
    forms = review_forms()
    assert len(forms) == 96
    assert not any({"category","expected","quote","bank_id"} & r.keys() for r in forms)
    assert all(r["score"] is None and not r["actions"] for r in forms)


def test_pairs_and_metrics_are_isolated(monkeypatch, tmp_path):
    async def respond(request):
        messages = json.loads(request.content)["messages"]
        await asyncio.sleep(0)
        answer = messages[-1]["content"].split("## Candidate Answer\n")[1].split("\n")[0]
        assert "expected" not in messages[-1]["content"]
        content = json.dumps(dict(correctness=3, depth=2, reasoning=2, practicality=2, communication=3,
                                  strong_evidence=[answer], issue="adequate", recommended_action="ADVANCE"))
        return httpx.Response(200, json={"model":"mock","choices":[{"message":{"content":content}}],
                                        "usage":{"total_tokens":len(answer)}})
    monkeypatch.setattr(settings, "deepseek_base_url", "https://api.deepseek.com")
    monkeypatch.setattr(settings, "deepseek_api_key", "local-dummy")
    monkeypatch.setattr(settings, "m11_followups", True)
    monkeypatch.setattr(llm_service, "_new_client", lambda:httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    report = asyncio.run(compare(tmp_path/"pairs.json", 3))
    for p in report["rows"]:
        assert p["turn-v2"]["calls"][0]["total_tokens"] == p["turn-v3"]["calls"][0]["total_tokens"]
        assert p["turn-v2"]["issue"] is None and p["turn-v3"]["issue"] == "adequate"
    assert report["summary"]["turn-v2"]["calls"] == report["summary"]["turn-v3"]["calls"] == 3
