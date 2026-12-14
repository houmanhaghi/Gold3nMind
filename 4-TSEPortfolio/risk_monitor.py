"""
risk_monitor.py — the market's risk thermometer and fear & greed index, plus warnings
for your own holdings. Writes reports/risk_report.html and can send alerts
(Bale, Telegram or email) when something important changes.

Run it after the fetch scripts:

    python risk_monitor.py                 # report + alerts only if something changed
    python risk_monitor.py --summary       # always send a short summary (e.g. weekly)
    python risk_monitor.py --no-alerts     # report only
    python risk_monitor.py --base https://raw.githubusercontent.com/houmanhaghi/Gold3nMind/main/4-TSEPortfolio
                                           # read the data from GitHub instead of the local folder

Alerts are configured in alerts.json (never pushed to GitHub). See alerts.example.json.

How it works
------------
Six readings of the whole market, each turned into a 0-100 "danger" score by comparing
today with the market's own history (100 = the most dangerous reading seen so far):
  downtrend  : total index below its 100-day average
  momentum   : index fell over the last 20 trading days
  breadth    : few stocks are above their own 50-day average
  outflow    : individuals (حقیقی) are taking money out
  volatility : the index is moving violently
  overheat   : the index is far above its 1-year average (euphoria, like summer 1399)
Risk thermometer = weighted average of the six.
Fear & greed = the opposite view of the first five (0 = extreme fear, 100 = extreme greed).
Rule tested on the data: exit to dollar when risk >= EXIT, come back when risk <= REENTER.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import smtplib
import sys
from datetime import datetime
from email.mime.text import MIMEText
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from tse_common import jalali_str

HERE = Path(__file__).resolve().parent
WEIGHTS = {"downtrend": .20, "momentum": .15, "breadth": .20, "outflow": .20, "volatility": .10, "overheat": .15}
EXIT, REENTER = 70, 50
LABELS_FA = {"downtrend": "روند نزولی شاخص", "momentum": "افت ۲۰ روز اخیر", "breadth": "ضعف پهنای بازار",
             "outflow": "خروج پول حقیقی", "volatility": "تلاطم شاخص", "overheat": "داغ شدن بیش از حد"}


# ----------------------------------------------------------------------------- data
def read_wide(base: str, name: str) -> pd.DataFrame:
    df = pd.read_csv(f"{base}/data/{name}", parse_dates=["date"], index_col="date")
    return df.drop(columns="jdate", errors="ignore")


def load(base: str) -> dict:
    d = {"P": read_wide(base, "prices_adj.csv"), "V": read_wide(base, "values_daily.csv")}
    d["assets"] = pd.read_csv(f"{base}/data/assets.csv").set_index("code")
    for key, name in [("macro", "macro.csv"), ("fund", "fundamentals.csv"), ("flows", "flows.csv")]:
        try:
            d[key] = (read_wide(base, name) if key == "macro" else
                      pd.read_csv(f"{base}/data/{name}", parse_dates=["date"]) if key == "flows" else
                      pd.read_csv(f"{base}/data/{name}").set_index("code"))
        except Exception:
            d[key] = None
    return d


# ----------------------------------------------------------------------------- thermometer
def pct(x: pd.Series, flip: bool = False) -> pd.Series:
    """Percentile of each day's value among all days up to it (no look-ahead)."""
    return (-x if flip else x).expanding(min_periods=120).rank(pct=True) * 100


