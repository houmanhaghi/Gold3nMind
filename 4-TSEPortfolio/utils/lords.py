"""
lords.py - the House of Lords: decides HOW MUCH of the stock-market money stays in the market.

Shared by parliament.ipynb (research, calibration, backtests) and risk_monitor.py (daily alerts),
so both always apply exactly the same rule.

Members (each one votes "stay" or "leave"):
  trend       the total index is above its moving average of `ma_days` trading days
  money flow  individuals are net buyers over the last 20 trading days
  thermometer five market readings compared with the market's own history since 2008

Constitution (fast brake, slow release):
  leave   when the index breaks below its moving average, OR the thermometer turns red
  return  only when the index is back above its moving average AND individuals are net buyers
          AND the thermometer has cooled down (to 50), or - with the fast return rule - the index
          is back above its 20-day average while the thermometer is below red (70)

Why money flow is used only for returning: over 2008-2026, individuals were pouring money IN
at every big peak (1392, 1397, 1399); the outflow only started after the fall had begun.
So outflow is a poor early alarm, but a strong "do not go back in yet" signal.
See parliament.ipynb, section 3, for the evidence.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from tse_common import g2j

MA_GRID = (50, 75, 100, 150, 200)    # moving-average lengths the walk-forward test chooses from
DEFAULT_MA = 50
THERMO_EXIT, THERMO_REENTER = 70, 50
FAST_BACK_DAYS = 20                  # fast return rule: short average used after a thermometer exit
COST = 0.01                          # cost of one full switch between stocks and dollar
PCT_MIN_DAYS = 250                   # history needed before a reading can be ranked


# ----------------------------------------------------------------------------- data
def load_market(base: str) -> dict:
    """Total index (closed days removed), whole-market money flow and the dollar, from base/data/."""
    tf = pd.read_csv(f"{base}/data/tedpix_full.csv", parse_dates=["date"]).set_index("date")["close"].sort_index()
    idx = tf[tf.diff().fillna(1) != 0]                      # a frozen index means the market was closed
    flow = pd.read_csv(f"{base}/data/market_flow.csv", parse_dates=["date"]).set_index("date").sort_index()
    try:
        macro = pd.read_csv(f"{base}/data/macro.csv", parse_dates=["date"]).set_index("date")
        usd = macro["DOLLAR"].dropna()
    except Exception:
        usd = None
    try:
        rates = pd.read_csv(f"{base}/data/rates.csv", parse_dates=["date"]).set_index("date")["ytm"].dropna()
    except Exception:
        rates = None
    return {"index": idx, "flow": flow, "usd": usd, "rates": rates}


def pct(x: pd.Series) -> pd.Series:
    """Percentile (0-100) of each day's value among all days up to it: no look-ahead."""
    return x.expanding(min_periods=PCT_MIN_DAYS).rank(pct=True) * 100


def market_features(m: dict) -> pd.DataFrame:
    idx = m["index"]
    f = m["flow"].reindex(idx.index)
    turnover = f["buy_i_val"] + f["buy_n_val"]
    net = f["buy_i_val"] - f["sell_i_val"]
    t = pd.DataFrame(index=idx.index)
    t["tedpix"] = idx
    t["trend"] = idx / idx.rolling(100, min_periods=60).mean() - 1        # vs 100-day average
    t["mom20"] = idx.pct_change(20)                                      # last 20 trading days
    t["stretch"] = idx / idx.rolling(250, min_periods=120).mean() - 1    # vs 1-year average (euphoria)
    t["vol20"] = idx.pct_change().rolling(20).std() * np.sqrt(240)       # annualised volatility
    t["flow20"] = net.rolling(20, min_periods=10).sum() / turnover.rolling(20, min_periods=10).sum()
    t["net20_bn_toman"] = net.rolling(20, min_periods=10).sum() / 10      # market_flow is in billion rial
    for pre in ("fi", "gold"):                       # individuals moving into fixed-income / gold funds
        if f"{pre}_net_i" in f:
            t[f"{pre}_flow20"] = (f[f"{pre}_net_i"].rolling(20, min_periods=10).sum()
                                  / turnover.rolling(20, min_periods=10).sum())
    if m.get("rates") is not None:                   # treasury-bill yield to maturity (annual)
        r = m["rates"]
        t["ytm"] = r.reindex(pd.date_range(min(r.index[0], idx.index[0]), idx.index[-1])).ffill(limit=10).reindex(idx.index)
        t["ytm_chg20"] = t["ytm"] - t["ytm"].shift(20)
    danger = pd.DataFrame({"downtrend": pct(-t["trend"]), "falling": pct(-t["mom20"]),
                           "overheat": pct(t["stretch"]), "volatility": pct(t["vol20"]),
                           "outflow": pct(-t["flow20"])})
    t["thermometer"] = danger.mean(axis=1)
    for k in danger:
        t[f"d_{k}"] = danger[k]
    greed = pd.DataFrame({"trend": pct(t["trend"]), "momentum": pct(t["mom20"]),
                          "calm": pct(-t["vol20"]), "inflow": pct(t["flow20"])})
    t["fear_greed"] = greed.mean(axis=1)
    t["jdate"] = [f"{y:04d}/{mo:02d}/{d:02d}" for y, mo, d in (g2j(x.year, x.month, x.day) for x in t.index)]
    if m.get("usd") is not None:
        u = m["usd"]
        t["usd"] = u.reindex(pd.date_range(min(u.index[0], idx.index[0]), idx.index[-1])).ffill().reindex(idx.index)
    return t


