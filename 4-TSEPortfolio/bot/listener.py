"""
listener.py - lets you talk to the bot: tell it what you bought or sold, and it updates symbols.csv
(mine = 1 / 0), records the trade in data/trades.csv and pushes both to GitHub.

Runs all the time on the server as a service (server/tse-bot.service). It only answers the chat
in bot/alerts.json (your own chat); messages from anyone else are ignored.

Messages it understands (Persian words work too):
    /buy  SYMBOL [shares] [price]        e.g.  /buy شتاب 1000 25400      or   خریدم شتاب
    /sell SYMBOL [shares] [price]        e.g.  /sell نیرو                or   فروختم نیرو
    several symbols at once:                   /buy شتاب نیرو رایا
    /holdings   what you hold now (mine = 1)
    /orders     the latest orders of the parliament
    /report     the latest risk report and parliament report as files
    /help       this list
Test without the bot:  python3 bot/listener.py --test "/buy شتاب 100 25000"
"""
from __future__ import annotations

import csv
import datetime as dt
import difflib
import fcntl
import json
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "utils"))
sys.path.insert(0, str(ROOT / "bot"))
import tse_common as tc                      # noqa: E402
from alerts import load_config, send_file    # noqa: E402

SYMBOLS = ROOT / "symbols.csv"
UNIVERSE = ROOT / "universe.csv"
TRADES = ROOT / "data" / "trades.csv"
GIT_LOCK = "/tmp/tse-git.lock"
BUY_WORDS = {"/buy", "buy", "خرید", "خریدم", "بخر"}
SELL_WORDS = {"/sell", "sell", "فروش", "فروختم", "بفروش"}
SYM_COLS = ["symbol", "code", "kind", "sector", "mine"]


# ----------------------------------------------------------------------------- files
def read_csv(path: Path) -> list[dict]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_symbols(rows: list[dict]) -> None:
    with SYMBOLS.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SYM_COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def find_symbol(word: str, universe: list[dict]) -> tuple[dict | None, list[str]]:
    """The universe row for a typed symbol, or None plus close matches."""
    key = tc.normalize(word)
    for r in universe:
        if tc.normalize(r["symbol"]) == key:
            return r, []
    names = [r["symbol"] for r in universe]
    return None, difflib.get_close_matches(word, names, n=3, cutoff=0.6)


def jalali_now() -> str:
    import pandas as pd
    return tc.jalali_str(pd.Timestamp.now().normalize())


