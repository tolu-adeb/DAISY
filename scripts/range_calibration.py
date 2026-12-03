"""Range calibration: does the station's bull/base/bear range hold the price as often as it claims?

The thesis station draws a range for each stock: the 20th, 50th and 80th percentile of its own overlapping
H-session log returns over the prior 504 sessions (`abg.stocks.station.scenarios`). If the range is honest,
about 60% of outcomes land inside it, about 20% above the bull case and about 20% below the bear case.

This script rebuilds that range at past dates using only data up to each date, then checks where the price
actually was H sessions later. It runs on the S&P single-stock panel in the test data directory and refuses the
live one. Every number is computed here. Research, not advice.

Pass bars, set before the first run (docs/27, R8):
  * inside the range 55% to 65% of the time, at H = 21, on non-overlapping dates, all years;
  * above the bull case 15% to 25%, and below the bear case 15% to 25%;
  * the out-of-sample years (2021 onward) on their own also inside 55% to 65%.
Crisis years (2008, 2020, 2022) are reported beside the result, not scored: wide misses there are expected.

Run on the server, from the test copy, outside the live pass (16:20 to 17:05 ET, and 06:30):
  cd ~/abg-next && .venv/bin/python scripts/range_calibration.py
"""
from __future__ import annotations

import json
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

LOOKBACK = 504                  # the station's lookback, in sessions
HORIZON = 21                    # the station's default hold
CONTEXT_HORIZONS = (5, 63)      # reported for context, not scored (the station clamps holds to 5..63)
LO_P, HI_P = 0.2, 0.8           # bear and bull percentiles
SPLIT_YEAR = 2021               # same out-of-sample split as docs/26
CRISIS = (2008, 2020, 2022)
BARS = {"inside": (0.55, 0.65), "above": (0.15, 0.25), "below": (0.15, 0.25)}
OUT = Path.home() / "range_calibration.json"


def log(*a):
    print("..", *a, file=sys.stderr, flush=True)


def outcomes(close: pd.Series, h: int, lookback: int = LOOKBACK, step: int | None = None) -> pd.DataFrame:
    """For each eligible date t: the 20th/80th percentile of the prior `lookback` overlapping h-session log returns
    (all ending on or before t, exactly as the station builds them) and the realised log return from t to t+h.
    `step` keeps every step-th date so outcomes do not overlap; None keeps every date."""
    c = close.dropna()
    c = c[c > 0]
    if len(c) < lookback + 2 * h + 1:
        return pd.DataFrame(columns=["lo", "hi", "fwd"])
    lc = np.log(c)
    r = lc - lc.shift(h)                                   # h-session return ending at each date
    roll = r.rolling(lookback, min_periods=lookback)
    df = pd.DataFrame({"lo": roll.quantile(LO_P), "hi": roll.quantile(HI_P), "fwd": lc.shift(-h) - lc}).dropna()
    if step:
        df = df.iloc[::step]
    return df


def tally(df: pd.DataFrame) -> dict:
    n = len(df)
    if not n:
        return {"n": 0, "inside": None, "above": None, "below": None}
    above = float((df["fwd"] > df["hi"]).mean())
    below = float((df["fwd"] < df["lo"]).mean())
    return {"n": int(n), "inside": round(1 - above - below, 4), "above": round(above, 4), "below": round(below, 4)}


def verdict(all_: dict, oos: dict) -> dict:
    checks = {
        "inside_all": all_["inside"] is not None and BARS["inside"][0] <= all_["inside"] <= BARS["inside"][1],
        "above_all": all_["above"] is not None and BARS["above"][0] <= all_["above"] <= BARS["above"][1],
        "below_all": all_["below"] is not None and BARS["below"][0] <= all_["below"] <= BARS["below"][1],
        "inside_oos": oos["inside"] is not None and BARS["inside"][0] <= oos["inside"] <= BARS["inside"][1],
    }
    return {"checks": checks, "passed": sum(checks.values()), "of": len(checks), "pass": all(checks.values())}


def study(frames: dict[str, pd.Series], h: int, step: int | None) -> dict:
    parts = []
    for sym, close in frames.items():
        df = outcomes(close, h, step=step)
        if len(df):
            parts.append(df.assign(sym=sym))
    if not parts:
        return {"names": 0, "all": tally(pd.DataFrame(columns=["lo", "hi", "fwd"]))}
    d = pd.concat(parts)
    yr = d.index.year
    res = {"names": len(parts), "first": str(d.index.min().date()), "last": str(d.index.max().date()),
           "all": tally(d), "in_sample": tally(d[yr < SPLIT_YEAR]), "out_of_sample": tally(d[yr >= SPLIT_YEAR]),
           "crisis": {str(y): tally(d[yr == y]) for y in CRISIS},
           "years": {str(y): tally(d[yr == y]) for y in sorted(set(yr))},
           "width_median": round(float((np.exp(d["hi"]) - np.exp(d["lo"])).median()), 4)}
    res["verdict"] = verdict(res["all"], res["out_of_sample"])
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
    frames: dict[str, pd.Series] = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for sym in u.stocks:                              # one name at a time keeps memory small
            f = store.frame(Universe.stored(sym))
            if len(f):
                frames[sym] = f["close"].astype("float32")
    log("names", len(frames), f"{time.time() - t0:.0f}s")
    R = {"what": "station range calibration (bull 80th / bear 20th percentile of prior 504-session moves)",
         "bars": BARS, "split_year": SPLIT_YEAR, "lookback": LOOKBACK, "panel_names": len(frames),
         "caveat": "today's index members only, so survivorship flatters early years (see docs/26)"}
    R["primary"] = {"h": HORIZON, "step": HORIZON, **study(frames, HORIZON, HORIZON)}
    R["primary_every_day"] = {"h": HORIZON, "step": 1, **{k: v for k, v in study(frames, HORIZON, None).items()
                                                          if k in ("names", "all", "out_of_sample")}}
    R["context"] = {str(h): {k: v for k, v in study(frames, h, h).items() if k in ("all", "out_of_sample", "crisis")}
                    for h in CONTEXT_HORIZONS}
    R["seconds"] = round(time.time() - t0, 1)
    OUT.write_text(json.dumps(R, default=str, indent=1))
    j = lambda x: json.dumps(x, default=str, separators=(",", ":"))  # noqa: E731
    p = R["primary"]
    print("== panel", j({"names": R["panel_names"], "first": p.get("first"), "last": p.get("last"),
                         "seconds": R["seconds"]}))
    print("== h=21 non-overlapping", j({k: p[k] for k in ("all", "in_sample", "out_of_sample") if k in p}))
    print("== crisis years", j(p.get("crisis")))
    print("== verdict", j(p.get("verdict")), "median width", p.get("width_median"))
    print("== h=21 every day", j(R["primary_every_day"].get("all")))
    for h, v in R["context"].items():
        print(f"== context h={h}", j(v.get("all")), "oos", j(v.get("out_of_sample")))
    print("== full result in", OUT)


if __name__ == "__main__":
    main()
