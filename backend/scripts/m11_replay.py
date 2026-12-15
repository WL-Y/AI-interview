"""Offline synthetic replay. Run from backend with python -m scripts.m11_replay."""
import argparse
import json
from pathlib import Path

from app.agent.evidence import locate, verified
from app.agent.live.facts import reconcile
from app.agent.live.followup_policy import decide, fallback, rejection
from app.agent.scoring import STAGES, draft_score, guide_for
from app.models.interview import AnswerRecord, EvalAction, EvaluatorOutput, InterviewContext
from app.services.training import practice_item

DATA = Path(__file__).resolve().parents[2] / "docs" / "m11"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def shadow(group: dict) -> dict:
    """An independently supplied complete rubric, not max/mean over attempts."""
    item = practice_item(group["bank_id"])
    ctx = InterviewContext(current_bank_id=item.id, current_phase=item.phase)
    guide = guide_for(ctx, item.text)
    initial = group["initial"]
    updated = group["updated"]
    turns = group["turns"]
    result = {"id": group["id"], "first": None, "shadow": None, "status": "needs_review"}
    if (not 1 <= len(turns) <= 3 or set(initial) != set(guide.criteria)
            or any(type(v) is not int or not 0 <= v <= 4 for v in initial.values())):
        return result
    result["first"] = draft_score(EvaluatorOutput(**initial), guide)
    if set(updated) != set(initial) or any(type(v) is not int or not 0 <= v <= 4 for v in updated.values()):
        return result
    records = []
    for index, turn in enumerate(turns):
        if turn.get("estimate") or turn.get("unresolved"):
            return result
        records.append(AnswerRecord(question_id=str(index), question_text=item.text, phase=item.phase,
                                    dimension=STAGES[item.phase][0], candidate_answer=turn["answer"],
                                    answer_summary=""))
        conflict, _ = reconcile(records)
        if conflict:
            return result
    for key, score in updated.items():
        if score == initial[key]:
            continue
        basis = group.get("basis", {}).get(key, {})
        index = basis.get("turn")
        if (type(index) is not int or not 1 <= index < len(records)
                or not verified(records[index], basis.get("quote", "")) or not basis.get("reason", "").strip()):
            return result
    result.update(shadow=draft_score(EvaluatorOutput(**updated), guide), status="offline_only")
    return result


def replay(case: dict, signal: list) -> dict:
    item = practice_item(case["bank_id"])
    if not item or item.role != case["role"]:
        raise ValueError(f"Missing bank item or role mismatch: {case['id']}")
    ctx = InterviewContext(target_position=item.role, current_phase=item.phase,
                           duration_minutes=case["duration_minutes"], interviewer_style=case["style"],
                           focus_question_id=item.id if case["mode"] == "single" else "",
                           clarification_mode="on")
    action, probe, evidence = signal
    ev = EvaluatorOutput(recommended_action=EvalAction(action), recommended_probe=probe,
                         strong_evidence=[evidence])

    def append(answer, index=0, root=""):
        qid = str(len(ctx.answer_records))
        ctx.answer_records.append(AnswerRecord(question_id=qid, question_text=item.text,
            root_question_id=root or qid, follow_up_index=index, phase=item.phase,
            dimension=STAGES[item.phase][0], candidate_answer=answer, answer_summary=""))
        return qid

    if case.get("prior_answer"):
        append(case["prior_answer"])
    used = case["followups_used_on_root"]
    for _ in range(case["followups_used_in_session"] - used):
        append("先前的补充", 1, append("先前的首答"))
    root = append("首答") if used else ""
    for i in range(1, used):
        append("补充说明", i, root)
    append(case["answer"], used, root)
    current = ctx.answer_records[-1]
    current.evidence = [evidence]
    conflict, correction = reconcile(ctx.answer_records)
    plan = decide(ctx, ev, 6 if case["phase_has_capacity"] else 0,
                  closing=case["finish"] or not case["session_has_time"],
                  conflict=conflict, correction=correction)
    proposed = case.get("proposed_question")
    guard = rejection(ctx, proposed, plan.objective) if proposed else None
    final = plan.action
    if plan.objective and (not proposed or guard):
        question = fallback(ctx, plan.objective, conflict)
        if plan.objective != "scope" and rejection(ctx, question, plan.objective):
            final = EvalAction.ADVANCE
    # Only the assertions below read the expected action and required excerpts.
    quotes_ok = bool(verified(current, case["quote"]))
    if case.get("prior_quote"):
        prior = ctx.answer_records[0]
        # A corrected quote must still be locatable in the original, but unusable as evidence.
        quotes_ok &= bool(locate(prior.candidate_answer, case["prior_quote"]))
        if correction:
            quotes_ok &= bool(prior.corrected_by and not verified(prior, case["prior_quote"]))
    expected = case["expected"]
    allowed = expected.get("actions") or [expected["action"]]
    return {"id": case["id"], "role": item.role, "plan": plan.action.value, "final": final.value,
            "reason": plan.reason, "planned_ok": plan.action in allowed, "action_ok": final in allowed,
            "quote_ok": quotes_ok, "guard": guard}


def totals(rows):
    guards = [r for r in rows if r["guard"] is not None]
    return {**{key: [sum(r[key] for r in rows), len(rows)] for key in ("planned_ok", "action_ok", "quote_ok")},
            "blocked": [sum(bool(r["guard"]) for r in guards), len(guards)]}


def run(cases, signals, groups):
    rows = [replay({**cases["defaults"], **case}, signals[case["id"]]) for case in cases["cases"]]
    return {"version": cases["version"], "mode": "synthetic_offline", "totals": totals(rows),
            "roles": {role: totals([r for r in rows if r["role"] == role])
                      for role in sorted(set(r["role"] for r in rows))},
            "cases": rows, "shadow": [shadow(g) for g in groups]}


def markdown(report):
    lines = ["# M11 离线回放", "", "使用合成回答和固定评估信号，未调用真实模型。结果仅用于工程回归。", "",
             "| 岗位 | 计划动作 | 最终动作 | 原话定位 | 问句拦截 |", "|---|---|---|---|---|"]
    for role, counts in {**report["roles"], "合计": report["totals"]}.items():
        cells = [f"{n}/{d}" if d else "无样本" for n, d in counts.values()]
        lines.append("| " + " | ".join([role, *cells]) + " |")
    lines.extend(["", "## 离线分数对照", ""])
    for result in report["shadow"]:
        lines.append(f"- {result['id']} 首答 {result['first']}，综合 {result['shadow'] or '待核验'}")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DATA / "试评样例.json")
    parser.add_argument("--signals", type=Path, default=DATA / "模拟评估信号.json")
    parser.add_argument("--groups", type=Path, default=DATA / "综合评分样例.json")
    parser.add_argument("--output", type=Path, help="Write JSON and Markdown to this directory")
    args = parser.parse_args()
    report = run(read(args.cases), read(args.signals), read(args.groups))
    print(markdown(report))
    if args.output:
        args.output.mkdir(exist_ok=True, parents=True)
        (args.output / "replay.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (args.output / "replay.md").write_text(markdown(report), encoding="utf-8")
    if any(n != d for n, d in report["totals"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
