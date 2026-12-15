"""Application startup checks — validates environment before serving requests."""

import logging

from app.core.config import settings
from app.services.llm_service import has_real_llm

logger = logging.getLogger(__name__)


def run_startup_checks():
    """Run validation on app startup. Logs warnings, does not abort."""
    # LLM check
    if not has_real_llm():
        logger.warning(
            "NO_LLM: 未配置 LLM API Key。所有 AI 调用将使用 Mock 模式。"
            "设置 DEEPSEEK_API_KEY 或 QWEN_API_KEY 启用真实 LLM。"
        )
    else:
        if settings.deepseek_api_key:
            logger.info("LLM primary: DeepSeek (%s)", settings.deepseek_model)
        if settings.qwen_api_key:
            logger.info("LLM fallback: Qwen (%s)", settings.qwen_model)

    if not settings.volcano_stt_token:
        logger.info("未配置语音识别服务。网页仍可使用浏览器识别或键盘输入。")
    if not settings.volcano_tts_token:
        logger.info("未配置语音合成服务。可通过浏览器重听题目。")
    logger.info("Session storage: %s", "SQLite file" if settings.session_db_path else "memory")