def thermometer(d: dict) -> pd.DataFrame:
    P, V = d["P"].copy(), d["V"]
    bench = P.pop("TEDPIX")
    V = V.reindex(index=P.index, columns=P.columns)
    P = P.mask(V.eq(0))                                     # no trade = no price
    open_ = (V > 0).sum(axis=1) / V.notna().sum(axis=1).clip(lower=1) >= 0.3
    b = bench[open_].dropna()
    idx = b.index

    trend = b / b.rolling(100, min_periods=60).mean() - 1
    mom = b.pct_change(20)
    stretch = b / b.rolling(250, min_periods=120).mean() - 1
    vol = b.pct_change().rolling(20).std() * np.sqrt(240)
    Pi = P.loc[idx].ffill(limit=5)
    liquid = V.loc[idx].rolling(60, min_periods=20).mean() > 1e10        # > 1 bn toman a day
    breadth = ((Pi > Pi.rolling(50, min_periods=30).mean()) & liquid).sum(axis=1) / liquid.sum(axis=1).clip(lower=1)

    t = pd.DataFrame(index=idx)
    t["tedpix"] = b
    t["trend"], t["mom20"], t["stretch"], t["vol20"], t["breadth"] = trend, mom, stretch, vol, breadth
    if d["flows"] is not None:
        g = d["flows"].groupby("date")[["buy_i_val", "sell_i_val"]].sum().reindex(idx)
        net = (g["buy_i_val"] - g["sell_i_val"]) * 1e6                 # rial
        turnover = V.loc[idx].sum(axis=1)
        t["flow20"] = net.rolling(20, min_periods=10).sum() / turnover.rolling(20, min_periods=10).sum()
        t["net20_bn_toman"] = net.rolling(20, min_periods=10).sum() / 1e10

    danger = pd.DataFrame({"downtrend": pct(trend, True), "momentum": pct(mom, True), "breadth": pct(breadth, True),
                           "volatility": pct(vol), "overheat": pct(stretch)})
    greed = pd.DataFrame({"trend": pct(trend), "momentum": pct(mom), "breadth": pct(breadth), "calm": pct(vol, True)})
    if "flow20" in t:
        danger["outflow"] = pct(t["flow20"], True)
        greed["inflow"] = pct(t["flow20"])
    w = {k: v for k, v in WEIGHTS.items() if k in danger}
    t["risk"] = sum(danger[k] * v for k, v in w.items()) / sum(w.values())
    t["fear_greed"] = greed.mean(axis=1)
    for k in danger:
        t[f"d_{k}"] = danger[k]
    t["jdate"] = t.index.map(jalali_str)
    return t


def backtest(t: pd.DataFrame, dollar: pd.Series | None, cost: float = 0.01):
    """Exit to dollar when risk >= EXIT, back to the index when risk <= REENTER (decided at the close,
    executed one trading day later, 1% cost per switch). Returns daily NAV of rule, index and dollar."""
    sig = t["risk"].dropna()
    if dollar is None or len(sig) < 30:
        return None
    days = pd.date_range(sig.index[0], t.index[-1])
    bd = t["tedpix"].reindex(days).ffill()
    dd = dollar.reindex(days).ffill().bfill()
    open_days = set(t.index)
    inm, pending, nav, out, switches = True, None, 1.0, [], []
    for prev, day in zip(days[:-1], days[1:]):
        nav *= (bd[day] / bd[prev]) if inm else (dd[day] / dd[prev])
        if day in open_days:
            if pending is not None:
                inm = pending
                nav *= 1 - cost
                switches.append((day, "بازگشت به بورس" if inm else "خروج به دلار"))
                pending = None
            s = sig.get(day, np.nan)
            if inm and s >= EXIT:
                pending = False
            elif not inm and s <= REENTER:
                pending = True
        out.append(nav)
    navs = pd.DataFrame({"rule": out, "index": (bd / bd.iloc[0]).iloc[1:].values,
                         "dollar": (dd / dd.iloc[0]).iloc[1:].values}, index=days[1:])
    return navs, switches


