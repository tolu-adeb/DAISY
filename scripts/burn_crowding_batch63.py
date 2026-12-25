"""Batch 63: the diversified supply and crowding count books counting only cash-burning issuers (protocol v3.3 rules,
v3.4 sample; variants of batches 55 and 56).

Batch 62 found the Form D and 8-K 3.02 shorts earn their return at issuers whose latest 10-K/10-Q showed a net loss and
negative operating cash flow (burning), and nothing at the rest. The diversified track (batches 54-57) counts those
same supply events per name over 126 sessions and shorts dozens of names a month; its best clean result was
supply6_weighted_short 1.13 (batch 55) and, with FINRA short-selling bursts added, crowd_weighted_short 1.25 (batch 56),
both kept, both failing the deflated-Sharpe bar. This batch asks whether counting only burning issuers' supply events
sharpens those broad books. Rules fixed here before any return is read; engine, filters and costs exactly as batch 56:
  supply6_burn_weighted_short    batch 55's supply6_weighted_short (>= 2 supply events in 126 sessions, weights by count,
                                 SPY long) counting only events at burning issuers
  supply6_noburn_weighted_short  the same counting only events at issuers with a filing in reach that are not burning
  crowd_burn_weighted_short      batch 56's crowd_weighted_short (score = supply + 2 x bursts, >= 2, weights by score)
                                 with the burn-only supply count; bursts unchanged
Events with no filing in reach (none filed in the 400 days before the event) are counted in neither half. State source
and rule: scripts/burn_state_batch62.py (research/sec_xbrl/filings_batch43.csv, first-reported values, filed date).
References, 0 trials: the stored series of batch55_supply6_weighted_short and batch56_crowd_weighted_short, scored on
the same days; each variant prints its correlation with its parent. Every result is a "(variant)". A variant earns an
exam if it reaches the passes tier or reads above its parent by more than one standard error; otherwise the parents
stand. Under 30 shorts a month (median) or 252 sessions reads "not in data" and the trial counts. Three trials, ledger
377 -> 380 (the futures thread's batch 67 runs first).

  cd ~/abg-next && .venv/bin/python scripts/burn_crowding_batch63.py fingerprint | run   (or the batch runner; no fetch)
Writes research/books/batch63.json and batch63_<book>.csv. Research, not advice.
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
import burn_state_batch62 as B62  # noqa: E402
import cost_stress as CS  # noqa: E402
import crowding_batch56 as B56  # noqa: E402
import edge_stats as ES  # noqa: E402
import finra_shvol_batch42 as B42  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
from etf_books_batch import period_end  # noqa: E402
from supply_rank_batch54 import book_returns, event_counts  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch63", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "base": "batch56 engine, filters and burst rule; batch62 burn state (NI < 0 and OCF < 0 in the latest filing <= event, <= 400 days)",
    "supply_events": ["form_d", "unregistered_sale (8-K 3.02)", "late_filer (NT 10-K/10-Q)"],
    "filters": B56.SPEC["filters"], "engine": B56.SPEC["engine"], "burst_rule": B56.SPEC["burst_rule"],
    "books": {"supply6_burn_weighted_short": {"supply": "burn", "supply_w": 1.0, "burst_w": 0.0, "min_score": 2.0, "weight": "score", "both": False, "parent": "supply6_weighted_short"},
              "supply6_noburn_weighted_short": {"supply": "noburn", "supply_w": 1.0, "burst_w": 0.0, "min_score": 2.0, "weight": "score", "both": False, "parent": "supply6_weighted_short"},
              "crowd_burn_weighted_short": {"supply": "burn", "supply_w": 1.0, "burst_w": 2.0, "min_score": 2.0, "weight": "score", "both": False, "parent": "crowd_weighted_short"}},
    "references": {"supply6_weighted_short": "batch55_supply6_weighted_short.csv", "crowd_weighted_short": "batch56_crowd_weighted_short.csv"},
    "exam_rule": "passes tier, or above the parent by more than one SE", "hedge": "SPY", "blends": {}, "hindsight": [], "variants": True,
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 377, "this_batch": 3, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b56": B56.fingerprint(), "b62": B62.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 63 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/burn_crowding_batch63.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 63 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch63", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch63.json"
    if res_file.exists():
        sys.exit("batch 63 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    refs = {k: folder / v for k, v in SPEC["references"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl] + list(refs.values())
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    shv = sorted((data / "research" / "finra_shvol").glob("*.csv"))
    if not shv:
        sys.exit("needs batch 42/56's FINRA store (research/finra_shvol)")
    prov = RG.provenance(Path(__file__), need + shv[-5:], base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    E = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy_ret = E["SPY"].pct_change(fill_method=None)
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    cik_of = {sym: int(v["cik"]) for sym, v in sic.items() if sym in kept and v and v.get("cik")}
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    supply = pd.concat([ev30["form_d"][["symbol", "date"]], ev24["unregistered_sale"][["symbol", "date"]], ev22["late_filer"][["symbol", "date"]]], ignore_index=True)
    supply["date"] = pd.to_datetime(supply["date"])
    supply = supply[supply["date"] <= end].drop_duplicates(["symbol", "date"])
    F = pd.read_csv(xbrl, low_memory=False)
    states, state_rep = B62.burn_state(supply, F, cik_of)
    S_, T_, rep_shv = B42.load_shvol(data, C)
    bev, rep_b = B42.all_events(S_, T_, C, V)
    bursts = bev["sv_spike"][["symbol", "date"]].copy()
    bursts = bursts[bursts["date"] <= end]
    f, en = SPEC["filters"], SPEC["engine"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    cols = C.columns.append(pd.Index(["SPY"]))
    elig = ((B22.quoted_frame(C) >= f["min_price"]) & (dv >= f["min_dollar_volume"])).reindex(columns=cols).fillna(False)
    R = pd.concat([C, E[["SPY"]]], axis=1).pct_change(fill_method=None)
    bps_col = pd.Series({c: (en["bps"]["etf"] if c == "SPY" else en["bps"]["stock"]) for c in cols})
    borrow_col = pd.Series({c: (0.0 if c == "SPY" else en["borrow_pa"]) for c in cols})
    reb = period_end(idx, en["rebalance"])
    sup = {st: event_counts(states[states["state"] == st][["symbol", "date"]], idx, C.columns, en["window"]).reindex(columns=cols).fillna(0.0)
           for st in ("burn", "noburn")}
    bur = event_counts(bursts, idx, C.columns, en["window"]).reindex(columns=cols).fillna(0.0)
    ref_series = {k: pd.read_csv(p, index_col=0, parse_dates=True)["ret"] for k, p in refs.items()}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    info = {"states": state_rep, "shvol": rep_shv, "bursts": rep_b.get("sv_spike"), "supply_events": int(len(supply)), "last_bar": str(idx[-1].date()),
            "eligible_names_median": float(elig[reb].sum(axis=1).median())}
    books, books0, thin, parent_corr = {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        score = b["supply_w"] * sup[b["supply"]] + b["burst_w"] * bur
        W, inf = B56.weights(score, elig, reb, b, cols, None, None)
        net, gross = book_returns(W, R, rf, bps_col, borrow_col, en["vol_target_pa"], en["vol_window"], en["gross_cap"])
        books[k], books0[k] = net, gross
        pc = round(float(net.corr(ref_series[b["parent"]].reindex(net.index))), 3) if len(net) else None
        parent_corr[k] = pc
        info[k] = {**inf, "parent": b["parent"], "corr_with_parent": pc}
        thin[k] = inf["short_names_median"] < f["min_short_names"] or len(net) < 252
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "info": info, "parent_corr": parent_corr, "results": {}, "references": {}, "regimes": {}}

    def score_one(k: str, r: pd.Series, trial: bool) -> dict:
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        if len(r) < 252:
            return {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": not trial}
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in books0:
            sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        rec = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rec.groupby(rec.index.year):
            up, dn = float(g[g > 0].sum()), float(-g[g < 0].sum())
            yr[int(y)] = round(up / dn, 3) if dn > 0 else None
        vals = [v for v in yr.values() if v is not None]
        sc["pf_by_year_recent"], sc["pf_year_mean"], sc["pf_year_worst"] = yr, (round(sum(vals) / len(vals), 3) if vals else None), (min(vals) if vals else None)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        tier = ("not in data" if (trial and thin.get(k)) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        sc["tier_v33"] = tier + (" (variant)" if trial else " (reference, no trial)")
        sc["hindsight"] = not trial            # a reference rerun of a book already on the ledger is never a new pass
        if trial and thin.get(k):
            sc["why"] = f"too few names or sessions: {info[k]}"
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
        v.dropna().rename("ret").to_csv(folder / f"batch63_{k}.csv", header=True)
    row = RG.record(name="batch63", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 63: supply and crowding count books counting only cash-burning issuers (variants of batches 55-56); sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("INFO " + json.dumps(info, default=str))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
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
