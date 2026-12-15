"""Narrow, literal comparisons. Missing scope is unknown, never an inconsistency."""
from dataclasses import dataclass
from decimal import Decimal
import re

from app.agent.evidence import verified
from app.models.interview import AnswerRecord, Span

# Require explicit subject, phase, period, environment, statistic and unit in one clause.
_LATENCY = re.compile(
    r"(?P<object>[\w一-龥]{2,24}?)(?:优化|改动|上线)(?P<stage>前|后)[，, ]*"
    r"(?P<period>(?:周[一二三四五六日]|[0-9]{1,2}月[0-9]{1,2}日)\s*\d{1,2}\s*点到\s*\d{1,2}\s*点)"
    r"\s*(?P<env>生产|测试|预发)(?:环境)?\s*(?P<stat>P(?:50|90|95|99)|平均值|均值|中位数)"
    r"\s*(?:是|为|=|：)\s*(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>毫秒|ms|秒|s)"
    r"(?=$|[。；;！\n])", re.I)
_CORRECTION = re.compile(r"更正(?:一下)?|纠正一下|刚才.{0,8}说错了|应该改为")
_DEFINITION = re.compile(r"(?P<metric>[\u4e00-\u9fa5]{2,8}率)的分母是[^，。；\n]{2,30}")


@dataclass(frozen=True)
class Fact:
    scope: tuple[str, ...]
    value: Decimal
    quote: str
    span: Span


@dataclass(frozen=True)
class Conflict:
    previous: AnswerRecord
    first: Fact
    second: Fact


def facts(record: AnswerRecord) -> list[Fact]:
    if re.search(r"不确定|记不清|大概|好像|可能|估计|大约|左右|约为|范围|或者", record.candidate_answer):
        return []
    found = []
    for match in _LATENCY.finditer(record.candidate_answer):
        quote = match.group()
        span = verified(record, quote)
        if not span or re.search(r"约|不是|不到", quote):
            continue
        subject = re.sub(r"^(?:更正一下|更正|纠正一下)", "", match["object"])
        if len(subject) < 2:
            continue
        scope = (subject, match["stage"], re.sub(r"\s", "", match["period"]),
                 match["env"], match["stat"].upper())
        factor = 1000 if match["unit"].lower() in ("秒", "s") else 1
        found.append(Fact(scope, Decimal(match["value"]) * factor, quote, span))
    return found[:3]


def _supersede(old: AnswerRecord, current: AnswerRecord, span: Span):
    old.superseded.append(span)
    old.corrected_by = current.question_id
    old.pending_clarification = False


def reconcile(records: list[AnswerRecord]) -> tuple[Conflict | None, bool]:
    """Run once after accepting a turn. Only cited claims within this session participate."""
    current = records[-1]
    correction = bool(_CORRECTION.search(current.candidate_answer))
    if correction and (definition := _DEFINITION.search(current.candidate_answer)):
        # Only link an explicit correction to an unambiguous earlier definition.
        metric = definition["metric"]
        candidates = []
        for old in records[:-1]:
            if metric not in old.candidate_answer:
                continue
            for match in re.finditer(r"分母是[^，。；\n]{2,30}", old.candidate_answer):
                if span := verified(old, match.group()):
                    candidates.append((old, span))
        if len(candidates) == 1:
            _supersede(candidates[0][0], current, candidates[0][1])
    recent = facts(current)
    for new in recent:
        matches = [(r, f) for r in records[:-1] for f in facts(r) if f.scope == new.scope]
        if correction:
            for old, fact in matches:
                if fact.value != new.value:
                    _supersede(old, current, fact.span)
                old.pending_clarification = False
        elif matches and not any(r.pending_clarification for r, _ in matches):
            old, previous = matches[-1]
            if previous.value != new.value:
                return Conflict(old, previous, new), False
    return None, correction
