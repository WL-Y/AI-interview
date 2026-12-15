"""LLM service — DeepSeek (primary) + Qwen (fallback) with timeout & retry.

Uses httpx directly (no LangChain dependency) for OpenAI-compatible chat API.
Fallback chain: DeepSeek ─timeout→ Qwen ─error→ explicit error
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
import logging
import ssl
from typing import Optional

import certifi
import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

# The API lifespan owns the connection pool. Separate event loops never share sockets.
_clients: dict[asyncio.AbstractEventLoop, httpx.AsyncClient] = {}
last_model = ContextVar("last_llm_model", default="")


def _new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(verify=ssl.create_default_context(cafile=certifi.where()))


@asynccontextmanager
async def llm_pool():
    loop = asyncio.get_running_loop()
    async with _new_client() as client:
        _clients[loop] = client
        try:
            yield client
        finally:
            _clients.pop(loop, None)


PRIMARY_TIMEOUT = 10.0      # seconds for normal requests
BATCH_TIMEOUT = 45.0        # seconds for batch operations (e.g. personalise all questions)


# ═══════════════════════════════════════════════════════════
# Low-level API call
# ═══════════════════════════════════════════════════════════

async def _call_openai_compatible(
    messages: list[dict],
    base_url: str,
    api_key: str,
    model: str,
    timeout: float = 30.0,
    max_tokens: int = 2048,
    temperature: float = 1.0,  # DeepSeek 推荐 temperature=1.0
) -> str:
    """Call any OpenAI-compatible chat completions endpoint."""
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    # DeepSeek V4 enables thinking by default. Disable it for the low-latency
    # interview loop, but don't send provider-specific fields to Qwen.
    if model.startswith("deepseek-"):
        body["thinking"] = {"type": "disabled"}

    client = _clients.get(asyncio.get_running_loop())
    if client is None:
        # CLI and unit tests run without the server lifespan.
        async with _new_client() as temporary:
            resp = await temporary.post(url, headers=headers, json=body, timeout=timeout)
    else:
        resp = await client.post(url, headers=headers, json=body, timeout=timeout)
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Provider returned no text")
    return content


# ═══════════════════════════════════════════════════════════
# Public API
# ═══════════════════════════════════════════════════════════

async def llm_invoke(
    prompt: str,
    system_prompt: str = "",
    use_fallback: bool = False,
    timeout: Optional[float] = None,
) -> str:
    """Invoke LLM with automatic fallback.

    Chain: DeepSeek (timeout) → Qwen → caller fallback

    Args:
        timeout: Override the primary timeout (seconds). None = use PRIMARY_TIMEOUT.
    """
    last_model.set("")
    effective_timeout = timeout if timeout is not None else PRIMARY_TIMEOUT

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    providers = [
        (settings.deepseek_base_url, settings.deepseek_api_key, settings.deepseek_model, effective_timeout),
        (settings.qwen_base_url, settings.qwen_api_key, settings.qwen_model, 10.0),
    ]
    for url, key, model, budget in providers[int(use_fallback):]:
        if not key:
            continue
        try:
            # HTTP timeouts alone do not bound a response that keeps trickling in.
            async with asyncio.timeout(budget + 3):
                result = await _call_openai_compatible(messages, url, key, model, timeout=budget)
            last_model.set(model)
            return result
        except Exception as exc:
            logger.warning("LLM unavailable (%s, %s)", model, type(exc).__name__)

    # The caller owns the fallback. Never treat a prompt echo as a model result.
    raise RuntimeError("LLM unavailable")


def has_real_llm() -> bool:
    """Check if any real LLM API key is configured."""
    return bool(settings.deepseek_api_key or settings.qwen_api_key)
