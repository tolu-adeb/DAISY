"""Edge breakdown of blend_v6 on the clean pool (Toluwani Dec 4 2026 11:20 AM ET: "outline the true benefit of this and
see the edge of the strategy... keep this one"). Reporting only: no trial, nothing selected or reweighted, no rule change.

Reads batch 21's clean series and the parts' stored returns, rebuilds batch 3's month-end blend weights (trailing data
only) and reports, over 2018-03 to 2025-06:
  parts       each part's average weight, share of the blend's excess return (weight at the month start x the part's
              daily excess return, drift ignored: approximate) and share of its risk, its own Sharpe, correlation and
              alpha t against SPY
  vs SPY      the blend's alpha a year, beta and Newey-West alpha t; return and Sharpe beside SPY
  years       calendar-year return of the blend, each part and SPY
  stress      covid crash (2020-02-19 to 2020-03-23) and 2022: return and worst drop, blend, parts and SPY
  holdout     research/books/holdout_v6.json as stored (old pool, read once on Dec 4; never used to select or reweight)

  cd ~/abg-next && .venv/bin/python scripts/v6_edge.py
Writes <data>/research/books/blend_v6_edge.json. Research, not advice.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
import edge_stats as ES  # noqa: E402
from etf_books_batch import period_end  # noqa: E402
import stock_ls_batch6 as S6  # noqa: E402

FILES = {"tlt_month_end": "etf3_book_tlt_month_end.csv", "rebal_flow_ls": "flow5_book_rebal_flow_ls.csv",
         "resid_rev_weekly_x": "clean21_stock6_book_resid_rev_weekly_x.csv", "resid_mom_monthly_x": "clean21_stock6_book_resid_mom_monthly_x.csv"}
STRESS = {"covid_2020": ["2020-02-19", "2020-03-23"], "year_2022": ["2022-01-03", "2022-12-30"], "q4_2018": ["2018-10-01", "2018-12-24"]}
CUT = "2025-07-01"


def weights(books: pd.DataFrame, rf: pd.Series, b: dict) -> pd.DataFrame:
    """Batch 3's blend targets at month ends (same arithmetic as etf_books_batch.blend), held from the next session."""
    ex = books.sub(rf.reindex(books.index).fillna(0.0), axis=0)
    tgt = pd.DataFrame(np.nan, index=books.index, columns=books.columns)
    win = b["vol_window"]
    for i in np.flatnonzero(period_end(books.index, "month")):
        x = ex.iloc[max(0, i - win + 1):i + 1]
        x = x.loc[:, x.notna().sum() >= win * 0.95].dropna()
        x = x.loc[:, x.std() > 0]
        if x.shape[1] < b["min_books"] or len(x) < win * 0.9:
            continue
        v = x.std() * math.sqrt(252)
        w = (1 / v) / (1 / v).sum()
        e = math.sqrt(float(w @ (x.cov() * 252) @ w))
        w = w * b["target_vol"] / e
        w = w * min(1.0, b["gross_cap"] / w.abs().sum())
        tgt.iloc[i] = w.reindex(books.columns).fillna(0.0).to_numpy()
    return tgt.shift(2).ffill()          # decided on the close, traded the next close, earning from the session after


def sharpe(ex: pd.Series) -> float | None:
    ex = ex.dropna()
    return float(ex.mean() / ex.std() * math.sqrt(252)) if len(ex) > 60 and ex.std() > 0 else None


def window(r: pd.Series, a: str, b: str) -> dict:
    x = r[(r.index >= a) & (r.index <= b)].dropna()
    if len(x) < 5:
        return {"note": "not in data"}
    eq = (1 + x).cumprod()
    return {"return": round(float(eq.iloc[-1] - 1), 4), "worst_drop": round(float((eq / eq.cummax().clip(lower=1.0) - 1).min()), 4)}


