"""Before-and-after check for protocol v3.2 (Toluwani yes, Dec 4 2026 10:00 AM ET; docs/30 changes 1 and 3), laptop route.
Report only: no trial, nothing selected.

For the strategies and mixes already tested (the 12 logged books, blend_flow_long, blend_v10, and every saved mix series
of batches 14, 15, 16, 18 and 19 found in <DAISY_RESEARCH_DATA>/books), on each series' own saved window:
  before  t over T-bills >= the ledger bar, and the Monte Carlo gate (median 5-year Sharpe >= 1.0, P(5y loss) <= 5%)
  after   alpha t against SPY (Newey-West) >= the ledger bar, and deflated Sharpe >= 0.95 with the full trial count
Also reported: the Sharpe-difference t against SPY. The ledger bar is the current one (trials 178). Unrounded comparisons.

  python scripts/laptop_rule_check.py
Writes <DAISY_RESEARCH_DATA>/recheck/rule_check.json. Research, not advice.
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
import edge_stats as ES  # noqa: E402
import laptop_data as LD  # noqa: E402

TRIALS = 178
DSR_MIN = 0.95


def mc_gate(r: pd.Series, rf: pd.Series, seed: int = 20261204) -> tuple[float, float]:
    x = r.dropna()
    f = rf.reindex(x.index).fillna(0.0).to_numpy()
    v = x.to_numpy()
    rng = np.random.default_rng(seed)
    ix = (rng.integers(0, len(v) - 21, size=(2000, 60))[:, :, None] + np.arange(21)).reshape(2000, -1)[:, :1260]
    ex = v[ix] - f[ix]
    sh = ex.mean(axis=1) / ex.std(axis=1) * math.sqrt(252)
    return float(np.median(sh)), float((np.cumprod(1 + v[ix], axis=1)[:, -1] < 1).mean())


def main() -> None:
    import laptop_recheck as RC
    from etf_books_batch import SPEC as B3, blend
    syms = sorted(set(RC.B9.SPEC["symbols"] + RC.B10.SPEC["symbols"] + RC.B12.SPEC["symbols"] + ["SPY", "TLT", "IEF", "LQD"]))
    close = LD.closes(syms)
    close = close[close["SPY"].notna()]
    rf = LD.tbill().reindex(close.index).ffill().fillna(0.0) / 252
    books = RC.all_books(close, rf)
    spy = books["SPY"]
    ser = {k: books[k] for k in books.columns if k != "SPY"}
    ser["blend_flow_long"] = blend(books[["SPY", "tlt_month_end", "rebal_flow_ls"]].pipe(lambda d: d[d.notna().all(axis=1).cumsum() > 0]), rf, B3["blend"])["ret"]
    ser["blend_v10"] = blend(books[["vol_managed_spy", "auction_cycle_tlt", "fomc_drift_spy", "fomc_cycle_spy", "vix_term_spy"]], rf, B3["blend"])["ret"]
    folder = LD.DATA / "books"
    for pat in ("batch14_mix_*.csv", "batch15_*.csv", "batch16_mix16_*.csv", "batch18_*.csv", "batch19_*.csv"):
        for f in sorted(folder.glob(pat)):
            ser[f.stem] = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
    ser = {k: v.dropna() for k, v in ser.items() if v.dropna().shape[0] > 500}
    sh = {}
    for k, v in ser.items():
        x = v - rf.reindex(v.index).fillna(0.0)
        sh[k] = float(x.mean() / x.std() * math.sqrt(252)) if x.std() > 0 else 0.0
    sd = float(np.std(list(sh.values())))
    bar = ES.bonferroni_bar(TRIALS)
    rows = {}
    for k, v in ser.items():
        yrs = len(v) / 252
        t_cash = sh[k] * math.sqrt(yrs)
        med, ploss = mc_gate(v, rf)
        a = ES.alpha_t_vs_spy(v, spy, rf)
        d = ES.sharpe_diff_t(v, spy, rf)
        q = ES.deflated_sharpe(v, rf, TRIALS, sd)
        before = bool(t_cash >= bar and med >= 1.0 and ploss <= 0.05)
        after = bool(a.get("alpha_t", -9) >= bar and q.get("dsr", 0) >= DSR_MIN)
        rows[k] = {"from": str(v.index[0].date()), "to": str(v.index[-1].date()), "sharpe": round(sh[k], 3), "t_cash": round(t_cash, 2),
                   "mc_median": round(med, 2), "mc_p_loss": round(ploss, 3), "before_sig_and_gate": before,
                   "alpha_pa": round(a.get("alpha_pa", float("nan")), 4), "beta": round(a.get("beta", float("nan")), 2),
                   "alpha_t": round(a.get("alpha_t", float("nan")), 2), "sharpe_diff_t": round(d.get("sharpe_diff_t", float("nan")), 2),
                   "dsr": round(q.get("dsr", float("nan")), 3), "after_sig_and_gate": after}
    res = {"label": "report only: before/after of protocol v3.2 on existing results", "trials": TRIALS, "ledger_bar": round(bar, 3),
           "dsr_min": DSR_MIN, "trial_sharpe_sd_pa": round(sd, 3), "n_series": len(rows),
           "count_before": sum(r["before_sig_and_gate"] for r in rows.values()), "count_after": sum(r["after_sig_and_gate"] for r in rows.values()),
           "results": rows}
    out = LD.DATA / "recheck"
    out.mkdir(parents=True, exist_ok=True)
    (out / "rule_check.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("trials", "ledger_bar", "dsr_min", "trial_sharpe_sd_pa", "n_series", "count_before", "count_after")}))
    for k, r in sorted(rows.items(), key=lambda kv: -kv[1]["t_cash"]):
        print(json.dumps({"name": k, **r}))


if __name__ == "__main__":
    main()
