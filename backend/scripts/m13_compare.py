"""Explicitly opt in to six paired synthetic smoke checks. Never loads a learner profile."""
import argparse
import asyncio
import json
from pathlib import Path

from app.agent.live.agent import LiveAgent
from app.agent.post.agent import PostAgent
from app.agent.strategy import configure
from app.core.config import Settings, settings
from app.models.interview import AdaptiveState, InterviewContext, PhaseEnum
from app.services import llm_service
from app.services.personalization import build_plan
from app.services.question_bank import catalogue, select_question
from scripts.m11_deepseek import Meter, prepare

OUT = Path(__file__).resolve().parents[2] / "docs" / "m13"
CASES = [
    ("fe-state:1", "负责 React 组件库与组件测试", "负责 Vue 依赖升级", "我会给请求加递增序号，只有序号仍是当前最新值时才允许更新搜索结果。"),
    ("be-retry:1", "负责 Redis 缓存与接口性能", "负责 Kafka 消息队列和异步任务", "我会先看看这个订单以前有没有处理过。"),
    ("pm-cart:1", "负责企业审批流程与权限管理", "负责电商购物车结算与退款", "可能是运费在结算页才计算，也可能是活动过期或优惠券门槛不再满足。"),
    ("ml-calib:1", "负责推荐系统和排序", "负责图像目标检测", "把预测概率分桶，然后看看准确率就行了。"),
    ("da-ratio:1", "负责用户留存和漏斗分析", "负责库存快照和缺失数据处理", "上月是10除以100等于10%，本月是10除以200等于5%，相对减少一半。"),
    ("ops-pod:2", "负责流水线构建与持续交付", "负责备份与恢复演练", "会阻塞，因为 PDB 要求所有副本都必须可用。"),
]


def routing():
    rows = []
    for slug, a, b, _ in CASES:
        role = catalogue()["m12:" + slug].role
        for phase in (PhaseEnum.TECH_FOUNDATION, PhaseEnum.PROJECT_DEEP_DIVE):
            for planned in (False, True):
                choices = []
                for cv in (a, b):
                    ctx = InterviewContext(target_position=role, current_phase=phase, resume_summary=cv,
                                           adaptive_state=AdaptiveState(current_difficulty=3))
                    if planned:
                        ctx.interview_plan = build_plan(ctx, cv, "")
                    ids = []
                    for i in range(100):
                        ctx.session_id = f"interview-audit-{i}"
                        ids.append(select_question(ctx).id)
                    choices.append(ids)
                rows.append(dict(role=role, phase=phase.value, planned=planned,
                                 same=sum(x == y for x, y in zip(*choices)), examples=[c[0] for c in choices]))
    return rows


async def paired():
    path = OUT / "paired.json"
    if path.exists():
        raise SystemExit("Keep earlier results. Choose a fresh output before repeating.")
    if not settings.deepseek_api_key or settings.deepseek_base_url.rstrip("/") not in (
            "https://api.deepseek.com", "https://api.deepseek.com/v1"):
        raise SystemExit("Official DeepSeek endpoint and key required")
    previous = settings.qwen_api_key
    meter = Meter(36)
    report = dict(synthetic=True, model=settings.deepseek_model, runs=[], calls=meter.calls)
    try:
        settings.qwen_api_key = ""
        async with llm_service.llm_pool():
            client = llm_service._clients[asyncio.get_running_loop()]
            client.event_hooks["request"].append(meter.before)
            client.event_hooks["response"].append(meter.after)
            for n, (slug, cv, _, answer) in enumerate(CASES):
                key = "m12:" + slug
                case = dict(id="sample-" + str(n), bank_id=key, role=catalogue()[key].role, answer=answer,
                            duration_minutes=25, style="professional", mode="full",
                            followups_used_on_root=0, followups_used_in_session=0)
                for enabled in ((False, True) if n % 2 == 0 else (True, False)):
                    agent = LiveAgent()
                    ctx = prepare(case, agent)
                    ctx.resume_summary = cv
                    config = Settings(_env_file=None, m11_official_scorer="turn-v3.1", m11_followup_policy="v2.2",
                                      m11_fact_matcher="scoped-v1", m11_final_review="review-v3.2",
                                      m11_clarification="on") if enabled else Settings(_env_file=None)
                    configure(ctx, config)
                    ctx.clarification_mode = config.m11_clarification
                    if enabled:
                        ctx.interview_plan = build_plan(ctx, cv, "")
                    start = len(meter.calls)
                    reply = await agent.on_candidate_message(ctx, answer)
                    card = (await PostAgent().run(ctx)).scorecard
                    r = ctx.answer_records[0]
                    report["runs"].append(dict(role=case["role"], key=key, new=enabled,
                        scorer=r.prompt_version, review=card.prompt_version, estimated=r.is_estimate,
                        score=r.draft_score, review_estimated=card.is_estimate, overall=card.overall_score,
                        action=ctx.decisions[-1].action.value, probe=reply.content if ctx.pending.follow_up_index else "",
                        requests=len(meter.calls)-start))
                    path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
                    print(slug, enabled, r.draft_score, r.is_estimate, card.is_estimate, flush=True)
                    if any(c["status"] in (400, 401, 402, 403, 429) for c in meter.calls[start:]):
                        return
    finally:
        settings.qwen_api_key = previous


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if args.live:
        asyncio.run(paired())
    else:
        result = routing()
        (OUT / "routing.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf8")
        for r in result:
            print(*r.values())
