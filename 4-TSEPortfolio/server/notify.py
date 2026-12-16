"""
notify.py - sends the result of the live parliament (reports/live_summary.json) to Bale/Telegram/email.
Run by server/weekly.sh after the notebook. Test it: python3 server/notify.py
If there are orders, they are also saved for the 8:45 reminder of the next trading day (server/morning.py).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bot"))
from alerts import add_pending, load_config, send_alerts

summary_path = ROOT / "reports" / "live_summary.json"
if not summary_path.exists():
    print("no reports/live_summary.json yet: run server/parliament_live.ipynb first")
    sys.exit(1)
s = json.loads(summary_path.read_text(encoding="utf-8"))
mode = "FULL REVIEW: trade the orders" if s["mode"] == "review" else "QUICK CHECK"
lines = [f"TSE parliament - {s['date']} - {mode} (Commons style: {s.get('style', '?')})",
         f"House of Lords: {s['lords']} (thermometer {s['thermometer']:.0f}, {s['lords_ma']}-day average)"]
if s["orders"]:
    lines.append("Orders:")
    lines += [f"  {o['what']} {o['symbol']} - {o['why']}" for o in s["orders"]]
else:
    lines.append("Orders: none")
replace = [h["symbol"] for h in s["holdings"] if h["action"] != "keep"]
if replace and s["mode"] == "check":
    lines.append("To replace at the next full review: " + ", ".join(replace))
lines.append("Portfolio: " + ", ".join(f"{p['symbol']} {p['weight']:.0%}" for p in s["picks"]))
text = "\n".join(lines)
if s["orders"]:
    add_pending("orders", s["date"], [f"Orders of the parliament ({s['date']}):"]
                + [f"  {o['what']} {o['symbol']}" for o in s["orders"]])
print(text)
cfg = load_config()
print("sent:", ", ".join(send_alerts(cfg, text)) if cfg else "no bot/alerts.json")
