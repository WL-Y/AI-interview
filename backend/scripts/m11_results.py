"""Recompute M11 comparisons and usage from saved reports, without API calls."""
from collections import Counter
from hashlib import sha256
import json

from scripts.m11_audit import require
from scripts.m11_compare import stats, VERSIONS
from scripts.m11_proxy import outcome
from scripts.m11_prefixes import prefixes
from scripts.m11_replay import DATA, read
from scripts.m11_zhipu import totals, plan
from app.agent.evidence import locate


def digest(name):
    return sha256((DATA / name).read_bytes()).hexdigest()


def blind_results(report, paired, proxy):
    jobs, source, tasks = plan()
    require(report["source_sha256"] == source and report["completed"] == len(tasks), "Incomplete GLM data")
    require(report["pair_sha256"] == proxy["judge_sha256"], "Different judging instructions")
    joint, preferences = Counter(), Counter()
    comparisons = {v: {} for v in VERSIONS}
    for (_, case, options), pair, left, right in zip(
            jobs, paired["rows"], proxy["rows"], report["rows"], strict=True):
        key = case["id"]
        require(left["id"] == right["id"] == key, "Judge input mismatch")
        votes = right["votes"]
        if options[0] == options[1]:
            require(not votes, "Should not judge identical options")
        else:
            require(len(votes) == 2 and votes[0]["order"] == votes[1]["order"][::-1]
                    and set(votes[0]["order"]) == set(VERSIONS), "Missing swapped vote")
        pref = outcome(votes)
        require(pref == right["preference"], "Incorrect GLM preference")
        preferences[pref] += 1
        joint[left["preference"] + "/" + pref] += 1
        score = right["assessment"]["score"]
        require(type(score) is int and 1 <= score <= 5 and
                locate(case["answer"], right["assessment"]["quote"]), "Invalid GLM assessment")
        for v in VERSIONS:
            require(pair[v]["id"] == key, "Unpaired score")
            if pair[v]["score"] is not None:
                comparisons[v][key] = [pair[v]["score"], score]
    metrics = {}
    for v, scores in comparisons.items():
        diffs = [abs(a-b) for a,b in scores.values()]
        metrics[v] = {"n": len(scores), "exact": diffs.count(0),
                      "mean_absolute_difference": sum(diffs) / len(diffs) if diffs else None,
                      "threshold_disagreements": {k: p for k,p in scores.items() if min(p) < 3 <= max(p)},
                      "both_low": sum(a < 3 and b < 3 for a,b in scores.values()),
                      "only_interviewer_low": sum(a < 3 <= b for a,b in scores.values()),
                      "only_judge_low": sum(b < 3 <= a for a,b in scores.values())}
    return {"preferences": preferences, "joint_preferences": joint, "scores": metrics}