# ----------------------------------------------------------------------------- holdings
def holding_warnings(d: dict) -> pd.DataFrame:
    a, P, V = d["assets"], d["P"], d["V"]
    mine = [c for c in a.index[a["mine"] == 1] if c in P]
    rows = []
    for c in mine:
        s = P[c].mask(V.get(c, pd.Series(dtype=float)).reindex(P.index).eq(0)).dropna()
        if s.empty:
            continue
        w = []
        hi = s[s.index > s.index[-1] - pd.DateOffset(months=12)].max()
        if s.iloc[-1] / hi - 1 < -0.25:
            w.append(f"{s.iloc[-1] / hi - 1:.0%} زیر سقف ۱۲ ماهه")
        m1 = s.iloc[-1] / s[s.index <= s.index[-1] - pd.DateOffset(months=1)].iloc[-1] - 1 if len(s) > 30 else np.nan
        if m1 < -0.15:
            w.append(f"افت {m1:.0%} در یک ماه")
        if d["flows"] is not None:
            f = d["flows"][d["flows"]["code"] == c].tail(20)
            vv = V[c].dropna().tail(20).sum() / 1e6 if c in V else 0
            if len(f) >= 10 and vv > 0:
                r = (f["buy_i_val"].sum() - f["sell_i_val"].sum()) / vv
                if r < -0.10:
                    w.append(f"خروج پول حقیقی {r:+.0%}")
        fu = d["fund"]
        if fu is not None and c in fu.index:
            nav = fu.at[c, "nav"] if "nav" in fu else np.nan
            if pd.notna(nav) and nav > 0 and s.iloc[-1] / nav - 1 > 0.05:
                w.append(f"حباب {s.iloc[-1] / nav - 1:+.0%}")
            if "لغو" in str(fu.at[c, "fund_type"]):
                w.append("لغو پذیرش")
        if w:
            rows.append({"code": c, "نماد": a.at[c, "symbol"], "هشدار": "، ".join(w)})
    return pd.DataFrame(rows)


def market_pe(d: dict) -> float | None:
    fu, a, P = d["fund"], d["assets"], d["P"]
    if fu is None or "eps_est" not in fu:
        return None
    stocks = [c for c in a.index[a["kind"] == "stock"] if c in fu.index and c in P]
    last = P[stocks].ffill().iloc[-1]
    f = fu.loc[stocks]
    ok = (f["eps_est"] > 0) & (f["shares"] > 0) & last.notna()
    cap, earn = (last[ok] * f.loc[ok, "shares"]).sum(), (f.loc[ok, "eps_est"] * f.loc[ok, "shares"]).sum()
    return cap / earn if earn > 0 else None


# ----------------------------------------------------------------------------- report
def level(r: float) -> tuple[str, str]:
    if r >= EXIT:
        return "قرمز: خطر بالا", "#c0392b"
    if r >= REENTER:
        return "زرد: احتیاط", "#d68910"
    return "سبز: آرام", "#1e8449"


def fg_label(x: float) -> str:
    return ("ترس شدید" if x < 20 else "ترس" if x < 40 else "خنثی" if x < 60 else "طمع" if x < 80 else "طمع شدید")


