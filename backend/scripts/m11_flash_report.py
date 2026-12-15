"""Recompute the Flash pilot offline without sending data to any providers."""
from collections import Counter
from hashlib import sha256
import json

from app.agent.live.boundary import Finding, POINTS, adjudicate, validate
from app.agent.live.rubrics import RUBRICS
from scripts.m11_compare import development
from scripts.m11_gain_report import summarize
from scripts.m11_replay import DATA, read


def usage(report):
    calls = [c for row in report["rows"] for c in row["calls"]]
    if len(calls) > report["max_calls"] or any(c.get("status") != 200 or c.get("model") != "deepseek-flash"
                                                for c in calls):
        raise ValueError("Incomplete or mixed run")
    return {"requests":len(calls), **{k:sum(c[k] for c in calls)
                                     for k in ("prompt_tokens","completion_tokens","total_tokens")}}


def review():
    dev, digest = development()
    initial = DATA / "Flash-31-baseline.json"
    previous = read(initial)
    check = read(DATA / "Flash-boundary.json")
    if (previous["sample_sha256"] != digest or check["input_sha256"] != sha256(initial.read_bytes()).hexdigest()
            or previous["model"] != check["model"]):
        raise ValueError("Mismatched data")
    evidence = {r["id"]:r for r in check["rows"]}
    glm = read(DATA / "Zhipu-54.json")
    scores, states = {}, {}
    matched = 0
    for case, row, judge in zip(dev, previous["rows"], glm["rows"], strict=True):
        key = case["id"]
        if key != row["id"] or key != judge["id"] or row["expected"] != case["expected"]["action"]:
            raise ValueError("Misaligned questions")
        matched += row["action"] == row["expected"]
        raw = row["raw"]
        scores[key] = {"reference":judge["assessment"]["score"], "weighted":raw, "v31":row["score"],
                       "single_review":row["score"],"conservative":row["score"]}
        if key not in evidence:
            continue
        audit = evidence.pop(key)
        if audit["raw"] != raw or audit["prior"] != row["score"]:
            raise ValueError("Score mismatch")
        finding = Finding(audit["status"], tuple(audit["proof"]))
        if finding.status in ("meets", "missing"):
            bank_id = case["bank_id"]
            points = POINTS.get(bank_id,RUBRICS[bank_id].required_points)
            verified = validate(case["answer"],len(points),json.dumps({"proof":audit["proof"]}))
            if finding != verified:
                raise ValueError("Invalid proof")
        result = adjudicate(raw,finding,first=row["boundary"],issue=row["issue"],objective=row["objective"])
        states[key] = result.state
        scores[key].update(single_review=audit["candidate"], conservative=result.score)
    if evidence or len(states) != len(check["rows"]):
        raise ValueError("Unpaired checks")
    metrics = {}
    for name in ("weighted","v31","single_review","conservative"):
        pairs = [(k, v[name], v["reference"]) for k,v in scores.items() if v[name] is not None]
        metrics[name] = {"count":len(pairs), "exact":sum(a==b for _,a,b in pairs),
                         "mean_absolute_difference": round(sum(abs(a-b) for _,a,b in pairs)/len(pairs),3),
                         "crossings":{k:[a,b] for k,a,b in pairs if (a<3)!=(b<3)}}
    return {"development_matches":matched, "states":states, "state_counts":Counter(states.values()),
            "scoring":metrics, "multiturn":summarize(DATA/"Flash-multi48.json"),
            "usage":{"baseline":usage(previous),"checks":usage(check),
                     "multiturn":usage(read(DATA/"Flash-multi48.json"))}}


if __name__ == "__main__":
    print(json.dumps(review(),ensure_ascii=False,indent=2))
