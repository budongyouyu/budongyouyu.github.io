#!/usr/bin/env python3
"""arXiv 每日导读 · 推送通知（只用标准库）。

读取 status.json 的 lastRun 与对应 outbox 的 manifest/post.md 以及 data 目录下的
heat/papers/summaries JSON，拼一条带关键数据（研究热度 + 10 篇标题）的消息推送；
企业微信渠道还会把 outbox/assets 里的热度图 SVG 转成 PNG 作为图片消息发送
（需要系统里有 rsvg-convert 与中文字体）。

用法:
    python3 notify.py                       # 读环境变量，推送最近一次运行
    python3 notify.py --dry-run             # 只打印消息与将发送的图表
    python3 notify.py --failed "原因"        # 发一条失败告警
    python3 notify.py --selftest            # 本地起 mock 服务验证负载

环境变量同 market-quant/notify.py（NOTIFY_KIND / NOTIFY_WEBHOOK / NOTIFY_TARGET /
JIXIA_PUBLIC_URL / SMTP_* / NOTIFY_SERVERCHAN_URL / NOTIFY_TELEGRAM_API）。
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

UA = "JIXIA-arxiv/1.0"
CHART_SPECS = [("heat", "研究热度")]


def env(name: str, default: str = "") -> str:
    value = os.environ.get(name, "")
    return value if value else default


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def load_public_url(site_dir: Path) -> str:
    explicit = env("JIXIA_PUBLIC_URL")
    if explicit:
        return explicit.rstrip("/")
    config = read_json(site_dir / "site.config.json", {}) or {}
    url = str(config.get("url", "")).rstrip("/")
    if url.startswith("http://127.0.0.1") or url.startswith("http://localhost"):
        return ""
    return url


def pct(value) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value) * 100:+.1f}%"
    except (TypeError, ValueError):
        return "—"


def percent(value) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return "—"


def compose(plugin_dir: Path, site_dir: Path, failed: str = "") -> tuple[str, str]:
    if failed:
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        title = "arXiv 每日导读 · 运行失败"
        text = f"arXiv 工作流运行失败（{now}）。\n原因：{failed}"
        server, repo, run_id = env("GITHUB_SERVER_URL"), env("GITHUB_REPOSITORY"), env("GITHUB_RUN_ID")
        if server and repo and run_id:
            text += f"\n运行日志：{server}/{repo}/actions/runs/{run_id}"
        return title, text

    status = read_json(plugin_dir / "status.json", {}) or {}
    run = status.get("lastRun") or {}
    if not run:
        return "arXiv 每日导读", "status.json 里还没有运行记录。"

    bundle = plugin_dir / str(run.get("bundle", ""))
    manifest = read_json(bundle / "manifest.json", {}) or {}
    post = manifest.get("post") or {}
    date = str(post.get("date") or str(run.get("date", ""))[:10])
    title = str(post.get("title") or f"{date} arXiv 研究热度与论文导读")
    headline = title.split("｜", 1)[1] if "｜" in title else title

    heat = read_json(plugin_dir / "data" / f"heat-{date}.json", {}) or {}
    summary = read_json(plugin_dir / "data" / f"summaries-{date}.json", {}) or {}
    overview = str(summary.get("overview") or "")
    node = str(heat.get("nodeDate") or "")

    lines = [f"**{headline}**"]
    if overview:
        first = re.split(r"[。！？]", overview)[0].strip()
        if first:
            lines.append(first + ("" if first.endswith(("。", "！", "？")) else "。"))
    if node:
        lines.append(f"数据节点 {node}（最近有提交的日期）；近 7 日占比 / 动量：")

    fields = heat.get("fields") or []
    if fields:
        lines.append("**研究热度**")
        for field in fields[:6]:
            lines.append(
                f"· {field.get('name', '—')}：{percent(field.get('share7'))}｜{pct(field.get('momentum'))}｜{field.get('label', '—')}"
            )

    entries: list[tuple[str, str, str]] = []
    try:
        text_post = (bundle / "post.md").read_text(encoding="utf-8")
    except OSError:
        text_post = ""
    for match in re.finditer(r"^### (\d+) · (.+?)｜(.+)$", text_post, flags=re.M):
        entries.append((match.group(1), match.group(2).strip(), match.group(3).strip()))
    if not entries:
        # 退化：直接用 summaries 里的中文标题
        for pid, item in (summary.get("papers") or {}).items():
            entries.append(("", "", str(item.get("titleZh") or pid)))
    if entries:
        lines.append("")
        lines.append(f"**今日 {len(entries)} 篇精读**")
        for number, group, name in entries[:10]:
            prefix = f"{number} · {group}｜" if number else ""
            lines.append(f"· {prefix}{name}")

    url = ""
    public = load_public_url(site_dir)
    slug = post.get("slug")
    if public and slug:
        url = f"{public}/posts/{slug}/"
    if url:
        lines.append("")
        lines.append(f"[查看全文与热度图]({url})")
    return f"arXiv 研究热度与每日导读 · {date}", "\n".join(line for line in lines if line)


def find_charts(plugin_dir: Path) -> list[tuple[str, Path]]:
    status = read_json(plugin_dir / "status.json", {}) or {}
    run = status.get("lastRun") or {}
    assets = plugin_dir / str(run.get("bundle", "")) / "assets"
    charts: list[tuple[str, Path]] = []
    if assets.is_dir():
        for suffix, label in CHART_SPECS:
            for path in sorted(assets.glob(f"*{suffix}*.svg")):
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
            subprocess.run([exe, "-w", str(width), str(svg_path), "-o", str(out)],
                           check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            return out.read_bytes()
    except Exception as error:  # noqa: BLE001
        print(f"[notify] SVG 转 PNG 失败 {svg_path.name}: {error}", file=sys.stderr)
        return None


def wecom_image_payload(raw: bytes) -> dict:
    return {"msgtype": "image", "image": {"base64": base64.b64encode(raw).decode("ascii"),
                                         "md5": hashlib.md5(raw).hexdigest()}}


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
        content = (f"**{title}**\n{text}").encode("utf-8")[:4000].decode("utf-8", "ignore")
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
        status, body = _post(base.format(key=webhook), form={"title": title, "desp": text})
        payload = json.loads(body or "{}")
        if status != 200 or payload.get("code", 0) != 0:
            raise RuntimeError(f"serverchan 推送失败: HTTP {status} {body[:200]}")
        print("[notify] serverchan 推送成功")
        return

    if kind == "telegram":
        base = env("NOTIFY_TELEGRAM_API", "https://api.telegram.org")
        if not target:
            raise RuntimeError("telegram 需要 NOTIFY_TARGET = chat_id")
        status, body = _post(f"{base}/bot{webhook}/sendMessage",
                             {"chat_id": target, "text": f"{title}\n{text}", "disable_web_page_preview": False})
        payload = json.loads(body or "{}")
        if status != 200 or not payload.get("ok"):
            raise RuntimeError(f"telegram 推送失败: HTTP {status} {body[:200]}")
        print("[notify] telegram 推送成功")
        return

    if kind == "smtp":
        host, port = env("SMTP_HOST"), int(env("SMTP_PORT", "465"))
        user, password = env("SMTP_USER"), env("SMTP_PASS")
        sender = env("SMTP_FROM", user)
        to = [x.strip() for x in env("SMTP_TO", target).split(",") if x.strip()]
        if not host or not to:
            raise RuntimeError("smtp 需要 SMTP_HOST 与 SMTP_TO")
        message = EmailMessage()
        message["Subject"], message["From"], message["To"] = title, sender, ", ".join(to)
        message.set_content(text)
        if env("SMTP_SSL", "1") != "0":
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

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    os.environ["NOTIFY_SERVERCHAN_URL"] = base + "/serverchan/{key}.send"
    os.environ["NOTIFY_TELEGRAM_API"] = base + "/telegram"

    title, text = "arXiv 研究热度与每日导读 · 2026-12-12", "测试消息"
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
    server.shutdown()
    print(f"[notify] selftest OK: {len(captured)} payloads verified")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="arXiv 每日导读推送")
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
    charts = [] if args.failed else find_charts(plugin_dir)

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
        send(kind, title, text, env("NOTIFY_WEBHOOK"), env("NOTIFY_TARGET"), charts if kind == "wecom" else None)
    except Exception as error:  # noqa: BLE001
        print(f"[notify] 推送失败: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
