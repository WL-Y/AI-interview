"""Select offline interview material without exposing answer keys or contacting GitHub."""
from dataclasses import dataclass, replace
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from app.services.expansion import families
from app.models.interview import InterviewContext, PhaseEnum, RoleEnum

DATA = Path(__file__).resolve().parents[2] / "data"

# More specific roles precede generic technology mentions in a job description.
ROLE_ALIASES = {
    "产品经理": r"产品经理|产品岗|产品设计|product manager|\bpm\b",
    "数据分析师": r"数据分析|商业分析|data analyst",
    "DevOps/SRE": r"devops|sre|运维",
    "前端工程师": r"前端|front[ -]?end",
    "后端工程师": r"后端|后臺|后台|服务端|back[ -]?end",
    "算法工程师": r"算法|机器学习|深度学习|大模型|llm|(?<![a-z])rag(?![a-z])|人工智能|自然语言处理|pytorch|transformer",
    "前端": r"javascript|typescript|react|vue|angular",
    "后端": r"(?<![a-z])java(?![a-z])|spring|fastapi|django|golang|python|mysql|redis",
}
GENERIC = {
    PhaseEnum.INTRODUCTION: [
        "你希望在下一份工作中承担什么职责？",
        "哪段经历最能体现你和这个岗位的匹配度？",
        "如果只选一个最近学到的技能，你会怎样介绍它？",
        "过去一年你在哪个方面进步最大？",
        "你希望今天重点讨论哪个项目？",
    ],
    PhaseEnum.PROJECT_DEEP_DIVE: [
        "请选一个你亲自参与的项目，说说你负责的关键环节。",
        "当时最难满足的约束是什么？",
        "哪个决定由你亲自拍板？你放弃了什么备选方案？",
        "你用什么数据判断这个改动有效？",
        "如果资源减半，你会保留哪部分设计？",
        "举一次方案没有达到预期的例子，你是怎么调整的？",
        "这个项目里你如何处理与同事的意见分歧？",
        "上线前你最担心什么风险？当时怎样验证？",
        "项目上线后，用户的反馈改变了你的哪些判断？",
        "如果重新开始，你最想先改掉哪个环节？",
    ],
    PhaseEnum.TECH_FOUNDATION: [
        "请选一个常用工具，解释它解决问题的核心原理。",
        "哪种场景不适合使用这个方案？",
        "你如何构造一个最小例子验证刚才的判断？",
        "同样的问题还有什么解决思路？",
        "如果输入规模扩大十倍，哪个环节最可能先遇到瓶颈？",
        "遇到偶发问题时，你通常怎样缩小排查范围？",
        "你会怎样设计一个能长期追踪质量的指标？",
        "边界条件发生变化时，你会怎样验证原先的假设？",
        "你会用什么方法防止已经解决的问题再次出现？",
        "请举一个理论上的最优方案在实际工作中不适用的例子。",
    ],
    PhaseEnum.Q_AND_A: [
        "接下来是反问环节。关于目标岗位，你最想向面试官确认什么？",
        "具体团队情况需要由招聘方确认。除此之外，你还希望了解什么？",
    ],
}


