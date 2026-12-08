"""Batch 118: the all-history down-month hedge with a data-driven warm-up, on the all-hungry union short at 1.5x and 2x
(server, protocol v3.3 rules, v3.4 sample, auto queue, stocks). Registered first; two trials, ledger 490 -> 492.

Batch 116 taught: a fixed +0.25 SPY warm-up prior was held through the covid crash and failed the regime rule; the
dormant start of batch 110's hedge (zero until 12 down months) is why its exam neighbours fail on squeeze drops. Rule
written first: until the monthly estimate exists, hold the book's own down-day beta (batch 106's overlay, 252 sessions,
>= 60 down days, lag 1; zero before that), then exactly batch 108's all-history down-month overlay. Labelled variant.
  hungry_union20_short_x15_hfit   3% a position, gross cap 75%
  hungry_union20_short_x2_hfit    4% a position, gross cap 100%
Expectations, written first: batch 106 found the down-day beta small (+0.02 to +0.12 SPY), so the warm-up holds little:
2020-on within 0.05 of batch 110 (x15 ~1.98-2.03, drop -17.5% to -19%; x2 ~2.0, drop -22% to -23.5% = soft band);
regimes should stay robust (the warm-up is too small to lose much in covid). Exam earned at the passes tier: its d16 /
delay12 neighbours will show whether the small warm-up hedge keeps the squeeze drop inside -20%; my guess is it does not
(about -20.3%), which would close the warm-up question and leave the soft band and paper to decide.

  cd ~/abg-next && .venv/bin/python scripts/hybrid_union_batch118.py fingerprint | run | selftest   (or the batch runner; no fetch)
Writes research/books/batch118.json and batch118_<series>.csv. Research, not advice.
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
import hungry_union_batch92 as B92  # noqa: E402
import late_hungry_batch90 as B90  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import expanding_fit_batch108 as B108  # noqa: E402
import downday_fit_batch106 as B106  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
LEDGER_BEFORE = 490
SHORT20_X3 = {"hold": 20, "per_event": 0.06, "cap": 1.5, "side": -1}
SHORT20_X2 = {"hold": 20, "per_event": 0.04, "cap": 1.0, "side": -1}
SHORT20_X15 = {"hold": 20, "per_event": 0.03, "cap": 0.75, "side": -1}
OVERLAY = {"kind": "down_beta_monthly_expanding_daily_warmup", "months": None, "min_down_months": 12, "clip": 1.0, "bps": 0.75,
           "warmup": "batch 106 down-day beta (252 sessions, >= 60 down days, lag 1), 0 before that"}
SPEC = {
    "batch": "batch118", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "overlay": OVERLAY,
    "books": {"hungry_union20_short_x15_hfit": {"events": "union", "rule": SHORT20_X15, "parent": "hungry_union20_short_x15"},
              "hungry_union20_short_x2_hfit": {"events": "union", "rule": SHORT20_X2, "parent": "hungry_union20_short"}},
    "references": {"hungry_union20_short_x15": "batch92_hungry_union20_short_x15.csv", "hungry_union20_short_x15_dfit": "batch104_hungry_union20_short_x15_dfit.csv",
                   "hungry_union20_short_x15_ddfit": "batch106_hungry_union20_short_x15_ddfit.csv", "hungry_union20_short": "batch92_hungry_union20_short.csv",
                   "hungry_union20_short_x15_efit": "batch110_hungry_union20_short_x15_efit.csv", "hungry_union20_short_x2_efit": "batch110_hungry_union20_short_x2_efit.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": ["hungry_union20_short_x15_hfit", "hungry_union20_short_x2_hfit"],
    "monthly_lines": {"realistic": 0.10, "stretch": 0.20},
    "exam_rule": "passes tier, or above the parent by more than one SE",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": LEDGER_BEFORE, "this_batch": 2, "alpha": 0.05},
}


def overlay(r: pd.Series, spy_ret: pd.Series, rf: pd.Series, o: dict = OVERLAY) -> tuple[pd.Series, pd.Series]:
    """Batch 108's all-history down-month-beta overlay, except that a month with no estimate yet (fewer than
    min_down_months completed down months) holds batch 106's down-day-beta weight instead of nothing (measured from the
    book's own data, 0 until it has 60 down days). Returns (new returns, SPY weight held)."""
    x = pd.concat([r.rename("r"), (spy_ret - rf).rename("m"), rf.rename("rf")], axis=1).dropna()
    mo = pd.DataFrame({"b": x["r"] - x["rf"], "s": x["m"]}).resample("ME").sum(min_count=10).dropna()
    bm = {}
    for i in range(len(mo)):
        dn = mo.iloc[: i + 1][mo.iloc[: i + 1]["s"] < 0]
        bm[mo.index[i]] = (dn["s"].cov(dn["b"]) / dn["s"].var()) if len(dn) >= o["min_down_months"] else float("nan")
    beta = pd.Series(bm, dtype=float).clip(-o["clip"], o["clip"])
    beta.index = beta.index + pd.offsets.MonthEnd(1)                           # month t's beta is held in month t+1
    wd = (-beta).reindex(x.index.to_period("M").to_timestamp("M"))
    wd.index = x.index
    wd = wd.fillna(B106.overlay(r, spy_ret, rf)[1].reindex(x.index)).fillna(0.0)      # warm-up: the book's own down-day beta
    out = x["r"] + wd * x["m"] - wd.diff().abs().fillna(wd.abs()) * o["bps"] / 1e4
    return out.reindex(r.index), wd.reindex(r.index)


