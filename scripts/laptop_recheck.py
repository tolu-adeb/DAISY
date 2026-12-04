"""Re-check of the strategies already found under the new protocol (Toluwani, Dec 4 2026 9:10-9:11 AM ET), laptop route.
REPORT ONLY, NOT A CLEAN EXAM: these ideas were chosen after seeing 2024-2025, and several parts (SPY, tlt_month_end,
rebal_flow_ls) spent the old holdout. Nothing becomes a pass, a keeper or a close-to-goal member from this file, and
its 2024-now numbers must never be used to pick, drop or reweight anything.

Protocol as for new strategies (docs/29, "Protocol for new strategies, revised"):
  search window  all history to 2023-12-31; 2020-2023 sessions count double in the search Sharpe; 2020-23 Sharpe alone too
  Monte Carlo    block bootstrap of the search-window returns (21-session blocks, 5-year paths): median Sharpe, P(loss)
                 gate: median 5y Sharpe >= 1.0 and P(5y loss) <= 5%
  2024-now read  Sharpe, worst drop, return/yr vs SPY over the same days; reference mark Sharpe >= 0.65, drop >= -15%

What it checks: 12 ETF books (SPY, tlt_month_end, rebal_flow_ls, bond_me_ief_lqd, vol_managed_spy, auction_cycle_tlt,
fomc_drift_spy, fomc_cycle_spy, vix_term_spy, turn_of_year_iwm, vix_carry_short, dual_mom_spy_ief), each alone, and EVERY
combination of 2, 3 and 4 of them (781 mixes), each at two risk levels (10% vol, gross to 2x; 15% vol, gross to 3x;
1.5%/yr on gross above 1x; inverse-vol weights at month ends, flat-book fix in). Every mix tried is counted (1,562).
The full Monte Carlo and the 2024-now read are shown for the singles, the kept/close blends, and the 25 mixes with the
best search-window weighted Sharpe (ranked on data to 2023 only). Every other mix is in the CSV with its search numbers.
blend_v6's stock books need server data and are not here.

  python scripts/laptop_recheck.py
Writes <DAISY_RESEARCH_DATA>/recheck/recheck.json and recheck_mixes.csv. Research, not advice.
"""
from __future__ import annotations

import itertools
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import SPEC as B3, blend  # noqa: E402
import laptop_batch9 as B9  # noqa: E402
import laptop_batch10 as B10  # noqa: E402
import laptop_batch12 as B12  # noqa: E402
import laptop_batch14 as B14  # noqa: E402
import laptop_data as LD  # noqa: E402

SEARCH_END, EXAM_FROM, RECENT_FROM = pd.Timestamp("2023-12-31"), pd.Timestamp("2024-01-01"), pd.Timestamp("2020-01-01")
BOOKS = ["SPY", "tlt_month_end", "rebal_flow_ls", "bond_me_ief_lqd", "vol_managed_spy", "auction_cycle_tlt", "fomc_drift_spy",
         "fomc_cycle_spy", "vix_term_spy", "turn_of_year_iwm", "vix_carry_short", "dual_mom_spy_ief"]
SPENT = {"SPY", "tlt_month_end", "rebal_flow_ls"}
LEVELS = {"v10": (0.10, 2.0), "v15": (0.15, 3.0)}
PATHS, BLOCK, YEARS5, SEED, TOP = 5000, 21, 1260, 20261204, 25
LABEL = "report only, not a clean exam (ideas chosen after seeing 2024-25; some parts spent the old holdout)"


def all_books(close: pd.DataFrame, rf: pd.Series) -> pd.DataFrame:
    b9, _ = B9.build(close[B9.SPEC["symbols"]], rf, B9.auctions(refresh=True), B9.fomc(refresh=True), B9.SPEC)
    b10, _ = B10.build(close[B10.SPEC["symbols"]], rf, B9.fomc(), B10.SPEC)
    b12, _ = B12.build(close[B12.SPEC["symbols"]], rf, B12.SPEC)
    base = B14.rebuild(close, rf)
    out = pd.DataFrame({**base, **{k: b9[k] for k in ("vol_managed_spy", "auction_cycle_tlt", "fomc_drift_spy")},
                        **{k: b10[k] for k in ("fomc_cycle_spy", "vix_term_spy", "turn_of_year_iwm")},
                        **{k: b12[k] for k in ("vix_carry_short", "dual_mom_spy_ief")}})
    return out[BOOKS]


