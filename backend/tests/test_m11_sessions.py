"""Offline checks for the synthetic evaluation harness and indexed candidate reviews."""
import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app.agent.post import agent as post
from app.models.interview import AnswerRecord, InterviewContext, Span
from scripts import m11_prefixes, m11_zhipu as glm
from scripts.m11_proxy import outcome


def sample():
    root = AnswerRecord(question_id="root", root_question_id="root", question_text="举个例子",
                        dimension="tech_depth", answer_summary="", candidate_answer="原本只有读缓存，现在增加了写缓存。",
                        evidence=["原本只有读缓存", "现在增加了写缓存", "伪造的引用"])
    child = root.model_copy(update={"question_id": "child", "follow_up_index": 1,
                                    "candidate_answer": "只属于追问", "evidence": ["只属于追问"]})
    return InterviewContext(answer_records=[root,child], evaluator_version="turn-v3", conservative_probes=True)


def answer(**kwargs):
    entry = {"dimension": "tech_depth", "score": 3, "comment": "说明了读缓存。", "evidence_id": "E1"}
    return json.dumps({"dimension_scores": [{**entry, **kwargs}]})


def test_index_excludes_child_stale_and_forged():
    ctx = sample()
    ctx.answer_records[0].superseded = [Span(start=0,end=7)]
    index = post.evidence_index(ctx)
    prompt = post.review_prompt(ctx, "", index)
    assert "原本只有读缓存" not in prompt and "伪造" not in prompt and "只属于追问" not in prompt
    row = post._validate(answer(), ctx, index)[0]
    assert row.question_id == "root" and row.quote == "现在增加了写缓存" and row.span.start == 8
    assert "evidence_id" not in row.model_dump()


@pytest.mark.parametrize("bad", [{"evidence_id": "E999"}, {"quote":"自行补入"},
                                 {"dimension":"communication"}, {"question_id":"child"}])
def test_indexed_fail_closed(bad):
    ctx = sample()
    with pytest.raises(ValueError):
        post._validate(answer(**bad), ctx, post.evidence_index(ctx))


def test_review_feature_isolation(monkeypatch):
    monkeypatch.setattr(post,"has_real_llm",lambda: True)
    invoke = AsyncMock(return_value=answer())
    monkeypatch.setattr(post,"llm_invoke",invoke)
    ctx = sample()
    asyncio.run(post.PostAgent().run(ctx))
    assert ctx.scorecard.prompt_version == "review-v3.2" and not ctx.scorecard.is_estimate
    ctx.evaluator_version = "turn-v2"
    asyncio.run(post.PostAgent().run(ctx))
    assert ctx.scorecard.prompt_version == "review-v3" and ctx.scorecard.is_estimate
    assert invoke.await_args.kwargs["system_prompt"] == post.POST_SCORING_SYSTEM


def test_blind_inputs_and_swapped_preferences():
    _, _, tasks = glm.plan()
    assert len(tasks) == 94
    assert all(set(data) == ({"question","answer","A","B"} if kind == "pair" else {"question","answer"})
               for _,kind,_,data in tasks)
    votes = [{"choice":"A","order":["old","new"]}, {"choice":"B","order":["new","old"]}]
    assert outcome(votes) == "old"
    votes[1]["choice"] = "A"
    assert outcome(votes) == "unstable"
    assert glm.parse("score", '{"quote":"伪造", "score":2}',{"answer":"这是一段原话"}) == {"invalid":True}


def test_prefix_uses_same_inputs_without_labels():
    cases, _ = m11_prefixes.prefixes()
    for case in cases:
        a,b = [m11_prefixes.prepare(case,v,m11_prefixes.LiveAgent()) for v in glm.VERSIONS]
        assert [t.content for t in a.transcript] == [t.content for t in b.transcript]
        assert a.pending.follow_up_index == len(case["turns"])-1
        assert not a.conservative_probes and b.conservative_probes


