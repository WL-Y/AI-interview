"""Restore the exact published question material a saved review evaluated."""
import json

from app.services.training import topics
from scripts.m12_zhipu import ROOT, digest

HISTORY = ROOT / "revisions.json"


def differences(before, after):
    if before.keys() != after.keys():
        raise ValueError("A revision must preserve stable IDs")
    changes = {}
    for n, (key, row) in after.items():
        old_key, old = before[n]
        if old_key != key:
            raise ValueError(f"Question order or ID changed at {n}")
        fields = {f: [old.get(f), row.get(f)] for f in sorted((old.keys() | row.keys()) - {"编号", "主问题"})
                  if old.get(f) != row.get(f)}
        if fields:
            changes[key] = fields
    return changes


def record(before, after):
    return dict(before=digest(before), after=digest(after),
                changes={k: v for a, b in zip(before, after, strict=True) for k, v in differences(a, b).items()})


def restore_version(current, revision):
    if digest(current) != revision["after"]:
        raise ValueError("The current bank does not match the saved revision")
    primary, variants = restored = [
        {i: (k, dict(row)) for i, (k, row) in data.items()} for data in current
    ]
    rows = dict([*primary.values(), *variants.values()])
    for key, changes in revision["changes"].items():
        for field, (old, new) in changes.items():
            if rows[key].get(field) != new:
                raise ValueError(f"Incorrect revision for {key} / {field}")
            if old is None:
                rows[key].pop(field, None)
            else:
                rows[key][field] = old
    for k, row in variants.values():
        row["主问题"] = [[rows[q]["题干"], rows[q]["要点"]] for q in topics()[k].members]
    if digest(restored) != revision["before"]:
        raise ValueError("Failed to reconstruct the audit snapshot")
    return restored


def versions():
    from scripts import m12_variants, m12_zhipu

    # The first review covers only its own published IDs. Recreate their original numbering
    # even after later releases insert new topics into the role-sorted catalogue.
    def reviewed(data, path):
        keys = json.loads(path.read_bytes())["reviews"].keys()
        saved = {}
        for key, row in data.values():
            if key in keys:
                n = len(saved) + 1
                saved[n] = (key, dict(row, 编号=n))
        if {k for k, _ in saved.values()} != keys:
            raise ValueError("An audited question is missing")
        return saved

    versions = [[reviewed(m12_zhipu.material(), m12_zhipu.OUTPUT),
                 reviewed(m12_variants.material(), ROOT / "variants-review.json")]]
    for revision in reversed(json.loads(HISTORY.read_bytes())):
        versions.append(restore_version(versions[-1], revision))
    return versions[::-1]
