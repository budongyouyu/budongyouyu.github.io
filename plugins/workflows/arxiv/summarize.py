#!/usr/bin/env python3
"""arXiv 每日导读 · 中文精读自动生成（20 篇 + headline/overview/observations）。

默认调用 OpenAI 兼容接口（如 DeepSeek）：
    ARXIV_LLM_API_KEY       API key（必须；没有则直接写兜底版本）
    ARXIV_LLM_BASE_URL      默认 https://api.deepseek.com
    ARXIV_LLM_MODEL         默认 deepseek-chat

注：GitHub Models（models.github.ai）已于 2026-07-30 退役，现在对任何请求都只返回
"OK"，所以这里不再默认使用它；检测到该域名会直接走兜底摘要。

如果模型调用失败，脚本不会让工作流中断：会写出一个基于原标题/摘要的兜底版本
（标记 auto=true），保证当天仍能发布与推送。用 --force 可强制重新生成。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"

SYSTEM = (
    "你是严谨的学术研究助理，擅长把 arXiv 论文的标题与摘要整理成通俗、克制的中文导读。"
    "只依据给定的标题和摘要，不编造实验、数字或结论；摘要里没有的细节不要补。"
)


def env(name: str, default: str = "") -> str:
    value = os.environ.get(name, "")
    return value if value else default


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def build_prompt(selected: list[dict], include_meta: bool = True) -> str:
    lines = []
    for index, item in enumerate(selected, 1):
        abstract = re.sub(r"\s+", " ", str(item.get("summary", ""))).strip()
        if len(abstract) > 1600:
            abstract = abstract[:1600] + " ..."
        lines.append(
            f"[{index}] id={item.get('id')} group={item.get('group')} primary={item.get('primary')}\n"
            f"title: {item.get('title')}\nabstract: {abstract}\n"
        )
    topic = "数学、理论物理与量化经济"
    if include_meta:
        intro = (
            f"下面是今天从 arXiv {topic}新投稿中选出的 {len(selected)} 篇论文（标题 + 摘要）。\n"
            "请为每篇写中文精读，并写今日头条、今日总览和 3 条观察。\n\n"
            "严格输出一个 JSON 对象（不要 Markdown 代码块、不要任何额外文字），结构如下：\n"
            '{\n'
            '  "headline": "一句不超过 30 字的中文标题",\n'
            '  "overview": "2-3 句中文总览",\n'
            '  "observations": ["观察 1", "观察 2", "观察 3"],\n'
            '  "papers": {\n'
            '    "<arxiv id>": {\n'
            '      "titleZh": "中文标题",\n'
            '      "why": "2-3 句通俗解释为什么值得读",\n'
            '      "points": ["核心贡献 1", "核心贡献 2", "核心贡献 3"],\n'
            '      "keywords": ["关键词 1", "关键词 2", "关键词 3"]\n'
            "    }\n"
            "  }\n"
            "}\n\n论文列表：\n"
        )
    else:
        intro = (
            f"下面是今天从 arXiv {topic}新投稿中选出的 {len(selected)} 篇论文（标题 + 摘要）。\n"
            "请为每篇写中文精读（titleZh / why / points / keywords）。\n\n"
            "严格输出一个 JSON 对象（不要 Markdown 代码块、不要任何额外文字），结构如下：\n"
            '{\n'
            '  "papers": {\n'
            '    "<arxiv id>": {\n'
            '      "titleZh": "中文标题",\n'
            '      "why": "2-3 句通俗解释为什么值得读",\n'
            '      "points": ["核心贡献 1", "核心贡献 2", "核心贡献 3"],\n'
            '      "keywords": ["关键词 1", "关键词 2", "关键词 3"]\n'
            "    }\n"
            "  }\n"
            "}\n\n论文列表：\n"
        )
    return intro + "\n".join(lines)


def build_meta_prompt(selected: list[dict], papers: dict) -> str:
    lines = []
    for index, item in enumerate(selected, 1):
        pid = str(item.get("id"))
        zh = papers.get(pid) or {}
        lines.append(f"[{index}] {item.get('group')}｜{zh.get('titleZh') or item.get('title')}")
    return (
        f"下面是今天从 arXiv 数学、理论物理与量化经济新投稿中选出的 {len(selected)} 篇论文的中文标题。\n"
        "请写今日头条（headline，不超过 30 字）、今日总览（overview，2-3 句）和 3 条观察（observations）。\n"
        "严格输出一个 JSON 对象（不要 Markdown 代码块、不要任何额外文字）：\n"
        '{"headline": "...", "overview": "...", "observations": ["...", "...", "..."]}\n\n'
        "论文列表：\n" + "\n".join(lines)
    )


def fallback(papers: dict, reason: str) -> dict:
    selected = papers.get("selected") or []
    out = {
        "auto": True,
        "autoReason": reason,
        "headline": "arXiv 今日精选：自动摘要模式",
        "overview": (
            f"今天选出 {len(selected)} 篇数学、理论物理与量化经济新投稿。中文精读模型本次未成功调用（{reason}），"
            "这里仅保留原文标题与摘要要点，供快速浏览。"
        ),
        "observations": ["本篇为自动兜底版本，未经过模型润色；可稍后重新运行生成完整中文精读。"],
        "papers": {},
    }
    for item in selected:
        abstract = re.sub(r"\s+", " ", str(item.get("summary", ""))).strip()
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", abstract) if s.strip()]
        out["papers"][str(item.get("id"))] = {
            "titleZh": str(item.get("title", "")),
            "why": (sentences[0] if sentences else abstract[:200]),
            "points": sentences[:3] or [abstract[:200]],
            "keywords": [str(item.get("primary") or "arXiv")],
        }
    return out


def normalize(payload: dict, papers: dict) -> dict:
    selected = papers.get("selected") or []
    result = {
        "headline": str(payload.get("headline") or "").strip(),
        "overview": str(payload.get("overview") or "").strip(),
        "observations": [str(x).strip() for x in (payload.get("observations") or []) if str(x).strip()],
        "papers": {},
    }
    got = payload.get("papers") or {}
    for item in selected:
        pid = str(item.get("id"))
        zh = got.get(pid) or got.get(item.get("id")) or {}
        title_zh = str(zh.get("titleZh") or "").strip() or str(item.get("title", ""))
        why = str(zh.get("why") or "").strip()
        points = zh.get("points") or []
        if isinstance(points, str):
            points = [points]
        points = [str(p).strip() for p in points if str(p).strip()]
        keywords = zh.get("keywords") or []
        if isinstance(keywords, str):
            keywords = [keywords]
        keywords = [str(k).strip() for k in keywords if str(k).strip()]
        if not why:
            why = re.sub(r"\s+", " ", str(item.get("summary", "")))[:200]
        if not points:
            points = [why]
        result["papers"][pid] = {
            "titleZh": title_zh,
            "why": why,
            "points": points[:4],
            "keywords": keywords[:5] or [str(item.get("primary") or "arXiv")],
        }
    return result


def call_llm(prompt: str, api_key: str, base_url: str, model: str, max_tokens: int = 4096) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.4,
        "max_tokens": max_tokens,
    }
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "JIXIA-arxiv/1.0",
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=180) as response:
        payload = json.loads(response.read().decode("utf-8", "replace"))
    return payload["choices"][0]["message"]["content"]


def extract_json(text: str) -> dict:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型返回里没有 JSON 对象")
    return json.loads(cleaned[start : end + 1])


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 arXiv 每日导读的中文精读 JSON")
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--papers", default="")
    parser.add_argument("--output", default="")
    parser.add_argument("--model", default=env("ARXIV_LLM_MODEL", "deepseek-chat"))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    papers_path = Path(args.papers) if args.papers else DATA / f"papers-{args.date}.json"
    out_path = Path(args.output) if args.output else DATA / f"summaries-{args.date}.json"
    papers = read_json(papers_path)
    if not papers or not papers.get("selected"):
        print(f"[summarize] 缺少论文数据: {papers_path}", file=sys.stderr)
        return 2
    selected = papers["selected"]
    api_key = env("ARXIV_LLM_API_KEY")
    base_url = env("ARXIV_LLM_BASE_URL", "https://api.deepseek.com")
    if out_path.exists() and not args.force:
        existing = read_json(out_path, {}) or {}
        wanted = {str(item.get("id")) for item in selected}
        have = set((existing.get("papers") or {}).keys())
        stale = not wanted.issubset(have)
        upgradeable = existing.get("auto") is True and bool(api_key) and "models.github.ai" not in base_url
        if not (upgradeable or stale):
            print(f"[summarize] 已存在 {out_path.name}，跳过（加 --force 可重新生成）")
            return 0
        print("[summarize] 现有摘要与当前论文集合不一致或仍是兜底版本，重新生成")
    if "models.github.ai" in base_url:
        result = fallback(papers, "GitHub Models 已于 2026-07-30 退役")
        result["date"] = args.date
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[summarize] GitHub Models 已退役，写出兜底版本: {out_path}", file=sys.stderr)
        return 0
    if not api_key:
        result = fallback(papers, "没有可用的模型凭据（未配置 ARXIV_LLM_API_KEY）")
        result["date"] = args.date
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[summarize] 未配置模型凭据，写出兜底版本: {out_path}")
        return 0

    try:
        order = {"Math": 0, "Physics": 1, "Econ": 2}
        ordered = sorted(selected, key=lambda item: (order.get(item.get("group"), 9), item.get("published", "")))
        merged_papers: dict = {}
        chunks = [ordered[i : i + 10] for i in range(0, len(ordered), 10)] or [ordered]
        for index, chunk in enumerate(chunks, 1):
            print(f"[summarize] 模型 {args.model} 生成第 {index}/{len(chunks)} 批（{len(chunk)} 篇）")
            raw = call_llm(build_prompt(chunk, include_meta=False), api_key, base_url, args.model)
            payload = extract_json(raw)
            merged_papers.update(normalize(payload, {"selected": chunk})["papers"])
        meta: dict = {}
        try:
            raw_meta = call_llm(build_meta_prompt(selected, merged_papers), api_key, base_url, args.model, max_tokens=800)
            meta = extract_json(raw_meta)
        except (urllib.error.URLError, json.JSONDecodeError, KeyError, ValueError) as meta_error:
            print(f"[summarize] 头条/总览生成失败（{meta_error}），使用默认文案", file=sys.stderr)
            meta = fallback(papers, "meta fallback")
        result = {
            "headline": str(meta.get("headline") or "").strip(),
            "overview": str(meta.get("overview") or "").strip(),
            "observations": [str(x).strip() for x in (meta.get("observations") or []) if str(x).strip()],
            "papers": merged_papers,
        }
        missing = [key for key in ("headline", "overview", "observations") if not result.get(key)]
        if missing:
            raise ValueError("模型输出缺少字段: " + ", ".join(missing))
        result["date"] = args.date
        result["model"] = args.model
        print(f"[summarize] 模型 {args.model} 生成成功")
    except (urllib.error.URLError, json.JSONDecodeError, KeyError, ValueError) as error:
        print(f"[summarize] 模型调用失败（{error}），改用兜底摘要", file=sys.stderr)
        result = fallback(papers, f"模型调用失败: {error}")
        result["date"] = args.date

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[summarize] 已写入 {out_path}（auto={result.get('auto', False)}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
