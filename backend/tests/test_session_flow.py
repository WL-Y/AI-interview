"""Offline contract tests against the application, including both voice transports."""
import asyncio
import json
from datetime import datetime, timedelta
import time
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from httpx2 import ASGITransport, AsyncClient

from app.api import interview
from app.core.config import settings
from app.main import app
from app.services.session_store import SessionStore, TTL_SECONDS
from app.services.voice.mock import MockTTS


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for field in ("deepseek_api_key", "qwen_api_key", "volcano_stt_token", "volcano_tts_token"):
        monkeypatch.setattr(settings, field, "")
    store = SessionStore()
    monkeypatch.setattr(interview, "sessions", store)
    yield
    store.db.close()


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


def start(client):
    response = client.post("/api/interview/create", data={"duration_minutes": 15, "position": "前端开发工程师"},
                           files={"resume": ("cv.txt", b"JavaScript React " * 12)})
    path = "/api/interview/" + response.raise_for_status().json()["session_id"]
    state = client.post(path + "/start").raise_for_status().json()
    return path, state


def answer(state, number=1):
    return {"question_id": state["current_question_id"], "submission_id": str(number),
            "content": "我使用 React 虚拟列表减少了重复渲染，通过对比记录验证了效果。"}


def test_mixed_modes_and_idempotent_submit(client, monkeypatch):
    path, first = start(client)
    text = client.post(path + "/send", json=answer(first)).raise_for_status().json()
    assert text["answered_questions"] == 1
    assert not {"last_evaluation", "candidate_profile", "submissions", "adaptive_state"} & text.keys()
    assert client.post(path + "/voice/send", json=answer(first)).json()["answered_questions"] == 1
    assert client.post(path + "/send", json=answer(first, 2)).status_code == 409
    assert client.post(path + "/send", json=answer(text, 1)).status_code == 409
    monkeypatch.setattr(MockTTS, "synthesise", AsyncMock(side_effect=TimeoutError))
    voice = client.post(path + "/voice/send", json=answer(text, 2)).raise_for_status().json()
    assert voice["audio_base64"] == "" and voice["text"]
    assert voice["current_phase"] == "project_deep_dive"
    assert voice["transcript"][3]["phase"] == "introduction"
    assert voice["answered_questions"] == 2
    assert voice["answer_records"][-1]["question_id"] == text["current_question_id"]
    assert client.post(path + "/voice/start").json()["transcript"] == voice["transcript"]
    assert client.post(path + "/pause").status_code == 200
    for endpoint in ("/send", "/voice/send", "/voice/start"):
        assert client.post(path + endpoint, json=answer(voice, 3)).status_code == 409
    assert client.post(path + "/resume").json()["answered_questions"] == 2


def test_finish_and_natural_end(client):
    path, state = start(client)
    assert client.post(path + "/finish").status_code == 409
    for turn in range(1, 25):
        state = client.post(path + "/voice/send", json=answer(state, turn)).raise_for_status().json()
        if state["is_done"]:
            break
    assert state["is_done"] and state["status"] == "post"
    assert len(set(row["question_id"] for row in state["answer_records"])) == turn
    done = client.post(path + "/finish").raise_for_status().json()
    assert done["scorecard"]
    assert client.post(path + "/finish").json() == done
    assert client.post(path + "/voice/send", json=answer(state, 100)).status_code == 409
    assert client.get(path).json()["answered_questions"] == turn


def test_session_ownership_and_expiry(client, monkeypatch):
    path, _ = start(client)
    other = TestClient(app)
    for endpoint in ("", "/progress", "/skills"):
        assert other.get(path + endpoint).status_code == 404
    with other.websocket_connect(path + "/voice/ws") as ws:
        assert ws.receive_json()["type"] == "error"
    later = time.time() + TTL_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: later)
    assert client.get(path).status_code == 404
    interview.sessions.cleanup()
    assert interview.sessions.db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0


def test_clock_excludes_preparation_and_pause(client, monkeypatch):
    from app.agent.live import agent

    now = datetime.now() + timedelta(seconds=400)
    class Clock:
        @classmethod
        def now(cls):
            return now

    monkeypatch.setattr(agent, "datetime", Clock)
    path, first = start(client)
    now += timedelta(seconds=14)
    assert client.post(path + "/pause").json()["elapsed_seconds"] == 14
    now += timedelta(seconds=110)
    client.post(path + "/resume").raise_for_status()
    now += timedelta(seconds=2)
    state = client.post(path + "/send", json=answer(first)).json()
    assert state["elapsed_seconds"] == 16 and state["current_phase"] == "introduction"
    now += timedelta(seconds=900)
    assert client.get(path + "/progress").json()["remaining_seconds"] == 0
    assert client.get(path).json()["status"] == "post"
    assert client.post(path + "/send", json=answer(state, 2)).status_code == 409


def test_disk_reload_and_conflict(client, monkeypatch, tmp_path):
    db = str(tmp_path / "interview.sqlite")
    store = SessionStore(db)
    monkeypatch.setattr(interview, "sessions", store)
    path, state = start(client)
    snapshot = store.load(state["session_id"], client.cookies["interview_owner"])
    client.post(path + "/send", json=answer(state)).raise_for_status()
    assert not store.save(snapshot)
    store.db.close()
    reopened = SessionStore(db)
    monkeypatch.setattr(interview, "sessions", reopened)
    assert client.get(path).json()["answered_questions"] == 1
    reopened.db.close()


