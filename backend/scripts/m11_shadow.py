"""Aggregate only comparison fields of active local session snapshots. No model calls or account access."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time

from app.models.strategy import Comparison


def aggregate(comparisons):
    metrics = {}
    for row in comparisons:
        kind = "turn" if row.question_id else "review"
        key = f"{kind}/{row.official_version}/{row.candidate_version}"
        group = metrics.setdefault(key, {"ok": 0, "official_estimate": 0, "candidate_unavailable": 0,
                                         "absolute_difference": 0, "crossings": 0 if row.question_id else None})
        group[row.status] += 1
        if row.boundary_state:
            states = group.setdefault("boundary", {})
            states[row.boundary_state] = states.get(row.boundary_state, 0) + 1
        if row.status == "ok":
            group["absolute_difference"] += abs(row.official_score - row.candidate_score)
            if row.crosses_three:
                group["crossings"] += 1
    for m in metrics.values():
        total = m.pop("absolute_difference")
        m["mean_absolute_difference"] = round(total / m["ok"], 3) if m["ok"] else None
    return metrics


def read_active(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("""
            SELECT c.value FROM sessions AS s, json_each(s.snapshot,'$.comparisons') AS c
            WHERE s.expires > ?
        """, (time.time(),))
        return aggregate(Comparison.model_validate_json(r[0]) for r in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(read_active(args.db), indent=2))
