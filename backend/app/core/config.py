"""Application configuration loaded from environment variables."""

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings

from app.models.strategy import FactMatcher, Followup, Review, Scorer


class Settings(BaseSettings):
    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}

    # ── LLM ──────────────────────────────────────────
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-flash"

    qwen_api_key: str = ""
    qwen_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    qwen_model: str = "qwen-max"

    # ── Voice (Volcano Engine) ────────────────────────
    volcano_stt_app_id: str = ""
    volcano_stt_token: str = ""
    volcano_tts_app_id: str = ""
    volcano_tts_token: str = ""

    # ── LiveKit ──────────────────────────────────────
    livekit_url: str = "ws://localhost:7880"
    livekit_api_key: str = "devkey"
    livekit_api_secret: str = "secret"

    # ── Database ─────────────────────────────────────
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/ai_interview"
    redis_url: str = "redis://localhost:6379/0"
    # Empty by default for temporary sessions. Set a local file to survive restarts.
    session_db_path: str = ""
    learning_db_path: str = str(Path(__file__).resolve().parents[2] / ".sessions" / "learning.sqlite3")
    secure_cookies: bool = False

    # Session creation freezes these choices. Existing sessions retain their own versions.
    m11_evaluator: Literal["turn-v2", "turn-v3"] = "turn-v2"
    m11_official_scorer: Scorer | None = None
    m11_followup_policy: Followup | None = None
    m11_fact_matcher: FactMatcher | None = None
    m11_final_review: Review | None = None
    m11_shadow_scorer: Scorer | None = None
    m11_shadow_review: Review | None = None
    m11_shadow_boundary: bool = False
    m11_shadow_percent: int = Field(default=0, ge=0, le=100)
    m11_followups: bool = True
    m11_clarification: Literal["off", "observe", "on"] = "observe"
    m11_styles: bool = True
    m13_enabled: bool = True

    # ── App ──────────────────────────────────────────
    # Keep exception details out of API responses unless explicitly enabled locally.
    debug: bool = False
    log_level: str = "INFO"


settings = Settings()
