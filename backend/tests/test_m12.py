"""Offline checks for the editorial pipeline, holdout isolation and reference attribution."""
from collections import Counter
import json

import pytest

from app.agent.live.rubrics import by_question
from app.models.interview import InterviewContext, PhaseEnum
from app.services.expansion import Family, PUBLISHED, Release
from app.services.question_bank import catalogue, select_question
from app.services.training import topics
from scripts.m12_release import HOLDOUT, verify


def test_published_pack():
    release = Release.model_validate_json(PUBLISHED.read_bytes())
    assert sum(verify(release).values()) == 865
    assert Counter(q.role for q in catalogue().values()) == {
        "前端工程师": 190, "后端工程师": 195, "算法工程师": 195, "数据分析师": 189, "产品经理": 192, "DevOps/SRE": 189,
    }
    assert sum(bool(f.reference) for f in release.families) == 34
    for group in release.families:
        for key, level, m in group.entries():
            item = catalogue()[key]
            assert item.difficulty == level and item.url == group.reference
            assert topics()[key].item.id == group.variant_id
            assert by_question()[m.text].required_points == m.points


def test_import_refuses_invalid_reference_repeated_points_and_unknown_fields():
    row = json.loads(PUBLISHED.read_text(encoding="utf-8"))["families"][0]
    for url in ("https://www.w3.org.example.org/", "javascript:alert(1)", "http://www.w3.org/"):
        with pytest.raises(ValueError):
            Family.model_validate({**row, "reference": url})
    with pytest.raises(ValueError):
        Family.model_validate({**row, "extra": "unexpected"})
    row["questions"][0]["points"][1] = row["questions"][0]["points"][0]
    with pytest.raises(ValueError):
        Family.model_validate(row)


def test_duplicate_and_holdout_fail_closed_and_preserve_ids():
    release = Release.model_validate_json(PUBLISHED.read_bytes())
    group = release.families[0]
    hidden = next(iter(json.loads(HOLDOUT.read_text(encoding="utf-8")).values()))["text"]
    for text, reason in [(hidden, "Duplicate"), (group.questions[0].text + "请说明", "Near duplicate"),
                         (group.questions[0].text, "Duplicate"), ("另外一个完全不同的问题", "Published")]:
        modified = group.model_copy(update={"variant": group.variant.model_copy(update={"text": text})})
        updated = release.model_copy(update={"families": (modified, *release.families[1:])})
        with pytest.raises(ValueError, match=reason):
            verify(updated, release if reason == "Published" else None)


def test_prior_practice_changes_selection_without_changing_other_users():
    ctx = InterviewContext(target_position="产品经理", current_phase=PhaseEnum.TECH_FOUNDATION)
    first = select_question(ctx)
    repeat = ctx.model_copy(update={"recent_bank_ids": [first.id]})
    assert select_question(repeat).id != first.id
    assert select_question(ctx) == first
