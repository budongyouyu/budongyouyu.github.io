#!/usr/bin/env python3
"""研究热度数据分析 · 以当日为节点。

Uses the arXiv API's `opensearch:totalResults` as a cheap, reproducible proxy for
field volume. For each field it compares three windows (today, last 7 days,
previous 7 days) against the corresponding all-arXiv totals, then reports the
7-day share and its momentum.

This is an attention/volume indicator, not a quality ranking. Cross-listed
papers are counted in every `cat:` query, so field shares overlap.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
REPORTS = HERE / "reports"
CHARTS = HERE / "assets"
FIELDS_PATH = HERE / "fields.json"

OPENSEARCH = "{http://a9.com/-/spec/opensearch/1.1/}totalResults"
INK = "#e7eef8"
MUTED = "#7f8d9f"
FAINT = "#4e5b6c"
PAPER = "#080d15"
LINE = "#1c2836"
ACCENT = "#4da3ff"
GREEN = "#7cf5e0"
WARM = "#ffb86b"


def date_key(value: date) -> str:
    return value.strftime("%Y%m%d")


def arxiv_count(opener: urllib.request.OpenerDirector, query: str, start: date, end: date, retries: int = 4) -> int | None:
    window = f"[{date_key(start)}0000 TO {date_key(end)}2359]"
    search = f"({query}) AND submittedDate:{window}" if query else f"submittedDate:{window}"
    params = urllib.parse.urlencode({
        "search_query": search,
        "start": 0,
        "max_results": 1,
    })
    url = "https://export.arxiv.org/api/query?" + params
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "JIXIA-arxiv-heat/1.0"})
            with opener.open(request, timeout=30) as response:
                payload = response.read()
            root = ET.fromstring(payload)
            node = root.find(OPENSEARCH)
            if node is None or node.text is None:
                raise RuntimeError("missing opensearch:totalResults")
            return int(node.text)
        except Exception as error:  # noqa: BLE001
            last_error = error
            if attempt < retries:
                # 429 / 503: 礼貌退避（优先尊重 Retry-After），其余错误短退避
                wait = 5.0 * attempt
                if isinstance(error, urllib.error.HTTPError):
                    retry_after = error.headers.get("Retry-After") if error.headers else None
                    if error.code in (429, 503):
                        wait = max(wait * 2, 10.0 * attempt)
                    if retry_after and retry_after.isdigit():
                        wait = max(wait, float(retry_after))
                print(f"  retry {attempt} in {wait:.0f}s: {error}", file=sys.stderr)
                time.sleep(min(wait, 120.0))
    print(f"  count failed: {query[:60]}... ({last_error})", file=sys.stderr)
    return None


def pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value * 100:,.{digits}f}%"


def pct_change(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value * 100:+,.{digits}f}%"


def label_for(momentum: float | None) -> tuple[str, str]:
    if momentum is None:
        return "新样本", "new"
    if momentum >= 0.05:
        return "升温", "up"
    if momentum <= -0.05:
        return "降温", "down"
    return "平稳", "flat"


def make_chart(post_date: str, rows: list[dict[str, Any]], node_date: str | None = None) -> Path:
    node_label = node_date or post_date
    CHARTS.mkdir(parents=True, exist_ok=True)
    width = 760
    row_h = 54
    top = 96
    height = top + row_h * len(rows) + 48
    left = 170
    right = 700
    max_share = max([row["share7"] or 0 for row in rows] + [0.01])
    color_for = {"up": GREEN, "down": "#ff8fab", "flat": ACCENT, "new": WARM}
    body = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">',
        "<defs>",
        '<pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse">',
        f'<path d="M40 0H0V40" fill="none" stroke="{LINE}" stroke-width=".7" opacity=".55"/>',
        "</pattern>",
        "</defs>",
        f'<rect width="{width}" height="{height}" fill="{PAPER}"/>',
        f'<rect width="{width}" height="{height}" fill="url(#grid)"/>',
        f'<text x="34" y="42" font-family="Consolas, monospace" font-size="9" letter-spacing="3" fill="{INK}" opacity=".6">RESEARCH HEAT / 7-DAY SHARE</text>',
        f'<text x="726" y="42" text-anchor="end" font-family="Consolas, monospace" font-size="9" letter-spacing="2" fill="{MUTED}">{html.escape(node_label)}</text>',
        f'<text x="34" y="68" font-family="Georgia, serif" font-size="17" fill="{INK}">各领域近 7 日投稿占比与动量</text>',
    ]
    for index, row in enumerate(rows):
        y = top + index * row_h
        share = row["share7"] or 0.0
        bar_w = (right - left) * share / max_share
        color = color_for.get(row["labelKey"], ACCENT)
        body.append(f'<text x="{left - 14}" y="{y + 17}" text-anchor="end" font-family="PingFang SC, Microsoft YaHei, sans-serif" font-size="11" fill="{INK}">{html.escape(row["name"])}</text>')
        body.append(f'<rect x="{left}" y="{y + 4}" width="{right - left}" height="18" fill="{LINE}" opacity=".35"/>')
        body.append(f'<rect x="{left}" y="{y + 4}" width="{bar_w:.1f}" height="18" fill="{color}" opacity=".82"/>')
        body.append(f'<text x="{left + bar_w + 8}" y="{y + 17}" font-family="Consolas, monospace" font-size="9" fill="{MUTED}">{pct(row["share7"], 1)}</text>')
        body.append(f'<text x="{right}" y="{y + 17}" text-anchor="end" font-family="Consolas, monospace" font-size="9" fill="{color}">{pct_change(row["momentum"])} / {html.escape(row["label"])}</text>')
        body.append(f'<text x="{left}" y="{y + 35}" font-family="Consolas, monospace" font-size="8" fill="{FAINT}">today {row["countToday"] if row["countToday"] is not None else "—"} · 7d {row["count7"] if row["count7"] is not None else "—"} · prev7 {row["countPrev7"] if row["countPrev7"] is not None else "—"}</text>')
    body.append("</svg>")
    path = CHARTS / f"heat-{post_date}.svg"
    path.write_text("\n".join(body) + "\n", encoding="utf-8")
    return path


def make_markdown(post_date: str, rows: list[dict[str, Any]], totals: dict[str, Any], node_date: str | None = None) -> str:
    node = node_date or post_date
    lines = [f"# {node} 研究热度日报", ""]
    lines.append(f"- 报告日期：{post_date}；数据节点：{node}（最近有提交的日期）")
    lines.append(f"- 数据源：arXiv API（`submittedDate` + `opensearch:totalResults`）")
    lines.append(f"- 口径：按 `cat:` 查询统计，交叉列表会重复计入；占比是相对同期 arXiv 全部投稿")
    lines.append(f"- 节点日全站：{totals.get('today') or '—'} 篇；近 7 日：{totals.get('last7') or '—'} 篇；前 7 日：{totals.get('prev7') or '—'} 篇")
    lines.append("")
    lines.append("| 领域 | 节点日 | 近 7 日 | 前 7 日 | 7 日占比 | 动量 | 温度 |")
    lines.append("|---|---:|---:|---:|---:|---:|---|")
    for row in rows:
        lines.append(
            f"| {row['name']} | {row['countToday'] if row['countToday'] is not None else '—'} | "
            f"{row['count7'] if row['count7'] is not None else '—'} | "
            f"{row['countPrev7'] if row['countPrev7'] is not None else '—'} | "
            f"{pct(row['share7'])} | {pct_change(row['momentum'])} | {row['label']} |"
        )
    lines.append("")
    lines.append(f"![研究热度](assets/heat-{post_date}.svg)")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="arXiv research heat snapshot")
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--delay", type=float, default=3.0, help="polite delay between API calls")
    parser.add_argument("--offline", action="store_true", help="use the existing heat JSON")
    parser.add_argument("--reuse", action="store_true", help="reuse the existing snapshot and only re-render")
    args = parser.parse_args()

    out_path = DATA / f"heat-{args.date}.json"
    if args.reuse:
        if not out_path.exists():
            print(f"no snapshot: {out_path}", file=sys.stderr)
            return 2
        data = json.loads(out_path.read_text(encoding="utf-8"))
        rows = data["fields"]
        for row in rows:
            row["label"], row["labelKey"] = label_for(row.get("momentum"))
        chart_path = make_chart(args.date, rows, data.get("nodeDate"))
        REPORTS.mkdir(parents=True, exist_ok=True)
        report_path = REPORTS / f"heat-{args.date}.md"
        report_path.write_text(make_markdown(args.date, rows, data.get("totals") or {}, data.get("nodeDate")), encoding="utf-8")
        data["fields"] = rows
        out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"date": args.date, "nodeDate": data.get("nodeDate"), "fields": len(rows), "chart": str(chart_path), "report": str(report_path)}, ensure_ascii=False))
        return 0
    if args.offline:
        if not out_path.exists():
            print(f"no snapshot: {out_path}", file=sys.stderr)
            return 2
        data = json.loads(out_path.read_text(encoding="utf-8"))
        print(json.dumps({"date": data["date"], "fields": len(data["fields"])}, ensure_ascii=False))
        return 0

    day = date.fromisoformat(args.date)
    fields = json.loads(FIELDS_PATH.read_text(encoding="utf-8"))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    print("locating latest active submission day ...", file=sys.stderr)
    node = day
    totals = {}
    initial = arxiv_count(opener, "", day, day)
    time.sleep(args.delay + random.uniform(0.0, 1.5))
    if initial:
        totals["today"] = initial
    else:
        totals["today"] = 0
        for offset in range(1, 8):
            probe = day - timedelta(days=offset)
            count = arxiv_count(opener, "", probe, probe)
            time.sleep(args.delay + random.uniform(0.0, 1.5))
            print(f"  probe {probe.isoformat()}: {count}", file=sys.stderr)
            if count:
                node = probe
                totals["today"] = count
                break
    print(f"  node={node.isoformat()} total={totals['today']}", file=sys.stderr)

    last7 = (node - timedelta(days=6), node)
    prev7 = (node - timedelta(days=13), node - timedelta(days=7))
    for key, (start, end) in (("last7", last7), ("prev7", prev7)):
        totals[key] = arxiv_count(opener, "", start, end)
        print(f"  total {key}: {totals[key]}", file=sys.stderr)
        time.sleep(args.delay + random.uniform(0.0, 1.5))

    rows = []
    for field in fields:
        counts = {}
        for key, (start, end) in (("node", (node, node)), ("last7", last7), ("prev7", prev7)):
            counts[key] = arxiv_count(opener, field["query"], start, end)
            print(f"  {field['name']} {key}: {counts[key]}", file=sys.stderr)
            time.sleep(args.delay + random.uniform(0.0, 1.5))
        share7 = counts["last7"] / totals["last7"] if counts["last7"] is not None and totals["last7"] else None
        share_prev = counts["prev7"] / totals["prev7"] if counts["prev7"] is not None and totals["prev7"] else None
        momentum = (share7 / share_prev - 1.0) if share7 is not None and share_prev not in (None, 0) else None
        growth = None
        if counts["last7"] is not None and counts["prev7"] not in (None, 0):
            growth = counts["last7"] / counts["prev7"] - 1.0
        label, label_key = label_for(momentum)
        if counts["last7"] is None or counts["prev7"] is None:
            label, label_key = "—", "unknown"
        rows.append({
            "key": field["key"],
            "name": field["name"],
            "query": field["query"],
            "countToday": counts["node"],
            "count7": counts["last7"],
            "countPrev7": counts["prev7"],
            "share7": share7,
            "sharePrev7": share_prev,
            "momentum": momentum,
            "growth": growth,
            "label": label,
            "labelKey": label_key,
        })

    rows.sort(key=lambda row: row["share7"] if row["share7"] is not None else -1, reverse=True)
    DATA.mkdir(parents=True, exist_ok=True)
    out = {
        "date": args.date,
        "nodeDate": node.isoformat(),
        "generatedAt": datetime.now().isoformat(timespec="seconds"),
        "windows": {
            "node": node.isoformat(),
            "last7": [last7[0].isoformat(), last7[1].isoformat()],
            "prev7": [prev7[0].isoformat(), prev7[1].isoformat()],
        },
        "totals": totals,
        "fields": rows,
    }
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    chart_path = make_chart(args.date, rows, node.isoformat())
    REPORTS.mkdir(parents=True, exist_ok=True)
    report_path = REPORTS / f"heat-{args.date}.md"
    report_path.write_text(make_markdown(args.date, rows, totals, node.isoformat()), encoding="utf-8")
    print(json.dumps({"date": args.date, "nodeDate": node.isoformat(), "fields": len(rows), "chart": str(chart_path), "report": str(report_path)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
