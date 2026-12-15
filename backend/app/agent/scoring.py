"""Versioned interview practice rules independent of the language model and API."""
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
import json

from app.models.interview import (CompetencyDimension as Dim, DimensionScore, EvaluatorOutput,
                                  InterviewContext, PhaseEnum, ReviewGuide)
from app.services.expansion import families
from app.services.training import topics
from app.services.question_bank import DATA, items, resolve_role

RULES = "practice-v1"
# Baseline product choices in the order technical, project, communication, role fit.
PROFILES = {
    "前端工程师": (35, 30, 20, 15),
    "后端工程师": (40, 30, 15, 15),
    "算法工程师": (45, 25, 15, 15),
    "产品经理": (15, 30, 25, 30),
    "数据分析师": (35, 25, 20, 20),
    "DevOps/SRE": (35, 35, 15, 15),
    "通用岗位": (30, 30, 20, 20),
}

# Each question type has different criteria, all on a 0–4 scale.
STAGES = {
    PhaseEnum.INTRODUCTION: (Dim.COMMUNICATION, {"communication": 70, "reasoning": 30},
        ["交代目标岗位和相关经历", "用具体例子说明个人贡献"],
        "哪一项成果最能说明你适合这个岗位？"),
    PhaseEnum.PROJECT_DEEP_DIVE: (Dim.PROJECT_EXPERIENCE,
        {"practicality": 40, "reasoning": 30, "depth": 20, "communication": 10},
        ["明确情境、约束和本人的决策", "说明备选方案及验证结果"],
        "如果重新做一次，你会怎样验证这个决策的效果？"),
    PhaseEnum.TECH_FOUNDATION: (Dim.TECH_DEPTH,
        {"correctness": 40, "depth": 25, "reasoning": 20, "practicality": 15},
        ["解释关键概念和工作机制", "举出适用条件、边界和验证方法"],
        "能用一个最小例子验证刚才的解释吗？"),
    PhaseEnum.Q_AND_A: (Dim.COMMUNICATION, {"communication": 60, "reasoning": 40},
        ["问题指向职责、协作方式或成功标准", "说明答案会怎样影响你的选择"],
        "如果只能再问一个问题，你最希望确认哪项具体预期？"),
}


@lru_cache(maxsize=1)
def guides():
    points = json.loads((DATA / "answer_guides.json").read_text(encoding="utf-8"))
    points.update({key: list(m.points) for f in families() for key, _, m in f.entries()})
    return {q.id: (q.text, points[q.id]) for q in items() if q.id in points}


def guide_for(ctx: InterviewContext, question: str) -> ReviewGuide:
    _, weights, generic, follow = STAGES[ctx.current_phase]
    scenario = topics().get(ctx.current_bank_id) if ctx.current_bank_id.startswith("variant:") else None
    original, points = (scenario.item.text, list(scenario.points)) if scenario else guides().get(
        ctx.current_bank_id, ("", generic))
    # Do not apply a reference answer to a new question merely inspired by a bank item.
    matched = bool(original and question.strip() == original.strip())
    return ReviewGuide(points=points if matched else generic, specific=matched,
                       criteria=weights, follow_up=follow, version=RULES)


def role_profile(ctx: InterviewContext) -> tuple[str, dict[Dim, int]]:
    role = resolve_role(ctx) or "通用岗位"
    return role, dict(zip((Dim.TECH_DEPTH, Dim.PROJECT_EXPERIENCE, Dim.COMMUNICATION, Dim.ROLE_FIT),
                          PROFILES[role], strict=True))


def round_score(value, precision="0.1"):
    return Decimal(str(value)).quantize(Decimal(precision), rounding=ROUND_HALF_UP)


def draft_score(evaluation: EvaluatorOutput, guide: ReviewGuide) -> int:
    total = sum(getattr(evaluation, key) * weight for key, weight in guide.criteria.items())
    raw = 1 + int(round_score(Decimal(total) / 100, "1"))
    if raw == 2 and evaluation.boundary == "meets":
        return 3
    if raw == 3 and evaluation.boundary in ("missing", "error"):
        return 2
    return raw


def overall(scores: list[DimensionScore], weights: dict[Dim, int]) -> float | None:
    used = sum(weights[row.dimension] for row in scores)
    if not used:
        return None
    total = sum(row.score * weights[row.dimension] for row in scores)
    return float(round_score(Decimal(total) / used))
