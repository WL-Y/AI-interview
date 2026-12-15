"""Offline regression coverage for question routing, provenance and model fallbacks."""
import asyncio
from collections import Counter
import re
from unittest.mock import AsyncMock

import pytest

from app.agent.live import agent
from app.core.config import settings
from app.models.interview import (
    AdaptiveState, EvaluatorOutput, InterviewContext, InterviewStatus, PhaseEnum, RoleEnum, Turn,
)
from app.services.question_bank import items, normalize, resolve_role, select_question


def test_sources_have_pinned_revisions_and_unique_questions():
    sourced = [item for item in items() if item.url.startswith("https://github.com/")]
    assert sum(bool(item.role) and item.id.startswith('local:') for item in items()) == 93
    assert Counter(item.role for item in sourced) == {
        "前端工程师": 53, "后端工程师": 78, "算法工程师": 48, "产品经理": 13,
    }
    assert len({item.id for item in sourced}) == len({normalize(item.text) for item in sourced}) == 192
    for item in sourced:
        assert re.fullmatch(r"https://github.com/[^/]+/[^/]+/blob/[0-9a-f]{40}/.+#L\d+", item.url)
        assert item.url.endswith("#L" + item.id.split(":")[1])
        if item.id.split(":")[0] in {"transformer", "rag", "evaluation"}:
            assert "？" in item.text or "?" in item.text


def test_role_and_skill_filters():
    ctx = InterviewContext(target_position="JavaScript", current_phase=PhaseEnum.TECH_FOUNDATION)
    assert resolve_role(ctx) == "前端工程师"
    assert "java" not in agent.LiveAgent()._init_adaptive_state(ctx).skills
    ctx.target_position = "Python 后端开发"
    ctx.resume_summary = "Python Django MongoDB JavaScript"
    assert "golang" not in agent.LiveAgent()._init_adaptive_state(ctx).skills
    assert select_question(ctx).skill != "java"
    ctx = InterviewContext(target_position="机械工程师", current_phase=PhaseEnum.TECH_FOUNDATION)
    assert select_question(ctx).role == ""
    ctx.target_position = "前端开发工程师"
    for level in (2, 3, 4):
        ctx.adaptive_state = AdaptiveState(current_difficulty=level)
        assert select_question(ctx).difficulty == level


@pytest.mark.parametrize("duration", [15, 25, 40])
@pytest.mark.parametrize(("role", "cv", "github"), [
    ("前端开发工程师", "JavaScript React TypeScript", True),
    ("Java 后端工程师", "Java Spring Boot MySQL Redis", True),
    ("AI 产品经理", "AI 大模型 需求分析 效果评估", True),
    ("算法工程师", "PyTorch 自然语言处理 Transformer", True),
    ("数据分析师", "分析报表", False),
    ("DevOps/SRE", "Linux Kubernetes", False),
])
def test_full_practice_without_repetition(monkeypatch, duration, role, cv, github):
    monkeypatch.setattr(settings, "deepseek_api_key", "")
    monkeypatch.setattr(settings, "qwen_api_key", "")
    live = agent.LiveAgent()
    ctx = InterviewContext(session_id="routing-regression", target_position=role,
                           duration_minutes=duration, resume_summary=cv)

    async def play():
        ctx.transcript.append(await live.on_start(ctx))
        for i in range(35):
            text = f"我在项目中负责选型、验证与测试，按相同环境下的耗时对比并分析原因。第{i}次。"
            ctx.transcript.append(Turn(role=RoleEnum.CANDIDATE, content=text, phase=ctx.current_phase))
            ctx.transcript.append(await live.on_candidate_message(ctx, text))
            if ctx.status == InterviewStatus.POST:
                break

    asyncio.run(play())
    records = ctx.answer_records
    assert ctx.status == InterviewStatus.POST
    assert ctx.total_questions == len(records)
    assert len({normalize(row.question_text) for row in records}) == len(records)
    assert len({row.question_id for row in records}) == len(records)
    assert {turn.phase for turn in ctx.transcript} == set(PhaseEnum)
    assert live.get_progress(ctx)["coverage_pct"] > 0
    assert any(row.source_url.startswith('https://github.com/') for row in records) == github


@pytest.mark.parametrize("timeout", [True, False])
def test_model_receives_question_and_duplicate_or_timeout_falls_back(monkeypatch, timeout):
    # Ensure this fallback test exercises attribution regardless of future ranking changes.
    item = next(q for q in items() if q.id == "web:67")
    monkeypatch.setattr(agent, "select_question", lambda ctx, **kwargs: item)
    ctx = InterviewContext(session_id="source-test-0", target_position="前端工程师", resume_summary="JavaScript React TypeScript",
                           current_phase=PhaseEnum.TECH_FOUNDATION)
    previous = "你如何组织一场代码评审？"
    ctx.transcript.append(Turn(role=RoleEnum.INTERVIEWER, content=previous, phase=ctx.current_phase))
    model = AsyncMock(side_effect=TimeoutError if timeout else None, return_value=previous)
    monkeypatch.setattr(agent, "has_real_llm", lambda: True)
    monkeypatch.setattr(agent, "llm_invoke", model)
    question = asyncio.run(agent.LiveAgent()._generate_next_question(ctx, EvaluatorOutput()))
    assert item.text in model.await_args.args[0]
    assert question == item.text and ctx.current_source_url == item.url and item.url
