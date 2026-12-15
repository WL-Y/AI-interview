"""Volcengine V3 bidirectional ASR, one complete PCM utterance per call."""
import asyncio
import gzip
import json
import struct
from uuid import uuid4

from websockets.asyncio.client import connect

from app.core.config import settings

WS_URL = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel"


def _packet(payload: bytes, *, config: bool = False, last: bool = False) -> bytes:
    # Four-byte header, no sequence field, big-endian payload length.
    msg_type = 0x10 if config else 0x20
    header = bytes([0x11, msg_type | (2 if last else 0), 0x10 if config else 0, 0])
    return header + struct.pack(">I", len(payload)) + payload


def _parse_response(frame: bytes) -> tuple[str, bool]:
    if not isinstance(frame, bytes) or len(frame) < 8 or frame[1] >> 4 != 9:
        raise ValueError("ASR response error")
    flags = frame[1] & 15
    offset = (frame[0] & 15) * 4 + (4 if flags & 1 else 0)
    length = int.from_bytes(frame[offset:offset + 4], "big")
    payload = frame[offset + 4:]
    if len(payload) != length:
        raise ValueError("Incomplete ASR response")
    if frame[2] & 15 == 1:
        payload = gzip.decompress(payload)
    return json.loads(payload).get("result", {}).get("text", ""), bool(flags & 2)


class VolcanoSTT:
    def __init__(self, app_id: str | None = None, access_key: str | None = None,
                 resource_id: str = "volc.seedasr.sauc.duration"):
        self.app_id = app_id or settings.volcano_stt_app_id
        self.access_key = access_key or settings.volcano_stt_token
        self.resource_id = resource_id

    async def transcribe(self, audio_data: bytes, sample_rate: int = 16000) -> str:
        if not audio_data:
            return ""
        headers = {"X-Api-Resource-Id": self.resource_id, "X-Api-Connect-Id": str(uuid4()),
                   "X-Api-Request-Id": str(uuid4())}
        if self.app_id:
            headers.update({"X-Api-App-Key": self.app_id, "X-Api-Access-Key": self.access_key})
        else:
            headers["X-Api-Key"] = self.access_key
        config = {
            "user": {"uid": "interview"},
            "audio": {"format": "pcm", "codec": "raw", "rate": sample_rate, "bits": 16, "channel": 1},
            "request": {"model_name": "bigmodel", "enable_itn": True, "enable_punc": True},
        }
        async with asyncio.timeout(30), connect(WS_URL, additional_headers=headers, close_timeout=2) as ws:
            await ws.send(_packet(json.dumps(config).encode(), config=True))
            size = sample_rate // 5  # 100 ms of 16-bit mono PCM

            async def send_audio():
                for offset in range(0, len(audio_data), size):
                    chunk = audio_data[offset:offset + size]
                    await ws.send(_packet(chunk, last=offset + size >= len(audio_data)))

            # Consume intermediate frames while sending, so receive buffers cannot stall long recordings.
            async with asyncio.TaskGroup() as group:
                sender = group.create_task(send_audio())
                result = ""
                async for frame in ws:
                    text, final = _parse_response(frame)
                    result = text or result
                    if final:
                        sender.cancel()
                        return result
                raise ValueError("ASR closed before final transcript")
