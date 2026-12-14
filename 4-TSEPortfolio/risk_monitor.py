"""
risk_monitor.py - the daily watch of the House of Lords (the market brake), the risk thermometer,
fear & greed, and warnings for your own holdings. Writes reports/risk_report.html and can send alerts
(Bale, Telegram or email) when something important changes.

Run it after the fetch scripts:

    python3 risk_monitor.py                 # report + alerts only if something changed
    python3 risk_monitor.py --summary       # always send a short summary (e.g. weekly)
    python3 risk_monitor.py --no-alerts     # report only
    python3 risk_monitor.py --base https://raw.githubusercontent.com/houmanhaghi/Gold3nMind/main/4-TSEPortfolio
                                            # read the data from GitHub instead of the local folder

Alerts are configured in alerts.json (never pushed to GitHub). See alerts.example.json.

The rule itself lives in lords.py and is the one tested in parliament.ipynb (2008-2026 history).
The moving-average length is the one parliament.ipynb chose last time it ran on this computer
(reports/lords_params.json); without that file, lords.DEFAULT_MA is used.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import smtplib
import sys
from email.mime.text import MIMEText
from pathlib import Path

import numpy as np
import pandas as pd
import requests

import lords as C
from tse_common import LEX, has_any, jalali_str

HERE = Path(__file__).resolve().parent
LABELS = {"downtrend": "index below its 100-day average", "falling": "index fell over 20 days",
          "overheat": "index far above its 1-year average", "volatility": "index moving violently",
          "outflow": "individuals taking money out"}


# ----------------------------------------------------------------------------- data
def read_wide(base: str, name: str) -> pd.DataFrame:
    df = pd.read_csv(f"{base}/data/{name}", parse_dates=["date"], index_col="date")
    return df.drop(columns="jdate", errors="ignore")


def load(base: str) -> dict:
    d = {"P": read_wide(base, "prices_adj.csv"), "V": read_wide(base, "values_daily.csv")}
    d["assets"] = pd.read_csv(f"{base}/data/assets.csv").set_index("code")
    for key, name in [("fund", "fundamentals.csv"), ("flows", "flows.csv")]:
        try:
            d[key] = (pd.read_csv(f"{base}/data/{name}", parse_dates=["date"]) if key == "flows" else
                      pd.read_csv(f"{base}/data/{name}").set_index("code"))
        except Exception:
            d[key] = None
    return d


def lords_params() -> tuple[int, list]:
    """Moving-average length and extra conditions chosen by the last run of parliament.ipynb."""
    p = HERE / "reports" / "lords_params.json"
    try:
        d = json.loads(p.read_text())
        return int(d["ma_days"]), list(d.get("extra", []))
    except Exception:
        return C.DEFAULT_MA, []


def breadth(d: dict) -> float | None:
    """Share of liquid stocks above their own 50-day average (information only)."""
    P, V = d["P"].drop(columns="TEDPIX", errors="ignore"), d["V"]
    V = V.reindex(index=P.index, columns=P.columns)
    P = P.mask(V.eq(0)).ffill(limit=5)
    liquid = V.rolling(60, min_periods=20).mean().iloc[-1] > 1e10
    above = (P.iloc[-1] > P.rolling(50, min_periods=30).mean().iloc[-1]) & liquid
    return float(above.sum() / max(liquid.sum(), 1)) if liquid.sum() else None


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
            w.append(f"{s.iloc[-1] / hi - 1:.0%} below its 12-month high")
        m1 = s.iloc[-1] / s[s.index <= s.index[-1] - pd.DateOffset(months=1)].iloc[-1] - 1 if len(s) > 30 else np.nan
        if m1 < -0.15:
            w.append(f"fell {m1:.0%} in a month")
        if d["flows"] is not None:
            f = d["flows"][d["flows"]["code"] == c].tail(20)
            vv = V[c].dropna().tail(20).sum() / 1e6 if c in V else 0
            if len(f) >= 10 and vv > 0:
                r = (f["buy_i_val"].sum() - f["sell_i_val"].sum()) / vv
                if r < -0.10:
                    w.append(f"individual money leaving {r:+.0%} of turnover")
        fu = d["fund"]
        if fu is not None and c in fu.index:
            nav = fu.at[c, "nav"] if "nav" in fu else np.nan
            if pd.notna(nav) and nav > 0 and s.iloc[-1] / nav - 1 > 0.05:
                w.append(f"price {s.iloc[-1] / nav - 1:+.0%} above NAV (bubble)")
            if has_any(fu.at[c, "fund_type"], LEX["delisted_words"]):
                w.append("delisting notice")
        if w:
            rows.append({"code": c, "symbol": a.at[c, "symbol"], "warning": "; ".join(w)})
    return pd.DataFrame(rows, columns=["code", "symbol", "warning"])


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
    if r >= C.THERMO_EXIT:
        return "RED: high risk", "#c0392b"
    if r >= C.THERMO_REENTER:
        return "YELLOW: caution", "#d68910"
    return "GREEN: calm", "#1e8449"


def fg_label(x: float) -> str:
    return ("extreme fear" if x < 20 else "fear" if x < 40 else "neutral" if x < 60 else
            "greed" if x < 80 else "extreme greed")


def decision_text(v: pd.Series, exposure: float) -> str:
    if exposure > 0:
        return "STAY IN the market"
    why = []
    if not v["trend_ok"]:
        why.append("index below its moving average")
    if not v["flow_ok"]:
        why.append("individuals are not buying yet")
    if not v["thermo_ok"]:
        why.append("thermometer red")
    return "STAY OUT (in dollars)" + (": " + ", ".join(why) if why else ": thermometer still cooling down")


def chart(t: pd.DataFrame, expo: pd.Series) -> str:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    t = t[t.index >= t.index[-1] - pd.DateOffset(years=3)]
    expo = expo.reindex(t.index)
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(11, 6.5), sharex=True, gridspec_kw={"height_ratios": [1.3, 1]})
    a1.plot(t.index, t["tedpix"], color="black", lw=1.4)
    a1.set_yscale("log"); a1.set_title("TEDPIX, last 3 years (red = House of Lords says out)"); a1.grid(alpha=.3)
    a1.fill_between(t.index, t["tedpix"].min(), t["tedpix"].max(), where=(expo == 0).values, color="red", alpha=.15)
    a2.plot(t.index, t["thermometer"], color="tab:red", lw=1.6, label="Risk thermometer")
    a2.plot(t.index, t["fear_greed"], color="tab:green", lw=1.1, alpha=.8, label="Fear & greed")
    a2.axhline(C.THERMO_EXIT, color="tab:red", ls="--", lw=.8); a2.axhline(C.THERMO_REENTER, color="grey", ls="--", lw=.8)
    a2.set_ylim(0, 100); a2.grid(alpha=.3); a2.legend(loc="upper left")
    plt.tight_layout()
    buf = io.BytesIO(); fig.savefig(buf, format="png", dpi=90); plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def build_report(t, v, decision, n_ma, sims, warns, pe, br, out_path: Path) -> None:
    now = t.dropna(subset=["thermometer"]).iloc[-1]
    lab, color = level(now["thermometer"])
    rows = "".join(f"<tr><td>{LABELS[k]}</td><td>{now[f'd_{k}']:.0f}</td></tr>" for k in LABELS if pd.notna(now[f"d_{k}"]))
    extra = [f"TEDPIX {now['tedpix']:,.0f} | 20-day change {now['mom20']:+.1%} | vs 1-year average {now['stretch']:+.0%}"
             + (f" | stocks above their 50-day average {br:.0%}" if br is not None else ""),
             f"Individual money, last 20 days: {now['net20_bn_toman']:+,.0f} billion toman ({now['flow20']:+.1%} of turnover)"]
    if pe:
        extra.append(f"Market P/E (forecast EPS): {pe:.1f}")
    members = (f"<tr><td>Trend: index above its {n_ma}-day average</td><td>{'yes' if v['trend_ok'] else 'no'}</td></tr>"
               f"<tr><td>Money flow: individuals net buyers (20 days)</td><td>{'yes' if v['flow_ok'] else 'no'}</td></tr>"
               f"<tr><td>Thermometer below {C.THERMO_EXIT}</td><td>{'yes' if v['thermo_ok'] else 'no'}</td></tr>")
    bt = "".join(f"<tr><td>{k}</td><td>{s['usd_per_year']:+.1%}</td><td>{s['rial_per_year']:+.0%}</td>"
                 f"<td>{s['max_drawdown']:.0%}</td></tr>" for k, s in sims.items())
    w_html = ("<p>No warnings for your holdings.</p>" if warns.empty else
              "<table><tr><th>Symbol</th><th>Warning</th></tr>" +
              "".join(f"<tr><td>{r.symbol}</td><td>{r.warning}</td></tr>" for r in warns.itertuples()) + "</table>")
    html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>TSE risk monitor</title>
<style>body{{font-family:-apple-system,Helvetica,Arial,sans-serif;max-width:900px;margin:24px auto;padding:0 16px;color:#222;line-height:1.6}}
.big{{font-size:40px;font-weight:bold}} .card{{display:inline-block;padding:14px 22px;margin:6px;border-radius:12px;background:#f5f5f5;min-width:230px;text-align:center}}
table{{border-collapse:collapse;margin:8px 0}} td,th{{border:1px solid #ddd;padding:4px 12px}} img{{max-width:100%}}</style></head><body>
<h1>Tehran Stock Exchange risk monitor</h1><p>Last data: {now['jdate']} | built: {jalali_str(pd.Timestamp.today())}</p>
<div class="card"><div>House of Lords</div><div class="big">{'IN' if decision['exposure'] > 0 else 'OUT'}</div><div>{decision['text']}</div></div>
<div class="card"><div>Risk thermometer</div><div class="big" style="color:{color}">{now['thermometer']:.0f}</div><div>{lab}</div></div>
<div class="card"><div>Fear &amp; greed</div><div class="big">{now['fear_greed']:.0f}</div><div>{fg_label(now['fear_greed'])}</div></div>
<p>{'<br>'.join(extra)}</p>
<h2>Votes of the House of Lords today</h2><table>{members}</table>
<h2>Thermometer parts (0 = calmest, 100 = most dangerous reading since 2008)</h2><table>{rows}</table>
<h2>Warnings for your holdings</h2>{w_html}
<h2>The same rule on the past (from {jalali_str(sims['House of Lords']['start'])}, 1% cost per switch)</h2>
<table><tr><th></th><th>dollar growth / year</th><th>rial growth / year</th><th>max drawdown</th></tr>{bt}</table>
<img src="data:image/png;base64,{chart(t, decision['series'])}">
<p style="color:#777">A decision tool for yourself, not investment advice. No indicator can foresee a war or a sudden closure.</p>
</body></html>"""
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text(html, encoding="utf-8")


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
            msg["Subject"], msg["From"], msg["To"] = "TSE risk monitor", e["user"], e["to"]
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

    t = C.market_features(C.load_market(args.base))
    n_ma, extra = lords_params()
    votes = C.votes(t, n_ma, extra_back=C.extra_condition(t, extra) if extra else None)
    v, exposure = votes.iloc[-1], float(votes["exposure"].iloc[-1])
    decision = {"exposure": exposure, "text": decision_text(v, exposure), "series": votes["exposure"]}

    start = pd.Timestamp("2012-01-01") if "usd" in t else t.index[300]
    sims = {}
    for name, e in [("House of Lords", votes["exposure"]), ("Hold the index", pd.Series(1.0, index=t.index)),
                    ("Hold dollars", pd.Series(0.0, index=t.index))]:
        sim = C.simulate(t, e, start)
        sims[name] = C.stats(sim) | {"start": sim.index[0]}
        sims[name].setdefault("usd_per_year", float("nan"))

    d = load(args.base)
    warns = holding_warnings(d)
    pe = market_pe(d)
    br = breadth(d)
    report = HERE / "reports" / "risk_report.html"
    build_report(t, v, decision, n_ma, sims, warns, pe, br, report)
    hist = t[["tedpix", "thermometer", "fear_greed", "mom20", "stretch", "flow20"]].join(votes)
    hist.insert(0, "jdate", hist.index.map(jalali_str))
    hist.round(4).to_csv(HERE / "reports" / "risk_history.csv", index_label="date")

    now = t.dropna(subset=["thermometer"]).iloc[-1]
    lab, _ = level(now["thermometer"])
    state_path = HERE / "reports" / "risk_state.json"
    old = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    state = {"date": now["jdate"], "lords": "IN" if exposure > 0 else "OUT", "level": lab,
             "risk": round(float(now["thermometer"]), 1),
             "warnings": sorted(warns["symbol"] + ": " + warns["warning"]) if len(warns) else []}
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"{now['jdate']}  House of Lords: {decision['text']}")
    print(f"thermometer {now['thermometer']:.0f} ({lab})  fear&greed {now['fear_greed']:.0f} ({fg_label(now['fear_greed'])})")
    print(f"report: {report}")
    if not warns.empty:
        print("warnings:\n" + warns[["symbol", "warning"]].to_string(index=False))

    changed = (old.get("lords") != state["lords"] or old.get("level") != lab
               or set(old.get("warnings", [])) != set(state["warnings"]))
    cfg_path = HERE / "alerts.json"
    if args.no_alerts or not cfg_path.exists() or not (changed or args.summary):
        return 0
    head = "*** HOUSE OF LORDS CHANGED ITS DECISION ***\n" if old.get("lords") not in (None, state["lords"]) else ""
    text = (f"{head}TSE risk monitor - {now['jdate']}\n"
            f"House of Lords: {decision['text']}\n"
            f"Thermometer: {now['thermometer']:.0f} ({lab})" +
            (f"  (before: {old.get('level')})" if old.get("level") not in (None, lab) else "") +
            f"\nFear & greed: {now['fear_greed']:.0f} ({fg_label(now['fear_greed'])})\n" +
            ("Holdings:\n" + "\n".join(f"- {w}" for w in state["warnings"]) if state["warnings"] else "Holdings: no warnings"))
    print("alerts:", ", ".join(send_alerts(json.loads(cfg_path.read_text(encoding="utf-8")), text)) or "none configured")
    return 0


if __name__ == "__main__":
    sys.exit(main())
