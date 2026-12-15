"""Recheck changed questions and variants with changed parent material. Offline by default."""
import argparse
import asyncio
from collections import Counter

from scripts import m12_zhipu as glm
from scripts.m12_quality_report import usage
from scripts.m12_snapshots import versions
from scripts.m12_variants import verify

PROMPT = glm.AUDIT + """
若有主问题字段，当前行是练习变式。主问题只作知识迁移的参照，允许不同切入点，判断场景能否独立作答及是否切合主题。不得引用主问题文字。项目深挖允许要求选择一段亲身经历。特别检查每项加分是否值得奖励，错误示例是否确实错误。按本批从1起的编号逐题输出，短引从本题题干或要点原样复制5至15字，包含原有标点。"""
OUTPUT = glm.ROOT / "revision-review.json"
FINAL = glm.ROOT / "revision-followup.json"


def batch_for(before, after):
    data = {}
    for old, new in zip(before, after, strict=True):
        for n, (key, row) in new.items():
            if row != old[n][1]:
                i = len(data) + 1
                data[i] = (key, dict(row, 编号=i))
    order = list(data)
    plan = [("revision", "", order[i:i+10]) for i in range(0, len(order), 10)]
    stamp = dict(model=glm.MODEL, endpoint=glm.ENDPOINT, options=glm.OPTIONS, source_sha256=glm.digest(data),
                 prompt_sha256=glm.digest(PROMPT), plan_sha256=glm.digest(plan),
                 expected=len(data), dimensions=glm.DIMS)
    return data, plan, PROMPT, stamp


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--limit", type=int, choices=range(1, 50), default=1)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--followup", action="store_true", help="Verify the second round of edits")
    args = parser.parse_args()
    history = versions()
    path = FINAL if args.followup else OUTPUT
    batch = batch_for(*(history[1:3] if args.followup else history[:2]))
    if args.live:
        asyncio.run(glm.run(path, args.limit, args.workers, precise=True, batch=batch))
    else:
        report = verify(path, batch)
        print(len(report["reviews"]), Counter(max(r["code"]) for r in report["reviews"].values()))
        print(usage(report["calls"]))


if __name__ == "__main__":
    main()
