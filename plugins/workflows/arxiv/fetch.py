#!/usr/bin/env python3
"""arXiv 每日导读 · 采集与初筛。

Fetches the newest submissions from three broad groups (AI, mathematics,
theoretical physics), scores them with transparent keyword/recency rules, and
keeps a balanced set of twelve. The Chinese summaries are authored in the
`summaries-YYYY-MM-DD.json` file by the digest step; this script never invents
content.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"

NS = {
    "a": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
}

GROUPS = {
    "Math": "cat:math.AP OR cat:math.AG OR cat:math.PR OR cat:math.ST OR cat:math.NT OR cat:math.CO",
    "Physics": "cat:hep-th OR cat:quant-ph OR cat:gr-qc",
    "Econ": (
        "cat:q-fin.GN OR cat:q-fin.PM OR cat:q-fin.TR OR cat:q-fin.RM OR cat:q-fin.MF "
        "OR cat:q-fin.CP OR cat:q-fin.ST OR cat:q-fin.EC OR cat:q-fin.PR"
    ),
}

# 每组入选篇数（合计 20）
GROUP_COUNTS = {"Math": 5, "Physics": 5, "Econ": 10}

HOT_TERMS = [
    "agent", "agents", "reasoning", "large language model", "language model",
    "diffusion", "transformer", "quantum", "holograph", "black hole",
    "theorem", "proof", "generalization", "scaling", "benchmark",
    "geometry", "topology", "optimization", "neural", "attention",
    "world model", "reinforcement", "entropy", "gravity", "conjecture",
]


def normalize(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def fetch_group(opener: urllib.request.OpenerDirector, query: str, limit: int, retries: int = 3) -> list[dict]:
    params = urllib.parse.urlencode({
        "search_query": query,
        "start": 0,
        "max_results": limit,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    })
    url = "https://export.arxiv.org/api/query?" + params
    payload = b""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "JIXIA-arxiv-digest/1.0"})
            with opener.open(request, timeout=40) as response:
                payload = response.read()
            break
        except Exception as error:  # noqa: BLE001
            last_error = error
            if attempt < retries:
                wait = 8.0 * attempt
                if isinstance(error, urllib.error.HTTPError) and error.code in (429, 503):
                    wait = max(wait, 20.0 * attempt)
                print(f"  fetch retry {attempt} in {wait:.0f}s: {error}", file=sys.stderr)
                time.sleep(min(wait, 120.0))
    else:
        raise RuntimeError(f"fetch failed: {last_error}")
    root = ET.fromstring(payload)
    items = []
    for entry in root.findall("a:entry", NS):
        raw_id = normalize(entry.findtext("a:id", default="", namespaces=NS))
        arxiv_id = raw_id.rsplit("/abs/", 1)[-1]
        arxiv_id = re.sub(r"v\d+$", "", arxiv_id)
        title = normalize(entry.findtext("a:title", default="", namespaces=NS))
        summary = normalize(entry.findtext("a:summary", default="", namespaces=NS))
        published = normalize(entry.findtext("a:published", default="", namespaces=NS))
        updated = normalize(entry.findtext("a:updated", default="", namespaces=NS))
        authors = [
            normalize(node.findtext("a:name", default="", namespaces=NS))
            for node in entry.findall("a:author", NS)
        ]
        categories = [
            node.attrib.get("term", "")
            for node in entry.findall("a:category", NS)
        ]
        primary = entry.find("arxiv:primary_category", NS)
        items.append({
            "id": arxiv_id,
            "title": title,
            "summary": summary,
            "published": published,
            "updated": updated,
            "authors": authors,
            "categories": categories,
            "primary": primary.attrib.get("term", "") if primary is not None else (categories[0] if categories else ""),
            "comment": normalize(entry.findtext("arxiv:comment", default="", namespaces=NS)),
            "url": f"https://arxiv.org/abs/{arxiv_id}",
        })
    return items


def score(item: dict) -> float:
    text = (item["title"] + " " + item["summary"]).lower()
    keyword_score = sum(3.0 for term in HOT_TERMS if term in text)
    try:
        published = datetime.fromisoformat(item["published"].replace("Z", "+00:00"))
        hours = (datetime.now(timezone.utc) - published).total_seconds() / 3600
    except ValueError:
        hours = 999
    recency = max(0.0, 12.0 - hours / 12.0)
    crosslist = max(0, len(item["categories"]) - 1) * 1.5
    return keyword_score + recency + crosslist


def select(pool: list[dict], count: int) -> list[dict]:
    seen = set()
    ranked = []
    for item in pool:
        if item["id"] in seen:
            continue
        seen.add(item["id"])
        item["score"] = round(score(item), 2)
        ranked.append(item)
    ranked.sort(key=lambda item: (item["score"], item["published"]), reverse=True)
    chosen = ranked[:count]
    # Keep a stable display order: newest first inside the chosen set.
    chosen.sort(key=lambda item: item["published"], reverse=True)
    return chosen


def main() -> int:
    parser = argparse.ArgumentParser(description="fetch and select arXiv papers")
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--per-group", type=int, default=5)
    parser.add_argument("--pool", type=int, default=40)
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    groups: dict[str, list[dict]] = {}
    selected: list[dict] = []
    for group, query in GROUPS.items():
        print(f"fetch {group} ...", file=sys.stderr)
        pool: list[dict] = []
        for round_no in range(1, 4):
            try:
                pool = fetch_group(opener, query, args.pool)
                if pool:
                    break
            except Exception as error:  # noqa: BLE001
                print(f"  {group} attempt {round_no} failed: {error}", file=sys.stderr)
            if round_no < 3:
                wait = 45 * round_no
                print(f"  {group}: wait {wait}s before retry", file=sys.stderr)
                time.sleep(wait)
        chosen = select(pool, GROUP_COUNTS.get(group, args.per_group))
        for item in chosen:
            item["group"] = group
        groups[group] = chosen
        selected.extend(chosen)
        print(f"  {group}: {len(pool)} fetched, {len(chosen)} selected", file=sys.stderr)
        time.sleep(3.0)

    selected.sort(key=lambda item: (item["group"], item["published"]), reverse=True)
    DATA.mkdir(parents=True, exist_ok=True)
    out = DATA / f"papers-{args.date}.json"
    out.write_text(
        json.dumps({
            "date": args.date,
            "generatedAt": datetime.now().isoformat(timespec="seconds"),
            "pool": args.pool,
            "perGroup": args.per_group,
            "groups": groups,
            "selected": selected,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"wrote {out} ({len(selected)} papers)")
    for item in selected:
        print(f"[{item['group']}] {item['id']}  {item['title'][:96]}  score={item['score']}")
    return 0 if selected else 1


if __name__ == "__main__":
    raise SystemExit(main())
