"""Local, bounded features for planning. Raw resume lines never enter the selection index."""
from collections import Counter, defaultdict
from functools import lru_cache
import json
import re

from app.models.interview import InterviewContext, PhaseEnum
from app.models.personalization import ProjectFocus, SessionPlan
from app.services.question_bank import DATA, catalogue, family_ids, resolve_role, topic_rows

TECH = PhaseEnum.TECH_FOUNDATION
PROJECT = PhaseEnum.PROJECT_DEEP_DIVE
LEVELS = {"warmup": 2, "standard": 3, "challenge": 4}
NEGATION = re.compile(r"(?:没用过|没有|未|没|不涉及|不熟悉|不用|不了解|不具备|无需|不要求|无)(?:使用过?|接触过?|做过|掌握|任何|熟悉|相关|实际|负责|参与|\s){0,4}$")
METRICS = re.compile(r"P(?:50|90|95|99)|QPS|延迟|耗时|响应时间|错误率|转化率|留存率|召回率|准确率|吞吐量|可用性", re.I)
ACTION = re.compile(r"负责|主导|设计|实现|推动|开发|改造|落地|优化|决策|参与")
SPLIT = re.compile(r"[\n。；;！!?？]+")


def _terms(text):
    # CJK bigrams let all 276 families participate, even those without curated aliases.
    text = text.lower()
    return set(re.findall(r"[a-z][a-z0-9.+#-]*", text)) | set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", text))


@lru_cache(maxsize=1)
def index():
    families = {r["id"]: r["topic"] for r in topic_rows()}
    labels = json.loads((DATA / "m13_tags.json").read_bytes())
    aliases = defaultdict(list)
    for role, vocab in labels.items():
        for name, (terms, tech, project) in vocab.items():
            pattern = "|".join(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])"
                               if word.isascii() else re.escape(word) for word in terms.split("|"))
            groups = tuple(tuple("variant:" + slug if "variant:" + slug in families else "variant:m12-" + slug
                                 for slug in field.split()) for field in (tech, project))
            aliases[role].append((name, re.compile(pattern, re.I), *groups))
    tokens = {k: _terms(label) for k, label in families.items()}
    counts = Counter(term for row in tokens.values() for term in row)
    by_role = defaultdict(set)
    for item in catalogue().values():
        if item.phase in (TECH, PROJECT):
            by_role[item.role].add(family_ids()[item.id])
    return aliases, {k: {w for w in v if counts[w] <= 8} for k, v in tokens.items()}, by_role


def _mentions(pattern, line):
    return any(not NEGATION.search(line[max(0, match.start()-14):match.start()]) for match in pattern.finditer(line))


