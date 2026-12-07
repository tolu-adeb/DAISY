"""Batch 47: variants of the FINRA dollar-short-burst book (sv_spike20_short, batch 42, kept), each a registered trial.

Registered Dec 7 2026 (docs/29, batch 47). Protocol v3.3. The exam of sv_spike20_short (docs/29) settled that the burst is
a family of its own (12% overlap with the SEC shorts) and that its -44% drop is one window, the Nov 2020 to Feb 2021
squeeze tape, while costs at 3x and the evidence bar also fail. These four variants ask whether a rule written in advance
removes the squeeze risk without removing the edge. Same events as batch 42 (rebuilt from the same FINRA files and
checked against the stored series), same engine, costs, filters and SPY hedge:

  svspike_nameguard20_short  skip an entry when the name is already up more than 15% over the previous 5 sessions
                             (a squeeze in progress is not a short).
  svspike_tapeguard20_short  skip an entry when the plain book's own trailing 20-session return (batch 42's stored
                             series, past days only) is under -8%: crowded shorts are being run in, stand aside.
  svspike_exhtb20_short      skip an entry when the name is hard to borrow in the latest SEC fails file published on or
                             before the event day (batch 41's rule).
  svspike10_short            the plain book with a 10-session hold.

Variants of a kept book: they replace nothing without an exam, and they are labelled "(variant)". Fewer than MIN_EVENTS
events used reads "not in data" and the trial still counts. Ledger 323 -> 327.

  cd ~/abg-next && .venv/bin/python scripts/svspike_variants_batch47.py fingerprint | run

Writes research/books/batch47.json and batch47_<book>.csv. Research, not advice.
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
import sec_events_batch22 as B22  # noqa: E402
import finra_shvol_batch42 as B42  # noqa: E402
import borrow_check_batch41 as B41  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
SHORT10 = {"hold": 10, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch47", "protocol": "v3.3", "base": "batch42 sv_spike events; batch22 event book; batch41 hard-to-borrow state",
    "reference": {"name": "sv_spike20_short", "file": "batch42_sv_spike20_short.csv", "rebuild_tol": 1e-5},
    "guards": {"name_5s_return_max": 0.15, "tape_20s_return_min": -0.08},
    "books": {"svspike_nameguard20_short": {"filter": "nameguard", "rule": SHORT20}, "svspike_tapeguard20_short": {"filter": "tapeguard", "rule": SHORT20},
              "svspike_exhtb20_short": {"filter": "exhtb", "rule": SHORT20}, "svspike10_short": {"filter": "none", "rule": SHORT10}},
    "variant_of": "sv_spike20_short", "borrow_pa": 0.05, "min_events": MIN_EVENTS, "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 323, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b42": B42.fingerprint(), "b41": B41.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 47 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def name_guard(ev: pd.DataFrame, C: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Drop events where the name rose more than the cap over the 5 sessions up to and including the event day."""
    r5 = C.pct_change(5, fill_method=None)
    keep = []
    for sym, d in zip(ev["symbol"], ev["date"]):
        v = r5.at[d, sym] if (d in r5.index and sym in r5.columns) else np.nan
        keep.append(not (pd.notna(v) and v > SPEC["guards"]["name_5s_return_max"]))
    keep = np.array(keep, dtype=bool)
    return ev[keep].reset_index(drop=True), {"events": int(len(ev)), "removed": int((~keep).sum())}


def tape_guard(ev: pd.DataFrame, ref: pd.Series) -> tuple[pd.DataFrame, dict]:
    """Drop events while the reference book's trailing 20-session return (sessions before the event day) is under the floor."""
    tr = (1 + ref.fillna(0.0)).rolling(20, min_periods=20).apply(np.prod, raw=True) - 1
    tr = tr.shift(1)                                           # known at the event day's close: the 20 sessions before it
    keep = []
    for d in ev["date"]:
        v = tr.get(d, np.nan)
        keep.append(not (pd.notna(v) and v < SPEC["guards"]["tape_20s_return_min"]))
    keep = np.array(keep, dtype=bool)
    return ev[keep].reset_index(drop=True), {"events": int(len(ev)), "removed": int((~keep).sum()),
                                             "share_of_days_guarded": float((tr < SPEC["guards"]["tape_20s_return_min"]).mean())}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/svspike_variants_batch47.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 47 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch47", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch47.json"
    if res_file.exists():
        sys.exit("batch 47 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    files = sorted((data / "research" / "finra_shvol").glob("CNMSshvol*.csv"))
    ftd = sorted((data / "research" / "ftd").glob("cnsfails*.csv"))
    ref_file = folder / SPEC["reference"]["file"]
    if not files or not ftd or not ref_file.exists():
        sys.exit("needs batch 42's FINRA files, batch 40's fails files and batch 42's stored series")
    inputs = [clean / "close.pkl", clean / "volume.pkl", data / "research" / "dtb3.csv", ref_file] + files + ftd
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    S, T, _ = B42.load_shvol(data, C)
    ev_all, _ = B42.all_events(S, T, C, V)
    base_ev = ev_all["sv_spike"]
    # rebuild check: the plain book must match batch 42's stored series before any variant is scored
    ref = pd.read_csv(ref_file, index_col=0, parse_dates=True)["ret"]
    plain, _ = B22.event_book(base_ev, C, V, spy, rf, SHORT20, B22.SPEC["bps"], SPEC["borrow_pa"])
    both = pd.concat([plain.rename("a"), ref.rename("b")], axis=1).dropna()
    diff = float((both["a"] - both["b"]).abs().max()) if len(both) else float("nan")
    if not (diff <= SPEC["reference"]["rebuild_tol"]):
        sys.exit(f"rebuild of sv_spike20_short differs from the stored series by {diff}: stop")
    pubs, H, htb_rep = B41.htb_state(data, C, V)
    ev, ev_rep = {}, {"base_events": int(len(base_ev)), "rebuild_max_abs_diff": diff, "rebuild_days": int(len(both))}
    ev["none"] = base_ev
    ev["nameguard"], ev_rep["nameguard"] = name_guard(base_ev, C)
    ev["tapeguard"], ev_rep["tapeguard"] = tape_guard(base_ev, ref)
    kept, removed, cnt = B41.split_htb(base_ev, pubs, H)
    ev["exhtb"], ev_rep["exhtb"] = kept.reset_index(drop=True), cnt
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = ev[b["filter"]]
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}, "reference": {}}
    r0 = ref[ref.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
    res["reference"]["sv_spike20_short"] = B19.score(r0, rf, spy_ret, None, bar)
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        if len(r) < 252:
            res["results"][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        sc["corr_with_reference"] = float(pd.concat([r, ref], axis=1).dropna().corr().iloc[0, 1])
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
        tier = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        sc["tier_v33"] = tier if tier in ("not in data", "below") else tier + " (variant)"
        if thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch47_{k}.csv", header=True)
    row = RG.record(name="batch47", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 47: short-burst variants (name guard, tape guard, ex hard-to-borrow, 10-session hold)")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep, default=str))
    print("INFO " + json.dumps(info))
    print("REFERENCE " + json.dumps({x: res["reference"]["sv_spike20_short"].get(x) for x in ("recent_wf_sharpe", "recent_cagr", "pf_monthly_recent", "recent_max_dd")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "corr_with_reference", "checks", "v32_significant", "tier_v33", "near_stretch", "stretch_2_0", "why", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
