"""Offline split audit, blank review forms and post-pilot counterfactual. Never calls an LLM."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from app.agent.evidence import locate
from app.agent.live.followup_policy import sufficient_detail
from app.models.interview import EvalAction
from app.services.training import practice_item, topics
from scripts.m11_compare import development, stats, VERSIONS
from scripts.m11_replay import DATA, read

KINDS = ("sufficient", "partial", "incorrect", "vague", "skip", "insufficient")
MULTI = ("conflict", "different", "correction", "skip")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def family(key):
    scenario = topics().get(key)
    return scenario.item.id if scenario else key


def review_forms():
    """Join question text by id without ever loading proposed labels or reference points into forms."""
    blind = read(DATA / "盲测输入.json")
    extra = read(DATA / "盲测专用题.json")
    forms = []
    for row in blind["single"] + blind["multi"]:
        key = row["bank_id"]
        item = extra.get(key)
        if item is None:
            question = practice_item(key)
            require(question is not None, key)
            item = {"role": question.role, "text": question.text}
        require(item["role"] == row["role"], row["id"])
        forms.append({"id": row["id"], "role": row["role"], "question": item["text"],
                      "answers": row["turns"] if "turns" in row else [row["answer"]],
                      "actions": [], "required_evidence": [], "forbidden_evidence": [],
                      "score_range": [], "score": None, "below_three": None, "notes": ""})
    return forms


def audit():
    dev, _ = development()
    blind = read(DATA / "盲测输入.json")
    refs = read(DATA / "盲测参考-未审定.json")["labels"]
    labels = {r["id"]: r for r in refs}
    pool = blind["single"] + blind["multi"]
    require(len(refs) == len(labels) == len(pool) == len({r["id"] for r in pool}) == 96, "Duplicate ids")
    require({r["id"] for r in pool} == set(labels), "Missing label")
    exposed = dev + read(DATA / "试评样例.json")["cases"]
    hidden = {family(r["bank_id"]) for r in pool}
    require(not hidden.intersection(family(r["bank_id"]) for r in exposed), "Question family leak")
    roles = {r["role"] for r in dev}
    for part, kinds, repeats in [(dev, KINDS, 1), (blind["single"], KINDS, 2), (blind["multi"], MULTI, 1)]:
        counts = Counter()
        for row in part:
            label = row if part is dev else labels[row["id"]]
            counts[row["role"],label["category"]] += 1
            if "answer" in row:
                require(locate(row["answer"], label["quote"]), row["id"])
                EvalAction(label["expected"]["action"])
            else:
                require(len(row["turns"]) >= 2 and all(row["turns"]), row["id"])
            if part is dev:
                require(practice_item(row["bank_id"]).role == row["role"], row["id"])
            else:
                require(not set(row).intersection({"expected", "category", "quote", "score"}), "Label in input")
        require(counts == Counter({(r,k): repeats for r in roles for k in kinds}), "Unbalanced split")
    require(len(review_forms()) == len(pool), "Incomplete forms")
    return {"development": len(dev), "single": len(blind["single"]), "multi": len(blind["multi"]),
            "blind_families": len(hidden), "overlap": 0}


def replay_guard(path):
    report = read(path)
    cases, digest = development()
    require(report["sample_sha256"] == digest and not report.get("guarded"), "Wrong baseline")
    require(len(report["rows"]) == len(cases), "Incomplete paired evaluation")
    original, revised = [], []
    changed = []
    for case, pair in zip(cases, report["rows"], strict=True):
        for v in VERSIONS:
            row = pair[v]
            require(row["id"] == case["id"] and row["version"] == v, "Sample mismatch")
            require(row["expected"] == case["expected"]["action"], "Action mismatch")
            require(all(c.get("model") == report["model"] for c in row["calls"]), "Mixed model")
        r = pair[VERSIONS[1]]
        action = EvalAction(r["action"])
        if sufficient_detail(action, r["score"], case["answer"], r["evidence"]):
            changed.append(case["id"])
            action = EvalAction.ADVANCE
        original.append(r["match"])
        revised.append(action == r["expected"])
    for v in VERSIONS:
        require(stats([p[v] for p in report["rows"]]) == report["summary"][v], "Summary mismatch")
    return {"source": "offline_replay", "count": len(cases), "initial": sum(original),
            "projected": sum(revised), "changed": changed, "report_sha256": sha256(path.read_bytes()).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--form", type=Path)
    args = parser.parse_args()
    print(audit())
    if args.report:
        print(replay_guard(args.report))
    if args.form:
        with args.form.open("x", encoding="utf-8") as out:
            json.dump(review_forms(), out, ensure_ascii=False, indent=2)
