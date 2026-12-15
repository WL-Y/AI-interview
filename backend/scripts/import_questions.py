"""Import reviewed question headings and upstream notices from pinned GitHub revisions."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.request import urlopen

OUTPUT = Path(__file__).resolve().parents[1] / "data" / "github"
REPOS = {
    "h5bp": ("h5bp/Front-end-Developer-Interview-Questions", "df6ff7e66a42a3e645f3511e643f42e6288b634b",
             "LICENSE.md", "bc7fe32ab501641a7302a91bbf350a4cdcf0978f101d9f8376b7b528c71be98c"),
    "java": ("Snailclimb/JavaGuide", "2396368b87f709950cac95fe9eea75afa9230515",
             "LICENSE", "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"),
    "ai": ("guocong-bincai/ai-interview-guide", "6812acd82fd4a3644f2a1aeacff2f7a5a8da53d1",
           "LICENSE", "0720a167e6b8d0975e8acf0416071a2e8dbebf4e625d38da8ef5d0fb01c921a7"),
}
# Each tuple selects exact source lines grouped by warmup / standard / challenge.
# Review the line selections, checksum, provenance and license together on upgrades.
FILES = {
    "web": ("h5bp", "src/translations/chinese/README.md",
            "98cc521c80e556b5bfb606f19fe4909df506656d4187461fe7c28d31b7071f45"),
    "java": ("java", "docs/java/basis/java-basic-questions-01.md",
             "6438c1730c4336c1df176c48a133faec9da87e08585faea62b8d33f62aeaefa6"),
    "mysql": ("java", "docs/database/mysql/mysql-questions-01.md",
              "c21b712d24ccb813663580f10fab009a021d09238d054a313600e148691dbb7e"),
    "redis": ("java", "docs/database/redis/redis-questions-01.md",
              "b322296c829430cd3d53b6bccf55519497dac06648121160890ef240ad13c226"),
    "rag": ("ai", "docs/03-rag-system/README.md",
            "facac9e121f0af954c163cf3c0d73c64a948c2cf8ba8986bca568c57ddf998f7"),
    "transformer": ("ai", "docs/04-transformer-architecture/README.md",
                    "58f6d88646e85051b083d05baf2606c9f2b30561abc1e40e832dd6cc7b4dc24e"),
    "evaluation": ("ai", "docs/09-ai-safety-evaluation/README.md",
                   "5ef56fdffbcb2cc599407d1b9cb4862b57f99d186915d9c7d6a97e9fb26b7fae"),
}
SELECTED = [
    ("web", "前端工程师", "project_experience", [36, 40, 43, 166], [37, 62, 89, 152, 172], [52, 85, 173]),
    ("web", "前端工程师", "javascript", [58, 64, 74, 95, 99, 110, 119, 133, 137, 158, 168],
     [42, 51, 53, 66, 67, 69, 75, 77, 91, 96, 104, 111, 116, 123, 124, 132, 154, 167],
     [78, 94, 112, 126, 136, 148, 150, 159]),
    ("web", "前端工程师", "networking", [189], [54, 138], [180]),
    ("java", "后端工程师", "java", [15, 220, 473, 567, 635, 920, 986],
     [86, 113, 663, 754, 902, 1090, 1112, 1145, 1227], [134, 849, 880]),
    ("mysql", "后端工程师", "database", [16, 103, 113, 121, 176, 200, 252, 406, 628, 756],
     [161, 310, 434, 445, 476, 543, 551, 675, 711, 720, 740, 784, 811, 966, 974],
     [449, 466, 539, 774, 795, 801, 836, 865, 1015, 1019, 1023]),
    ("redis", "后端工程师", "database", [15, 31, 95, 150, 201, 591],
     [113, 125, 164, 173, 314, 333, 373, 412, 433, 474, 616, 636],
     [160, 345, 526, 711, 723]),
    ("rag", "算法工程师", "rag", [17, 43, 89, 123], [204, 235, 296, 431, 554, 669, 1345, 1868, 1967, 2396],
     [909, 1124, 1575, 1711, 2528, 2701, 2861]),
    ("transformer", "算法工程师", "machine_learning", [20, 97, 321, 459, 596, 2104],
     [198, 762, 985, 1131, 1426, 1694, 2190, 2266, 2369, 2470],
     [1303, 1410, 1440, 1454, 1471, 1576, 1918, 2068, 2309, 2722, 3016]),
    ("evaluation", "产品经理", "ai_product", [20, 200], [81, 243, 1919, 3898], [383, 3157, 3966]),
    ("rag", "产品经理", "ai_product", [1466], [265, 2172], [166]),
]


def read(repo, path, digest, directory):
    project, commit, *_ = REPOS[repo]
    if directory:
        data = (directory / (repo + "-" + path.replace("/", "_"))).read_bytes()
    else:
        with urlopen(f"https://raw.githubusercontent.com/{project}/{commit}/{path}", timeout=25) as response:
            data = response.read(1024 * 1024)
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected file contents: {repo}/{path}")
    return data.decode("utf-8")


def build(directory):
    docs = {key: read(*spec, directory).splitlines() for key, spec in FILES.items()}
    sources = {}
    for key, (repo, path, _) in FILES.items():
        project, commit, *_ = REPOS[repo]
        sources[key] = f"https://github.com/{project}/blob/{commit}/{path}"
    questions = []
    seen = set()
    for key, role, skill, *levels in SELECTED:
        for difficulty, numbers in zip((2, 3, 4), levels, strict=True):
            for line in numbers:
                raw = docs[key][line - 1].strip()
                if FILES[key][0] == "ai":
                    if not re.match(r"^### Q\d+[:：]", raw):
                        raise ValueError(f"Not a numbered question at {key}:{line}")
                if not raw.startswith(("* ", "### ")):
                    raise ValueError(f"Not a heading at {key}:{line}")
                text = re.sub(r"^(?:\* |### (?:Q\d+[:：] *)?)", "", raw)
                text = text.replace("⭐️", "").replace("`", "").replace(r"\*", "*").strip()
                if key in {"mysql", "redis", "java", "transformer", "rag"}:
                    tag = {"mysql": "MySQL", "redis": "Redis", "java": "Java",
                           "transformer": "Transformer", "rag": "RAG"}[key]
                    if tag.lower() not in text.lower():
                        text = f"在 {tag} 中，{text}"
                if text in seen or not 5 <= len(text) <= 160 or "<a " in text:
                    raise ValueError(f"Invalid or duplicate item at {key}:{line}")
                seen.add(text)
                questions.append({
                    "id": f"{key}:{line}", "role": role, "skill": skill, "difficulty": difficulty, "text": text,
                })
    return {"sources": sources, "questions": questions}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-dir", type=Path, help="Optional offline cache of pinned documents")
    args = parser.parse_args()
    data = build(args.source_dir)
    licenses = {key: read(key, path, checksum, args.source_dir)
                for key, (_, _, path, checksum) in REPOS.items()}
    OUTPUT.mkdir(exist_ok=True)
    for key, license_text in licenses.items():
        (OUTPUT / f"LICENSE-{key}.txt").write_text(license_text, encoding="utf-8", newline="\n")
    (OUTPUT / "questions.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Imported {len(data['questions'])} questions from {len(REPOS)} repositories")
