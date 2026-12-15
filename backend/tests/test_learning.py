"""Offline end-to-end tests for accounts, ownership, archive and the review queue."""
from datetime import datetime
import time

import pytest
from fastapi.testclient import TestClient

from app.api import interview, learning
from app.core.config import settings
from app.main import app
from app.models.interview import AnswerRecord, CompetencyDimension, InterviewContext, PhaseEnum, ScoreCard
from app.services.learning import LearningStore, learning_store
from app.services.session_store import SessionStore

BASE = "/api/learning"
INTERVIEW = "/api/interview"
USER = {"username": "Tester_1", "password": "local-test-Password"}
HEADERS = {"X-Interview-Client": "web"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    for key in ("deepseek_api_key", "qwen_api_key", "volcano_stt_token", "volcano_tts_token"):
        monkeypatch.setattr(settings, key, "")
    sessions = SessionStore()
    monkeypatch.setattr(interview, "sessions", sessions)
    monkeypatch.setattr(settings, "learning_db_path", str(tmp_path / "learning.db"))
    monkeypatch.setattr(learning, "_attempts", {})
    learning_store.cache_clear()
    with TestClient(app, headers=HEADERS) as agent:
        yield agent
    sessions.db.close()
    learning_store().db.close()
    learning_store.cache_clear()


def register(client, username=USER["username"]):
    res = client.post(BASE+"/register", json={**USER, "username": username})
    assert res.status_code == 201
    assert "HttpOnly" in res.headers["set-cookie"] and "SameSite=strict" in res.headers["set-cookie"]
    return res.json()["id"]


def complete(client, key="web:159"):
    opt = ({"data": {"focus_question_id": key}} if key else
           {"files": {"resume": ("cv.txt", b"Python private_resume_marker " * 10)},
            "data": {"position": "后端工程师", "job_description": "private_jd_marker"}})
    created = client.post(INTERVIEW+"/create", **opt).raise_for_status().json()
    path = INTERVIEW+"/"+created["session_id"]
    client.post(path+"/start").raise_for_status()
    client.post(path+"/send", json={"content": "本地测试回答"}).raise_for_status()
    return path, client.post(path+"/finish").raise_for_status().json()


def test_account_cookie_validation_and_logout(client):
    assert client.get(BASE+"/me").json() is None
    assert client.get(BASE+"/overview").status_code == 401
    assert client.post(BASE+"/login", headers={"x-interview-client": ""}, json=USER).status_code == 403
    assert client.post(BASE+"/register", json={**USER, "password": "tiny"}).status_code == 400
    uid = register(client)
    assert client.post(BASE+"/register", json={**USER, "username": "TESTER_1"}).status_code == 409
    profile = client.patch(BASE+"/me", json={"display_name": " 小林 ", "target_role": "前端工程师"}).json()
    assert profile == dict(id=uid, username="tester_1", display_name="小林", target_role="前端工程师")
    assert client.patch(BASE+"/me", json={"display_name": " "}).status_code == 400
    cookie = client.cookies[learning.COOKIE]
    assert learning_store().identify(cookie) == uid
    assert client.post(BASE+"/logout").is_success
    assert not learning_store().identify(cookie)
    assert client.post(BASE+"/login", json={**USER, "password": "not-a-password"}).status_code == 401
    assert client.post(BASE+"/login", json=USER).json() == profile
    assert client.cookies[learning.COOKIE] != cookie
    assert client.get(BASE+"/me").headers["cache-control"] == "private, no-store"
    with learning_store().db as db:
        db.execute("UPDATE logins SET expires=?", (time.time()-1,))
    assert client.get(BASE+"/overview").status_code == 401


def test_guest_stays_temporary_and_cross_account_access_denied(client):
    guest, result = complete(client)
    assert not result["account_practice"]
    uid = register(client)
    client.post(guest+"/finish").raise_for_status()
    assert not client.get(BASE+"/overview").json()["history"]
    path, result = complete(client)
    assert result["archive_status"] == "saved" and "learner_id" not in result
    sid = result["session_id"]
    qid = result["answer_records"][0]["question_id"]
    register(client, "second")
    assert client.get(path).status_code == 401
    assert client.post(path+"/finish").status_code == 401
    assert client.get(BASE+"/overview").json() == {"history": [], "mistakes": []}
    assert client.get(BASE+"/overview", headers={"X-Learner-Id": uid}).status_code == 401
    assert client.post(INTERVIEW+"/create", headers={"X-Learner-Id": uid},
                       data={"focus_question_id": "web:159"}).status_code == 401
    other = BASE+"/reports/"+sid
    assert client.get(other).status_code == 404
    assert client.delete(other).status_code == 404
    assert client.put(other+"/answers/"+qid, json={"state": "pending"}).status_code == 404


def test_history_after_expiry_notebook_custom_replay_and_delete(client):
    uid = register(client)
    path, result = complete(client, "")
    ref = BASE+"/reports/"+result["session_id"]
    record = result["answer_records"][0]
    edit = ref+"/answers/"+record["question_id"]
    report = client.get(ref).raise_for_status()
    assert all(key not in report.text for key in ("private_resume_marker", "private_jd_marker", "transcript", "audio_base64"))
    assert client.get(BASE+"/overview").json()["mistakes"] == []
    assert client.put(edit, json={"state": "pending"}).is_success
    row = client.get(BASE+"/overview").json()["mistakes"][0]
    assert row["reason"] == "manual" and row["practice_id"].startswith("retry:")
    assert client.put(edit, json={"state": "mastered"}).is_success
    client.post(path+"/finish").raise_for_status()
    with interview.sessions.db as db:
        db.execute("DELETE FROM sessions")
    assert client.get(path).status_code == 404
    archive = LearningStore(settings.learning_db_path)
    snapshot = archive.overview(uid)
    archive.db.close()
    assert len(snapshot["history"]) == 1 and snapshot["mistakes"][0]["state"] == "mastered"
    assert snapshot["history"][0]["is_estimate"] and "candidate_answer" not in str(snapshot)
    _, repeat = complete(client, row["practice_id"])
    new = repeat["answer_records"][0]
    assert new["question_text"] == record["question_text"] and not new["review"]["specific"]
    assert new["previous"]["answer"] == record["candidate_answer"]
    assert new["previous"]["score"] is None
    assert "previous" not in client.get(ref).json()["answer_records"][0]
    assert repeat["session_id"] != result["session_id"]
    assert client.delete(ref).is_success and client.get(ref).status_code == 404
    assert client.get(BASE+"/overview").json()["mistakes"] == []
    assert "previous" not in client.get(BASE+"/reports/"+repeat["session_id"]).json()["answer_records"][0]
    _, again = complete(client, row["practice_id"])
    assert again["answer_records"][0]["question_text"] == record["question_text"]
    register(client, "another_user")
    res = client.post(INTERVIEW+"/create", data={"focus_question_id": row["practice_id"]})
    assert res.status_code == 404


def test_deleted_report_not_revived_by_finish(client):
    register(client)
    path, result = complete(client)
    client.delete(BASE+"/reports/"+result["session_id"]).raise_for_status()
    assert client.post(path+"/finish").json()["archive_status"] == "removed"
    assert not client.get(BASE+"/overview").json()["history"]


@pytest.mark.parametrize("estimate,score,added", [(False, 2, True), (False, 3, False), (True, 1, False), (False, None, False)])
def test_auto_rules_dedup_and_mastery(client, estimate, score, added):
    uid = register(client)
    record = AnswerRecord(question_id="turn", question_text="题目", phase=PhaseEnum.TECH_FOUNDATION,
                          bank_id="web:159", is_estimate=estimate, draft_score=score, answer_summary="回答",
                          notes="", dimension=CompetencyDimension.TECH_DEPTH)
    ctx = InterviewContext(learner_id=uid, completed_at=datetime.now(), answer_records=[record],
                           scorecard=ScoreCard(role="前端工程师", overall_score=None))
    store = learning_store()
    assert store.archive(ctx) == "saved"
    assert bool(store.overview(uid)["mistakes"]) == added
    if added:
        store.mark(uid, ctx.session_id, "turn", "mastered")
        store.archive(ctx)
        assert store.overview(uid)["mistakes"][0]["state"] == "mastered"
        ctx.session_id = "different"
        store.archive(ctx)
        rows = store.overview(uid)["mistakes"]
        assert len(rows) == 1 and rows[0]["state"] == "pending"
        store.mark(uid, ctx.session_id, "turn", "remove")
        assert not store.overview(uid)["mistakes"]


def test_malformed_credentials_not_echoed(client):
    response = client.post(BASE+"/register", json={"password": USER["password"]})
    assert response.status_code == 422
    assert USER["password"] not in response.text


def test_archive_rollback_and_recovery(client):
    register(client)
    db = learning_store().db
    with db:
        db.execute("""CREATE TEMP TRIGGER storage_issue AFTER INSERT ON reports BEGIN
                     SELECT RAISE(ABORT, 'test archive unavailable'); END""")
    path, result = complete(client)
    assert result["archive_status"] == "pending"
    assert result["scorecard"] and result["answer_records"][0]["candidate_answer"] == "本地测试回答"
    assert not client.get(BASE+"/overview").json()["history"]
    with db:
        db.execute("DROP TRIGGER storage_issue")
    retry = client.post(path+"/finish").raise_for_status().json()
    assert retry["archive_status"] == "saved" and result["scorecard"] == retry["scorecard"]
    assert retry["revision"] == result["revision"]
    assert len(client.get(BASE+"/overview").json()["history"]) == 1


def test_compare_verified_evidence_and_rules(client):
    uid = register(client)
    _, initial = complete(client)
    sid = initial["session_id"]
    ctx = interview.sessions.load(sid, client.cookies["interview_owner"])
    ctx.session_id = "first-model"
    ctx.completed_at = datetime.now()
    answer = ctx.answer_records[0]
    answer.candidate_answer = "先举例"
    answer.is_estimate = False
    answer.model = "test-model"
    answer.draft_score = 3
    store = learning_store()
    store.archive(ctx)
    ctx.session_id = "second-model"
    ctx.completed_at = datetime.fromtimestamp(ctx.completed_at.timestamp()+1)
    answer.candidate_answer = "先举例，再验证"
    answer.evidence = ["先举例", "再验证", "未提及"]
    answer.draft_score = 4
    store.archive(ctx)
    previous = store.report(uid,ctx.session_id)["answer_records"][0]["previous"]
    assert previous["score"] == 3 and previous["new_evidence"] == ["再验证"]
    ctx.session_id = "new-rules"
    ctx.completed_at = datetime.fromtimestamp(ctx.completed_at.timestamp()+1)
    ctx.scorecard.rules_version = "new-version"
    store.archive(ctx)
    assert store.report(uid,ctx.session_id)["answer_records"][0]["previous"]["score"] is None

def test_recent_bank_history_is_private_and_skips_focused_practice(client):
    uid = register(client)
    key = "m12:da-mix:1"
    complete(client, key)
    assert learning_store().recent_bank_ids(uid) == [key]
    assert learning_store().recent_bank_ids("other") == []
    for focused in (True, False):
        options = ({"data": {"focus_question_id": key}} if focused else
                   {"files": {"resume": ("cv.txt", "数据分析师 统计分析 SQL ".encode() * 12)},
                    "data": {"position": "数据分析师"}})
        state = client.post(INTERVIEW + "/create", **options).raise_for_status().json()
        assert "recent_bank_ids" not in state
        ctx = interview.sessions.load(state["session_id"], client.cookies.get("interview_owner",
            path=INTERVIEW + "/" + state["session_id"]))
        assert ctx.recent_bank_ids == ([] if focused else [key])
