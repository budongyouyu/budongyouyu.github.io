#!/usr/bin/env python3
"""Market data collection demo workflow.

Sources:
  - Macro: FRED (US / China / Japan / Euro area)
  - A-share: Sina quotes (indices + selected stocks, daily bars)
  - US: Yahoo Finance chart API (indices + selected stocks, daily bars)

Storage:
  - raw JSON under data/raw/<run_id>/
  - SQLite database data/market.db (instruments, macro_observations, bars, ingest_runs)
  - CSV exports under data/normalized/
  - report under reports/
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(os.environ.get("MARKET_QUANT_HOME", str(Path(__file__).resolve().parent)))

FRED_SERIES: dict[str, list[tuple[str, str]]] = {
    "US": [
        ("DGS10", "10年期国债收益率"),
        ("FEDFUNDS", "联邦基金利率"),
        ("UNRATE", "失业率"),
        ("CPIAUCSL", "CPI 指数"),
        ("GDPC1", "实际 GDP"),
    ],
    "CN": [
        ("CHNCPIALLMINMEI", "CPI 同比"),
        ("MKTGDPCNA646NWDB", "GDP 现价美元"),
    ],
    "JP": [
        ("JPNCPIALLMINMEI", "CPI 同比"),
        ("MKTGDPJPA646NWDB", "GDP 现价美元"),
    ],
    "EA": [
        ("CP0000EZ19M086NEST", "CPI"),
        ("MKTGDPEZEA646NWDB", "GDP 现价美元"),
    ],
}

A_INDEXES = ["sh000001", "sz399001", "sh000300"]
A_STOCKS = ["600519.SH", "000001.SZ", "300750.SZ", "601318.SH", "000858.SZ"]
US_INDEXES = ["^GSPC", "^IXIC", "^DJI"]
US_STOCKS = ["AAPL", "MSFT", "NVDA"]


def build_opener(proxy: str | None) -> urllib.request.OpenerDirector:
    if proxy:
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        return urllib.request.build_opener(handler)
    return urllib.request.build_opener()


def fetch_bytes(opener: urllib.request.OpenerDirector, url: str, retries: int = 2) -> bytes:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with opener.open(req, timeout=12) as response:
                return response.read()
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < retries:
                time.sleep(0.4 * attempt)
    raise RuntimeError(f"request failed: {url} ({last_error})")


def fetch_json(opener: urllib.request.OpenerDirector, url: str) -> Any:
    return json.loads(fetch_bytes(opener, url).decode("utf-8"))


# ---------------------------------------------------------------- macro (FRED)

def fetch_fred(opener: urllib.request.OpenerDirector, raw_dir: Path) -> list[dict]:
    rows: list[dict] = []
    for region, series in FRED_SERIES.items():
        for series_id, label in series:
            url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
            try:
                raw = fetch_bytes(opener, url)
            except RuntimeError as exc:
                print(f"  FRED {series_id}: skip ({exc})", file=sys.stderr)
                continue
            text = raw.decode("utf-8", "ignore")
            (raw_dir / f"fred_{series_id}.csv").write_bytes(raw)
            reader = csv.DictReader(io.StringIO(text))
            count = 0
            last: dict | None = None
            for line in reader:
                date_s = (line.get("observation_date") or "").strip()
                value_s = (line.get(series_id) or "").strip()
                if not date_s or not value_s or value_s == ".":
                    continue
                try:
                    value = float(value_s)
                except ValueError:
                    continue
                rows.append({
                    "series_id": series_id,
                    "region": region,
                    "indicator": label,
                    "date": date_s,
                    "value": value,
                    "source": "fred",
                })
                count += 1
                last = {"date": date_s, "value": value}
            print(f"  FRED {region}/{series_id} ({label}): {count} rows, last={last['date'] if last else '-'} = {last['value'] if last else '-'}")
            time.sleep(0.1)
    return rows


# ---------------------------------------------------------------- A-share (Sina)

def sina_symbol(symbol: str) -> str:
    code, _, suffix = symbol.partition(".")
    prefix = {"SH": "sh", "SS": "sh", "SZ": "sz", "BJ": "bj"}.get(suffix.upper(), "sh")
    return f"{prefix}{code}"


def fetch_sina_kline(opener: urllib.request.OpenerDirector, symbol: str, datalen: int, raw_dir: Path) -> list[dict]:
    url = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
           f"?symbol={urllib.parse.quote(symbol)}&scale=240&ma=no&datalen={datalen}")
    payload = fetch_json(opener, url)
    rows = payload if isinstance(payload, list) else []
    (raw_dir / f"sina_{symbol.replace('.', '_')}.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    out = []
    prev = None
    for item in rows:
        day = item.get("day")
        if not day:
            continue
        close = float(item.get("close") or 0.0)
        change = (close - prev) if prev not in (None, 0.0) else None
        pct = (change / prev * 100.0) if change is not None and prev else None
        high = float(item.get("high") or 0.0)
        low = float(item.get("low") or 0.0)
        amplitude = ((high - low) / prev * 100.0) if prev else None
        out.append({
            "market": "CN",
            "symbol": symbol,
            "freq": "1d",
            "ts": f"{day} 15:00",
            "open": float(item.get("open") or 0.0),
            "high": high,
            "low": low,
            "close": close,
            "volume": float(item.get("volume") or 0.0),
            "pct_chg": pct,
            "source": "sina",
        })
        prev = close
    return out


# ---------------------------------------------------------------- US (Yahoo)

def fetch_yahoo_chart(opener: urllib.request.OpenerDirector, symbol: str, range_s: str, raw_dir: Path) -> list[dict]:
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(symbol)}?range={range_s}&interval=1d")
    payload = fetch_json(opener, url)
    (raw_dir / f"yahoo_{symbol.replace('^', 'IDX_')}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    result = (payload.get("chart") or {}).get("result") or []
    if not result:
        return []
    data = result[0]
    timestamps = data.get("timestamp") or []
    quote = (data.get("indicators") or {}).get("quote") or [{}]
    q = quote[0] if quote else {}
    opens = q.get("open") or []
    highs = q.get("high") or []
    lows = q.get("low") or []
    closes = q.get("close") or []
    volumes = q.get("volume") or []
    out = []
    for i, ts in enumerate(timestamps):
        day = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        close = closes[i] if i < len(closes) and closes[i] is not None else None
        if close is None:
            continue
        out.append({
            "market": "US",
            "symbol": symbol,
            "freq": "1d",
            "ts": f"{day} 00:00",
            "open": opens[i] if i < len(opens) else None,
            "high": highs[i] if i < len(highs) else None,
            "low": lows[i] if i < len(lows) else None,
            "close": close,
            "volume": volumes[i] if i < len(volumes) and volumes[i] is not None else None,
            "pct_chg": None,
            "source": "yahoo",
        })
    return out


# ---------------------------------------------------------------- storage

def init_db(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.executescript("""
    CREATE TABLE IF NOT EXISTS instruments (
        symbol TEXT PRIMARY KEY,
        market TEXT NOT NULL,
        kind TEXT NOT NULL,
        name TEXT,
        source TEXT
    );
    CREATE TABLE IF NOT EXISTS macro_observations (
        series_id TEXT NOT NULL,
        region TEXT NOT NULL,
        indicator TEXT,
        date TEXT NOT NULL,
        value REAL NOT NULL,
        source TEXT,
        PRIMARY KEY (series_id, date)
    );
    CREATE TABLE IF NOT EXISTS bars (
        market TEXT NOT NULL,
        symbol TEXT NOT NULL,
        freq TEXT NOT NULL,
        ts TEXT NOT NULL,
        open REAL, high REAL, low REAL, close REAL,
        volume REAL, pct_chg REAL,
        source TEXT,
        PRIMARY KEY (market, symbol, freq, ts)
    );
    CREATE TABLE IF NOT EXISTS ingest_runs (
        run_id TEXT PRIMARY KEY,
        started_at TEXT,
        finished_at TEXT,
        status TEXT,
        counts TEXT
    );
    """)
    return con


def upsert(con: sqlite3.Connection, table: str, rows: list[dict], conflict_cols: str) -> int:
    if not rows:
        return 0
    cols = list(rows[0].keys())
    placeholders = ", ".join(["?"] * len(cols))
    sql = f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({placeholders})"
    con.executemany(sql, [tuple(r.get(c) for c in cols) for r in rows])
    return len(rows)


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    cols = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=cols)
        writer.writeheader()
        writer.writerows(rows)


def build_report(con: sqlite3.Connection, counts: dict[str, int], run_id: str) -> str:
    def q(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        return list(con.execute(sql, args))

    macro = q("""
        SELECT m.region, m.indicator, m.date, m.value
        FROM macro_observations m
        JOIN (SELECT series_id, MAX(date) AS md FROM macro_observations GROUP BY series_id) t
          ON m.series_id = t.series_id AND m.date = t.md
        ORDER BY m.region, m.indicator
    """)
    idx = q("""
        SELECT b.symbol, b.close, b.ts
        FROM bars b
        JOIN (SELECT symbol, MAX(ts) AS mt FROM bars GROUP BY symbol) t
          ON b.symbol = t.symbol AND b.ts = t.mt
        ORDER BY b.market, b.symbol
    """)

    lines = [f"# 市场数据工作流 Demo 报告（{run_id}）", ""]
    lines.append(f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"- 入库统计：macro={counts.get('macro', 0)}，bars={counts.get('bars', 0)}，instruments={counts.get('instruments', 0)}")
    lines.append("")
    lines.append("## 一、宏观最新值（FRED）")
    lines.append("")
    lines.append("| 区域 | 指标 | 日期 | 值 |")
    lines.append("|---|---|---|---:|")
    for row in macro:
        lines.append(f"| {row['region']} | {row['indicator']} | {row['date']} | {row['value']:.4f} |")
    lines.append("")
    lines.append("## 二、指数与个股最新收盘")
    lines.append("")
    lines.append("| 市场 | 代码 | 日期 | 收盘 |")
    lines.append("|---|---|---|---:|")
    for row in idx:
        market = "CN" if str(row["symbol"]).startswith(("sh", "sz")) else "US"
        lines.append(f"| {market} | {row['symbol']} | {str(row['ts'])[:10]} | {row['close']:.2f} |")
    lines.append("")
    lines.append("## 三、数据说明")
    lines.append("- 宏观：FRED（美/中/日/欧）；A股：Sina 日线；美股：Yahoo Finance。")
    lines.append("- 结构化存储：SQLite `data/market.db`；原始响应在 `data/raw/<run_id>/`。")
    lines.append("- 仅用于研究，不构成投资建议。")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- main

def main() -> int:
    parser = argparse.ArgumentParser(description="macro + A-share + US data workflow demo")
    parser.add_argument("--proxy", default=os.environ.get("MARKET_QUANT_PROXY", ""))
    parser.add_argument("--no-proxy", action="store_true")
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--us-range", default="3mo")
    parser.add_argument("--skip-macro", action="store_true", default=True,
                        help="skip FRED macro fetch (keep existing DB rows)")
    parser.add_argument("--with-macro", action="store_false", dest="skip_macro",
                        help="also fetch FRED macro series (slow, optional)")
    args = parser.parse_args()

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    proxy = None if args.no_proxy else (args.proxy or None)
    opener = build_opener(proxy)

    raw_dir = ROOT / "data" / "raw" / run_id
    raw_dir.mkdir(parents=True, exist_ok=True)
    norm_dir = ROOT / "data" / "normalized"
    norm_dir.mkdir(parents=True, exist_ok=True)
    db_path = ROOT / "data" / "market.db"

    con = init_db(db_path)
    started = datetime.now(timezone.utc).isoformat()
    counts: dict[str, int] = {}

    print(f"run_id={run_id} proxy={proxy or 'direct'}")

    print("== 1. macro (FRED) ==")
    if args.skip_macro:
        print("  skipped by --skip-macro; existing DB rows are kept")
        counts["macro"] = 0
        macro_rows = []
    else:
        macro_rows = fetch_fred(opener, raw_dir)
        counts["macro"] = upsert(con, "macro_observations", macro_rows, "series_id,date")
    write_csv(norm_dir / "macro_observations.csv", macro_rows)

    print("== 2. A-share (Sina) ==")
    a_bars: list[dict] = []
    instruments: list[dict] = []
    for symbol in A_INDEXES:
        rows = fetch_sina_kline(opener, symbol, args.days, raw_dir)
        a_bars.extend(rows)
        instruments.append({"symbol": symbol, "market": "CN", "kind": "index", "name": symbol, "source": "sina"})
        print(f"  {symbol}: {len(rows)} bars")
        time.sleep(0.1)
    for symbol in A_STOCKS:
        rows = fetch_sina_kline(opener, sina_symbol(symbol), args.days, raw_dir)
        a_bars.extend(rows)
        instruments.append({"symbol": sina_symbol(symbol), "market": "CN", "kind": "stock", "name": symbol, "source": "sina"})
        print(f"  {symbol}: {len(rows)} bars")
        time.sleep(0.1)

    print("== 3. US (Yahoo) ==")
    us_bars: list[dict] = []
    for symbol in US_INDEXES:
        rows = fetch_yahoo_chart(opener, symbol, args.us_range, raw_dir)
        us_bars.extend(rows)
        instruments.append({"symbol": symbol, "market": "US", "kind": "index", "name": symbol, "source": "yahoo"})
        print(f"  {symbol}: {len(rows)} bars")
        time.sleep(0.15)
    for symbol in US_STOCKS:
        rows = fetch_yahoo_chart(opener, symbol, args.us_range, raw_dir)
        us_bars.extend(rows)
        instruments.append({"symbol": symbol, "market": "US", "kind": "stock", "name": symbol, "source": "yahoo"})
        print(f"  {symbol}: {len(rows)} bars")
        time.sleep(0.15)

    bars = a_bars + us_bars
    counts["bars"] = upsert(con, "bars", bars, "market,symbol,freq,ts")
    counts["instruments"] = upsert(con, "instruments", instruments, "symbol")
    write_csv(norm_dir / "bars.csv", bars)
    write_csv(norm_dir / "instruments.csv", instruments)

    con.execute(
        "INSERT OR REPLACE INTO ingest_runs (run_id, started_at, finished_at, status, counts) VALUES (?,?,?,?,?)",
        (run_id, started, datetime.now(timezone.utc).isoformat(), "ok", json.dumps(counts, ensure_ascii=False)),
    )
    con.commit()

    report = build_report(con, counts, run_id)
    (ROOT / "reports" / "macro_market_demo.md").write_text(report, encoding="utf-8")
    (ROOT / "reports" / f"report_{run_id}.md").write_text(report, encoding="utf-8")

    print(f"counts={counts}")
    print(f"db={db_path}")
    print(f"report={ROOT / 'reports' / 'macro_market_demo.md'}")
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
