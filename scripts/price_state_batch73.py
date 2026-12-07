"""Batch 73: price state before the raise, a join of the kept raise events to the pool's own bars (server, protocol
v3.3 rules, v3.4 sample, auto queue). Registered first; four trials, ledger 405 -> 409.

The cash-burn (batches 62, 65) and repeat (batches 69, 71) readings both say the Form D and 8-K 3.02 shorts work on
issuers that must raise. A third reading of the same hunger needs no filing at all: the stock has already fallen. For
each event the prior return is the pool close on the event day (or the last close before it) over the close 60 sessions
earlier; thresholds fixed here, not fitted: fallen = at or below -20%, risen = at or above 0%.
  formd_fallen20_short (variant)   Form D events after a 60-session fall of 20% or more. Parent formd20_short.
  formd_risen20_short (variant)    Form D events with a flat or positive prior 60 sessions. Parent formd20_short.
  unreg_fallen20_short (variant)   8-K 3.02 events after a fall of 20% or more. Parent unreg_sale20_short.
  unreg_risen20_short (variant)    8-K 3.02 events with a flat or positive prior 60 sessions. Parent unreg_sale20_short.
Events in between (-20% to 0%) are in neither book and are counted. Rules as before: batch 22 event book on the clean
pool (scripts/sample26.py, to 2026-11-30), entry at the close of the first session after the filing, 20 sessions, 2% a
position, gross cap 50%, SPY hedge, 10 bps a side, 5%/yr borrow; score: 2020-on walk-forward Sharpe vs SPY, alpha t at
the ledger bar, DSR, PF rule, regimes, 1x/2x/3x costs, per-year PF, stretch line. References, 0 trials, hindsight:
true rows: formd20_short (batch 30) and unreg_sale20_short (batch 24) on the same days. Under 200 events used reads
"not in data" and the trial counts. A variant earns an exam if it reaches the passes tier or beats its parent by more
than one SE; nothing replaces a tracked book.
Expectations, written first: formd_fallen 1.5-1.9 (fallen names are the hungry ones and the discount is deeper; the
worst drop may widen because fallen names squeeze harder); formd_risen 0.8-1.3 (the edge should thin but not vanish:
a Form D is a supply event whatever the tape); unreg_fallen 1.2-1.6 with a drop beyond -25%; unreg_risen 0.6-1.0. If
risen reads level with fallen, the price state adds nothing and the burn and repeat readings stand alone.

  cd ~/abg-next && .venv/bin/python scripts/price_state_batch73.py fingerprint | run   (or the batch runner; no fetch)
Writes research/books/batch73.json and batch73_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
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
    "batch": "batch73", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "price_state": {"window_sessions": 60, "fallen_max": -0.20, "risen_min": 0.0, "price": "pool close on the event day or the last close before it"},
    "books": {"formd_fallen20_short": {"events": "form_d", "select": "fallen", "rule": SHORT20, "parent": "formd20_short"},
              "formd_risen20_short": {"events": "form_d", "select": "risen", "rule": SHORT20, "parent": "formd20_short"},
              "unreg_fallen20_short": {"events": "unregistered_sale", "select": "fallen", "rule": SHORT20, "parent": "unreg_sale20_short"},
              "unreg_risen20_short": {"events": "unregistered_sale", "select": "risen", "rule": SHORT20, "parent": "unreg_sale20_short"}},
    "references": {"formd20_short": "batch30_formd20_short.csv", "unreg_sale20_short": "batch24_unreg_sale20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": ["formd_fallen20_short", "formd_risen20_short", "unreg_fallen20_short", "unreg_risen20_short"],
    "exam_rule": "passes tier, or (variants) above the parent by more than one SE",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 405, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b24": B24.fingerprint(), "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 73 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def prior_return(e: pd.DataFrame, C: pd.DataFrame, window: int) -> pd.Series:
    """Close on the event day (or the last close before it) over the close `window` sessions earlier; NaN when either is missing."""
    idx = C.index
    pos = idx.searchsorted(pd.DatetimeIndex(e["date"]), side="right") - 1
    out = np.full(len(e), np.nan)
    cols = {c: i for i, c in enumerate(C.columns)}
    A = C.to_numpy()
    for n, (sym, p) in enumerate(zip(e["symbol"], pos)):
        j = cols.get(sym)
        if j is None or p < window:
            continue
        a, b = A[p, j], A[p - window, j]
        if np.isfinite(a) and np.isfinite(b) and b > 0:
            out[n] = a / b - 1.0
    return pd.Series(out, index=e.index)


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/price_state_batch73.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 73 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch73", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch73.json"
    if res_file.exists():
        sys.exit("batch 73 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    refs = {k: folder / v for k, v in SPEC["references"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv"] + list(refs.values())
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
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)

    def tidy(v: pd.DataFrame) -> pd.DataFrame:
        v = v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
        return v[v["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date").reset_index(drop=True)

    ps = SPEC["price_state"]
    events = {"form_d": tidy(ev30["form_d"]), "unregistered_sale": tidy(ev24["unregistered_sale"])}
    state_rep, selected = {}, {}
    for k, e in events.items():
        e["ret60"] = prior_return(e, C, ps["window_sessions"])
        fallen, risen = e["ret60"] <= ps["fallen_max"], e["ret60"] >= ps["risen_min"]
        state_rep[k] = {"events": int(len(e)), "with_price": int(e["ret60"].notna().sum()), "fallen": int(fallen.sum()), "risen": int(risen.sum()),
                        "between": int((e["ret60"].notna() & ~fallen & ~risen).sum()), "ret60_median": float(e["ret60"].median()) if e["ret60"].notna().any() else None,
                        "ret60_quartiles": [float(x) for x in e["ret60"].quantile([0.25, 0.5, 0.75])] if e["ret60"].notna().any() else None}
        events[k] = e
    selected = {
        "formd_fallen20_short": events["form_d"][events["form_d"]["ret60"] <= ps["fallen_max"]],
        "formd_risen20_short": events["form_d"][events["form_d"]["ret60"] >= ps["risen_min"]],
        "unreg_fallen20_short": events["unregistered_sale"][events["unregistered_sale"]["ret60"] <= ps["fallen_max"]],
        "unreg_risen20_short": events["unregistered_sale"][events["unregistered_sale"]["ret60"] >= ps["risen_min"]],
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
        v.dropna().rename("ret").to_csv(folder / f"batch73_{k}.csv", header=True)
    row = RG.record(name="batch73", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 73: price state before the raise (prior 60-session return, fallen <= -20% / risen >= 0%) on the Form D and 8-K 3.02 shorts (variants); sample to 2026-11")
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
