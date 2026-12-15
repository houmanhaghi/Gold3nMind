"""
fetch_rates.py - the market interest rate: yield to maturity of treasury bills, from TSETMC.

Treasury bills are zero-coupon government papers that pay 1,000,000 rial at maturity.
Bought at price p with d days left, the yearly yield is (1,000,000 / p) ** (365 / d) - 1.
The median over all bills traded on a day is the market's risk-free rate: when it rises,
money tends to move from stocks to bonds and fixed-income funds.

    python3 downloaders/fetch_rates.py            (VPN OFF, after fetch_data.py)
    python3 downloaders/fetch_rates.py --debug    (raw server answers)

Output
    data/raw_bonds/<insCode>.csv   daily prices of each bill (not pushed to GitHub)
    data/rates.csv                 date, jdate, ytm, ytm_short (<1 year), ytm_long (>=1 year), n_bills

Bills that matured are downloaded once and then read from disk; only live bills are refreshed.
The maturity date is read from the bill's name (6 digits YYMMDD, Jalali), e.g. ...-050218 = 1405/02/18.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))   # shared modules live in utils/

import argparse
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

import tse_common as tc
from fetch_data import fetch_daily_rows, parse_rows, search
from tse_common import LEX, j2g, jalali_str, normalize

HERE = Path(__file__).resolve().parents[1]          # the project folder (4-TSEPortfolio)
DATA = HERE / "data"
RAW = DATA / "raw_bonds"
FACE = 1_000_000


def maturity_from_name(text: str) -> pd.Timestamp | None:
    """Last 6-digit group YYMMDD (Jalali) in the bill's name or ticker."""
    for g in reversed(re.findall(r"(\d{6})", normalize(text))):
        yy, mm, dd = int(g[:2]), int(g[2:4]), int(g[4:])
        if 1 <= mm <= 12 and 1 <= dd <= 31:
            jy = 1400 + yy if yy < 50 else 1300 + yy
            try:
                return pd.Timestamp(*j2g(jy, mm, dd))
            except ValueError:
                continue
    return None


def list_bills() -> list[dict]:
    found = {}
    for q in LEX["treasury_bill_words"]:
        for it in search(q):
            sym, name = it.get("lVal18AFC", ""), it.get("lVal30", "")
            mat = maturity_from_name(name) or maturity_from_name(sym)
            if mat is not None and tc.has_any(sym + name, LEX["treasury_bill_words"]):
                found[str(it["insCode"])] = {"ins": str(it["insCode"]), "symbol": sym, "maturity": mat}
        time.sleep(0.3)
    return list(found.values())


def daily_yields(df: pd.DataFrame, maturity: pd.Timestamp) -> pd.DataFrame:
    d = df[(df["value"] > 0) & (df["close"] > 0.3 * FACE) & (df["close"] < FACE)].copy()
    d["days"] = (maturity - d["date"]).dt.days
    d = d[(d["days"] >= 30) & (d["days"] <= 1100)]
    d["ytm"] = (FACE / d["close"]) ** (365.0 / d["days"]) - 1
    return d[(d["ytm"] > 0) & (d["ytm"] < 1.5)][["date", "days", "ytm", "value"]]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()
    tc.DEBUG = args.debug
    RAW.mkdir(parents=True, exist_ok=True)

    bills = list_bills()
    print(f"{len(bills)} treasury bills found")
    if not bills:
        print("Nothing found. VPN off? Try: python3 downloaders/probe3.py")
        return 1
    today = pd.Timestamp.today().normalize()
    parts, failed = [], []
    for i, b in enumerate(sorted(bills, key=lambda x: x["maturity"]), 1):
        path = RAW / f"{b['ins']}.csv"
        try:
            if path.exists() and b["maturity"] < today - pd.Timedelta(days=5):
                df = pd.read_csv(path, parse_dates=["date"])
                how = "from disk (matured)"
            else:
                df = parse_rows(fetch_daily_rows(b["ins"], 0))
                df.to_csv(path, index=False)
                how = f"{len(df)} days"
                time.sleep(0.3)
            y = daily_yields(df, b["maturity"])
            parts.append(y)
            print(f"[{i}/{len(bills)}] {b['symbol']} matures {jalali_str(b['maturity'])}: {how}")
        except Exception as e:
            failed.append(b["symbol"])
            print(f"[{i}/{len(bills)}] {b['symbol']}  FAILED {e}")

    allb = pd.concat(parts) if parts else pd.DataFrame(columns=["date", "days", "ytm", "value"])
    if allb.empty:
        print("No traded bills found.")
        return 1
    g = allb.groupby("date")
    out = pd.DataFrame({"ytm": g["ytm"].median(),
                        "ytm_short": allb[allb["days"] < 365].groupby("date")["ytm"].median(),
                        "ytm_long": allb[allb["days"] >= 365].groupby("date")["ytm"].median(),
                        "n_bills": g.size()}).sort_index()
    out.insert(0, "jdate", out.index.map(jalali_str))
    out.round(4).to_csv(DATA / "rates.csv", index_label="date")
    last = out.iloc[-1]
    print(f"\nSaved data/rates.csv: {len(out)} days from {out['jdate'].iloc[0]}; latest {last['jdate']}: "
          f"yield {last['ytm']:.1%} ({int(last['n_bills'])} bills)   (internet used: {tc.mb_used()})")
    if failed:
        print("Problems:", ", ".join(failed[:15]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
