"""Read only saved development results. No provider, user sessions or holdout data."""
from collections import Counter
import json

from app.agent.evidence import locate
from scripts.m11_compare import development
from scripts.m11_replay import DATA, read


def summarize():
    cases, digest = development()
    baseline = read(DATA / "DeepSeek-AB-guarded.json")
    glm = read(DATA / "Zhipu-54.json")
    result = {}
    if baseline["sample_sha256"] != digest or glm["completed"] != glm["expected"]:
        raise ValueError("Incomplete calibration inputs")
    for filename in ("DeepSeek-calibration-31.json", "DeepSeek-calibration-31-retest.json"):
        report = read(DATA / filename)
        if report["sample_sha256"] != digest or report["kind"] != "development_calibration":
            raise ValueError("Unexpected run")
        rows = report["rows"]
        calls = [c for r in rows for c in r["calls"]]
        if any(c.get("model") != report["model"] or c.get("status") != 200 for c in calls):
            raise ValueError("Incomplete model results")
        scores = {"turn-v3": [],"raw": [],"score": []}
        for case, row, prior, judge in zip(cases, rows, baseline["rows"], glm["rows"], strict=True):
            old = prior["turn-v3"]
            if not (case["id"] == row["id"] == old["id"] == judge["id"] and
                    case["expected"]["action"] == row["expected"] and
                    row["match"] == (row["action"] == row["expected"])):
                raise ValueError("Wrong case or action")
            if row["score"] is not None and (not row["evidence"] or not all(
                    locate(case["answer"], q) for q in row["evidence"])):
                raise ValueError("Unverified citation")
            for field in scores:
                value = old["score"] if field == "turn-v3" else row[field]
                if value is not None:
                    scores[field].append((case["id"], value, judge["assessment"]["score"]))
        result[filename] = {
            "requests": len(calls),
            "usage": {k: sum(c[k] for c in calls) for k in ("prompt_tokens","completion_tokens","total_tokens")},
            "matched": sum(r["match"] for r in rows),
            "probes": sum(bool(r["question"]) for r in rows),
            "matched_by_category": Counter(r["category"] for r in rows if r["match"]),
            "misses": [r["id"] for r in rows if not r["match"]],
            "changed": [r["id"] for r in rows if r["raw"] != r["score"]],
            "scores": {field: {
                "count": len(entries), "exact": sum(a == b for _,a,b in entries),
                "mean_absolute_difference": round(sum(abs(a-b) for _,a,b in entries)/len(entries),3)
                if entries else None,
                "crossings": {k:[a,b] for k,a,b in entries if (a<3) != (b<3)}
            } for field, entries in scores.items()},
        }
    return result


if __name__ == "__main__":
    print(json.dumps(summarize(), ensure_ascii=False, indent=2))
