"""
fetch_flows.py — individual vs institutional money flow per symbol, from TSETMC.

Outputs
    data/raw_flows/<CODE>.csv   whole history of each symbol
    data/flows.csv              every symbol in raw_flows, last --years years, long format
    data/market_flow.csv        whole-market flow per day since 2008 (billion rial)

Run it AFTER fetch_data.py, with VPN OFF.

    python3 downloaders/fetch_flows.py                              # your symbols + the 300 most liquid of universe.csv
    python3 downloaders/fetch_flows.py --top 500                    # more symbols
    python3 downloaders/fetch_flows.py --list symbols.csv --top 0   # only your own list

Internet: TSETMC only gives the WHOLE history of a symbol (about 0.3-1.3 MB each).
So the first run downloads the full history once. Later runs only ask for the missing
days (a few hundred bytes each) if the server supports it; the script checks this
itself and otherwise refreshes the full history at most every --max-age-days days.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))   # shared modules live in utils/

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

import tse_common as tc
from tse_common import asset_class, get_json, normalize

HERE = Path(__file__).resolve().parents[1]          # the project folder (4-TSEPortfolio)
DATA = HERE / "data"
RAW = DATA / "raw_flows"
TS = "https://cdn.tsetmc.com/api"
REF = {"Referer": "https://www.tsetmc.com/"}

HIST = {"recDate": "date", "buy_I_Value": "buy_i_val", "sell_I_Value": "sell_i_val",
        "buy_I_Count": "buy_i_cnt", "sell_I_Count": "sell_i_cnt",
        "buy_I_Volume": "buy_i_vol", "sell_I_Volume": "sell_i_vol",
        "buy_N_Value": "buy_n_val", "sell_N_Value": "sell_n_val"}
COLS = list(HIST.values())


def fetch_history(ins: str) -> pd.DataFrame:
    rows = get_json(f"{TS}/ClientType/GetClientTypeHistory/{ins}", headers=REF).get("clientType") or []
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=COLS)
    missing = [k for k in HIST if k not in df.columns]
    if missing:
        raise ValueError(f"TSETMC answer changed: missing {missing}")
    df = df[list(HIST)].rename(columns=HIST)
    df["date"] = pd.to_datetime(df["date"].astype(int).astype(str), format="%Y%m%d")
    return df.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)


def fetch_day(ins: str, day: pd.Timestamp) -> dict | None:
    """One day's flow from the small endpoint (volumes and counts only)."""
    ct = get_json(f"{TS}/ClientType/GetClientType/{ins}/1/{day:%Y%m%d}", headers=REF, tries=2).get("clientType")
    if not ct:
        return None
    return {"buy_i_vol": float(ct.get("buy_I_Volume", 0)), "sell_i_vol": float(ct.get("sell_I_Volume", 0)),
            "buy_i_cnt": float(ct.get("buy_CountI", 0)), "sell_i_cnt": float(ct.get("sell_CountI", 0))}


def day_endpoint_works(ins: str, hist: pd.DataFrame) -> bool:
    """Ask the small endpoint for a past day we already know and compare."""
    if len(hist) < 10:
        return False
    known = hist.iloc[-6]
    try:
        got = fetch_day(ins, known["date"])
    except Exception:
        return False
    return bool(got) and abs(got["buy_i_vol"] - known["buy_i_vol"]) <= 0.001 * max(known["buy_i_vol"], 1)


def load_prices(code: str) -> pd.DataFrame | None:
    path = DATA / "raw" / f"{code}.csv"
    return pd.read_csv(path, parse_dates=["date"]).set_index("date") if path.exists() else None


