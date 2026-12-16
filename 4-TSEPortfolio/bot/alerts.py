"""
alerts.py - sends a short text, or a file (an HTML report), to Bale, Telegram and/or email.

The settings (bot token, chat id, email password) are in bot/alerts.json, which is never pushed
to GitHub. Copy bot/alerts.example.json to bot/alerts.json and fill in what you use.

Test it:  python3 bot/alerts.py "hello"
A file:   python3 bot/alerts.py --file reports/risk_report.html "Risk report"
"""
from __future__ import annotations

import json
import mimetypes
import smtplib
import sys
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import requests

CONFIG = Path(__file__).resolve().parent / "alerts.json"
PENDING = Path(__file__).resolve().parents[1] / "reports" / "pending.json"   # actions for the next trading morning


def add_pending(kind: str, date: str, lines: list[str]) -> None:
    """Remembers something you must do on the next trading day; server/morning.py reminds you at 8:45.
    A newer item of the same kind replaces the older one (e.g. this week's orders replace last week's)."""
    items = json.loads(PENDING.read_text(encoding="utf-8")) if PENDING.exists() else []
    items = [i for i in items if i.get("kind") != kind]
    items.append({"kind": kind, "date": date, "lines": lines})
    PENDING.parent.mkdir(parents=True, exist_ok=True)
    PENDING.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def load_config() -> dict | None:
    """The alert settings, or None if bot/alerts.json does not exist."""
    if not CONFIG.exists():
        return None
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def send_alerts(cfg: dict, text: str) -> list[str]:
    sent = []
    for name, base in (("bale", "https://tapi.bale.ai"), ("telegram", "https://api.telegram.org")):
        c = cfg.get(name) or {}
        if c.get("token") and c.get("chat_id"):
            try:
                r = requests.post(f"{base}/bot{c['token']}/sendMessage",
                                  json={"chat_id": c["chat_id"], "text": text}, timeout=20)
                sent.append(f"{name}: {'ok' if r.ok else r.status_code}")
            except Exception as e:
                sent.append(f"{name}: {type(e).__name__}")
    e = cfg.get("email") or {}
    if e.get("smtp_host") and e.get("to"):
        try:
            msg = MIMEText(text, _charset="utf-8")
            msg["Subject"], msg["From"], msg["To"] = "TSE risk monitor", e["user"], e["to"]
            with smtplib.SMTP_SSL(e["smtp_host"], int(e.get("port", 465)), timeout=30) as s:
                s.login(e["user"], e["password"])
                s.send_message(msg)
            sent.append("email: ok")
        except Exception as ex:
            sent.append(f"email: {type(ex).__name__}")
    return sent


def send_file(cfg: dict, path: str | Path, caption: str = "") -> list[str]:
    """Sends a file as a document (opens in the phone's browser for .html)."""
    path = Path(path)
    if not path.exists():
        return [f"no file {path}"]
    sent = []
    for name, base in (("bale", "https://tapi.bale.ai"), ("telegram", "https://api.telegram.org")):
        c = cfg.get(name) or {}
        if c.get("token") and c.get("chat_id"):
            try:
                with path.open("rb") as f:
                    r = requests.post(f"{base}/bot{c['token']}/sendDocument",
                                      data={"chat_id": c["chat_id"], "caption": caption},
                                      files={"document": (path.name, f, mimetypes.guess_type(path.name)[0] or "text/plain")},
                                      timeout=120)
                sent.append(f"{name}: {'ok' if r.ok else r.status_code}")
            except Exception as e:
                sent.append(f"{name}: {type(e).__name__}")
    e = cfg.get("email") or {}
    if e.get("smtp_host") and e.get("to"):
        try:
            msg = MIMEMultipart()
            msg["Subject"], msg["From"], msg["To"] = caption or path.name, e["user"], e["to"]
            msg.attach(MIMEText(caption or path.name, _charset="utf-8"))
            part = MIMEApplication(path.read_bytes(), Name=path.name)
            part["Content-Disposition"] = f'attachment; filename="{path.name}"'
            msg.attach(part)
            with smtplib.SMTP_SSL(e["smtp_host"], int(e.get("port", 465)), timeout=60) as s:
                s.login(e["user"], e["password"])
                s.send_message(msg)
            sent.append("email: ok")
        except Exception as ex:
            sent.append(f"email: {type(ex).__name__}")
    return sent


if __name__ == "__main__":
    cfg = load_config()
    if cfg is None:
        print(f"No {CONFIG}. Copy alerts.example.json to alerts.json and fill it in.")
        sys.exit(1)
    args = sys.argv[1:]
    if args[:1] == ["--file"] and len(args) >= 2:
        print(", ".join(send_file(cfg, args[1], " ".join(args[2:]))) or "nothing configured")
    else:
        print(", ".join(send_alerts(cfg, " ".join(args) or "test from 4-TSEPortfolio")) or "nothing configured")
