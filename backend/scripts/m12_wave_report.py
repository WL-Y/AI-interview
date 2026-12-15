"""Render the two-batch expansion, including before/after evidence, without provider access."""
from app.services.training import topics
from scripts import m12_zhipu as glm
from scripts.m12_revision_report import render
from scripts.m12_snapshots import differences
from scripts.m12_wave import PUBLISHED, load_versions, verify_wave


def report():
    snapshots = load_versions(PUBLISHED)
    changes = differences(snapshots[0], snapshots[-1])
    reviews, usage = verify_wave()
    rows = []
    for key, info in snapshots[-1].values():
        (_, review), (_, cross), *followups = reviews[key]
        level = int(max(review["code"]))
        issue = level > 0 or cross["code"] != "一致"
        variant = key.startswith("variant:")
        group = topics()[key]
        links = group.members if variant else [group.item.id]
        tests = [None] * (len(snapshots) - 1)
        for name, test in followups:
            tests[int(name.split("-")[-1]) - 1] = test
        rows.append(dict(key=key, item=info, links=links, variant=variant, level=level, issue=issue,
                         review=review, cross=cross, changes=changes.get(key, {}), tests=tests))
    rows.sort(key=lambda r: (not r["issue"], not r["variant"], r["cross"]["code"] == "一致",
                            -r["level"], not r["changes"], r["key"]))
    return dict(rows=rows, levels=glm.LEVELS, usage=usage)


if __name__ == "__main__":
    render(report(), "新增题目审核明细", "本批审核和复测")
