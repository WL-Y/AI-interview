"""Model defaults must never leak state between interview sessions."""

from app.models.interview import AdaptiveState, InterviewContext, InterviewDifficulty


def test_interview_context_collections_are_isolated():
    first = InterviewContext()
    second = InterviewContext()

    first.competency_dimensions.append("tech_depth")

    assert second.competency_dimensions == []


def test_adaptive_state_collections_are_isolated():
    first = AdaptiveState()
    second = AdaptiveState()

    first.coverage["python"] = 0.5

    assert second.coverage == {}


def test_interview_setup_is_part_of_session_contract():
    context = InterviewContext(
        target_position="高级后端工程师",
        difficulty=InterviewDifficulty.CHALLENGE,
        duration_minutes=40,
    )

    assert context.target_position == "高级后端工程师"
    assert context.difficulty == InterviewDifficulty.CHALLENGE
    assert context.duration_minutes == 40
