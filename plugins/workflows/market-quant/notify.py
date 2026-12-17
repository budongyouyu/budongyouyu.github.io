#!/usr/bin/env python3
"""市场量化日报 · 推送通知（只用标准库）。

读取 status.json 的 lastRun（以及对应 outbox 里的 post.md），拼一条带**关键数据**的
消息推送到聊天机器人 / 邮件；企业微信渠道还会把 outbox/assets 里的 SVG 图表
转成 PNG 后作为图片消息一起发送（需要系统里有 rsvg-convert 与中文字体）。

用法:
    python3 notify.py                       # 读环境变量，推送最近一次运行
    python3 notify.py --dry-run             # 只打印消息与将发送的图表，不发送
    python3 notify.py --failed "原因"        # 发一条失败告警
    python3 notify.py --selftest            # 本地起 mock 服务，验证 webhook 负载

环境变量（建议写在 /etc/jixia/market-quant.env）:
    NOTIFY_KIND    none | wecom | feishu | dingtalk | serverchan | telegram | smtp
    NOTIFY_WEBHOOK 企业微信/飞书/钉钉机器人完整 webhook URL；
                   serverchan 填 SendKey；telegram 填 bot token
    NOTIFY_TARGET  telegram 的 chat_id（smtp 用 SMTP_TO）
    JIXIA_PUBLIC_URL 站点公网地址；不填则读 site.config.json 的 url
    SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASS / SMTP_FROM / SMTP_TO / SMTP_SSL

企业微信图片消息：本脚本会按顺序把
    *-regime.svg / *-indices.svg / *-correlation.svg / *-drawdown.svg
转成 PNG（宽 900）后逐条发送；缺 rsvg-convert 时只发文本，不影响其他渠道。
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import smtplib
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

UA = "JIXIA-market-quant/1.0"

# (文件名后缀, 图片标题) —— 顺序即发送顺序；cover 不发。
CHART_SPECS = [
    ("-regime.svg", "市场温度"),
    ("-indices.svg", "指数走势"),
    ("-correlation.svg", "相关性"),
    ("-drawdown.svg", "回撤"),
]


def env(name: str, default: str = "") -> str:
    value = os.environ.get(name, "")
    return value if value else default


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def front_matter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    data: dict = {}
    for line in text[4:end].splitlines():
        if ":" not in line:
            continue
        key, raw = line.split(":", 1)
        raw = raw.strip()
        if raw.startswith('"') and raw.endswith('"'):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                raw = raw.strip('"')
        elif raw.startswith("[") and raw.endswith("]"):
            raw = [part.strip().strip('"') for part in raw[1:-1].split(",") if part.strip()]
        data[key.strip()] = raw
    return data


def load_public_url(site_dir: Path) -> str:
    explicit = env("JIXIA_PUBLIC_URL")
    if explicit:
        return explicit.rstrip("/")
    config = read_json(site_dir / "site.config.json", {}) or {}
    url = str(config.get("url", "")).rstrip("/")
    if url.startswith("http://127.0.0.1") or url.startswith("http://localhost"):
        return ""  # 本机地址不适合放进推送
    return url


def split_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def parse_tables(post: str) -> list[dict]:
    """把 post.md 里的 Markdown 表格抽成 [{heading, header, rows}]。"""
    lines = post.splitlines()
    tables: list[dict] = []
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:\-|]+\|\s*$", lines[i + 1]):
            header = split_row(lines[i])
            rows: list[list[str]] = []
            j = i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                rows.append(split_row(lines[j]))
                j += 1
            heading = ""
            for k in range(i - 1, -1, -1):
                stripped = lines[k].strip()
                if stripped.startswith("## ") or stripped.startswith("### "):
                    heading = stripped.lstrip("#").strip()
                    break
            tables.append({"heading": heading, "header": header, "rows": rows})
            i = j
        else:
            i += 1
    return tables


def compose(plugin_dir: Path, site_dir: Path, failed: str = "") -> tuple[str, str]:
    if failed:
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        title = "市场量化日报 · 运行失败"
        text = f"市场量化工作流运行失败（{now}）。\n原因：{failed}"
        server, repo, run_id = env("GITHUB_SERVER_URL"), env("GITHUB_REPOSITORY"), env("GITHUB_RUN_ID")
        if server and repo and run_id:
            text += f"\n运行日志：{server}/{repo}/actions/runs/{run_id}"
        return title, text

    status = read_json(plugin_dir / "status.json", {}) or {}
    run = status.get("lastRun") or {}
    if not run:
        return "市场量化日报", "status.json 里还没有运行记录。"

    bundle = plugin_dir / str(run.get("bundle", ""))
    post = ""
    try:
        post = (bundle / "post.md").read_text(encoding="utf-8")
    except OSError:
        pass
    meta = front_matter(post) if post else {}
    date = str(meta.get("date") or str(run.get("date", ""))[:10])
    title = str(meta.get("title") or f"{date} 市场量化日报")
    headline = title.split("｜", 1)[1] if "｜" in title else title
    summary = str(meta.get("summary") or "")
    match = re.search(r"一句话结论\*\*：(.+)", post)
    conclusion = match.group(1).strip() if match else ""
    data_date = str(meta.get("data_date") or run.get("dataDate") or "")

    public = load_public_url(site_dir)
    url = f"{public}/posts/market-{date}/" if public else ""

    tables = parse_tables(post)

    def find(head: str):
        for table in tables:
            if head in table["heading"]:
                return table
        return None

    lines: list[str] = []
    if headline and headline not in conclusion:
        lines.append(f"**{headline}**")
    lines.append(conclusion or summary or headline)

    temp = find("市场温度")
    if temp:
        lines.append("")
        lines.append("**市场温度**")
        for row in temp["rows"][:6]:
            if len(row) >= 3:
                lines.append(f"· {row[0]}：{row[1]}（{row[2]}）")

    index_tables = [t for t in tables if t["heading"] in ("A 股", "美股")]
    if index_tables:
        lines.append("")
        lines.append("**主要指数**（收盘｜1 日｜20 日）")
        for table in index_tables:
            for row in table["rows"]:
                if len(row) >= 5:
                    lines.append(f"· {row[0]} {row[1]}｜{row[2]}｜{row[4]}")

    pool = find("自选池")
    if pool:
        lines.append("")
        lines.append("**自选池**")
        counts = re.search(r"上涨 \*\*(\d+)\*\* 家，下跌 \*\*(\d+)\*\* 家，平盘 \*\*(\d+)\*\* 家", post)
        if counts:
            lines.append(f"上涨 {counts.group(1)} 家 / 下跌 {counts.group(2)} 家 / 平盘 {counts.group(3)} 家")
        movers: list[tuple[float, str, str]] = []
        for row in pool["rows"]:
            if len(row) >= 4:
                value = re.match(r"([+-]?\d+(?:\.\d+)?)%", row[3])
                if value:
                    movers.append((float(value.group(1)), row[0], row[3]))
        if movers:
            ordered = sorted(movers)
            losers = ordered[:2]
            gainers = sorted(movers, reverse=True)[:2]
            lines.append("领涨：" + "、".join(f"{name} {pct}" for _, name, pct in gainers))
            lines.append("领跌：" + "、".join(f"{name} {pct}" for _, name, pct in losers))

    macro = find("宏观与利率")
    if macro:
        parts = [f"{row[0]} {row[1]}" for row in macro["rows"][:2] if len(row) >= 4]
        if parts:
            lines.append("")
            lines.append("**宏观**：" + "；".join(parts))

    if data_date and f"截至 {data_date}" not in conclusion:
        lines.append(f"数据截至 {data_date} 收盘")
    if url:
        lines.append(f"[查看全文与图表]({url})")
    return f"市场量化日报 · {date}", "\n".join(line for line in lines if line)


def find_charts(plugin_dir: Path) -> list[tuple[str, Path]]:
    """按固定顺序找 outbox/<runId>/assets 下的图表 SVG。"""
    status = read_json(plugin_dir / "status.json", {}) or {}
    run = status.get("lastRun") or {}
    assets = plugin_dir / str(run.get("bundle", "")) / "assets"
    charts: list[tuple[str, Path]] = []
    if assets.is_dir():
        for suffix, label in CHART_SPECS:
            for path in sorted(assets.glob("*" + suffix)):
                charts.append((label, path))
    return charts


def svg_to_png(svg_path: Path, width: int = 900) -> bytes | None:
    exe = shutil.which("rsvg-convert")
    if not exe:
        print("[notify] 未找到 rsvg-convert，跳过图表（文本仍会发送）", file=sys.stderr)
        return None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "chart.png"
            subprocess.run(
                [exe, "-w", str(width), str(svg_path), "-o", str(out)],
                check=True, timeout=30,
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            )
            return out.read_bytes()
    except Exception as error:  # noqa: BLE001
        print(f"[notify] SVG 转 PNG 失败 {svg_path.name}: {error}", file=sys.stderr)
        return None


def wecom_image_payload(raw: bytes) -> dict:
    return {
        "msgtype": "image",
        "image": {
            "base64": base64.b64encode(raw).decode("ascii"),
            "md5": hashlib.md5(raw).hexdigest(),
        },
    }


def _post(url: str, payload: dict | None = None, form: dict | None = None, timeout: int = 15) -> tuple[int, str]:
    headers = {"User-Agent": UA}
    if form is not None:
        data = urllib.parse.urlencode(form).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"
    else:
        data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, response.read().decode("utf-8", "replace")


def send(kind: str, title: str, text: str, webhook: str, target: str = "",
         charts: list[tuple[str, Path]] | None = None) -> None:
    if kind == "none":
        print("[notify] NOTIFY_KIND=none，跳过推送。消息如下：\n" + title + "\n" + text)
        return

    if kind == "wecom":
        content = f"**{title}**\n{text}"
        content = content.encode("utf-8")[:4000].decode("utf-8", "ignore")
        status, body = _post(webhook, {"msgtype": "markdown", "markdown": {"content": content}})
        payload = json.loads(body or "{}")
        if status != 200 or payload.get("errcode", 0) != 0:
            raise RuntimeError(f"wecom 推送失败: HTTP {status} {body[:200]}")
        print("[notify] wecom 文本推送成功")
        for label, svg_path in charts or []:
            raw = svg_to_png(svg_path)
            if not raw:
                continue
            if len(raw) > 2 * 1024 * 1024:
                print(f"[notify] 跳过图表 {label}：PNG 超过 2MB", file=sys.stderr)
                continue
            status, body = _post(webhook, wecom_image_payload(raw))
            payload = json.loads(body or "{}")
            if status != 200 or payload.get("errcode", 0) != 0:
                print(f"[notify] 图表推送失败 {label}: HTTP {status} {body[:120]}", file=sys.stderr)
                continue
            print(f"[notify] wecom 图表推送成功: {label}")
            time.sleep(0.3)
        return

    if kind == "feishu":
        status, body = _post(webhook, {"msg_type": "text", "content": {"text": f"{title}\n{text}"}})
        payload = json.loads(body or "{}")
        ok = payload.get("code", payload.get("StatusCode", 0)) == 0
        if status != 200 or not ok:
            raise RuntimeError(f"feishu 推送失败: HTTP {status} {body[:200]}")
        print("[notify] feishu 推送成功")
        return

    if kind == "dingtalk":
        status, body = _post(webhook, {"msgtype": "markdown", "markdown": {"title": title, "text": f"### {title}\n\n{text}"}})
        payload = json.loads(body or "{}")
        if status != 200 or payload.get("errcode", 0) != 0:
            raise RuntimeError(f"dingtalk 推送失败: HTTP {status} {body[:200]}")
        print("[notify] dingtalk 推送成功")
        return

    if kind == "serverchan":
        base = env("NOTIFY_SERVERCHAN_URL", "https://sctapi.ftqq.com/{key}.send")
        url = base.format(key=webhook)
        status, body = _post(url, form={"title": title, "desp": text})
        payload = json.loads(body or "{}")
        if status != 200 or payload.get("code", 0) != 0:
            raise RuntimeError(f"serverchan 推送失败: HTTP {status} {body[:200]}")
        print("[notify] serverchan 推送成功")
        return

    if kind == "telegram":
        base = env("NOTIFY_TELEGRAM_API", "https://api.telegram.org")
        url = f"{base}/bot{webhook}/sendMessage"
        if not target:
            raise RuntimeError("telegram 需要 NOTIFY_TARGET = chat_id")
        status, body = _post(url, {"chat_id": target, "text": f"{title}\n{text}", "disable_web_page_preview": False})
        payload = json.loads(body or "{}")
        if status != 200 or not payload.get("ok"):
            raise RuntimeError(f"telegram 推送失败: HTTP {status} {body[:200]}")
        print("[notify] telegram 推送成功")
        return

    if kind == "smtp":
        host = env("SMTP_HOST")
        port = int(env("SMTP_PORT", "465"))
        user = env("SMTP_USER")
        password = env("SMTP_PASS")
        sender = env("SMTP_FROM", user)
        to = [x.strip() for x in env("SMTP_TO", target).split(",") if x.strip()]
        if not host or not to:
            raise RuntimeError("smtp 需要 SMTP_HOST 与 SMTP_TO")
        message = EmailMessage()
        message["Subject"] = title
        message["From"] = sender
        message["To"] = ", ".join(to)
        message.set_content(text)
        use_ssl = env("SMTP_SSL", "1") != "0"
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=20) as server:
                if user:
                    server.login(user, password)
                server.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=20) as server:
                server.starttls()
                if user:
                    server.login(user, password)
                server.send_message(message)
        print("[notify] smtp 推送成功")
        return

    raise RuntimeError(f"未知 NOTIFY_KIND: {kind}")


def selftest() -> int:
    import http.server
    import threading

    captured: list[tuple[str, str]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8")
            captured.append((self.path, body))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if self.path.startswith("/telegram"):
                self.wfile.write(b'{"ok": true}')
            elif self.path.startswith("/serverchan"):
                self.wfile.write(b'{"code": 0}')
            else:
                self.wfile.write(b'{"errcode": 0, "code": 0}')

        def log_message(self, *args):  # 静默
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    os.environ["NOTIFY_SERVERCHAN_URL"] = base + "/serverchan/{key}.send"
    os.environ["NOTIFY_TELEGRAM_API"] = base + "/telegram"

    title, text = "市场量化日报 · 2026-12-12", "测试消息\n全文：https://example.com/posts/market-2026-12-12/"
    send("wecom", title, text, base + "/wecom")
    send("feishu", title, text, base + "/feishu")
    send("dingtalk", title, text, base + "/dingtalk")
    send("serverchan", title, text, "SCTKEY")
    send("telegram", title, text, "BOTTOKEN", "12345")

    assert captured[0][0] == "/wecom" and json.loads(captured[0][1])["msgtype"] == "markdown"
    assert captured[1][0] == "/feishu" and json.loads(captured[1][1])["msg_type"] == "text"
    assert captured[2][0] == "/dingtalk" and json.loads(captured[2][1])["markdown"]["title"] == title
    assert captured[3][0] == "/serverchan/SCTKEY.send" and "title=" in captured[3][1]
    assert captured[4][0] == "/telegram/botBOTTOKEN/sendMessage"

    # 图片消息负载：1x1 透明 PNG
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
    payload = wecom_image_payload(png)
    status, body = _post(base + "/wecom", payload)
    sent = json.loads(captured[5][1])
    assert sent["msgtype"] == "image"
    assert sent["image"]["base64"] == payload["image"]["base64"]
    assert sent["image"]["md5"] == hashlib.md5(png).hexdigest()

    # 表格解析
    tables = parse_tables("## 市场温度\n\n| 指标 | 读数 | 信号 |\n|---|---|---|\n| 综合温度 | 57 / 100 | 中性偏强 |\n")
    assert tables and tables[0]["heading"] == "市场温度" and tables[0]["rows"][0][1] == "57 / 100"

    server.shutdown()
    print(f"[notify] selftest OK: {len(captured)} payloads verified (incl. image + table parse)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="市场量化日报推送")
    parser.add_argument("--plugin-dir", default=str(Path(__file__).resolve().parent))
    parser.add_argument("--site-dir", default=env("JIXIA_SITE", "/opt/jixia/site"))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--failed", default="")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()

    if args.selftest:
        return selftest()

    plugin_dir = Path(args.plugin_dir)
    site_dir = Path(args.site_dir)
    title, text = compose(plugin_dir, site_dir, args.failed)
    charts: list[tuple[str, Path]] = [] if args.failed else find_charts(plugin_dir)

    if args.dry_run:
        print("----- dry run -----")
        print(title)
        print(text)
        if charts:
            print("----- charts to send (wecom) -----")
            for label, path in charts:
                print(f"- {label}: {path.name}")
        print("-------------------")
        return 0

    kind = env("NOTIFY_KIND", "none").strip().lower()
    try:
        send(kind, title, text, env("NOTIFY_WEBHOOK"), env("NOTIFY_TARGET"),
             charts if kind == "wecom" else None)
    except Exception as error:  # noqa: BLE001
        print(f"[notify] 推送失败: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
