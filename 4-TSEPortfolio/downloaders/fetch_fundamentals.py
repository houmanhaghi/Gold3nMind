"""
fetch_fundamentals.py — today's snapshot of each symbol from TSETMC:
industry, fund type, estimated EPS, the industry's P/E, and for funds the NAV
(redemption price), so the notebook can compute P/E and fund premiums ("bubbles").

    python3 downloaders/fetch_fundamentals.py                       (VPN OFF, after fetch_data.py)
    python3 downloaders/fetch_fundamentals.py --list symbols.csv    # only your own list
    python3 downloaders/fetch_fundamentals.py --funds-only          # only funds' NAV (fast; run it daily to build a NAV history)

Run the full version (no options) at least once a week: it gives the industry of every stock,
which the House of Commons needs to group the market.

About 1 KB per symbol (~2 MB for the whole market). TSETMC only has TODAY's NAV,
so every run also appends to data/nav_history.csv: run it weekly and a NAV
history builds up over time.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))   # shared modules live in utils/

import argparse
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

import tse_common as tc
from tse_common import LEX, get_json, normalize

HERE = Path(__file__).resolve().parents[1]          # the project folder (4-TSEPortfolio)
DATA = HERE / "data"
TS = "https://cdn.tsetmc.com/api"
REF = {"Referer": "https://www.tsetmc.com/"}


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", default=None, help="limit to the symbols of this CSV")
    ap.add_argument("--funds-only", action="store_true", help="only funds (NAV); other rows are kept as they are")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()
    tc.DEBUG = args.debug

    assets = pd.read_csv(DATA / "assets.csv", dtype=str).fillna("")
    ins_of = {}
    for f in ("universe.csv", "symbols.csv", "data/instruments.csv"):
        p = HERE / f
        if p.exists():
            t = pd.read_csv(p, dtype=str).fillna("")
            if "ins_code" in t:
                ins_of |= {normalize(s): i for s, i in zip(t["symbol"], t["ins_code"]) if i}
    if args.funds_only:
        assets = assets[assets["kind"] == "fund"]
    if args.list:
        keep = set(pd.read_csv(HERE / args.list, dtype=str)["symbol"].map(normalize))
        assets = assets[assets["symbol"].map(normalize).isin(keep)]

    rows, failed = [], []
    n = len(assets)
    for i, a in enumerate(assets.itertuples(index=False), 1):
        ins = ins_of.get(normalize(a.symbol))
        if not ins:
            failed.append(a.symbol)
            continue
        try:
            info = get_json(f"{TS}/Instrument/GetInstrumentInfo/{ins}", headers=REF, tries=3).get("instrumentInfo") or {}
            eps = info.get("eps") or {}
            sec = info.get("sector") or {}
            row = {"code": a.code, "symbol": a.symbol,
                   "sector": str(sec.get("lSecVal", "")).strip(),
                   "fund_type": re.sub(LEX["fund_type_prefix_regex"], "", str(info.get("faraDesc") or "")).strip(),
                   "yval": info.get("yVal"),
                   "eps": num(eps.get("epsValue")), "eps_est": num(eps.get("estimatedEPS")),
                   "sector_pe": num(eps.get("sectorPE")), "shares": num(info.get("zTitad"))}
            if a.kind == "fund" or str(info.get("yVal")) == "305" or str(sec.get("cSecVal", "")).strip() == "68":
                etf = get_json(f"{TS}/Fund/GetETFByInsCode/{ins}", headers=REF, tries=3).get("etf") or {}
                row |= {"nav": num(etf.get("pRedTran")), "nav_sub": num(etf.get("pSubTran")),
                        "nav_date": str(etf.get("deven") or "")}
            rows.append(row)
        except Exception as e:
            failed.append(a.symbol)
            if args.debug:
                print(a.symbol, e)
        print(f"   {i}/{n}", end="\r")
        time.sleep(0.15)
    print()

    df = pd.DataFrame(rows)
    df["fetched_at"] = datetime.now().isoformat(timespec="minutes")
    out_path = DATA / "fundamentals.csv"
    if (args.funds_only or args.list) and out_path.exists():      # partial run: keep the other rows
        old = pd.read_csv(out_path, dtype={"nav_date": str})
        df = pd.concat([old[~old["code"].isin(df["code"])], df], ignore_index=True)
    df.to_csv(out_path, index=False, encoding="utf-8-sig")

    if "nav" in df:
        snap = df.dropna(subset=["nav"])[["nav_date", "code", "nav"]].rename(columns={"nav_date": "date"})
        hist_path = DATA / "nav_history.csv"
        if hist_path.exists():
            snap = pd.concat([pd.read_csv(hist_path, dtype={"date": str}), snap.astype({"date": str})])
        snap.drop_duplicates(["date", "code"], keep="last").to_csv(hist_path, index=False)

    print(f"fundamentals.csv: {len(df)} symbols "
          f"({df['nav'].notna().sum() if 'nav' in df else 0} funds with NAV)   (internet used: {tc.mb_used()})")
    if failed:
        print(f"skipped {len(failed)}: " + ", ".join(failed[:15]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
