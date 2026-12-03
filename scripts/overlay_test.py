"""Shortlist test 1 (docs/29, section "Overlay"): a leverage overlay on a volatility-managed SPY sleeve.

The rule is fixed here before any run, with no fitted scaling constant. Every value is known on the day it is used:

  sigma_t   SPY's realized volatility over the last 21 sessions, annualized
  target_t  the median of all 21-day volatilities from the first day up to t-1 (expanding; nothing from the future)
  raw_t     target_t / sigma_t, capped at CAP (1.5x, then 2.0x: two trials)
  trend gate: above 1.0x only while SPY closes above its 200-day average; under it, at most 1.0x
  conditional: exposure comes DOWN on the next session whenever raw_t is lower than what is held; it goes UP only at
            a month end (de-lever fast, re-lever slowly)
  timing:   decided on the close of day t, traded on the close of t+1, so the first return is t+2's
  costs:    switching cost of 12 bps per unit of exposure traded (twice the desk's 5 + 1 bps)
  cash:     the unlevered part earns the 3-month T-bill; the borrowed part pays the T-bill + 1.5% a year
            (stress line: + 3%)

Pass (all four, pre-registered from the research report):
  1. Sharpe beats SPY's by at least 0.05 in the first half of the sample
  2. ... and in the second half
  3. the 2.0x-cap version's worst drawdown is 60% or less (for the 1.5x version, its own)
  4. 2009 to the latest bar: CAGR not worse than SPY's by more than 2% a year

  cd ~/abg-next && .venv/bin/python scripts/overlay_test.py fingerprint
  cd ~/abg-next && .venv/bin/python scripts/overlay_test.py run          # refuses the live data directory

Writes ~/overlay_test.json. Research, not advice: nothing here changes the desk or a rule.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "29-edge-search.md"
OUT = Path.home() / "overlay_test.json"
SPEC = {"vol_window": 21, "trend_days": 200, "caps": [1.5, 2.0], "lag": 2, "switch_bps": 12.0,
        "spread_pa": 0.015, "spread_stress_pa": 0.03, "start": "1993-02-01",
        "pass": {"sharpe_gain": 0.05, "max_dd": 0.60, "cagr_gap_2009": 0.02}}
# v2 (registered after v1 failed, informed by it, counted as new trials; docs/29 "Overlay v2"): conditional, so
# exposure sits at 1.0x in normal markets instead of under it; it de-levers only when volatility is high, levers
# only when volatility is low AND the trend is up, and re-levers weekly instead of monthly. Soft caps 2x and 3x.
SPEC_V2 = {"version": 2, "vol_window": 21, "trend_days": 200, "caps": [2.0, 3.0], "lag": 2, "switch_bps": 12.0,
           "spread_pa": 0.015, "spread_stress_pa": 0.03, "start": "1993-02-01", "hi_pct": 0.75, "lo_pct": 0.25,
           "relever": "weekly", "pass": {"sharpe_gain": 0.05, "max_dd": 0.60, "cagr_gap_2009": 0.02}}
SPECS = {"v1": SPEC, "v2": SPEC_V2}
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3"


def fingerprint(version: str = "v1") -> str:
    return hashlib.sha256(json.dumps(SPECS[version], sort_keys=True).encode()).hexdigest()[:16]


def registered(doc: Path | None = None, version: str = "v1") -> str | None:
    doc = doc or DOC
    if not doc.exists():
        return None
    label = "Overlay fingerprint" if version == "v1" else f"Overlay {version} fingerprint"
    m = re.search(label + r": `([0-9a-f]{16})`", doc.read_text(encoding="utf-8"))
    return m.group(1) if m else None


# ------------------------------------------------------------------ the rule (pure)
def weights(close: pd.Series, cap: float, vol_window: int = 21, trend_days: int = 200) -> pd.Series:
    """The exposure decided on each close (before the trading lag)."""
    r = close.pct_change()
    sigma = r.rolling(vol_window).std() * math.sqrt(252)
    target = sigma.expanding(min_periods=252).median().shift(1)
    raw = (target / sigma).clip(upper=cap)
    above = close > close.rolling(trend_days).mean()
    raw = raw.where(above, raw.clip(upper=1.0))
    me = pd.Series(close.index.to_period("M"), index=close.index)
    month_end = (me != me.shift(-1)).to_numpy()
    out, held = np.full(len(close), np.nan), np.nan
    vals = raw.to_numpy()
    for i, v in enumerate(vals):
        if v != v:
            out[i] = held
            continue
        if held != held:
            held = v if month_end[i] else held
        elif v < held or month_end[i]:
            held = v                      # down at once; up only at a month end
        out[i] = held
    return pd.Series(out, index=close.index).fillna(0.0)


def weights_v2(close: pd.Series, cap: float, vol_window: int = 21, trend_days: int = 200, hi_pct: float = 0.75,
               lo_pct: float = 0.25) -> pd.Series:
    """Conditional volatility targeting. All thresholds are expanding percentiles of past 21-day volatility (to t-1).
    High volatility: down to median/sigma (never above 1x). Low volatility and an uptrend: up to median/sigma (at most
    `cap`). Otherwise 1.0x. Under the 200-day average never above 1.0x. Cuts apply the next session; increases only
    on the week's last session."""
    r = close.pct_change()
    sigma = r.rolling(vol_window).std() * math.sqrt(252)
    past = sigma.shift(1).expanding(min_periods=252)
    med, hi, lo = past.median(), past.quantile(hi_pct), past.quantile(lo_pct)
    up = close > close.rolling(trend_days).mean()
    ratio = med / sigma
    raw = pd.Series(1.0, index=close.index)
    raw = raw.where(~(sigma >= hi), ratio.clip(upper=1.0))
    raw = raw.where(~((sigma <= lo) & up), ratio.clip(lower=1.0, upper=cap))
    raw = raw.where(up, raw.clip(upper=1.0))
    raw[med.isna() | sigma.isna()] = np.nan
    wk = pd.Series(close.index.to_period("W-FRI"), index=close.index)
    week_end = (wk != wk.shift(-1)).to_numpy()
    out, held = np.full(len(close), np.nan), np.nan
    for i, v in enumerate(raw.to_numpy()):
        if v != v:
            out[i] = held
            continue
        if held != held:
            held = v if week_end[i] else held
        elif v < held or week_end[i]:
            held = v
        out[i] = held
    return pd.Series(out, index=close.index).fillna(0.0)


