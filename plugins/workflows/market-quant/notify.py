#!/usr/bin/env python3
"""市场量化日报 · 推送通知（只用标准库）。

读取 status.json 的 lastRun（以及对应 outbox 里的 post.md 前言），拼一条短消息，
按 NOTIFY_KIND 推送到聊天机器人 / 邮件。只做一件事，失败不影响工作流结果。

用法:
    python3 notify.py                       # 读环境变量，推送最近一次运行
    python3 notify.py --dry-run             # 只打印消息，不发送
    python3 notify.py --failed "原因"        # 发一条失败告警
    python3 notify.py --selftest            # 本地起 mock 服务，验证四种 webhook 负载

环境变量（建议写在 /etc/jixia/market-quant.env）:
    NOTIFY_KIND    none | wecom | feishu | dingtalk | serverchan | telegram | smtp
    NOTIFY_WEBHOOK 企业微信/飞书/钉钉机器人完整 webhook URL；
                   serverchan 填 SendKey；telegram 填 bot token
    NOTIFY_TARGET  telegram 的 chat_id（smtp 用 SMTP_TO）
    JIXIA_PUBLIC_URL 站点公网地址；不填则读 site.config.json 的 url
    SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASS / SMTP_FROM / SMTP_TO / SMTP_SSL
"""

from __future__ import annotations

import argparse
import json
import os
import re
import smtplib
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

UA = "JIXIA-market-quant/1.0"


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


def compose(plugin_dir: Path, site_dir: Path, failed: str = "") -> tuple[str, str]:
    if failed:
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        title = "市场量化日报 · 运行失败"
        text = (
            f"市场量化工作流运行失败（{now}）。\n"
            f"原因：{failed}\n"
            "请在服务器上查看：journalctl -u market-quant.service -n 80 --no-pager"
        )
        return title, text

    status = read_json(plugin_dir / "status.json", {}) or {}
    run = status.get("lastRun") or {}
    if not run:
        return "市场量化日报", "status.json 里还没有运行记录。"

    bundle = plugin_dir / str(run.get("bundle", ""))
    post_path = bundle / "post.md"
    try:
        post = post_path.read_text(encoding="utf-8")
    except OSError:
        post = ""
    meta = front_matter(post) if post else {}
    date = str(meta.get("date") or str(run.get("date", ""))[:10])
    title = str(meta.get("title") or f"{date} 市场量化日报")
    headline = title.split("｜", 1)[1] if "｜" in title else title
    summary = str(meta.get("summary") or "")
    match = re.search(r"一句话结论\*\*：(.+)", post)
    conclusion = match.group(1).strip() if match else ""
    data_date = str(meta.get("data_date") or run.get("dataDate") or "")

    url = ""
    public = load_public_url(site_dir)
    if public:
        slug = f"market-{date}"
        url = f"{public}/posts/{slug}/"

    lines = [f"【市场量化日报】{date}"]
    basis = conclusion or summary or headline
    if headline and headline not in basis:
        lines.append(headline)
    if basis:
        lines.append(basis)
    if data_date and f"截至 {data_date}" not in basis:
        lines.append(f"数据截至 {data_date} 收盘")
    if url:
        lines.append(f"全文：{url}")
    text = "\n".join(line for line in lines if line)
    return f"市场量化日报 · {date}", text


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


def send(kind: str, title: str, text: str, webhook: str, target: str = "") -> None:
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
        print("[notify] wecom 推送成功")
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
    server.shutdown()
    print(f"[notify] selftest OK: {len(captured)} payloads verified")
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

    if args.dry_run:
        print("----- dry run -----")
        print(title)
        print(text)
        print("-------------------")
        return 0

    kind = env("NOTIFY_KIND", "none").strip().lower()
    try:
        send(kind, title, text, env("NOTIFY_WEBHOOK"), env("NOTIFY_TARGET"))
    except Exception as error:  # noqa: BLE001
        print(f"[notify] 推送失败: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
