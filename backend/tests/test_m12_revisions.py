"""Offline integrity, routing and answer-key regression checks on the published revision."""
from collections import Counter
import json

import pytest

from app.agent.live.rubrics import by_question
from app.agent.scoring import guide_for, guides
from app.models.interview import InterviewContext, PhaseEnum
from app.services.question_bank import catalogue, normalize
from app.services.training import practice_item, topics
from scripts import m12_revision, m12_variants
from scripts.m12_snapshots import HISTORY, differences, restore_version, versions


def test_each_variant_has_independent_metadata_and_complete_public_context():
    data = m12_variants.material()
    assert len(data) == 276
    parents = Counter()
    for key, row in data.values():
        assert key.startswith("variant:")
        scenario = topics()[key]
        parents.update(scenario.members)
        assert row["主问题"] == [[catalogue()[k].text, guides()[k][1]] for k in scenario.members]
        assert set(row) <= {"编号", "岗位", "阶段", "难度", "主题", "题干", "要点",
                            "加分", "错误示例", "等价解法", "主问题"}
    assert parents == Counter(list(catalogue()))
    for key, scenario in topics().items():
        item = practice_item(key)
        ctx = InterviewContext(target_position=item.role, current_phase=item.phase, current_bank_id=key)
        guide = guide_for(ctx, item.text)
        expected = scenario.points if key.startswith("variant:") else guides()[key][1]
        assert guide.specific and len(guide.points) == 2 and tuple(guide.points) == tuple(expected), key
    titles = [q.text for q in catalogue().values()] + [r["题干"] for _, r in data.values()]
    assert len(set(map(normalize, titles))) == len(titles)
    cross, plan, _, _ = m12_variants.batch_for(data, True)
    assert sorted(i for _, _, ns in plan for i in ns) == list(data)
    assert all("主问题" not in row for _, row in cross.values())
    sql = topics()["variant:sql-speed"]
    assert catalogue()[sql.members[0]].phase == PhaseEnum.PROJECT_DEEP_DIVE
    assert (sql.item.phase, sql.item.skill) == (PhaseEnum.TECH_FOUNDATION, "database")
    assert topics()["variant:jvm"].item.skill == "java"
    assert topics()["variant:m12-da-dash"].item.skill == "project_experience"


@pytest.mark.parametrize("key,expected", [
    ("redis:616", "绝对到期时间"), ("redis:636", "惰性清理"),
    ("redis:526", "I/O 线程"), ("redis:345", "跳表"), ("redis:160", "持有者"),
    ("redis:723", "noeviction"), ("java:15", "字节码"),
])
def test_answer_guides_match_the_question(key, expected):
    assert expected in "".join(guides()[key][1])


@pytest.mark.parametrize("key,positive,negative", [
    ("be-retry", "冲突", "最后到达"), ("fe-reader", "已选日期", "删掉"),
    ("fe-state", "重试", "置灰"), ("pm-help", "等待时长", "关闭全部"),
])
def test_bonus_never_rewards_the_known_counterexample(key, positive, negative):
    scenario = topics()["variant:m12-" + key]
    rubric = by_question()[scenario.item.text]
    assert rubric.required_points == scenario.points
    assert positive in rubric.optional_points and negative not in rubric.optional_points
    assert negative in rubric.critical_errors


def test_review_versions_are_reversible_and_include_indirect_changes():
    old, first, current = versions()
    for before, after in ((old, first), (first, current)):
        direct = {k for a, b in zip(before, after) for k in differences(a, b)}
        reviewed = {k for k, _ in m12_revision.batch_for(before, after)[0].values()}
        assert direct <= reviewed
        for key in reviewed - direct:
            assert key.startswith("variant:") and direct.intersection(topics()[key].members)
    last = json.loads(HISTORY.read_bytes())[-1]
    last["changes"].clear()
    with pytest.raises(ValueError, match="reconstruct"):
        restore_version(current, last)