def test_ws_reconnect_and_switch(client):
    path, state = start(client)
    for _ in range(2):
        with client.websocket_connect(path + "/voice/ws") as ws:
            assert ws.receive_json()["current_question_id"] == state["current_question_id"]
            ws.send_bytes(b"")
            assert ws.receive_json()["type"] == "error"
    with client.websocket_connect(path + "/voice/ws") as ws:
        assert len(ws.receive_json()["transcript"]) == 1
        ws.send_json(answer(state))
        reply = ws.receive_json()
        assert reply["answered_questions"] == 1
    assert client.post(path + "/send", json=answer(reply, 2)).json()["current_phase"] == "project_deep_dive"


def test_concurrent_retries_are_evaluated_once(client, monkeypatch):
    path, state = start(client)
    original = interview._live_agent._evaluator.evaluate

    async def delayed(*args, **kwargs):
        await asyncio.sleep(0.02)
        return await original(*args, **kwargs)

    evaluate = AsyncMock(side_effect=delayed)
    monkeypatch.setattr(interview._live_agent._evaluator, "evaluate", evaluate)

    async def send_both():
        async with AsyncClient(transport=ASGITransport(app=app),
                               base_url="http://testserver", cookies=client.cookies) as sender:
            return await asyncio.gather(*(sender.post(path + "/send", json=answer(state)) for _ in range(2)))

    a, b = asyncio.run(send_both())
    assert a.status_code == b.status_code == 200
    assert a.json()["answered_questions"] == b.json()["answered_questions"] == 1
    assert evaluate.await_count == 1


def test_revision_delta_contains_the_full_transition_and_handles_retries(client):
    path, first = start(client)
    payload = {**answer(first), "revision": first["revision"]}
    current = client.post(path + "/send", json=payload).raise_for_status().json()
    assert current["delta"] and len(current["transcript"]) == 2
    assert client.post(path + "/send", json=payload).json()["transcript"] == current["transcript"]
    second = {**answer(current, 2), "revision": first["revision"]}
    assert client.post(path + "/send", json=second).status_code == 409
    second["revision"] = current["revision"]
    delta = client.post(path + "/voice/send", json=second).raise_for_status().json()
    assert delta["delta"] and len(delta["transcript"]) == 3
    full = client.get(path)
    assert "no-store" in full.headers["cache-control"]
    assert full.json()["transcript"] == first["transcript"] + current["transcript"] + delta["transcript"]
    assert not client.post(path + "/send", json=payload).json()["delta"]


@pytest.mark.parametrize("invalid", ["missing", "duplicate", "range", "timeout", "valid"])
@pytest.mark.parametrize("review", ["review-v3", "review-v3.2"])
def test_report_validates_model_output(client, monkeypatch, invalid, review):
    from app.core.config import settings
    from app.agent.post import agent
    from app.models.interview import CompetencyDimension

    monkeypatch.setattr(settings, "m11_final_review", review)
    path, state = start(client)
    saved = client.post(path + "/send", json=answer(state)).raise_for_status().json()
    scores = [{"dimension": CompetencyDimension.COMMUNICATION.value, "score": 4,
               "comment": "举例说明了具体改动。", "quote": "虚拟列表",
               "question_id": saved["answer_records"][0]["question_id"]}]
    if review == "review-v3.2":
        scores[0].pop("quote")
        scores[0].pop("question_id")
        scores[0]["evidence_id"] = "E1"
    if invalid == "missing":
        scores.pop()
    if invalid == "duplicate":
        scores.append(scores[0].copy())
    if invalid == "range":
        scores[0]["score"] = 7
    mock = AsyncMock(return_value=json.dumps({"dimension_scores": scores, "overall_score": 1}),
                     side_effect=TimeoutError if invalid == "timeout" else None)
    monkeypatch.setattr(agent, "has_real_llm", lambda: True)
    monkeypatch.setattr(agent, "llm_invoke", mock)
    card = client.post(path + "/finish").raise_for_status().json()["scorecard"]
    assert card["is_estimate"] == (invalid != "valid")
    if invalid == "valid":
        assert card["overall_score"] == 4
    else:
        assert [row["dimension"] for row in card["dimension_scores"]] == ["communication"]


def test_deadline_read_cannot_overwrite_inflight_answer(client, monkeypatch):
    from app.agent.live import agent

    path, state = start(client)
    clock = datetime.now()
    entered, release = asyncio.Event(), asyncio.Event()
    original = interview._live_agent._evaluator.evaluate

    class Clock:
        @classmethod
        def now(cls):
            return clock

    async def delayed(**kwargs):
        entered.set()
        await release.wait()
        return await original(**kwargs)

    monkeypatch.setattr(agent, "datetime", Clock)
    monkeypatch.setattr(interview._live_agent._evaluator, "evaluate", delayed)

    async def run_race():
        nonlocal clock
        async with AsyncClient(transport=ASGITransport(app=app),
                               base_url="http://testserver", cookies=client.cookies) as http:
            pending = asyncio.create_task(http.post(path + "/send", json=answer(state)))
            await asyncio.wait_for(entered.wait(), 2)
            clock += timedelta(seconds=901)
            assert (await http.get(path + "/progress")).json()["remaining_seconds"] == 0
            release.set()
            return (await pending).raise_for_status().json()

    accepted = asyncio.run(run_race())
    assert accepted["status"] == "post" and accepted["answered_questions"] == 1
    assert client.get(path).json()["answer_records"][0]["candidate_answer"] == answer(state)["content"]


def test_resumes_reject_empty_files_and_track_quality(client):
    for data in (b" \n\t ", b"abc\x00def"):
        response = client.post("/api/interview/create", files={"resume": ("cv.txt", data)})
        assert response.status_code == 400
    result = client.post("/api/interview/create", files={"resume": ("cv.txt", b"A" * 12001)})
    assert result.json()["resume_warnings"] and "resume_summary" not in result.json()
