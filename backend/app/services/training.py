"""Deterministic daily practice from an account's archived attempts and review queue."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from hashlib import sha256

from app.models.interview import PhaseEnum
from app.services.question_bank import Item, catalogue, topic_rows

LOCAL = timezone(timedelta(hours=8))
GOAL = 3
INTERVALS = (1, 3, 7, 14, 30)


@dataclass(frozen=True)
class Scenario:
    item: Item
    topic: str
    points: tuple[str, str]
    members: tuple[str, ...]


@lru_cache(maxsize=1)
def topics() -> dict[str, Scenario]:
    """Look up both the original questions and their independent scenario by stable ID."""
    bank = catalogue()
    index: dict[str, Scenario] = {}
    for row in topic_rows():
        members = tuple(row["members"])
        first = bank[members[0]]
        phase = PhaseEnum(row["phase"])
        variant = Item(row["id"], row["text"], first.role, phase, row["skill"],
                       difficulty=row["difficulty"], url=row.get("url", ""))
        scenario = Scenario(variant, row["topic"], tuple(row["points"]), members)
        if (len(scenario.points) != 2 or not variant.id.startswith("variant:") or
                variant.difficulty not in (2, 3, 4) or phase == PhaseEnum.Q_AND_A or
                (phase == PhaseEnum.PROJECT_DEEP_DIVE) != (variant.skill == "project_experience") or
                (phase == PhaseEnum.INTRODUCTION) != (variant.skill == "communication")):
            raise ValueError(f"Invalid training material: {variant.id}")
        for key in (*members, variant.id):
            if key in index or (key != variant.id and bank[key].role != first.role):
                raise ValueError(f"Duplicate or mismatched training topic: {key}")
            index[key] = scenario
    return index


def practice_item(key: str) -> Item | None:
    if key.startswith("variant:"):
        scenario = topics().get(key)
        return scenario.item if scenario else None
    return catalogue().get(key)


def day_at(timestamp: float) -> date:
    return datetime.fromtimestamp(timestamp, LOCAL).date()


def due_date(days: set[date]) -> date:
    """A repeated answer on the same calendar day never jumps a review interval."""
    return max(days) + timedelta(days=INTERVALS[min(len(days), len(INTERVALS))-1])


def skill_history(events: list[dict], role: str) -> list[dict]:
    """Latest formal attempt on each of up to five distinct questions per topic."""
    areas = defaultdict(dict)
    for event in reversed(events):
        key = event["practice_id"]
        scenario = topics().get(key)
        if (not scenario or event["role"] != role or scenario.item.role != role or event["estimate"]
                or event["score"] not in (1, 2, 3, 4, 5)):
            continue
        scores = areas[scenario.item.id]
        if len(scores) < 5:
            scores.setdefault(key, event["score"])
    result = []
    for key, scores in areas.items():
        mean = round(sum(scores.values()) / len(scores), 1)
        result.append(dict(id=key, topic=topics()[key].topic, count=len(scores), mean=mean,
                           level="继续验证" if len(scores) < 2 else
                           "优先巩固" if mean < 3 else "进阶练习" if mean >= 4 else "保持练习"))
    return sorted(result, key=lambda r: (r["mean"], -r["count"], r["id"]))


def build_plan(uid: str, target: str, events: list[dict], notes: list[dict], today: date) -> dict:
    # One snapshot, ordered by completion. No answer text, file or JD is needed.
    dates: dict[str, set[date]] = defaultdict(set)
    assessed: dict[str, int] = {}
    done = set()
    for row in events:
        key = row["practice_id"]
        day = day_at(row["completed"])
        if day > today:
            continue
        dates[key].add(day)
        if day == today:
            done.add(key)
        if not row["estimate"] and row["score"] in (1, 2, 3, 4, 5):
            assessed[key] = row["score"]
    role = target or next((r["role"] for r in reversed(events) if r["role"] != "通用岗位"), "")
    review, areas, reserved = [], {}, set()
    for entry in notes:
        key = entry["practice_id"]
        if entry["state"] != "pending" or not dates.get(key):
            continue
        # A new low score replaces the note's source report and restarts the sequence.
        anchor = day_at(entry["reopened"]) if "reopened" in entry else datetime.fromisoformat(
            entry["completed_at"]).astimezone(LOCAL).date()
        active = {d for d in dates[key] if d >= anchor} or {anchor}
        due = due_date(active)
        scenario = topics().get(key)
        label = scenario.topic if scenario else "面试追问"
        weak = assessed.get(key, 5) < 3
        if scenario:
            candidate = scenario.item
            if candidate.id in dates:
                candidate = next((catalogue()[k] for k in scenario.members if k not in dates), None)
            area = areas.setdefault(scenario.item.id, {
                "topic": label, "role": entry["role"], "count": 0, "low": 0, "manual": 0,
                "variant_id": candidate.id if candidate else "",
                "variant_title": candidate.text if candidate else "",
                "sid": entry["session_id"], "question_id": entry["question_id"],
            })
            if weak and not area["low"]:
                area["sid"], area["question_id"] = entry["session_id"], entry["question_id"]
            area["count"] += 1
            area["manual"] += int(entry.get("reason") == "manual")
            area["low"] += int(weak)
            reserved.add(scenario.item.id)
        review.append({
            "practice_id": key, "topic": label, "role": entry["role"], "title": entry["title"],
            "due": due.isoformat(), "days_left": (due - today).days, "weak": weak,
            "variant_id": areas[scenario.item.id]["variant_id"] if scenario else "",
        })
    review.sort(key=lambda r: (r["due"], not r["weak"], r["role"] != role, r["practice_id"]))
    focus = sorted(areas.values(), key=lambda a: (-a["low"], a["role"] != role, -a["count"], a["topic"]))
    tasks = []
    selected = set()
    remaining = max(0, GOAL - len(done))

    def add(key, kind, title, label, job, reason):
        if len(tasks) < remaining and key not in selected and key not in done:
            tasks.append(dict(practice_id=key, kind=kind, title=title, topic=label, role=job, reason=reason))
            selected.add(key)

    for r in review:
        if r["days_left"] <= 0:
            add(r["practice_id"], "review", r["title"], r["topic"], r["role"],
                "今天到期" if not r["days_left"] else f"已到期 {-r['days_left']} 天")
    for area in focus:
        key = area["variant_id"]
        if key:
            add(key, "variant" if key.startswith("variant:") else "related",
                area["variant_title"], area["topic"], area["role"],
                "练习低分知识点" if area["low"] else "来自待复习题")
    # Stable daily order. Prefer new topics, then unseen questions in practiced topics.
    studied = {topics()[k].item.id for k in dates if k in topics()}
    fresh = [q for q in catalogue().values() if q.role == role and q.id not in dates and q.id in topics()
             and topics()[q.id].item.id not in reserved]
    skills = skill_history(events, role)
    levels = {s["id"]: s["mean"] for s in skills if s["count"] >= 2}
    def difficulty(q):
        mean = levels.get(topics()[q.id].item.id, 3)
        return 2 if mean < 3 else 4 if mean >= 4 else 3

    fresh.sort(key=lambda q: (difficulty(q) != 2, topics()[q.id].item.id in studied, abs(q.difficulty - difficulty(q)),
                              sha256(f"{uid}|{today}|{q.id}".encode()).digest()))
    for q in fresh:
        if len(tasks) >= remaining:
            break
        topic = topics()[q.id]
        if topic.item.id not in reserved:
            add(q.id, "new", q.text, topic.topic, q.role, "巩固薄弱主题" if difficulty(q) == 2 else q.role)
            reserved.add(topic.item.id)
    return dict(day=today.isoformat(), goal=GOAL, completed=len(done), role=role,
                reviews=review, areas=focus, tasks=tasks, skills=skills)
