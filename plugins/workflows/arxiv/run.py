#!/usr/bin/env python3
"""arXiv 研究热度与每日精读 · 一体化编排（唯一 Python 入口）。

    python run.py [--date YYYY-MM-DD] [--no-heat] [--no-fetch]
                  [--heat-offline] [--heat-reuse]

四个阶段（前一阶段失败时按注释降级或中止）：

  1. heat    研究热度快照   heat.py   -> data/heat-<date>.json
                                        assets/heat-<date>.svg
                                        reports/heat-<date>.md
  2. fetch   采集 + 初筛     fetch.py  -> data/papers-<date>.json（各抓 40 篇，分别选 5 / 5 / 10 篇（共 20 篇））
  3. digest  中文精读        data/summaries-<date>.json
             该文件由「精读步骤」写入（模型/人读摘要后落盘）；缺失时本脚本会生成骨架并以
             退出码 3 停下，绝不编造内容。
  4. render  渲染发布包      render.py -> outbox/<runId>/{manifest.json, post.md, assets/}

本脚本只写插件自己目录内的文件；站点构建由 run.mjs 在成功后调用
G:\\Project\\personal-site\\scripts\\publish.mjs 完成，发布边界不在插件里。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
HEAT = HERE / "heat.py"
FETCH = HERE / "fetch.py"
RENDER = HERE / "render.py"
SUMMARIZE = HERE / "summarize.py"

EXIT_NEEDS_SUMMARIES = 3


def run_step(label: str, command: list[str], timeout: int) -> int:
    print(f"\n== {label} ==", flush=True)
    print("$ " + " ".join(command), flush=True)
    started = time.time()
    try:
        result = subprocess.run(command, cwd=str(HERE), timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f"!! {label} timed out after {timeout}s", file=sys.stderr)
        return 124
    print(f"-- {label} finished in {time.time() - started:.1f}s (exit {result.returncode})", flush=True)
    return result.returncode


def scaffold_summaries(post_date: str) -> Path:
    """生成中文精读骨架：只列 20 篇的 id / 原题，正文留空，等精读步骤填写。"""
    papers_path = DATA / f"papers-{post_date}.json"
    skeleton: dict = {
        "date": post_date,
        "headline": "",
        "overview": "",
        "observations": [],
        "papers": {},
    }
    if papers_path.exists():
        try:
            papers = json.loads(papers_path.read_text(encoding="utf-8"))
            for item in papers.get("selected") or []:
                skeleton["papers"][item["id"]] = {
                    "titleZh": "",
                    "why": "",
                    "points": [],
                    "keywords": [],
                    "originalTitle": item.get("title", ""),
                    "group": item.get("group", ""),
                }
        except (OSError, json.JSONDecodeError, KeyError):
            pass
    DATA.mkdir(parents=True, exist_ok=True)
    path = DATA / f"summaries-{post_date}.json"
    path.write_text(json.dumps(skeleton, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="arXiv 研究热度与每日精读工作流")
    parser.add_argument("--date", default=date.today().isoformat(), help="发布/数据日期 YYYY-MM-DD")
    parser.add_argument("--no-heat", action="store_true", help="跳过热度快照，使用已有 data/heat-<date>.json")
    parser.add_argument("--no-fetch", action="store_true", help="跳过采集，使用已有 data/papers-<date>.json")
    parser.add_argument("--heat-offline", action="store_true", help="热度步骤只校验已有快照，不访问 arXiv")
    parser.add_argument("--heat-reuse", action="store_true", help="热度步骤复用已有快照，只重画图与报表")
    parser.add_argument("--auto-summarize", action="store_true",
                        help="缺少 summaries 时自动调用 summarize.py（OpenAI 兼容接口）生成")
    parser.add_argument("--heat-delay", type=float, default=3.0,
                        help="热度 API 调用间的礼貌间隔秒数（GitHub Actions 建议 5）")
    args = parser.parse_args()

    started = time.time()
    post_date = args.date
    summaries_path = DATA / f"summaries-{post_date}.json"
    papers_path = DATA / f"papers-{post_date}.json"
    heat_path = DATA / f"heat-{post_date}.json"

    # 1/4 研究热度
    if not args.no_heat:
        command = [sys.executable, str(HEAT), "--date", post_date, "--delay", str(args.heat_delay)]
        if args.heat_reuse:
            command.append("--reuse")
        elif args.heat_offline:
            command.append("--offline")
        code = run_step("1/4 研究热度", command, timeout=1500)
        if code != 0:
            if heat_path.exists():
                print("!! 热度快照失败，继续使用已有 data/heat 快照", file=sys.stderr)
            else:
                print("!! 热度快照失败且没有可用的快照，终止", file=sys.stderr)
                return code
    else:
        print("1/4 研究热度：跳过（--no-heat）", flush=True)
        if not heat_path.exists():
            print(f"!! 缺少 {heat_path}，无法渲染热度报表", file=sys.stderr)
            return 2

    # 2/4 采集与初筛
    if not args.no_fetch:
        code = run_step("2/4 采集与初筛", [sys.executable, str(FETCH), "--date", post_date], timeout=1500)
        if code != 0:
            if papers_path.exists():
                print("!! 采集失败，继续使用已有 data/papers 文件", file=sys.stderr)
            else:
                print("!! 采集失败且没有可用的论文文件，终止", file=sys.stderr)
                return code
    else:
        print("2/4 采集与初筛：跳过（--no-fetch）", flush=True)
        if not papers_path.exists():
            print(f"!! 缺少 {papers_path}", file=sys.stderr)
            return 2

    # 3/4 中文精读（外部输入；--auto-summarize 时由 summarize.py 自动生成）
    if not summaries_path.exists() and args.auto_summarize:
        print("3/4 中文精读：缺失，调用 summarize.py 自动生成", flush=True)
        code = run_step("3/4 中文精读（自动生成）",
                        [sys.executable, str(SUMMARIZE), "--date", post_date], timeout=360)
        if code != 0 or not summaries_path.exists():
            print("!! 自动生成中文精读失败", file=sys.stderr)
            return code or 2
    if not summaries_path.exists():
        path = scaffold_summaries(post_date)
        print("\n3/4 中文精读：还缺 20 篇中文摘要。", file=sys.stderr)
        print(f"    已生成骨架：{path}", file=sys.stderr)
        print("    请逐篇填 titleZh / why / points / keywords，并补 headline、overview、observations，", file=sys.stderr)
        print(f"    然后重跑：node run.mjs --no-heat --no-fetch --date {post_date}", file=sys.stderr)
        return EXIT_NEEDS_SUMMARIES
    print("3/4 中文精读：已存在，进入校验与渲染", flush=True)

    # 4/4 渲染
    code = run_step("4/4 渲染与发布包", [sys.executable, str(RENDER), "--date", post_date], timeout=120)
    if code != 0:
        print("\n导读未生成，检查上面的校验失败原因；发布包不会被写出。", file=sys.stderr)
        return code

    elapsed = time.time() - started
    status_path = HERE / "status.json"
    try:
        status = json.loads(status_path.read_text(encoding="utf-8"))
        status.setdefault("lastRun", {})["duration"] = f"{elapsed:.1f}s"
        status["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        status_path.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, json.JSONDecodeError):
        pass

    print(f"\nworkflow finished in {elapsed:.1f}s")
    try:
        status = json.loads((HERE / "status.json").read_text(encoding="utf-8"))
        entry = status["lastRun"]
        print(f"bundle: {HERE / entry['bundle']}")
        print(f"papers: {entry.get('papers')}  热度节点: {entry.get('heatNode')}  标题: {entry.get('headline')}")
    except (OSError, KeyError, json.JSONDecodeError):
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
