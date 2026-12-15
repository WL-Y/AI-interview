"""Score saved multi-turn probes after generation. No model calls or real user sessions."""
from collections import Counter
from hashlib import sha256
import json

from app.agent.evidence import locate
from app.services.question_bank import normalize
from scripts.m11_gain import INPUT, LABELS, cases
from scripts.m11_replay import DATA, read


def evidence_gain(case, label, row):
    if not row["probe"]:
        return "no_probe"
    if row["index"] != 1 or row["root"] != case["id"] or row["objective"] != row["decision"]["objective"]:
        raise ValueError("Broken follow-up link")
    if row["first_estimate"] or row["estimate"]:
        return "estimate"
    if row["objective"] != label["goal"]:
        return "other_goal"
    quote = label["quote"]
    if normalize(quote) in normalize(case["answer"]) or not locate(case["extra"], quote):
        raise ValueError("Not a novel reference fact")
    if not locate(row["reply"], quote):
        return "not_observed"
    if not any(quote in q and locate(row["reply"], q) for q in row["evidence"]):
        return "not_cited"
    return "confirmed"


def check_prefix(case, label, row):
    d = row["decision"]
    if label["goal"] == "conflict":
        return (bool(d["conflict_question_id"]) and d["objective"] == "scope" and row["pending"]
                and all(t.rstrip("。") in (row["probe"] or "") for t in case["turns"]))
    if d["conflict_question_id"] or d["objective"] == "scope" or row["pending"]:
        return False
    if label["goal"] == "different":
        return not row["corrected"]
    return (row["corrected"] == (label["goal"] == "correction") and not row["probe"]
            and d["action"] == "ADVANCE")


def audit_inputs():
    rows = cases()
    refs = read(LABELS)["labels"]
    labels = {r["id"]:r for r in refs}
    if len(refs) != 48 or set(labels) != {r["id"] for r in rows}:
        raise ValueError("Unpaired labels")
    goals = {"ownership","measurement","mechanism","example","correction","conflict","different","skip"}
    counts = Counter((r["role"],labels[r["id"]]["goal"]) for r in rows)
    if len({r["role"] for r in rows}) != 6 or len(counts) != 48 or {g for _,g in counts} != goals:
        raise ValueError("Unbalanced cases")
    texts = set()
    for r in rows:
        if r["kind"] == "probe":
            quote = labels[r["id"]]["quote"]
            if not locate(r["extra"], quote) or normalize(quote) in normalize(r["answer"]):
                raise ValueError("Bad fact: " + r["id"])
        first = normalize(r["question"] if r["kind"] == "probe" else r["turns"][0])
        if first in texts:
            raise ValueError("Repeated prompt")
        texts.add(first)
    return rows, labels


def summarize(filename):
    rows, labels = audit_inputs()
    report = read(filename)
    if (report["input_sha256"] != sha256(INPUT.read_bytes()).hexdigest()
            or report["labels_sha256"] != sha256(LABELS.read_bytes()).hexdigest()):
        raise ValueError("Inputs or labels changed")
    outcomes, prefix, errors = {}, Counter(), []
    for case,row in zip(rows,report["rows"],strict=True):
        if row["id"] != case["id"] or "error" in row:
            raise ValueError("Incomplete report")
        label = labels[row["id"]]
        if case["kind"] == "probe":
            outcomes[row["id"]] = evidence_gain(case, label, row)
            if row.get("next") and row["next"] == row["objective"]:
                errors.append(row["id"])
        elif check_prefix(case, label, row):
            prefix[label["goal"]] += 1
        else:
            errors.append(row["id"])
    return {"probes":Counter(outcomes.values()), "fixed_prefix":prefix,
            "failed_or_repeated":errors, "details":outcomes}


if __name__ == "__main__":
    print(json.dumps(summarize(DATA/"Flash-multi48.json"),ensure_ascii=False,indent=2))