def main() -> None:
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    EC = pd.read_pickle(data / "research" / "etf3" / "alp_close.pkl")
    spy = EC["SPY"].pct_change(fill_method=None)
    parts = {"SPY": spy}
    for k, f in FILES.items():
        if not (folder / f).exists():
            sys.exit(f"missing {f}: run batch 21 first")
        parts[k] = pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"]
    P = pd.DataFrame(parts)[S6.SPEC["blend_books"]]
    P = P[P.index < CUT]
    P = P[P.notna().all(axis=1).cumsum() > 0]
    rf = tbill(data / "research" / "dtb3.csv").reindex(P.index).ffill().fillna(0.0) / 252
    blend = pd.read_csv(folder / "clean21_stock6_blend_v6.csv", index_col=0, parse_dates=True)["ret"]
    blend = blend[blend.index < CUT].dropna()
    W = weights(P, rf, S6.SPEC["blend"]).reindex(blend.index)
    X = P.reindex(blend.index).sub(rf.reindex(blend.index), axis=0)
    C = (W * X).dropna()
    tot = C.sum(axis=1)
    bex = blend - rf.reindex(blend.index)
    rec = {"book": "blend_v6 (clean pool, batch 21)", "window": [str(blend.index[0].date()), str(blend.index[-1].date())],
           "tier": "kept (watch) by Toluwani's choice, Dec 4 2026; paper only; not a pass",
           "blend": {"sharpe": sharpe(bex), "cagr": float((1 + blend).prod() ** (252 / len(blend)) - 1),
                     "spy_sharpe": sharpe((spy - rf).reindex(blend.index)), "spy_cagr": float((1 + spy.reindex(blend.index).fillna(0)).prod() ** (252 / len(blend)) - 1),
                     "vs_spy": ES.alpha_t_vs_spy(blend, spy, rf), "sharpe_diff_vs_spy": ES.sharpe_diff_t(blend, spy, rf),
                     "attribution_check": {"rebuilt_excess_pa": float(tot.mean() * 252), "actual_excess_pa": float(bex.reindex(tot.index).mean() * 252),
                                           "note": "rebuilt from month-start weights without drift or rebalance costs, so approximate"}},
           "parts": {}, "years": {}, "stress": {}}
    var = float(tot.var())
    for k in P.columns:
        a = ES.alpha_t_vs_spy(P[k], spy, rf) if k != "SPY" else {"alpha_t": None}
        rec["parts"][k] = {"avg_weight": float(W[k].mean()), "share_of_excess_return": float(C[k].sum() / tot.sum()) if tot.sum() else None,
                           "excess_return_pa": float(C[k].mean() * 252), "share_of_risk": float(C[k].cov(tot) / var) if var else None,
                           "own_sharpe": sharpe(X[k]), "corr_spy": float(P[k].corr(spy.reindex(P.index))), "alpha_t_vs_spy": a.get("alpha_t")}
    allr = P.reindex(blend.index).assign(blend_v6=blend)
    yr = (1 + allr).groupby(allr.index.year).prod(min_count=1) - 1
    rec["years"] = {str(y): {k: (None if pd.isna(v) else round(float(v), 4)) for k, v in row.items()} for y, row in yr.iterrows()}
    rec["years_blend_beats_spy"] = int(sum(1 for r in rec["years"].values() if r.get("blend_v6") is not None and r["blend_v6"] > r["SPY"]))
    for name, (a, b) in STRESS.items():
        rec["stress"][name] = {k: window(allr[k], a, b) for k in allr.columns}
    hf = folder / "holdout_v6.json"
    rec["holdout"] = json.loads(hf.read_text()) if hf.exists() else {"note": "not in data"}
    rec["holdout_note"] = "old pool, 2025-07-01 to 2026-11-30, the one exam look (spent): did not hold up"
    (folder / "blend_v6_edge.json").write_text(json.dumps(rec, indent=1, default=str))
    show = {k: {x: (round(v, 3) if isinstance(v, float) else v) for x, v in p.items()} for k, p in rec["parts"].items()}
    print(json.dumps({"window": rec["window"], "blend": {k: rec["blend"][k] for k in ("sharpe", "cagr", "spy_sharpe", "spy_cagr")},
                      "vs_spy": {k: rec["blend"]["vs_spy"].get(k) for k in ("alpha_pa", "beta", "alpha_t")},
                      "attribution_check": rec["blend"]["attribution_check"]}, default=str))
    print("PARTS " + json.dumps(show, default=str))
    print("YEARS " + json.dumps(rec["years"]))
    print("STRESS " + json.dumps(rec["stress"]))
    h = rec["holdout"]
    print("HOLDOUT " + json.dumps(h, default=str)[:1500])


if __name__ == "__main__":
    main()
