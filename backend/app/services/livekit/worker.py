"""Voice adapters only. All interview state changes go through the same API."""
import asyncio
import base64
import logging

from app.services.voice.audio_utils import pcm_to_wav
from app.services.voice.factory import create_stt, create_tts

logger = logging.getLogger(__name__)


async def synthesise_reply(text: str) -> str:
    """A failed audio rendition must not fail an already committed answer."""
    try:
        pcm = await asyncio.wait_for(create_tts().synthesise(text), timeout=8)
        return base64.b64encode(pcm_to_wav(pcm)).decode() if pcm else ""
    except Exception as exc:
        logger.warning("TTS unavailable (%s), using text", type(exc).__name__)
        return ""


async def transcribe_answer(pcm: bytes) -> str:
    if not pcm or len(pcm) % 2 or len(pcm) > 16000 * 2 * 180:
        raise ValueError("Invalid audio")
    try:
        text = await asyncio.wait_for(create_stt().transcribe(pcm, 16000), timeout=30)
    except Exception as exc:
        raise ValueError("Transcription failed") from exc
    if not text or text == "[mock-transcription]":
        raise ValueError("No transcript")
    return text