def sleeve_returns(close: pd.Series, w_decided: pd.Series, tbill_pa: pd.Series, lag: int, switch_bps: float,
                   spread_pa: float) -> pd.Series:
    r = close.pct_change().fillna(0.0)
    w = w_decided.shift(lag).fillna(0.0)
    rf = (tbill_pa.reindex(close.index).ffill().fillna(0.0)) / 252
    turn = w.diff().abs().fillna(w.abs())
    return w * r + (1 - w).clip(lower=0) * rf - (w - 1).clip(lower=0) * (rf + spread_pa / 252) - turn * switch_bps / 1e4


def stats(ret: pd.Series, rf_daily: pd.Series) -> dict:
    ret = ret.dropna()
    if len(ret) < 60:
        return {"n_days": len(ret)}
    eq = (1 + ret).cumprod()
    yrs = len(ret) / 252
    ex = ret - rf_daily.reindex(ret.index).fillna(0.0)
    sh = float(ex.mean() / ex.std() * math.sqrt(252)) if ex.std() > 0 else None
    dd = float((eq / eq.cummax() - 1).min())
    return {"from": str(ret.index[0].date()), "to": str(ret.index[-1].date()), "cagr": round(float(eq.iloc[-1] ** (1 / yrs) - 1), 4),
            "vol": round(float(ret.std() * math.sqrt(252)), 4), "sharpe": None if sh is None else round(sh, 3),
            "max_dd": round(dd, 4), "growth_of_1": round(float(eq.iloc[-1]), 2)}


