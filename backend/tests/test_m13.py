"""Offline checks for the released switches, matching, evidence and long-term history."""
import json
from pathlib import Path

import pytest

from app.agent.evidence import group_assessment
from app.agent.live.agent import LiveAgent
from app.agent.live.followup_policy import decide, measured
from app.agent.strategy import configure
from app.api.interview import public_state
from app.core.config import Settings
from app.models.interview import AdaptiveState, AnswerRecord, EvalAction, EvaluatorOutput, InterviewContext, PhaseEnum
from app.models.strategy import Strategy
from app.services import personalization as plan
from app.services.question_bank import catalogue, family_ids, select_question
from app.services.training import topics, skill_history
from scripts.m13_compare import CASES


def context(cv="负责 React 组件库", jd="", phase=plan.PROJECT, role="前端工程师"):
    ctx = InterviewContext(target_position=role, current_phase=phase, session_id="matching",
                           resume_summary=cv, adaptive_state=AdaptiveState(current_difficulty=3))
    ctx.interview_plan = plan.build_plan(ctx, cv, jd)
    return ctx


def record(answer, **other):
    args = dict(question_id="q", root_question_id="q", question_text="如何验证优化有效？",
                phase=plan.PROJECT, answer_summary="", dimension="project_experience",
                candidate_answer=answer, evidence=[answer], draft_score=2)
    return AnswerRecord(**{**args, **other})


def test_published_config_and_frozen_session():
    settings = Settings(_env_file=Path(__file__).resolve().parents[1] / ".env.example")
    ctx = context()
    configure(ctx, settings)
    assert settings.m13_enabled and settings.m11_clarification == "on"
    assert ctx.evaluator_version == "turn-v3.1" and ctx.policy.signal_version == "turn-v3.1"
    assert ctx.policy == Strategy(followup="v2.2", facts="scoped-v1", review="review-v3.2")
    saved = ctx.model_dump_json()
    settings.m11_followup_policy = "v1"
    assert InterviewContext.model_validate_json(saved) == ctx
    assert InterviewContext.model_validate({}).interview_plan is None


def test_alias_targets_exist_for_the_role_and_phase():
    for role, entries in plan.index()[0].items():
        for label, _, tech, project in entries:
            for keys, phase in ((tech, plan.TECH), (project, plan.PROJECT)):
                for key in keys:
                    assert topics()[key].item.role == role
                    assert any(catalogue()[m].phase == phase for m in topics()[key].members), (label, key)


@pytest.mark.parametrize("slug,a,b,answer", CASES)
@pytest.mark.parametrize("phase", [plan.TECH, plan.PROJECT])
def test_six_roles_have_distinct_first_questions_for_contrasting_profiles(slug, a, b, answer, phase):
    role = catalogue()["m12:" + slug].role
    choices = []
    for cv in (a, b):
        ctx = context(cv, phase=phase, role=role)
        first = select_question(ctx)
        assert (first.role, first.phase) == (role, phase)
        choices.append(first.id)
        ctx.current_bank_id = first.id
        question = plan.activate(ctx, first)
        assert plan.canonical_question(ctx, question) == first.text
        if phase == plan.PROJECT:
            assert ctx.interview_plan.active_prefix and question.endswith(first.text)
            assert plan.canonical_question(ctx, question + "补充") != first.text
        assert family_ids()[select_question(ctx).id] != family_ids()[first.id]
    assert choices[0] != choices[1]


def test_no_jd_or_negation_as_owned_project_and_no_cv_in_public_state():
    ctx = context("没有使用过 React。负责 Vue 升级，内部代号蓝鹤。", "熟练掌握 React，要求 8 年工作经验")
    p = ctx.interview_plan
    assert p.requirements == ["React"] and p.level == "standard"
    assert "React" not in p.anchors.values() and "Vue" in p.anchors.values()
    assert "蓝鹤" not in p.model_dump_json()
    state = public_state(ctx)
    assert "interview_plan" not in state and "蓝鹤" not in json.dumps(state, ensure_ascii=False)
    ctx.focus_question_id = "m12:fe-state:1"
    assert plan.build_plan(ctx, ctx.resume_summary, "") is None


