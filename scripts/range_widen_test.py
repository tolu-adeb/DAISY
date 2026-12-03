"""Before-and-after test: widen the station's bull/bear range when the market is stressed (docs/27 R8b).

Background: the range (20th/80th percentile of the stock's own 21-session moves over the prior 504 sessions) passed
its calibration test overall but ran too narrow in crisis years (2008: 39.8% inside, 37.8% below the bear case),
because two calm years make a narrow range just as volatility jumps.

The one variant tested (fixed before the run; no other variants are tried):
  * stressed = SPY's 21-day realised volatility is above the 80th percentile of its own prior 252 days
    (DAISY's own volatility flag: stress.vol_pct 0.80, regime vol_lookback 252), known on the day itself;
  * when stressed, the bull and bear distances from the median are multiplied by
    k = clip(stock's 21-day volatility / its 504-day volatility, 1, 3); otherwise the range is unchanged.

Pass bars (fixed before the run). The wider range is adopted only if all four hold, and Toluwani says yes:
  1. stressed dates: inside rises by at least 5 points, and below-bear falls to 25% or less;
  2. stressed dates: inside stays at 70% or less (not so wide it says nothing);
  3. all dates: the wider range still passes the original four calibration bars;
  4. stressed dates from 2021 on (out of sample): inside rises by at least 3 points.

Run on the test copy, outside the live pass (16:20 to 17:05 ET, and 06:30):
  cd ~/abg-next && .venv/bin/python scripts/range_widen_test.py
Every number is computed here. Research, not advice.
"""
from __future__ import annotations

import json
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from range_calibration import BARS, CRISIS, HI_P, HORIZON, LO_P, LOOKBACK, SPLIT_YEAR, log, tally, verdict  # noqa: E402

VOL_SHORT, VOL_PCT, VOL_LOOK, K_MAX = 21, 0.80, 252, 3.0
OUT = Path.home() / "range_widen_test.json"


def stress_flag(spy_close: pd.Series) -> pd.Series:
    """True where SPY's 21-day realised vol is above the 80th percentile of its prior 252 days."""
    lr = np.log(spy_close.dropna()).diff()
    vol = lr.rolling(VOL_SHORT).std()
    thr = vol.shift(1).rolling(VOL_LOOK, min_periods=VOL_LOOK).quantile(VOL_PCT)
    return (vol > thr) & thr.notna()


def frame(close: pd.Series, stress: pd.Series, h: int = HORIZON, step: int | None = HORIZON) -> pd.DataFrame:
    c = close.dropna()
    c = c[c > 0]
    if len(c) < LOOKBACK + 2 * h + 1:
        return pd.DataFrame()
    lc = np.log(c)
    r = lc - lc.shift(h)
    roll = r.rolling(LOOKBACK, min_periods=LOOKBACK)
    d1 = lc.diff()
    k = (d1.rolling(VOL_SHORT).std() / d1.rolling(LOOKBACK).std()).clip(lower=1.0, upper=K_MAX)
    df = pd.DataFrame({"lo": roll.quantile(LO_P), "mid": roll.quantile(0.5), "hi": roll.quantile(HI_P),
                       "k": k, "fwd": lc.shift(-h) - lc}).dropna()
    df["stress"] = stress.reindex(df.index).fillna(False).astype(bool)
    kk = np.where(df["stress"], df["k"], 1.0)
    df["lo_w"] = df["mid"] + (df["lo"] - df["mid"]) * kk
    df["hi_w"] = df["mid"] + (df["hi"] - df["mid"]) * kk
    return df.iloc[::step] if step else df


def both(d: pd.DataFrame) -> dict:
    return {"before": tally(d[["lo", "hi", "fwd"]]),
            "after": tally(d[["lo_w", "hi_w", "fwd"]].rename(columns={"lo_w": "lo", "hi_w": "hi"}))}


def judge(res: dict) -> dict:
    s, so, a = res["stressed"], res["stressed_oos"], res["all"]
    ok = lambda x: x is not None  # noqa: E731
    c1 = ok(s["after"]["inside"]) and s["after"]["inside"] >= s["before"]["inside"] + 0.05 and s["after"]["below"] <= 0.25
    c2 = ok(s["after"]["inside"]) and s["after"]["inside"] <= 0.70
    c3 = verdict(a["after"], res["oos"]["after"])["pass"]
    c4 = ok(so["after"]["inside"]) and so["after"]["inside"] >= so["before"]["inside"] + 0.03
    checks = {"stressed_better": bool(c1), "stressed_not_too_wide": bool(c2), "all_still_calibrated": bool(c3),
              "stressed_oos_better": bool(c4)}
    return {"checks": checks, "passed": sum(checks.values()), "of": 4, "pass": all(checks.values())}


def study(frames: dict, stress: pd.Series) -> dict:
    parts = [frame(c, stress).assign(sym=s) for s, c in frames.items()]
    d = pd.concat([p for p in parts if len(p)])
    yr = d.index.year
    st = d["stress"]
    res = {"names": int(d["sym"].nunique()), "cases": int(len(d)), "stressed_share": round(float(st.mean()), 4),
           "k_median_when_stressed": round(float(d.loc[st, "k"].median()), 3) if st.any() else None,
           "all": both(d), "oos": both(d[yr >= SPLIT_YEAR]), "stressed": both(d[st]), "calm": both(d[~st]),
           "stressed_oos": both(d[st & (yr >= SPLIT_YEAR)]),
           "crisis_years": {str(y): both(d[yr == y]) for y in CRISIS}}
    res["verdict"] = judge(res)
    return res


def main() -> None:
    from abg.config import Settings
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe

    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    t0 = time.time()
    store = BarStore.from_settings(s)
    u = Universe.load(store)
    spy = store.frame("SPY")["close"]
    if len(spy) < 600:
        sys.exit("SPY history not in data")
    stress = stress_flag(spy)
    frames = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for sym in u.stocks:
            f = store.frame(Universe.stored(sym))
            if len(f):
                frames[sym] = f["close"].astype("float64")
    log("names", len(frames), f"{time.time() - t0:.0f}s")
    R = {"what": "widen the range when SPY is stressed (one variant, bars fixed before the run)", "bars": BARS,
         "variant": {"stress": f"SPY 21-day vol above the {VOL_PCT:.0%} percentile of its prior {VOL_LOOK} days",
                     "k": f"clip(stock 21-day vol / {LOOKBACK}-day vol, 1, {K_MAX})"},
         "spy_first": str(spy.index[0].date()), **study(frames, stress)}
    R["seconds"] = round(time.time() - t0, 1)
    OUT.write_text(json.dumps(R, default=str, indent=1))
    j = lambda x: json.dumps(x, default=str, separators=(",", ":"))  # noqa: E731
    print("== panel", j({k: R[k] for k in ("names", "cases", "stressed_share", "k_median_when_stressed", "spy_first", "seconds")}))
    for k in ("all", "oos", "stressed", "stressed_oos", "calm"):
        print(f"== {k}", j(R[k]))
    print("== crisis years", j(R["crisis_years"]))
    print("== verdict", j(R["verdict"]))
    print("== full result in", OUT)


if __name__ == "__main__":
    main()
