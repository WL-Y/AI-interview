"""Blind criterion checks for the saved Flash development run, never user data."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path

from app.agent.live import boundary
from app.agent.live.rubrics import RUBRICS
from app.core.config import settings
from app.services.training import practice_item
from scripts.m11_compare import development
from scripts.m11_replay import DATA
from scripts.m11_sessions import arguments, run


def inputs():
    dev, digest = development()
    raw = (DATA / "Flash-31-baseline.json").read_bytes()
    prior = json.loads(raw)
    if prior["sample_sha256"] != digest or prior["model"] != settings.deepseek_model:
        raise ValueError("Change in development input or model")
    jobs = []
    for case, row in zip(dev, prior["rows"], strict=True):
        if row["id"] != case["id"]:
            raise ValueError("Case mismatch")
        if row["raw"] in (2, 3) and case["bank_id"] in RUBRICS and row["issue"] != "incorrect":
            jobs.append((case, row))
    return jobs, sha256(raw).hexdigest()


async def check(job):
    case, row = job
    key = case["bank_id"]
    result = await boundary.inspect(key, practice_item(key).text, case["answer"], RUBRICS[key])
    return {"id": case["id"], "proof": result.proof, "status": result.status,
            "raw": row["raw"], "prior": row["score"],
            "candidate": boundary.resolve(row["raw"], result)}


if __name__ == "__main__":
    args = arguments()
    jobs, digest = inputs()
    asyncio.run(run(jobs, check, args.output, 1, {
        "kind": "blind_boundary", "input_sha256": digest, "clarification": "n/a",
        "source_sha256": sha256(Path(boundary.__file__).read_bytes()).hexdigest()}))