def test_flagship_settings_and_one_case_probe(tmp_path, monkeypatch):
    settings = glm.JudgeSettings(_env_file=None, zhipu_api_key="fake-secret", zhipu_model="glm-5.4")
    monkeypatch.setattr(glm, "JudgeSettings", lambda: settings)
    path = tmp_path / "flagship.json"
    client = httpx.AsyncClient

    def reply(request):
        body = json.loads(request.content)
        assert body["model"] == "glm-5.4"
        assert body["thinking"] == {"type": "enabled"}
        assert body["max_tokens"] > 300
        return httpx.Response(200, json={"model": "glm-5.4", "usage": {"prompt_tokens": 10,
            "completion_tokens": 30, "total_tokens": 40}, "choices": [{"message": {
                "reasoning_content": "private", "content": '{"choice": "tie"}'}}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(reply)))
    asyncio.run(glm.run(path, False, limit=1))
    report = json.loads(path.read_bytes())
    assert report["completed"] == len(report["calls"]) == 1
    assert report["usage"]["all"]["total_tokens"] == 40
    assert "private" not in path.read_text(encoding="utf8")
    assert glm.generation_options("glm-4.5-flash")["thinking"]["type"] == "disabled"


def test_resume_and_unknown_usage(tmp_path,monkeypatch):
    path = tmp_path / "run.json"
    settings = glm.JudgeSettings(_env_file=None, zhipu_api_key="fake-secret", zhipu_model="test-glm")
    monkeypatch.setattr(glm,"JudgeSettings",lambda:settings)
    jobs, digest, tasks = glm.plan()
    monkeypatch.setattr(glm,"plan",lambda:(jobs[:1],digest,tasks[:3]))
    client = httpx.AsyncClient
    count = 0

    def reply(request):
        nonlocal count
        count += 1
        if count == 2:
            return httpx.Response(429,json={"error":{"code":"1113"}})
        data = json.loads(json.loads(request.content)["messages"][1]["content"])
        result = ({"choice":"B" if count == 3 else "A"} if "A" in data else
                  {"score":4, "quote":data["answer"]})
        return httpx.Response(200,json={"model":"test-glm","usage":{"prompt_tokens":5,
                              "completion_tokens":3,"total_tokens":8},
                              "choices":[{"message":{"content":json.dumps(result)}}]})

    monkeypatch.setattr(httpx,"AsyncClient",lambda **kwargs:client(transport=httpx.MockTransport(reply)))
    with pytest.raises(SystemExit):
        asyncio.run(glm.run(path,False))
    asyncio.run(glm.run(path,True))
    report = json.loads(path.read_bytes())
    assert report["completed"] == 3 and len(report["calls"]) == 4
    assert report["usage"]["all"]["total_tokens"] is None and report["usage"]["all"]["usage_missing"] == 1
    assert report["usage"]["all"]["known_subtotal"]["total_tokens"] == 24
    assert report["usage"]["score"]["total_tokens"] == 8
    assert report["rows"][0]["preference"] == "turn-v2"
    assert "fake-secret" not in path.read_text(encoding="utf8")


def test_cross_model_audit_rejects_unswapped_votes(monkeypatch):
    from scripts import m11_results as results
    key = "test"
    old, new = glm.VERSIONS
    job = (0, {"id": key, "answer": "我的回答"}, ["追问", "换题"])
    monkeypatch.setattr(results, "plan", lambda: ([job], "digest", [1, 2, 3]))
    proxy = {"judge_sha256": "judge", "rows": [{"id": key, "preference": old}]}
    paired = {"rows": [{old: {"id": key, "score": None}, new: {"id": key, "score": 2}}]}
    votes = [{"order": [old, new], "choice": "B"}, {"order": [new, old], "choice": "A"}]
    report = {"source_sha256": "digest", "pair_sha256": "judge", "completed": 3, "rows": [
        {"id": key, "votes": votes, "preference": new, "assessment": {"score": 3, "quote": "我的回答"}}]}
    stats = results.blind_results(report, paired, proxy)
    assert stats["joint_preferences"][old + "/" + new] == 1
    assert stats["scores"][old]["n"] == 0
    assert stats["scores"][new]["threshold_disagreements"] == {key: [2, 3]}
    votes[1]["order"] = [old, new]
    with pytest.raises(ValueError, match="swapped"):
        results.blind_results(report, paired, proxy)
