#!/usr/bin/env python3
"""市场量化调研工作流 · 分析、制图与日报渲染。

Reads the SQLite database produced by engine.py, computes a compact set of
market metrics, renders SVG charts, and writes a publishable Markdown post for
the static site. Standard library only — no pandas, no LLM, no matplotlib.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import sqlite3
import statistics
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SITE = Path(os.environ.get("JIXIA_SITE", r"G:\Project\personal-site"))
DEFAULT_DB = HERE / "data" / "market.db"
DRAFTS = HERE / "outbox" / "_drafts"
CHARTS = HERE / "outbox" / "_assets"
COVERS = HERE / "outbox" / "_assets"
OUTBOX = HERE / "outbox"

DISPLAY = {
    "sh000001": ("上证指数", "A股"),
    "sz399001": ("深证成指", "A股"),
    "sh000300": ("沪深300", "A股"),
    "^GSPC": ("标普500", "美股"),
    "^IXIC": ("纳斯达克", "美股"),
    "^DJI": ("道琼斯", "美股"),
    "sh600519": ("贵州茅台", "A股"),
    "sz000001": ("平安银行", "A股"),
    "sz300750": ("宁德时代", "A股"),
    "sh601318": ("中国平安", "A股"),
    "sz000858": ("五粮液", "A股"),
    "AAPL": ("苹果", "美股"),
    "MSFT": ("微软", "美股"),
    "NVDA": ("英伟达", "美股"),
}

CN_INDEXES = ["sh000001", "sz399001", "sh000300"]
US_INDEXES = ["^GSPC", "^IXIC", "^DJI"]
CN_STOCKS = ["sh600519", "sz000001", "sz300750", "sh601318", "sz000858"]
US_STOCKS = ["AAPL", "MSFT", "NVDA"]

MACRO_FOCUS = [
    ("US", "DGS10"),
    ("US", "FEDFUNDS"),
    ("US", "UNRATE"),
    ("US", "CPIAUCSL"),
    ("CN", "CHNCPIALLMINMEI"),
]

SOURCES = ["Sina", "Yahoo Finance", "FRED"]

INK = "#e7eef8"
MUTED = "#7f8d9f"
FAINT = "#4e5b6c"
PAPER = "#080d15"
PAPER_SOFT = "#0b111a"
LINE = "#1c2836"
ACCENT = "#4da3ff"
GREEN = "#7cf5e0"
GOLD = "#ffb86b"
BLUE = "#9b8cff"
COLORS = [ACCENT, GOLD, GREEN, BLUE, "#8aa4c8"]


# --------------------------------------------------------------------- loading


def load_series(con: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    rows = con.execute(
        "SELECT market, symbol, ts, open, high, low, close, volume, pct_chg "
        "FROM bars ORDER BY symbol, ts"
    )
    series: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        item = dict(row)
        item["date"] = str(item["ts"])[:10]
        series.setdefault(item["symbol"], []).append(item)
    return series


def load_macro(con: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    rows = con.execute(
        "SELECT series_id, region, indicator, date, value FROM macro_observations "
        "ORDER BY series_id, date"
    )
    out: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        item = dict(row)
        out.setdefault(item["series_id"], []).append(item)
    return out


# ------------------------------------------------------------------- analytics


def pct_change(closes: list[float], periods: int) -> float | None:
    if len(closes) <= periods or closes[-1 - periods] == 0:
        return None
    return (closes[-1] / closes[-1 - periods] - 1.0) * 100.0


def daily_returns(closes: list[float]) -> list[float]:
    return [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes)) if closes[i - 1]]


def annualized_vol(closes: list[float], window: int = 20) -> float | None:
    rets = daily_returns(closes[-(window + 1):])
    if len(rets) < 5:
        return None
    # Winsorize single-session jumps: vendor data occasionally mixes split- or
    # dividend-adjusted rows, and one bad bar should not dominate the risk read.
    rets = [max(-0.12, min(0.12, value)) for value in rets]
    return statistics.pstdev(rets) * math.sqrt(252) * 100.0


def max_drawdown(closes: list[float]) -> float | None:
    if len(closes) < 2:
        return None
    peak = closes[0]
    worst = 0.0
    for close in closes:
        peak = max(peak, close)
        if peak:
            worst = min(worst, close / peak - 1.0)
    return worst * 100.0


def pearson(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or len(left) < 5:
        return None
    mean_l = sum(left) / len(left)
    mean_r = sum(right) / len(right)
    cov = sum((a - mean_l) * (b - mean_r) for a, b in zip(left, right))
    var_l = sum((a - mean_l) ** 2 for a in left)
    var_r = sum((b - mean_r) ** 2 for b in right)
    if var_l <= 0 or var_r <= 0:
        return None
    return cov / math.sqrt(var_l * var_r)


def metrics(series: dict[str, list[dict[str, Any]]], symbol: str) -> dict[str, Any] | None:
    bars = series.get(symbol)
    if not bars or len(bars) < 3:
        return None
    closes = [float(item["close"]) for item in bars]
    volumes = [float(item.get("volume") or 0.0) for item in bars]
    return {
        "symbol": symbol,
        "name": DISPLAY.get(symbol, (symbol, ""))[0],
        "market": DISPLAY.get(symbol, ("", "其他"))[1],
        "date": bars[-1]["date"],
        "close": closes[-1],
        "pct1": pct_change(closes, 1),
        "pct5": pct_change(closes, 5),
        "pct20": pct_change(closes, 20),
        "vol20": annualized_vol(closes, 20),
        "mdd60": max_drawdown(closes[-60:]),
        "volume": volumes[-1],
        "closes": closes,
        "bars": bars,
    }


def fmt_num(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "—"
    return f"{value:,.{digits}f}"


def fmt_pct(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "—"
    return f"{value:+.{digits}f}%"


def fmt_plain_pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}%"


def regime(csi: dict[str, Any], breadth: float) -> dict[str, Any]:
    mom20 = csi.get("pct20") or 0.0
    vol20 = csi.get("vol20") or 18.0
    score = 50.0 + 22.0 * math.tanh(mom20 / 8.0) + 18.0 * math.tanh((breadth - 0.5) * 3.2) - 14.0 * math.tanh((vol20 - 18.0) / 12.0)
    score = max(0.0, min(100.0, score))
    if score >= 68:
        label, tone = "偏强", "risk-on"
    elif score >= 55:
        label, tone = "中性偏强", "warm"
    elif score >= 45:
        label, tone = "中性", "neutral"
    elif score >= 32:
        label, tone = "中性偏弱", "cool"
    else:
        label, tone = "偏弱", "risk-off"
    return {"score": score, "label": label, "tone": tone}


def headline_for(csi: dict[str, Any], breadth: float) -> str:
    change = csi.get("pct1")
    if change is None:
        return "市场数据更新，等待方向确认"
    if change <= -0.5 and breadth < 0.5:
        return "风险偏好回落，市场广度同步走弱"
    if change >= 0.5 and breadth > 0.6:
        return "风险偏好回升，普涨格局延续"
    if abs(change) <= 0.3:
        return "指数窄幅整理，结构分化延续"
    if change < 0 and breadth >= 0.5:
        return "指数收跌但广度尚可，市场仍在寻找方向"
    if change > 0 and breadth < 0.5:
        return "指数收涨但广度不足，结构性行情延续"
    if change > 0:
        return "指数温和收涨，内部结构仍待扩散"
    return "指数震荡分化，等待方向选择"


# ----------------------------------------------------------------------- charts


def svg_open(width: int, height: int) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">',
        "<defs>",
        '<pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse">',
        f'<path d="M40 0H0V40" fill="none" stroke="{LINE}" stroke-width=".7" opacity=".5"/>',
        "</pattern>",
        '<linearGradient id="area" x1="0" y1="0" x2="0" y2="1">',
        f'<stop offset="0" stop-color="{ACCENT}" stop-opacity=".22"/>',
        f'<stop offset="1" stop-color="{ACCENT}" stop-opacity="0"/>',
        "</linearGradient>",
        "</defs>",
        f'<rect width="{width}" height="{height}" fill="{PAPER}"/>',
        f'<rect width="{width}" height="{height}" fill="url(#grid)"/>',
    ]


def svg_save(name: str, body: list[str]) -> Path:
    CHARTS.mkdir(parents=True, exist_ok=True)
    path = CHARTS / name
    path.write_text("\n".join(body) + "\n</svg>\n", encoding="utf-8")
    return path


def chart_indices(series: dict[str, list[dict[str, Any]]], post_date: str) -> Path:
    symbols = ["sh000300", "sh000001", "^GSPC", "^IXIC"]
    maps = {}
    for symbol in symbols:
        bars = series.get(symbol) or []
        maps[symbol] = {item["date"]: float(item["close"]) for item in bars}
    common = sorted(set.intersection(*[set(m.keys()) for m in maps.values()]))
    common = common[-40:]
    width, height = 720, 330
    left, right, top, bottom = 62, 700, 54, 268
    body = svg_open(width, height)
    body.append(f'<text x="{left}" y="32" font-family="Georgia, serif" font-size="17" fill="{INK}">指数走势 · 归一化（起点 = 100）</text>')
    body.append(f'<text x="{right}" y="32" text-anchor="end" font-family="Consolas, monospace" font-size="8" letter-spacing="2" fill="{MUTED}">{html.escape(post_date)}</text>')
    if len(common) < 5:
        body.append(f'<text x="{left}" y="160" font-family="Georgia, serif" font-size="14" fill="{MUTED}">数据不足，暂不绘制</text>')
        return svg_save(f"market-{post_date}-indices.svg", body)

    normalized: dict[str, list[float]] = {}
    for symbol in symbols:
        base = maps[symbol][common[0]]
        normalized[symbol] = [maps[symbol][d] / base * 100.0 for d in common]
    low = min(min(values) for values in normalized.values())
    high = max(max(values) for values in normalized.values())
    pad = max(1.0, (high - low) * 0.12)
    low -= pad
    high += pad

    for i in range(5):
        y = top + (bottom - top) * i / 4
        body.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="{LINE}" stroke-width=".7" opacity=".75"/>')
        value = high - (high - low) * i / 4
        body.append(f'<text x="{left - 8}" y="{y + 3:.1f}" text-anchor="end" font-family="Consolas, monospace" font-size="8" fill="{FAINT}">{value:.0f}</text>')

    for index, symbol in enumerate(symbols):
        values = normalized[symbol]
        points = []
        for i, value in enumerate(values):
            x = left + (right - left) * i / (len(values) - 1)
            y = bottom - (value - low) / (high - low) * (bottom - top)
            points.append((x, y))
        color = COLORS[index]
        path = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in points)
        body.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{2.1 if index == 0 else 1.4}" stroke-linejoin="round" stroke-linecap="round" opacity="{1 if index == 0 else 0.88}"/>')
        body.append(f'<circle cx="{points[-1][0]:.1f}" cy="{points[-1][1]:.1f}" r="3" fill="{color}"/>')
        legend_x = left + index * 148
        body.append(f'<rect x="{legend_x}" y="42" width="7" height="7" fill="{color}"/>')
        body.append(f'<text x="{legend_x + 12}" y="49" font-family="PingFang SC, Microsoft YaHei, sans-serif" font-size="10" fill="{MUTED}">{html.escape(DISPLAY[symbol][0])}</text>')

    body.append(f'<text x="{left}" y="{bottom + 24}" font-family="Consolas, monospace" font-size="8" fill="{FAINT}">{common[0]}</text>')
    body.append(f'<text x="{right}" y="{bottom + 24}" text-anchor="end" font-family="Consolas, monospace" font-size="8" fill="{FAINT}">{common[-1]}</text>')
    return svg_save(f"market-{post_date}-indices.svg", body)


def chart_drawdown(series: dict[str, list[dict[str, Any]]], post_date: str) -> Path:
    symbols = ["sh000300", "^GSPC"]
    width, height = 720, 230
    left, right, top, bottom = 62, 700, 48, 184
    body = svg_open(width, height)
    body.append(f'<text x="{left}" y="28" font-family="Georgia, serif" font-size="17" fill="{INK}">近 60 日回撤</text>')
    body.append(f'<text x="{right}" y="28" text-anchor="end" font-family="Consolas, monospace" font-size="8" letter-spacing="2" fill="{MUTED}">DRAWDOWN</text>')

    curves: dict[str, list[float]] = {}
    for symbol in symbols:
        closes = [float(item["close"]) for item in (series.get(symbol) or [])][-60:]
        if len(closes) < 5:
            continue
        peak = closes[0]
        drawdowns = []
        for close in closes:
            peak = max(peak, close)
            drawdowns.append((close / peak - 1.0) * 100.0)
        curves[symbol] = drawdowns
    if not curves:
        body.append(f'<text x="{left}" y="110" font-family="Georgia, serif" font-size="14" fill="{MUTED}">数据不足</text>')
        return svg_save(f"market-{post_date}-drawdown.svg", body)

    low = min(min(values) for values in curves.values())
    low = min(-2.0, low * 1.12)
    for i in range(4):
        value = low * i / 3
        y = bottom - (value / low) * (bottom - top) if low else bottom
        body.append(f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="{LINE}" stroke-width=".7" opacity=".8"/>')
        body.append(f'<text x="{left - 8}" y="{y + 3:.1f}" text-anchor="end" font-family="Consolas, monospace" font-size="8" fill="{FAINT}">{value:.0f}%</text>')
    for index, symbol in enumerate(curves):
        values = curves[symbol]
        points = []
        for i, value in enumerate(values):
            x = left + (right - left) * i / (len(values) - 1)
            y = bottom - (value / low) * (bottom - top)
            points.append((x, y))
        color = COLORS[0] if symbol == "sh000300" else COLORS[2]
        path = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in points)
        body.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round"/>')
        body.append(f'<rect x="{left + index * 150}" y="38" width="7" height="7" fill="{color}"/>')
        body.append(f'<text x="{left + index * 150 + 12}" y="45" font-family="PingFang SC, Microsoft YaHei, sans-serif" font-size="10" fill="{MUTED}">{html.escape(DISPLAY[symbol][0])}</text>')
    return svg_save(f"market-{post_date}-drawdown.svg", body)


def chart_correlation(matrix: list[list[float | None]], labels: list[str], post_date: str) -> Path:
    size = 470
    cell = 74
    left, top = 112, 92
    body = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size}" height="{size}" role="img">']
    body.append(f'<rect width="{size}" height="{size}" fill="{PAPER}"/>')
    body.append(f'<text x="28" y="40" font-family="Georgia, serif" font-size="17" fill="{INK}">指数相关性 · 40 日收益率</text>')

    def mix(value: float) -> str:
        # -1 = green, 0 = paper, +1 = accent
        if value >= 0:
            a = (0xF2, 0xEC, 0xDF)
            b = (0xA0, 0x4A, 0x2F)
            t = value
        else:
            a = (0xF2, 0xEC, 0xDF)
            b = (0x3D, 0x5A, 0x4C)
            t = -value
        rgb = [round(a[i] + (b[i] - a[i]) * t) for i in range(3)]
        return "#{:02x}{:02x}{:02x}".format(*rgb)

    for i, label in enumerate(labels):
        body.append(f'<text x="{left - 12}" y="{top + i * cell + cell / 2 + 4}" text-anchor="end" font-family="PingFang SC, Microsoft YaHei, sans-serif" font-size="10" fill="{MUTED}">{html.escape(label)}</text>')
        body.append(f'<text x="{left + i * cell + cell / 2}" y="{top - 12}" text-anchor="middle" font-family="PingFang SC, Microsoft YaHei, sans-serif" font-size="10" fill="{MUTED}">{html.escape(label)}</text>')
    for i, row in enumerate(matrix):
        for j, value in enumerate(row):
            color = mix(value if value is not None else 0.0)
            x = left + j * cell
            y = top + i * cell
            body.append(f'<rect x="{x}" y="{y}" width="{cell - 4}" height="{cell - 4}" fill="{color}" stroke="{PAPER}" stroke-width="2"/>')
            if value is not None:
                text_color = "#04070c" if abs(value) > 0.55 else INK
                body.append(f'<text x="{x + (cell - 4) / 2}" y="{y + (cell - 4) / 2 + 3}" text-anchor="middle" font-family="Consolas, monospace" font-size="9" fill="{text_color}">{value:+.2f}</text>')
    return svg_save(f"market-{post_date}-correlation.svg", body)


def chart_regime(score: float, label: str, post_date: str) -> Path:
    width, height = 720, 120
    left, right, top = 62, 700, 52
    body = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">']
    body.append(f'<rect width="{width}" height="{height}" fill="{PAPER}"/>')
    body.append(f'<text x="{left}" y="28" font-family="Georgia, serif" font-size="17" fill="{INK}">市场温度</text>')
    body.append(f'<text x="{right}" y="28" text-anchor="end" font-family="Consolas, monospace" font-size="8" letter-spacing="2" fill="{MUTED}">REGIME / 0–100</text>')
    body.append("<defs><linearGradient id=\"gauge\" x1=\"0\" y1=\"0\" x2=\"1\" y2=\"0\">")
    body.append(f'<stop offset="0" stop-color="#2a6f97"/><stop offset=".5" stop-color="{GREEN}"/><stop offset="1" stop-color="{GOLD}"/>')
    body.append("</linearGradient></defs>")
    body.append(f'<rect x="{left}" y="{top}" width="{right - left}" height="14" fill="url(#gauge)" opacity=".88"/>')
    marker = left + (right - left) * score / 100.0
    body.append(f'<polygon points="{marker - 6},{top - 8} {marker + 6},{top - 8} {marker},{top + 2}" fill="{INK}"/>')
    body.append(f'<text x="{marker}" y="{top + 38}" text-anchor="middle" font-family="Georgia, serif" font-size="18" fill="{INK}">{score:.0f}</text>')
    body.append(f'<text x="{marker}" y="{top + 53}" text-anchor="middle" font-family="PingFang SC, Microsoft YaHei, sans-serif" font-size="10" fill="{MUTED}">{html.escape(label)}</text>')
    for value in (0, 25, 50, 75, 100):
        x = left + (right - left) * value / 100.0
        body.append(f'<text x="{x}" y="{top + 76}" text-anchor="middle" font-family="Consolas, monospace" font-size="8" fill="{FAINT}">{value}</text>')
    return svg_save(f"market-{post_date}-regime.svg", body)


def chart_cover(csi: dict[str, Any], post_date: str, change: float | None) -> Path:
    closes = csi["closes"][-60:]
    width, height = 640, 440
    left, right, top, bottom = 52, 588, 120, 330
    low, high = min(closes), max(closes)
    span = max(high - low, 1e-9)
    points = []
    for i, close in enumerate(closes):
        x = left + (right - left) * i / (len(closes) - 1)
        y = bottom - (close - low) / span * (bottom - top)
        points.append((x, y))
    path = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in points)
    area = f"{path} L{right} {bottom} L{left} {bottom} Z"
    body = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">']
    body.append(f'<rect width="{width}" height="{height}" fill="{PAPER}"/>')
    body.append("<defs><pattern id=\"cgrid\" width=\"40\" height=\"40\" patternUnits=\"userSpaceOnUse\">")
    body.append(f'<path d="M40 0H0V40" fill="none" stroke="{LINE}" stroke-width=".7" opacity=".55"/></pattern>')
    body.append(f'<linearGradient id="carea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{ACCENT}" stop-opacity=".25"/><stop offset="1" stop-color="{ACCENT}" stop-opacity="0"/></linearGradient></defs>')
    body.append(f'<rect width="{width}" height="{height}" fill="url(#cgrid)"/>')
    body.append(f'<text x="34" y="44" font-family="Consolas, monospace" font-size="9" letter-spacing="3.4" fill="{INK}" opacity=".55">MARKET / QUANTITATIVE</text>')
    body.append(f'<text x="34" y="84" font-family="Georgia, serif" font-size="26" fill="{INK}">每日市场量化</text>')
    body.append(f'<text x="606" y="84" text-anchor="end" font-family="Consolas, monospace" font-size="10" fill="{MUTED}">{html.escape(post_date)}</text>')
    body.append(f'<path d="{area}" fill="url(#carea)"/>')
    body.append(f'<path d="{path}" fill="none" stroke="{ACCENT}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>')
    body.append(f'<circle cx="{points[-1][0]:.1f}" cy="{points[-1][1]:.1f}" r="4.5" fill="{ACCENT}"/>')
    body.append(f'<text x="{left}" y="394" font-family="Consolas, monospace" font-size="9" letter-spacing="2" fill="{MUTED}">CSI 300 · LAST 60 SESSIONS</text>')
    if change is not None:
        color = ACCENT if change < 0 else GREEN
        body.append(f'<text x="588" y="394" text-anchor="end" font-family="Georgia, serif" font-size="22" fill="{color}">{change:+.2f}%</text>')
    body.append("</svg>")
    COVERS.mkdir(parents=True, exist_ok=True)
    path = COVERS / "cover.svg"
    path.write_text("\n".join(body) + "\n", encoding="utf-8")
    return path


# ------------------------------------------------------------------- rendering


def table(headers: list[str], rows: list[list[str]], numeric_from: int = 2) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join(["---"] * numeric_from + ["---:"] * (len(headers) - numeric_from)) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def yaml_string(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_post(
    post_date: str,
    run_id: str,
    index_metrics: list[dict[str, Any]],
    stock_metrics: list[dict[str, Any]],
    macro_rows: list[list[str]],
    matrix: list[list[float | None]],
    matrix_labels: list[str],
    csi: dict[str, Any],
    breadth: float,
    regime_data: dict[str, Any],
    macro_skipped: list[str] | None = None,
    asset_base: str = "/assets/charts/",
    cover_url: str = "",
) -> str:
    up = sum(1 for item in stock_metrics if (item.get("pct1") or 0) > 0.05)
    down = sum(1 for item in stock_metrics if (item.get("pct1") or 0) < -0.05)
    flat = len(stock_metrics) - up - down
    headline = headline_for(csi, breadth)
    change1 = csi.get("pct1")
    summary = (
        f"沪深300 收于 {fmt_num(csi['close'])} 点，{fmt_pct(change1)}；"
        f"自选池 {up} 涨 {down} 跌，20 日年化波动率 {fmt_plain_pct(csi.get('vol20'))}。"
        f"综合温度 {regime_data['score']:.0f}/100，{regime_data['label']}。"
    )
    tags = ["量化日报", "A股", "美股", "宏观", regime_data["label"]]

    lines: list[str] = []
    lines.append("---")
    lines.append(f"title: {yaml_string(f'{post_date} 市场量化日报｜{headline}')}")
    lines.append(f"date: {post_date}")
    lines.append("category: market")
    lines.append("tags: [" + ", ".join(tags) + "]")
    lines.append(f"summary: {yaml_string(summary)}")
    lines.append(f"cover: {cover_url or asset_base + 'cover.svg'}")
    lines.append(f"data_date: {csi['date']}")
    lines.append(f"run_id: {yaml_string(run_id)}")
    lines.append("sources: [Sina, Yahoo Finance, FRED]")
    lines.append("---")
    lines.append("")
    lines.append(f"> **一句话结论**：{headline}。沪深300 {fmt_pct(change1)}，"
                 f"自选池上涨 {up} 家、下跌 {down} 家，综合温度 {regime_data['score']:.0f}/100（{regime_data['label']}）。"
                 f"数据截至 {csi['date']} 收盘。")
    lines.append("")
    lines.append("## 一、市场温度")
    lines.append("")
    lines.append(
        table(
            ["指标", "读数", "信号"],
            [
                ["沪深300 当日", fmt_pct(change1), "上涨" if (change1 or 0) > 0 else "下跌"],
                ["沪深300 20 日", fmt_pct(csi.get("pct20")), "趋势"],
                ["20 日年化波动率", fmt_plain_pct(csi.get("vol20")), "风险温度"],
                ["自选池广度", f"{breadth * 100:.0f}% 上涨", "普涨" if breadth > 0.6 else ("分化" if breadth > 0.4 else "偏弱")],
                ["综合温度", f"{regime_data['score']:.0f} / 100", regime_data["label"]],
            ],
            numeric_from=3,
        )
    )
    lines.append("")
    lines.append(f"![市场温度]({asset_base}market-{post_date}-regime.svg)")
    lines.append("")

    lines.append("## 二、指数表现")
    lines.append("")
    lines.append("### A 股")
    lines.append("")
    lines.append(
        table(
            ["指数", "收盘", "1 日", "5 日", "20 日", "20 日波动", "60 日回撤"],
            [
                [
                    item["name"],
                    fmt_num(item["close"]),
                    fmt_pct(item.get("pct1")),
                    fmt_pct(item.get("pct5")),
                    fmt_pct(item.get("pct20")),
                    fmt_plain_pct(item.get("vol20")),
                    fmt_pct(item.get("mdd60")),
                ]
                for item in index_metrics
                if item["market"] == "A股"
            ],
        )
    )
    lines.append("")
    lines.append("### 美股")
    lines.append("")
    lines.append(
        table(
            ["指数", "收盘", "1 日", "5 日", "20 日", "20 日波动", "60 日回撤"],
            [
                [
                    item["name"],
                    fmt_num(item["close"]),
                    fmt_pct(item.get("pct1")),
                    fmt_pct(item.get("pct5")),
                    fmt_pct(item.get("pct20")),
                    fmt_plain_pct(item.get("vol20")),
                    fmt_pct(item.get("mdd60")),
                ]
                for item in index_metrics
                if item["market"] == "美股"
            ],
        )
    )
    lines.append("")
    lines.append(f"![指数走势]({asset_base}market-{post_date}-indices.svg)")
    lines.append("")

    lines.append("## 三、自选池")
    lines.append("")
    lines.append(
        table(
            ["标的", "代码", "收盘", "1 日", "20 日", "20 日波动"],
            [
                [
                    item["name"],
                    item["symbol"],
                    fmt_num(item["close"]),
                    fmt_pct(item.get("pct1")),
                    fmt_pct(item.get("pct20")),
                    fmt_plain_pct(item.get("vol20")),
                ]
                for item in stock_metrics
            ],
        )
    )
    lines.append("")
    lines.append(f"上涨 **{up}** 家，下跌 **{down}** 家，平盘 **{flat}** 家。")
    lines.append("")

    lines.append("## 四、宏观与利率")
    lines.append("")
    lines.append(table(["指标", "最新值", "日期", "较前值"], macro_rows))
    if macro_skipped:
        lines.append("")
        lines.append(f"> 注：{'、'.join(macro_skipped)} 序列更新滞后超过 400 天，本期未纳入。")
    lines.append("")

    lines.append("## 五、相关性与回撤")
    lines.append("")
    if matrix_labels:
        header = ["", *matrix_labels]
        rows = []
        for i, label in enumerate(matrix_labels):
            rows.append([label, *[("—" if value is None else f"{value:+.2f}") for value in matrix[i]]])
        lines.append(table(header, rows, numeric_from=1))
        lines.append("")
        lines.append(f"![相关性]({asset_base}market-{post_date}-correlation.svg)")
        lines.append("")
    lines.append(f"![回撤]({asset_base}market-{post_date}-drawdown.svg)")
    lines.append("")

    lines.append("## 六、方法与数据")
    lines.append("")
    lines.append("这份日报由「市场量化调研工作流」自动生成，不调用大模型生成数字。")
    lines.append("")
    lines.append("- **A 股**：Sina 日线，指数 3 个、自选股 5 个；")
    lines.append("- **美股**：Yahoo Finance 日线，指数 3 个、自选股 3 个；")
    lines.append("- **宏观**：FRED（美国 10 年期国债收益率、联邦基金利率、失业率、CPI；中国 CPI 更新滞后时自动省略）；")
    lines.append("- **计算**：涨跌幅、20 日年化波动率、60 日最大回撤、市场广度、40 日收益率相关性；")
    lines.append(f"- **运行**：run_id `{run_id}`，数据日期 `{csi['date']}`。")
    lines.append("")
    lines.append("> 本文仅用于研究与记录，不构成任何投资建议。市场有风险，决策需独立判断。")
    lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------------- main


def build_macro_rows(macro: dict[str, list[dict[str, Any]]], as_of: date) -> tuple[list[list[str]], list[str]]:
    rows = []
    skipped = []
    for region, series_id in MACRO_FOCUS:
        series = macro.get(series_id) or []
        if not series:
            continue
        latest = series[-1]
        try:
            age = (as_of - date.fromisoformat(str(latest["date"]))).days
        except ValueError:
            age = 0
        if age > 400:
            skipped.append(str(latest["indicator"]))
            continue
        previous = series[-2] if len(series) > 1 else None
        value = float(latest["value"])
        change = value - float(previous["value"]) if previous else None
        if series_id in ("DGS10", "FEDFUNDS", "UNRATE"):
            value_text = f"{value:.2f}%"
            change_text = "—" if change is None else f"{change:+.2f} pp"
        else:
            value_text = f"{value:,.2f}"
            change_text = "—" if change is None else f"{change:+,.2f}"
        rows.append([latest["indicator"], value_text, str(latest["date"]), change_text])
    return rows, skipped


def parse_frontmatter(markdown: str) -> dict[str, Any]:
    """Read the small frontmatter this renderer writes, without a YAML dependency."""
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
    global CHARTS, COVERS
    parser = argparse.ArgumentParser(description="render the daily market note")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--date", default=date.today().isoformat())
    parser.add_argument("--run-id", default=datetime.now().strftime("%Y%m%d_%H%M%S"))
    parser.add_argument("--site", default=str(SITE))
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"database not found: {db_path}", file=sys.stderr)
        return 1

    bundle = OUTBOX / args.run_id
    assets_dir = bundle / "assets"
    CHARTS = assets_dir
    COVERS = assets_dir
    asset_base = f"/assets/published/market-quant/{args.date}/"
    cover_url = asset_base + "cover.svg"
    bundle.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    series = load_series(con)
    macro = load_macro(con)
    con.close()

    index_metrics = []
    for symbol in CN_INDEXES + US_INDEXES:
        item = metrics(series, symbol)
        if item:
            index_metrics.append(item)
    stock_metrics = []
    for symbol in CN_STOCKS + US_STOCKS:
        item = metrics(series, symbol)
        if item:
            stock_metrics.append(item)

    csi = next((item for item in index_metrics if item["symbol"] == "sh000300"), None)
    if csi is None:
        print("CSI 300 data missing; refusing to publish", file=sys.stderr)
        return 1

    up = sum(1 for item in stock_metrics if (item.get("pct1") or 0) > 0.05)
    down = sum(1 for item in stock_metrics if (item.get("pct1") or 0) < -0.05)
    breadth = up / max(1, up + down) if (up + down) else 0.5
    regime_data = regime(csi, breadth)

    # Correlation on common trading dates.
    corr_symbols = ["sh000300", "sh000001", "^GSPC", "^IXIC"]
    maps = {
        symbol: {item["date"]: float(item["close"]) for item in (series.get(symbol) or [])}
        for symbol in corr_symbols
    }
    common = sorted(set.intersection(*[set(m.keys()) for m in maps.values()])) if all(maps.values()) else []
    matrix: list[list[float | None]] = []
    labels: list[str] = []
    if len(common) >= 12:
        common = common[-40:]
        rets = {
            symbol: [
                max(-0.12, min(0.12, maps[symbol][common[i]] / maps[symbol][common[i - 1]] - 1.0))
                for i in range(1, len(common))
            ]
            for symbol in corr_symbols
        }
        labels = [DISPLAY[symbol][0] for symbol in corr_symbols]
        for left in corr_symbols:
            row = []
            for right in corr_symbols:
                row.append(pearson(rets[left], rets[right]))
            matrix.append(row)
        chart_correlation(matrix, labels, args.date)

    macro_rows, macro_skipped = build_macro_rows(macro, date.fromisoformat(args.date))

    # Charts and cover.
    chart_indices(series, args.date)
    chart_drawdown(series, args.date)
    chart_regime(regime_data["score"], regime_data["label"], args.date)
    chart_cover(csi, args.date, csi.get("pct1"))

    # Data-quality gate before publishing.
    latest_dates = [item["date"] for item in index_metrics + stock_metrics if item.get("date")]
    latest = max(latest_dates) if latest_dates else ""
    fresh = False
    try:
        fresh = (date.fromisoformat(args.date) - date.fromisoformat(latest)).days <= 7
    except ValueError:
        fresh = False
    checks = {
        "symbols": len(index_metrics) + len(stock_metrics) >= 10,
        "sources": len(SOURCES) >= 3,
        "fresh": fresh,
        "indexes": len(index_metrics) >= 5,
    }
    if not all(checks.values()):
        DRAFTS.mkdir(parents=True, exist_ok=True)
        draft = DRAFTS / f"market-{args.date}-draft.md"
        draft.write_text(f"# 数据校验失败\n\n```json\n{json.dumps(checks, ensure_ascii=False, indent=2)}\n```\n", encoding="utf-8")
        print(f"validation failed: {checks}; draft written to {draft}", file=sys.stderr)
        return 2

    markdown = render_post(
        args.date,
        args.run_id,
        index_metrics,
        stock_metrics,
        macro_rows,
        matrix,
        labels,
        csi,
        breadth,
        regime_data,
        macro_skipped,
        asset_base=asset_base,
        cover_url=cover_url,
    )
    post_path = bundle / "post.md"
    post_path.write_text(markdown, encoding="utf-8")
    front = parse_frontmatter(markdown)
    assets = [
        {
            "source": f"assets/{file.name}",
            "target": f"assets/published/market-quant/{args.date}/{file.name}",
        }
        for file in sorted(assets_dir.iterdir())
        if file.is_file()
    ]
    manifest = {
        "schemaVersion": 1,
        "workflow": "market-quant",
        "runId": args.run_id,
        "createdAt": datetime.now().isoformat(timespec="seconds"),
        "post": {
            "slug": f"market-{args.date}",
            "category": "market",
            "date": args.date,
            "file": f"market/{args.date}.md",
            "title": front.get("title", f"{args.date} 市场量化日报"),
            "summary": front.get("summary", ""),
            "tags": front.get("tags", ["量化日报"]),
            "cover": cover_url,
            "content": "post.md",
        },
        "assets": assets,
        "checks": {
            "dataDate": latest,
            "sources": len(SOURCES),
            "symbols": len(index_metrics) + len(stock_metrics),
            "regime": regime_data["label"],
            "score": round(regime_data["score"], 1),
        },
    }
    (bundle / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    status_path = HERE / "status.json"
    history = []
    if status_path.exists():
        try:
            previous = json.loads(status_path.read_text(encoding="utf-8"))
            history = previous.get("history") or []
        except json.JSONDecodeError:
            history = []
    entry = {
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "status": "ok",
        "duration": "",
        "symbols": len(index_metrics) + len(stock_metrics),
        "dataDate": latest,
        "post": str(post_path.relative_to(HERE)).replace("\\", "/"),
        "bundle": str(bundle.relative_to(HERE)).replace("\\", "/"),
        "runId": args.run_id,
        "sources": len(SOURCES),
        "regime": regime_data["label"],
        "score": round(regime_data["score"], 1),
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
