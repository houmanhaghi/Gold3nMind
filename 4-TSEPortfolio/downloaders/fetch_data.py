"""
fetch_data.py — build a local price database for Tehran Stock Exchange
stocks and ETFs, straight from TSETMC (the exchange's official data site).

IMPORTANT: run on your own computer with an IRANIAN IP (VPN OFF).
TSETMC does not answer foreign IPs (e.g. Google Colab).

Usage
-----
    python3 downloaders/fetch_data.py                        # symbols.csv (your own list)
    python3 downloaders/fetch_data.py --list universe.csv    # the whole market (make it with build_universe.py)
    python3 downloaders/fetch_data.py --years 10             # years of history to keep (default 10)
    python3 downloaders/fetch_data.py --only SYMBOL SYMBOL   # just a few symbols (Persian tickers)
    python3 downloaders/fetch_data.py --force                # re-download everything from scratch
    python3 downloaders/fetch_data.py --debug                # print raw server answers

History: each symbol is downloaded for --years years (or its whole life if younger).
Files saved by older versions with a shorter history are extended backwards once,
automatically. After that, every run only asks for the days since the last run.

If the run is interrupted, just run it again: symbols downloaded in the last
12 hours are read from disk instead of being downloaded again.

Output (folder data/)
---------------------
    raw/<CODE>.csv        daily history of each symbol (not pushed to GitHub)
    raw/_complete.json    symbols whose raw file already reaches back far enough
    raw/TEDPIX.csv        total index (TEDPIX)
    tedpix_full.csv       total index since 2008, small, pushed to GitHub
    prices_adj.csv        adjusted closing prices, one column per symbol (last N years)
    returns_daily.csv     daily returns, one column per symbol
    values_daily.csv      traded value (rial) per day — used to judge liquidity
    assets.csv            what each column is: symbol, kind, sector, mine, history
    instruments.csv       symbol -> TSETMC insCode cache (edit by hand if a match is wrong)
    meta.json             when the data was downloaded, and anything that failed
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))   # shared modules live in utils/

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

import tse_common as tc
from tse_common import get_json, jalali_str, normalize, translit

TSETMC = "https://cdn.tsetmc.com/api"
TEDPIX_INSCODE = "32097828799138957"  # total index of the Tehran Stock Exchange

HERE = Path(__file__).resolve().parents[1]          # the project folder (4-TSEPortfolio)
DATA = HERE / "data"
RAW = DATA / "raw"
REFERER = {"Referer": "https://www.tsetmc.com/"}


def tsetmc(path: str):
    return get_json(f"{TSETMC}/{path}", headers=REFERER)


# ----------------------------------------------------------------------------- TSETMC calls
def search(symbol: str) -> list[dict]:
    return tsetmc(f"Instrument/GetInstrumentSearch/{symbol}").get("instrumentSearch") or []


def fetch_daily_rows(ins_code: str, n: int = 0) -> list[dict]:
    """Daily rows of one instrument: the last `n` trading days (0 = the whole history)."""
    return tsetmc(f"ClosingPrice/GetClosingPriceDailyList/{ins_code}/{n}").get("closingPriceDaily") or []


def resolve(symbol: str) -> dict | None:
    """Find the TSETMC instrument whose ticker is exactly `symbol`."""
    items = search(symbol)
    target = normalize(symbol)
    exact = [it for it in items if normalize(it.get("lVal18AFC", "")) == target]
    if not exact:
        names = ", ".join(f"{it.get('lVal18AFC')} ({it.get('lVal30')})" for it in items[:8])
        print(f"   FAILED '{symbol}' not found exactly. Search returned: {names or 'nothing'}")
        return None
    if len(exact) == 1:
        return exact[0]
    # Same ticker on several boards / old delisted copies: keep the one traded most recently.
    best, best_date = None, -1
    for it in exact:
        rows = fetch_daily_rows(str(it["insCode"]))
        latest = max((int(r.get("dEven", 0)) for r in rows), default=-1)
        if latest > best_date:
            best, best_date = it, latest
    return best


# ----------------------------------------------------------------------------- cleaning
COLS = {
    "dEven": "date",
    "priceFirst": "open",
    "priceMax": "high",
    "priceMin": "low",
    "pClosing": "close",            # official closing price
    "pDrCotVal": "last",            # last traded price
    "priceYesterday": "yesterday",  # base price (already adjusted by the exchange)
    "qTotTran5J": "volume",
    "qTotCap": "value",             # traded value (rial)
    "zTotTran": "trades",
}


BASE = list(COLS.values())


def parse_rows(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=BASE)
    missing = [k for k in COLS if k not in df.columns]
    if missing:
        raise ValueError(f"TSETMC answer changed: missing {missing}; got {list(df.columns)}")
    df = df[list(COLS)].rename(columns=COLS)
    df["date"] = pd.to_datetime(df["date"].astype(int).astype(str), format="%Y%m%d")
    return df


def rows_to_frame(rows: list[dict]) -> pd.DataFrame:
    return derive(parse_rows(rows))


def derive(df: pd.DataFrame) -> pd.DataFrame:
    """Clean the base columns and compute returns / adjusted prices."""
    df = (df[BASE].drop_duplicates("date", keep="last").sort_values("date")
            .query("close > 0 and yesterday > 0").reset_index(drop=True))
    if df.empty:
        raise ValueError("no trading days")
    # Daily return against the exchange's base price ("yesterday"). After a capital increase
    # or a dividend the exchange lowers the base price, so those artificial drops are not losses.
    df["ret"] = df["close"] / df["yesterday"] - 1
    growth = (1 + df["ret"]).cumprod()
    df["adj_close"] = growth / growth.iloc[-1] * df["close"].iloc[-1]
    gap = df["yesterday"] / df["close"].shift(1) - 1
    df["adj_event"] = gap.abs() > 0.005   # capital increase / dividend days
    df["jdate"] = df["date"].map(jalali_str)
    return df


def fetch_index(ins_code: str = TEDPIX_INSCODE) -> pd.DataFrame:
    data = tsetmc(f"Index/GetIndexB2History/{ins_code}")
    rows = data.get("indexB2") or next((v for v in data.values() if isinstance(v, list)), [])
    df = pd.DataFrame(rows)
    close_key = next((k for k in ("xNivInuClMresIbs", "xNivInuClMres") if k in df.columns), None)
    if close_key is None or "dEven" not in df.columns:
        raise ValueError(f"unexpected index answer: {list(df.columns)}")
    df = df[["dEven", close_key]].rename(columns={"dEven": "date", close_key: "close"})
    df["date"] = pd.to_datetime(df["date"].astype(int).astype(str), format="%Y%m%d")
    df = df.drop_duplicates("date").sort_values("date").query("close > 0").reset_index(drop=True)
    df["adj_close"] = df["close"]
    df["ret"] = df["close"].pct_change()
    df["value"] = np.nan
    df["jdate"] = df["date"].map(jalali_str)
    return df


# ----------------------------------------------------------------------------- symbol list
def load_list(path: Path) -> pd.DataFrame:
    if path.name == "symbols.csv":
        return load_list_frame(read_holdings(path))
    return load_list_frame(pd.read_csv(path, dtype=str).fillna(""), path)


def load_list_frame(df: pd.DataFrame, path: Path | None = None) -> pd.DataFrame:
    if "symbol" not in df.columns:
        raise SystemExit(f"{path} needs a 'symbol' column")
    for col in ("code", "kind", "sector", "ins_code", "mine", "name"):
        if col not in df.columns:
            df[col] = ""
    df = df[df["symbol"].str.strip() != ""].drop_duplicates("symbol").reset_index(drop=True)
    # unique Latin codes for charts and file names
    codes, seen = [], set()
    for sym, code in zip(df["symbol"], df["code"]):
        base = (code or translit(sym)).upper()
        c, k = base, 2
        while c in seen or c == "TEDPIX":
            c, k = f"{base}{k}", k + 1
        seen.add(c)
        codes.append(c)
    df["code"] = codes
    df["mine"] = df["mine"].replace("", "0")
    return df


def read_holdings(path: Path) -> pd.DataFrame:
    """symbols.csv: your own list. It may be missing, empty or header-only (= you hold nothing)."""
    cols = ["symbol", "code", "kind", "sector", "mine"]
    try:
        df = pd.read_csv(path, dtype=str).fillna("")
    except (FileNotFoundError, pd.errors.EmptyDataError):
        return pd.DataFrame(columns=cols)
    for col in cols:
        if col not in df.columns:
            df[col] = ""
    return df[df["symbol"].str.strip() != ""]


def apply_holdings(symbols: pd.DataFrame, path: Path) -> pd.DataFrame:
    """Take 'mine' from symbols.csv on every run, so a trade recorded there counts at the next run
    (universe.csv is rebuilt only monthly). Holdings missing from the list are added to it."""
    own = read_holdings(path)
    held = set(own.loc[own["mine"].astype(str).str.strip() == "1", "symbol"].map(normalize))
    symbols = symbols.copy()
    symbols["mine"] = ["1" if normalize(s) in held else "0" for s in symbols["symbol"]]
    missing = own[own["symbol"].map(normalize).isin(held) & ~own["symbol"].map(normalize).isin(set(symbols["symbol"].map(normalize)))]
    if len(missing):
        extra = load_list_frame(missing.assign(mine="1"))
        symbols = pd.concat([symbols, extra], ignore_index=True)
    return symbols


def fresh(path: Path, hours: float) -> bool:
    return path.exists() and (time.time() - path.stat().st_mtime) < hours * 3600


# ----------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", default="symbols.csv", help="CSV with a 'symbol' column (default symbols.csv)")
    ap.add_argument("--years", type=float, default=10, help="years of history to download and keep (default 10)")
    ap.add_argument("--only", nargs="*", help="download only these tickers (Persian)")
    ap.add_argument("--force", action="store_true", help="re-download everything from scratch")
    ap.add_argument("--debug", action="store_true", help="print raw server answers")
    args = ap.parse_args()
    tc.DEBUG = args.debug

    RAW.mkdir(parents=True, exist_ok=True)
    symbols = load_list(HERE / args.list)
    symbols = apply_holdings(symbols, HERE / "symbols.csv")
    todo = symbols
    if args.only:
        wanted = {normalize(s) for s in args.only}
        todo = symbols[symbols["symbol"].map(normalize).isin(wanted)]

    cache_path = DATA / "instruments.csv"
    cache = (pd.read_csv(cache_path, dtype=str).fillna("").set_index("symbol")
             if cache_path.exists() else pd.DataFrame(columns=["ins_code", "name"]))
    ins_codes = cache["ins_code"].to_dict()
    names = cache["name"].to_dict()

    complete_path = RAW / "_complete.json"
    complete = set(json.loads(complete_path.read_text())) if complete_path.exists() else set()
    need_rows = int(args.years * 255) + 30                 # trading days that cover --years
    need_start = pd.Timestamp.today().normalize() - pd.DateOffset(days=int(365.25 * args.years))

    frames: dict[str, pd.DataFrame] = {}
    failed: dict[str, str] = {}
    n = len(todo)
    print(f"{n} symbols ...\n")
    for i, s in enumerate(todo.itertuples(index=False), 1):
        sym, code = s.symbol, s.code
        raw_path = RAW / f"{code}.csv"
        prefix = f"[{i}/{n}] {sym} ({code})"
        try:
            old = None if args.force or not raw_path.exists() else pd.read_csv(raw_path, parse_dates=["date"])
            short = (old is not None and len(old) > 0 and code not in complete
                     and old["date"].min() > need_start + pd.Timedelta(days=20))
            if old is not None and fresh(raw_path, 12) and not short:   # a short file is never "fresh"
                frames[code] = old
                print(f"{prefix}  (from disk)")
                continue
            ins = s.ins_code or ins_codes.get(sym, "")
            if not ins:
                found = resolve(sym)
                if found is None:
                    failed[sym] = "not found"
                    continue
                ins = str(found["insCode"])
                names[sym] = found.get("lVal30", "")
            ins_codes[sym] = ins
            df = None
            if old is not None and len(old) and not short:
                # update: only the days since the last download (a few KB instead of ~1 MB)
                n_days = (pd.Timestamp.today().normalize() - old["date"].max()).days + 10
                new = parse_rows(fetch_daily_rows(ins, n_days))
                if len(new) and new["date"].min() <= old["date"].max():
                    df = derive(pd.concat([old[BASE], new[BASE]], ignore_index=True))
                    how = f"+{(new['date'] > old['date'].max()).sum()} new days"
            if df is None:
                # new symbol, or an old file that does not reach back --years: download the whole window
                try:
                    rows = fetch_daily_rows(ins, need_rows)
                except Exception:
                    rows = fetch_daily_rows(ins, 0)                # server ignored the day limit
                fresh_df = parse_rows(rows)
                parts = [fresh_df[BASE]] + ([old[BASE]] if old is not None and len(old) else [])
                df = derive(pd.concat(parts, ignore_index=True))
                complete.add(code)                                 # the full window was asked for once: done
                how = (("extended back: " if short else "") +
                       f"{len(df)} days {df['jdate'].iloc[0]} -> {df['jdate'].iloc[-1]}")
            if df["date"].min() <= need_start + pd.Timedelta(days=20):
                complete.add(code)
            df.to_csv(raw_path, index=False, encoding="utf-8-sig")
            frames[code] = df
            print(f"{prefix}  ok {how}")
            time.sleep(0.4)  # be polite to the server
        except Exception as e:  # keep going with the other symbols
            failed[sym] = str(e)
            print(f"{prefix}  FAILED {e}")

    complete_path.write_text(json.dumps(sorted(complete)))
    pd.DataFrame([{"symbol": k, "ins_code": v, "name": names.get(k, "")} for k, v in ins_codes.items()]
                 ).to_csv(cache_path, index=False, encoding="utf-8-sig")

    print("\nTotal index (TEDPIX)")
    try:
        idx = fetch_index()
        idx.to_csv(RAW / "TEDPIX.csv", index=False, encoding="utf-8-sig")
        # full index history (small file, pushed to GitHub) for the long-history models of parliament.ipynb
        idx[["date", "jdate", "close"]].to_csv(DATA / "tedpix_full.csv", index=False, encoding="utf-8-sig")
        print(f"   ok {len(idx)} days")
    except Exception as e:
        idx = None
        failed["TEDPIX"] = str(e)
        print(f"   FAILED {e}  (not essential)")

    # the combined tables always cover the whole list (also symbols not downloaded in this run)
    for code in symbols["code"]:
        if code not in frames and (RAW / f"{code}.csv").exists():
            frames[code] = pd.read_csv(RAW / f"{code}.csv", parse_dates=["date"])

    if not frames:
        print("\nNothing downloaded. Is your VPN off? Try:  python3 downloaders/fetch_data.py --debug --only <one ticker>")
        return 1

    # Symbols that stopped trading long ago (delisted / suspended for months) are left out
    newest = max(f["date"].max() for f in frames.values())
    stale = [c for c, f in frames.items() if f["date"].max() < newest - pd.Timedelta(days=45)]
    for c in stale:
        frames.pop(c)

    start = newest - pd.DateOffset(days=int(365.25 * args.years))
    series = dict(frames)
    if idx is not None:
        series["TEDPIX"] = idx

    def wide(col: str) -> pd.DataFrame:
        t = pd.DataFrame({c: f.set_index("date")[col] for c, f in series.items()}).sort_index()
        t = t[t.index >= start]
        t.insert(0, "jdate", t.index.map(jalali_str))
        t.index.name = "date"
        return t

    wide("adj_close").round(2).to_csv(DATA / "prices_adj.csv", encoding="utf-8-sig")
    wide("ret").round(6).to_csv(DATA / "returns_daily.csv", encoding="utf-8-sig")
    wide("value").drop(columns="TEDPIX", errors="ignore").round(0).to_csv(
        DATA / "values_daily.csv", encoding="utf-8-sig")

    info = symbols.set_index("code")
    assets = pd.DataFrame([{
        "code": c, "symbol": info.at[c, "symbol"], "kind": info.at[c, "kind"],
        "sector": info.at[c, "sector"], "mine": int(info.at[c, "mine"] or 0),
        "name": info.at[c, "name"] or names.get(info.at[c, "symbol"], ""),
        "first_date": f["date"].min().date(), "last_date": f["date"].max().date(),
    } for c, f in frames.items()])
    assets.to_csv(DATA / "assets.csv", index=False, encoding="utf-8-sig")

    meta = {
        "downloaded_at": datetime.now().isoformat(timespec="seconds"),
        "list": args.list, "years": args.years,
        "n_series": len(frames), "stale_dropped": stale, "failed": failed,
    }
    (DATA / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nDone: {len(frames)} symbols saved in {DATA}   (internet used: {tc.mb_used()})")
    if stale:
        print(f"Left out (no trades in the last 45 days): {len(stale)}")
    if failed:
        print(f"Problems ({len(failed)}):")
        for k, v in list(failed.items())[:30]:
            print(f"   {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
