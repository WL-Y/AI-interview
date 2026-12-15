"""Build an offline, searchable view of both reviews, edits and retests from verified evidence."""
import json
from pathlib import Path

from app.services.training import topics
from scripts import m12_revision as revision, m12_variants as variants, m12_zhipu as glm
from scripts.m12_quality_report import usage, validate
from scripts.m12_snapshots import differences, versions


def report():
    old, first, current = versions()
    primary, scenarios, calls = [], [], []
    for cross in (False, True):
        before = glm.restore(glm.CROSS_OUTPUT if cross else glm.OUTPUT, old[0], cross)
        validate(old[0], before, cross)
        primary.append(before["reviews"])
        path = glm.ROOT / ("variants-alignment.json" if cross else "variants-review.json")
        review = variants.verify(path, variants.batch_for(old[1], cross), cross)
        calls.extend(review["calls"])
        scenarios.append(review["reviews"])
    passes = []
    for path, a, b in ((revision.OUTPUT, old, first), (revision.FINAL, first, current)):
        check = variants.verify(path, revision.batch_for(a, b))
        calls.extend(check["calls"])
        passes.append(check["reviews"])
    rows = []
    for j, (initial, final) in enumerate((primary, scenarios)):
        changes = differences(old[j], current[j])
        for key, row in current[j].values():
            review, cross = initial[key], final[key]
            level = int(max(review["code"]))
            issue = level > 0 or cross["code"] != "一致"
            tests = [r.get(key) for r in passes]
            if (issue and key not in changes) or (key in changes and not any(tests)):
                raise ValueError(f"Unaddressed or unverified finding for {key}")
            item = {field: value for field, value in row.items() if field not in ("编号", "主问题")}
            group = topics()[key]
            links = group.members if j else [group.item.id]
            rows.append(dict(key=key, item=item, links=links, variant=bool(j), level=level, issue=issue,
                             review=review, cross=cross, changes=changes.get(key, {}), tests=tests))
    rows.sort(key=lambda r: (not r["issue"], not r["variant"], r["cross"]["code"] == "一致",
                            -r["level"], not r["changes"], r["key"]))
    return dict(rows=rows, levels=glm.LEVELS, usage=usage(calls))


def render(data, title="题库修订明细", scope="变式审核和复测"):
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    template = Path(__file__).with_name("m12_revision_template.html").read_text(encoding="utf-8")
    template = template.replace("题库修订明细", title).replace("变式审核和复测", scope)
    (glm.ROOT / (title + ".html")).write_text(template.replace("/*PAYLOAD*/null", payload), encoding="utf-8")
    print(len(data["rows"]), data["usage"])


if __name__ == "__main__":
    render(report())
