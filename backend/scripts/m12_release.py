"""Build, verify and explicitly publish reviewable question packs without network access."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.models.interview import PhaseEnum
from app.services.expansion import Family, Material, PUBLISHED, Release
from app.services.question_bank import DATA, base_items, normalize
from scripts.m12_draft import OUT, WAVE, plan

STAGE = OUT.parent / "m12-wave-candidate.json"
HOLDOUT = DATA.parents[1] / "docs" / "m11" / "盲测专用题.json"


def wave_slugs():
    return {row[0] for row in plan(WAVE)}


def build():
    groups = []
    existing = {f.slug: f for f in Release.model_validate_json(PUBLISHED.read_bytes()).families} if PUBLISHED.exists() else {}
    sources = OUT / "references.json"
    links = json.loads(sources.read_text(encoding="utf-8")) if sources.exists() else {}
    refs = json.loads(WAVE.with_name("m12_wave_refs.json").read_bytes())
    wave = wave_slugs()
    for slug, role, stage, topic in plan() + plan(WAVE):
        if slug in existing:
            groups.append(existing[slug])
            continue
        path = (OUT.parent / "m12-wave" if slug in wave else OUT) / f"{slug}.json"
        if slug in wave:
            links[slug] = refs.get(slug, "")
        rows = json.loads(path.read_text(encoding="utf-8"))
        materials = [Material(text=q, points=(a, b), bonus=c, mistake=d)
                     for q, a, b, c, d, _ in rows]
        groups.append(Family(slug=slug, role=role, topic=topic, reference=links.get(slug, ""),
                             phase={"项目": PhaseEnum.PROJECT_DEEP_DIVE, "技术": PhaseEnum.TECH_FOUNDATION}[stage],
                             questions=materials[:-1], variant=materials[-1]))
    return Release(version=1, origin="editorial+deepseek-flash", families=groups)


def verify(release, previous=None):
    expected = {(s, r, p, t) for s, r, p, t in plan() + plan(WAVE)}
    actual = {(f.slug, f.role, "项目" if f.phase == PhaseEnum.PROJECT_DEEP_DIVE else "技术", f.topic)
              for f in release.families}
    if actual != expected:
        raise ValueError("Topic plan mismatch")
    current = {}
    for f in release.families:
        for key, _, m in f.entries():
            current[key] = (f.role, m.phase or f.phase, m.text)
        current[f.variant_id] = (f.role, f.variant.phase or f.phase, f.variant.text)
    if previous:
        for f in previous.families:
            for key, _, m in (*f.entries(), (f.variant_id, 3, f.variant)):
                if current.get(key) != (f.role, m.phase or f.phase, m.text):
                    raise ValueError(f"Published question ID changed or removed: {key}")
    legacy = {q.id: q.text for q in base_items()}
    for row in json.loads((DATA / "training_variants.json").read_text(encoding="utf-8")):
        legacy[row["id"]] = row["text"]
    for key, row in json.loads(HOLDOUT.read_text(encoding="utf-8")).items():
        legacy[key] = row["text"]
    seen = {}
    grams = {}

    def index(key, text, check):
        title = normalize(text)
        if check and (key in grams or title in seen):
            raise ValueError(f"Duplicate question: {key} / {seen.get(title)}")
        words = set(zip(title, title[1:]))
        if check:
            for other, previous_words in grams.items():
                # Sørensen–Dice over character bigrams, independent of tokenization.
                similarity = 2 * len(words & previous_words) / (len(words) + len(previous_words))
                if similarity >= 0.72:
                    raise ValueError(f"Near duplicate: {key} / {other} ({similarity:.2f})")
        seen[title] = key
        grams[key] = words

    for key, text in legacy.items():
        index(key, text, False)
    for key, (_, _, text) in current.items():
        index(key, text, True)
    return Counter(f.role for f in release.families for _ in f.questions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--check", type=Path)
    mode.add_argument("--publish", metavar="REVIEWED_SHA256")
    args = parser.parse_args()
    data = ((build().model_dump_json(indent=2, exclude_none=True) + "\n").encode() if args.build
            else (args.check or STAGE).read_bytes())
    release = Release.model_validate_json(data)
    previous = Release.model_validate_json(PUBLISHED.read_bytes()) if PUBLISHED.exists() else None
    counts = verify(release, previous)
    digest = sha256(data).hexdigest()
    print(dict(counts), digest)
    if args.build:
        STAGE.parent.mkdir(parents=True, exist_ok=True)
        with STAGE.open("xb") as f:
            f.write(data)
    if args.publish:
        if args.publish != digest:
            raise ValueError("Candidate changed since review")
        if previous and wave_slugs() - {f.slug for f in previous.families}:
            from scripts.m12_wave import verify_wave

            if release.families[:len(previous.families)] != previous.families:
                raise ValueError("Append-only expansion cannot change existing materials")
            verify_wave(STAGE)
        with NamedTemporaryFile(dir=PUBLISHED.parent, delete=False) as out:
            out.write(data)
        Path(out.name).replace(PUBLISHED)


if __name__ == "__main__":
    main()
