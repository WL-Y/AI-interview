"""InterviewContext — the shared blackboard across Prep / Live / Post phases.

Adaptive Interview Agent models (v2):
- SkillEstimate: Bayesian-like per-skill belief (score 0-100 + confidence 0-1)
- EvaluatorOutput: structured assessment from the hidden Evaluator agent
- AdaptiveState: the evolving interview state that drives question selection
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.models.personalization import SessionPlan
from app.models.strategy import Comparison, Scorer, Strategy


# ════════════════════════════════════════════════════════════════
# Enums
# ════════════════════════════════════════════════════════════════

class PhaseEnum(StrEnum):
    INTRODUCTION = "introduction"       # 自我介绍
    PROJECT_DEEP_DIVE = "project_deep_dive"  # 项目深挖
    TECH_FOUNDATION = "tech_foundation"  # 技术基础
    Q_AND_A = "q_and_a"                 # 反问环节


class CompetencyDimension(StrEnum):
    TECH_DEPTH = "tech_depth"           # 技术深度
    PROJECT_EXPERIENCE = "project_experience"  # 项目经验
    COMMUNICATION = "communication"     # 表达沟通
    ROLE_FIT = "role_fit"               # 岗位匹配度


class InterviewStatus(StrEnum):
    PREP = "prep"      # Prep 已完成，等待开始
    LIVE = "live"      # 面试进行中
    PAUSED = "paused"  # 面试暂停中
    POST = "post"      # 作答结束，scorecard 存在时报告就绪
    ABORTED = "aborted"


class InterviewDifficulty(StrEnum):
    WARMUP = "warmup"
    STANDARD = "standard"
    CHALLENGE = "challenge"


class InterviewerStyle(StrEnum):
    PROFESSIONAL = "professional"
    GUIDED = "guided"
    CHALLENGING = "challenging"


class RoleEnum(StrEnum):
    INTERVIEWER = "interviewer"
    CANDIDATE = "candidate"
    SYSTEM = "system"


class UnderstandingType(StrEnum):
    """How the evaluator classifies a candidate's answer."""
    GENUINE = "genuine_understanding"
    PARTIAL = "partial_understanding"
    MEMORIZED = "memorized_answer"
    LUCKY_GUESS = "lucky_guess"
    MISCONCEPTION = "misconception"
    INSUFFICIENT = "insufficient_evidence"


class EvalAction(StrEnum):
    """Recommended next action from the evaluator."""
    DEEPEN = "DEEPEN"               # Answer good → probe deeper
    CLARIFY = "CLARIFY"             # Answer vague → ask for specifics
    CHALLENGE = "CHALLENGE"         # Seems memorized → counterexample / derivation
    HINT = "HINT"                   # Candidate close → small hint
    EASIER = "EASIER"               # Too hard → reduce difficulty
    ADVANCE = "ADVANCE"             # Enough evidence → next topic
    VERIFY_EXPERIENCE = "VERIFY_EXPERIENCE"  # Check if candidate really did it
    END = "END"                     # Sufficient evidence overall


# ════════════════════════════════════════════════════════════════
# Adaptive State — skill tracking (doc Section 4, 9)
# ════════════════════════════════════════════════════════════════

class SkillEstimate(BaseModel):
    """Bayesian-like per-skill belief. Score and confidence are separate —
    low confidence means 'need more evidence', not 'candidate is bad'. (doc §9)"""
    score: int = Field(default=50, ge=0, le=100, strict=True)             # 0-100
    confidence: float = Field(default=0.1, ge=0, le=1, strict=True)     # 0-1
    evidence_count: int = Field(default=0, ge=0, strict=True)
    importance: float = Field(default=0.5, ge=0, le=1, strict=True)     # 0-1 — how important this skill is for the role


class AnswerIssue(StrEnum):
    ADEQUATE = "adequate"
    KNOWLEDGE_GAP = "knowledge_gap"
    INCOMPLETE = "incomplete"
    INCORRECT = "incorrect"
    INSUFFICIENT = "insufficient"
    SKIP = "skip"