# ----------------------------------------------------------------------------- candidate members
# Extra conditions to RETURN to the market. parliament.ipynb tests them every run; one is used only if
# it improved the rule in every test period (its name is then saved in reports/lords_params.json).
EXTRA_CONDITIONS = {
    "fi_flow": ("individuals are not moving money into fixed-income funds", "fi_flow20", lambda x: x <= 0),
    "ytm": ("the treasury-bill yield did not rise over 20 days", "ytm_chg20", lambda x: x <= 0),
}


def extra_condition(t: pd.DataFrame, names) -> pd.Series:
    cond = pd.Series(True, index=t.index)
    for n in names or []:
        _, col, rule = EXTRA_CONDITIONS[n]
        if col in t:
            cond &= rule(t[col]).where(t[col].notna(), True)
    return cond


# ----------------------------------------------------------------------------- the rule
def hysteresis(leave: pd.Series, back: pd.Series) -> pd.Series:
    """1 = in the market, 0 = out. Leave when `leave` is true; once out, return only when `back` is true."""
    state, s = [], 1.0
    for lv, bk in zip(leave.fillna(False).values, back.fillna(False).values):
        if s == 1.0 and lv:
            s = 0.0
        elif s == 0.0 and bk:
            s = 1.0
        state.append(s)
    return pd.Series(state, index=leave.index)


def votes(t: pd.DataFrame, ma_days: int = DEFAULT_MA, use_thermometer: bool = True,
          use_flow: bool = True, extra_back: pd.Series | None = None,
          fast_back: int | None = None) -> pd.DataFrame:
    """Daily votes of each member and the resulting exposure (1 = in, 0 = out).
    extra_back: an optional extra condition that must also be true to return (for testing candidates).
    fast_back:  after a thermometer exit, also return when the index is back above its `fast_back`-day
                average and the thermometer is below red (in an inflationary rally the market may
                never cool down to 50, and waiting for it meant buying back much higher)."""
    idx = t["tedpix"]
    ma = idx.rolling(ma_days, min_periods=ma_days // 2).mean()
    above = idx > ma
    buying = t["flow20"] > 0
    v = pd.DataFrame(index=t.index)
    v["trend_ok"] = above
    v["flow_ok"] = buying
    v["thermo_ok"] = t["thermometer"] < THERMO_EXIT
    back = above & buying if use_flow else above
    if extra_back is not None:
        back = back & extra_back.reindex(t.index).fillna(True).astype(bool)
    trend_state = hysteresis(~above, back)
    thermo_back = t["thermometer"] <= THERMO_REENTER
    if fast_back:
        short = idx.rolling(fast_back, min_periods=fast_back // 2).mean()
        thermo_back = thermo_back | ((idx > short) & (t["thermometer"] < THERMO_EXIT))
    thermo_state = hysteresis(t["thermometer"] >= THERMO_EXIT, thermo_back)
    v["exposure"] = trend_state.where(thermo_state > 0, 0.0) if use_thermometer else trend_state
    return v


def simulate(t: pd.DataFrame, exposure: pd.Series, start=None, end=None, cost: float = COST,
             risky: pd.Series | None = None) -> pd.DataFrame:
    """Daily NAV when `exposure` (decided at a close) is applied from the close of the NEXT open day;
    the rest of the money is in dollars. `risky` = value of the stock sleeve (default: the index)."""
    risky = t["tedpix"] if risky is None else risky.reindex(t.index).ffill()
    e = exposure.reindex(t.index).ffill().shift(2).bfill()
    r_s = risky.pct_change().fillna(0)
    r_u = t["usd"].pct_change().fillna(0) if "usd" in t else pd.Series(0.0, index=t.index)
    sl = slice(start, end)
    e, r_s, r_u = e[sl], r_s[sl], r_u[sl]
    nav = (1 + e * r_s + (1 - e) * r_u - cost * e.diff().abs().fillna(0)).cumprod()
    out = pd.DataFrame({"nav": nav, "exposure": e})
    if "usd" in t:
        out["usd"] = t["usd"][sl] / t["usd"][sl].iloc[0]
    return out


def stats(sim: pd.DataFrame) -> dict:
    nav = sim["nav"]
    years = max((nav.index[-1] - nav.index[0]).days / 365.25, 1e-9)
    s = {"rial_per_year": nav.iloc[-1] ** (1 / years) - 1,
         "max_drawdown": (nav / nav.cummax() - 1).min(),
         "time_in_market": sim["exposure"].mean()}
    if "usd" in sim:
        s["usd_per_year"] = (nav.iloc[-1] / sim["usd"].iloc[-1]) ** (1 / years) - 1
    return s


def score(s: dict) -> float:
    """What the walk-forward selection maximises: dollar growth, minus a penalty for deep rial drawdowns."""
    return s.get("usd_per_year", s["rial_per_year"]) + 0.25 * s["max_drawdown"]


def walk_forward_ma(t: pd.DataFrame, first_year: int, train_start, grid=MA_GRID, **kw) -> dict:
    """For each calendar year, the moving-average length with the best score on all data BEFORE that year."""
    exps = {n: votes(t, n, **kw)["exposure"] for n in grid}
    chosen = {}
    for y in range(first_year, t.index[-1].year + 2):
        cut = pd.Timestamp(f"{y}-01-01") - pd.Timedelta(days=1)
        sc = {n: score(stats(simulate(t, e, train_start, cut))) for n, e in exps.items()}
        chosen[y] = max(sc, key=sc.get)
    return chosen


def exposure_walk_forward(t: pd.DataFrame, chosen: dict, **kw) -> pd.Series:
    """Exposure series that uses, in every year, only the moving-average length chosen before that year."""
    parts = []
    for y, n in chosen.items():
        e = votes(t, n, **kw)["exposure"]
        parts.append(e[(e.index.year == y)])
    return pd.concat(parts).sort_index()
