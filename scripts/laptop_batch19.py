"""Batch 19 (docs/29, "Batch 19: mood-based exposure scaling"), laptop route, protocol v3.1. Registered before it runs.

Batch 18 showed the market-mood switches (fear: VIX above its 1-year median; trend: SPY above its 200-day average) do not
help pick BETWEEN strategies. Toluwani (Dec 4 9:58 AM ET) asked how to use them instead. This tests the other use: scale
the WHOLE fixed-weight mix (batch 3's inverse-vol rule over the 12 logged books) down when fear is high and the trend is
down, and keep it normal otherwise. Fixed rule, nothing fitted, so its record is out of sample year by year by
construction (decisions at each month-end close use data to that close only).
  exposure   1.0x normal; 0.7x in the "fear high and trend down" mood (all book weights times 0.7, after the gross cap).
             Neighbours 0.5x and 0.85x.
Also a report (not a trial): each book's monthly Sharpe in each of the 4 moods, 2006-2023 and 2024 on, to learn from.
Scored with protocol v3.1: headline = Sharpe 2020-now with its standard error; tiers 1.2 / 1.0 / 0.8 with t >= 2 and
above SPY on the same days; crash safety (worst drop >= -20% in 2008, covid 2020 and 2022); full record Sharpe >= 0.4 and
t at the ledger bar for a pass. Adopted over plain fixed weights only if better by 0.05 on the headline at both risk
levels and in the neighbourhood median, and not worse on the full record; report only until Toluwani reviews.
Trials: v10, v15, neighbours 0.5x and 0.85x at v10 = 4 (174 -> 178).

  python scripts/laptop_batch19.py fingerprint | run
Writes <DAISY_RESEARCH_DATA>/books/batch19.json and batch19_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import drift_book, period_end, yearly  # noqa: E402
import laptop_batch18 as B18  # noqa: E402
import laptop_data as LD  # noqa: E402
import laptop_recheck as RC  # noqa: E402
from laptop_regimes import regime_score  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch19", "protocol": "v3.1", "books": RC.BOOKS, "state": B18.SPEC["state"],
    "scale_in_fear_downtrend": 0.7, "neighbours": [0.5, 0.85], "risk_levels": B18.SPEC["risk_levels"], "blend": B18.SPEC["blend"],
    "score_from": "2006-01-01", "recent_from": "2020-01-01",
    "tiers": {"goal": 1.2, "kept": 1.0, "close": 0.8, "recent_t": 2.0},
    "crash": {"max_dd": -0.35, "windows": {"crisis_2008": ["2007-10-09", "2009-03-09"], "covid_2020": ["2020-02-19", "2020-03-23"],
                                            "year_2022": ["2022-01-03", "2022-12-30"]}},
    "full": {"min_sharpe": 0.4}, "adopt_margin": 0.05,
    "ledger": {"before": 174, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 19 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def scaled(books: pd.DataFrame, rf: pd.Series, st: pd.Series, tv: float, gc: float, k: float | None) -> pd.Series:
    """Inverse-vol mix at month ends; risk target times k in state 2 (fear high, trend down) when k is given."""
    b = SPEC["blend"]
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
        s = st.iloc[i]
        f = k if (k is not None and not pd.isna(s) and int(s) == 2) else 1.0
        w = w * tv / e
        w = w * min(1.0, gc / w.abs().sum()) * f          # exposure scaled after the gross cap (the cap often binds)
        tgt.iloc[i] = w.reindex(books.columns).fillna(0.0).to_numpy()
    out = drift_book(books, tgt, rf, {c: b["rebalance_bps"] for c in books.columns}, {"default": 0.0}, b["spread_pa"], lag=1)["ret"]
    return out[out.index >= pd.Timestamp(SPEC["score_from"])]


def sharpe_se(x: pd.Series) -> tuple[float | None, float | None, float | None]:
    x = x.dropna()
    if len(x) < 126 or x.std() == 0:
        return None, None, None
    s = float(x.mean() / x.std() * math.sqrt(252))
    yrs = len(x) / 252
    return round(s, 3), round(math.sqrt((1 + s * s / 2) / yrs), 2), round(s * math.sqrt(yrs), 2)


# Protocol v3.3 (Toluwani's yes, Dec 5 2026 11:46 AM ET, docs/29): profit factor on calendar-month returns since
# recent_from must be >= 2.0 and above SPY's on the same days, with return a year above SPY's and the 2020-on worst
# drop no worse than -20%, for the "passes" tier. Added beside the Sharpe bar (his card answer, 11:47 AM ET), not in its
# place. Kept out of SPEC so batch 19's own fingerprint is unchanged.
# Bootstrap drawdown range (review change 3; Toluwani's yes Dec 12 2026 after the before-and-after in docs/29): the
# -20% guard also needs the median of 500 block-bootstrap paths (21-day blocks, seed 7) no deeper than -20% and the worst
# 5% no deeper than -30%; soft band -25% / -35%.
# DROP LIMIT -35% (Toluwani's card, Dec 23 2026 8:07 PM ET, after the drop limit report in docs/29): every drop guard
# moves together: 2020-on worst drop, crash windows and bootstrap median >= -35%, bootstrap worst 5% >= -45%; soft band
# -40% / -40% / -50%. Old grades are kept as stored.
DD_RANGE = {"paths": 500, "block": 21, "seed": 7, "hist_min": -0.35, "median_min": -0.35, "p95_min": -0.45, "soft_hist_min": -0.40,
            "soft_median_min": -0.40, "soft_p95_min": -0.50}


def dd_range(r: pd.Series) -> dict:
    """Historical, bootstrap-median and worst-5% drop of a return series, and its tier: inside, soft or outside."""
    import review_rules_report as RR
    r = r.dropna()
    if len(r) < 250:
        return {"dd_boot_median": None, "dd_boot_p95": None, "dd_tier": "not in data"}
    x = r.to_numpy()
    d = DD_RANGE
    bd = RR.worst_drop(RR.boot(x, 0.0, d["paths"], d["block"], np.random.default_rng(d["seed"])))
    hist, med, p95 = float(RR.worst_drop(x[None, :])[0]), float(np.median(bd)), float(np.percentile(bd, 5))
    tier = ("inside" if hist >= d["hist_min"] and med >= d["median_min"] and p95 >= d["p95_min"] else
            "soft" if hist >= d["soft_hist_min"] and med >= d["soft_median_min"] and p95 >= d["soft_p95_min"] else "outside")
    return {"dd_boot_median": round(med, 4), "dd_boot_p95": round(p95, 4), "dd_tier": tier}


PF_RULE = {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.35, "since": "recent_from"}


def profit_factor(r: pd.Series) -> float | None:
    """Gross gains / gross losses of a return series (None when empty, inf when it never lost)."""
    r = r.dropna()
    g, l = float(r[r > 0].sum()), float(-r[r < 0].sum())
    if len(r) == 0 or (g == 0 and l == 0):
        return None
    return round(g / l, 3) if l > 0 else float("inf")


def monthly_returns(r: pd.Series) -> pd.Series:
    r = r.dropna()
    return (1 + r).groupby(r.index.to_period("M")).prod() - 1


def score(r: pd.Series, rf: pd.Series, spy: pd.Series, rsp: pd.Series | None, bar: float) -> dict:
    r = r.dropna()
    ex = r - rf.reindex(r.index).fillna(0.0)
    sx = (spy.reindex(r.index) - rf.reindex(r.index).fillna(0.0))
    rec = r.index >= pd.Timestamp(SPEC["recent_from"])
    rs, rse, rt = sharpe_se(ex[rec])
    fs, fse, ft = sharpe_se(ex)
    ss, _, _ = sharpe_se(sx[rec])
    eq = (1 + r).cumprod()
    crash = {}
    for k, (a, b) in SPEC["crash"]["windows"].items():
        e = eq[(eq.index >= a) & (eq.index <= b)]
        crash[k] = round(float((e / e.cummax() - 1).min()), 4) if len(e) > 5 else None
    yrs_r = rec.sum() / 252
    out = {"recent_wf_sharpe": rs, "recent_wf_se": rse, "recent_t": rt, "spy_recent_sharpe": ss, "full_wf_sharpe": fs, "full_wf_se": fse,
           "full_t": ft, "recent_cagr": round(float((1 + r[rec]).prod() ** (1 / yrs_r) - 1), 4) if yrs_r > 0.5 else None,
           "spy_recent_cagr": round(float((1 + spy.reindex(r.index)[rec].fillna(0)).prod() ** (1 / yrs_r) - 1), 4) if yrs_r > 0.5 else None,
           "full_max_dd": round(float((eq / eq.cummax().clip(lower=1.0) - 1).min()), 4), "crash_dd": crash,
           "regimes": regime_score(r, rf, spy)}
    if rsp is not None:
        out["equal_weight_recent_sharpe"] = sharpe_se((rsp.reindex(r.index) - rf.reindex(r.index).fillna(0.0))[rec])[0]
    t = SPEC["tiers"]
    safe = all(v is None or v >= SPEC["crash"]["max_dd"] for v in crash.values())
    base = rs is not None and rt is not None and rt >= t["recent_t"] and ss is not None and rs > ss and safe
    full_ok = fs is not None and fs >= SPEC["full"]["min_sharpe"]
    spy_r = spy.reindex(r.index)
    pfm, spfm = profit_factor(monthly_returns(r[rec])), profit_factor(monthly_returns(spy_r[rec]))
    out.update({"pf_monthly_recent": pfm, "spy_pf_monthly_recent": spfm, "pf_daily_recent": profit_factor(r[rec]), "spy_pf_daily_recent": profit_factor(spy_r[rec]),
                "pf_monthly_full": profit_factor(monthly_returns(r)), "pf_daily_full": profit_factor(r), "pf_rule": PF_RULE})
    eq_rec = (1 + r[rec]).cumprod()
    out["recent_max_dd"] = round(float((eq_rec / eq_rec.cummax() - 1).min()), 4) if rec.sum() > 20 else None
    out.update(dd_range(r[rec]))
    pf_ok = bool(out["dd_tier"] == "inside" and pfm is not None and spfm is not None and pfm >= PF_RULE["min"] and pfm > spfm
                 and out["recent_cagr"] is not None and out["spy_recent_cagr"] is not None and out["recent_cagr"] > out["spy_recent_cagr"]
                 and out["recent_max_dd"] is not None and out["recent_max_dd"] >= PF_RULE["recent_max_dd_min"])
    out["checks"] = {"recent_t": bool(rt is not None and rt >= t["recent_t"]), "beats_spy_recent": bool(rs is not None and ss is not None and rs > ss),
                     "crash_safe": safe, "full_sharpe": full_ok, "full_t_at_bar": bool(ft is not None and ft >= bar), "pf_rule": pf_ok}
    # stretch mark (Toluwani, Dec 5 2026 6:50 PM ET): Sharpe 2.0 beside every current goal; flag >= 1.8 at once
    out["stretch_2_0"] = bool(rs is not None and rs >= 2.0)
    out["near_stretch"] = bool(rs is not None and rs >= 1.8)
    out["tier"] = ("passes" if base and full_ok and rs >= t["goal"] and out["checks"]["full_t_at_bar"] and pf_ok else
                   "kept" if base and full_ok and rs >= t["kept"] else
                   "close to goal" if base and full_ok and rs >= t["close"] else "below")
    out["years_ret"] = yearly(r)
    return out


def mood_table(books: pd.DataFrame, rf: pd.Series, st: pd.Series) -> dict:
    me, nxt = B18.monthly_table(books, rf)
    stm = st.reindex(me)
    names = {0: "calm_downtrend", 1: "calm_uptrend", 2: "fear_downtrend", 3: "fear_uptrend"}
    out = {}
    for label, sel in (("2006_2023", (me >= "2006-01-01") & (me < "2024-01-01")), ("2024_on", me >= "2024-01-01")):
        tab = {}
        for s, nm in names.items():
            m = sel & (stm == s).to_numpy()
            tab[nm] = {"months": int(m.sum()), **{k: (round(float(nxt.loc[m, k].mean() / nxt.loc[m, k].std() * math.sqrt(12)), 2)
                                                     if nxt.loc[m, k].notna().sum() >= 6 and nxt.loc[m, k].std() > 0 else None)
                                                  for k in books.columns}}
        out[label] = tab
    return out


def study(close: pd.DataFrame, tb: pd.Series) -> dict:
    close = close[close["SPY"].notna()]
    idx = close.index
    rf = tb.reindex(idx).ffill().fillna(0.0) / 252
    books = RC.all_books(close, rf)
    spy = books["SPY"]
    rsp = close["RSP"].pct_change(fill_method=None) if "RSP" in close else None
    st = B18.states(close)
    bar = ledger_bar()
    series = {}
    for lvl, r in SPEC["risk_levels"].items():
        series[f"fixed_{lvl}"] = scaled(books, rf, st, r["target_vol"], r["gross_cap"], None)
        series[f"scaled_{lvl}"] = scaled(books, rf, st, r["target_vol"], r["gross_cap"], SPEC["scale_in_fear_downtrend"])
    v10 = SPEC["risk_levels"]["v10"]
    for k in SPEC["neighbours"]:
        series[f"scaled{k}_v10"] = scaled(books, rf, st, v10["target_vol"], v10["gross_cap"], k)
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"],
           "ledger_t_bar": bar, "last_bar": str(idx[-1].date()), "results": {k: score(v, rf, spy, rsp, bar) for k, v in series.items()},
           "mood_table": mood_table(books, rf, st)}
    R = {k: v["recent_wf_sharpe"] or -9 for k, v in res["results"].items()}
    F = {k: v["full_wf_sharpe"] or -9 for k, v in res["results"].items()}
    m = SPEC["adopt_margin"]
    med = float(np.median([R["scaled_v10"]] + [R[f"scaled{k}_v10"] for k in SPEC["neighbours"]]))
    res["adoption"] = {"v10": R["scaled_v10"] >= R["fixed_v10"] + m, "v15": R["scaled_v15"] >= R["fixed_v15"] + m,
                       "neighbourhood_median": med >= R["fixed_v10"] + m, "full_not_worse": F["scaled_v10"] >= F["fixed_v10"]}
    res["adoption"]["scaling_beats_fixed"] = all(res["adoption"].values())
    res["_series"] = series
    return res


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/laptop_batch19.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 19 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = LD.DATA / "books"
    res_file = folder / "batch19.json"
    if res_file.exists():
        sys.exit("batch 19 already ran; a rerun would be a new trial. Register a new batch instead")
    syms = sorted(set(RC.B9.SPEC["symbols"] + RC.B10.SPEC["symbols"] + RC.B12.SPEC["symbols"] + ["SPY", "TLT", "IEF", "LQD", "RSP"]))
    res = study(LD.closes(syms, refresh=True), LD.tbill(refresh=True))
    series = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch19_{k}.csv", header=True)
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "adoption")}))
    keys = ("recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "equal_weight_recent_sharpe", "recent_cagr", "spy_recent_cagr",
            "full_wf_sharpe", "full_max_dd", "crash_dd", "checks", "tier")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("MOODS " + json.dumps(res["mood_table"]))


if __name__ == "__main__":
    main()