class EvaluatorOutput(BaseModel):
    """Structured output from the hidden Evaluator agent. (doc Section 5)"""
    # Assessment scores (0-4 per doc §Step 2)
    is_estimate: bool = False
    model: str = ""
    fallback_reason: str = ""
    correctness: int = Field(default=0, ge=0, le=4, strict=True)
    depth: int = Field(default=0, ge=0, le=4, strict=True)
    reasoning: int = Field(default=0, ge=0, le=4, strict=True)
    practicality: int = Field(default=0, ge=0, le=4, strict=True)
    communication: int = Field(default=0, ge=0, le=4, strict=True)

    # Classification
    understanding_type: UnderstandingType = UnderstandingType.INSUFFICIENT

    # Evidence
    strong_evidence: list[str] = Field(default_factory=list)
    weak_evidence: list[str] = Field(default_factory=list)
    problematic_evidence: list[str] = Field(default_factory=list)

    # Versioned, advisory signals. Only exact quotes from this turn qualify as coverage.
    issue: AnswerIssue | None = None
    boundary: Literal["meets", "missing", "error"] | None = None
    target: str = ""
    covered: dict[str, str] = Field(default_factory=dict)

    # Gap detection
    detected_gap: str = ""

    # Skill updates (delta to apply to adaptive state)
    skill_updates: dict[str, SkillEstimate] = Field(default_factory=dict)

    # Recommendation for Interviewer
    recommended_action: EvalAction = EvalAction.ADVANCE
    recommended_probe: str = ""


class AdaptiveState(BaseModel):
    """The evolving interview state that drives adaptive questioning. (doc Section 4)"""
    # Per-skill estimates — key: skill name (e.g. "database", "system_design")
    skills: dict[str, SkillEstimate] = Field(default_factory=dict)

    # Per-skill coverage ratio (0-1)
    coverage: dict[str, float] = Field(default_factory=dict)

    # Current topic tracking
    current_topic: str = ""
    turns_on_topic: int = 0
    max_turns_per_topic: int = 4     # Safety cap — don't dwell forever
    hints_given: int = 0

    # Phase-level tracking
    phase_topics_covered: list[str] = Field(default_factory=list)

    # Difficulty adaptation
    current_difficulty: int = 3      # 1-5, adjusted dynamically


# ════════════════════════════════════════════════════════════════
# Question Plan
# ════════════════════════════════════════════════════════════════

class Question(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:8])
    phase: PhaseEnum
    text: str
    competency_dimension: CompetencyDimension
    follow_up_strategy: str = ""       # 追问策略描述
    follow_up_asked: bool = False      # 是否已追问过
    draft_score: Optional[int] = None  # Live 阶段草稿分 (1-5)


class QuestionPlan(BaseModel):
    position: str                       # 岗位方向
    questions: list[Question] = Field(default_factory=list)
    time_budget: dict[str, int] = Field(default_factory=lambda: {
        "introduction": 120,            # 秒
        "project_deep_dive": 480,
        "tech_foundation": 480,
        "q_and_a": 120,
    })


# ════════════════════════════════════════════════════════════════
# Turn / Transcript
# ════════════════════════════════════════════════════════════════

class Turn(BaseModel):
    role: RoleEnum
    content: str
    phase: PhaseEnum
    timestamp: datetime = Field(default_factory=datetime.now)
    question_id: Optional[str] = None   # 绑定的题目 id


# ════════════════════════════════════════════════════════════════
# Answer Record
# ════════════════════════════════════════════════════════════════

class ReviewGuide(BaseModel):
    points: list[str]
    specific: bool
    criteria: dict[str, int]
    follow_up: str
    version: str


class QuestionLink(BaseModel):
    root_question_id: str = ""
    parent_question_id: str = ""
    follow_up_index: int = Field(default=0, ge=0, le=2)
    objective: str = ""


class Decision(BaseModel):
    question_id: str
    suggested: EvalAction
    action: EvalAction
    reason: str
    objective: str = ""
    remaining: int
    rejection: str = ""
    conflict_question_id: str = ""
    version: str = "followup-v1"


class Span(BaseModel):
    start: int
    end: int


class AnswerRecord(QuestionLink):
    answer_issue: AnswerIssue | None = None
    covered: dict[str, str] = Field(default_factory=dict)
    superseded: list[Span] = Field(default_factory=list)
    corrected_by: str = ""
    pending_clarification: bool = False
    phase: PhaseEnum | None = None
    review: ReviewGuide | None = None
    sub_scores: dict[str, int] = Field(default_factory=dict)
    evidence: list[str] = Field(default_factory=list)
    gap: str = ""
    model: str = ""
    fallback_reason: str = ""
    prompt_version: str = ""
    question_id: str
    question_text: str
    is_estimate: bool = False
    bank_id: str = ""
    source_url: str = ""
    answer_summary: str                 # LLM 摘要
    dimension: CompetencyDimension
    draft_score: Optional[int] = None   # 1-5
    notes: str = ""                     # 面试官备注
    candidate_answer: str = ""          # 候选人原始回答（供前端展示反馈）


