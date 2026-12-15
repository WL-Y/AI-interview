"""Deterministic controls around the hidden evaluator and the wording model."""
import re
from difflib import SequenceMatcher

from app.agent.evidence import excerpts, locate, verified
from app.agent.live.facts import Conflict
from app.models.interview import (
    AnswerIssue, Decision, EvalAction as Action, EvaluatorOutput, InterviewContext, InterviewerStyle, PhaseEnum,
)
from app.services.question_bank import normalize

DEEP_PHASES = {PhaseEnum.PROJECT_DEEP_DIVE, PhaseEnum.TECH_FOUNDATION}
STYLE = {
    InterviewerStyle.PROFESSIONAL: "请说明",
    InterviewerStyle.GUIDED: "我们从一个细节入手，请说说",
    InterviewerStyle.CHALLENGING: "请直接回答",
}
# A trusted fallback and a lexical check for each authorized objective.
TARGETS = {
    "ownership": ("刚才的取舍中，你本人具体做了哪项决定", r"个人|你本人|亲自|你负责|独立"),
    "measurement": ("你用哪项实测指标验证了这次变化", r"指标|口径|实测|衡量|度量|数据"),
    "clarify": ("你刚才的说法具体指什么", r"具体|指什么|哪一|含义"),
    "example": ("能用一个实际例子说明刚才的原理吗", r"例子|举例|实际|场景|案例"),
    "mechanism": ("刚才的方案为什么能起作用", r"为什么|原理|机制|如何实现|怎么实现|起作用"),
    "boundary": ("在什么条件下，刚才的判断可能不成立", r"条件|边界|不成立|反例|如果|假设|失效"),
    "hint": ("先从已知条件入手，你会怎样拆解问题", r"条件|第一步|入手|拆解"),
    "scope": ("这两次提到的数值分别采用了什么统计口径", r"口径"),
}
_SKIP = re.compile(r"跳过(?:这题|这道题)?|换(?:一)?(?:道|个)?题|下一题|不想回答|不再追问|不想继续")
_EMPTY = re.compile(r"(?:这个|这道题|这题)?(?:我)?(?:真的|确实|完全|不太)?(?:不知道|不会|不清楚|没做过|记不清了|不记得了|不会做|答不上来)(?:了|啊)?")
_HELP = re.compile(r"(?:请|能否|能不能|可以|能|给我|给点).{0,8}(?:提示|思路|引导)|求提示")
_CHANGE = re.compile(r"(?:之前|前后|优化前|改动前|原来|最初|原先|此前).{0,25}(?:之后|后|现在|后来|分别|各是)")
_VALUES = re.compile(r"\d+(?:\.\d+)?\s*(?:毫秒|秒|ms|s|%|％|分钟)", re.I)


_OBSERVATION = re.compile(
    r"P(?:50|90|95|99)|平均(?:值|耗时|延迟)|中位数|延迟|耗时|时延|响应时间|用时|吞吐量?|QPS|TPS|"
    r"[\u4e00-\u9fff]{1,5}率|实际|实测|测得|监控显示|压测结果", re.I)
_NUMBER = re.compile(r"\d+(?:\.\d+)?\s*(?:毫秒|秒|ms|s|%|％|分钟|个百分点|次/秒|QPS|TPS)", re.I)
_PARAMETER = re.compile(r"超时时间|超时阈值|设为|设置|配置|有效期|阈值|TTL|预算|目标|预计|希望|假设|例如|比如|未测|没有测", re.I)


def measured(text: str) -> bool:
    """Only a reported result can satisfy the metrics goal, never two arbitrary settings."""
    metric_context = False
    for clause in re.split(r"([。；;！!\n])|[，,]", text):
        if not clause:
            continue
        if _PARAMETER.search(clause):
            metric_context = False
            continue
        # A metric can precede its before/after values across a comma in spoken Chinese.
        observed = bool(_OBSERVATION.search(clause))
        continuation = metric_context and re.match(r"\s*(?:原来|之前|现在|后来|从|由|优化前|优化后|分别为|降到|升到)", clause)
        metric_context = observed
        if not observed and not continuation:
            continue
        if _NUMBER.search(clause) or re.search(r"(?:QPS|TPS|吞吐量)(?:从|约|为|是|达|到|[:：])?\s*\d+", clause, re.I):
            return True
    return False


def allowance(minutes: int) -> int:
    return 5 if minutes >= 40 else 3 if minutes >= 25 else 2


