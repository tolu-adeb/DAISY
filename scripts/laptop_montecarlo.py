"""Monte Carlo for the kept and close-to-goal strategies (Toluwani, Dec 4 2026), laptop data route.

For each strategy: its daily back-test returns over the search window only (to 2025-06-30; the holdout is not read),
resampled in 21-session blocks (stationary block bootstrap, so streaks and volatility clusters survive), 5,000 paths
of 1 year and 5 years. Reports the odds that a path's realized Sharpe reaches 1.0 and 1.2, its worst drop
(5th/50th/95th percentile) and the growth of $1 (5/25/50/75/95th percentile, by month, for a fan chart).

What it can and cannot say: it shows how much luck alone moves results if the back-test's return pattern holds. It
cannot show decay of the edge after publication, or a regime the back-test never saw; the holdout and the paper record
are the checks for that. Not a test: no trial counted.

Strategies (rebuilt on Yahoo bars with each batch's frozen rule):
  blend_flow_long  kept (batch 5): SPY + tlt_month_end + rebal_flow_ls, batch 3's blend rule
  blend_v10        close to goal (batch 15 corrected rerun, 0.858)
  bond_me_ief_lqd  close to goal (batch 5, 0.828 on Alpaca bars)
  SPY              reference

  python scripts/laptop_montecarlo.py
Writes <DAISY_RESEARCH_DATA>/montecarlo/montecarlo.json. Research, not advice.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import SPEC as B3, blend, calendar_book, month_pos, stats  # noqa: E402
from flow_batch5 import SPEC as B5, flow_weights, held_book  # noqa: E402
import laptop_data as LD  # noqa: E402

CUT = pd.Timestamp("2025-07-01")
PATHS, BLOCK, SEED = 5000, 21, 20261204
HORIZONS = {"1y": 252, "5y": 1260}


def series() -> tuple[dict[str, pd.Series], pd.Series]:
    close = LD.closes(["SPY", "TLT", "IEF", "LQD"])
    close = close[(close.index < CUT) & close["SPY"].notna()]
    rf = LD.tbill().reindex(close.index).ffill().fillna(0.0) / 252
    ret = close.pct_change(fill_method=None)
    _, e_pos = month_pos(close.index)
    tme = calendar_book(ret["TLT"], e_pos < B3["books"]["tlt_month_end"]["last_days"], rf, B3["bps"]["TLT"]).where(ret["TLT"].notna())
    W = flow_weights(close[["SPY", "TLT"]], B5["books"]["rebal_flow_ls"])
    flow = held_book(ret[["SPY", "TLT"]], W, rf, B5["bps"], B5["borrow_pa"])
    bk = pd.DataFrame({"SPY": ret["SPY"], "tlt_month_end": tme, "rebal_flow_ls": flow})
    bk = bk[bk.notna().all(axis=1).cumsum() > 0]
    bfl = blend(bk, rf, B3["blend"])["ret"]
    b = B5["books"]["bond_me_ief_lqd"]
    Wb = pd.DataFrame({c: np.where(e_pos < b["hold_last"], b["assets"][c], 0.0) for c in b["assets"]}, index=close.index)
    bond = held_book(ret[list(b["assets"])], Wb, rf, B5["bps"], B5["borrow_pa"])
    v10 = pd.read_csv(LD.DATA / "books" / "batch15_blend_v10.csv", index_col=0, parse_dates=True)["ret"]
    out = {"blend_flow_long": bfl, "blend_v10": v10, "bond_me_ief_lqd": bond, "SPY": ret["SPY"]}
    return {k: v[v.index < CUT].dropna() for k, v in out.items()}, rf


def simulate(r: pd.Series, rf: pd.Series, rng: np.random.Generator) -> dict:
    x = r.to_numpy()
    f = rf.reindex(r.index).fillna(0.0).to_numpy()
    n = len(x)
    res = {}
    for name, h in HORIZONS.items():
        nb = math.ceil(h / BLOCK)
        starts = rng.integers(0, n - BLOCK, size=(PATHS, nb))
        ix = (starts[:, :, None] + np.arange(BLOCK)).reshape(PATHS, -1)[:, :h]
        pr, pf = x[ix], f[ix]
        ex = pr - pf
        sh = ex.mean(axis=1) / ex.std(axis=1) * math.sqrt(252)
        eq = np.cumprod(1 + pr, axis=1)
        dd = (eq / np.maximum.accumulate(eq, axis=1) - 1).min(axis=1)
        months = np.arange(21, h + 1, 21) - 1
        fan = {str(q): [round(float(v), 3) for v in np.percentile(eq[:, months], q, axis=0)] for q in (5, 25, 50, 75, 95)} if name == "5y" else None
        res[name] = {"p_sharpe_ge_1_0": round(float((sh >= 1.0).mean()), 3), "p_sharpe_ge_1_2": round(float((sh >= 1.2).mean()), 3),
                     "p_loss": round(float((eq[:, -1] < 1).mean()), 3),
                     "sharpe_pct": {str(q): round(float(np.percentile(sh, q)), 2) for q in (5, 50, 95)},
                     "max_dd_pct": {str(q): round(float(np.percentile(dd, q)), 3) for q in (5, 50, 95)},
                     "growth_pct": {str(q): round(float(np.percentile(eq[:, -1], q)), 3) for q in (5, 50, 95)},
                     **({"fan_monthly": fan} if fan else {})}
    return res


def main() -> None:
    ser, rf = series()
    rng = np.random.default_rng(SEED)
    out = {"method": f"stationary block bootstrap, {BLOCK}-session blocks, {PATHS} paths, search window to 2025-06-30",
           "strategies": {}}
    for k, r in ser.items():
        out["strategies"][k] = {"history": stats(r, rf), **simulate(r, rf, rng)}
    f = LD.DATA / "montecarlo"
    f.mkdir(parents=True, exist_ok=True)
    (f / "montecarlo.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, default=str))


if __name__ == "__main__":
    main()
