"""Offline training plan, review timing, per-account boundaries and original scenarios."""
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.agent.scoring import guide_for
from app.api import interview, learning
from app.core.config import settings
from app.main import app
from app.models.interview import InterviewContext
from app.services.learning import learning_store
from app.services.question_bank import catalogue
from app.services.session_store import SessionStore
from app.services.training import build_plan, due_date, LOCAL, topics, practice_item

BASE = "/api/interview/"
LEARN = "/api/learning/"
DAY = date(2026, 12, 13)
KEY = next(key for key, item in catalogue().items() if "JavaScript 闭包" in item.text)
ROLE = catalogue()[KEY].role
ALT = "variant:closure"


def attempt(offset=0, key=KEY, score=1, estimate=False):
    ts = datetime(2026,12,13,10,tzinfo=LOCAL) + timedelta(days=offset)
    return dict(practice_id=key, completed=ts.timestamp(), role=ROLE, estimate=estimate, score=score)


def note(offset=0, key=KEY):
    when = datetime.fromtimestamp(attempt(offset)["completed"], LOCAL)
    return dict(practice_id=key, state="pending", session_id="session", question_id="question",
                completed_at=when.isoformat(), title="原题", role=ROLE)


def plan(events, notes):
    return build_plan("learner", ROLE, events, notes, DAY)


def test_every_banked_question_has_a_unique_topic_and_exact_scenario_guide():
    scenarios = {s.item.id for s in topics().values()}
    assert len(scenarios) == 276 and set(topics()) == set(catalogue()) | scenarios
    assert len({topics()[k].item.text for k in scenarios}) == 276
    for key, item in catalogue().items():
        scenario = topics()[key]
        assert scenario.item.role == item.role and item.text != scenario.item.text
        assert len(scenario.points) == len(set(scenario.points)) == 2 and all(scenario.points)
        ctx = InterviewContext(current_bank_id=scenario.item.id, current_phase=scenario.item.phase)
        assert guide_for(ctx, scenario.item.text).points == list(scenario.points)
        assert not guide_for(ctx, item.text).specific
    assert topics()[KEY].item.id == ALT


def test_review_calendar_and_day_boundary():
    days = set()
    for i,interval in enumerate([1,3,7,14,30,30]):
        days.add(DAY+timedelta(days=i))
        assert due_date(days)==max(days)+timedelta(days=interval)
    almost = attempt()
    almost["completed"] = datetime(2026,12,12,23,59,tzinfo=LOCAL).timestamp()
    assert plan([almost],[])["completed"] == 0
    almost["completed"] += 60
    assert plan([almost],[])["completed"] == 1


def test_low_score_due_first_and_same_day_repetitions():
    pending = note(-2)
    snapshot = plan([attempt(-2)], [pending])
    assert snapshot["reviews"][0]["days_left"] == -1
    assert [t["kind"] for t in snapshot["tasks"]] == ["review","variant","new"]
    assert snapshot["areas"][0]["low"] == 1
    assert snapshot == plan([attempt(-2)], [pending])
    practiced = plan([attempt(-2), attempt(score=4), attempt(estimate=True)], [pending])
    assert practiced["reviews"][0]["days_left"] == 3
    assert practiced["areas"][0]["low"] == 0
    assert practiced["completed"] == 1 and len(practiced["tasks"]) == 2
    assert practiced["tasks"][0]["practice_id"] == ALT
    assert plan([attempt(-2),attempt()], [note()])["reviews"][0]["days_left"] == 1


def test_manual_versus_estimate_mastery_and_no_forced_assignment():
    assert not plan([attempt(estimate=True)],[])["areas"]
    pending = note()
    marked = plan([attempt(estimate=True)], [pending])
    assert marked["areas"][0]["low"] == 0 and marked["tasks"][0]["kind"]=="variant"
    practiced = plan([attempt(estimate=True),attempt(key=ALT)], [pending])
    assert all(t["practice_id"] not in (KEY,ALT) for t in practiced["tasks"])
    pending["state"]="mastered"
    assert not plan([attempt()],[pending])["reviews"]
    assert plan([attempt(key=k) for k in list(catalogue())[:3]],[])["tasks"] == []
    assert build_plan("u","",[],[],DAY)["tasks"] == []
    assert len({t["topic"] for t in plan([],[])["tasks"]}) == 3