def selftest() -> None:
    assert {k: v for k, v in OVERLAY.items() if k not in ("kind", "warmup")} == {k: v for k, v in B108.OVERLAY.items() if k != "kind"}
    import numpy as np
    rng = np.random.default_rng(0)
    idx = pd.bdate_range("2016-01-01", periods=1500)
    m = pd.Series(rng.normal(0.0003, 0.01, len(idx)), index=idx)
    rf0 = pd.Series(0.0, index=idx)
    r = pd.Series(rng.normal(0.0005, 0.002, len(idx)), index=idx) + np.where(m.resample("ME").transform("sum") < 0, -0.4, 0.0) * m
    _, w = overlay(r, m, rf0)
    _, w0 = B108.overlay(r, m, rf0)
    wdd = B106.overlay(r, m, rf0)[1]
    warm = ~w0.ne(0)
    assert (w[warm] - wdd[warm]).abs().max() < 1e-12 and wdd[warm].ne(0).any(), "warm-up holds the down-day beta"
    late = w0.ne(0)
    assert (w[late] - w0[late]).abs().max() < 1e-12, "after warm-up the two overlays agree"
    assert SHORT20_X2["per_event"] == 2 * SHORT20["per_event"] and SHORT20_X15["cap"] == 1.5 * SHORT20["cap"]
    assert SPEC["books"]["hungry_union20_short_x2_hfit"]["parent"] == "hungry_union20_short"
    B108.selftest()


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b65": B65.fingerprint(), "b81": B81.fingerprint(), "b92": B92.fingerprint(), "b108": B108.fingerprint(), "b106": B106.fingerprint(), "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 118 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/expanding_union_batch118.py fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 118 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch118", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch118.json"
    if res_file.exists():
        sys.exit("batch 110 already ran; a rerun would be a new trial. Register a new batch instead")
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

    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    formd, rep_formd = B81.flags(tidy(ev30["form_d"]), F, cik_of)
    raises = pd.concat([tidy(ev30["form_d"]), tidy(ev24["unregistered_sale"]), tidy(ev24["shelf_takedown"])], ignore_index=True)
    late, rep_late = B90.flags(tidy(ev22["late_filer"]), F, cik_of, raises)
    union = B92.union(formd[formd["burn"] | formd["repeat"]], late[late["burn"] | late["raised"]])
    state_rep = {"form_d": rep_formd, "late_filer": rep_late, "union": int(len(union))}
    selected = {k: union for k in SPEC["books"]}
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
        v.dropna().rename("ret").to_csv(folder / f"batch118_{k}.csv", header=True)
    row = RG.record(name="batch118", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 116: all-history down-month-beta SPY overlay with a down-day-beta warm-up until estimable, union short 1.5x and 2x; sample to 2026-11")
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
