"""Resolve all switches once when creating the session. Restores never read current settings."""
from hashlib import sha256

from app.core.config import Settings
from app.models.interview import InterviewContext
from app.models.strategy import Strategy


def configure(ctx: InterviewContext, settings: Settings) -> None:
    legacy = Strategy.legacy(settings.m11_evaluator, True)
    ctx.evaluator_version = settings.m11_official_scorer or settings.m11_evaluator
    review = settings.m11_final_review or legacy.review
    seed = sha256(("m11:" + ctx.session_id).encode()).digest()
    sampled = int.from_bytes(seed[:8], "big") % 100 < settings.m11_shadow_percent
    ctx.strategy = Strategy(
        followup=settings.m11_followup_policy or legacy.followup,
        facts=settings.m11_fact_matcher or legacy.facts,
        review=review,
        shadow_scorer=settings.m11_shadow_scorer if sampled and
        settings.m11_shadow_scorer != ctx.evaluator_version else None,
        shadow_boundary=(sampled and settings.m11_shadow_boundary and
                         settings.m11_shadow_scorer == "turn-v3.1" and ctx.evaluator_version != "turn-v3.1"),
        shadow_review=settings.m11_shadow_review if sampled and settings.m11_shadow_review != review else None,
    )
    ctx.conservative_probes = ctx.strategy.followup in ("v2.1", "v2.2")
