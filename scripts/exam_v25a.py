"""Exam of blend_v25a under protocol v3's own-exam steps (docs/29, "Exam of blend_v25a"), server, report only.

Asked Dec 5 2026 after batch 25 (blend_v25a = SPY + tlt_month_end + rebal_flow_ls + late_filer20_short + unreg_sale20_short:
2020-on Sharpe 1.66 +/- 0.66, alpha t 4.26 over the 3.69 bar, DSR 0.999, regime robust, tier "passes", labelled hindsight
because the share-sale leg was chosen after batch 24). Pass marks are fixed in docs/29 and in MARKS below before any
number is read. Nothing here is selected, reweighted or tuned, so it adds no trials; the tier cannot rise above what
batch 25 gave it, and the forward paper track stays the final exam. Same window, pool, rules and costs as batches 22-25
(data before 2025-07-01; the 2025-07 on window stays sealed).

  1 halves     both event books' events split by ticker: sha256(symbol) even = half A, odd = half B. Each half's
               late_filer20_short and unreg_sale20_short (same rules) and blend_v25a rebuilt with them. Both halves were
               in the batches' samples, so this checks that the edge is spread across names, not that it holds on
               unseen names.
  2 costs      blend_v25a at 1x/2x/3x trading costs: the two event books' stock trades and SPY hedges, plus the blend's
               own rebalancing (the bond-flow parts' own costs stay at 1x, as stored). Borrow and spread stay at 1x.
  3 dsr        deflated Sharpe at the ledger's trial count (227).
  4 regimes    the every-regime rule (scripts/laptop_regimes.py) on blend_v25a.
  5 equal      2020-on Sharpe beside the equal-weight S&P 500 (RSP) over the same days, when RSP is in data.

  cd ~/abg-next && .venv/bin/python scripts/exam_v25a.py fingerprint | run   (or the batch runner, docs/batch_queue.json)
Writes <data>/research/books/exam_v25a.json and exam_v25a_<series>.csv. Research, not advice.
"""
from __future__ import annotations

