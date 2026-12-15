"""Search public problem metadata for editors. Never import posts or answers into the app."""
import argparse
import html
import json
from pathlib import Path
import time

import httpx

QUERIES = {
    "da-mix": ("stats", "Simpson's paradox"),
    "da-trend": ("stats", "seasonality"),
    "ops-dns": ("stackoverflow", "kubernetes dns"),
    "ops-traffic": ("stackoverflow", "graceful shutdown kubernetes"),
    "ops-build": ("stackoverflow", "docker build cache"),
    "ml-label": ("stats", "inter-rater"),
    "ml-drift": ("stats", "concept drift"),
    "be-contract": ("stackoverflow", "backward compatibility api"),
    "pm-access": ("ux", "elderly"),
    "fe-reader": ("stackoverflow", "keyboard focus"),
}
OUT = Path(__file__).resolve().parents[1] / ".sessions" / "m12-links"


def discover(client, topic):
    site, keyword = QUERIES[topic]
    result = client.get("https://api.stackexchange.com/2.3/search", params={
        "site": site, "intitle": keyword, "sort": "votes", "pagesize": 10, "filter": "default"})
    data = result.raise_for_status().json()
    candidates = [{"title": html.unescape(q["title"]), "url": q["link"], "votes": q["score"],
                   "license": q.get("content_license")} for q in data["items"] if q["is_answered"]]
    return candidates, data.get("backoff", 0), data["quota_remaining"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--search", action="store_true", required=True)
    parser.add_argument("--topic", choices=QUERIES)
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True, parents=True)
    with httpx.Client(timeout=30) as client:
        for key in [args.topic] if args.topic else QUERIES:
            path = OUT / f"{key}.json"
            if path.exists():
                continue
            rows, backoff, quota = discover(client, key)
            path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
            print(key, len(rows), flush=True)
            if not quota:
                break
            time.sleep(max(1, backoff))


if __name__ == "__main__":
    main()
