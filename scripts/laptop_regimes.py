"""Regime-robustness test (Toluwani, Dec 4 2026 9:19 AM ET: "non-correlative markers ... that will keep things going no
matter what"): does a strategy make money in every kind of market, not just on average? Laptop route.

Windows are fixed here before any result is seen (dates of well-known US equity peaks, troughs and calm spells; all end
by 2023-12-31, so they sit inside the new protocol's search window):
  stress: dotcom bust, 2008 crisis, 2011 euro crisis, 2015-16 China/oil, late-2018 sell-off, 2020 covid crash, 2022 rates
  calm/up: 2003-07 bull, 2009-11 recovery, 2012-14, 2016-17, 2019, 2020-21 recovery, 2023
Scores: share of windows with positive excess return (all; stress only), worst window, and down-market beta (beta to SPY
in months SPY fell). Robust = positive in at least 75% of windows, at least 60% of stress windows, |down beta| <= 0.3.
Since Dec 12 2026 (review change 6, Toluwani's yes after the before-and-after in docs/29): size-neutral. A window is
positive when its mean daily excess is above zero, and the down-month test is |correlation| <= 0.3, so the same trades
get the same verdict at any size. The old verdict stays beside it as robust_old.
Batch 16 on uses it as part of the candidate rule. Run alone, it scores the strategies we already have (report only).

  python scripts/laptop_regimes.py
Writes <DAISY_RESEARCH_DATA>/recheck/regimes.json. Research, not advice.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

STRESS = {"dotcom_bust": ("2000-09-01", "2002-10-09"), "crisis_2008": ("2007-10-09", "2009-03-09"),
          "euro_2011": ("2011-04-29", "2011-10-03"), "china_oil_2015": ("2015-07-20", "2016-02-11"),
          "selloff_2018": ("2018-09-20", "2018-12-24"), "covid_2020": ("2020-02-19", "2020-03-23"),
          "rates_2022": ("2022-01-03", "2022-10-12")}
CALM = {"bull_2003_07": ("2003-03-12", "2007-10-09"), "recovery_2009_11": ("2009-03-10", "2011-04-28"),
        "calm_2012_14": ("2012-01-01", "2014-12-31"), "calm_2016_17": ("2016-02-12", "2018-01-26"),
        "year_2019": ("2019-01-01", "2019-12-31"), "recovery_2020_21": ("2020-03-24", "2021-12-31"),
        "year_2023": ("2022-10-13", "2023-12-31")}
RULE = {"min_days": 20, "pos_share": 0.75, "stress_pos_share": 0.6, "max_abs_down_beta": 0.3, "max_abs_down_corr": 0.3}


def regime_score(r: pd.Series, rf: pd.Series, spy: pd.Series) -> dict:
    r = r.dropna()
    ex = r - rf.reindex(r.index).fillna(0.0)
    win = {}
    for kind, d in (("stress", STRESS), ("calm", CALM)):
        for k, (a, b) in d.items():
            x = ex[(ex.index >= a) & (ex.index <= b)]
            if len(x) >= RULE["min_days"]:
                win[k] = {"kind": kind, "excess": round(float((1 + x).prod() - 1), 4), "mean": float(x.mean())}
    if not win:
        return {"note": "not in data"}
    pos = [v["mean"] > 0 for v in win.values()]
    spos = [v["mean"] > 0 for v in win.values() if v["kind"] == "stress"]
    pos_old = [v["excess"] > 0 for v in win.values()]
    spos_old = [v["excess"] > 0 for v in win.values() if v["kind"] == "stress"]
    m = pd.DataFrame({"b": ex, "s": spy.reindex(ex.index) - rf.reindex(ex.index).fillna(0.0)}).resample("ME").sum(min_count=10).dropna()
    dn = m[m["s"] < 0]
    beta = float(np.polyfit(dn["s"], dn["b"], 1)[0]) if len(dn) >= 12 else None
    corr = float(dn["b"].corr(dn["s"])) if len(dn) >= 12 and dn["b"].std() > 0 else None
    out = {"windows": win, "pos_share": round(float(np.mean(pos)), 2),
           "stress_pos_share": round(float(np.mean(spos)), 2) if spos else None,
           "worst_window": min(win.items(), key=lambda kv: kv[1]["excess"])[0],
           "worst_excess": min(v["excess"] for v in win.values()),
           "down_beta": None if beta is None else round(beta, 2), "down_corr": None if corr is None else round(corr, 2), "n_windows": len(win)}
    out["robust"] = bool(out["pos_share"] >= RULE["pos_share"] and (out["stress_pos_share"] or 0) >= RULE["stress_pos_share"]
                         and corr is not None and abs(corr) <= RULE["max_abs_down_corr"])
    out["robust_old"] = bool(np.mean(pos_old) >= RULE["pos_share"] and (np.mean(spos_old) if spos_old else 0) >= RULE["stress_pos_share"]
                             and beta is not None and abs(beta) <= RULE["max_abs_down_beta"])
    return out


def main() -> None:
    """Report only: the strategies we already have (ideas chosen after seeing these years; nothing changes tier)."""
    import laptop_data as LD
    import laptop_recheck as RC
    from etf_books_batch import SPEC as B3, blend
    syms = sorted(set(RC.B9.SPEC["symbols"] + RC.B10.SPEC["symbols"] + RC.B12.SPEC["symbols"] + ["SPY", "TLT", "IEF", "LQD"]))
    close = LD.closes(syms)
    close = close[close["SPY"].notna() & (close.index <= "2023-12-31")]
    rf = LD.tbill().reindex(close.index).ffill().fillna(0.0) / 252
    books = RC.all_books(close, rf)
    spy = books["SPY"]
    named = {k: books[k] for k in books.columns}
    named["blend_flow_long"] = blend(books[["SPY", "tlt_month_end", "rebal_flow_ls"]].pipe(lambda d: d[d.notna().all(axis=1).cumsum() > 0]), rf, B3["blend"])["ret"]
    named["blend_v10"] = blend(books[["vol_managed_spy", "auction_cycle_tlt", "fomc_drift_spy", "fomc_cycle_spy", "vix_term_spy"]], rf, B3["blend"])["ret"]
    res = {"label": "report only (existing strategies)", "rule": RULE, "results": {k: regime_score(v, rf, spy) for k, v in named.items()}}
    out = LD.DATA / "recheck"
    out.mkdir(parents=True, exist_ok=True)
    (out / "regimes.json").write_text(json.dumps(res, indent=1, default=str))
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "worst_excess",
                                                                "down_beta", "robust")},
                          "windows": {w: d["excess"] for w, d in v.get("windows", {}).items()}}))


if __name__ == "__main__":
    main()