@pytest.mark.parametrize("cv,share", [("应届毕业生", 30), ("前端开发", 40), ("6 年开发经验", 50)])
def test_phase_budgets_and_independent_levels(cv, share):
    ctx = context(cv)
    agent = LiveAgent()
    assert ctx.interview_plan.project_percent == share
    assert sum(agent._phase_time_budget(ctx, p) for p in PhaseEnum) == 1500
    assert agent._phase_time_budget(ctx, plan.PROJECT) == 15 * share
    item = select_question(ctx)
    plan.activate(ctx, item)
    r = record("我负责落地", bank_id=item.id)
    for field in (dict(is_estimate=True), dict(follow_up_index=1), dict(bank_id="other")):
        plan.observe(ctx, r.model_copy(update=field))
        assert not ctx.interview_plan.targets
    plan.observe(ctx, r)
    assert ctx.interview_plan.targets == {family_ids()[item.id]: max(2, item.difficulty - 1)}
    ctx.current_phase = PhaseEnum.INTRODUCTION
    plan.activate(ctx, select_question(ctx))
    assert ctx.interview_plan.actual_level is None and not ctx.interview_plan.active_prefix
    assert plan.adjust(4, 5) == 4 and plan.adjust(2, 1) == 2


def test_distinct_recent_formal_attempts_only():
    key = "variant:react-state"
    one, two, three = topics()[key].members[:3]
    role = topics()[key].item.role

    def event(q, score, position=role, estimate=False):
        return dict(practice_id=q, score=score, role=position, estimate=estimate)

    events = [event(one, 5), event(one, 2), event(two, 2), event(three, 5, estimate=True),
              event(two, 5, "后端工程师")]
    history = skill_history(events, role)
    assert len(history) == 1 and history[0]["count"] == history[0]["mean"] == 2
    assert history[0]["level"] == "优先巩固"
    assert plan.build_plan(context(), "", "", history).targets == {key: 2}
    assert not plan.build_plan(context(), "", "", skill_history(events[:2], role)).targets


@pytest.mark.parametrize("answer,has_measurement", [
    ("我把超时时间设为300ms，缓存有效期设为5秒。", False),
    ("P95 的目标是 200ms。", False),
    ("P95 从 300ms 降到 120ms。", True),
    ("按同一小时的 P95 比较，原来 800ms，后来 320ms。", True),
    ("没有测延迟，原来设置的是 10 秒。", False),
    ("调整后错误率为0.1%。", True),
])
def test_measurement_not_configuration(answer, has_measurement):
    assert measured(answer) == has_measurement
    ctx = context()
    ctx.strategy = Strategy(followup="v2.2", facts="scoped-v1")
    ctx.answer_records = [record(answer, covered={"measurement": answer})]
    ev = EvaluatorOutput(recommended_action=EvalAction.CLARIFY, target="measurement",
                         detected_gap="实测指标", issue="insufficient")
    decision = decide(ctx, ev, slots=4)
    assert decision.objective == ("" if has_measurement else "measurement")


def test_supplement_is_diagnostic_only_and_requires_independent_verified_evidence():
    root = record("我负责缓存优化。")
    quote = "P95 从 300ms 降到 120ms"
    child = record(quote, question_id="c", follow_up_index=1, objective="measurement", draft_score=5,
                   answer_issue="adequate", covered={"measurement": quote}, sub_scores={"correctness": 3})
    assert group_assessment(root, [child, child]) == {"score": 3, "confirmed": 1, "state": "supplemented"}
    assert root.draft_score == 2
    for change in (dict(is_estimate=True), dict(answer_issue="incorrect"), dict(pending_clarification=True),
                   dict(covered={"measurement": "P95 为 100ms"}), dict(candidate_answer=quote * 2)):
        assert group_assessment(root, [child.model_copy(update=change)])["score"] == 2
    assert group_assessment(root, [child.model_copy(update={"objective": "hint"}), child])["score"] == 2
    assert group_assessment(root.model_copy(update={"is_estimate": True}), [child]) is None
