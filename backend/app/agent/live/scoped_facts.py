"""Conservative candidate-only matching for explicit Chinese measurement clauses."""
import re
from decimal import Decimal

from app.agent.evidence import verified
from app.agent.live.facts import Conflict, Fact, _supersede
from app.models.interview import AnswerRecord

_CHANGE = re.compile(r"更正(?:一下)?|纠正(?:一下)?|刚才.{0,10}(?:说错|记错)了|应该改为|口误")
_UNCERTAIN = re.compile(r"大约|约|左右|估计|大概|不确定|记不清|可能|好像|应该是|最多|至少|不是|假设|比如|如果|或者")
_DAY = r"(?P<day>(?:周|星期)[一二三四五六日天]|(?:\d{4}年)?\d{1,2}月\d{1,2}日)"
_PERIOD = re.compile(_DAY + r"(?P<a>\d{1,2})(?:点|时|[:：]00)?(?:到|至|[-~—])(?P<b>\d{1,2})(?:点|时|[:：]00)")
_SUBJECT = re.compile(r"(?P<subject>[\w-]{2,24}?)(?:优化|改动|上线|发布)(?P<stage>前|后)")
_ENV = re.compile(r"生产|线上|测试|预发|压测")
_MEASURE = re.compile(
    r"(?P<stat>P(?:50|90|95|99)|平均值?|均值|中位数|成功率|错误率|转化率|命中率|失败率|可用率)"
    r"(?:延迟|耗时|时延)?(?:是|为|=|：|:)?(?P<value>\d{1,12}(?:\.\d{1,9})?)"
    r"(?P<unit>毫秒|ms|秒|s|%|％|个百分点)(?=$|[，,])", re.I)
# A correction can name a metric locally or refer back to a single named denominator.
_DEFINITION = re.compile(r"(?P<metric>[\u4e00-\u9fff]{1,8}率)(?:的|[，,])?分母(?:是|为)(?P<value>[^，,。；;\n]{2,32})")


def _clauses(text):
    for m in re.finditer(r"[^。；;！？\n]+", text):
        yield m.group().strip()


def _period(m):
    a, b = int(m["a"]), int(m["b"])
    if not 0 <= a < b <= 24:
        return None
    day = m["day"].replace("星期", "周").replace("天", "日")
    return f"{day}/{a}-{b}"


def facts(record: AnswerRecord) -> list[Fact]:
    found = []
    for raw in _clauses(record.candidate_answer):
        if _UNCERTAIN.search(raw) or len(raw) > 180:
            continue
        span = verified(record, raw)
        text = re.sub(r"\s", "", _CHANGE.sub("", raw))
        # Reject mixed scopes instead of attaching a number to the nearest project.
        periods, environments = list(_PERIOD.finditer(text)), _ENV.findall(text)
        measures = list(_MEASURE.finditer(text))
        if not span or len(periods) != 1 or len(environments) != 1 or len(measures) != 1:
            continue
        period = _period(periods[0])
        env = environments[0].replace("线上", "生产")
        remaining = _ENV.sub("", _PERIOD.sub("", text)).replace("环境", "")
        subjects = list(_SUBJECT.finditer(remaining))
        if not period or len(subjects) != 1:
            continue
        subject = re.sub(r"^(?:我们|我|在|的)+", "", subjects[0]["subject"])
        if len(subject) < 2:
            continue
        m = measures[0]
        stat = re.sub(r"^平均值?$|^均值$", "均值", m["stat"].upper()).replace("中位数", "P50")
        unit = m["unit"].lower().replace("％", "%")
        if stat.endswith("率") != (unit in ("%", "个百分点")):
            continue
        value = Decimal(m["value"]) * (1000 if unit in ("秒", "s") else 1)
        scale = unit if stat.endswith("率") else "ms"
        scope = (subject, subjects[0]["stage"], period, env, stat, scale)
        found.append(Fact(scope, value, raw, span))
    return found[:3]


def _definitions(record):
    for clause in _clauses(record.candidate_answer):
        if _UNCERTAIN.search(clause):
            continue
        for m in _DEFINITION.finditer(clause):
            metric = re.sub(r"^(?:我们用|我们以|我用|我以|更正一下|更正|纠正一下|纠正)", "", m["metric"])
            if span := verified(record, m.group()):
                yield metric, m["value"], span
        # e.g. “我们用激活率判断引导效果，分母是当日访客”
        if "分母" in clause and not _DEFINITION.search(clause):
            match = re.search(r"(?:用|以|看)([\u4e00-\u9fff]{1,6}率)(?:判断|衡量|评估)[^，,]*[，,](分母(?:是|为)([^，,]{2,32}))", clause)
            if match and (span := verified(record, match[2])):
                yield match[1], match[3], span


def reconcile(records: list[AnswerRecord]) -> tuple[Conflict | None, bool]:
    current = records[-1]
    prior = records[:-1]
    explicit = bool(_CHANGE.search(current.candidate_answer))
    corrected = False
    if explicit:
        for metric, value, span in _definitions(current):
            clause = re.split(r"[。；;\n]", current.candidate_answer[:span.end])[-1]
            if not _CHANGE.search(clause):
                continue
            old_defs = [(old, v, s) for old in prior for key, v, s in _definitions(old) if key == metric]
            if len(old_defs) == 1 and old_defs[0][1] != value:
                old, _, previous = old_defs[0]
                _supersede(old, current, previous)
                corrected = True
    history = [(old, fact) for old in prior for fact in facts(old)]
    conflict = None
    for new in facts(current):
        matches = [(old, fact) for old, fact in history if fact.scope == new.scope]
        if _CHANGE.search(new.quote):
            for old, fact in matches:
                if fact.value != new.value:
                    _supersede(old, current, fact.span)
                    corrected = True
                old.pending_clarification = False
        elif matches and not any(old.pending_clarification for old, _ in matches):
            old, fact = matches[-1]
            if fact.value != new.value and conflict is None:
                conflict = Conflict(old, fact, new)
    # A correction concerning a different metric cannot cancel a distinct conflict.
    return conflict, bool(corrected and conflict is None)