def build_plan(ctx: InterviewContext, resume: str, job: str, history=()) -> SessionPlan | None:
    role = resolve_role(ctx)
    aliases, tokens, by_role = index()
    if ctx.focus_question_id or not role or not by_role.get(role):
        return None
    resume = (resume or ctx.resume_summary)[:12000]
    job = (job or ctx.jd_summary)[:4000]
    lines = [s.strip() for s in SPLIT.split(resume) if s.strip()]
    vocabulary = aliases[role]
    projects, roles = [], set()
    for line in lines:
        tags = [label for label, pattern, *_ in vocabulary if _mentions(pattern, line)]
        if not tags:
            continue
        roles.update(tags)
        projects.append(ProjectFocus(tags=tags, contribution=bool(ACTION.search(line)),
                                     measures=list(dict.fromkeys(METRICS.findall(line)))[:4]))
    projects.sort(key=lambda p: (p.contribution, bool(p.measures)), reverse=True)
    requirements = [label for label, pattern, *_ in vocabulary if _mentions(pattern, job)]
    # Use explicit experience signals only. A JD's requested years do not establish experience.
    level = "standard"
    if re.search(r"应届|校招|实习生|在校生|毕业生", resume + ctx.target_position):
        level = "entry"
    elif re.search(r"资深|高级|技术负责人|架构师|(?<!\d)(?:[5-9]|1\d|2\d)\s*年(?:以上)?(?:的)?(?:工作|开发|项目|相关)?经验",
                   resume + ctx.target_position):
        level = "experienced"
    plan = SessionPlan(role=role, projects=projects[:8], requirements=requirements, level=level,
                       project_percent={"entry": 30, "standard": 40, "experienced": 50}[level])
    # Exclude negative clauses from token matching as well as explicit labels.
    def positive(text):
        return _terms(" ".join(c for c in re.split(r"[,，。；;\n]", text)
                               if not re.search(r"未接触|没用|没有|不熟悉|不用|不涉及|不要求|无需|未使用|不了解", c)))
    cv, jd = positive(resume), positive(job)
    for key in sorted(by_role[role]):
        value = min(2, len(cv & tokens[key])) + min(2, len(jd & tokens[key]))
        if value:
            plan.priorities[key] = plan.project_priorities[key] = float(value)
    for label, _, technical, project in vocabulary:
        owned = label in roles
        required = label in requirements
        if not (owned or required):
            continue
        examples = [p for p in plan.projects if label in p.tags]
        backed = any(p.contribution for p in examples)
        for in_project, keys in ((False, technical), (True, project)):
            if in_project and not owned:
                continue
            priorities = plan.project_priorities if in_project else plan.priorities
            for order, key in enumerate(keys):
                if key not in by_role[role]:
                    continue
                weight = (4 if owned else 0) + (3 if required else 0) + int(backed) - order * .35
                if weight > priorities.get(key, 0):
                    priorities[key] = weight
                    if in_project and backed:
                        plan.anchors[key] = label
    for item in history:
        key = item["id"]
        if key not in by_role[role]:
            continue
        if item["count"] >= 2:
            plan.targets[key] = adjust(LEVELS[ctx.difficulty], item["mean"])
        if item["mean"] < 3:
            for priorities in (plan.priorities, plan.project_priorities):
                priorities[key] = priorities.get(key, 0) + 1
    return plan


def adjust(base, score):
    return max(2, min(4, base + (1 if score >= 4 else -1 if score < 3 else 0)))


def priority(ctx, item, key, easier):
    plan = ctx.interview_plan
    target = plan.targets.get(key, LEVELS[ctx.difficulty])
    if easier:
        target = max(2, target - 1)
    phase = item.phase
    relevance = (plan.project_priorities if phase == PROJECT else plan.priorities).get(key, 0)
    if phase == PROJECT and key not in plan.anchors:
        relevance = min(2, relevance)
    gap = abs(item.difficulty - target)
    # In normal routing, avoid an off-level question when the family has a matching one.
    return relevance - 1.6 * gap - (9 if key in plan.practised else 0)


def activate(ctx, item):
    plan = ctx.interview_plan
    if not plan:
        return item.text
    if item.phase not in (TECH, PROJECT):
        plan.active_topic, plan.actual_level, plan.active_prefix = "", None, ""
        return item.text
    key = family_ids().get(item.id, "")
    plan.active_topic, plan.actual_level, plan.active_prefix = key, item.difficulty, ""
    if ctx.adaptive_state:
        ctx.adaptive_state.current_difficulty = item.difficulty
    if key:
        if key not in plan.practised:
            plan.practised.append(key)
        if item.phase == PROJECT and key in plan.anchors and not item.id.startswith("variant:"):
            # No inferred names, outcomes, or untrusted text in the displayed question.
            plan.active_prefix = f"可以结合简历中提到的「{plan.anchors[key]}」来回答。"
    return plan.active_prefix + item.text


def canonical_question(ctx, question):
    plan = ctx.interview_plan
    if plan and plan.active_prefix and ctx.current_bank_id:
        item = catalogue().get(ctx.current_bank_id)
        if item and question == plan.active_prefix + item.text:
            return item.text
    return question


def observe(ctx, record):
    plan = ctx.interview_plan
    if (not plan or not plan.active_topic or record.follow_up_index or record.is_estimate
            or record.phase not in (TECH, PROJECT) or record.draft_score is None
            or family_ids().get(record.bank_id) != plan.active_topic):
        return
    key = plan.active_topic
    plan.targets[key] = adjust(plan.actual_level or LEVELS[ctx.difficulty], record.draft_score)