def judge(spy: pd.Series, sleeve: pd.Series, rf_daily: pd.Series, spec: dict | None = None) -> dict:
    p = (spec or SPEC)["pass"]
    idx = sleeve.dropna().index
    mid = idx[len(idx) // 2]
    halves = [(idx[0], mid), (mid, idx[-1] + pd.Timedelta(days=1))]
    out = {"halves": []}
    ok_halves = []
    for a, z in halves:
        s, b = stats(sleeve[(sleeve.index >= a) & (sleeve.index < z)], rf_daily), stats(spy[(spy.index >= a) & (spy.index < z)], rf_daily)
        gain = None if s.get("sharpe") is None or b.get("sharpe") is None else round(s["sharpe"] - b["sharpe"], 3)
        ok_halves.append(gain is not None and gain >= p["sharpe_gain"])
        out["halves"].append({"sleeve": s, "spy": b, "sharpe_gain": gain})
    full = stats(sleeve, rf_daily)
    s09, b09 = stats(sleeve[sleeve.index >= "2009-01-01"], rf_daily), stats(spy[spy.index >= "2009-01-01"], rf_daily)
    gap = round(s09["cagr"] - b09["cagr"], 4) if "cagr" in s09 and "cagr" in b09 else None
    checks = {"sharpe_first_half": ok_halves[0], "sharpe_second_half": ok_halves[1],
              "max_dd": abs(full["max_dd"]) <= p["max_dd"], "cagr_since_2009": gap is not None and gap >= -p["cagr_gap_2009"]}
    out.update({"full": full, "since_2009": {"sleeve": s09, "spy": b09, "cagr_gap": gap}, "checks": checks,
                "passed": sum(checks.values()), "of": len(checks), "verdict": "passes" if all(checks.values()) else "fails"})
    return out


def study(close: pd.Series, tbill_pa: pd.Series, version: str = "v1") -> dict:
    sp = SPECS[version]
    wf = (lambda c, cap: weights(c, cap, sp["vol_window"], sp["trend_days"])) if version == "v1" else \
        (lambda c, cap: weights_v2(c, cap, sp["vol_window"], sp["trend_days"], sp["hi_pct"], sp["lo_pct"]))
    close = close[close.index >= pd.Timestamp(sp["start"]) - pd.DateOffset(years=2)].dropna()
    # both are scored from the first day the sleeve can hold anything (its volatility median needs a year of data)
    w0 = wf(close, sp["caps"][0]).shift(sp["lag"])
    live = w0[w0 > 0].index
    start = max(pd.Timestamp(sp["start"]), live[0] if len(live) else close.index[-1])
    rf_daily = tbill_pa.reindex(close.index).ffill().fillna(0.0) / 252
    spy = close.pct_change()
    spy = spy[spy.index >= start]
    out = {"version": version, "spec": sp, "fingerprint": fingerprint(version), "scored_from": str(start.date()),
           "spy": stats(spy, rf_daily), "trials": len(sp["caps"]), "arms": {}}
    for cap in sp["caps"]:
        w = wf(close, cap)
        r = sleeve_returns(close, w, tbill_pa, sp["lag"], sp["switch_bps"], sp["spread_pa"])
        r = r[r.index >= start]
        stress = sleeve_returns(close, w, tbill_pa, sp["lag"], sp["switch_bps"], sp["spread_stress_pa"])
        held = w.shift(sp["lag"])[w.index >= start]
        out["arms"][f"cap_{cap:g}x"] = {**judge(spy, r, rf_daily, sp), "stress_financing": stats(stress[stress.index >= start], rf_daily),
                                        "avg_exposure": round(float(held.mean()), 3),
                                        "time_levered": round(float((held > 1.0).mean()), 3),
                                        "max_exposure": round(float(held.max()), 2),
                                        "turnover_per_year": round(float(held.diff().abs().sum() / (len(held) / 252)), 2)}
    for lev in (1.5, 2.0):                                 # references, not trials: constant leverage, no gate
        w = pd.Series(lev, index=close.index)
        r = sleeve_returns(close, w, tbill_pa, sp["lag"], sp["switch_bps"], sp["spread_pa"])
        out[f"reference_constant_{lev:g}x"] = stats(r[r.index >= start], rf_daily)
    out["found"] = [k for k, v in out["arms"].items() if v["verdict"] == "passes"]
    return out


def tbill(cache: Path) -> pd.Series:
    """FRED's 3-month T-bill (DTB3, percent a year), cached in the data directory. Missing days carry forward."""
    if not cache.exists() or cache.stat().st_size < 1000:
        import httpx
        r = httpx.get(FRED, timeout=30.0, follow_redirects=True)
        r.raise_for_status()
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(r.text)
    df = pd.read_csv(io.StringIO(cache.read_text()))
    df.columns = ["date", "v"]
    s = pd.to_numeric(df["v"], errors="coerce")
    return pd.Series(s.to_numpy() / 100, index=pd.to_datetime(df["date"])).ffill().dropna()


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/overlay_test.py fingerprint [v2] | run [v2]")
    ver = argv[1] if len(argv) > 1 else "v1"
    if ver not in SPECS:
        sys.exit("version must be v1 or v2")
    if argv[0] == "fingerprint":
        print(json.dumps({"version": ver, "fingerprint": fingerprint(ver), "registered": registered(version=ver)}))
        return
    if registered(version=ver) != fingerprint(ver):
        label = "Overlay fingerprint" if ver == "v1" else f"Overlay {ver} fingerprint"
        sys.exit(f"not registered: write '{label}: `{fingerprint(ver)}`' in docs/29 and commit it first")
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    store = BarStore.from_settings(s)
    df = store.frame("SPY")
    close = df["close"].dropna()
    if len(close) < 2000 or close.index[0] > pd.Timestamp(SPEC["start"]):
        print(json.dumps({"note": f"SPY history starts {close.index[0].date() if len(close) else 'not in data'}; "
                                  f"the test window starts there instead of {SPEC['start']}"}))
    rf = tbill(data / "research" / "dtb3.csv")
    res = study(close, rf, ver)
    out_path = OUT if ver == "v1" else OUT.with_name(f"overlay_test_{ver}.json")
    out_path.write_text(json.dumps(res, default=str, indent=1))
    slim = {"spy": res["spy"], "found": res["found"],
            **{k: {"verdict": v["verdict"], "passed": v["passed"], "checks": v["checks"], "full": v["full"],
                   "since_2009": v["since_2009"], "halves_sharpe_gain": [h["sharpe_gain"] for h in v["halves"]],
                   "avg_exposure": v["avg_exposure"], "time_levered": v["time_levered"], "max_exposure": v.get("max_exposure"),
                   "stress_financing_cagr": v["stress_financing"].get("cagr")} for k, v in res["arms"].items()},
            "reference_constant_2x": res["reference_constant_2x"]}
    print(json.dumps(slim, default=str))


if __name__ == "__main__":
    main()
