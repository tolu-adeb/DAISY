"""Batch 72: can the repeat 8-K share-sale short lose its -25% drop, and what the repeat leg does in the mix (server,
protocol v3.3 rules, v3.4 sample, auto queue). Registered first; three trials, ledger 400 -> 403.

Batch 71 found that an 8-K item 3.02 (unregistered sale) by an issuer with another 3.02 in the previous 365 days
(unreg_repeat20_short) reads 1.59 with 31% a year, regime robust, alpha t 4.58 over the bar and DSR 0.99, and misses a
pass only on the pass tier's -20% drop guard (its worst 2020-on drop is -25%, the 2020-21 squeeze, as the parent's -31%).
Three pre-set questions:
  unreg_repeat10_short (variant)       the same events held 10 sessions instead of 20: half the exposure to a squeeze,
                                       half the holding of the drift. Parent unreg_repeat20_short.
  unreg_repeat_burn20_short (variant)  the same events kept only for cash burners (batch 62's state: net loss and negative
                                       operating cash flow in the latest 10-K/10-Q within 400 days). The burn filter cut the
                                       Form D book's drop from -13% to -9% (batch 62); unreg_burn20_short alone kept -31%.
                                       Parent unreg_repeat20_short.
  blend_v72 (HINDSIGHT)                blend_v32's parts with unreg_repeat20_short in place of unreg_sale20_short (SPY,
                                       tlt_month_end, rebal_flow_ls, late_filer20_short, unreg_repeat20_short,
                                       formd20_short), batch 3's blend rule. Hindsight: the leg was chosen after its
                                       result; never a clean pass. blend_v32 rebuilt on the same sample as the reference.
Rules as before: event books on the clean pool (scripts/sample26.py, to 2026-11-30), entry at the close of the first
session after the filing, 2% a position, gross cap 50%, SPY hedge, 10 bps a side, 5%/yr borrow; the mix pays 5 bps on
the weight moved at month ends. The repeat book is rebuilt here and must match batch 71's stored series (corr >= 0.95)
or nothing is scored; the mix parts are checked against their stored series the same way. References, 0 trials,
hindsight: true rows: unreg_repeat20_short (batch 71), unreg_sale20_short (batch 24), blend_v32 rebuilt. Variants earn
an exam if they reach the passes tier or beat their parent by more than one SE.
Expectations, written first: unreg_repeat10 1.2-1.6 with a drop of -12% to -20% (the squeeze hits a 10-day book too,
but half as hard; a pass needs both the drop and the return to hold); unreg_repeat_burn 1.3-1.7, drop -20% to -30%
(the burn state did not fix the parent's drop in batch 62, so likely still a fail); blend_v72 1.9-2.2 (v32 on this
sample reads 1.92; the repeat leg has 31%/yr against the plain leg's 18%, so the mix should move up; hindsight, and
the drop guard may bind).

  cd ~/abg-next && .venv/bin/python scripts/repeat_drop_batch72.py fingerprint | run   (or the batch runner; no fetch)
Writes research/books/batch72.json and batch72_<series>.csv. Research, not advice.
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
import burn_filters_batch65 as B65  # noqa: E402
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
import serial_raise_batch71 as B71  # noqa: E402
from etf_books_batch import SPEC as B3, blend, calendar_book, month_pos  # noqa: E402
from flow_batch5 import SPEC as B5, flow_weights, held_book  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
SHORT10 = {"hold": 10, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
V32 = ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "formd20_short"]
V72 = ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_repeat20_short", "formd20_short"]
SPEC = {
    "batch": "batch72", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "repeat_days": 365, "state": {"source": "research/sec_xbrl/filings_batch43.csv", "max_days": 400, "burning": "net_income < 0 and ocf < 0"},
    "books": {"unreg_repeat10_short": {"select": "repeat", "rule": SHORT10, "parent": "unreg_repeat20_short"},
              "unreg_repeat_burn20_short": {"select": "repeat_burn", "rule": SHORT20, "parent": "unreg_repeat20_short"}},
    "mixes": {"blend_v72": V72}, "reference_mix": {"blend_v32": V32}, "blend": B22.SPEC["blend"],
    "references": {"unreg_repeat20_short": "batch71_unreg_repeat20_short.csv", "unreg_sale20_short": "batch24_unreg_sale20_short.csv"},
    "stored_parts": {"formd20_short": "batch30_formd20_short.csv", "late_filer20_short": "batch22_late_filer20_short.csv",
                     "unreg_sale20_short": "batch24_unreg_sale20_short.csv", "unreg_repeat20_short": "batch71_unreg_repeat20_short.csv"},
    "rule": SHORT20, "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": ["blend_v72"], "variants": ["unreg_repeat10_short", "unreg_repeat_burn20_short"],
    "exam_rule": "passes tier, or (variants) above the parent by more than one SE", "batch71": "823695e5aa5ab3dd",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 400, "this_batch": 3, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b65": B65.fingerprint(), "b71": B71.fingerprint(), "b24": B24.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 72 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/repeat_drop_batch72.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 72 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch72", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch72.json"
    if res_file.exists():
        sys.exit("batch 72 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    stored = {k: folder / v for k, v in SPEC["stored_parts"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl] + list(stored.values())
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
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    F = pd.read_csv(xbrl, low_memory=False)

    def tidy(v: pd.DataFrame) -> pd.DataFrame:
        v = v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
        return v[v["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date").reset_index(drop=True)

    unreg = tidy(ev24["unregistered_sale"])
    unreg["repeat"] = B71.repeat_flag(unreg, SPEC["repeat_days"]).astype(bool)
    rep_ev = unreg[unreg["repeat"]][["symbol", "date"]]
    j, srep = B65.state_join(rep_ev, F, cik_of)
    burn_ev = j[j["state"] == "burn"][["symbol", "date"]].sort_values("date")
    state_rep = {"unregistered_sale": {"events": int(len(unreg)), "repeat": int(len(rep_ev))}, "repeat_state": srep}
    selected = {"unreg_repeat10_short": rep_ev, "unreg_repeat_burn20_short": burn_ev}
    # mix parts, rebuilt as batch 58 did
    parts: dict[str, pd.Series] = {"SPY": spy_ret}
    info = {}
    for k, e in {"late_filer20_short": tidy(ev22["late_filer"]), "unreg_sale20_short": unreg[["symbol", "date"]], "formd20_short": tidy(ev30["form_d"]),
                 "unreg_repeat20_short": rep_ev}.items():
        parts[k], info[k] = B22.event_book(e, C, V, spy, rf, SHORT20, B22.SPEC["bps"], SPEC["borrow_pa"])
    ret = EC.pct_change(fill_method=None)
    _, e_pos = month_pos(idx)
    parts["tlt_month_end"] = calendar_book(ret["TLT"], e_pos < B3["books"]["tlt_month_end"]["last_days"], rf, B3["bps"]["TLT"]).where(ret["TLT"].notna())
    W = flow_weights(EC[["SPY", "TLT"]], B5["books"]["rebal_flow_ls"])
    parts["rebal_flow_ls"] = held_book(ret[["SPY", "TLT"]], W, rf, B5["bps"], B5["borrow_pa"])
    repro = {}
    for k, f in stored.items():
        st = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
        a, b = parts[k].align(st, join="inner")
        ok = a.notna() & b.notna()
        repro[k] = {"days": int(ok.sum()), "corr": round(float(a[ok].corr(b[ok])), 4) if ok.sum() > 100 else None}
    if any((v["corr"] or 0) < 0.95 for v in repro.values()):
        sys.exit("a rebuilt part does not match its stored series: " + json.dumps(repro))
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    ref_series = {k: pd.read_csv(folder / v, index_col=0, parse_dates=True)["ret"] for k, v in SPEC["references"].items()}
    books, books0, thin, parent_corr = {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = selected[k].sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
        a2, b2 = books[k].align(ref_series[b["parent"]], join="inner")
        ok2 = a2.notna() & b2.notna()
        parent_corr[k] = round(float(a2[ok2].corr(b2[ok2])), 3) if ok2.sum() > 100 else None
        info[k]["parent"], info[k]["corr_value"], info[k]["events_selected"], info[k]["names_selected"] = b["parent"], parent_corr[k], int(len(e)), int(e["symbol"].nunique())
    mixes = {}
    for name, cols in {**SPEC["reference_mix"], **SPEC["mixes"]}.items():
        P = pd.DataFrame({c: parts[c].reindex(idx) for c in cols})
        P = P[P.notna().all(axis=1).cumsum() > 0]
        mixes[name] = blend(P, rf.reindex(P.index).fillna(0.0), SPEC["blend"])["ret"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "states": state_rep, "reproduction": repro, "info": info, "parent_corr": parent_corr, "results": {}, "references": {}, "regimes": {}}
    rec = pd.DataFrame({k: v for k, v in parts.items() if k != "SPY"}).loc["2020-01-01":]
    res["part_corr_recent"] = rec.corr().round(2).to_dict()

    def score_one(k: str, r: pd.Series, trial: bool, mix: bool = False) -> dict:
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        if len(r) < 252:
            return {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": not trial, "recent_wf_sharpe": None}
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in books0:
            sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        elif mix:
            sc["cost_text"] = "costs are inside each part; the mix pays 5 bps on the weight moved at month ends"
        rr = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rr.groupby(rr.index.year):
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
    for k, r in mixes.items():
        if k in SPEC["mixes"]:
            res["results"][k] = score_one(k, r, True, mix=True)
        else:
            res["references"][k] = score_one(k, r, False, mix=True)
    for k, b in SPEC["books"].items():
        v, p = res["results"][k], res["references"][b["parent"]]
        if v.get("recent_wf_sharpe") is not None and p.get("recent_wf_sharpe") is not None:
            lift = v["recent_wf_sharpe"] - p["recent_wf_sharpe"]
            v["lift_over_parent"] = round(lift, 3)
            v["exam_earned"] = bool(v["tier_v33"].startswith("passes") or lift > (v.get("recent_wf_se") or 9))
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in {**books, **mixes}.items():
        v.dropna().rename("ret").to_csv(folder / f"batch72_{k}.csv", header=True)
    row = RG.record(name="batch72", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 72: repeat 8-K 3.02 short held 10 sessions and filtered to cash burners (variants); hindsight mix blend_v72 = v32 parts with the repeat leg; sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("STATES " + json.dumps(state_rep, default=str))
    print("REPRODUCTION " + json.dumps(repro))
    print("INFO " + json.dumps(info, default=str))
    print("PARTCORR " + json.dumps(res["part_corr_recent"]))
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