def git_push(message: str) -> str:
    """Commit symbols.csv and trades.csv and push, sharing a lock with the cron jobs."""
    with open(GIT_LOCK, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
        run("add", "symbols.csv", "data/trades.csv")
        if run("diff", "--cached", "--quiet").returncode == 0:
            return "nothing to push"
        run("commit", "-q", "-m", message)
        ok = run("pull", "--rebase", "--autostash", "-q").returncode == 0 and run("push", "-q").returncode == 0
        return "saved on GitHub" if ok else "saved on the server; push to GitHub failed (will go with the next daily push)"


# ----------------------------------------------------------------------------- commands
def trade(side: str, words: list[str]) -> str:
    universe = read_csv(UNIVERSE)
    rows = read_csv(SYMBOLS)
    for r in rows:
        r.setdefault("mine", "0")
    # parse: SYMBOL [shares] [price] SYMBOL ...
    items, cur = [], None
    for w in words:
        n = tc.normalize(w).replace(",", "").replace("٬", "")
        if n.replace(".", "", 1).isdigit() and cur is not None:
            cur["nums"].append(float(n))
        else:
            cur = {"word": w, "nums": []}
            items.append(cur)
    if not items:
        return "Which symbol? e.g. /buy شتاب 1000 25400"
    done, problems, log = [], [], []
    today = jalali_now()
    for it in items:
        u, close = find_symbol(it["word"], universe)
        if u is None:
            problems.append(f"{it['word']}: not found" + (f" (did you mean {', '.join(close)}?)" if close else ""))
            continue
        row = next((r for r in rows if tc.normalize(r["symbol"]) == tc.normalize(u["symbol"])), None)
        if row is None:
            row = {c: u.get(c, "") for c in SYM_COLS}
            rows.append(row)
        row["mine"] = "1" if side == "BUY" else "0"
        shares = int(it["nums"][0]) if len(it["nums"]) > 0 else ""
        price = it["nums"][1] if len(it["nums"]) > 1 else ""
        log.append({"jdate": today, "time": dt.datetime.now().strftime("%H:%M"), "side": side,
                    "symbol": u["symbol"], "code": u.get("code", ""), "shares": shares, "price": price})
        done.append(u["symbol"] + (f" {shares:,} shares" if shares != "" else "") + (f" at {price:,.0f}" if price != "" else ""))
    if done:
        write_symbols(rows)
        new = not TRADES.exists()
        TRADES.parent.mkdir(parents=True, exist_ok=True)
        with TRADES.open("a", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["jdate", "time", "side", "symbol", "code", "shares", "price"])
            if new:
                w.writeheader()
            w.writerows(log)
    out = []
    if done:
        out.append(("Bought: " if side == "BUY" else "Sold: ") + ", ".join(done))
        out.append(git_push(f"bot: {side.lower()} {' '.join(d.split()[0] for d in done)}"))
        held = [r["symbol"] for r in rows if str(r.get("mine")) == "1"]
        out.append(f"You now hold {len(held)}: " + (", ".join(held) if held else "nothing"))
    out += problems
    return "\n".join(out)


def holdings() -> str:
    held = [r["symbol"] for r in read_csv(SYMBOLS) if str(r.get("mine")) == "1"]
    return f"You hold {len(held)}: " + (", ".join(held) if held else "nothing")


def orders() -> str:
    p = ROOT / "reports" / "live_summary.json"
    if not p.exists():
        return "No parliament result yet."
    s = json.loads(p.read_text(encoding="utf-8"))
    lines = [f"Parliament {s['date']} - House of Lords: {s['lords']}"]
    lines += [f"  {o['what']} {o['symbol']}" for o in s.get("orders", [])] or ["  no orders"]
    return "\n".join(lines)


def help_text() -> str:
    return ("/buy SYMBOL [shares] [price]  - e.g. /buy شتاب 1000 25400 (or: خریدم شتاب)\n"
            "/sell SYMBOL [shares] [price] - e.g. /sell نیرو (or: فروختم نیرو)\n"
            "several at once: /buy شتاب نیرو رایا\n"
            "/holdings - what you hold\n/orders - latest orders\n/report - latest reports as files")


def answer(text: str, cfg: dict | None = None) -> str | None:
    words = text.replace("،", " ").split()
    if not words:
        return None
    cmd = tc.normalize(words[0]).lower().split("@")[0]
    if cmd in BUY_WORDS:
        return trade("BUY", words[1:])
    if cmd in SELL_WORDS:
        return trade("SELL", words[1:])
    if cmd in ("/holdings", "دارایی", "داراییها", "پورتفولیو", "سبد"):
        return holdings()
    if cmd in ("/orders", "سفارش", "سفارشها", "شفارشات", "شفارش ها"):
        return orders()
    if cmd in ("/report", "گزارش", "گزارش ها", "گزارشات"):
        if cfg:
            for f, cap in (("risk_report.html", "Risk report"), ("parliament_live.html", "Parliament report")):
                send_file(cfg, ROOT / "reports" / f, cap)
        return "Sending the latest reports..."
    return help_text()


# ----------------------------------------------------------------------------- main loop
def main() -> int:
    if sys.argv[1:2] == ["--test"]:
        print(answer(" ".join(sys.argv[2:])))
        return 0
    cfg = load_config()
    if not cfg or not (cfg.get("bale") or {}).get("token"):
        print("bot/alerts.json has no Bale token")
        return 1
    token, my_chat = cfg["bale"]["token"], str(cfg["bale"]["chat_id"])
    base = f"https://tapi.bale.ai/bot{token}"
    offset = None
    print("listening...", flush=True)
    while True:
        try:
            r = requests.get(f"{base}/getUpdates", params={"offset": offset, "timeout": 25}, timeout=40)
            for up in r.json().get("result", []):
                offset = up["update_id"] + 1
                msg = up.get("message") or {}
                chat = str((msg.get("chat") or {}).get("id", ""))
                text = msg.get("text") or ""
                if chat != my_chat or not text:
                    continue                                  # only your own chat
                print(dt.datetime.now().strftime("%F %H:%M"), "<", text, flush=True)
                reply = answer(text, cfg)
                if reply:
                    requests.post(f"{base}/sendMessage", json={"chat_id": my_chat, "text": reply}, timeout=20)
        except Exception as e:
            print("error:", type(e).__name__, e, flush=True)
            time.sleep(15)


if __name__ == "__main__":
    sys.exit(main())
