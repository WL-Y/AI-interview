"""Offline tests. Never call a live provider or read real interviews."""
import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app.agent.live import boundary
from app.agent.live.agent import LiveAgent
from app.agent.strategy import configure
from app.api.interview import public_state
from app.core.config import Settings, settings
from app.models.interview import EvaluatorOutput, InterviewContext, RoleEnum, Turn
from app.services import llm_service
from app.services.training import practice_item
from scripts.m11_gain_report import audit_inputs, evidence_gain, check_prefix
from scripts.m11_shadow import aggregate


def test_flash_default_request(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_MODEL", raising=False)
    model = Settings(_env_file=None).deepseek_model
    assert model == "deepseek-flash"
    monkeypatch.setattr(settings, "deepseek_model", model)
    monkeypatch.setattr(settings, "deepseek_api_key", "test-key")
    monkeypatch.setattr(settings, "qwen_api_key", "")
    sent = []

    def reply(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200,json={"choices":[{"message":{"content":"ok"}}]})

    monkeypatch.setattr(llm_service,"_new_client",lambda:httpx.AsyncClient(transport=httpx.MockTransport(reply)))
    assert asyncio.run(llm_service.llm_invoke("demo")) == "ok"
    assert len(sent) == 1 and sent[0]["model"] == model
    assert sent[0]["thinking"] == {"type":"disabled"}


@pytest.mark.parametrize("proof,status", [
    (["团队讨论了备选方案","我决定延期发布"],"meets"),
    (["团队讨论了备选方案",None],"missing"),
    (["团队讨论了备选方案","?"],"uncertain"),
    (["团队讨论了备选方案","讨论了备选方案"],"unverified"),
    (["团队讨论了备选方案","别人决定延期发布"],"unverified"),
    ([None,None],"uncertain"),
    ([1,None],"unverified"),
    ([],"unverified"),
])
def test_boundary_rejects_fabricated_or_overlapping_evidence(proof,status):
    finding = boundary.validate("团队讨论了备选方案，我决定延期发布。",2,json.dumps({"proof":proof}))
    assert finding.status == status


def test_adjudication_requires_corroboration():
    def review(score, result, first=None):
        return boundary.adjudicate(score,result,first=first,issue="incomplete",objective="ownership")

    team = boundary.Finding("meets",("团队组织评审","老板同意了"))
    assert review(2, team) == boundary.Audit(2,"ownership_unverified")
    missing = boundary.Finding("missing",("一项证据",None))
    assert review(3,missing,"meets") == boundary.Audit(3,"disagreement")
    assert review(3,missing) == boundary.Audit(3,"needs_review")
    assert review(3,missing,"missing") == boundary.Audit(2,"corroborated_gap")
    assert review(2,boundary.Finding("meets",("我负责评审",))).score == 2
    assert review(4,missing,"missing").score == 4


@pytest.mark.parametrize("rate,enabled,broken", [(0,True,False),(100,False,False),(100,True,False),(100,True,True)])
def test_only_opted_in_shadow_calls_checker(rate,enabled,broken,monkeypatch):
    key = "local:806238072713c300"
    item = practice_item(key)
    ctx = InterviewContext(current_phase=item.phase, target_position=item.role,
                           focus_question_id=key, current_bank_id=key, current_question_id="qid",
                           followups_enabled=False)
    ctx.transcript.append(Turn(phase=item.phase,role=RoleEnum.INTERVIEWER,content=item.text))
    configure(ctx,Settings(_env_file=None,m11_shadow_scorer="turn-v3.1",m11_shadow_percent=rate,
                           m11_shadow_boundary=enabled,m11_evaluator="turn-v2"))
    agent = LiveAgent()
    text = "Flexbox 适合一维排列。"

    async def fake(**kw):
        return EvaluatorOutput(issue="incomplete",boundary="missing" if kw["version"]=="turn-v3.1" else None,
                               correctness=2,depth=2,reasoning=2,practicality=2,communication=2,
                               strong_evidence=[text])
    monkeypatch.setattr(agent._evaluator, "evaluate",fake)
    checker = AsyncMock(return_value=boundary.Finding("missing",(text,None)),
                        side_effect=TimeoutError if broken else None)
    monkeypatch.setattr(boundary,"inspect",checker)
    asyncio.run(agent.on_candidate_message(ctx,text))
    assert ctx.answer_records[0].draft_score == 3 and ctx.answer_records[0].prompt_version == "turn-v2"
    assert checker.await_count == int(bool(rate and enabled))
    assert "boundary_state" not in json.dumps(public_state(ctx))
    if rate and enabled:
        row = ctx.comparisons[0]
        assert row.candidate_score == (3 if broken else 2)
        assert row.boundary_state == ("needs_review" if broken else "corroborated_gap")
        assert aggregate(ctx.comparisons)["turn/turn-v2/turn-v3.1"]["boundary"][row.boundary_state] == 1


def test_second_prompt_excludes_initial_scores(monkeypatch):
    invoke = AsyncMock(return_value='{"proof":["独立提交变更", null]}')
    monkeypatch.setattr(boundary,"llm_invoke",invoke)
    key = "local:806238072713c300"
    asyncio.run(boundary.inspect(key,"问题","独立提交变更",boundary.Rubric(("一","二"),"可选","错误","其他")))
    assert set(json.loads(invoke.await_args.args[0])) == {"question","answer","requirements","alternatives"}


def test_gain_outcomes_and_prefix_controls():
    rows, labels = audit_inputs()
    assert len(rows) == len(labels) == 48
    case = next(c for c in rows if c["kind"]=="probe")
    label = labels[case["id"]]
    result = dict(root=case["id"],index=1,first_estimate=False,estimate=False,objective=label["goal"],
                  probe="能具体说明吗？",decision={"objective":label["goal"]},
                  reply=case["extra"],evidence=[case["extra"]])
    assert evidence_gain(case,label,result)=="confirmed"
    for changes,outcome in [({"probe":None},"no_probe"),({"estimate":True},"estimate"),
                            ({"reply":case["answer"]},"not_observed"),({"evidence":[]},"not_cited"),
                            ({"objective":"hint","decision":{"objective":"hint"}},"other_goal")]:
        assert evidence_gain(case,label,{**result,**changes})==outcome
    r = {"decision":{"objective":"","action":"ADVANCE","conflict_question_id":""},
         "pending":False,"corrected":False,"probe":None}
    assert check_prefix({},{"goal":"skip"},r)
    assert not check_prefix({},{"goal":"correction"},r)
    assert not check_prefix({},{"goal":"conflict"},r)