def chart(t: pd.DataFrame) -> str:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True, gridspec_kw={"height_ratios": [1.3, 1]})
    a1.plot(t.index, t["tedpix"], color="black", lw=1.4)
    a1.set_yscale("log"); a1.set_title("TEDPIX (red = risk at or above exit level)"); a1.grid(alpha=.3)
    red = t["risk"] >= EXIT
    a1.fill_between(t.index, t["tedpix"].min(), t["tedpix"].max(), where=red.values, color="red", alpha=.15)
    a2.plot(t.index, t["risk"], color="tab:red", lw=1.6, label="Risk thermometer")
    a2.plot(t.index, t["fear_greed"], color="tab:green", lw=1.1, alpha=.8, label="Fear & greed")
    a2.axhline(EXIT, color="tab:red", ls="--", lw=.8); a2.axhline(REENTER, color="grey", ls="--", lw=.8)
    a2.set_ylim(0, 100); a2.grid(alpha=.3); a2.legend(loc="upper left")
    plt.tight_layout()
    buf = io.BytesIO(); fig.savefig(buf, format="png", dpi=90); plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def build_report(t, bt, warns, pe, out_path: Path) -> str:
    now = t.dropna(subset=["risk"]).iloc[-1]
    lab, color = level(now["risk"])
    rows = "".join(f"<tr><td>{LABELS_FA[k]}</td><td>{now[f'd_{k}']:.0f}</td></tr>"
                   for k in WEIGHTS if f"d_{k}" in now and pd.notna(now[f"d_{k}"]))
    extra = []
    extra.append(f"شاخص کل: {now['tedpix']:,.0f} | تغییر ۲۰ روز: {now['mom20']:+.1%} | "
                 f"فاصله از میانگین ۱ ساله: {now['stretch']:+.0%} | سهم‌های بالای میانگین ۵۰ روزه: {now['breadth']:.0%}")
    if "flow20" in now and pd.notna(now["flow20"]):
        extra.append(f"پول حقیقی ۲۰ روز اخیر: {now['net20_bn_toman']:+,.0f} میلیارد تومان ({now['flow20']:+.1%} از کل معاملات)")
    if pe:
        extra.append(f"P/E بازار (با EPS پیش‌بینی): {pe:.1f}")
    bt_html = ""
    if bt is not None:
        navs, sw = bt
        f = navs.iloc[-1]
        dd = {k: (navs[k] / navs[k].cummax() - 1).min() for k in navs}
        bt_html = (f"<h2>آزمون قانون روی گذشته ({jalali_str(navs.index[0])} تا امروز)</h2>"
                   f"<p>قانون: وقتی دماسنج به {EXIT} رسید از بورس به دلار برو، وقتی به {REENTER} برگشت دوباره وارد شو "
                   f"(یک روز تأخیر و ۱٪ هزینه برای هر جابه‌جایی).</p><table><tr><th></th><th>بازده ریالی</th><th>بیشترین افت</th></tr>"
                   f"<tr><td>قانون دماسنج</td><td>{f['rule'] - 1:+.0%}</td><td>{dd['rule']:.0%}</td></tr>"
                   f"<tr><td>نگه‌داشتن شاخص</td><td>{f['index'] - 1:+.0%}</td><td>{dd['index']:.0%}</td></tr>"
                   f"<tr><td>نگه‌داشتن دلار</td><td>{f['dollar'] - 1:+.0%}</td><td>{dd['dollar']:.0%}</td></tr></table>"
                   f"<p>جابه‌جایی‌ها: " + "، ".join(f"{jalali_str(d_)} {s}" for d_, s in sw) + "</p>")
    w_html = ("<p>هیچ هشداری برای سبد تو نیست.</p>" if warns.empty else
              "<table><tr><th>نماد</th><th>هشدار</th></tr>" +
              "".join(f"<tr><td>{r['نماد']}</td><td>{r['هشدار']}</td></tr>" for _, r in warns.iterrows()) + "</table>")
    html = f"""<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8"><title>دماسنج ریسک بورس</title>
<style>body{{font-family:Vazirmatn,Tahoma,sans-serif;max-width:900px;margin:24px auto;padding:0 16px;color:#222;line-height:1.8}}
.big{{font-size:46px;font-weight:bold}} .card{{display:inline-block;padding:14px 22px;margin:6px;border-radius:12px;background:#f5f5f5;min-width:220px;text-align:center}}
table{{border-collapse:collapse;margin:8px 0}} td,th{{border:1px solid #ddd;padding:4px 12px}} img{{max-width:100%}}</style></head><body>
<h1>دماسنج ریسک بورس تهران</h1><p>آخرین داده: {now['jdate']} | ساخته شده: {jalali_str(pd.Timestamp.today())}</p>
<div class="card"><div>دماسنج ریسک</div><div class="big" style="color:{color}">{now['risk']:.0f}</div><div>{lab}</div></div>
<div class="card"><div>ترس و طمع</div><div class="big">{now['fear_greed']:.0f}</div><div>{fg_label(now['fear_greed'])}</div></div>
<p>{'<br>'.join(extra)}</p>
<h2>اجزای دماسنج (۰ = آرام‌ترین، ۱۰۰ = خطرناک‌ترین حالتی که تا حالا دیده شده)</h2><table>{rows}</table>
<h2>هشدارهای سبد تو</h2>{w_html}
{bt_html}
<img src="data:image/png;base64,{chart(t.dropna(subset=['risk']))}">
<p style="color:#777">این گزارش ابزار تصمیم‌گیری خودت است، نه توصیه‌ی سرمایه‌گذاری. هیچ شاخصی جنگ یا اتفاق ناگهانی را پیش‌بینی نمی‌کند.</p>
</body></html>"""
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return lab


