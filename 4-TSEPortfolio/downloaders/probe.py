"""
probe.py — checks the data sources and writes probe_report.txt.
Run it with VPN OFF and send probe_report.txt if anything fails.

    python3 downloaders/probe.py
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
WATCH = {"market": 0, "industrialGroup": "", "showTraded": "false", "withBestLimits": "false",
         "hEven": 0, "RefID": 0} | {f"paperTypes[{i}]": i + 1 for i in range(9)}

CHECKS = [
    ("market watch", f"{TS}/ClosingPrice/GetMarketWatch", WATCH),
    ("market map 1/1", f"{TS}/ClosingPrice/GetMarketMap", {"market": 1, "size": 1920, "sector": 0, "typeSelected": 1}),
    ("market map 2/1", f"{TS}/ClosingPrice/GetMarketMap", {"market": 2, "size": 1920, "sector": 0, "typeSelected": 1}),
    ("index companies", f"{TS}/ClosingPrice/GetIndexCompany/32097828799138957", None),
    ("instrument info FMELI", f"{TS}/Instrument/GetInstrumentInfo/35425587644337450", None),
    ("search first letter", f"{TS}/Instrument/GetInstrumentSearch/{LEX['search_letters'][0]}", None),
    ("search a fund name", f"{TS}/Instrument/GetInstrumentSearch/{LEX['asset_class_words']['leveraged'][0]}", None),
]


def shape(data, depth=0):
    if depth > 3:
        return "..."
    if isinstance(data, dict):
        return {k: shape(v, depth + 1) for k, v in list(data.items())[:30]}
    if isinstance(data, list):
        return [f"list of {len(data)}", *(shape(x, depth + 1) for x in data[:2])]
    return repr(data)[:80]


lines = []


def section(name, fn):
    lines.append(f"===== {name}")
    try:
        msg = fn()
        status = "OK"
    except Exception:
        msg = "ERROR:\n" + traceback.format_exc(limit=2)
        status = "ERROR"
    lines.append(msg)
    lines.append("")
    print(f"{name:28s} {status}", flush=True)


for name, url, params in CHECKS:
    def fn(url=url, params=params):
        r = SESSION.get(url, params=params, headers=REF, timeout=25)
        out = f"{r.url}\nstatus: {r.status_code}  bytes: {len(r.content)}\n"
        try:
            return out + json.dumps(shape(r.json()), ensure_ascii=False, indent=1)[:2500]
        except ValueError:
            return out + "not JSON: " + r.text[:500]
    section(name, fn)


def tgju_end_to_end():
    import fetch_macro
    s = fetch_macro.fetch_tgju("price_dollar_rl")
    return f"{len(s)} days parsed\n{s.tail(3).to_string()}"


def prices_end_to_end():
    import fetch_data
    df = fetch_data.rows_to_frame(fetch_data.fetch_daily_rows("35425587644337450"))
    return f"{len(df)} days\n{df[['jdate', 'close', 'yesterday', 'ret', 'adj_close']].tail(3).to_string()}"


section("tgju dollar (full parse)", tgju_end_to_end)
section("FMELI prices (full parse)", prices_end_to_end)

report = HERE / "probe_report.txt"
report.write_text("\n".join(lines), encoding="utf-8")
print(f"\nWrote {report}")
