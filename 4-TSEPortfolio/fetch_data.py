"""
fetch_data.py — build a small local price database for Tehran Stock Exchange
stocks and ETFs, straight from TSETMC (the exchange's official data site).

IMPORTANT: run this on your own computer with an IRANIAN IP (VPN OFF).
TSETMC does not answer foreign IPs (e.g. Google Colab).

Usage
-----
    python fetch_data.py                  # every symbol in symbols.csv
    python fetch_data.py --years 3        # keep 3 years in the combined tables
    python fetch_data.py --only فملی اهرم   # just a few symbols
    python fetch_data.py --debug          # print raw server answers (for troubleshooting)

Output (folder data/)
---------------------
    raw/<CODE>.csv        full daily history of each symbol (all years)
    raw/TEDPIX.csv        total index (شاخص کل)
    prices_adj.csv        adjusted closing prices, one column per symbol (last N years)
    returns_daily.csv     daily returns, one column per symbol (last N years)
    instruments.csv       symbol -> TSETMC insCode (edit by hand if a symbol was matched wrongly)
    meta.json             when the data was downloaded, and anything that failed
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import requests

BASE = "https://cdn.tsetmc.com/api"
TEDPIX_INSCODE = "32097828799138957"  # شاخص کل بورس

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
RAW = DATA / "raw"

SESSION = requests.Session()
SESSION.headers.update({
    # TSETMC rejects requests that do not look like a browser
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.tsetmc.com/",
})
DEBUG = False


# ----------------------------------------------------------------------------- helpers
def normalize(text) -> str:
    """TSETMC mixes Arabic ي/ك with Persian ی/ک; make both sides comparable."""
    return (str(text).replace("ي", "ی").replace("ك", "ک")
            .replace("‌", "").replace(" ", "").strip())


def g2j(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Gregorian -> Jalali (Persian) date."""
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2 = gy + 1 if gm > 2 else gy
    days = (355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100
            + (gy2 + 399) // 400 + gd + g_d_m[gm - 1])
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm, jd = 1 + days // 31, 1 + days % 31
    else:
        jm, jd = 7 + (days - 186) // 30, 1 + (days - 186) % 30
    return jy, jm, jd


def jalali_str(ts: pd.Timestamp) -> str:
    y, m, d = g2j(ts.year, ts.month, ts.day)
    return f"{y:04d}/{m:02d}/{d:02d}"


def get_json(path: str, tries: int = 5):
    """GET a TSETMC API path, retrying on errors (the server often answers 403 at random)."""
    url = f"{BASE}/{path}"
    last_error = ""
    for attempt in range(tries):
        try:
            r = SESSION.get(url, timeout=20)
            if r.status_code == 200:
                data = r.json()
                if DEBUG:
                    print(f"\n[debug] {url}\n{json.dumps(data, ensure_ascii=False)[:800]}\n")
                return data
            last_error = f"HTTP {r.status_code}"
        except (requests.RequestException, ValueError) as e:
            last_error = type(e).__name__
        time.sleep(1.5 * 2 ** attempt + random.random())
    raise RuntimeError(f"no answer from {url} ({last_error})")


# ----------------------------------------------------------------------------- TSETMC calls
def search(symbol: str) -> list[dict]:
    data = get_json(f"Instrument/GetInstrumentSearch/{symbol}")
    return data.get("instrumentSearch") or []


def fetch_daily_rows(ins_code: str) -> list[dict]:
    data = get_json(f"ClosingPrice/GetClosingPriceDailyList/{ins_code}/0")  # 0 = all days
    return data.get("closingPriceDaily") or []


def resolve(symbol: str) -> dict | None:
    """Find the TSETMC instrument whose ticker is exactly `symbol`."""
    items = search(symbol)
    target = normalize(symbol)
    exact = [it for it in items if normalize(it.get("lVal18AFC", "")) == target]
    if not exact:
        names = ", ".join(f"{it.get('lVal18AFC')} ({it.get('lVal30')})" for it in items[:8])
        print(f"   ✗ '{symbol}' not found exactly. Search returned: {names or 'nothing'}")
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
    "pClosing": "close",        # قیمت پایانی
    "pDrCotVal": "last",        # آخرین معامله
    "priceYesterday": "yesterday",  # قیمت مبنا (already adjusted by the exchange)
    "qTotTran5J": "volume",
    "qTotCap": "value",
    "zTotTran": "trades",
}


