#!/usr/bin/env python3
"""市场量化调研工作流 · orchestrator.

    python workflows/market-quant/run.py [--no-fetch] [--with-macro] [--date YYYY-MM-DD]

Steps: collect -> store -> analyze -> render -> validate -> status.
The site build is triggered by run.mjs after this exits successfully.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = Path(os.environ.get("JIXIA_SITE", r"G:\Project\personal-site"))
ENGINE = HERE / "engine.py"
ANALYZE = HERE / "analyze.py"
DB = HERE / "data" / "market.db"


def run_step(label: str, command: list[str], timeout: int) -> int:
    print(f"\n== {label} ==")
    print("$ " + " ".join(command))
    started = time.time()
    try:
        result = subprocess.run(command, cwd=str(HERE), timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f"!! {label} timed out after {timeout}s", file=sys.stderr)
        return 124
    print(f"-- {label} finished in {time.time() - started:.1f}s (exit {result.returncode})")
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="市场量化调研工作流")
    parser.add_argument("--no-fetch", action="store_true", help="skip data collection, analyze the existing database")
    parser.add_argument("--with-macro", action="store_true", help="also fetch FRED macro series (slow)")
    parser.add_argument("--date", default=date.today().isoformat(), help="publish date (YYYY-MM-DD)")
    args = parser.parse_args()

    DB.parent.mkdir(parents=True, exist_ok=True)
    if not DB.exists():
        print("no database found; a collection run is required", file=sys.stderr)
        if args.no_fetch:
            return 1

    started = time.time()
    if not args.no_fetch:
        engine_command = [sys.executable, str(ENGINE), "--no-proxy"]
        if not args.with_macro:
            engine_command.append("--skip-macro")
        code = run_step("1/2 采集与入库", engine_command, timeout=180)
        if code != 0:
            # Collection failures are non-fatal when the database already has data.
            print("!! collection reported an error; continuing with the existing database", file=sys.stderr)

    code = run_step(
        "2/2 分析与渲染",
        [sys.executable, str(ANALYZE), "--db", str(DB), "--date", args.date],
        timeout=90,
    )
    if code != 0:
        print("workflow failed at analysis/validation", file=sys.stderr)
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
        print(f"bundle: {HERE / status['lastRun']['bundle']}")
    except (OSError, KeyError, json.JSONDecodeError):
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
