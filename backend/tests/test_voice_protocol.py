"""Exercise the wire format without credentials, audio hardware or a cloud request."""
import asyncio
import gzip
import json
import struct

import httpx
import pytest

from app.core.config import settings
from app.services.voice.volcano_stt import _packet, _parse_response
from app.services.voice.volcano_tts import VolcanoTTS


def test_asr_packet_and_response():
    assert _packet(b"{}", config=True) == bytes.fromhex("11 10 10 00 00000002") + b"{}"
    assert _packet(b"ab", last=True) == bytes.fromhex("11 22 00 00 00000002") + b"ab"
    data = gzip.compress(json.dumps({"result": {"text": "语音测试"}}).encode())
    frame = bytes.fromhex("11 93 11 00") + struct.pack(">iI", -1, len(data)) + data
    assert _parse_response(frame) == ("语音测试", True)
    with pytest.raises(ValueError):
        _parse_response(frame[:-1])


def test_synthesis_collects_streamed_pcm(monkeypatch):
    monkeypatch.setattr(settings, "volcano_tts_app_id", "")

    def handle(request):
        assert request.headers["X-Api-Key"] == "offline"
        assert json.loads(request.content)["req_params"]["audio_params"]["sample_rate"] == 24000
        return httpx.Response(200, text='{"code":0,"data":"YWI="}\n{"code":0,"data":"Y2Q="}\n{"code":20000000}')

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handle), **kw))
    assert asyncio.run(VolcanoTTS(api_key="offline").synthesise("面试")) == b"abcd"


def test_streaming_recognition_consumes_partial_frames_during_upload(monkeypatch):
    from app.services.voice import volcano_stt

    class Socket:
        count = 0

        async def __aenter__(self):
            self.reading = asyncio.Event()
            self.done = asyncio.Event()
            return self

        async def __aexit__(self, *args):
            pass

        async def send(self, packet):
            self.count += 1
            if self.count == 2:
                await asyncio.wait_for(self.reading.wait(), 1)
            if packet[1] == 0x22:
                self.done.set()

        async def __aiter__(self):
            self.reading.set()
            await self.done.wait()
            payload = b'{"result":{"text":"done"}}'
            yield bytes.fromhex("11 92 10 00") + struct.pack(">I", len(payload)) + payload

    socket = Socket()
    monkeypatch.setattr(volcano_stt, "connect", lambda *args, **kwargs: socket)
    assert asyncio.run(volcano_stt.VolcanoSTT().transcribe(bytes(6400))) == "done"
    assert socket.count == 3
