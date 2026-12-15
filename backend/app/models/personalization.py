"""Private, serializable state for newly planned interviews only."""
from typing import Literal

from pydantic import BaseModel, Field


class ProjectFocus(BaseModel):
    # Only vocabulary labels, never the source paragraph, employer, or a user-supplied prompt.
    tags: list[str]
    contribution: bool = False
    measures: list[str] = Field(default_factory=list)


class SessionPlan(BaseModel):
    version: Literal["m13.1"] = "m13.1"
    role: str
    level: Literal["entry", "standard", "experienced"] = "standard"
    projects: list[ProjectFocus] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)
    # Maps stable topic IDs to relative priorities, resume-backed prompts and target levels.
    priorities: dict[str, float] = Field(default_factory=dict)
    project_priorities: dict[str, float] = Field(default_factory=dict)
    anchors: dict[str, str] = Field(default_factory=dict)
    targets: dict[str, int] = Field(default_factory=dict)
    project_percent: int = 40
    active_topic: str = ""
    active_prefix: str = ""
    actual_level: int | None = None
    practised: list[str] = Field(default_factory=list)
