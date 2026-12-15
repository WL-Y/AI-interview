"""Offline routing-only comparison. Does not call providers or read user accounts."""
from statistics import mean

from app.models.interview import AdaptiveState, AnswerRecord, InterviewContext, PhaseEnum, RoleEnum, Turn
from app.services.question_bank import catalogue, family_ids, select_question


def sample(role, history):
    counts = []
    for group in range(20):
        seen = []
        for n in range(5):
            ctx = InterviewContext(session_id=f"bank-sim-{group}-{n}", target_position=role,
                                   current_phase=PhaseEnum.TECH_FOUNDATION,
                                   adaptive_state=AdaptiveState(current_difficulty=3),
                                   recent_bank_ids=seen.copy() if history else [])
            for j in range(4):
                q = select_question(ctx)
                assert q and q.role == role
                seen.append(q.id)
                ctx.transcript.append(Turn(role=RoleEnum.INTERVIEWER, phase=q.phase, content=q.text))
                ctx.answer_records.append(AnswerRecord(question_id=str(j), question_text=q.text, bank_id=q.id,
                                                        phase=q.phase, dimension="tech_depth", answer_summary=""))
        counts.append((len(set(seen)), len({family_ids()[key] for key in seen})))
    return tuple(round(mean(column), 2) for column in zip(*counts))


if __name__ == "__main__":
    for role in dict.fromkeys(q.role for q in catalogue().values()):
        print(role, sample(role, False), sample(role, True))