# ════════════════════════════════════════════════════════════════
# ScoreCard (Post phase output)
# ════════════════════════════════════════════════════════════════

class DimensionScore(BaseModel):
    span: Span | None = None
    question_id: str = ""
    quote: str = ""
    requirement: str = ""
    dimension: CompetencyDimension
    score: int = Field(ge=1, le=5, strict=True)
    comment: str


class ScoreCard(BaseModel):
    is_estimate: bool = False
    overall_score: float | None = Field(default=None, ge=1, le=5)
    role: str = ""
    weights: dict[CompetencyDimension, int] = Field(default_factory=dict)
    missing: list[CompetencyDimension] = Field(default_factory=list)
    readiness: str = ""
    readiness_note: str = ""
    model: str = ""
    rules_version: str = ""
    prompt_version: str = ""
    fallback_reason: str = ""
    dimension_scores: list[DimensionScore] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    improvement_plan: str = ""


# ════════════════════════════════════════════════════════════════
# InterviewContext — the central blackboard
# ════════════════════════════════════════════════════════════════

class InterviewContext(BaseModel):
    session_id: str = Field(default_factory=lambda: uuid4().hex)
    learner_id: str = ""  # Private binding, never taken from submitted profile data.
    replay_text: str = ""
    replay_phase: PhaseEnum | None = None
    status: InterviewStatus = InterviewStatus.PREP

    # ── Prep writes ───────────────────────────────────
    candidate_profile: str = ""         # 候选人画像摘要
    resume_summary: str = ""            # 简历摘要
    jd_summary: str = ""
    job_description: str = ""
    resume_warnings: list[str] = Field(default_factory=list)
    target_position: str = ""
    focus_question_id: str = ""
    training_variant_id: str = ""
    interviewer_style: InterviewerStyle = InterviewerStyle.PROFESSIONAL
    evaluator_version: Scorer = "turn-v2"
    strategy: Strategy | None = None
    interview_plan: SessionPlan | None = None
    comparisons: list[Comparison] = Field(default_factory=list)
    probe_coverage: dict[str, dict[str, str]] = Field(default_factory=dict)

    @property
    def policy(self) -> Strategy:
        return self.strategy or Strategy.legacy(self.evaluator_version, self.conservative_probes)

    conservative_probes: bool = False
    legacy_questioning: bool = False
    followups_enabled: bool = True
    clarification_mode: Literal["off", "observe", "on"] = "observe"
    pending: QuestionLink = Field(default_factory=QuestionLink)
    decisions: list[Decision] = Field(default_factory=list)
    difficulty: InterviewDifficulty = InterviewDifficulty.STANDARD
    duration_minutes: int = Field(default=25, ge=10, le=60)
    competency_dimensions: list[CompetencyDimension] = Field(default_factory=list)
    question_plan: Optional[QuestionPlan] = None

    # ── Live writes ───────────────────────────────────
    current_phase: PhaseEnum = PhaseEnum.INTRODUCTION
    current_question_index: int = 0
    transcript: list[Turn] = Field(default_factory=list)
    answer_records: list[AnswerRecord] = Field(default_factory=list)

    # ── Adaptive state (v2) ────────────────────────────
    adaptive_state: Optional[AdaptiveState] = None  # The evolving skill/coverage tracker
    last_evaluation: Optional[EvaluatorOutput] = None  # Most recent evaluator assessment
    adaptive_mode: bool = True           # Whether to use adaptive questioning (vs static plan)

    # ── Progress tracking ──────────────────────────────
    total_questions: int = 0            # Total questions (estimated in adaptive mode)
    answered_questions: int = 0         # Number of questions answered so far
    elapsed_seconds: int = 0            # Elapsed time in seconds
    paused_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    paused_seconds: float = 0
    phase_started_at_second: int = 0
    phase_answers: int = 0
    submissions: dict[str, str] = Field(default_factory=dict)
    last_answer_offset: int = 0
    last_answer_revision: int = 0
    current_question_id: str = ""
    current_bank_id: str = ""
    recent_bank_ids: list[str] = Field(default_factory=list, max_length=50)
    current_source_url: str = ""
    revision: int = 0

    # ── Post writes ───────────────────────────────────
    scorecard: Optional[ScoreCard] = None

    # Metadata
    created_at: datetime = Field(default_factory=datetime.now)
    completed_at: Optional[datetime] = None
