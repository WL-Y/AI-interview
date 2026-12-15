"""Session settings must influence adaptive interview behavior."""

from app.agent.live.agent import LiveAgent
from app.models.interview import InterviewContext, InterviewDifficulty, PhaseEnum


def test_challenge_mode_starts_above_standard_difficulty():
    context = InterviewContext(
        difficulty=InterviewDifficulty.CHALLENGE,
        resume_summary="Python FastAPI PostgreSQL",
    )

    state = LiveAgent()._init_adaptive_state(context)

    assert state.current_difficulty == 4
    assert "python" in state.skills
    assert "database" in state.skills


def test_phase_budget_scales_with_selected_duration():
    agent = LiveAgent()
    short = InterviewContext(duration_minutes=15)
    long = InterviewContext(duration_minutes=40)

    assert agent._phase_time_budget(short, PhaseEnum.TECH_FOUNDATION) == 360
    assert agent._phase_time_budget(long, PhaseEnum.TECH_FOUNDATION) == 960