def rows_to_frame(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    missing = [k for k in COLS if k not in df.columns]
    if missing:
        raise ValueError(f"TSETMC answer changed: missing {missing}; got {list(df.columns)}")
    df = df[list(COLS)].rename(columns=COLS)
    df["date"] = pd.to_datetime(df["date"].astype(int).astype(str), format="%Y%m%d")
    df = (df.drop_duplicates("date").sort_values("date")
            .query("close > 0 and yesterday > 0").reset_index(drop=True))

    # Daily return measured against the exchange's base price ("yesterday").
    # After a capital increase or a dividend the exchange lowers the base price,
    # so this return is NOT polluted by those artificial price drops.
    df["ret"] = df["close"] / df["yesterday"] - 1

    # Adjusted price = the return series chained together, scaled so the latest
    # adjusted price equals today's real price.
    growth = (1 + df["ret"]).cumprod()
    df["adj_close"] = growth / growth.iloc[-1] * df["close"].iloc[-1]

    # Days where the base price differs from the previous close = adjustment events
    gap = df["yesterday"] / df["close"].shift(1) - 1
    df["adj_event"] = gap.abs() > 0.005
    df["jdate"] = df["date"].map(jalali_str)
    return df


def fetch_index(ins_code: str = TEDPIX_INSCODE) -> pd.DataFrame:
    data = get_json(f"Index/GetIndexB2History/{ins_code}")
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
    df["jdate"] = df["date"].map(jalali_str)
    return df


# ----------------------------------------------------------------------------- main
def main() -> int:
    global DEBUG
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--years", type=float, default=2, help="years kept in the combined tables (default 2)")
    ap.add_argument("--only", nargs="*", help="download only these tickers (Persian)")
    ap.add_argument("--debug", action="store_true", help="print raw server answers")
    args = ap.parse_args()
    DEBUG = args.debug

    RAW.mkdir(parents=True, exist_ok=True)
    symbols = pd.read_csv(HERE / "symbols.csv", dtype=str).fillna("")
    if args.only:
        wanted = {normalize(s) for s in args.only}
        symbols = symbols[symbols["symbol"].map(normalize).isin(wanted)]

    # Cache of symbol -> insCode. You can fix a wrong match by editing this file.
    cache_path = DATA / "instruments.csv"
    cache = (pd.read_csv(cache_path, dtype=str).set_index("symbol")["ins_code"].to_dict()
             if cache_path.exists() else {})
    names: dict[str, str] = {}

    frames: dict[str, pd.DataFrame] = {}
    failed: dict[str, str] = {}
    print(f"Downloading {len(symbols)} symbols from TSETMC ...\n")
    for _, s in symbols.iterrows():
        sym, code = s["symbol"], s["code"]
        print(f"• {sym} ({code})")
        try:
            ins = cache.get(sym)
            if not ins:
                found = resolve(sym)
                if found is None:
                    failed[sym] = "not found"
                    continue
                ins = str(found["insCode"])
                names[sym] = found.get("lVal30", "")
                cache[sym] = ins
            df = rows_to_frame(fetch_daily_rows(ins))
            df.to_csv(RAW / f"{code}.csv", index=False, encoding="utf-8-sig")
            frames[code] = df
            print(f"   ✓ {len(df)} days  {df['jdate'].iloc[0]} → {df['jdate'].iloc[-1]}"
                  f"  (adjustment events: {int(df['adj_event'].sum())})")
        except Exception as e:  # keep going with the other symbols
            failed[sym] = str(e)
            print(f"   ✗ {e}")
        time.sleep(0.5)  # be polite to the server

    # save the insCode cache
    old_names = (pd.read_csv(cache_path, dtype=str).set_index("symbol")["name"].to_dict()
                 if cache_path.exists() else {})
    pd.DataFrame([{"symbol": k, "ins_code": v, "name": names.get(k) or old_names.get(k, "")}
                  for k, v in cache.items()]).to_csv(cache_path, index=False, encoding="utf-8-sig")

    print("\n• شاخص کل (TEDPIX)")
    try:
        idx = fetch_index()
        idx.to_csv(RAW / "TEDPIX.csv", index=False, encoding="utf-8-sig")
        frames["TEDPIX"] = idx
        print(f"   ✓ {len(idx)} days")
    except Exception as e:
        failed["TEDPIX"] = str(e)
        print(f"   ✗ {e}  (not essential — analysis works without it)")

    if not frames:
        print("\nNothing downloaded. Is your VPN off? Try:  python fetch_data.py --debug --only فملی")
        return 1

    # combined tables for the last N years
    start = pd.Timestamp.today().normalize() - pd.DateOffset(days=int(365.25 * args.years))
    prices = pd.DataFrame({c: f.set_index("date")["adj_close"] for c, f in frames.items()}).sort_index()
    rets = pd.DataFrame({c: f.set_index("date")["ret"] for c, f in frames.items()}).sort_index()
    prices, rets = prices[prices.index >= start], rets[rets.index >= start]
    for table, name, digits in ((prices, "prices_adj.csv", 2), (rets, "returns_daily.csv", 6)):
        out = table.round(digits)
        out.insert(0, "jdate", out.index.map(jalali_str))
        out.index.name = "date"
        out.to_csv(DATA / name, encoding="utf-8-sig")

    meta = {
        "downloaded_at": datetime.now().isoformat(timespec="seconds"),
        "years": args.years,
        "symbols": {c: int(len(f)) for c, f in frames.items()},
        "failed": failed,
    }
    (DATA / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nDone: {len(frames)} series saved in {DATA}")
    if failed:
        print("Problems:")
        for k, v in failed.items():
            print(f"   {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
