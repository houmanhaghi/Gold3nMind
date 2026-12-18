"""
probe_shareholders.py - which TSETMC addresses give the major shareholders (>= 1%) of a symbol,
and can we get them for past dates? Run once on the server (Iranian IP, VPN off):

    python3 downloaders/probe_shareholders.py
    python3 downloaders/probe_shareholders.py --symbols فملی شتران --dates 20250105 20230604

Writes reports/probe_shareholders.txt. Send that file to Claude.
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))
import tse_common as tc   # noqa: E402

HERE = Path(__file__).resolve().parents[1]
API = "https://cdn.tsetmc.com/api"
REF = {"Referer": "https://www.tsetmc.com/"}

# Candidate addresses. {ins} = instrument code, {d} = date as YYYYMMDD. Some are guesses on purpose.
JSON_CANDIDATES = [
    "Shareholder/{ins}/{d}",
    "Shareholder/{ins}/0",
    "Shareholder/GetInstrumentShareHolderLast/{ins}",
    "Shareholder/GetShareHolderHistory/{ins}/{d}",
]
HTML_CANDIDATES = [   # the old site embedded the day's shareholders in the "history day" page
    "http://old.tsetmc.com/Loader.aspx?ParTree=15131P&i={ins}&d={d}",
    "http://cdn.tsetmc.com/Loader.aspx?ParTree=15131P&i={ins}&d={d}",
]


def ins_code(symbol: str) -> str | None:
    cache = HERE / "data" / "instruments.csv"
    if cache.exists():
        df = pd.read_csv(cache, dtype=str, encoding="utf-8-sig").fillna("")
        hit = df[df["symbol"].map(tc.normalize) == tc.normalize(symbol)]
        if len(hit) and hit["ins_code"].iloc[0]:
            return hit["ins_code"].iloc[0]
    try:
        items = tc.get_json(f"{API}/Instrument/GetInstrumentSearch/{symbol}", headers=REF, tries=2) or {}
    except Exception as e:
        print(f"search failed for {symbol}: {e}")
        return None
    for it in items.get("instrumentSearch") or []:
        if tc.normalize(it.get("lVal18AFC", "")) == tc.normalize(symbol):
            return str(it["insCode"])
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="*", default=["فملی", "شپنا", "خودرو"])
    ap.add_argument("--dates", nargs="*", default=["20240605", "20220104", "20190612"])
    args = ap.parse_args()
    out = []
    for sym in args.symbols:
        ins = ins_code(sym)
        out.append(f"\n=== {sym}: insCode {ins}")
        if not ins:
            continue
        for d in args.dates:
            for path in JSON_CANDIDATES:
                url = f"{API}/" + path.format(ins=ins, d=d)
                try:
                    r = tc.SESSION.get(url, headers=REF, timeout=20)
                    body = r.text[:400].replace("\n", " ")
                    out.append(f"[{r.status_code}] {url}\n      {body}")
                except Exception as e:
                    out.append(f"[ERR] {url}  {type(e).__name__}")
            for tmpl in HTML_CANDIDATES:
                url = tmpl.format(ins=ins, d=d)
                try:
                    r = tc.SESSION.get(url, headers=REF, timeout=20)
                    t = r.text
                    i = t.find("ShareHolder")
                    snippet = t[i:i + 400].replace("\n", " ") if i >= 0 else "(no 'ShareHolder' in page)"
                    out.append(f"[{r.status_code}] {url}\n      {snippet}")
                except Exception as e:
                    out.append(f"[ERR] {url}  {type(e).__name__}")
    text = "\n".join(out)
    print(text)
    (HERE / "reports").mkdir(exist_ok=True)
    (HERE / "reports" / "probe_shareholders.txt").write_text(text, encoding="utf-8")
    print("\nsaved reports/probe_shareholders.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