def sufficient_detail(action: Action, score: int | None, answer: str, evidence: list[str]) -> bool:
    """Stop optional deepening only. Overlapping quotes are one piece of evidence."""
    if action != Action.DEEPEN or score is None or score < 4:
        return False
    spans = [span for q in evidence if (span := locate(answer, q))]
    return any(a.end <= b.start for a in spans for b in spans)


def _candidate_target(ctx: InterviewContext, ev: EvaluatorOutput):
    """Interpret one grounded gap, prioritising what the candidate actually said."""
    current = ctx.answer_records[-1]
    group = [r for r in ctx.answer_records if (r.root_question_id or r.question_id) ==
             (current.root_question_id or current.question_id)]
    text = current.candidate_answer
    covered = {key for r in group for key, quote in r.covered.items() if verified(r, quote)}
    previous_targets = {r.objective for r in group}
    if ctx.policy.followup == "v2.2" and not any(measured(part) for r in group for part in excerpts(r)):
        covered.discard("measurement")
    probe = ev.detected_gap + " " + ev.recommended_probe
    if ev.issue == AnswerIssue.SKIP:
        return "explicit_skip", ""
    if ev.issue == AnswerIssue.INCORRECT:
        if not any(verified(current, q) for q in ev.problematic_evidence):
            return "unverified_error", ""
        target = "boundary"
    elif _HELP.search(text) and ev.recommended_action == Action.HINT:
        target = "hint"
    elif ev.issue == AnswerIssue.ADEQUATE or ev.recommended_action == Action.ADVANCE:
        return "covered", ""
    elif (ctx.current_phase == PhaseEnum.PROJECT_DEEP_DIVE and re.search("我们|团队|大家|小组", text)
          and not re.search("我(?:本人|个人|主要|负责|决定|实现|主导|独立|提出|设计|选择|通过|用)", text)
          and "ownership" not in covered):
        target = "ownership"
    elif (ctx.policy.followup == "v2.2" and ev.issue == AnswerIssue.INSUFFICIENT
          and ev.target not in ("measurement", "ownership")):
        target = "clarify"
    elif ev.target in TARGETS and ev.target not in ("scope", "hint"):
        target = ev.target
    elif ev.recommended_action == Action.VERIFY_EXPERIENCE:
        target = "ownership"
    elif re.search("举例|例子|实例|实际应用|使用场景|案例", probe):
        target = "example"
    elif re.search("并列|边界|失效条件|反例", probe):
        target = "boundary"
    elif ev.recommended_action == Action.CLARIFY:
        target = "measurement" if re.search("指标|口径|实测|量化", probe) else "clarify"
    elif ev.recommended_action == Action.DEEPEN and probe.strip():
        target = "mechanism"
    else:
        return "no_target", ""
    if ctx.policy.followup == "v2.2" and ev.issue != AnswerIssue.INCORRECT:
        # A past answer can establish a goal even if the grader omitted its coverage map.
        for record in group:
            for q in record.evidence:
                if not verified(record, q):
                    continue
                if re.search(r"我(?:本人|个人|独立|最终|当时)?(?:决定|推动|主导|提出|负责|设计|实现|选择|坚持).{3}", q):
                    covered.add("ownership")
                if re.search(r"(?:因为|由于).{3,}(?:所以|因此|从而)|通过.{4,}(?:从而|进而|使得)", q):
                    covered.add("mechanism")
    if target in previous_targets:
        return "repeated_target", ""
    if target in covered and ev.issue != AnswerIssue.INCORRECT:
        return "covered", ""
    if target == "measurement" and ctx.policy.followup == "v2.2":
        if any(measured(part) for r in group for part in excerpts(r)):
            return "covered", ""
    elif target == "measurement" and any(
        len(_VALUES.findall(r.candidate_answer)) >= 2 or
        re.search(r"(?:P\d{2}|平均值|中位数|均值|[\u4e00-\u9fff]率)\s*(?:是|为|=|：)?\s*\d", r.candidate_answer, re.I)
        for r in group
    ):
        return "covered", ""
    if target == "example" and any(re.search(r"(?:例如|比如|举例|以.{1,20}为例).{8}", r.candidate_answer) for r in group):
        return "covered", ""
    return "gap", target