def wsharpe(ex: pd.Series) -> float | None:
    if len(ex) < 252 or ex.std() == 0:
        return None
    w = np.where(ex.index >= RECENT_FROM, 2.0, 1.0)
    m = np.average(ex, weights=w)
    sd = math.sqrt(np.average((ex - m) ** 2, weights=w))
    return round(float(m / sd * math.sqrt(252)), 3) if sd > 0 else None


def basic(r: pd.Series, rf: pd.Series) -> dict:
    r = r.dropna()
    if len(r) < 126:
        return {"days": int(len(r)), "note": "not in data"}
    ex = r - rf.reindex(r.index).fillna(0.0)
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    sh = float(ex.mean() / ex.std() * math.sqrt(252)) if ex.std() > 0 else 0.0
    return {"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "years": round(yrs, 1), "sharpe": round(sh, 3),
            "t": round(sh * math.sqrt(yrs), 2), "cagr": round(float(eq.iloc[-1] ** (1 / yrs) - 1), 4),
            "max_dd": round(float((eq / eq.cummax().clip(lower=1.0) - 1).min()), 4)}


def search(r: pd.Series, rf: pd.Series, spy: pd.Series) -> dict:
    r = r[r.index <= SEARCH_END].dropna()
    st = basic(r, rf)
    if "note" in st:
        return st
    ex = r - rf.reindex(r.index).fillna(0.0)
    h = len(ex) // 2
    halves = [round(float(x.mean() / x.std() * math.sqrt(252)), 3) if x.std() > 0 else 0.0 for x in (ex.iloc[:h], ex.iloc[h:])]
    rec = ex[ex.index >= RECENT_FROM]
    return {**st, "weighted_sharpe": wsharpe(ex), "halves": halves,
            "sharpe_2020_23": round(float(rec.mean() / rec.std() * math.sqrt(252)), 3) if len(rec) > 252 and rec.std() > 0 else None,
            "spy_cagr": basic(spy.reindex(r.index), rf).get("cagr")}


def montecarlo(r: pd.Series, rf: pd.Series, rng: np.random.Generator) -> dict:
    r = r[r.index <= SEARCH_END].dropna()
    x, f = r.to_numpy(), rf.reindex(r.index).fillna(0.0).to_numpy()
    if len(x) < 3 * BLOCK:
        return {"note": "not in data"}
    nb = math.ceil(YEARS5 / BLOCK)
    ix = (rng.integers(0, len(x) - BLOCK, size=(PATHS, nb))[:, :, None] + np.arange(BLOCK)).reshape(PATHS, -1)[:, :YEARS5]
    pr, ex = x[ix], x[ix] - f[ix]
    sh = ex.mean(axis=1) / ex.std(axis=1) * math.sqrt(252)
    eq = np.cumprod(1 + pr, axis=1)
    dd = (eq / np.maximum.accumulate(np.maximum(eq, 1.0), axis=1) - 1).min(axis=1)
    med, ploss = float(np.median(sh)), float((eq[:, -1] < 1).mean())
    return {"median_sharpe_5y": round(med, 2), "p_sharpe_ge_1_2": round(float((sh >= 1.2).mean()), 3), "p_loss_5y": round(ploss, 3),
            "dd_5y_p5": round(float(np.percentile(dd, 5)), 3), "growth_5y_p50": round(float(np.median(eq[:, -1])), 3),
            "gate": bool(med >= 1.0 and ploss <= 0.05)}


def exam_read(r: pd.Series, rf: pd.Series, spy: pd.Series) -> dict:
    r = r[r.index >= EXAM_FROM].dropna()
    st = basic(r, rf)
    if "note" in st:
        return st
    sw = basic(spy.reindex(r.index), rf)
    return {**st, "spy_sharpe": sw.get("sharpe"), "spy_cagr": sw.get("cagr"), "beats_spy_return": bool(st["cagr"] > sw.get("cagr", 0)),
            "meets_reference_mark": bool(st["sharpe"] >= 0.65 and st["max_dd"] >= -0.15), "label": LABEL}


