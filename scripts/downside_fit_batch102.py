"""Batch 102: hedge the down-market lean, not the average beta (server, protocol v3.3 rules, v3.4 sample, auto queue,
stocks turn). Registered first; two trials, ledger 464 -> 466.

Batch 100's rolling-beta overlay lifted Sharpe (fast burn 3x 1.75 -> 1.77, all-hungry 1.5x 1.79 -> 1.89) but did not
fix the down-market lean: the sized-up short books have a near-zero average beta and a negative beta in falling months
(fast burn 3x: -0.37 after the overlay, regime rule fails), so an average-beta hedge holds almost nothing. Rule, fixed
before the run: at each month end, measure the book's beta to SPY on the SPY-down months only (monthly sums of excess
returns, the regime test's own method), over the last 36 completed months (at least 12 down months, else no overlay),
clip to [-1, 1], and hold minus that beta in SPY through the next month, paying 0.75 bps on each change in the SPY
weight. Nothing measured on a month is used inside that month. Two pre-set questions:
  formd_fastburn20_short_x3_dfit   batch 94's x3 book (6% a position, gross cap 150%) plus the overlay. Parent
                                   formd_fastburn20_short_x3 (down beta -0.40, regimes fail).
  formd_hungry20_short_x2_dfit     batch 96's x2 book (4% a position, gross cap 100%) plus the overlay. Parent
                                   formd_hungry20_short_x2 (down beta -0.32, drop -20.9%).
Both books are rebuilt and must match their stored series (corr >= 0.999) or nothing is scored. References (0 trials,
hindsight: true): the two parents, batch 100's formd_fastburn20_short_x3_bfit, formd_fastburn20_short and
formd_hungry20_short. Both trials earn an exam at the passes tier. Monthly lines reported (10% a month realistic, 1.2x
stretch).
Expectations, written first: the overlay is long SPY most of the time (about +0.3), so it gives back some of the crash
cushion: fastburn_x3_dfit Sharpe 1.50-1.75, 40-46%/yr, drop -16% to -22%, down beta inside 0.3 (regimes robust);
hungry_x2_dfit 1.45-1.70, 34-40%/yr, drop -17% to -23%. Neither reaches 10% a month (about 3% a month each).

  cd ~/abg-next && .venv/bin/python scripts/downside_fit_batch102.py fingerprint | run | selftest   (or the batch runner; no fetch)
Writes research/books/batch102.json and batch102_<series>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
import burn_filters_batch65 as B65  # noqa: E402
import hungry_batch81 as B81  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
LEDGER_BEFORE = 464
SHORT20_X3 = {"hold": 20, "per_event": 0.06, "cap": 1.5, "side": -1}
SHORT20_X2 = {"hold": 20, "per_event": 0.04, "cap": 1.0, "side": -1}
OVERLAY = {"kind": "down_beta_monthly", "months": 36, "min_down_months": 12, "clip": 1.0, "bps": 0.75}
SPEC = {
    "batch": "batch102", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "overlay": OVERLAY,
    "books": {"formd_fastburn20_short_x3_dfit": {"events": "fastburn", "rule": SHORT20_X3, "parent": "formd_fastburn20_short_x3"},
              "formd_hungry20_short_x2_dfit": {"events": "hungry", "rule": SHORT20_X2, "parent": "formd_hungry20_short_x2"}},
    "references": {"formd_fastburn20_short_x3": "batch94_formd_fastburn20_short_x3.csv", "formd_hungry20_short_x2": "batch96_formd_hungry20_short_x2.csv",
                   "formd_fastburn20_short_x3_bfit": "batch100_formd_fastburn20_short_x3_bfit.csv",
                   "formd_fastburn20_short": "batch65_formd_fastburn20_short.csv", "formd_hungry20_short": "batch81_formd_hungry20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": [],
    "monthly_lines": {"realistic": 0.10, "stretch": 0.20},
    "exam_rule": "passes tier, or above the parent by more than one SE",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": LEDGER_BEFORE, "this_batch": 2, "alpha": 0.05},
}


def overlay(r: pd.Series, spy_ret: pd.Series, rf: pd.Series, o: dict = OVERLAY) -> tuple[pd.Series, pd.Series]:
    """The book plus minus its own down-month beta in SPY, measured on completed months only and held through the next
    month, net of o["bps"] on weight changes. Returns (new returns, SPY weight held)."""
    x = pd.concat([r.rename("r"), (spy_ret - rf).rename("m"), rf.rename("rf")], axis=1).dropna()
    mo = pd.DataFrame({"b": x["r"] - x["rf"], "s": x["m"]}).resample("ME").sum(min_count=10).dropna()
    bm = {}
    for i in range(len(mo)):
        w = mo.iloc[max(0, i - o["months"] + 1): i + 1]
        dn = w[w["s"] < 0]
        bm[mo.index[i]] = (dn["s"].cov(dn["b"]) / dn["s"].var()) if len(dn) >= o["min_down_months"] else float("nan")
    beta = pd.Series(bm, dtype=float).clip(-o["clip"], o["clip"])
    beta.index = beta.index + pd.offsets.MonthEnd(1)                           # month t's beta is held in month t+1
    wd = (-beta).reindex(x.index.to_period("M").to_timestamp("M")).fillna(0.0)
    wd.index = x.index
    out = x["r"] + wd * x["m"] - wd.diff().abs().fillna(wd.abs()) * o["bps"] / 1e4
    return out.reindex(r.index), wd.reindex(r.index)


def selftest() -> None:
    import numpy as np
    rng = np.random.default_rng(0)
    idx = pd.bdate_range("2016-01-01", periods=2000)
    m = pd.Series(rng.normal(0.0003, 0.01, len(idx)), index=idx)
    rf = pd.Series(0.0, index=idx)
    r = pd.Series(0.0005 + rng.normal(0, 0.002, len(idx)), index=idx)
    mm = (m.resample("ME").transform("sum") < 0)                                # a book with beta -0.4 in SPY-down months only
    r = r + np.where(mm, -0.4, 0.0) * m
    out, w = overlay(r, m, rf)
    first = w.ne(0).idxmax()
    assert first > idx[0] + pd.DateOffset(months=12), first                    # needs 12 down months first
    assert (w.groupby(w.index.to_period("M")).nunique() == 1).all(), "weight is fixed within a month"
    assert abs(w.iloc[-1] - 0.4) < 0.1, w.iloc[-1]
    r2 = r.copy(); r2.iloc[-1] += 1.0                                            # a shock this month cannot change this month's weight
    assert overlay(r2, m, rf)[1].iloc[-1] == w.iloc[-1]
    print("selftest ok")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b65": B65.fingerprint(), "b81": B81.fingerprint(), "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 102 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/downside_fit_batch102.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 102 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch102", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch102.json"
    if res_file.exists():
        sys.exit("batch 102 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    idx_files = sorted((data / "research" / "sec_index").glob("form_*.csv")) + sorted((data / "research" / "sec_index_supply").glob("form_*.csv"))
    prov = RG.provenance(Path(__file__), need + idx_files, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    EC = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = EC["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    cik_of = {sym: int(v["cik"]) for sym, v in sic.items() if sym in kept and v and v.get("cik")}
    ev30, _ = B30.all_events(data, sic, kept)
    F = pd.read_csv(xbrl, low_memory=False)

    def tidy(v: pd.DataFrame) -> pd.DataFrame:
        v = v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
        return v[v["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date").reset_index(drop=True)

    j, _ = B65.state_join(tidy(ev30["form_d"]), F, cik_of)
    fast = j[j["speed"] == "fast"][["symbol", "date"]].sort_values("date")
    formd, rep_formd = B81.flags(tidy(ev30["form_d"]), F, cik_of)
    hungry = formd[formd["burn"] | formd["repeat"]][["symbol", "date"]].sort_values("date")
    state_rep = {"form_d": rep_formd, "fast": int(len(fast)), "hungry": int(len(hungry))}
    selected = {"formd_fastburn20_short_x3_dfit": fast, "formd_hungry20_short_x2_dfit": hungry}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    missing_ref = [k for k, v in SPEC["references"].items() if not (folder / v).exists()]
    if missing_ref:
        sys.exit("missing stored reference series: " + ", ".join(missing_ref))
    ref_series = {k: pd.read_csv(folder / v, index_col=0, parse_dates=True)["ret"] for k, v in SPEC["references"].items()}
    books, books0, info, thin, parent_corr = {}, {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = selected[k].sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
        a2, b2 = books[k].align(ref_series[b["parent"]], join="inner")
        ok2 = a2.notna() & b2.notna()
        parent_corr[k] = round(float(a2[ok2].corr(b2[ok2])), 3) if ok2.sum() > 100 else None
        if (parent_corr[k] or 0) < 0.999:
            sys.exit(f"rebuilt {k} does not match its stored parent {b['parent']} (corr {parent_corr[k]}); nothing scored")
        books[k], w = overlay(books[k], spy_ret, rf)
        books0[k], _ = overlay(books0[k], spy_ret, rf, {**OVERLAY, "bps": 0.0})
        info[k]["parent"], info[k]["corr_value"], info[k]["events_selected"], info[k]["names_selected"] = b["parent"], parent_corr[k], int(len(e)), int(e["symbol"].nunique())
        info[k]["overlay_spy_weight"] = {"mean_since_2020": round(float(w.loc["2020-01-01":].mean()), 3), "min": round(float(w.min()), 3), "max": round(float(w.max()), 3)}
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "states": state_rep, "info": info, "parent_corr": parent_corr, "results": {}, "references": {}, "regimes": {}}
    rec = pd.DataFrame({**{k: v for k, v in books.items()}, **{k: v for k, v in ref_series.items()}}).loc["2020-01-01":]
    res["book_corr_recent"] = rec.corr().round(2).to_dict()

    def score_one(k: str, r: pd.Series, trial: bool) -> dict:
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        if len(r) < 252:
            return {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": not trial, "recent_wf_sharpe": None}
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in books0:
            sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        rr = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rr.groupby(rr.index.year):
            up, dn = float(g[g > 0].sum()), float(-g[g < 0].sum())
            yr[int(y)] = round(up / dn, 3) if dn > 0 else None
        vals = [v for v in yr.values() if v is not None]
        sc["pf_by_year_recent"], sc["pf_year_mean"], sc["pf_year_worst"] = yr, (round(sum(vals) / len(vals), 3) if vals else None), (min(vals) if vals else None)
        mo = (1 + rr).resample("ME").prod() - 1                                  # Toluwani Dec 7: mean/median month; 10%/month realistic, 1.2x stretch
        sc["month_mean_recent"], sc["month_median_recent"] = round(float(mo.mean()), 4), round(float(mo.median()), 4)
        sc["monthly_10pct"], sc["monthly_1p2x"] = bool(mo.mean() >= SPEC["monthly_lines"]["realistic"]), bool(mo.mean() >= SPEC["monthly_lines"]["stretch"])
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        tier = ("not in data" if (trial and thin.get(k)) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        hind = (k in SPEC["hindsight"]) or not trial
        tag = " (hindsight)" if k in SPEC["hindsight"] else " (variant)" if (trial and k in SPEC["variants"]) else "" if trial else " (reference, no trial)"
        sc["tier_v33"] = tier + tag
        sc["hindsight"] = hind
        if trial and thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        sc["parent_corr"] = parent_corr.get(k)
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        return sc

    for k, r in books.items():
        res["results"][k] = score_one(k, r, True)
    for k, r in ref_series.items():
        res["references"][k] = score_one(k, r, False)
    for k, b in SPEC["books"].items():
        v, p = res["results"][k], res["references"][b["parent"]]
        if v.get("recent_wf_sharpe") is not None and p.get("recent_wf_sharpe") is not None:
            lift = v["recent_wf_sharpe"] - p["recent_wf_sharpe"]
            v["lift_over_parent"] = round(lift, 3)
            v["exam_earned"] = bool(v["tier_v33"].startswith("passes") or lift > (v.get("recent_wf_se") or 9))
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch102_{k}.csv", header=True)
    row = RG.record(name="batch102", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 102: down-month-beta SPY overlay on the sized-up fast-burn (3x) and hungry Form D (2x) shorts; sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("STATES " + json.dumps(state_rep, default=str))
    print("INFO " + json.dumps(info, default=str))
    print("BOOKCORR " + json.dumps(res["book_corr_recent"]))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "month_mean_recent", "month_median_recent", "monthly_10pct", "monthly_1p2x", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "hindsight", "near_stretch", "stretch_2_0", "why", "cost_text",
            "parent_corr", "lift_over_parent", "exam_earned")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    for k, v in res["references"].items():
        print("REFERENCE " + json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