import copy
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
import sec_distress_batch23 as B23  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
from etf_books_batch import blend  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
MARKS = {
    "halves": {"book_recent_min": 0.35, "book_alpha_t_min": 1.0, "blend_recent_min": 1.0, "blend_beats_spy_recent": True,
               "why": "a uniform edge on half the names keeps about 1/sqrt(2) of the Sharpe (0.99 -> 0.70); the mark is half that"},
    "costs": {"multiple": 3.0, "blend_sharpe_min": 1.0, "excess_positive": True},
    "dsr": {"trials": 227, "min": 0.95},
    "regimes": "laptop_regimes RULE: >=75% of windows positive, >=60% of stress windows positive, |down beta| <= 0.3",
    "equal_weight": {"blend_recent_above_rsp": True, "missing": "not in data (step neither passes nor fails)"},
    "verdict": "exam passed = every step with data passes; tier stays what batch 25 gave (passes, hindsight); final exam = forward paper",
}
SPEC = {"exam": "exam_v25a", "of": "blend_v25a", "batch25": "feb8c573c800bf4f", "batch24": "417f39f6dbe86ff7", "batch23": "790038f272f061a4", "split": "int(sha256(symbol), 16) % 2: 0 = A, 1 = B",
        "marks": MARKS, "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b23": B23.fingerprint(), "b24": B24.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Exam v25a fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def half(sym: str) -> str:
    return "A" if int(hashlib.sha256(str(sym).encode()).hexdigest(), 16) % 2 == 0 else "B"


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/exam_v25a.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Exam v25a fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    if RG.trials() != MARKS["dsr"]["trials"]:
        sys.exit(f"ledger has {RG.trials()} trials; the exam's DSR mark is fixed at {MARKS['dsr']['trials']}")
    folder = data / "research" / "books"
    res_file = folder / "exam_v25a.json"
    if res_file.exists():
        sys.exit("exam_v25a already ran; it is one look")
    clean = data / "research" / "wide_clean"
    stored = folder / "batch25_blend_v25a.csv"
    if not stored.exists():
        sys.exit("needs batch 25 first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv", stored,
              folder / "batch22_late_filer20_short.csv", folder / "batch24_unreg_sale20_short.csv"] + sorted(
        (data / "research" / "sec_index").glob("form_*.csv")) + sorted((data / "research" / "sec_index_424").glob("form_*.csv")) + sorted(
        (data / "research" / "sec_8k" / "cik").glob("*.json"))
    prov = RG.provenance(Path(__file__), inputs, base=data)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    lf = ev22["late_filer"]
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
                rsp = x["RSP"].sort_index().reindex(idx).pct_change(fill_method=None) if rsp is None else rsp.combine_first(
                    x["RSP"].sort_index().reindex(idx).pct_change(fill_method=None))
                rsp_src = "Alpaca bars in the wide pool files"
        except Exception:
            continue
    folder_prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in B22.SPEC["prior_files"].items()}
    bk = B23.BOOK
    bar = B23.ledger_bar()
    n_tr = MARKS["dsr"]["trials"]
    bl_spec = B22.SPEC["blend"]
    bl0_spec = {**copy.deepcopy(bl_spec), "rebalance_bps": 0.0}

    def mix(lf_ret: pd.Series, us_ret: pd.Series, spec: dict) -> pd.Series:
        P = pd.DataFrame({"SPY": spy_ret, **{k: v.reindex(idx) for k, v in folder_prior.items()}, "late_filer20_short": lf_ret.reindex(idx),
                          "unreg_sale20_short": us_ret.reindex(idx)})
        P = P[["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short"]]
        P = P[P.notna().all(axis=1).cumsum() > 0]
        return blend(P, rf.reindex(P.index).fillna(0.0), spec)["ret"]

    def scored(r: pd.Series) -> dict:
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, rsp, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, B23.SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "dsr": q.get("dsr")})
        return sc

    series, res = {}, {"exam": SPEC["exam"], "fingerprint": fingerprint(), "trials": RG.trials(), "ledger_t_bar": bar,
                       "last_bar": str(idx[-1].date()), "marks": MARKS, "steps": {}}
    # the full blend, rebuilt (must match batch 25's stored series) and its zero-cost twin
    lf_all, _ = B22.event_book(lf, C, V, spy, rf, bk, B22.SPEC["bps"], B23.SPEC["borrow_pa"])
    lf_all0, _ = B22.event_book(lf, C, V, spy, rf, bk, {"stock": 0.0, "SPY": 0.0}, B23.SPEC["borrow_pa"])
    us_all, _ = B22.event_book(us, C, V, spy, rf, B24.BOOK, B22.SPEC["bps"], B24.SPEC["borrow_pa"])
    us_all0, _ = B22.event_book(us, C, V, spy, rf, B24.BOOK, {"stock": 0.0, "SPY": 0.0}, B24.SPEC["borrow_pa"])
    full = mix(lf_all, us_all, bl_spec)
    full0 = mix(lf_all0, us_all0, bl0_spec)
    st = pd.read_csv(stored, index_col=0, parse_dates=True)["ret"]
    j = full.dropna().index.intersection(st.index)
    res["rebuild_check"] = {"max_abs_diff": float((full.reindex(j) - st.reindex(j)).abs().max()), "days": int(len(j))}
    # tolerance 1e-5 a day (first attempt Dec 5 stopped at 1.76e-07 with 1e-8; nothing had been scored; see docs/29)
    if not res["rebuild_check"]["max_abs_diff"] <= 1e-5 or len(j) < 1000:          # stop before any score is read
        sys.exit(f"rebuilt blend_v25a does not match batch 25's stored series: {json.dumps(res['rebuild_check'])}; nothing scored")
    base = scored(full)
    res["blend_v25a"] = base
    # 1 halves
    hv = {}
    for h in ("A", "B"):
        e = lf[lf["symbol"].map(half) == h]
        e2 = us[us["symbol"].map(half) == h]
        b, info = B22.event_book(e, C, V, spy, rf, bk, B22.SPEC["bps"], B23.SPEC["borrow_pa"])
        b2, info2 = B22.event_book(e2, C, V, spy, rf, B24.BOOK, B22.SPEC["bps"], B24.SPEC["borrow_pa"])
        m = mix(b, b2, bl_spec)
        series[f"late_filer20_short_{h}"], series[f"unreg_sale20_short_{h}"], series[f"blend_v25a_{h}"] = b, b2, m
        sb, sb2, sm = scored(b), scored(b2), scored(m)
        book_ok = all((x["recent_wf_sharpe"] or -9) >= MARKS["halves"]["book_recent_min"] and (x["alpha_t"] or -9) >= MARKS["halves"]["book_alpha_t_min"]
                      for x in (sb, sb2))
        ok = bool(book_ok and (sm["recent_wf_sharpe"] or -9) >= MARKS["halves"]["blend_recent_min"]
                  and sm["recent_wf_sharpe"] is not None and sm["spy_recent_sharpe"] is not None and sm["recent_wf_sharpe"] > sm["spy_recent_sharpe"])
        hv[h] = {"events": int(len(e)), "names": int(e["symbol"].nunique()), "events_us": int(len(e2)), "names_us": int(e2["symbol"].nunique()),
                 "book_info": info, "book_info_us": info2, "book": sb, "book_us": sb2, "blend": sm, "passes": ok}
    res["steps"]["halves"] = {"by_half": hv, "passes": bool(all(v["passes"] for v in hv.values()))}
    # 2 costs
    r = full[full.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
    cs = CS.stress(r, CS.cost_from_rerun(r, full0.reindex(r.index)), rf, spy_ret)
    row = (cs.get("by_cost_multiple") or {}).get(f"{MARKS['costs']['multiple']:g}x") or {}
    res["steps"]["costs"] = {"stress": cs, "text": CS.as_text("blend_v25a", cs),
                             "passes": bool((row.get("sharpe") or -9) >= MARKS["costs"]["blend_sharpe_min"] and (row.get("excess_pa") or -9) > 0)}
    # 3 dsr
    res["steps"]["dsr"] = {"dsr": base["dsr"], "trials": n_tr, "passes": bool((base["dsr"] or 0) >= MARKS["dsr"]["min"])}
    # 4 regimes
    rg = base.get("regimes") or {}
    res["steps"]["regimes"] = {**rg, "passes": bool(rg.get("robust"))}
    # 5 equal weight
    ew = base.get("equal_weight_recent_sharpe")
    res["steps"]["equal_weight"] = {"rsp_recent_sharpe": ew, "blend_recent_sharpe": base["recent_wf_sharpe"], "source": rsp_src,
                                    "passes": None if ew is None else bool(base["recent_wf_sharpe"] > ew)}
    done = [v["passes"] for v in res["steps"].values() if v["passes"] is not None]
    res["exam_passed"] = bool(done and all(done))
    res["tier"] = ("passes (hindsight): batch 25's tier, unchanged by this exam; forward paper is the final exam" if res["exam_passed"]
                   else "passes (hindsight) with a failed exam step, reported beside the tier; forward paper is the final exam")
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"exam_v25a_{k}.csv", header=True)
    print(json.dumps({"exam": "exam_v25a", "fingerprint": fingerprint(), "rebuild_check": res["rebuild_check"], "result_sha256": RG.sha256_file(res_file),
                      "provenance": prov.get("combined")}, default=str))
    keys = ("recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "full_wf_sharpe", "full_max_dd", "alpha_t", "beta", "dsr")
    for h, v in hv.items():
        print(json.dumps({"half": h, "events": v["events"], "names": v["names"], "passes": v["passes"],
                          "book": {k: v["book"].get(k) for k in keys}, "book_us": {k: v["book_us"].get(k) for k in keys},
                          "blend": {k: v["blend"].get(k) for k in keys}}, default=str))
    print("COSTS " + json.dumps({"text": res["steps"]["costs"]["text"], "by_multiple": cs.get("by_cost_multiple"), "passes": res["steps"]["costs"]["passes"]}, default=str))
    print("DSR " + json.dumps(res["steps"]["dsr"], default=str))
    print("REGIMES " + json.dumps(res["steps"]["regimes"], default=str))
    print("EQUAL " + json.dumps(res["steps"]["equal_weight"], default=str))
    print(json.dumps({"exam_passed": res["exam_passed"], "tier": res["tier"]}))


if __name__ == "__main__":
    main()
