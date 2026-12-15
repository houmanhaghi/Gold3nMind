"""
alerts.py - sends a short text to Bale, Telegram and/or email.

The settings (bot token, chat id, email password) are in bot/alerts.json, which is never pushed
to GitHub. Copy bot/alerts.example.json to bot/alerts.json and fill in what you use.

Test it:  python3 bot/alerts.py "hello"
"""
from __future__ import annotations

import json
import smtplib
import sys
from email.mime.text import MIMEText
from pathlib import Path

import requests

CONFIG = Path(__file__).resolve().parent / "alerts.json"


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


if __name__ == "__main__":
    cfg = load_config()
    if cfg is None:
        print(f"No {CONFIG}. Copy alerts.example.json to alerts.json and fill it in.")
        sys.exit(1)
    print(", ".join(send_alerts(cfg, " ".join(sys.argv[1:]) or "test from 4-TSEPortfolio")) or "nothing configured")
