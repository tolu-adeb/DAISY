"""Exam of formd20_short under protocol v3's own-exam steps (docs/29, "Exam of formd20_short"), server, report only.

Asked Dec 6 2026 after batch 30 (formd20_short = short a clean-pool company for 20 sessions after its Form D exempt-offering
notice, SPY-hedged: 2020-on walk-forward Sharpe 1.51 +/- 0.63, 17.2%/yr vs SPY 14.4%, monthly PF 3.45 vs 1.80, worst drop
-13.5%, alpha t 3.84 over the 3.714 bar, DSR 0.989, regime robust, tier "passes" with no hindsight label). Pass marks are
fixed in docs/29 and in MARKS below before any number is read. Nothing here is selected, reweighted or tuned, so it adds
no trials; the tier cannot rise above what batch 30 gave it, and the forward paper track stays the final exam. Same
window, pool, rules and costs as batch 30 (data before 2025-07-01; the 2025-07 on window stays sealed).

  1 halves     Form D events split by ticker: sha256(symbol) even = half A, odd = half B; formd20_short rebuilt on each.
               Both halves were in batch 30's sample, so this checks that the edge is spread across names, not that it
               holds on unseen names.
  2 costs      formd20_short at 1x/2x/3x trading costs (stock trades and SPY hedges; borrow and spread stay at 1x).
  3 dsr        deflated Sharpe at the ledger's trial count when the exam runs (245 or more; a higher count is stricter).
  4 regimes    the every-regime rule (scripts/laptop_regimes.py).
  5 overlap    is this the 8-K 3.02 book (unreg_sale20_short, batch 24) read from another filing? Share of Form D events
               with an 8-K 3.02 event for the same company within +/- 10 calendar days; daily return correlation since
               2020 with unreg_sale20_short and late_filer20_short; and formd20_short rebuilt on the Form D events that
               have NO 8-K 3.02 within +/- 10 days (the ex-overlap book). The ex-overlap book is a diagnostic, not a
               strategy: it is not stored under a strategy name and cannot be picked later without a new trial.
  6 equal      2020-on Sharpe beside the equal-weight S&P 500 (RSP) over the same days, when RSP is in data.

  cd ~/abg-next && .venv/bin/python scripts/exam_formd.py fingerprint | run   (or the batch runner, docs/batch_queue.json)
Writes <data>/research/books/exam_formd.json and exam_formd_<series>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
MARKS = {
    "halves": {"book_recent_min": 0.35, "book_alpha_t_min": 1.0,
               "why": "a uniform edge on half the names keeps about 1/sqrt(2) of the Sharpe (1.51 -> 1.07); the mark is a third of that"},
    "costs": {"multiple": 3.0, "sharpe_min": 1.0, "excess_positive": True},
    "dsr": {"trials_min": 245, "min": 0.95, "note": "trials = the ledger count when the exam runs, never below 245"},
    "regimes": "laptop_regimes RULE: >=75% of windows positive, >=60% of stress windows positive, |down beta| <= 0.3",
    "overlap": {"window_days": 10, "corr_max_vs_unreg_sale": 0.70, "ex_overlap_recent_min": 0.35, "ex_overlap_alpha_t_min": 1.0,
                "why": "if the Form D book is only the 8-K 3.02 book again, its ex-overlap remainder has no edge and the two move together"},
    "equal_weight": {"recent_above_rsp": True, "missing": "not in data (step neither passes nor fails)"},
    "verdict": "exam passed = every step with data passes; tier stays what batch 30 gave (passes); final exam = forward paper",
}
SPEC = {"exam": "exam_formd", "of": "formd20_short", "batch30": "0ec72944fb412aa1", "split": "int(sha256(symbol), 16) % 2: 0 = A, 1 = B",
        "marks": MARKS, "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Exam formd fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def half(sym: str) -> str:
    return "A" if int(hashlib.sha256(str(sym).encode()).hexdigest(), 16) % 2 == 0 else "B"


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/exam_formd.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"exam": SPEC["exam"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    import laptop_batch19 as B19
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Exam formd fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    n_tr = max(MARKS["dsr"]["trials_min"], RG.trials())
    folder = data / "research" / "books"
    res_file = folder / "exam_formd.json"
    if res_file.exists():
        sys.exit("exam_formd already ran; it is one look")
    clean = data / "research" / "wide_clean"
    stored = folder / "batch30_formd20_short.csv"
    others = {"unreg_sale20_short": folder / "batch24_unreg_sale20_short.csv", "late_filer20_short": folder / "batch22_late_filer20_short.csv"}
    if not stored.exists() or not all(f.exists() for f in others.values()):
        sys.exit("needs batches 22, 24 and 30 first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv", stored, *others.values()] + sorted(
        (data / "research" / "sec_index_supply").glob("form_*.csv")) + sorted((data / "research" / "sec_8k" / "cik").glob("*.json"))
    prov = RG.provenance(Path(__file__), inputs, base=data)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ev30, _ = B30.all_events(data, sic, kept)
    fd = ev30["form_d"].drop_duplicates(["symbol", "date"]).sort_values("date")
    ev24, _ = B24.all_events(data, sic, kept)
    us = ev24["unregistered_sale"].drop_duplicates(["symbol", "date"]).sort_values("date")
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    rsp, rsp_src = None, "not in data"
    for src in (data / "research" / "wide" / "close.pkl", data / "research" / "stock6" / "close_extra.pkl"):
        try:
            x = pd.read_pickle(src)
            if "RSP" in x.columns and x["RSP"].notna().sum() > 252:
                r_ = x["RSP"].sort_index().reindex(idx).pct_change(fill_method=None)
                rsp = r_ if rsp is None else rsp.combine_first(r_)
                rsp_src = "Alpaca bars in the wide pool files"
        except Exception:
            continue
    rule, bps, borrow = B30.SPEC["books"]["formd20_short"]["rule"], B22.SPEC["bps"], B30.SPEC["borrow_pa"]
    bar = B30.ledger_bar()

    def book(e: pd.DataFrame, zero: bool = False):
        return B22.event_book(e, C, V, spy, rf, rule, {"stock": 0.0, "SPY": 0.0} if zero else bps, borrow)

    def scored(r: pd.Series) -> dict:
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, rsp, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, B30.SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"), "dsr": q.get("dsr")})
        return sc

    series, res = {}, {"exam": SPEC["exam"], "fingerprint": fingerprint(), "trials": RG.trials(), "dsr_trials": n_tr, "ledger_t_bar": bar,
                       "last_bar": str(idx[-1].date()), "marks": MARKS, "steps": {}}
    full, info = book(fd)
    full0, _ = book(fd, zero=True)
    st = pd.read_csv(stored, index_col=0, parse_dates=True)["ret"]
    j = full.dropna().index.intersection(st.index)
    res["rebuild_check"] = {"max_abs_diff": float((full.reindex(j) - st.reindex(j)).abs().max()), "days": int(len(j))}
    if not res["rebuild_check"]["max_abs_diff"] <= 1e-5 or len(j) < 1000:          # stop before any score is read
        sys.exit(f"rebuilt formd20_short does not match batch 30's stored series: {json.dumps(res['rebuild_check'])}; nothing scored")
    base = scored(full)
    res["formd20_short"] = {**base, "info": info}
    # 1 halves
    hv = {}
    for h in ("A", "B"):
        e = fd[fd["symbol"].map(half) == h]
        b, inf = book(e)
        series[f"formd20_short_{h}"] = b
        sb = scored(b)
        ok = bool((sb["recent_wf_sharpe"] or -9) >= MARKS["halves"]["book_recent_min"] and (sb["alpha_t"] or -9) >= MARKS["halves"]["book_alpha_t_min"])
        hv[h] = {"events": int(len(e)), "names": int(e["symbol"].nunique()), "book_info": inf, "book": sb, "passes": ok}
    res["steps"]["halves"] = {"by_half": hv, "passes": bool(all(v["passes"] for v in hv.values()))}
    # 2 costs
    r = full[full.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
    cs = CS.stress(r, CS.cost_from_rerun(r, full0.reindex(r.index)), rf, spy_ret)
    row = (cs.get("by_cost_multiple") or {}).get(f"{MARKS['costs']['multiple']:g}x") or {}
    res["steps"]["costs"] = {"stress": cs, "text": CS.as_text("formd20_short", cs),
                             "passes": bool((row.get("sharpe") or -9) >= MARKS["costs"]["sharpe_min"] and (row.get("excess_pa") or -9) > 0)}
    # 3 dsr
    res["steps"]["dsr"] = {"dsr": base["dsr"], "trials": n_tr, "passes": bool((base["dsr"] or 0) >= MARKS["dsr"]["min"])}
    # 4 regimes
    rg = base.get("regimes") or {}
    res["steps"]["regimes"] = {**rg, "passes": bool(rg.get("robust"))}
    # 5 overlap with the 8-K 3.02 book and the late-filer book
    w = pd.Timedelta(days=MARKS["overlap"]["window_days"])
    us_by = {k: g["date"].sort_values().to_numpy() for k, g in us.groupby("symbol")}
    near = []
    for sym, d in zip(fd["symbol"], fd["date"]):
        arr = us_by.get(sym)
        near.append(bool(arr is not None and len(arr) and (abs(arr - d.to_datetime64()).min() <= w.to_timedelta64())))
    fd2 = fd.assign(near=near)
    ex = fd2[~fd2["near"]].drop(columns="near")
    exb, exi = book(ex)
    series["formd_ex_overlap_diag"] = exb
    sx = scored(exb)
    since = pd.Timestamp(B19.SPEC["recent_from"])
    corr = {}
    for k, f in others.items():
        o = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
        jj = pd.concat([full.rename("a"), o.rename("b")], axis=1).dropna()
        jj = jj[jj.index >= since]
        corr[k] = {"daily_corr_since_2020": float(jj["a"].corr(jj["b"])) if len(jj) > 100 else None, "days": int(len(jj))}
    share = float(fd2["near"].mean()) if len(fd2) else None
    c_us = corr["unreg_sale20_short"]["daily_corr_since_2020"]
    res["steps"]["overlap"] = {"form_d_events": int(len(fd2)), "with_8k_302_within_10d": int(fd2["near"].sum()), "share_overlapping": share,
                               "corr": corr, "ex_overlap_book": {"events": int(len(ex)), "names": int(ex["symbol"].nunique()), "info": exi, "score": sx},
                               "passes": bool(c_us is not None and c_us <= MARKS["overlap"]["corr_max_vs_unreg_sale"]
                                              and (sx["recent_wf_sharpe"] or -9) >= MARKS["overlap"]["ex_overlap_recent_min"]
                                              and (sx["alpha_t"] or -9) >= MARKS["overlap"]["ex_overlap_alpha_t_min"])}
    # 6 equal weight
    ew = base.get("equal_weight_recent_sharpe")
    res["steps"]["equal_weight"] = {"rsp_recent_sharpe": ew, "recent_sharpe": base["recent_wf_sharpe"], "source": rsp_src,
                                    "passes": None if ew is None else bool(base["recent_wf_sharpe"] > ew)}
    done = [v["passes"] for v in res["steps"].values() if v["passes"] is not None]
    res["exam_passed"] = bool(done and all(done))
    res["tier"] = ("passes: batch 30's tier, unchanged by this exam; forward paper is the final exam" if res["exam_passed"]
                   else "passes with a failed exam step, reported beside the tier; forward paper is the final exam")
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"exam_formd_{k}.csv", header=True)
    print(json.dumps({"exam": "exam_formd", "fingerprint": fingerprint(), "rebuild_check": res["rebuild_check"], "dsr_trials": n_tr,
                      "result_sha256": RG.sha256_file(res_file), "provenance": prov.get("combined")}, default=str))
    keys = ("recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "pf_monthly_recent", "recent_max_dd", "full_wf_sharpe", "alpha_t", "beta", "dsr")
    for h, v in hv.items():
        print(json.dumps({"half": h, "events": v["events"], "names": v["names"], "passes": v["passes"], "book": {k: v["book"].get(k) for k in keys}}, default=str))
    print("COSTS " + json.dumps({"text": res["steps"]["costs"]["text"], "by_multiple": cs.get("by_cost_multiple"), "passes": res["steps"]["costs"]["passes"]}, default=str))
    print("DSR " + json.dumps(res["steps"]["dsr"], default=str))
    print("REGIMES " + json.dumps(res["steps"]["regimes"], default=str))
    ov = res["steps"]["overlap"]
    print("OVERLAP " + json.dumps({**{k: ov[k] for k in ("form_d_events", "with_8k_302_within_10d", "share_overlapping", "corr", "passes")},
                                   "ex_overlap_book": {"events": ov["ex_overlap_book"]["events"], "names": ov["ex_overlap_book"]["names"],
                                                       **{k: sx.get(k) for k in keys}}}, default=str))
    print("EQUAL " + json.dumps(res["steps"]["equal_weight"], default=str))
    print(json.dumps({"exam_passed": res["exam_passed"], "tier": res["tier"]}))


if __name__ == "__main__":
    main()
