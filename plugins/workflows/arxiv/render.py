#!/usr/bin/env python3
"""arXiv 研究热度与每日精读 · 渲染与发布。

Inputs (all inside this plugin):
  - data/heat-YYYY-MM-DD.json       (field volume + momentum, from heat.py)
  - data/papers-YYYY-MM-DD.json     (20 math/physics/econ papers, from fetch.py)
  - data/summaries-YYYY-MM-DD.json  (Chinese editorial summaries, from the digest step)

The heat report is aggregate data; the ten summaries are the only deep reads.
Other fetched papers stay in the statistics and are not individually summarized.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
HEAT_DATA = HERE / "data"
HEAT_ASSETS = HERE / "assets"
DRAFTS = HERE / "outbox" / "_drafts"
OUTBOX = HERE / "outbox"

GROUPS = [("Math", "数学"), ("Physics", "理论物理"), ("Econ", "量化经济")]
GROUP_LABEL = dict(GROUPS)
TABLE_LABEL = {"Math": "数学", "Physics": "物理", "Econ": "量化经济"}
GROUP_ORDER = [key for key, _ in GROUPS]
EXPECTED_COUNTS = {"Math": 5, "Physics": 5, "Econ": 10}
TOTAL_PAPERS = sum(EXPECTED_COUNTS.values())
INK = "#e7eef8"
MUTED = "#7f8d9f"
FAINT = "#4e5b6c"
PAPER = "#080d15"
LINE = "#1c2836"
ACCENT = "#4da3ff"
GREEN = "#7cf5e0"


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def yaml_string(value: str) -> str:
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def cell(value: str) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def table(headers: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(cell(value) for value in row) + " |")
    return "\n".join(lines)


def first_sentence(text: str, limit: int = 72) -> str:
    sentence = text.split("。")[0].strip()
    if sentence and not sentence.endswith("。"):
        sentence += "。"
    if len(sentence) > limit:
        sentence = sentence[: limit - 1].rstrip("，、；：") + "…"
    return sentence


def teaser(text: str, limit: int = 68) -> str:
    sentences = [part for part in re.split(r"(?<=。)", text) if part.strip()]
    out = ""
    for sentence in sentences:
        if out and len(out) + len(sentence) > limit:
            break
        out += sentence
        if len(out) >= limit:
            break
    out = out.strip()
    if len(out) > limit:
        out = out[: limit - 1].rstrip("，、；：") + "…"
    return out or first_sentence(text, limit)


def authors_line(authors: list[str]) -> str:
    if not authors:
        return "—"
    if len(authors) <= 4:
        return "、".join(authors)
    return "、".join(authors[:4]) + f" 等 {len(authors)} 人"


def pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value * 100:,.{digits}f}%"


def pct_change(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value * 100:+,.{digits}f}%"


def shown(value) -> str:
    """表格单元格：None / 缺失统一显示为 —（API 被限流时某些计数会是 None）。"""
    return "—" if value is None else str(value)


def make_cover(post_date: str, assets_dir: Path) -> Path:
    assets_dir.mkdir(parents=True, exist_ok=True)
    nodes = [
        (128, 150), (206, 118), (286, 168), (356, 116), (438, 152), (512, 118),
        (146, 258), (226, 300), (306, 248), (386, 296), (466, 250), (532, 300),
    ]
    links = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (0, 6), (6, 7), (7, 8), (2, 8), (8, 9), (9, 10), (4, 10), (10, 11), (5, 11)]
    lines = "\n".join(
        f'<line x1="{nodes[a][0]}" y1="{nodes[a][1]}" x2="{nodes[b][0]}" y2="{nodes[b][1]}" stroke="{GREEN}" stroke-width=".8" opacity=".32"/>'
        for a, b in links
    )
    dots = "\n".join(
        f'<circle cx="{x}" cy="{y}" r="{5 if i == 9 else 2.6}" fill="{ACCENT if i == 9 else GREEN}" opacity="{1 if i == 9 else .75}"/>'
        + (f'<circle cx="{x}" cy="{y}" r="12" fill="none" stroke="{ACCENT}" stroke-width=".8" opacity=".6"/>' if i == 9 else "")
        for i, (x, y) in enumerate(nodes)
    )
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 440" width="640" height="440" role="img">
  <defs>
    <pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse">
      <path d="M40 0H0V40" fill="none" stroke="{LINE}" stroke-width=".7" opacity=".55"/>
    </pattern>
    <radialGradient id="glow" cx="50%" cy="50%" r="50%">
      <stop offset="0" stop-color="{ACCENT}" stop-opacity=".18"/>
      <stop offset="1" stop-color="{ACCENT}" stop-opacity="0"/>
    </radialGradient>
  </defs>
  <rect width="640" height="440" fill="{PAPER}"/>
  <rect width="640" height="440" fill="url(#grid)"/>
  <circle cx="330" cy="208" r="170" fill="url(#glow)"/>
  <text x="34" y="44" font-family="Consolas, monospace" font-size="9" letter-spacing="3.4" fill="{INK}" opacity=".55">ARXIV / RESEARCH HEAT</text>
  <text x="606" y="44" text-anchor="end" font-family="Consolas, monospace" font-size="9" letter-spacing="2" fill="{MUTED}">{post_date}</text>
  {lines}
  {dots}
  <circle cx="330" cy="208" r="150" fill="none" stroke="{LINE}" stroke-width=".8" opacity=".7"/>
  <circle cx="330" cy="208" r="196" fill="none" stroke="{LINE}" stroke-width=".6" stroke-dasharray="2 8" opacity=".5"/>
  <text x="46" y="386" font-family="Georgia, serif" font-size="30" fill="{INK}">arXiv Daily</text>
  <text x="594" y="386" text-anchor="end" font-family="Consolas, monospace" font-size="9" letter-spacing="2.4" fill="{GREEN}">20 PAPERS</text>
  <text x="594" y="410" text-anchor="end" font-family="Consolas, monospace" font-size="8" letter-spacing="2.6" fill="{INK}" opacity=".38">JIXIA / MATH · THEORY · ECON</text>
</svg>
'''
    path = assets_dir / "cover.svg"
    path.write_text(svg, encoding="utf-8")
    return path


def render(post_date: str, papers: dict, summaries: dict, heat: dict, asset_base: str, cover_url: str) -> str:
    selected = papers.get("selected") or []
    by_group: dict[str, list[dict]] = {key: [] for key in GROUP_ORDER}
    for item in selected:
        if item.get("group") in by_group:
            by_group[item["group"]].append(item)
    for items in by_group.values():
        items.sort(key=lambda item: item.get("published", ""), reverse=True)
    ordered = [item for key in GROUP_ORDER for item in by_group[key]]

    summary_map = summaries.get("papers") or {}
    missing = [item["id"] for item in ordered if item["id"] not in summary_map]
    if missing:
        raise RuntimeError("missing Chinese summaries for: " + ", ".join(missing))

    counts = {key: len(by_group[key]) for key in GROUP_ORDER}
    headline = summaries.get("headline") or "研究热度与今日精读"
    overview = summaries.get("overview") or ""
    node_date = heat.get("nodeDate") or post_date
    title = f"{post_date} arXiv 研究热度与论文导读｜{headline}"
    summary = f"数据节点 {node_date}：一份研究热度报表 + {len(ordered)} 篇数学/理论物理/量化经济精读。{headline}。{first_sentence(overview, 88)}"
    total_fetched = papers.get("pool") or papers.get("perGroup") or 40

    lines: list[str] = []
    lines.append("---")
    lines.append(f"title: {yaml_string(title)}")
    lines.append(f"date: {post_date}")
    lines.append("category: arxiv")
    lines.append("tags: [arXiv, 研究热度, 数学, 理论物理, 量化经济, 论文导读]")
    lines.append(f"summary: {yaml_string(summary)}")
    lines.append(f"cover: {cover_url}")
    lines.append(f"papers: {len(ordered)}")
    lines.append(f"heat_node: {node_date}")
    lines.append("sources: [arXiv]")
    lines.append("---")
    lines.append("")
    lines.append(f"> **今日导读**：{overview}")
    lines.append(">")
    lines.append(f"> {len(ordered)} 篇精读 · 数学 {counts['Math']} / 理论物理 {counts['Physics']} / 量化经济 {counts['Econ']} · 热度数据节点 {node_date}")
    lines.append("")

    lines.append("## 一、研究热度日报")
    lines.append("")
    lines.append(f"数据节点：**{node_date}**（最近有提交的日期）；近 7 日窗口与前一 7 日对比。")
    totals = heat.get("totals") or {}
    lines.append(
        f"节点日全站 {shown(totals.get('today'))} 篇；近 7 日 {shown(totals.get('last7'))} 篇；"
        f"前 7 日 {shown(totals.get('prev7'))} 篇。"
    )
    lines.append("")
    lines.append("| 领域 | 节点日 | 近 7 日 | 前 7 日 | 7 日占比 | 动量 | 温度 |")
    lines.append("|---|---:|---:|---:|---:|---:|---|")
    for field in heat.get("fields") or []:
        lines.append(
            f"| {field.get('name', '—')} | {shown(field.get('countToday'))} | {shown(field.get('count7'))} | "
            f"{shown(field.get('countPrev7'))} | {pct(field.get('share7'))} | "
            f"{pct_change(field.get('momentum'))} | {shown(field.get('label'))} |"
        )
    lines.append("")
    lines.append(f"![研究热度]({asset_base}heat-{post_date}.svg)")
    lines.append("")
    lines.append("> 口径：arXiv API `cat:` 查询 + `opensearch:totalResults`；交叉列表会重复计入，占比是相对同期全站投稿。热度是注意力指标，不是质量排名。")
    lines.append("")

    lines.append(f"## 二、今日 {len(ordered)} 篇精读")
    lines.append("")
    lines.append("### 今日速览")
    lines.append("")
    rows = []
    for index, item in enumerate(ordered, 1):
        zh = summary_map[item["id"]]
        rows.append([
            f"{index:02d}",
            TABLE_LABEL.get(item["group"], item["group"]),
            zh.get("titleZh", item["title"]),
            teaser(zh.get("why", ""), 60),
        ])
    lines.append(table(["#", "领域", "论文", "一句话"], rows))
    lines.append("")
    lines.append("---")
    lines.append("")

    for index, item in enumerate(ordered, 1):
        zh = summary_map[item["id"]]
        label = GROUP_LABEL.get(item["group"], item["group"])
        lines.append(f"### {index:02d} · {label}｜{zh.get('titleZh', item['title'])}")
        lines.append("")
        lines.append(f"**原题**：{item['title']}")
        lines.append("")
        lines.append(f"**作者**：{authors_line(item.get('authors') or [])}")
        lines.append("")
        lines.append(f"**arXiv**：[{item['id']}]({item['url']}) · `{item.get('primary', '')}`")
        lines.append("")
        lines.append(f"**为什么值得读**：{zh.get('why', '')}")
        lines.append("")
        lines.append("**核心贡献**")
        lines.append("")
        for point in zh.get("points") or []:
            lines.append(f"- {point}")
        lines.append("")
        keywords = " · ".join(zh.get("keywords") or [])
        if keywords:
            lines.append(f"**关键词**：{keywords}")
            lines.append("")
        if index != len(ordered):
            lines.append("---")
            lines.append("")

    lines.append("## 三、今日观察")
    lines.append("")
    for observation in summaries.get("observations") or []:
        lines.append(f"- {observation}")
    lines.append("")

    lines.append("## 四、其他论文（数据报表）")
    lines.append("")
    lines.append("其余抓取到的论文只进入统计与筛选，不做逐篇总结。")
    lines.append("")
    lines.append("| 组 | 抓取 | 精读 | 未逐篇总结 |")
    lines.append("|---|---:|---:|---:|")
    for key in GROUP_ORDER:
        lines.append(f"| {GROUP_LABEL[key]} | {total_fetched} | {counts[key]} | {max(0, total_fetched - counts[key])} |")
    lines.append("")
    lines.append(f"共抓取 {total_fetched * len(GROUP_ORDER)} 篇，精读 {len(ordered)} 篇。")
    lines.append("")

    lines.append("## 五、方法与边界")
    lines.append("")
    lines.append("- **热度**：arXiv API 的 `opensearch:totalResults`，分别为节点日、近 7 日、前 7 日计数；动量 = 近 7 日占比 / 前 7 日占比 − 1。")
    lines.append("- **选文**：数学 6 个分类、理论物理 3 个分类、量化经济 9 个分类（q-fin）各抓 40 篇，按关键词、时效与交叉列表评分，分别取 5 / 5 / 10 篇，共 20 篇。")
    lines.append("- **导读**：中文标题、理由与要点基于论文摘要整理，不替代原文。")
    lines.append("- **边界**：预印本未经同行评审；热度是投稿量/注意力指标，不等于重要性。")
    lines.append("")
    lines.append("> 本文仅用于学习与记录，不构成任何投资或研究建议。")
    lines.append("")
    return "\n".join(lines)


def parse_frontmatter(markdown: str) -> dict[str, Any]:
    if not markdown.startswith("---\n"):
        return {}
    end = markdown.find("\n---\n", 4)
    if end == -1:
        return {}
    data: dict[str, Any] = {}
    for line in markdown[4:end].splitlines():
        if ":" not in line:
            continue
        key, raw = line.split(":", 1)
        raw = raw.strip()
        if raw.startswith('"') and raw.endswith('"'):
            try:
                data[key] = json.loads(raw)
            except json.JSONDecodeError:
                data[key] = raw.strip('"')
        elif raw.startswith("[") and raw.endswith("]"):
            data[key] = [part.strip().strip('"') for part in raw[1:-1].split(",") if part.strip()]
        else:
            data[key] = raw
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="render the arXiv heat + digest post")
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--run-id", default=datetime.now().strftime("%Y%m%d_%H%M%S"))
    args = parser.parse_args()

    papers_path = DATA / f"papers-{args.date}.json"
    summaries_path = DATA / f"summaries-{args.date}.json"
    heat_path = HEAT_DATA / f"heat-{args.date}.json"
    for path in (papers_path, summaries_path, heat_path):
        if not path.exists():
            print(f"missing input: {path}", file=sys.stderr)
            if path == heat_path:
                print("run heat.py (or run.py) first", file=sys.stderr)
            return 2

    papers = load_json(papers_path)
    summaries = load_json(summaries_path)
    heat = load_json(heat_path)
    selected = papers.get("selected") or []
    counts = {key: sum(1 for item in selected if item.get("group") == key) for key in GROUP_ORDER}
    if len(selected) != TOTAL_PAPERS:
        print(f"expected {TOTAL_PAPERS} papers, got {len(selected)}; refusing to publish", file=sys.stderr)
        return 2
    if counts != EXPECTED_COUNTS:
        print(f"expected {EXPECTED_COUNTS}, got {counts}; refusing to publish", file=sys.stderr)
        return 2
    if not summaries.get("overview") or not summaries.get("observations"):
        print("summaries are incomplete (need overview and observations)", file=sys.stderr)
        return 2
    if not heat.get("fields"):
        print("heat report has no fields", file=sys.stderr)
        return 2

    bundle = OUTBOX / args.run_id
    assets_dir = bundle / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    asset_base = f"/assets/published/arxiv-daily/{args.date}/"
    cover_url = asset_base + "cover.svg"
    heat_chart = HEAT_ASSETS / f"heat-{args.date}.svg"
    if not heat_chart.exists():
        print(f"missing heat chart: {heat_chart}", file=sys.stderr)
        return 2

    make_cover(args.date, assets_dir)
    shutil.copy2(heat_chart, assets_dir / f"heat-{args.date}.svg")
    try:
        markdown = render(args.date, papers, summaries, heat, asset_base, cover_url)
    except RuntimeError as error:
        DRAFTS.mkdir(parents=True, exist_ok=True)
        (DRAFTS / f"arxiv-{args.date}-draft.md").write_text(f"# 导读未完成\n\n{error}\n", encoding="utf-8")
        print(str(error), file=sys.stderr)
        return 2

    post_path = bundle / "post.md"
    post_path.write_text(markdown, encoding="utf-8")
    front = parse_frontmatter(markdown)
    assets = [
        {
            "source": f"assets/{file.name}",
            "target": f"assets/published/arxiv-daily/{args.date}/{file.name}",
        }
        for file in sorted(assets_dir.iterdir())
        if file.is_file()
    ]
    manifest = {
        "schemaVersion": 1,
        "workflow": "arxiv-daily",
        "runId": args.run_id,
        "createdAt": datetime.now().isoformat(timespec="seconds"),
        "post": {
            "slug": f"arxiv-{args.date}",
            "category": "arxiv",
            "date": args.date,
            "file": f"arxiv/{args.date}.md",
            "title": front.get("title", f"{args.date} arXiv 研究热度与论文导读"),
            "summary": front.get("summary", ""),
            "tags": front.get("tags", ["arXiv"]),
            "cover": cover_url,
            "content": "post.md",
        },
        "assets": assets,
        "checks": {
            "papers": len(selected),
            "groups": counts,
            "heatNode": heat.get("nodeDate"),
            "heatFields": len(heat.get("fields") or []),
        },
    }
    (bundle / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    status_path = HERE / "status.json"
    history = []
    if status_path.exists():
        try:
            history = json.loads(status_path.read_text(encoding="utf-8")).get("history") or []
        except json.JSONDecodeError:
            history = []
    entry = {
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "ok",
        "duration": "",
        "papers": len(selected),
        "groups": counts,
        "heatNode": heat.get("nodeDate"),
        "heatFields": len(heat.get("fields") or []),
        "post": str(post_path.relative_to(HERE)).replace("\\", "/"),
        "bundle": str(bundle.relative_to(HERE)).replace("\\", "/"),
        "runId": args.run_id,
        "headline": summaries.get("headline", ""),
    }
    history = [entry, *[item for item in history if item.get("runId") != args.run_id]][:20]
    status_path.write_text(
        json.dumps({"lastRun": entry, "history": history, "updatedAt": datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(entry, ensure_ascii=False))
    print(f"bundle: {bundle}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