@pytest.fixture
def client(monkeypatch):
    for key in ("deepseek_api_key","qwen_api_key","volcano_stt_token","volcano_tts_token"):
        monkeypatch.setattr(settings, key, "")
    sessions=SessionStore()
    monkeypatch.setattr(interview,"sessions",sessions)
    monkeypatch.setattr(learning,"_attempts",{})
    monkeypatch.setattr(settings,"learning_db_path",":memory:")
    learning_store.cache_clear()
    with TestClient(app,headers={"X-Interview-Client":"web"}) as c:
        yield c
    sessions.db.close()
    learning_store().db.close()
    learning_store.cache_clear()


def single(client,key):
    created=client.post(BASE+"create",data={"focus_question_id":key}).raise_for_status().json()
    path=BASE+created["session_id"]
    state=client.post(path+"/start").raise_for_status().json()
    assert state["transcript"][0]["content"] == practice_item(key).text
    client.post(path+"/send",json={"content":"练习内容"}).raise_for_status()
    return client.post(path+"/finish").raise_for_status().json()


def test_all_variants_have_independent_practice_and_review(client):
    for key, scenario in topics().items():
        if key!=scenario.item.id:
            continue
        client.cookies.clear()
        record=single(client,key)["answer_records"][0]
        assert record["bank_id"]==key and record["review"]["points"]==list(scenario.points)
        assert record["source_url"] == scenario.item.url


def test_personal_plan_and_variant_in_full_session(client):
    assert client.get(LEARN+"training").status_code == 401
    user={"username":"plan_owner","password":"local-training-tests"}
    client.post(LEARN+"register",json=user).raise_for_status()
    def get_plan():
        return client.get(LEARN+"training").raise_for_status().json()
    original=single(client,KEY)
    assert get_plan()["completed"]==1 and get_plan()["areas"]==[]
    ref=LEARN+"reports/"+original["session_id"]
    qid=original["answer_records"][0]["question_id"]
    client.put(ref+"/answers/"+qid,json={"state":"pending"}).raise_for_status()
    planned=get_plan()
    assert planned["areas"][0]["variant_id"]==ALT and "points" not in str(planned)
    data={"training_variant_id":ALT,"position":ROLE,"duration_minutes":"15"}
    files={"resume":("example.txt",b"JavaScript React "*10)}
    assert client.post(BASE+"create",data={**data,"position":"产品经理"},files=files).status_code==400
    response=client.post(BASE+"create",data=data,files=files).raise_for_status().json()
    path=BASE+response["session_id"]
    state=client.post(path+"/start").raise_for_status().json()
    for _ in range(18):
        if state["status"]=="post":
            break
        state=client.post(path+"/send",json={"content":"我会结合用户需求分析解决方案并对照结果。"}).raise_for_status().json()
    report=client.post(path+"/finish").raise_for_status().json()
    matching=[r for r in report["answer_records"] if r["bank_id"]==ALT]
    assert len(matching)==1 and matching[0]["topic"]==topics()[KEY].topic
    assert "previous" not in matching[0]
    assert len(report["answer_records"])>1
    assert get_plan()["areas"][0]["variant_id"]!=ALT
    assert client.post(BASE+"create",data=data,files=files).status_code==409
    client.delete(LEARN+"reports/"+report["session_id"]).raise_for_status()
    assert get_plan()==planned
    client.post(LEARN+"register",json={**user,"username":"other_person"}).raise_for_status()
    assert get_plan()["completed"]==0 and not get_plan()["areas"]
    assert client.post(BASE+"create",data=data,files=files).status_code==409


def test_intro_variant_preserves_full_session_skills(client):
    client.post(LEARN+"register",json={"username":"intro_user","password":"local-training-tests"}).raise_for_status()
    key=topics()["variant:web-intro"].members[0]
    result=single(client,key)
    record=result["answer_records"][0]
    url=LEARN+"reports/"+result["session_id"]+"/answers/"+record["question_id"]
    client.put(url,json={"state":"pending"}).raise_for_status()
    response=client.post(BASE+"create",data={"training_variant_id":"variant:web-intro","position":ROLE},
                         files={"resume":("example.txt",b"JavaScript React "*10)}).raise_for_status().json()
    state=client.post(BASE+response["session_id"]+"/start").raise_for_status().json()
    assert state["total_questions"]>1 and "javascript" in state["progress"]["skills"]
    assert state["transcript"][0]["content"]==practice_item("variant:web-intro").text