def normalize(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def resolve_role(ctx: InterviewContext) -> str:
    for text in (ctx.target_position, ctx.jd_summary, ctx.resume_summary, ctx.candidate_profile):
        for role, pattern in ROLE_ALIASES.items():
            if re.search(pattern, text, re.I):
                return role + "工程师" if role in ("前端", "后端") else role
    return ""


@dataclass(frozen=True)
class Item:
    id: str
    text: str
    role: str
    phase: PhaseEnum
    skill: str
    difficulty: int = 3
    url: str = ""


def _skill(phase, role, text):
    if phase == PhaseEnum.INTRODUCTION or phase == PhaseEnum.Q_AND_A:
        return "communication"
    if phase == PhaseEnum.PROJECT_DEEP_DIVE:
        return "project_experience"
    if re.search("数据库|索引|Redis|SQL", text, re.I):
        return "database"
    if re.search("HTTP|TCP|跨域", text, re.I):
        return "networking"
    return {"前端工程师": "javascript", "后端工程师": "system_design",
            "产品经理": "product", "算法工程师": "machine_learning",
            "数据分析师": "data_analysis", "DevOps/SRE": "cloud"}.get(role, "technical")


@lru_cache(maxsize=1)
def base_items() -> tuple[Item, ...]:
    seeds = json.loads((DATA / "question_bank.json").read_text(encoding="utf-8"))
    bank = []
    for role, phases in [*seeds.items(), ("", GENERIC)]:
        for phase, questions in phases.items():
            for text in questions:
                key = hashlib.sha256(text.encode()).hexdigest()[:16]
                bank.append(Item("local:" + key, text, role, PhaseEnum(phase), _skill(phase, role, text)))
    data = json.loads((DATA / "github/questions.json").read_text(encoding="utf-8"))
    for row in data["questions"]:
        source, line = row["id"].split(":")
        url = data["sources"][source] + "#L" + line
        phase = PhaseEnum.PROJECT_DEEP_DIVE if row["skill"] == "project_experience" else PhaseEnum.TECH_FOUNDATION
        bank.append(Item(**row, phase=phase, url=url))
    # Keep IDs derived from the original seed or pinned source line across editorial revisions.
    edits = json.loads((DATA / "question_edits.json").read_text(encoding="utf-8"))
    unknown = edits.keys() - {q.id for q in bank if q.role}
    if unknown:
        raise ValueError(f"Unmatched question revisions: {unknown}")
    for i, q in enumerate(bank):
        if q.id not in edits:
            continue
        patch = edits[q.id]
        if set(patch) - {"phase", "difficulty", "text"}:
            raise ValueError(f"Invalid question revision: {q.id}")
        text = patch.get("text", q.text)
        phase = PhaseEnum(patch.get("phase", q.phase))
        level = patch.get("difficulty", q.difficulty)
        if not text.strip() or level not in (2, 3, 4) or phase == PhaseEnum.Q_AND_A:
            raise ValueError(f"Invalid question metadata: {q.id}")
        bank[i] = replace(q, text=text, phase=phase, difficulty=level,
                          skill=q.skill if phase == q.phase else _skill(phase, q.role, text))
    return tuple(bank)


@lru_cache(maxsize=1)
def items() -> tuple[Item, ...]:
    additions = tuple(Item(key, material.text, group.role, *group.routing(material), level, group.reference)
                      for group in families() for key, level, material in group.entries())
    return base_items() + additions


@lru_cache(maxsize=1)
def catalogue() -> dict[str, Item]:
    return {item.id: item for item in items() if item.role}


@lru_cache(maxsize=1)
def topic_rows():
    rows = json.loads((DATA / "training_variants.json").read_text(encoding="utf-8"))
    for group in families():
        phase, skill = group.routing(group.variant)
        rows.append(dict(id=group.variant_id, text=group.variant.text, topic=group.topic,
                         phase=phase, skill=skill, difficulty=group.variant.difficulty or 3,
                         members=[key for key, _, _ in group.entries()],
                         points=group.variant.points, url=group.reference))
    return rows


@lru_cache(maxsize=1)
def family_ids():
    return {key: row["id"] for row in topic_rows() for key in (*row["members"], row["id"])}


def select_question(ctx: InterviewContext, *, easier: bool = False) -> Item | None:
    role = resolve_role(ctx)
    phase = ctx.current_phase
    state = ctx.adaptive_state
    history = {normalize(t.content) for t in ctx.transcript if t.role == RoleEnum.INTERVIEWER}
    used = {a.bank_id for a in ctx.answer_records}
    context = " ".join((ctx.target_position, ctx.jd_summary, ctx.resume_summary)).lower()
    difficulty = state.current_difficulty if state else 3
    if easier:
        difficulty = max(1, difficulty - 1)
    intro_done = phase == PhaseEnum.INTRODUCTION and any(
        "自我介绍" in text or "介绍一下你自己" in text for text in history)
    candidates = []
    for item in items():
        if item.phase != phase or item.role not in ("", role):
            continue
        if item.id in used or normalize(item.text) in history:
            continue
        if intro_done and re.search(r"自我介绍|介绍一下你自己|介绍自己", item.text):
            continue
        if item.skill == "java" and not re.search(r"(?<![a-z])java(?![a-z])|spring|jvm", context):
            continue
        if item.skill == "ai_product" and not re.search(r"(?<![a-z])(?:ai|rag|llm)(?![a-z])|智能|大模型", context):
            continue
        if item.skill == "rag" and not re.search(r"检索|知识库|大模型|llm|(?<![a-z])rag(?![a-z])|向量", context):
            continue
        if item.id.startswith("transformer:") and not re.search("自然语言|大模型|llm|transformer|nlp|注意力", context):
            continue
        candidates.append(item)

    # Preserve exact bank wording and attribution. Prefer a single focus where available.
    single = [q for q in candidates if len(re.findall(r"[？?]", q.text)) <= 1]
    planned = ctx.interview_plan and phase in (PhaseEnum.TECH_FOUNDATION, PhaseEnum.PROJECT_DEEP_DIVE)
    if planned:
        from app.services.personalization import priority
    else:
        candidates = single or candidates
    if not planned and state and state.turns_on_topic >= state.max_turns_per_topic:
        candidates = [q for q in candidates if q.skill != state.current_topic] or candidates
    if easier and candidates and not planned:
        nearest = min(abs(q.difficulty - difficulty) for q in candidates)
        candidates = [q for q in candidates if abs(q.difficulty - difficulty) == nearest]

    family = family_ids()
    discussed = {family[key] for key in used if key in family}
    recent = set(ctx.recent_bank_ids)
    prior_topics = {family[key] for key in recent if key in family}

    def rank(item: Item):
        topic = family.get(item.id)
        tags = set(re.findall(r"[a-z][a-z0-9+]+|性能|索引|事务|架构|优化|评估|指标|缓存|并发", item.text.lower()))
        overlap = sum(term in context for term in tags)
        coverage = state.coverage.get(item.skill, 0) if state else 0
        score = min(overlap, 3) - abs(item.difficulty - difficulty) - coverage
        if planned and topic:
            score = priority(ctx, item, topic, easier) + min(overlap, 3) * .2 - coverage * .1
        # References carry attribution, not a ranking bonus. Prefer fresh material
        # within the requested role, but keep all eligible items as fallbacks.
        if topic in discussed:
            score -= 2
        if topic in prior_topics:
            score -= 0.5
        if item.id in recent:
            score -= 4
        tie = hashlib.sha256((ctx.session_id + item.id).encode()).hexdigest()
        if phase == PhaseEnum.Q_AND_A:
            return (True, -GENERIC[phase].index(item.text), tie)
        return (bool(item.role), score, tie)

    return max(candidates, key=rank, default=None)
