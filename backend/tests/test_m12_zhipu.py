"""Local audit protocol tests. Never contact providers."""
import asyncio
import json

import httpx
import pytest

from scripts import m12_zhipu as glm


def sample():
    return {n: (f"id-{n}", {"编号": n, "岗位": "前端工程师", "题干": f"问题原文{n}？", "主题": "交互", "要点": ["判断","依据"]})
            for n in (1, 2)}


def test_frozen_scope_and_no_private_inputs():
    data = glm.material()
    tasks = glm.jobs(data)
    assert len(data) == 1150
    for kind in ("review", "pairs"):
        assert sorted(n for k, _, ns in tasks if k == kind for n in ns) == list(data)
    for key, row in data.values():
        assert not key.startswith(("holdout:", "variant:", "retry:"))
        assert set(row) <= {"编号", "岗位", "阶段", "难度", "主题", "题干", "要点",
                            "必答", "加分", "错误示例", "等价解法"}


def test_only_accept_grounded_rows_and_valid_pairs():
    data = sample()
    row = [1, "0100000", "原文1", "关键评分点要求过严", "接受合理替代方案"]
    assert set(glm.parse_reviews({"rows": [row]}, data, [1])) == {"id-1"}
    for rows in [[row, row], [[2, *row[1:]]], [[True, *row[1:]]],
                 [[1, "0000040", *row[2:]]], [[*row[:-1], ""]]]:
        assert not glm.parse_reviews({"rows": rows}, data, [1, 2])
    assert glm.parse_pairs({"count": 2, "pairs": []}, data, [1, 2]) == []
    for pair in [[1, 1], [1, 3]]:
        assert glm.parse_pairs({"count": 2, "pairs": [[*pair, "重复", "同一核心要求"]]}, data, [1, 2]) is None


def test_resume_only_incomplete_questions(tmp_path, monkeypatch):
    settings = glm.JudgeSettings(_env_file=None, zhipu_api_key="fake-secret", zhipu_model="glm-5.4")
    monkeypatch.setattr(glm, "JudgeSettings", lambda: settings)
    monkeypatch.setattr(glm, "material", sample)
    path = tmp_path / "audit.json"
    client = httpx.AsyncClient
    batches = []

    def reply(request):
        data = json.loads(json.loads(request.content)["messages"][1]["content"])
        if isinstance(data, list):
            batches.append([q["编号"] for q in data])
            n = data[0]["编号"]
            result = {"rows": [[n, "0000000", f"原文{n}", "问题有明确预期", ""]]}
        else:
            result = {"count": 2, "pairs": []}
        return httpx.Response(200, json={"model": glm.MODEL, "usage": {"total_tokens": 42},
            "choices": [{"finish_reason": "stop", "message": {
                "reasoning_content": "hidden-data", "content": json.dumps(result)}}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(reply)))
    asyncio.run(glm.run(path, 1, 1))
    asyncio.run(glm.run(path, 2, 1))
    asyncio.run(glm.run(path, 1, 1))
    assert batches == [[1, 2], [2]]
    report = glm.restore(path, sample())
    assert len(report["calls"]) == 3 and len(report["reviews"]) == 2 and len(report["pairs"]) == 1
    for secret in ("hidden-data", "fake-secret"):
        assert secret not in path.read_text(encoding="utf8")
    changed = sample()
    changed[1][1]["题干"] = "另一道题"
    with pytest.raises(ValueError):
        glm.restore(path, changed)

def test_alignment_is_blind_and_citations_follow_local_numbers():
    data = sample()
    ns = [2, 1]
    obj = {"rows": [[1, "一致", "原文2", "覆盖题干要求的判断依据", ""],
                    [2, "串题", "原文2", "复制了别题的要点", "检查关联"],
                    [3, "一致", "原文1", "编号超出范围", ""]]}
    parsed = glm.parse_reviews(glm.restore_numbers(obj, ns), data, ns, cross=True)
    assert list(parsed) == ["id-2"] and parsed["id-2"]["n"] == 2
    assert glm.jobs(data, True)[0][0] == "alignment"
    assert glm.envelope(data, True)["source_sha256"] == glm.envelope(data)["source_sha256"]
    assert glm.envelope(data, True)["prompt_sha256"] != glm.envelope(data)["prompt_sha256"]


def test_report_requires_both_evidence_and_request_provenance():
    from scripts.m12_quality_report import usage, validate

    data = sample()
    call = dict(seq=1, job=0, requested=[1, 2], state="ok", status=200, accepted=2)
    rows = {key: dict(n=n, call=1, quote=f"原文{n}", code="一致", reason="要点与问题相符", fix="")
            for n, (key, _) in data.items()}
    report = dict(reviews=rows, calls=[call], pairs={})
    validate(data, report, True)
    call["requested"] = [2]
    with pytest.raises(ValueError, match="Evidence"):
        validate(data, report, True)
    call["requested"] = [1, 2]
    rows["id-1"]["quote"] = "原文2"
    with pytest.raises(ValueError, match="Evidence"):
        validate(data, report, True)
    stats = usage([{"status": 429}, {"prompt_tokens": 7, "completion_tokens": 9, "total_tokens": 16}])
    assert stats["requests"] == 2 and stats["missing"] == 1 and stats["total_tokens"] == 16
