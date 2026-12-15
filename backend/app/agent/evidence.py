"""Exact code-point offsets in the candidate's submitted answer, shared by both graders."""
import re

from app.models.interview import AnswerRecord, InterviewContext, Span


def locate(text: str, quote: str, limit: int = 200) -> Span | None:
    if not quote.strip() or not min(3, len(text.strip())) <= len(quote.strip()) <= limit:
        return None
    start = text.find(quote)
    if start < 0 or text.find(quote, start + 1) >= 0:
        return None
    # Reject slices that change polarity, numbers or units at their boundaries.
    end = start + len(quote)
    if re.search(r"(?:不|没|无|未|并非|不是|没有|从未|不能|不会|不曾|并未|否认)\s*$", text[:start]):
        return None
    if quote[0].isdigit() and start and text[start - 1] in "0123456789.-−+":
        return None
    if quote[-1].isdigit() and re.match(r"\d|\.\d|[%％]", text[end:]):
        return None
    return Span(start=start, end=end)


def verified(record: AnswerRecord, quote: str, limit: int = 200) -> Span | None:
    span = locate(record.candidate_answer, quote, limit)
    if span and not any(s.start < span.end and span.start < s.end for s in record.superseded):
        return span
    return None


def excerpts(record: AnswerRecord) -> list[str]:
    """Never join separated windows into a citable string. Bound by answer, not session."""
    text = record.candidate_answer
    windows = [(0, min(len(text), 700))]
    if len(text) > 700:
        windows += [(len(text) - 200, len(text)), (len(text) // 2 - 80, len(text) // 2 + 80)]
        for quote in record.evidence[:3]:
            span = verified(record, quote)
            if span:
                windows.append((max(0, span.start - 40), min(len(text), span.end + 40)))
    merged = []
    for start, end in sorted(windows):
        if merged and merged[-1][1] >= start:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    parts = []
    for start, end in merged:
        for stale in sorted(record.superseded, key=lambda s: s.start):
            if stale.end <= start or stale.start >= end:
                continue
            if start < stale.start:
                parts.append(text[start:stale.start])
            start = stale.end
        if start < end:
            parts.append(text[start:end])
    return parts


def main_records(records: list[AnswerRecord]) -> list[AnswerRecord]:
    return [r for r in records if not r.follow_up_index]


def group_assessment(root, children):
    """Diagnostic only. Only independent, verified new evidence can add up to one point."""
    if root.is_estimate or root.draft_score is None or not children:
        return None
    blocked = bool(root.pending_clarification or root.superseded or root.answer_issue == "incorrect")
    scores = []
    seen = {root.objective}
    for child in children:
        if child.objective == "hint":
            break
        if child.is_estimate or child.draft_score is None:
            continue
        if child.pending_clarification or child.superseded or child.answer_issue == "incorrect":
            blocked = True
        if not child.objective or child.objective in seen or child.objective == "scope" or child.answer_issue != "adequate":
            continue
        quote = child.covered.get(child.objective)
        if (quote and verified(child, quote) and quote not in root.candidate_answer
                and child.draft_score >= 3 and child.sub_scores.get("correctness", 0) >= 2):
            if child.objective == "measurement":
                from app.agent.live.followup_policy import measured
                if not measured(quote):
                    continue
            scores.append(child.draft_score)
            seen.add(child.objective)
    score = root.draft_score
    if scores and not blocked:
        score = round(min(score + 1, max(score, (score + max(scores)) / 2)), 1)
    return {"score": score, "confirmed": len(scores),
            "state": "review" if blocked else "supplemented" if score > root.draft_score else "unchanged"}


def review_records(ctx: InterviewContext) -> list[dict]:
    """One report/attempt per root. Child records are feedback, never separate grades."""
    groups = {}
    for record in ctx.answer_records:
        row = record.model_dump(mode="json", exclude={"superseded", "objective", "covered", "answer_issue"})
        quotes = list(record.evidence)
        if ctx.scorecard:
            quotes.extend(r.quote for r in ctx.scorecard.dimension_scores
                          if r.question_id == record.question_id and r.quote)
        spans = {q: span.model_dump() for q in dict.fromkeys(quotes) if (span := verified(record, q))}
        row["evidence"] = list(spans)
        row["evidence_spans"] = list(spans.values())
        if record.follow_up_index:
            groups[record.root_question_id]["follow_ups"].append(row)
        else:
            row["follow_ups"] = []
            groups[record.question_id] = row
    if ctx.interview_plan and ctx.scorecard:
        for root in main_records(ctx.answer_records):
            children = [r for r in ctx.answer_records if r.follow_up_index and r.root_question_id == root.question_id]
            if assessment := group_assessment(root, children):
                groups[root.question_id]["mastery"] = assessment
    return list(groups.values())
