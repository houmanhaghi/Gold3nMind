"""Shared helpers for the data scripts: HTTP, Persian text normalisation, Jalali dates."""
from __future__ import annotations

import json
import random
import time
from pathlib import Path

import pandas as pd
import requests

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
})
DEBUG = False
BYTES = 0   # bytes actually received over the network (after compression), for the internet-usage report


def get_json(url: str, params: dict | None = None, headers: dict | None = None, tries: int = 5):
    """GET a JSON url, retrying on errors (Iranian servers often answer 403/timeout at random)."""
    global BYTES
    last_error = ""
    for attempt in range(tries):
        try:
            r = SESSION.get(url, params=params, headers=headers, timeout=25)
            try:
                BYTES += r.raw.tell() or len(r.content)
            except Exception:
                BYTES += len(r.content)
            if r.status_code == 200:
                data = r.json()
                if DEBUG:
                    print(f"\n[debug] {r.url}\n{json.dumps(data, ensure_ascii=False)[:800]}\n")
                return data
            last_error = f"HTTP {r.status_code}"
        except (requests.RequestException, ValueError) as e:
            last_error = type(e).__name__
        time.sleep(1.5 * 2 ** attempt + random.random())
    raise RuntimeError(f"no answer from {url} ({last_error})")


# ----------------------------------------------------------------------------- Persian text
# All Persian strings live in lexicon_fa.json (data), so no source file contains Persian text.
HERE = Path(__file__).resolve().parent
LEX = json.loads((HERE / "lexicon_fa.json").read_text(encoding="utf-8"))
_DIGITS = str.maketrans(LEX["digits_from"], LEX["digits_to"])
_CHARS = LEX["char_map"]
_LATIN = LEX["latin"]


def normalize(text) -> str:
    """TSETMC mixes Arabic and Persian letters (yeh, kaf) and digits; make both sides comparable."""
    t = str(text)
    for a, b in _CHARS.items():
        t = t.replace(a, b)
    return t.translate(_DIGITS).strip()


def tidy(text) -> str:
    """Readable form: Arabic letters replaced by Persian ones, spaces kept."""
    t = str(text)
    for a, b in _CHARS.items():
        if b:
            t = t.replace(a, b)
    return " ".join(t.split())


def to_number_text(text) -> str:
    """Persian/Arabic digits -> ASCII, thousands separators removed."""
    t = str(text).translate(_DIGITS)
    for sep in LEX["thousands_sep"]:
        t = t.replace(sep, "")
    return t.strip()


def has_any(text, words) -> bool:
    n = normalize(text)
    return any(normalize(w) in n for w in words)


ASSET_CLASSES = ("gold_commodity", "fixed_income", "leveraged", "mixed", "real_estate")


def asset_class(kind: str, name: str = "", fund_type: str = "", symbol: str = "") -> str:
    """'stock', 'equity_fund' or one of ASSET_CLASSES, from the fund's name, type and ticker."""
    if str(kind) != "fund":
        return "stock"
    text = f"{name} {fund_type} {symbol}"
    for cls in ASSET_CLASSES:
        if has_any(text, LEX["asset_class_words"][cls]):
            return cls
    return "equity_fund"


def translit(symbol: str) -> str:
    """Rough Latin code for chart labels and file names (e.g. VKHARZM)."""
    s = normalize(symbol)
    out = "".join(_LATIN.get(ch, ch if ch.isascii() and ch.isalnum() else "") for ch in s)
    return (out or "X").upper()


# ----------------------------------------------------------------------------- Jalali dates
def g2j(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Gregorian -> Jalali."""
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
        return jy, 1 + days // 31, 1 + days % 31
    return jy, 7 + (days - 186) // 30, 1 + (days - 186) % 30


def j2g(jy: int, jm: int, jd: int) -> tuple[int, int, int]:
    """Jalali -> Gregorian."""
    jy += 1595
    days = (-355668 + 365 * jy + (jy // 33) * 8 + ((jy % 33) + 3) // 4 + jd
            + (31 * (jm - 1) if jm < 7 else (jm - 7) * 30 + 186))
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = (gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0
    month_days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 1
    for md in month_days:
        if gd <= md:
            break
        gd -= md
        gm += 1
    return gy, gm, gd


def jalali_str(ts: pd.Timestamp) -> str:
    y, m, d = g2j(ts.year, ts.month, ts.day)
    return f"{y:04d}/{m:02d}/{d:02d}"


def parse_any_date(text: str) -> pd.Timestamp | None:
    """'2025-03-21', '2025/03/21', '1404/01/01' or '20250321' -> Timestamp."""
    t = str(text).translate(_DIGITS).strip()
    digits = t.replace("/", "-").split("-")
    try:
        if len(digits) == 3:
            y, m, d = map(int, digits)
        elif len(t) == 8 and t.isdigit():
            y, m, d = int(t[:4]), int(t[4:6]), int(t[6:])
        else:
            return None
        if 1300 <= y <= 1500:
            y, m, d = j2g(y, m, d)
        return pd.Timestamp(y, m, d)
    except (ValueError, TypeError):
        return None


def mb_used() -> str:
    return f"{BYTES / 1e6:,.1f} MB"
