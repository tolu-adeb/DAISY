"""Batch 71: serial raisers, the cash-hunger reading from behaviour, pushed to the other raise and joined to the burn
state (server, protocol v3.3 rules, v3.4 sample, auto queue). Registered first; four trials, ledger 396 -> 400.

Batch 69 found that a Form D by an issuer with another Form D in the previous 365 days (a serial raiser) reads 1.61
with PF 5.4 and a -8% drop, from behaviour alone; batch 65 found that fast cash burners carry the Form D edge (1.75,
exam passed). This batch asks four pre-set questions:
  serial_raise20_short    does the repeat rule hold across raise kinds? Raise events = Form D + 8-K item 3.02
                          (unregistered sale) + 424B5 shelf takedown; short 20 sessions after a raise of ANY kind when the
                          issuer had a raise of any kind in the previous 365 days. No parent on the ledger (a union).
  unreg_repeat20_short    the repeat rule on the other working raise: an 8-K 3.02 by an issuer with another 8-K 3.02
                          in the previous 365 days. Parent unreg_sale20_short (1.10 to 2025-06; 1.33 on the sample to
                          2026-11 in batch 62's reference).
  formd_repeat_fast20_short  both sources at once: a repeat Form D by a fast burner (rate <= -0.25, batches 62/65 state).
                          Parent formd_fastburn20_short (1.75). Likely few events; under 200 used reads "not in data".
  formd_first20_short     the complement: a Form D with no other Form D in the previous 365 days. Parent formd20_short.
                          Tells whether the repeat rule adds to the parent or relabels it (first + repeat = parent).
Rules as before: event books on the clean pool (scripts/sample26.py, to 2026-11-30), entry at the close of the first
session after the filing, 20 sessions, 2% a position, gross cap 50%, SPY hedge, 10 bps a side, 5%/yr borrow; score:
2020-on walk-forward Sharpe vs SPY, alpha t at the ledger bar, DSR, PF rule, regimes, 1x/2x/3x costs, per-year PF,
stretch line. References, 0 trials, hindsight: true rows: formd20_short (batch 30), unreg_sale20_short (batch 24),
formd_repeat20_short (batch 69), formd_fastburn20_short (batch 65) on the same days. Variants earn an exam if they reach
the passes tier or beat their parent by more than one SE; the union earns one only by passing.
Expectations, written first: serial_raise 0.9-1.3 (the 424B5 part dilutes it; a pass would make it the first many-name
book of the family); unreg_repeat 1.2-1.6 (repeat should sharpen the 8-K raise as it did Form D; the drop guard is
the risk, the parent reads -31%); formd_repeat_fast 1.6-2.0 or not in data (the two readings overlap: 0.75 of burners
are fast); formd_first 1.2-1.5 (under the parent if the repeat rule adds information, level with it if not).

  cd ~/abg-next && .venv/bin/python scripts/serial_raise_batch71.py fingerprint | run   (or the batch runner; no fetch)
Writes research/books/batch71.json and batch71_<book>.csv. Research, not advice.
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
import burn_filters_batch65 as B65  # noqa: E402
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch71", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "state": {"source": "research/sec_xbrl/filings_batch43.csv", "max_days": B62.STATE_MAX_DAYS, "burning": "net_income < 0 and ocf < 0",
              "burn_rate": "ocf * (365.25 / ocf_days) / assets", "fast_max": -0.25},
    "repeat_days": 365, "raise_kinds": ["form_d", "unregistered_sale", "shelf_takedown"],
    "books": {"serial_raise20_short": {"events": "raise_any", "select": "repeat_any", "rule": SHORT20, "parent": None, "corr_with": "formd_repeat20_short"},
              "unreg_repeat20_short": {"events": "unregistered_sale", "select": "repeat", "rule": SHORT20, "parent": "unreg_sale20_short"},
              "formd_repeat_fast20_short": {"events": "form_d", "select": "repeat_fast", "rule": SHORT20, "parent": "formd_fastburn20_short"},
              "formd_first20_short": {"events": "form_d", "select": "first", "rule": SHORT20, "parent": "formd20_short"}},
    "references": {"formd20_short": "batch30_formd20_short.csv", "unreg_sale20_short": "batch24_unreg_sale20_short.csv",
                   "formd_repeat20_short": "batch69_formd_repeat20_short.csv", "formd_fastburn20_short": "batch65_formd_fastburn20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": ["unreg_repeat20_short", "formd_repeat_fast20_short", "formd_first20_short"],
    "exam_rule": "passes tier, or (variants) above the parent by more than one SE",
    "batch69": "511408a3298adb87",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 396, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b62": B62.fingerprint(), "b65": B65.fingerprint(), "b24": B24.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 71 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def repeat_flag(e: pd.DataFrame, days: int) -> pd.Series:
    """True where the same symbol had an event in the previous `days` days (strictly before)."""
    orig = e.index
    e = e.sort_values(["symbol", "date"])
    prev = e.groupby("symbol")["date"].shift(1)
    gap = (e["date"] - prev).dt.days
    return (gap.notna() & (gap > 0) & (gap <= days)).reindex(orig)


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/serial_raise_batch71.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 71 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch71", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch71.json"
    if res_file.exists():
        sys.exit("batch 71 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    refs = {k: folder / v for k, v in SPEC["references"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl] + list(refs.values())
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    stores = [sorted((data / "research" / d).glob("*.csv"))[-3:] for d in ("sec_index_supply", "sec_index_424")]
    prov = RG.provenance(Path(__file__), need + [p for st in stores for p in st], base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    E = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = E["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    cik_of = {sym: int(v["cik"]) for sym, v in sic.items() if sym in kept and v and v.get("cik")}
    sym_of: dict[int, str] = {}
    for sym, c in cik_of.items():
        sym_of.setdefault(c, sym)
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    F = pd.read_csv(xbrl, low_memory=False)

    def tidy(v: pd.DataFrame) -> pd.DataFrame:
        v = v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
        return v[v["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date")

    formd, takedown = tidy(ev30["form_d"]), tidy(ev24["shelf_takedown"])
    unreg = tidy(ev24["unregistered_sale"])
    j_formd, rep_formd = B65.state_join(formd, F, cik_of)
    formd = formd.copy().reset_index(drop=True)
    formd["repeat"] = repeat_flag(formd, SPEC["repeat_days"]).astype(bool)
    fast_keys = set(zip(j_formd.loc[j_formd["speed"] == "fast", "symbol"], j_formd.loc[j_formd["speed"] == "fast", "date"]))
    formd["fast"] = [(a, b) in fast_keys for a, b in zip(formd["symbol"], formd["date"])]
    unreg = unreg.copy().reset_index(drop=True)
    unreg["repeat"] = repeat_flag(unreg, SPEC["repeat_days"]).astype(bool)
    rz = pd.concat([formd[["symbol", "date"]].assign(kind="form_d"), unreg[["symbol", "date"]].assign(kind="unregistered_sale"),
                    takedown[["symbol", "date"]].assign(kind="shelf_takedown")], ignore_index=True)
    rz = rz.drop_duplicates(["symbol", "date"]).sort_values("date").reset_index(drop=True)     # one raise a day a name, kind = first listed
    rz["repeat"] = repeat_flag(rz, SPEC["repeat_days"]).astype(bool)
    state_rep = {"form_d": {**rep_formd, "repeat": int(formd["repeat"].sum()), "first_or_lone": int((~formd["repeat"]).sum()),
                            "repeat_and_fast": int((formd["repeat"] & formd["fast"]).sum())},
                 "unregistered_sale": {"events": int(len(unreg)), "repeat": int(unreg["repeat"].sum())},
                 "raise_any": {"events": int(len(rz)), "by_kind": {k: int(v) for k, v in rz["kind"].value_counts().items()}, "repeat": int(rz["repeat"].sum()),
                               "repeat_by_kind": {k: int(v) for k, v in rz.loc[rz["repeat"], "kind"].value_counts().items()}}}
    selected = {
        "serial_raise20_short": rz[rz["repeat"]],
        "unreg_repeat20_short": unreg[unreg["repeat"]],
        "formd_repeat_fast20_short": formd[formd["repeat"] & formd["fast"]],
        "formd_first20_short": formd[~formd["repeat"]],
    }
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    ref_series = {k: pd.read_csv(p, index_col=0, parse_dates=True)["ret"] for k, p in refs.items()}
    books, books0, info, thin, parent_corr = {}, {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = selected[k][["symbol", "date"]].sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
        cw = b["parent"] or b.get("corr_with")
        parent_corr[k] = None
        if cw:
            a2, b2 = books[k].align(ref_series[cw], join="inner")
            ok2 = a2.notna() & b2.notna()
            parent_corr[k] = round(float(a2[ok2].corr(b2[ok2])), 3) if ok2.sum() > 100 else None
        info[k]["parent"], info[k]["corr_with"], info[k]["corr_value"], info[k]["events_selected"] = b["parent"], cw, parent_corr[k], int(len(e))
        info[k]["names_selected"] = int(e["symbol"].nunique())
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "states": state_rep, "info": info, "parent_corr": parent_corr, "results": {}, "references": {}, "regimes": {}}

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
        tag = " (variant)" if (trial and k in SPEC["variants"]) else "" if trial else " (reference, no trial)"
        sc["tier_v33"] = tier + tag
        sc["hindsight"] = not trial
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
        v = res["results"][k]
        passes = v.get("tier_v33", "").startswith("passes")
        if b["parent"]:
            p = res["references"][b["parent"]]
            if v.get("recent_wf_sharpe") is not None and p.get("recent_wf_sharpe") is not None:
                lift = v["recent_wf_sharpe"] - p["recent_wf_sharpe"]
                v["lift_over_parent"] = round(lift, 3)
                v["exam_earned"] = bool(passes or lift > (v.get("recent_wf_se") or 9))
        else:
            v["exam_earned"] = bool(passes)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch71_{k}.csv", header=True)
    row = RG.record(name="batch71", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 71: serial raisers across Form D, 8-K 3.02 and 424B5; repeat 8-K 3.02; repeat Form D by fast burners; first-time Form D (variants); sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("STATES " + json.dumps(state_rep, default=str))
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
