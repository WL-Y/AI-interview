"""Published, offline M12 practice packs. Drafts never enter the runtime loader."""
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.interview import PhaseEnum

PUBLISHED = Path(__file__).resolve().parents[2] / "data" / "m12.json"
REFERENCE_HOSTS = frozenset({
    "google.aip.dev", "docs.cloud.google.com", "kubernetes.io", "docs.docker.com",
    "otexts.com", "stats.stackexchange.com", "docs.aws.amazon.com", "www.w3.org",
    "developer.mozilla.org", "react.dev", "vuejs.org", "scikit-learn.org",
    "www.postgresql.org", "pandas.pydata.org", "www.gov.uk",
})
SKILLS = {"数据分析师": "data_analysis", "产品经理": "product", "DevOps/SRE": "cloud",
          "前端工程师": "javascript", "后端工程师": "system_design", "算法工程师": "machine_learning"}
Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=150,
                                        pattern=r"^[^\x00-\x1f<>]+$")]


class Material(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    text: Line
    points: tuple[Line, Line]
    bonus: Line
    mistake: Line
    alternative: Line | None = None
    phase: Literal[PhaseEnum.TECH_FOUNDATION, PhaseEnum.PROJECT_DEEP_DIVE] | None = None
    difficulty: Literal[2, 3, 4] | None = None

    @model_validator(mode="after")
    def check(self):
        if not self.text.endswith("？") or self.text.count("？") != 1 or "?" in self.text or len(self.text) < 13:
            raise ValueError(f"Expected a single question: {self.text}")
        if len({self.text, *self.points, self.bonus, self.mistake, self.alternative}) != 6:
            raise ValueError(f"Repeated rubric element: {self.text}")
        return self


class Family(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    slug: str = Field(pattern=r"^[a-z]{2,3}-[a-z0-9-]{2,32}$")
    role: str
    phase: Literal[PhaseEnum.TECH_FOUNDATION, PhaseEnum.PROJECT_DEEP_DIVE]
    topic: str = Field(min_length=2, max_length=40)
    reference: str = ""
    questions: tuple[Material, ...] = Field(min_length=5, max_length=5)
    variant: Material

    @model_validator(mode="after")
    def check_reference(self):
        if self.reference:
            link = urlsplit(self.reference)
            if (link.scheme != "https" or link.netloc not in REFERENCE_HOSTS
                    or not link.path or link.query or link.fragment):
                raise ValueError("Unapproved reference URL")
        return self

    def entries(self):
        for n, (level, q) in enumerate(zip((2, 2, 3, 3, 4), self.questions, strict=True), 1):
            yield f"m12:{self.slug}:{n}", q.difficulty or level, q

    def routing(self, material: Material):
        phase = material.phase or self.phase
        return phase, "project_experience" if phase == PhaseEnum.PROJECT_DEEP_DIVE else SKILLS[self.role]

    @property
    def variant_id(self):
        return "variant:m12-" + self.slug


class Release(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal[1]
    origin: Literal["editorial+deepseek-flash"]
    families: tuple[Family, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check(self):
        if len({f.slug for f in self.families}) != len(self.families):
            raise ValueError("Repeated family ID")
        if any(f.role not in SKILLS for f in self.families):
            raise ValueError("Unknown role")
        return self


@lru_cache(maxsize=1)
def families():
    return Release.model_validate_json(PUBLISHED.read_bytes()).families