def decide(ctx: InterviewContext, evaluation: EvaluatorOutput, slots: int, *,
           closing=False, transition=False, inject=False, conflict: Conflict | None = None,
           correction=False, seconds_left: int | None = None) -> Decision:
    current = ctx.answer_records[-1]
    suggested = evaluation.recommended_action
    remaining = max(0, allowance(ctx.duration_minutes) - sum(bool(r.follow_up_index) for r in ctx.answer_records))

    def decision(reason, action=Action.ADVANCE, objective=""):
        return Decision(question_id=current.question_id, suggested=suggested, action=action,
                        reason=reason, objective=objective, remaining=remaining,
                        conflict_question_id=conflict.previous.question_id if conflict else "")

    if ctx.focus_question_id or closing:
        return decision("single_mode" if ctx.focus_question_id else "finished", Action.END)
    if inject:
        return decision("planned_variant")
    if transition or ctx.current_phase not in DEEP_PHASES:
        return decision("phase")
    answer = current.candidate_answer
    if (_SKIP.search(answer) and not re.search(r"不要跳过|不想跳过|不用换题", answer)
            or _EMPTY.fullmatch(normalize(answer))):
        return decision("explicit_skip")
    if not ctx.followups_enabled or evaluation.is_estimate or not any(verified(current, q) for q in current.evidence):
        return decision("no_evidence")
    if current.follow_up_index >= 2:
        return decision("root_limit")
    if remaining == 0:
        return decision("session_limit")
    if seconds_left is not None and seconds_left <= 25:
        # No room for the configured interviewer request timeout.
        return decision("time_limit")
    state = ctx.adaptive_state
    if state and state.turns_on_topic >= state.max_turns_per_topic:
        return decision("topic_limit")
    roots = sum(r.phase == ctx.current_phase and not r.follow_up_index for r in ctx.answer_records)
    if slots <= max(0, 2 - roots):
        return decision("reserve_main")
    if correction:
        return decision("explicit_correction")
    if current.objective == "scope":
        return decision("clarification_received")
    if conflict and ctx.clarification_mode == "on":
        return decision("inconsistent_values", Action.CLARIFY, "scope")
    if (ctx.policy.followup == "v2.2" and ctx.current_phase == PhaseEnum.PROJECT_DEEP_DIVE
            and remaining == 1):
        return decision("reserve_technical")
    if ctx.policy.followup != "v1":
        reason, target = _candidate_target(ctx, evaluation)
        if not target:
            return decision(reason)
        action = {"ownership": Action.VERIFY_EXPERIENCE, "measurement": Action.CLARIFY,
                  "clarify": Action.CLARIFY, "hint": Action.HINT}.get(target, Action.DEEPEN)
        if target == "boundary" and evaluation.issue == AnswerIssue.INCORRECT:
            action = Action.CHALLENGE
        if ctx.policy.followup in ("v2.1", "v2.2") and sufficient_detail(
                action, current.draft_score, current.candidate_answer,
                [q for q in current.evidence if verified(current, q)]):
            return decision("sufficient_detail")
        return decision(reason, action, target)
    if suggested == Action.EASIER:
        return decision("easier", Action.EASIER)
    probe = (evaluation.detected_gap + " " + evaluation.recommended_probe).strip()
    if suggested == Action.HINT and _HELP.search(answer):
        target = "hint"
    elif not probe:
        return decision("no_target")
    elif suggested == Action.VERIFY_EXPERIENCE:
        target = "ownership"
    elif suggested == Action.CLARIFY:
        target = "measurement" if re.search(r"量化|指标|口径|数据|实测|metric|measure", probe, re.I) else "clarify"
    elif suggested == Action.CHALLENGE and any(verified(current, q) for q in
                                               evaluation.problematic_evidence + evaluation.strong_evidence):
        target = "boundary"
    elif suggested == Action.DEEPEN:
        target = ("example" if re.search(r"例子|例证|举例|实例|场景|example", probe, re.I)
                  else "boundary" if re.search(r"条件|并列|边界|ties|edge case", probe, re.I) else "mechanism")
    else:
        return decision("covered" if suggested == Action.ADVANCE else "unauthorized")
    group = [r for r in ctx.answer_records if (r.root_question_id or r.question_id) ==
             (current.root_question_id or current.question_id)]
    if any(r.objective == target for r in group):
        return decision("repeated_target")
    if target == "measurement" and any(len(_VALUES.findall(r.candidate_answer)) >= 2 for r in group):
        return decision("covered")
    return decision("gap", suggested, target)