def main() -> None:
    syms = sorted(set(B9.SPEC["symbols"] + B10.SPEC["symbols"] + B12.SPEC["symbols"] + ["SPY", "TLT", "IEF", "LQD"]))
    close = LD.closes(syms, refresh=True)
    close = close[close["SPY"].notna()]
    rf = LD.tbill(refresh=True).reindex(close.index).ffill().fillna(0.0) / 252
    books = all_books(close, rf)
    spy = books["SPY"]
    bmix = {**B14.SPEC["blend"], "min_books": 2}
    rng = np.random.default_rng(SEED)
    full = {}
    named = {"blend_flow_long (kept)": blend(books[["SPY", "tlt_month_end", "rebal_flow_ls"]].pipe(lambda d: d[d.notna().all(axis=1).cumsum() > 0]), rf, B3["blend"])["ret"],
             "blend_v10 (close to goal)": blend(books[["vol_managed_spy", "auction_cycle_tlt", "fomc_drift_spy", "fomc_cycle_spy", "vix_term_spy"]], rf, B3["blend"])["ret"]}
    for k in BOOKS:
        named[k] = books[k]
    for k, r in named.items():
        full[k] = {"search": search(r, rf, spy), "montecarlo": montecarlo(r, rf, rng), "read_2024_now": exam_read(r, rf, spy)}
    rows, series = [], {}
    others = [b for b in BOOKS]
    for n in (2, 3, 4):
        for combo in itertools.combinations(others, n):
            for lvl, (tv, gc) in LEVELS.items():
                key = "+".join(combo) + f"|{lvl}"
                r = B14.mix(books[list(combo)], rf, bmix, "inverse_vol", tv, gc)["ret"]
                r = r[r.index >= r.dropna().index[0]] if r.notna().any() else r
                s = search(r, rf, spy)
                rows.append({"mix": key, "n": n, "level": lvl, "has_spent_part": bool(SPENT & set(combo)), **{f"s_{a}": s.get(a) for a in
                             ("from", "years", "weighted_sharpe", "sharpe", "sharpe_2020_23", "t", "cagr", "spy_cagr", "max_dd")},
                             "s_half_min": min(s["halves"]) if "halves" in s else None})
                series[key] = r
    df = pd.DataFrame(rows)
    ok = df[(df["s_years"].fillna(0) >= 10)].sort_values("s_weighted_sharpe", ascending=False)
    top = ok.head(TOP)["mix"].tolist()
    for key in top:
        r = series[key]
        full[key] = {"search": search(r, rf, spy), "montecarlo": montecarlo(r, rf, rng), "read_2024_now": exam_read(r, rf, spy)}
    for key in df["mix"]:
        ex = exam_read(series[key], rf, spy)
        df.loc[df["mix"] == key, ["e_sharpe", "e_cagr", "e_spy_cagr", "e_max_dd"]] = [ex.get("sharpe"), ex.get("cagr"), ex.get("spy_cagr"), ex.get("max_dd")]
    out = LD.DATA / "recheck"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "recheck_mixes.csv", index=False)
    res = {"label": LABEL, "mixes_tried": int(len(df)), "mixes_with_10y_search": int(len(ok)), "last_bar": str(close.index[-1].date()),
           "top_by_search_weighted_sharpe": top, "results": full,
           "share_meeting_reference_mark_2024_now_all_mixes": round(float(((df["e_sharpe"] >= 0.65) & (df["e_max_dd"] >= -0.15)).mean()), 3)}
    (out / "recheck.json").write_text(json.dumps(res, indent=1, default=str))
    keys_s, keys_e = ("from", "weighted_sharpe", "sharpe_2020_23", "halves", "t", "cagr", "spy_cagr", "max_dd"), ("sharpe", "cagr", "spy_cagr", "max_dd")
    print(json.dumps({k: res[k] for k in ("label", "mixes_tried", "mixes_with_10y_search", "last_bar", "share_meeting_reference_mark_2024_now_all_mixes")}))
    for k, v in full.items():
        print(json.dumps({"name": k, "search": {x: v["search"].get(x) for x in keys_s}, "mc": v["montecarlo"],
                          "read_2024_now": {x: v["read_2024_now"].get(x) for x in keys_e}}, default=str))


if __name__ == "__main__":
    main()
