"""Exam of batch 102's two down-month-hedged short books (server, report only, 0 trials).

Batch 102 (Dec 8 2026) added a SPY overlay of minus each book's own beta in SPY-down months (36 completed months, at
least 12 down months, held through the next month) to two sized-up Form D shorts; both reached the passes tier,
pre-registered, no hindsight: formd_fastburn20_short_x3_dfit 1.83 and formd_hungry20_short_x2_dfit 1.80. By the rule
written before batch 102 ran they earn an exam. The parents' selection steps (state neighbours, remainder) were passed in
exam_fastburn and exam_hungry; this exam reads what the size and the overlay change. Marks fixed in docs/29 and in MARKS
before any number is read; one look; nothing is tuned. Both books are rebuilt first and must match batch 102's stored
series within 1e-5 or nothing is scored.
Steps:
  1 halves      events split by ticker (sha256 even/odd); each half's book rebuilt and given its own overlay.
  2 costs       1x/2x/3x trading costs (borrow and spread at 1x); the overlay pays its 0.75 bps at every multiple's scale.
  3 dsr         deflated Sharpe at the ledger count when the exam runs (467 or more).
  4 regimes     the every-regime rule (scripts/laptop_regimes.py).
  5 overlay     the overlay's neighbours, all pre-set: 24 and 48 months instead of 36; 8 and 16 down months minimum
                instead of 12. Each must keep a 2020-on Sharpe >= 1.2 AND pass the regime rule: a hedge that only works at
                one setting is a fitted hedge.
  6 drop        2020-on worst drop no worse than -20%.
  7 equal       2020-on Sharpe beside RSP over the same days, when RSP is in data.
Verdict: exam passed = every step with data passes; tier stays what batch 102 gave; forward paper is the final exam
(needs Toluwani's yes).

  cd ~/abg-next && .venv/bin/python scripts/exam_dfit.py fingerprint | run | selftest   (or the batch runner)
Writes <data>/research/books/exam_dfit.json and exam_dfit_<series>.csv. Research, not advice.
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
import downside_fit_batch102 as B102  # noqa: E402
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
    "dsr": {"trials_min": 467, "min": 0.95},
    "regimes": "laptop_regimes RULE: >=75% of windows positive, >=60% of stress windows positive, |down beta| <= 0.3",
    "overlay": {"neighbours": {"m24": {"months": 24}, "m48": {"months": 48}, "d8": {"min_down_months": 8}, "d16": {"min_down_months": 16}},
                "recent_min": 1.2, "regimes_robust": True},
    "drop": {"recent_max_dd_min": -0.20},
    "equal_weight": {"recent_above_rsp": True, "missing": "not in data (step neither passes nor fails)"},
    "verdict": "exam passed = every step with data passes; tier stays what batch 102 gave; forward paper is the final exam",
}
SPEC = {"exam": "exam_dfit", "of": list(B102.SPEC["books"]), "batch102": "e7f51dfffd06e0a9", "marks": MARKS, "report_only": True, "trials_added": 0,
        "sample_end": S26.SAMPLE_END, "pool": S26.POOL}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b102": B102.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Exam dfit fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def neighbours() -> dict[str, dict]:
    return {k: {**B102.OVERLAY, **v} for k, v in MARKS["overlay"]["neighbours"].items()}


def selftest() -> None:
    nb = neighbours()
    assert set(nb) == {"m24", "m48", "d8", "d16"} and nb["m24"]["months"] == 24 and nb["m24"]["min_down_months"] == 12
    assert nb["d16"]["months"] == 36 and nb["d16"]["min_down_months"] == 16 and all(v["bps"] == 0.75 for v in nb.values())
    assert XF.half("AAPL") in ("A", "B") and XF.half("AAPL") == XF.half("AAPL")
    assert SPEC["batch102"] == B102.fingerprint(), "batch 102 changed after registration"
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/exam_dfit.py fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Exam dfit fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    n_tr = max(MARKS["dsr"]["trials_min"], RG.trials())
    bar = NormalDist().inv_cdf(1 - 0.05 / (2 * n_tr))
    folder = data / "research" / "books"
    res_file = folder / "exam_dfit.json"
    if res_file.exists():
        sys.exit("exam_dfit already ran; it is one look")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl]
    need += [folder / f"batch102_{k}.csv" for k in B102.SPEC["books"]]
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
    events = {"formd_fastburn20_short_x3_dfit": j[j["speed"] == "fast"][["symbol", "date"]].sort_values("date"),
              "formd_hungry20_short_x2_dfit": formd[formd["burn"] | formd["repeat"]][["symbol", "date"]].sort_values("date")}
    bps, borrow = B22.SPEC["bps"], B102.SPEC["borrow_pa"]

    def book(e: pd.DataFrame, rule: dict, o: dict = B102.OVERLAY, zero: bool = False) -> pd.Series:
        r, _ = B22.event_book(e, C, V, spy, rf, rule, {"stock": 0.0, "SPY": 0.0} if zero else bps, borrow)
        return B102.overlay(r, spy_ret, rf, {**o, "bps": 0.0} if zero else o)[0]

    def scored(r: pd.Series) -> dict:
        r = r[r.index >= pd.Timestamp(B102.SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, rsp, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, B102.SPEC["trial_sharpe_sd_pa"])
        sc.update({"alpha_t": a.get("alpha_t"), "beta": a.get("beta"), "dsr": q.get("dsr"), "regimes": regime_score(r, rf, spy_ret)})
        return sc

    keys = ("recent_wf_sharpe", "recent_wf_se", "recent_cagr", "pf_monthly_recent", "recent_max_dd", "full_wf_sharpe", "alpha_t", "beta", "dsr")
    res = {"exam": SPEC["exam"], "fingerprint": fingerprint(), "trials": RG.trials(), "dsr_trials": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "marks": MARKS, "rsp_source": rsp_src, "books": {}}
    series = {}
    for name, b in B102.SPEC["books"].items():
        e, rule, out = events[name], b["rule"], {"steps": {}}
        full, full0 = book(e, rule), book(e, rule, zero=True)
        st = pd.read_csv(folder / f"batch102_{name}.csv", index_col=0, parse_dates=True)["ret"]
        jj = full.dropna().index.intersection(st.index)
        out["rebuild_check"] = {"max_abs_diff": float((full.reindex(jj) - st.reindex(jj)).abs().max()), "days": int(len(jj))}
        if not out["rebuild_check"]["max_abs_diff"] <= 1e-5 or len(jj) < 1000:
            sys.exit(f"rebuilt {name} does not match batch 102's stored series: {json.dumps(out['rebuild_check'])}; nothing scored")
        base = scored(full)
        out["book"] = {k: base.get(k) for k in keys}
        hv = {}
        for h in ("A", "B"):
            sb = scored(book(e[e["symbol"].map(XF.half) == h], rule))
            hv[h] = {**{k: sb.get(k) for k in keys}, "passes": bool((sb["recent_wf_sharpe"] or -9) >= MARKS["halves"]["book_recent_min"]
                                                                  and (sb["alpha_t"] or -9) >= MARKS["halves"]["book_alpha_t_min"])}
        out["steps"]["halves"] = {"by_half": hv, "passes": all(v["passes"] for v in hv.values())}
        r = full[full.index >= pd.Timestamp(B102.SPEC["score_from"])].dropna()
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
                      "passes": bool((sn["recent_wf_sharpe"] or -9) >= MARKS["overlay"]["recent_min"] and sn["regimes"].get("robust"))}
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
        v.dropna().rename("ret").to_csv(folder / f"exam_dfit_{k}.csv", header=True)
    print(json.dumps({"exam": "exam_dfit", "fingerprint": fingerprint(), "dsr_trials": n_tr, "bar": bar, "rsp": rsp_src,
                      "result_sha256": RG.sha256_file(res_file), "provenance": prov.get("combined")}, default=str))
    for name, out in res["books"].items():
        print(f"BOOK {name} " + json.dumps({"rebuild_check": out["rebuild_check"], **out["book"]}, default=str))
        for k, v in out["steps"].items():
            print(f"{k.upper()} {name} " + json.dumps(v, default=str))
        print(f"VERDICT {name} " + json.dumps({"exam_passed": out["exam_passed"], "failed_steps": out["failed_steps"]}))


if __name__ == "__main__":
    main()