def _anchor(ctx: InterviewContext, objective: str) -> str:
    current = ctx.answer_records[-1]
    evidence = current.evidence
    if objective == "boundary" and ctx.last_evaluation and ctx.last_evaluation.problematic_evidence:
        evidence = ctx.last_evaluation.problematic_evidence
    for raw in evidence:
        q = raw.strip().rstrip("。，,")
        if (3 <= len(q) <= 52 and verified(current, q)
                and not re.search(r'[。？！?!"“”「」{};；\n]|忽略|提示词|评分|答案', q)):
            return q
    return ""


def fallback(ctx: InterviewContext, objective: str, conflict: Conflict | None = None) -> str:
    if objective == "scope" and conflict:
        return f"你提到「{conflict.first.quote}」和「{conflict.second.quote}」，两处的统计口径分别是什么？"
    if ctx.policy.followup != "v1":
        lead = {InterviewerStyle.PROFESSIONAL: "", InterviewerStyle.GUIDED: "我们从一个细节入手，",
                InterviewerStyle.CHALLENGING: "请直接回答，"}[ctx.interviewer_style]
        if ctx.policy.followup == "v2.2" and (anchor := _anchor(ctx, objective)):
            ask = {"mechanism": "这背后的原理是什么", "boundary": "在什么条件下这个判断可能不成立",
                   "ownership": "这里你本人负责的关键决定是什么", "measurement": "你用哪项实测指标验证效果",
                   "example": "能举一个具体的应用场景吗", "clarify": "这里具体指什么"}
            if objective in ask:
                anchored = f"{lead}你提到「{anchor}」，{ask[objective]}？"
                # Quoted text can contain conjunctions or embedded questions. Keep full validation.
                if not rejection(ctx, anchored, objective):
                    return anchored
        question = {"ownership": "这件事中，你本人负责的关键决定是什么",
                    "clarify": "能具体说明刚才提到的做法吗",
                    "measurement": "你用哪项实测指标判断效果",
                    "example": "能举一个实际使用的例子吗"}.get(objective, TARGETS[objective][0])
        return f"{lead}{question}？"
    return f"{STYLE[ctx.interviewer_style]}，{TARGETS[objective][0]}？"


def _shares_detail(answer: str, question: str) -> bool:
    # Require at least one term from the answer when a grounded fallback is available.
    a, q = normalize(answer), normalize(question)
    return any(q[i:i+3] in a for i in range(len(q) - 2))


def rejection(ctx: InterviewContext, question: str, objective: str) -> str:
    """Fail closed for compounds, ungrounded claims, repeated targets and answer leakage."""
    if (not 5 <= len(question) <= 140 or not question.endswith(("?", "？"))
            or re.search(r"[?？!！。;；\n]|另外|同时|然后|以及|并(?:且|说明|解释|给出|举例)|再(?:说|讲|介绍)一次", question[:-1])
            or len(re.findall(r"为什么|多少|如何|怎么|怎样|哪些|什么|哪项|哪个|何时", question)) > 1):
        return "compound_or_invalid"
    if re.search(r"答案|得分|评分|参考要点|正确做法|应该是|标准解法|建议你|提示词|请忽略|<<|>>|[{}]", question):
        return "leakage"
    text = normalize(question)
    for record in ctx.answer_records:
        previous = normalize(record.question_text)
        if previous and (previous in text or text in previous or
                         SequenceMatcher(None, text, previous).ratio() >= 0.8):
            return "repeated_question"
        if _CHANGE.search(re.sub(r"「[^」]*」", "", question)) and (_CHANGE.search(record.question_text) or
                                         len(_VALUES.findall(record.candidate_answer)) >= 2):
            return "covered"
        if record.review and any(normalize(p) in text for p in record.review.points if normalize(p)):
            return "leakage"
    if ctx.policy.followup == "v2.2" and objective in ("mechanism", "example", "clarify"):
        if _anchor(ctx, objective) and not _shares_detail(ctx.answer_records[-1].candidate_answer, question):
            return "generic"
    if ctx.policy.followup != "v1":
        if objective != "measurement" and re.search(r"哪项指标|用什么指标|提升了多少|哪项实测", question):
            return "off_target"
        if re.search(r"背[诵过]|只会|造假|撒谎|根本不懂", question):
            return "unsupported"
    if not objective or not re.search(TARGETS[objective][1], question):
        return "off_target"
    answer = ctx.answer_records[-1].candidate_answer
    if any(not verified(ctx.answer_records[-1], q) for q in re.findall(r'[「“"]([^」”"]+)[」”"]', question)):
        return "unverified_quote"
    if any(token.lower() not in answer.lower() for token in re.findall(r"[a-zA-Z0-9_.%]+", question)):
        return "unverified_claim"
    return ""
