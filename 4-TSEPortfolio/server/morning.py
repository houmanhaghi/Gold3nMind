"""
morning.py - at 8:45 on trading days, reminds you of anything you have to do today
(new orders from the weekly parliament, a House of Lords switch, a new warning on a holding).
Sends nothing when there is nothing to do. Test it: python3 server/morning.py --dry-run
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bot"))
from alerts import PENDING, load_config, send_alerts


def main() -> int:
    items = json.loads(PENDING.read_text(encoding="utf-8")) if PENDING.exists() else []
    if not items:
        print("nothing to do today")
        return 0
    state_path = ROOT / "reports" / "risk_state.json"            # latest daily House of Lords verdict
    st = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    summary_path = ROOT / "reports" / "live_summary.json"         # latest weekly picks
    s = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    kinds = {i["kind"]: i for i in items}
    lines = ["TO DO TODAY (the market opens at 9:00)"]
    if st.get("lords") == "OUT":
        lines.append(f"HOUSE OF LORDS IS OUT ({st.get('date')}): sell everything and move to dollars. Ignore any buy below.")
    elif "lords" in kinds and s.get("picks"):
        lines.append("House of Lords is back IN: buy the latest picks of the parliament ("
                     + s.get("date", "?") + "): " + ", ".join(f"{p['symbol']} {p['weight']:.0%}" for p in s["picks"]))
    for kind in ("lords", "orders", "warnings"):
        if kind in kinds:
            lines += [""] + kinds[kind]["lines"]
    lines += ["", "Sell first, then buy, with limit orders. A buy stuck in a buy queue: skip it this week. "
              "A sell stuck in a sell queue: keep it. Afterwards set mine=1/0 in symbols.csv and push."]
    text = "\n".join(lines)
    print(text)
    if "--dry-run" in sys.argv:
        return 0
    cfg = load_config()
    sent = send_alerts(cfg, text) if cfg else []
    print("sent:", ", ".join(sent) or "no bot/alerts.json")
    if any(x.endswith("ok") for x in sent):                       # remind only once
        PENDING.rename(PENDING.with_name("pending_sent.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
