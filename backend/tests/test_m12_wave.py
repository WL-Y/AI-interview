"""Offline regressions for the 550 new main questions and their 110 scenario variants."""
from collections import Counter
import json

import pytest

from app.agent.live.rubrics import by_question
from app.models.interview import PhaseEnum
from app.services.expansion import PUBLISHED
from app.services.question_bank import catalogue
from app.services.training import practice_item
from scripts.m12_snapshots import versions
from scripts.m12_wave import load_versions, material, verify_wave


def test_published_bank_preserves_both_audit_populations_and_complete_evidence():
    previous = versions()[-1]
    assert [len(group) for group in previous] == [600, 166]
    old = {key for group in previous for key, _ in group.values()}
    evidence, usage = verify_wave()
    assert usage["missing"] == 0
    assert Counter(key.startswith("variant:") for key in evidence) == {False: 550, True: 110}
    assert old.isdisjoint(evidence)
    assert set(catalogue()) == {k for k in old.union(evidence) if not k.startswith("variant:")}
    for key, row in material(PUBLISHED).values():
        item = practice_item(key)
        assert (item.text, item.role, item.difficulty) == (row["题干"], row["岗位"], row["难度"])
        assert by_question()[item.text].required_points == tuple(row["要点"])
        assert by_question()[item.text].optional_points == row["加分"]


def test_unreviewed_bonus_is_detected_even_when_text_is_unchanged(tmp_path):
    content = json.loads(PUBLISHED.read_bytes())
    content["families"][-1]["variant"]["bonus"] = "替换为未审核的加分内容"
    path = tmp_path / "modified.json"
    path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf8")
    with pytest.raises(ValueError, match="no longer matches"):
        load_versions(path)


def test_corrected_boundaries_and_mixed_stage_topics():
    q = practice_item("m12:ops-pod:2")
    rule = by_question()[q.text]
    assert "不受" in rule.required_points[0] and "强制阻塞" in rule.critical_errors
    assert "原始输入" in by_question()[practice_item("m12:be-batch:4").text].required_points[1]
    assert practice_item("m12:ops-release:1").phase == PhaseEnum.TECH_FOUNDATION
    assert practice_item("variant:m12-ops-release").phase == PhaseEnum.PROJECT_DEEP_DIVE
    assert practice_item("variant:m12-ml-distill").phase == PhaseEnum.TECH_FOUNDATION
