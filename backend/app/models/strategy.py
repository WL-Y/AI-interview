"""Versioned choices persisted alongside a session, never supplied by a client."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Scorer = Literal["turn-v2", "turn-v3", "turn-v3.1"]
Followup = Literal["v1", "v2", "v2.1", "v2.2"]
FactMatcher = Literal["legacy", "scoped-v1"]
Review = Literal["review-v3", "review-v3.2"]


class Strategy(BaseModel):
    model_config = ConfigDict(frozen=True)
    followup: Followup = "v1"
    facts: FactMatcher = "legacy"
    review: Review = "review-v3"
    shadow_scorer: Scorer | None = None
    shadow_review: Review | None = None
    shadow_boundary: bool = False

    @property
    def signal_version(self) -> Scorer:
        if self.followup == "v1":
            return "turn-v2"
        return "turn-v3.1" if self.followup == "v2.2" else "turn-v3"

    @classmethod
    def legacy(cls, version: Scorer, conservative: bool):
        if version == "turn-v2":
            return cls()
        return cls(followup="v2.1" if conservative else "v2", facts="scoped-v1",
                   review="review-v3.2" if conservative else "review-v3")


class Comparison(BaseModel):
    """Private diagnostics only. A missing value is never counted as a grade."""
    question_id: str | None = None
    official_version: str
    candidate_version: str
    official_score: float | None = Field(default=None, ge=1, le=5)
    candidate_score: float | None = Field(default=None, ge=1, le=5)
    status: Literal["ok", "official_estimate", "candidate_unavailable"]
    crosses_three: bool | None = None
    boundary_state: Literal["consistent", "needs_review", "disagreement", "ownership_unverified",
                            "corroborated_gap", "not_applicable"] | None = None

    @classmethod
    def compare(cls, official, candidate, official_score, candidate_score, *, question_id=None):
        status = ("candidate_unavailable" if candidate_score is None else
                  "official_estimate" if official_score is None else "ok")
        return cls(question_id=question_id, official_version=official, candidate_version=candidate,
                   official_score=official_score, candidate_score=candidate_score, status=status,
                   crosses_three=((official_score < 3) != (candidate_score < 3))
                   if status == "ok" and question_id else None)
