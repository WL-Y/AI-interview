"""Separate the two 55-topic review batches from the previous published review."""
import argparse
import asyncio
from collections import Counter
import json

from app.services.expansion import PUBLISHED, Release
from scripts import m12_zhipu as glm, m12_variants as variants
from scripts.m12_draft import WAVE, plan
from scripts.m12_quality_report import usage
from scripts.m12_release import STAGE

ROOT = glm.ROOT / "wave"
RAW = STAGE.with_name("m12-wave-raw.json")
PROMPT = glm.AUDIT + """
每个主题有五道主问题和一道训练变式。逐题独立校对，并检查同组是否有考点雷同、变式仅换名词或不能独立作答的情况。只有确认直接重复时才标记重复。项目题允许要求亲身经历。特别注意加分行为本身必须正确、错误示例必须是错误主张。仅用本批从1开始的编号。短引严格从该题题干逐字复制5到15个原字符，保留标点。每题必须给出15到40字明确具体的中文审核依据，不能留空。"""


def material(path):
    release = Release.model_validate_json(path.read_bytes())
    groups = {g.slug: g for g in release.families}
    data = {}
    for slug, role, _, topic in plan(WAVE):
        group = groups[slug]
        if (role, topic) != (group.role, group.topic):
            raise ValueError(f"Topic changed for {slug}")
        for key, level, m in (*group.entries(), (group.variant_id, group.variant.difficulty or 3, group.variant)):
            n = len(data) + 1
            row = dict(编号=n, 岗位=role, 阶段=variants.STAGES[m.phase or group.phase], 难度=level, 主题=topic,
                       类型="训练变式" if key == group.variant_id else "主问题", 题干=m.text, 要点=list(m.points),
                       加分=m.bonus, 错误示例=m.mistake, 等价解法=m.alternative or "其他能解释依据并满足题目约束的正确方案亦可")
            data[n] = (key, row)
    return data


def batch_for(data, kind, part=0):
    cross = kind == "alignment"
    if part:
        start = (part - 1) * 330
        data = dict(list(data.items())[start:start + 330])
    order = sorted(data, key=lambda n: glm.digest(data[n][0])) if cross else list(data)
    width = 15 if cross else 12
    tasks = [(kind, "", order[i:i+width]) for i in range(0, len(order), width)]
    prompt = glm.CROSS if cross else PROMPT
    if kind == "retest":
        prompt += "本批只含部分题目，变式附主问题仅供比对，请仅评审当行内容。"
    stamp = dict(model=glm.MODEL, endpoint=glm.ENDPOINT, options=glm.OPTIONS, source_sha256=glm.digest(data),
                 prompt_sha256=glm.digest(prompt + (glm.FORMAT_NOTE if cross else "")), plan_sha256=glm.digest(tasks),
                 expected=len(data), dimensions=glm.RISKS if cross else glm.DIMS)
    return data, tasks, prompt, stamp


def load_versions(path):
    current = material(path)
    snapshots = [current]
    for diff in reversed(json.loads((ROOT / "edits.json").read_bytes())):
        if glm.digest(snapshots[-1]) != diff["after"]:
            raise ValueError("The archived bank no longer matches the review")
        old = {i: (k, {**row, **diff["changes"].get(k, {})}) for i, (k, row) in snapshots[-1].items()}
        if glm.digest(old) != diff["before"]:
            raise ValueError("Invalid edit history")
        snapshots.append(old)
    return snapshots[::-1]


def changed(before, after):
    if {n: k for n, (k, _) in before.items()} != {n: k for n, (k, _) in after.items()}:
        raise ValueError("Question identifiers changed")
    return {n: (k, row) for n, (k, row) in after.items() if row != before[n][1]}


def record(before, after):
    updates = changed(before, after)
    if not updates:
        raise ValueError("Nothing to retest")
    revert = {key: {f: before[i][1][f] for f in row if before[i][1][f] != row[f]}
              for i, (key, row) in updates.items()}
    return dict(before=glm.digest(before), after=glm.digest(after), changes=revert)


def retest_data(before, after):
    # When a parent changes, the scenario must still transfer to the whole family.
    data = changed(before, after)
    for i, (key, row) in after.items():
        if row["类型"] != "训练变式" or not any(j in data for j in range(i - 5, i + 1)):
            continue
        context = [[after[j][1]["题干"], after[j][1]["要点"]] for j in range(i - 5, i)]
        data[i] = (key, dict(row, 主问题=context))
    return dict(sorted(data.items()))


def batches(snapshots):
    for kind in ("review", "alignment"):
        for part in (1, 2):
            yield f"{kind}-{part}", batch_for(snapshots[0], kind, part)
    for i, (a, b) in enumerate(zip(snapshots, snapshots[1:]), 1):
        yield f"retest-{i}", batch_for(retest_data(a, b), "retest")


def verify_wave(path=PUBLISHED):
    snapshots = load_versions(path)
    evidence, calls = {}, []
    for name, batch in batches(snapshots):
        check = variants.verify(ROOT / (name + ".json"), batch, name.startswith("alignment"))
        calls.extend(check["calls"])
        for key, row in check["reviews"].items():
            evidence.setdefault(key, []).append((name, row))
    changes = {key for a, b in zip(snapshots, snapshots[1:]) for key, _ in changed(a, b).values()}
    for key, _ in snapshots[-1].values():
        (review, first), (alignment, second), *tests = evidence[key]
        flagged = first["code"] != "0000000" or second["code"] != "一致"
        if not review.startswith("review-") or not alignment.startswith("alignment-"):
            raise ValueError(f"Missing independent pass for {key}")
        if (flagged and key not in changes) or (key in changes and not tests):
            raise ValueError(f"Unaddressed question: {key}")
        if tests and tests[-1][1]["code"] != "0000000":
            raise ValueError(f"Failed final retest: {key}")
    refs = json.loads(WAVE.with_name("m12_wave_refs.json").read_bytes())
    groups = {g.slug: g for g in Release.model_validate_json(path.read_bytes()).families}
    if any(groups[slug].reference != refs.get(slug, "") for slug, *_ in plan(WAVE)):
        raise ValueError("Different reference material")
    return evidence, usage(calls)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--stage", choices=("raw", "candidate", "published"), default="published")
    parser.add_argument("--only", choices=("review", "alignment", "retest"))
    parser.add_argument("--limit", type=int, choices=range(1, 171), default=1)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    args = parser.parse_args()
    if args.live and args.stage == "published":
        raise ValueError("Use --stage raw or candidate to audit a draft")
    snapshots = [material(RAW)] if args.stage == "raw" else load_versions(STAGE if args.stage == "candidate" else PUBLISHED)
    remaining = args.limit
    for name, batch in batches(snapshots):
        if args.only and not name.startswith(args.only):
            continue
        path = ROOT / (name + ".json")
        cross = name.startswith("alignment")
        if args.live:
            ROOT.mkdir(exist_ok=True)
            before = glm.checkpoint(path, batch[3])
            if len(before["reviews"]) == len(batch[0]):
                continue
            asyncio.run(glm.run(path, remaining, args.workers, cross, True, batch=batch))
            added = glm.checkpoint(path, batch[3])["calls"][len(before["calls"]):]
            remaining -= len(added)
            if remaining <= 0 or any(c.get("status") in (401, 402, 403) or c.get("provider_code") in
                                     {"1113", "1308", "1309", "1314", "1315", "1316"} for c in added):
                break
        else:
            report = variants.verify(path, batch, cross)
            print(name, Counter(r["code"] if cross else max(r["code"]) for r in report["reviews"].values()),
                  usage(report["calls"]))


if __name__ == "__main__":
    main()
