"""Exercise the paid pilot with a mock transport only."""
import asyncio
import json

import httpx
import pytest

from app.core.config import settings
from app.services import llm_service
from scripts import m11_deepseek as pilot


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr(settings, "qwen_api_key", "unused-test-fallback")
    monkeypatch.setattr(settings, "deepseek_api_key", "test-model-key")
    monkeypatch.setattr(settings, "deepseek_base_url", "https://api.deepseek.com")
    monkeypatch.setattr(settings, "m11_followups", True)
    calls = []

    def install(status=200, quote="闭包就是函数还可以访问定义时的外层变量。"):
        def respond(request):
            assert request.url.host == "api.deepseek.com"
            calls.append(json.loads(request.content))
            if status != 200:
                return httpx.Response(status, json={"error": "synthetic provider failure"})
            content = json.dumps(dict(correctness=2, depth=1, reasoning=1, communication=2,
                                      practicality=1, strong_evidence=[quote],
                                      recommended_action="DEEPEN", recommended_probe="举例"))
            if len(calls) == 2:
                content = "可以举一个实际例子吗？"
            return httpx.Response(200, json={
                "model": "local-mock", "choices": [{"message": {"content": content}}],
                "usage": {"total_tokens": 20, "prompt_tokens": 15, "completion_tokens": 5},
            })
        monkeypatch.setattr(llm_service, "_new_client",
                            lambda: httpx.AsyncClient(transport=httpx.MockTransport(respond)))
        return calls

    return install


def test_pilot_meter_and_no_secrets(provider, tmp_path):
    calls = provider()
    output = tmp_path / "pilot.json"
    asyncio.run(pilot.run(1, output))
    raw = output.read_text(encoding="utf-8")
    report = json.loads(raw)
    assert len(calls) == report["summary"]["calls"] == 2
    assert report["summary"]["usage"]["total_tokens"] == 40
    assert report["summary"]["matched_formal"] == 1
    assert "test-model-key" not in raw and "unused-test-fallback" not in raw
    expected = pilot.samples()[0][0]["expected"]
    for call in calls:
        messages = "\n".join(m["content"] for m in call["messages"])
        assert '"expected":' not in messages
        assert expected["reason"] not in messages and expected["assertion"] not in messages
    assert settings.qwen_api_key == "unused-test-fallback"
    with pytest.raises(SystemExit):
        asyncio.run(pilot.run(1, output))
    assert len(calls) == 2


@pytest.mark.parametrize("status,limit", [(401, 12), (402, 12), (429, 12), (200, 1)])
def test_no_fallback_or_false_formal_score(provider, tmp_path, status, limit):
    calls = provider(status=status, quote="并未实际提交的原话")
    output = tmp_path / "pilot.json"
    with pytest.raises(SystemExit):
        asyncio.run(pilot.run(limit, output))
    report = json.loads(output.read_text(encoding="utf-8"))
    assert len(calls) == 1
    assert report["summary"]["formal"] == 0
    assert report["rows"][0]["score"] is None
    assert report["rows"][0]["calls"][0]["status"] == status
    assert settings.qwen_api_key == "unused-test-fallback"


def test_disallow_non_official_host(provider, monkeypatch, tmp_path):
    calls = provider()
    monkeypatch.setattr(settings, "deepseek_base_url", "https://example.invalid")
    with pytest.raises(SystemExit):
        asyncio.run(pilot.run(1, tmp_path / "pilot.json"))
    assert not calls
