"""Exam of formd_fastburn20_short_x3_hfit and formd_hungry20_short_x2_hfit (batch 122: batch 118's never-dormant hedge
on the Form D books), server, report only, 0 trials.

Batch 122 (Dec 8 2026): fastburn x3 1.95 (drop -15.5%), hungry x2 1.92 (drop -18.8%), both regime robust, passes
(variant). By the rule written before batch 122 they earn an exam. Marks are exam_efit's / exam_uhfit's, fixed before any
number is read, one look, nothing tuned; drop mark -20% for both. Rebuild check within 1e-5 of batch 122's stored series.
Steps: halves (ticker parity, own overlay) Sharpe >= 0.35 and alpha t >= 1.0; 3x costs Sharpe >= 1.0; DSR >= 0.95 at
495+; regime rule; neighbours d8, d16 (min down months) and delay12 (monthly start 12 months late, warm-up held), each
2020-on Sharpe >= 1.2, robust, drop inside -20%; drop; RSP when in data. Pass -> auto-paper.

  cd ~/abg-next && .venv/bin/python scripts/exam_fhfit.py fingerprint | run | selftest   (or the batch runner)
Writes <data>/research/books/exam_fhfit.json and exam_fhfit_<series>.csv. Research, not advice.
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
import hybrid_fit_batch122 as B122  # noqa: E402
import expanding_fit_batch108 as B108  # noqa: E402
import downday_fit_batch106 as B106  # noqa: E402
import edge_stats as ES  # noqa: E402
import exam_fastburn as XF  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
import burn_filters_batch65 as B65  # noqa: E402
import hungry_batch81 as B81  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
MARKS = {
    "halves": {"book_recent_min": 0.35, "book_alpha_t_min": 1.0},
    "costs": {"multiple": 3.0, "sharpe_min": 1.0, "excess_positive": True},
    "dsr": {"trials_min": 495, "min": 0.95},
    "regimes": "laptop_regimes RULE: >=75% of windows positive, >=60% of stress windows positive, |down beta| <= 0.3",
    "overlay": {"neighbours": {"d8": {"min_down_months": 8}, "d16": {"min_down_months": 16}, "delay12": {"delay_months": 12}},
                "recent_min": 1.2, "regimes_robust": True, "recent_max_dd_min": -0.20},
    "drop": {"recent_max_dd_min": -0.20},
    "equal_weight": {"recent_above_rsp": True, "missing": "not in data (step neither passes nor fails)"},
    "verdict": "exam passed = every step with data passes; tier stays what batch 108 gave; a pass puts it on paper (auto-paper rule)",
}
SPEC = {"exam": "exam_fhfit", "of": list(B122.SPEC["books"]), "batch122": "4aafb72e702da132", "marks": MARKS, "report_only": True, "trials_added": 0,
        "sample_end": S26.SAMPLE_END, "pool": S26.POOL}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b108": B122.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Exam fhfit fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def neighbours() -> dict[str, dict]:
    return {k: {**B122.OVERLAY, **v} for k, v in MARKS["overlay"]["neighbours"].items()}


def delayed(r: pd.Series, spy_ret: pd.Series, rf: pd.Series, o: dict) -> pd.Series:
    """Batch 122's (= batch 118's) overlay; with o["delay_months"] the monthly estimate starts that many months after it
    first could, and the warm-up (down-day beta) weight is held meanwhile. Same as exam_uhfit."""
    o2 = {k: v for k, v in o.items() if k != "delay_months"}
    _, w = B122.overlay(r, spy_ret, rf, o2)
    if o.get("delay_months"):
        _, wm = B108.overlay(r, spy_ret, rf, {**B108.OVERLAY, "bps": o2["bps"]})
        if wm.ne(0).any():
            start = wm.ne(0).idxmax()
            wd = B106.overlay(r, spy_ret, rf)[1]
            w = w.where((w.index < start) | (w.index >= start + pd.DateOffset(months=o["delay_months"])), wd)
    x = pd.concat([r.rename("r"), (spy_ret - rf).rename("m"), w.rename("w")], axis=1).dropna()
    out = x["r"] + x["w"] * x["m"] - x["w"].diff().abs().fillna(x["w"].abs()) * o2["bps"] / 1e4
    return out.reindex(r.index)


def selftest() -> None:
    import numpy as np
    nb = neighbours()
    assert set(nb) == {"d8", "d16", "delay12"} and nb["d8"]["months"] is None and nb["delay12"]["min_down_months"] == 12
    assert SPEC["batch122"] == B122.fingerprint(), "batch 108 changed after registration"
    rng = np.random.default_rng(0)
    idx = pd.bdate_range("2016-01-01", periods=2000)
    m = pd.Series(rng.normal(0.0003, 0.01, len(idx)), index=idx)
    rf = pd.Series(0.0, index=idx)
    r = pd.Series(0.0005 + rng.normal(0, 0.002, len(idx)), index=idx) + np.where(m.resample("ME").transform("sum") < 0, -0.4, 0.0) * m
    base = B122.overlay(r, m, rf)[0]
    assert (delayed(r, m, rf, B122.OVERLAY) - base).abs().max() < 1e-12, "no delay = batch 122's overlay"
    d = delayed(r, m, rf, nb["delay12"])
    assert (d - base).abs().max() > 0 and (d - base).iloc[-200:].abs().max() < 1e-12, "delay changes only the first year of hedging"
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/exam_fhfit.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"exam": SPEC["exam"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Exam fhfit fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    n_tr = max(MARKS["dsr"]["trials_min"], RG.trials())
    bar = NormalDist().inv_cdf(1 - 0.05 / (2 * n_tr))
    folder = data / "research" / "books"
    res_file = folder / "exam_fhfit.json"
    if res_file.exists():
        sys.exit("exam_fhfit already ran; it is one look")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl]
    need += [folder / f"batch122_{k}.csv" for k in B122.SPEC["books"]]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    prov = RG.provenance(Path(__file__), need, base=data)
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    E = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = E["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    rsp, rsp_src = (E["RSP"].pct_change(fill_method=None), "etf26") if "RSP" in E.columns and E["RSP"].notna().sum() > 252 else (None, "not in data")
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    cik_of = {sym: int(v["cik"]) for sym, v in sic.items() if sym in kept and v and v.get("cik")}
    ev30, _ = B30.all_events(data, sic, kept)
    F = pd.read_csv(xbrl, low_memory=False)
    fd = ev30["form_d"][["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
    fd = fd[fd["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date").reset_index(drop=True)
    j, _ = B65.state_join(fd, F, cik_of)
    formd, _ = B81.flags(fd, F, cik_of)
    events = {"formd_fastburn20_short_x3_hfit": j[j["speed"] == "fast"][["symbol", "date"]].sort_values("date"),
              "formd_hungry20_short_x2_hfit": formd[formd["burn"] | formd["repeat"]][["symbol", "date"]].sort_values("date")}
    bps, borrow = B22.SPEC["bps"], B122.SPEC["borrow_pa"]

    def book(e: pd.DataFrame, rule: dict, o: dict = B122.OVERLAY, zero: bool = False) -> pd.Series:
        r, _ = B22.event_book(e, C, V, spy, rf, rule, {"stock": 0.0, "SPY": 0.0} if zero else bps, borrow)
        return delayed(r, spy_ret, rf, {**o, "bps": 0.0} if zero else o)

    def scored(r: pd.Series) -> dict:
        r = r[r.index >= pd.Timestamp(B122.SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, rsp, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, B122.SPEC["trial_sharpe_sd_pa"])
        sc.update({"alpha_t": a.get("alpha_t"), "beta": a.get("beta"), "dsr": q.get("dsr"), "regimes": regime_score(r, rf, spy_ret)})
        return sc

    keys = ("recent_wf_sharpe", "recent_wf_se", "recent_cagr", "pf_monthly_recent", "recent_max_dd", "full_wf_sharpe", "alpha_t", "beta", "dsr")
    res = {"exam": SPEC["exam"], "fingerprint": fingerprint(), "trials": RG.trials(), "dsr_trials": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "marks": MARKS, "rsp_source": rsp_src, "books": {}}
    series = {}
    for name, b in B122.SPEC["books"].items():
        e, rule, out = events[name], b["rule"], {"steps": {}}
        full, full0 = book(e, rule), book(e, rule, zero=True)
        st = pd.read_csv(folder / f"batch122_{name}.csv", index_col=0, parse_dates=True)["ret"]
        jj = full.dropna().index.intersection(st.index)
        out["rebuild_check"] = {"max_abs_diff": float((full.reindex(jj) - st.reindex(jj)).abs().max()), "days": int(len(jj))}
        if not out["rebuild_check"]["max_abs_diff"] <= 1e-5 or len(jj) < 1000:
            sys.exit(f"rebuilt {name} does not match batch 108's stored series: {json.dumps(out['rebuild_check'])}; nothing scored")
        base = scored(full)
        out["book"] = {k: base.get(k) for k in keys}
        hv = {}
        for h in ("A", "B"):
            sb = scored(book(e[e["symbol"].map(XF.half) == h], rule))
            hv[h] = {**{k: sb.get(k) for k in keys}, "passes": bool((sb["recent_wf_sharpe"] or -9) >= MARKS["halves"]["book_recent_min"]
                                                                  and (sb["alpha_t"] or -9) >= MARKS["halves"]["book_alpha_t_min"])}
        out["steps"]["halves"] = {"by_half": hv, "passes": all(v["passes"] for v in hv.values())}
        r = full[full.index >= pd.Timestamp(B122.SPEC["score_from"])].dropna()
        cs = CS.stress(r, CS.cost_from_rerun(r, full0.reindex(r.index)), rf, spy_ret)
        row = (cs.get("by_cost_multiple") or {}).get(f"{MARKS['costs']['multiple']:g}x") or {}
        out["steps"]["costs"] = {"text": CS.as_text(name, cs), "passes": bool((row.get("sharpe") or -9) >= MARKS["costs"]["sharpe_min"] and (row.get("excess_pa") or -9) > 0)}
        out["steps"]["dsr"] = {"dsr": base["dsr"], "trials": n_tr, "passes": bool((base["dsr"] or 0) >= MARKS["dsr"]["min"])}
        rg = base["regimes"]
        out["steps"]["regimes"] = {k: rg.get(k) for k in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "robust")} | {"passes": bool(rg.get("robust"))}
        nb = {}
        for nk, o in neighbours().items():
            sn = scored(book(e, rule, o))
            nb[nk] = {**{k: sn.get(k) for k in keys}, "down_beta": sn["regimes"].get("down_beta"), "robust": sn["regimes"].get("robust"),
                      "passes": bool((sn["recent_wf_sharpe"] or -9) >= MARKS["overlay"]["recent_min"] and sn["regimes"].get("robust")
                                    and (sn.get("recent_max_dd") or -9) >= MARKS["overlay"]["recent_max_dd_min"])}
        out["steps"]["overlay"] = {"neighbours": nb, "passes": all(v["passes"] for v in nb.values())}
        out["steps"]["drop"] = {"recent_max_dd": base.get("recent_max_dd"), "passes": bool((base.get("recent_max_dd") or -9) >= MARKS["drop"]["recent_max_dd_min"])}
        ew = base.get("equal_weight_recent_sharpe")
        out["steps"]["equal_weight"] = {"rsp_recent_sharpe": ew, "source": rsp_src, "passes": None if ew is None else bool(base["recent_wf_sharpe"] > ew)}
        done = [v["passes"] for v in out["steps"].values() if v["passes"] is not None]
        out["exam_passed"] = bool(done and all(done))
        out["failed_steps"] = [k for k, v in out["steps"].items() if v["passes"] is False]
        res["books"][name] = out
        series[name] = full
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"exam_fhfit_{k}.csv", header=True)
    print(json.dumps({"exam": "exam_fhfit", "fingerprint": fingerprint(), "dsr_trials": n_tr, "bar": bar, "rsp": rsp_src,
                      "result_sha256": RG.sha256_file(res_file), "provenance": prov.get("combined")}, default=str))
    for name, out in res["books"].items():
        print(f"BOOK {name} " + json.dumps({"rebuild_check": out["rebuild_check"], **out["book"]}, default=str))
        for k, v in out["steps"].items():
            print(f"{k.upper()} {name} " + json.dumps(v, default=str))
        print(f"VERDICT {name} " + json.dumps({"exam_passed": out["exam_passed"], "failed_steps": out["failed_steps"]}))


if __name__ == "__main__":
    main()
