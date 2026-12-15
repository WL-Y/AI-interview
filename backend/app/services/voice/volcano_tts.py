"""Volcengine V3 HTTP streaming synthesis. Return 24 kHz mono PCM."""
import base64
import json
from uuid import uuid4

import httpx

from app.core.config import settings

URL = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"


class VolcanoTTS:
    def __init__(self, api_key: str | None = None, resource_id: str = "seed-tts-2.0",
                 speaker: str = "zh_female_vv_uranus_bigtts"):
        self.api_key = api_key or settings.volcano_tts_token
        self.speaker = speaker
        self.resource_id = resource_id

    async def synthesise(self, text: str) -> bytes:
        if not text.strip():
            return b""
        headers = {"X-Api-Resource-Id": self.resource_id, "X-Api-Request-Id": str(uuid4())}
        if settings.volcano_tts_app_id:
            headers.update({"X-Api-App-Id": settings.volcano_tts_app_id, "X-Api-Access-Key": self.api_key})
        else:
            headers["X-Api-Key"] = self.api_key
        request = {
            "user": {"uid": "interview"},
            "req_params": {"text": text, "speaker": self.speaker,
                           "audio_params": {"format": "pcm", "sample_rate": 24000}},
        }
        pcm = bytearray()
        async with httpx.AsyncClient(timeout=8) as client:
            async with client.stream("POST", URL, headers=headers, json=request) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    item = json.loads(line)
                    if item["code"] == 20000000:
                        return bytes(pcm)
                    if item["code"] != 0:
                        raise ValueError("TTS request failed")
                    if item.get("data"):
                        pcm.extend(base64.b64decode(item["data"], validate=True))
        raise ValueError("TTS closed before final frame")
