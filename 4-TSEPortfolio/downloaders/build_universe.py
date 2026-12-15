"""
build_universe.py — make universe.csv: every stock and every exchange-traded fund
on TSETMC, so fetch_data.py can download the whole market.

    python3 downloaders/build_universe.py              (VPN OFF)
    python3 downloaders/fetch_data.py --list universe.csv

It tries three ways to get the list of instruments and uses the first that works:
  1. TSETMC market watch
  2. TSETMC market map
  3. TSETMC search, one letter at a time (slow but always works)
Bonds, options, futures, rights and certificates are removed by name.
Your own symbols.csv is merged in, so your holdings keep their codes and mine=1.

    python3 downloaders/build_universe.py --method search     # force one method
    python3 downloaders/build_universe.py --sectors           # also look up each company's industry (+15 min)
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

import pandas as pd

import tse_common as tc
from tse_common import LEX, get_json, has_any, normalize, translit

HERE = Path(__file__).resolve().parents[1]          # the project folder (4-TSEPortfolio)
TS = "https://cdn.tsetmc.com/api"
REF = {"Referer": "https://www.tsetmc.com/"}
LETTERS = LEX["search_letters"]            # the alphabet, for search harvesting
EXCLUDE = LEX["not_equity_words"]          # names that are NOT stocks/ETFs (bonds, options, certificates...)


def _pick(d: dict, *keys):
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return ""


def _records(data) -> list[dict]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for v in data.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
    return []


def _row(r: dict) -> dict:
    return {
        "symbol": normalize(_pick(r, "lVal18AFC", "lva", "symbol")),
        "name": str(_pick(r, "lVal30", "lvc", "name")),
        "ins_code": str(_pick(r, "insCode", "insID")),
        "sector": str(_pick(r, "lSecVal", "sectorName", "lSecVal30")),
        "flow": str(_pick(r, "flow")),
    }


# ----------------------------------------------------------------------------- three methods
def via_market_watch() -> list[dict]:
    params = {"market": 0, "industrialGroup": "", "showTraded": "false", "withBestLimits": "false",
              "hEven": 0, "RefID": 0} | {f"paperTypes[{i}]": i + 1 for i in range(9)}
    return [_row(r) for r in _records(get_json(f"{TS}/ClosingPrice/GetMarketWatch", params=params, headers=REF))]


def via_market_map() -> list[dict]:
    rows = []
    for market in (1, 2):
        for kind in (1, 2):
            data = get_json(f"{TS}/ClosingPrice/GetMarketMap",
                            params={"market": market, "size": 1920, "sector": 0, "typeSelected": kind}, headers=REF)
            rows += [_row(r) for r in _records(data)]
    return rows


def via_search() -> list[dict]:
    found: dict[str, dict] = {}
    sizes = []
    for i, q in enumerate(LETTERS, 1):
        items = get_json(f"{TS}/Instrument/GetInstrumentSearch/{q}", headers=REF).get("instrumentSearch") or []
        sizes.append(len(items))
        for it in items:
            found[str(it.get("insCode"))] = _row(it)
        print(f"   search '{q}': {len(items):5d}   total so far {len(found)}", end="\r")
        time.sleep(0.3)
    print()
    if max(sizes) < 100:   # the server caps answers: search two-letter prefixes too
        print("   search answers look capped; trying two-letter searches (about 10 minutes)")
        for a in LETTERS:
            for b in LETTERS:
                items = get_json(f"{TS}/Instrument/GetInstrumentSearch/{a + b}", headers=REF).get("instrumentSearch") or []
                for it in items:
                    found[str(it.get("insCode"))] = _row(it)
                time.sleep(0.2)
            print(f"   '{a}*' done, total {len(found)}", end="\r")
        print()
    return list(found.values())


METHODS = {"watch": via_market_watch, "map": via_market_map, "search": via_search}


# ----------------------------------------------------------------------------- cleaning
def classify(df: pd.DataFrame) -> pd.DataFrame:
    df = df[(df["symbol"] != "") & (df["ins_code"] != "")].copy()
    name = df["name"].map(normalize)
    df["kind"] = ["fund" if normalize(LEX["fund_word"]) in n else "stock" for n in name]
    bad = name.map(lambda n: has_any(n, EXCLUDE)) & (df["kind"] == "stock")
    df = df[~bad & ~df["symbol"].str.contains(r"\d")]                     # bonds, options, futures...
    tickers = set(df["symbol"])
    suffix = LEX["rights_suffix"]
    df = df[~df["symbol"].map(lambda s: s.endswith(suffix) and s[:-1] in tickers)]  # subscription rights
    return df.drop_duplicates("ins_code").drop_duplicates("symbol")


def add_sectors(df: pd.DataFrame) -> pd.DataFrame:
    for i, (idx, ins) in enumerate(df["ins_code"].items(), 1):
        if df.at[idx, "sector"]:
            continue
        try:
            info = get_json(f"{TS}/Instrument/GetInstrumentInfo/{ins}", headers=REF, tries=2)
            info = info.get("instrumentInfo", info)
            sec = info.get("sector") or {}
            df.at[idx, "sector"] = str((sec.get("lSecVal") or sec.get("lSecVal30", "")) if isinstance(sec, dict) else sec).strip()
        except Exception:
            pass
        print(f"   sectors {i}/{len(df)}", end="\r")
        time.sleep(0.2)
    print()
    return df


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--method", choices=list(METHODS), help="use only this method")
    ap.add_argument("--sectors", action="store_true", help="look up each instrument's industry")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()
    tc.DEBUG = args.debug

    rows = []
    for name in ([args.method] if args.method else list(METHODS)):
        try:
            print(f"• method '{name}' ...")
            rows = METHODS[name]()
            print(f"  -> {len(rows)} instruments")
        except Exception as e:
            print(f"  FAILED {e}")
            rows = []
        if len(rows) >= 300:
            break
    if not rows:
        print("Nothing found. VPN off? Run: python3 downloaders/probe.py  and send me probe_report.txt")
        return 1

    uni = classify(pd.DataFrame(rows))
    if args.sectors:
        uni = add_sectors(uni)

    try:                                           # symbols.csv may be missing or header-only
        mine = pd.read_csv(HERE / "symbols.csv", dtype=str).fillna("")
    except (FileNotFoundError, pd.errors.EmptyDataError):
        mine = pd.DataFrame(columns=["symbol", "code", "kind", "sector", "mine"])
    mine = mine[mine["symbol"].str.strip() != ""] if "symbol" in mine else mine
    mine["symbol"] = mine["symbol"].map(normalize)
    uni = uni[~uni["symbol"].isin(mine["symbol"])].copy()
    uni["code"] = uni["symbol"].map(translit)
    uni["mine"] = "0"
    out = pd.concat([mine, uni], ignore_index=True).fillna("")
    out = out[["symbol", "code", "kind", "sector", "ins_code", "mine", "name"]]
    out.to_csv(HERE / "universe.csv", index=False, encoding="utf-8-sig")
    print(f"\nuniverse.csv: {len(out)} symbols "
          f"({(out['kind'] == 'stock').sum()} stocks, {(out['kind'] == 'fund').sum()} funds)")
    print("Check a few rows of universe.csv; then:  python3 downloaders/fetch_data.py --list universe.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
