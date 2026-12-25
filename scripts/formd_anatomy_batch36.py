"""Batch 36: anatomy of the Form D edge: where it sits by company size and how long it lasts (protocol v3.3, server runner, auto queue).

formd20_short (batch 30) is the one book that passed every bar set before it ran, with no hindsight. Before it can be
sized for a live design we need to know whether the edge lives in the smallest names (little capacity, worst borrow) or
across the pool, and whether 20 sessions is the right holding period. Five registered variants of the same event list,
the same sizing and costs as batch 30 (2% an event, short gross capped 50%, SPY hedge, borrow 5%, 10 bps a side), rules
fixed here before any return is read:
  formd_small20_short   Form D events whose company sits in the bottom third of liquidity at the event (median 20-session
                        dollar volume on the first session after the filing, terciles over all eligible Form D events);
  formd_mid20_short     the middle third;
  formd_large20_short   the top third (the capacity that matters for a fund);
  formd10_short         all events, held 10 sessions (is the edge front-loaded?);
  formd40_short         all events, held 40 sessions (does it keep going?).
formd20_short itself is rebuilt from its stored series for the same-day comparison (report only, not a trial). These are
variants of an edge already seen, so every result is labelled "variant": a variant replaces formd20_short in the paper
track or a blend only after its own exam, never on this batch's numbers. No blend. Scoring v3.3 (Sharpe 1.2 + profit
factor, alpha t at the ledger bar, DSR, cost stress, regimes, per-year PF line, 2.0 stretch flag); fewer than MIN_EVENTS
events used reads "not in data" and the trial still counts. Data: research/sec_index_supply (batch 30's fetch), bars
before 2025-07-01. Trials 5 (267 -> 272).

  cd ~/abg-next && .venv/bin/python scripts/formd_anatomy_batch36.py fingerprint | run   (or the batch runner)
Writes <data>/research/books/batch36.json and batch36_<book>.csv. Research, not advice.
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
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
MIN_EVENTS = 200
SPEC = {
    "batch": "batch36", "protocol": "v3.3", "base": "batch30 (0ec72944fb412aa1) formd20_short; batch35 (291f8f54bd92501b)",
    "event": "form_d", "size_measure": "median 20-session dollar volume on the first session after the filing, among eligible events",
    "terciles": [1 / 3, 2 / 3],
    "books": {"formd_small20_short": {"tercile": 0, "rule": {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}},
              "formd_mid20_short": {"tercile": 1, "rule": {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}},
              "formd_large20_short": {"tercile": 2, "rule": {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}},
              "formd10_short": {"tercile": None, "rule": {"hold": 10, "per_event": 0.02, "cap": 0.5, "side": -1}},
              "formd40_short": {"tercile": None, "rule": {"hold": 40, "per_event": 0.02, "cap": 0.5, "side": -1}}},
    "reference": {"formd20_short": "batch30_formd20_short.csv"}, "variant_of": "formd20_short",
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 267, "this_batch": 5, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint(), "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 36 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def size_split(ev: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Attach each Form D event's liquidity at decision time (batch 22's measure and filters) and its tercile (0 small .. 2 large).
    Terciles are cut over the eligible events only, from prices and volumes, never from returns."""
    f = B22.SPEC["filters"]
    idx = C.index
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    rows = []
    for sym, d, form in zip(ev["symbol"], ev["date"], ev["form"]):
        if sym not in C.columns:
            continue
        k = idx.searchsorted(d, side="right")
        if k >= len(idx) - 1:
            continue
        px, liq = B22.filter_price(sym, idx[k], C[sym].iloc[k]), dv[sym].iloc[k]
        if not (px >= f["min_price"]) or not (liq >= f["min_dollar_volume"]):
            continue
        rows.append({"symbol": sym, "date": d, "form": form, "dv": float(liq)})
    e = pd.DataFrame(rows, columns=["symbol", "date", "form", "dv"])
    cuts = [float(e["dv"].quantile(q)) for q in SPEC["terciles"]] if len(e) else [None, None]
    e["tercile"] = 0
    if len(e):
        e.loc[e["dv"] > cuts[0], "tercile"] = 1
        e.loc[e["dv"] > cuts[1], "tercile"] = 2
    rep = {"eligible_events": int(len(e)), "dv_cuts_usd": cuts,
           "by_tercile": {int(t): {"events": int(len(g)), "names": int(g["symbol"].nunique()), "median_dv_usd": float(g["dv"].median())}
                          for t, g in e.groupby("tercile")} if len(e) else {}}
    return e, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/formd_anatomy_batch36.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 36 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch36", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch36.json"
    if res_file.exists():
        sys.exit("batch 36 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    isup = sorted((data / "research" / "sec_index_supply").glob("form_*.csv"))
    ref = folder / SPEC["reference"]["formd20_short"]
    if not isup or not ref.exists():
        sys.exit("needs batch 30 (its fetch and its stored formd20_short series) first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv", ref] + isup
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ev_all, ev_rep = B30.all_events(data, sic, kept)
    ev, split_rep = size_split(ev_all[SPEC["event"]], C, V)
    ev_rep = {"form_d_index": ev_rep.get(SPEC["event"]), "split": split_rep}
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = ev if b["tercile"] is None else ev[ev["tercile"] == b["tercile"]]
        e = e[["symbol", "date", "form"]].sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
    reference = {"formd20_short": pd.read_csv(ref, index_col=0, parse_dates=True)["ret"].reindex(idx)}
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}, "reference": {}, "corr_with_reference": {}}
    for k, r in {**books, **reference}.items():
        is_ref = k in reference
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        if len(r) < 252:
            res["results"][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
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
        sc["hindsight"] = False
        sc["variant_of"] = None if is_ref else SPEC["variant_of"]
        tier = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        sc["tier_v33"] = tier if is_ref else (tier + " (variant)" if tier != "not in data" else tier)
        if thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        if not is_ref:
            sc["corr_with_formd20"] = float(rec.corr(reference["formd20_short"].reindex(rec.index)))
        (res["reference"] if is_ref else res["results"])[k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch36_{k}.csv", header=True)
    row = RG.record(name="batch36", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 36: Form D edge by company size and holding period")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep, default=str))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "variant_of", "corr_with_formd20", "near_stretch",
            "stretch_2_0", "why", "cost_text")
    for k, v in res["reference"].items():
        print("REFERENCE " + json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
