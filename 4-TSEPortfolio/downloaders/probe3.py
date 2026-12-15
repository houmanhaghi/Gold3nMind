"""
probe3.py - checks the new data sources: treasury-bill yields and a few candidate places
for fund NAV history. Writes probe3_report.txt. Run it with VPN OFF and send me the report.

    python3 downloaders/probe3.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))   # shared modules live in utils/
import json
import traceback
from pathlib import Path

from tse_common import LEX, SESSION

HERE = Path(__file__).resolve().parents[1]          # the project folder (4-TSEPortfolio)
TS = "https://cdn.tsetmc.com/api"
REF = {"Referer": "https://www.tsetmc.com/"}
AYAR = "34144395039913458"
BILL = LEX["treasury_bill_words"][0]

CHECKS = [
    ("search treasury bills", f"{TS}/Instrument/GetInstrumentSearch/{BILL}"),
    ("ETF NAV today (AYAR)", f"{TS}/Fund/GetETFByInsCode/{AYAR}"),
    ("candidate: fund NAV history (AYAR)", f"{TS}/Fund/GetETFHistory/{AYAR}"),
    ("candidate: fund NAV daily list (AYAR)", f"{TS}/Fund/GetFundDailyList/{AYAR}/0"),
    ("candidate: instrument history (AYAR)", f"{TS}/Instrument/GetInstrumentHistory/{AYAR}"),
    ("sector list", f"{TS}/StaticData/GetStaticData"),
]


def shape(data, depth=0):
    if depth > 3:
        return "..."
    if isinstance(data, dict):
        return {k: shape(v, depth + 1) for k, v in list(data.items())[:40]}
    if isinstance(data, list):
        items = [shape(x, depth + 1) for x in data[:2]] + ([shape(data[-1], depth + 1)] if len(data) > 2 else [])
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
    print(f"{name:42s} {status}", flush=True)

# end to end: the yield calculation of fetch_rates.py on the first live bill
lines.append("===== fetch_rates end to end")
try:
    import fetch_rates as fr
    from fetch_data import fetch_daily_rows, parse_rows
    bills = fr.list_bills()
    lines.append(f"{len(bills)} bills; first five: " + "; ".join(f"{b['symbol']} {b['maturity'].date()}" for b in bills[:5]))
    live = [b for b in bills if b["maturity"] > __import__("pandas").Timestamp.today()]
    if live:
        b = live[0]
        y = fr.daily_yields(parse_rows(fetch_daily_rows(b["ins"], 0)), b["maturity"])
        lines.append(f"{b['symbol']}: {len(y)} traded days, last yield {y['ytm'].iloc[-1]:.1%}" if len(y) else f"{b['symbol']}: no traded days")
    print("fetch_rates end to end                     ok")
except Exception:
    lines.append("ERROR:\n" + traceback.format_exc(limit=2))
    print("fetch_rates end to end                     ERROR")

report = HERE / "probe3_report.txt"
report.write_text("\n".join(lines), encoding="utf-8")
print(f"\nWrote {report}")
