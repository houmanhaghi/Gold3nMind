"""
probe2.py — checks the data sources for phase 2 (money flow, fund NAV, EPS) and
writes probe2_report.txt. Run it with VPN OFF and send me probe2_report.txt.

    python3 downloaders/probe2.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))   # shared modules live in utils/
import json
import traceback
from pathlib import Path

from tse_common import SESSION

HERE = Path(__file__).resolve().parents[1]          # the project folder (4-TSEPortfolio)
TS = "https://cdn.tsetmc.com/api"
REF = {"Referer": "https://www.tsetmc.com/"}
FMELI, AYAR, AHROM = "35425587644337450", "34144395039913458", "17914401175772326"

CHECKS = [
    ("money flow history (FMELI)", f"{TS}/ClientType/GetClientTypeHistory/{FMELI}"),
    ("money flow history, last 30 (FMELI)", f"{TS}/ClientType/GetClientTypeHistory/{FMELI}/30"),
    ("money flow today (FMELI)", f"{TS}/ClientType/GetClientType/{FMELI}/1/0"),
    ("instrument info / EPS (FMELI)", f"{TS}/Instrument/GetInstrumentInfo/{FMELI}"),
    ("closing price info (FMELI)", f"{TS}/ClosingPrice/GetClosingPriceInfo/{FMELI}"),
    ("ETF NAV (AYAR)", f"{TS}/Fund/GetETFByInsCode/{AYAR}"),
    ("ETF NAV (AHROM)", f"{TS}/Fund/GetETFByInsCode/{AHROM}"),
    ("instrument info (AHROM)", f"{TS}/Instrument/GetInstrumentInfo/{AHROM}"),
]


def shape(data, depth=0):
    if depth > 3:
        return "..."
    if isinstance(data, dict):
        return {k: shape(v, depth + 1) for k, v in list(data.items())[:40]}
    if isinstance(data, list):
        items = [shape(x, depth + 1) for x in data[:1]] + ([shape(data[-1], depth + 1)] if len(data) > 1 else [])
        return [f"list of {len(data)}", *items]
    return repr(data)[:80]


lines = []
for name, url in CHECKS:
    lines.append(f"===== {name}\n{url}")
    status = "ERROR"
    try:
        r = SESSION.get(url, headers=REF, timeout=30)
        status = f"HTTP {r.status_code}, {len(r.content):,} bytes"
        lines.append(status)
        try:
            lines.append(json.dumps(shape(r.json()), ensure_ascii=False, indent=1)[:3500])
        except ValueError:
            lines.append("not JSON: " + r.text[:400])
    except Exception:
        lines.append("ERROR:\n" + traceback.format_exc(limit=1))
    lines.append("")
    print(f"{name:38s} {status}", flush=True)

report = HERE / "probe2_report.txt"
report.write_text("\n".join(lines), encoding="utf-8")
print(f"\nWrote {report}")
