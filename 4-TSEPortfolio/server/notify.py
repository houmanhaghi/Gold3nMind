"""
notify.py - sends the result of the live parliament (reports/live_summary.json) to Bale/Telegram/email.
Run by server/weekly.sh after the notebook. Test it: python3 server/notify.py
With --reminder (Saturday morning cron) it resends the latest orders with today's House of Lords verdict.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bot"))
from alerts import load_config, send_alerts

summary_path = ROOT / "reports" / "live_summary.json"
if not summary_path.exists():
    print("no reports/live_summary.json yet: run server/parliament_live.ipynb first")
    sys.exit(1)
s = json.loads(summary_path.read_text(encoding="utf-8"))
mode = "FULL REVIEW: trade the orders" if s["mode"] == "review" else "QUICK CHECK"
lines = [f"TSE parliament - {s['date']} - {mode} (Commons style: {s.get('style', '?')})",
         f"House of Lords: {s['lords']} (thermometer {s['thermometer']:.0f}, {s['lords_ma']}-day average)"]
if "--reminder" in sys.argv:
    state_path = ROOT / "reports" / "risk_state.json"        # written by the daily risk monitor
    st = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    head = ["REMINDER: the market opens at 9:00. Sell first, then buy, with limit orders.",
            "A buy stuck in a buy queue: skip it this week. A sell stuck in a sell queue: keep it."]
    if st.get("lords") == "OUT":
        head.insert(0, f"HOUSE OF LORDS IS OUT since the last check ({st.get('date')}): do NOT buy, move to dollars.")
    elif st:
        head.append(f"House of Lords on {st.get('date')}: {st.get('lords')} (thermometer {st.get('risk')})")
    lines = head + [""] + lines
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
print(text)
cfg = load_config()
print("sent:", ", ".join(send_alerts(cfg, text)) if cfg else "no bot/alerts.json")
