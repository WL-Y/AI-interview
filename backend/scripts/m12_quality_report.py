"""Verify saved model evidence against the exact bank and generate a local read-only report."""
from collections import Counter
from pathlib import Path
from itertools import combinations
import json

from app.services.question_bank import normalize
from scripts.m12_snapshots import versions
from scripts.m12_zhipu import (CROSS, FORMAT_NOTE, digest, CROSS_OUTPUT, DIMS, LEVELS, MODEL, ROOT, OUTPUT, jobs, parse_pairs,
                              parse_reviews, restore)


def validate(data, report, cross=False):
    tasks = jobs(data, cross)
    calls = report["calls"]
    rows = report["reviews"]
    if set(rows) != {key for key, _ in data.values()}:
        raise ValueError("Missing or extra review")
    if any(c["seq"] != i or c["state"] == "pending" for i, c in enumerate(calls, 1)):
        raise ValueError("Missing call or pending request")
    accepted = Counter()
    for n, (key, _) in data.items():
        v = rows[key]
        c = calls[v["call"]-1]
        kind, _, expected = tasks[c["job"]]
        if c.get("local_numbering") and (not cross or c.get("prompt_sha256") != digest(CROSS + FORMAT_NOTE)):
            raise ValueError("Local-numbering protocol changed")
        row = [v[k] for k in ("n", "code", "quote", "reason", "fix")]
        if (kind != ("alignment" if cross else "review") or c["seq"] != v["call"] or c.get("status") != 200 or
                c["state"] not in ("ok", "incomplete") or n not in expected or
                key not in parse_reviews({"rows": [row]}, data, c["requested"], cross)):
            raise ValueError(f"Evidence or provenance failed for {key}")
        accepted[v["call"]] += 1
    if any(accepted[c["seq"]] != c.get("accepted", 0) for c in calls):
        raise ValueError("Accepted count differs from row count")
    expected_roles = {role for kind, role, _ in tasks if kind == "pairs"}
    if set(report["pairs"]) != expected_roles:
        raise ValueError("Missing role comparison")
    for i, (kind, role, numbers) in enumerate(tasks):
        if kind != "pairs":
            continue
        if not any(c["job"] == i and c["state"] == "ok" and c["status"] == 200
                   and c["requested"] == numbers for c in calls):
            raise ValueError(f"Missing successful role comparison for {role}")
        pairs = report["pairs"][role]
        obj = {"count": len(numbers), "pairs": [[rows[a]["n"], rows[b]["n"], tag, why] for a,b,tag,why in pairs]}
        if parse_pairs(obj, data, numbers) != pairs:
            raise ValueError(f"Invalid pairs for {role}")


def usage(calls):
    keys = ("prompt_tokens", "completion_tokens", "total_tokens")
    known = [c for c in calls if all(type(c.get(k)) is int for k in keys)]
    return dict(requests=len(calls), missing=len(calls)-len(known),
                **{k: sum(c[k] for c in known) for k in keys})


def similarity(data):
    grams = {}
    for key, row in data.values():
        text = normalize(row["题干"])
        grams[key] = set(zip(text, text[1:]))
    pairs = []
    for a, b in combinations(grams, 2):
        ratio = 2 * len(grams[a] & grams[b]) / (len(grams[a]) + len(grams[b]))
        if ratio >= .72:
            pairs.append([a, b, "字面相似", f"字符二元组 Dice 相似度 {ratio:.1%}，须区分相同模板与相同考点。"])
    return pairs


def write_report():
    data = versions()[0][0]
    report = restore(OUTPUT, data)
    validate(data, report)
    alignment = restore(CROSS_OUTPUT, data, True)
    validate(data, alignment, True)
    pilot = json.loads((ROOT / "glm54-audit.json").read_bytes())
    if (pilot["manifest"]["source_sha256"] != report["manifest"]["source_sha256"]
            or pilot["manifest"]["model"] != MODEL or pilot["reviews"] or pilot["pairs"]):
        raise ValueError("Pilot does not match this bank or contains accepted rows")
    calls = report["calls"]
    rows = []
    for _, (key, info) in data.items():
        review = report["reviews"][key]
        cross = alignment["reviews"][key]
        rows.append(dict(id=key, item=info, **review, level=int(max(review["code"])), cross=cross))
    pairs = [p for group in report["pairs"].values() for p in group]
    stats = {"model": MODEL, "hash": report["manifest"]["source_sha256"],
             "counts": [sum(r["level"] == n for r in rows) for n in range(4)],
             "pilot": usage(pilot["calls"]), "audit": usage(calls),
             "total": usage(pilot["calls"] + calls + alignment["calls"]), "pairs": len(pairs),
             "alignment": usage(alignment["calls"]),
             "risks": dict(Counter(row["cross"]["code"] for row in rows)),
             "dimensions": DIMS, "levels": LEVELS,
             "attempts": dict(Counter(c["state"] for c in calls))}
    payload = dict(stats=stats, rows=rows, pairs=pairs + similarity(data))
    view = Path(__file__).with_name("m12_template.html").read_text(encoding="utf-8")
    serial = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    html = view.replace("/*PAYLOAD*/null", serial)
    (ROOT / "题库审核明细.html").write_text(html, encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    write_report()