# ----------------------------------------------------------------------------- alerts
def send_alerts(cfg: dict, text: str) -> list[str]:
    sent = []
    for name, base in (("bale", "https://tapi.bale.ai"), ("telegram", "https://api.telegram.org")):
        c = cfg.get(name) or {}
        if c.get("token") and c.get("chat_id"):
            try:
                r = requests.post(f"{base}/bot{c['token']}/sendMessage",
                                  json={"chat_id": c["chat_id"], "text": text}, timeout=20)
                sent.append(f"{name}: {'ok' if r.ok else r.status_code}")
            except Exception as e:
                sent.append(f"{name}: {type(e).__name__}")
    e = cfg.get("email") or {}
    if e.get("smtp_host") and e.get("to"):
        try:
            msg = MIMEText(text, _charset="utf-8")
            msg["Subject"], msg["From"], msg["To"] = "دماسنج ریسک بورس", e["user"], e["to"]
            with smtplib.SMTP_SSL(e["smtp_host"], int(e.get("port", 465)), timeout=30) as s:
                s.login(e["user"], e["password"])
                s.send_message(msg)
            sent.append("email: ok")
        except Exception as ex:
            sent.append(f"email: {type(ex).__name__}")
    return sent


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=str(HERE), help="folder or URL that contains data/")
    ap.add_argument("--summary", action="store_true", help="always send a short summary")
    ap.add_argument("--no-alerts", action="store_true")
    args = ap.parse_args()

    d = load(args.base)
    t = thermometer(d)
    dollar = d["macro"]["DOLLAR"].dropna() if d["macro"] is not None and "DOLLAR" in d["macro"] else None
    bt = backtest(t, dollar)
    warns = holding_warnings(d)
    pe = market_pe(d)
    report = HERE / "reports" / "risk_report.html"
    lab = build_report(t, bt, warns, pe, report)

    hist_cols = ["jdate", "tedpix", "risk", "fear_greed", "breadth", "mom20", "stretch"] + (["flow20"] if "flow20" in t else [])
    t[hist_cols].round(4).to_csv(HERE / "reports" / "risk_history.csv", index_label="date")

    now = t.dropna(subset=["risk"]).iloc[-1]
    state_path = HERE / "reports" / "risk_state.json"
    old = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    state = {"date": now["jdate"], "level": lab, "risk": round(float(now["risk"]), 1),
             "warnings": sorted(warns["هشدار"].map(str) + " " + warns["نماد"]) if len(warns) else []}
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"{now['jdate']}  risk {now['risk']:.0f} ({lab})  fear&greed {now['fear_greed']:.0f} ({fg_label(now['fear_greed'])})")
    print(f"report: {report}")
    if not warns.empty:
        print("warnings:\n" + warns[["نماد", "هشدار"]].to_string(index=False))

    changed = old.get("level") != lab or set(old.get("warnings", [])) != set(state["warnings"])
    cfg_path = HERE / "alerts.json"
    if args.no_alerts or not cfg_path.exists() or not (changed or args.summary):
        return 0
    text = (f"دماسنج ریسک بورس — {now['jdate']}\n"
            f"ریسک: {now['risk']:.0f} ({lab})" + (f"  ← قبلاً: {old.get('level')}" if old.get("level") not in (None, lab) else "") +
            f"\nترس و طمع: {now['fear_greed']:.0f} ({fg_label(now['fear_greed'])})\n" +
            (("هشدارهای سبد:\n" + "\n".join(f"• {r['نماد']}: {r['هشدار']}" for _, r in warns.iterrows())) if len(warns) else "سبد: بدون هشدار"))
    print("alerts:", ", ".join(send_alerts(json.loads(cfg_path.read_text(encoding="utf-8")), text)) or "none configured")
    return 0


if __name__ == "__main__":
    sys.exit(main())