def summarize():
    old, new = VERSIONS
    paired = read(DATA / "DeepSeek-AB-guarded.json")
    prior = read(DATA / "DeepSeek-AB-2026-12-15.json")
    proxy = read(DATA / "DeepSeek-proxy.json")
    multi = read(DATA / "DeepSeek-prefixes.json")
    sessions = read(DATA / "DeepSeek-sessions.json")
    review = read(DATA / "DeepSeek-review.json")
    indexed = read(DATA / "DeepSeek-indexed.json")
    require(paired["sample_sha256"] == prior["sample_sha256"] == digest("开发集.json"), "Input changed")
    require(proxy["input_sha256"] == digest("DeepSeek-AB-guarded.json"), "Proxy input changed")
    require(paired["prompt_sha256"] == prior["prompt_sha256"], "Different evaluator prompts")
    for v in VERSIONS:
        require(stats([p[v] for p in paired["rows"]]) == paired["summary"][v], "Bad summary")
    stable, crossing, between = 0, {}, {}
    for a,b,c in zip(prior["rows"],paired["rows"],proxy["rows"],strict=True):
        key = c["id"]
        require(a[new]["id"] == b[new]["id"] == b[old]["id"] == key, "Unpaired case")
        require(outcome(c["votes"]) == c["preference"], "Preference mismatch")
        scores = [a[new]["score"], b[new]["score"], c["repeat_score"]]
        if None not in scores:
            stable += int(max(scores)-min(scores) <= 1)
            if min(scores) < 3 <= max(scores):
                crossing[key] = scores
        scores = [b[v]["score"] for v in VERSIONS]
        if None not in scores and min(scores) < 3 <= max(scores):
            between[key] = scores
    cases, sha = prefixes()
    require(sha == multi["input_sha256"], "Prefix changed")
    refs = {r["id"]: r for r in read(DATA / "盲测参考-未审定.json")["labels"]}
    checks = {v:Counter() for v in VERSIONS}
    for case, row in zip(cases, multi["rows"], strict=True):
        require(row["id"] == case["id"], "Mismatched prefix")
        kind = refs[row["id"]]["category"]
        for v in VERSIONS:
            r = row[v]
            scope = r["decision"]["objective"] == "scope"
            checks[v]["estimate"] += int(r["estimate"])
            if kind == "conflict":
                q = r["question"] or ""
                ok = r["conflict"] and scope and all(t.rstrip("。") in q for t in case["turns"])
            else:
                ok = not r["conflict"] and not scope and r["corrected"] == (kind == "correction")
                if kind in ("skip", "correction"):
                    ok = ok and not r["question"] and not r["pending"]
                elif r["question"]:
                    checks[v]["other_probe_on_different"] += 1
            checks[v][kind] += int(ok)
    require(review["input_sha256"] == indexed["input_sha256"] == digest("DeepSeek-sessions.json"), "Sessions changed")
    turns = [t for r in sessions["rows"] for t in r["turns"]]
    for r, rerun in zip(sessions["rows"], indexed["rows"],strict=True):
        roots = {t["id"]:t["answer"] for t in r["turns"] if not t["index"]}
        require(r["role"] == rerun["role"], "Role mismatch")
        for item in rerun["report"]["dimension_scores"]:
            if not rerun["report"]["is_estimate"]:
                span = item["span"]
                require(roots[item["question_id"]][span["start"]:span["end"]] == item["quote"], "Wrong quote")
    calls = [c for p in paired["rows"] for v in VERSIONS for c in p[v]["calls"]]
    for run in (multi, sessions, review, indexed, proxy):
        calls.extend(c for r in run["rows"] for c in r["calls"])
    glm_calls, glm_reports = [], {}
    for p in sorted(DATA.glob("Zhipu-*.json")):
        report = read(p)
        if report.get("provider") != "zhipu":
            continue
        require(report["source_sha256"] == proxy["input_sha256"], "Wrong GLM input")
        glm_calls.extend(report["calls"])
        glm_reports[p.name] = {"model":report["model"],"completed":report["completed"],
                               "errors":Counter(c["error"] for c in report["calls"] if "error" in c),
                               "usage":totals(report["calls"])["all"]}
        if report["completed"] == report["expected"]:
            glm_reports[p.name].update(blind_results(report, paired, proxy))
    return {"action_matches":{v:paired["summary"][v]["matched"] for v in VERSIONS},
            "stable":stable,"three_run_crossings":crossing,"cross_version_crossings":between,
            "prefix_checks":checks,"turns":len(turns),"probes":sum(bool(t["index"]) for t in turns),
            "coverage_keys":sum(len(t["covered"]) for t in turns),
            "check_errors":[e for row in sessions["rows"] for e in row["errors"]],
            "valid_original":sum(not r["report"]["is_estimate"] for r in sessions["rows"]),
            "valid_indexed":sum(not r["report"]["is_estimate"] for r in indexed["rows"]),
            "proxy":Counter(r["preference"] for r in proxy["rows"]),
            "deepseek":{"calls":len(calls),"http_200":sum(c["status"]==200 for c in calls),
                        "total_tokens":sum(c["total_tokens"] for c in calls)},
            "zhipu": {"by_report":glm_reports,"all":totals(glm_calls)["all"]}}


if __name__ == "__main__":
    print(json.dumps(summarize(),ensure_ascii=False,indent=2))
