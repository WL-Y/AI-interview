"""Explicitly opt-in, bounded generation of offline drafts. No application or learner data."""
import argparse
import asyncio
import json
from pathlib import Path

import httpx

from app.core.config import settings
from app.services.expansion import PUBLISHED, families

PLAN = Path(__file__).with_name("m12_topics.tsv")
OUT = PLAN.parents[1] / ".sessions" / "m12-drafts"
MODEL = "deepseek-flash"
PROMPT = """你是中文技术招聘题库编辑。仅按指定岗位与主题独立创作六道彼此考点不同、可以单独提问的面试题，不引用现有题库。技术题给出具体工作场景或小例子，项目题要求基于候选人亲身经历说明本人行动或决策证据，不能预设结果。避免空泛八股、复合问题、索取敏感数据。每题只问一件事，口语自然，20到85字，末尾一个中文问号。前五题从易到难（基础两道、中级两道、复杂取舍一道）。第六题为中等难度独立迁移练习，换一个具体情境，不能依赖前文或仅替换数字。
仅输出JSON对象 {"items":[["题干","必答点一","必答点二","加分点","明确错误的主张","同样合理的替代思路"],...]}，恰好六行，每行六个字符串。两条必答点各18到45字，直接给出有区分度的正确做法、机制或判断依据，便于考后学习，不复述题干，不强制唯一方案；其余各10到35字。错误项必须是明显错误的断言，不能仅仅是没提某细节。每个字段不写序号或标签，不写Markdown。"""

WAVE = PLAN.with_name("m12_wave.tsv")
DRAFT_RULES = """
严格只返回字段items，直接输出规范JSON，不用代码块。每个字段是独立字符串，题干只含末尾的一个中文问号，避免英文引号、尖括号和换行。用自然中文，不要行话堆砌。不要写出需外部数据才能回答的题目。不要假设题干未说明的条件。不要索取公司具体数据。
每行严格六列。第4列加分点必须是值得奖励的、进一步可操作的正确判断或验证方法，不能写成错误做法，不能与前面两条重复。第5列是明确的错误结论，第6列再给正确替代方案。不要在必答点强制工具品牌、固定阈值、精确数字或未问的扩展要求。
技术题必须是客观原理或假设场景，不问个人过往。项目题每道题都明确要求本人亲历的具体项目，允许失败经验，最后一道也需要面向个人经历。第5题要包含明确冲突的目标与取舍。第6题必须能独立作答，场景要不同于前五题但仍属于同一主题。
"""


def plan(path=PLAN):
    return [line.split(maxsplit=3) for line in path.read_text(encoding="utf-8").splitlines()]


async def generate(limit, wave=False):
    out = OUT.parent / "m12-wave" if wave else OUT
    if not settings.deepseek_api_key or settings.deepseek_model != MODEL:
        raise SystemExit("Check the configured DeepSeek key and model")
    out.mkdir(parents=True, exist_ok=True)
    published = {group.slug for group in families()} if PUBLISHED.exists() else set()
    queue = [row for row in plan(WAVE if wave else PLAN) if row[0] not in published and not (out / f"{row[0]}.json").exists()][:limit]
    gate = asyncio.Semaphore(6 if wave else 4)
    stop = asyncio.Event()
    async with httpx.AsyncClient(timeout=90, trust_env=False) as client:
        async def draft(slug, role, stage, topic):
            async with gate:
                if stop.is_set():
                    return
                event = {"slug": slug, "model": MODEL}
                try:
                    r = await client.post("https://api.deepseek.com/chat/completions",
                        headers={"Authorization": f"Bearer {settings.deepseek_api_key}"},
                        json={"model": MODEL, "response_format": {"type": "json_object"},
                              "thinking": {"type": "disabled"}, "temperature": 0.65, "max_tokens": 2600,
                              "messages": [{"role": "system", "content": PROMPT + (DRAFT_RULES if wave else "")},
                                           {"role": "user", "content": f"{role} {stage}题 {topic}"}]})
                    event["status"] = r.status_code
                    if r.status_code in (400, 401, 402, 403, 429):
                        stop.set()
                    r.raise_for_status()
                    body = r.json()
                    event.update({k: body["usage"][k] for k in ("prompt_tokens", "completion_tokens")})
                    rows = json.loads(body["choices"][0]["message"]["content"])["items"]
                    if not isinstance(rows, list) or len(rows) != 6 or any(
                        not isinstance(row, list) or len(row) != 6 or
                        not all(isinstance(s, str) and s.strip() for s in row) for row in rows
                    ):
                        raise ValueError("shape")
                    with (out / f"{slug}.json").open("x", encoding="utf-8") as f:
                        json.dump(rows, f, ensure_ascii=False, indent=2)
                except Exception as exc:
                    event["failure"] = type(exc).__name__
                with (out / "usage.jsonl").open("a", encoding="utf-8") as f:
                    print(json.dumps(event), file=f)
                print(event, flush=True)
        await asyncio.gather(*(draft(*row) for row in queue))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--limit", type=int, default=1, choices=range(1, 111))
    parser.add_argument("--wave", action="store_true")
    args = parser.parse_args()
    asyncio.run(generate(args.limit, args.wave))