def flow_groups() -> dict:
    """code -> 'equity', 'fixed_income' or 'gold' (from assets.csv and, if present, fundamentals.csv)."""
    a = pd.read_csv(DATA / "assets.csv", dtype=str).fillna("") if (DATA / "assets.csv").exists() else pd.DataFrame()
    ft = {}
    if (DATA / "fundamentals.csv").exists():
        fu = pd.read_csv(DATA / "fundamentals.csv", dtype=str).fillna("")
        ft = dict(zip(fu["code"], fu.get("fund_type", pd.Series("", index=fu.index))))
    out = {}
    for r in a.itertuples(index=False):
        cls = asset_class(r.kind, getattr(r, "name", ""), ft.get(r.code, ""), r.symbol)
        out[r.code] = {"fixed_income": "fixed_income", "gold_commodity": "gold"}.get(cls, "equity")
    return out


def write_market_flow() -> None:
    """Whole-market individual/institutional flow per day, full history (data/market_flow.csv, billion rial).

    buy_i_val, sell_i_val, buy_n_val, sell_n_val : the EQUITY market only (stocks and equity funds).
    fi_*, gold_* : the same for fixed-income funds and gold/commodity funds. Individuals buying
    fixed-income funds is money leaving stocks, so it must not be counted as market inflow.
    """
    groups = flow_groups()
    parts = []
    for f in RAW.glob("*.csv"):
        d = pd.read_csv(f, parse_dates=["date"])
        # days added by the small day endpoint have no institutional values: total value - individual value
        miss = d["buy_n_val"].isna()
        if miss.any():
            prices = load_prices(f.stem)
            if prices is not None:
                tot = prices["value"].reindex(d["date"]).values
                d.loc[miss, "buy_n_val"] = (tot - d["buy_i_val"].values)[miss.values]
                d.loc[miss, "sell_n_val"] = (tot - d["sell_i_val"].values)[miss.values]
        d["group"] = groups.get(f.stem, "equity")
        parts.append(d[["date", "group", "buy_i_val", "sell_i_val", "buy_n_val", "sell_n_val"]])
    if not parts:
        return
    allf = pd.concat(parts)
    cols = ["buy_i_val", "sell_i_val", "buy_n_val", "sell_n_val"]
    g = allf.groupby(["date", "group"])[cols].sum(min_count=1).unstack("group") / 1e9
    m = pd.DataFrame(index=g.index)
    for c in cols:
        m[c] = g[(c, "equity")] if (c, "equity") in g else np.nan
    for grp, pre in (("fixed_income", "fi"), ("gold", "gold")):
        if ("buy_i_val", grp) in g:
            m[f"{pre}_net_i"] = g[("buy_i_val", grp)].fillna(0) - g[("sell_i_val", grp)].fillna(0)
            m[f"{pre}_turnover"] = g[("buy_i_val", grp)].fillna(0) + g[("buy_n_val", grp)].fillna(0)
    m["n_symbols"] = allf[allf["group"] == "equity"].groupby("date").size()
    m.round(2).to_csv(DATA / "market_flow.csv")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", default="universe.csv")
    ap.add_argument("--top", type=int, default=300, help="most liquid symbols to include (0 = only mine=1 / whole list if no values)")
    ap.add_argument("--years", type=float, default=10, help="years kept in data/flows.csv (default 10)")
    ap.add_argument("--max-age-days", type=int, default=30, help="refresh full history at most this often")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()
    tc.DEBUG = args.debug
    RAW.mkdir(parents=True, exist_ok=True)

    list_path = HERE / args.list if (HERE / args.list).exists() else HERE / "symbols.csv"
    lst = pd.read_csv(list_path, dtype=str).fillna("")
    assets = pd.read_csv(DATA / "assets.csv", dtype=str).fillna("")   # made by fetch_data.py
    cache = pd.read_csv(DATA / "instruments.csv", dtype=str).fillna("") if (DATA / "instruments.csv").exists() else None
    ins_of = {normalize(s): i for s, i in zip(lst["symbol"], lst.get("ins_code", [""] * len(lst))) if i}
    if cache is not None:
        ins_of |= {normalize(s): i for s, i in zip(cache["symbol"], cache["ins_code"]) if i}

    # which symbols: mine + the most liquid
    mine = list(assets.loc[assets["mine"] == "1", "code"])
    chosen = list(mine)
    vpath = DATA / "values_daily.csv"
    if args.top and vpath.exists():
        v = pd.read_csv(vpath, index_col=0, parse_dates=True).drop(columns="jdate", errors="ignore")
        liq = v[v.index > v.index[-1] - pd.DateOffset(months=3)].fillna(0).mean().sort_values(ascending=False)
        chosen += [c for c in liq.index[:args.top] if c not in chosen]
    elif not args.top:
        chosen = list(assets["code"]) if not mine else mine
    sym_of = dict(zip(assets["code"], assets["symbol"]))
    print(f"{len(chosen)} symbols ({len(mine)} yours)\n")

    incremental = None   # learned from the first symbol that has a saved history
    today = pd.Timestamp.today().normalize()
    frames, failed = {}, {}
    for i, code in enumerate(chosen, 1):
        sym = sym_of.get(code, code)
        ins = ins_of.get(normalize(sym), "")
        prefix = f"[{i}/{len(chosen)}] {sym} ({code})"
        path = RAW / f"{code}.csv"
        try:
            if not ins:
                raise ValueError("insCode unknown (run fetch_data.py first)")
            old = pd.read_csv(path, parse_dates=["date"]) if path.exists() else None
            age = (time.time() - path.stat().st_mtime) / 86400 if path.exists() else 1e9
            df, how = None, ""
            if old is not None and len(old):
                if incremental is None:
                    incremental = day_endpoint_works(ins, old)
                    print(f"   (day-by-day updates {'work - later runs will be tiny' if incremental else 'not available; full refresh every ' + str(args.max_age_days) + ' days'})")
                if incremental:
                    prices = load_prices(code)
                    if prices is not None:
                        missing = [d for d in prices.index if d > old["date"].max()]
                        new_rows = []
                        for d in missing:
                            got = fetch_day(ins, d)
                            if got:
                                p = prices.loc[d]
                                vwap = p["value"] / p["volume"] if p["volume"] else p["close"]
                                got |= {"date": d, "buy_i_val": got["buy_i_vol"] * vwap,
                                        "sell_i_val": got["sell_i_vol"] * vwap, "buy_n_val": np.nan, "sell_n_val": np.nan}
                                new_rows.append(got)
                        df = pd.concat([old, pd.DataFrame(new_rows, columns=COLS)], ignore_index=True)
                        how = f"+{len(new_rows)} days"
                elif age < args.max_age_days:
                    df, how = old, "recent enough"
            if df is None:
                df = fetch_history(ins)
                how = f"{len(df)} days (full history)"
                time.sleep(0.3)
            df = df.sort_values("date").drop_duplicates("date", keep="last")
            df.to_csv(path, index=False)
            frames[code] = df
            print(f"{prefix}  ok {how}")
        except Exception as e:
            failed[code] = str(e)
            print(f"{prefix}  FAILED {e}")

    if not frames:
        print("Nothing downloaded. VPN off?")
        return 1
    # flows.csv always covers every symbol that has a saved history, not only this run's
    for f in RAW.glob("*.csv"):
        if f.stem not in frames:
            frames[f.stem] = pd.read_csv(f, parse_dates=["date"])
    start = today - pd.DateOffset(days=int(365.25 * args.years))
    long = pd.concat([f.assign(code=c) for c, f in frames.items()], ignore_index=True)
    long = long[long["date"] >= start][["date", "code", "buy_i_val", "sell_i_val", "buy_i_cnt", "sell_i_cnt"]]
    long[["buy_i_val", "sell_i_val"]] = (long[["buy_i_val", "sell_i_val"]] / 1e6).round(1)   # million rial
    long.to_csv(DATA / "flows.csv", index=False)
    write_market_flow()
    print(f"\nSaved data/flows.csv: {len(frames)} symbols, {len(long):,} rows   (internet used: {tc.mb_used()})")
    if failed:
        print(f"Problems ({len(failed)}): " + ", ".join(list(failed)[:15]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
