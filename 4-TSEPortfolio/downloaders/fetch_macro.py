"""
fetch_macro.py — daily history of the free-market dollar, 18k gold (per gram),
Emami coin and the global gold ounce, from tgju.org. Output: data/macro.csv

Run it next to fetch_data.py (VPN OFF; tgju is an Iranian site).

    python3 downloaders/fetch_macro.py
    python3 downloaders/fetch_macro.py --debug

Manual override: if tgju does not work, put your own file in data/manual/,
named DOLLAR.csv, GOLD18.csv, COIN.csv or OUNCE.csv, with two columns:
    date,close
    1404/01/05,1035000          <- Jalali or Gregorian dates both work
Prices in rial (OUNCE in US dollars). A manual file always wins over tgju.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))   # shared modules live in utils/

import argparse
import re
import sys
from pathlib import Path

import pandas as pd

import tse_common as tc
from tse_common import get_json, jalali_str, parse_any_date, to_number_text

HERE = Path(__file__).resolve().parents[1]          # the project folder (4-TSEPortfolio)
DATA = HERE / "data"
MANUAL = DATA / "manual"

TGJU = "https://api.tgju.org/v1/market/indicator/summary-table-data/{slug}"
ITEMS = {                      # our name -> tgju page
    "DOLLAR": "price_dollar_rl",   # free-market US dollar (rial)
    "GOLD18": "geram18",           # 18k gold, per gram (rial)
    "COIN": "sekee",               # Emami gold coin (rial)
    "OUNCE": "ons",                # global gold ounce (US dollar)
}
_TAGS = re.compile(r"<[^>]+>")


def _num(text: str) -> float | None:
    t = to_number_text(_TAGS.sub("", str(text)))
    try:
        return float(t)
    except ValueError:
        return None


def parse_rows(rows: list) -> pd.Series:
    """tgju rows look like [open, low, high, close, change, change%, gregorian date, jalali date]
    (cells may contain HTML). Find the date and the 4th plain number of each row."""
    out = {}
    for r in rows:
        cells = list(r.values()) if isinstance(r, dict) else list(r)
        date = None
        for c in cells:
            t = to_number_text(_TAGS.sub("", str(c)))
            if re.fullmatch(r"\d{4}[/-]\d{1,2}[/-]\d{1,2}", t):
                d = parse_any_date(t)
                if d is not None and (date is None or d.year > 1900):
                    date = d
        nums = [x for x in (_num(c) for c in cells[:6]) if x is not None]
        if date is not None and len(nums) >= 4 and nums[3] > 0:
            out[date] = nums[3]
    s = pd.Series(out, dtype=float).sort_index()
    if len(rows) and len(s) < 0.5 * len(rows):
        raise ValueError(f"could not read most rows; first row looks like: {rows[0]!r:.300}")
    return s


def fetch_tgju(slug: str, page: int = 1000) -> pd.Series:
    rows, start = [], 0
    while True:
        data = get_json(TGJU.format(slug=slug),
                        params={"lang": "fa", "order_dir": "asc", "draw": 1, "start": start, "length": page},
                        headers={"Referer": "https://www.tgju.org/"})
        batch = data.get("data") or []
        rows += batch
        start += len(batch)
        total = int(data.get("recordsTotal") or 0)
        if not batch or (total and start >= total) or start > 30000:
            break
    return parse_rows(rows)


def read_manual(name: str) -> pd.Series | None:
    path = MANUAL / f"{name}.csv"
    if not path.exists():
        return None
    df = pd.read_csv(path, dtype=str)
    dates = df.iloc[:, 0].map(parse_any_date)
    values = df.iloc[:, 1].map(_num)
    return pd.Series(values.values, index=dates.values, dtype=float).dropna().sort_index()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()
    tc.DEBUG = args.debug
    DATA.mkdir(exist_ok=True)
    MANUAL.mkdir(exist_ok=True)

    series = {}
    for name, slug in ITEMS.items():
        s = read_manual(name)
        if s is not None:
            print(f"- {name}: {len(s)} days from data/manual/{name}.csv")
        else:
            try:
                s = fetch_tgju(slug)
                print(f"- {name}: {len(s)} days from tgju ({jalali_str(s.index[0])} -> {jalali_str(s.index[-1])})")
            except Exception as e:
                print(f"- {name}: FAILED {e}")
                continue
        series[name] = s[~s.index.duplicated(keep="last")]

    if not series:
        print("\nNothing downloaded. VPN off? Try: python fetch_macro.py --debug")
        return 1
    df = pd.DataFrame(series).sort_index()
    df.index.name = "date"
    df.insert(0, "jdate", df.index.map(jalali_str))
    df.to_csv(DATA / "macro.csv", encoding="utf-8-sig")
    print(f"\nSaved {DATA / 'macro.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
