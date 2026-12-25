"""Batch 57: the squeeze drop, handled from outside the book, and the overlap on more names (diversified 5 of 5).

Registered Dec 7 2026 (docs/29, batch 57). Protocol v3.3 rules, v3.4 sample (scripts/sample26.py, bars to 2026-11-30).
Every short-crowding book of batches 54-56 shares one drop, the Nov 2020 to Feb 2021 squeeze (-25% to -31%). Batch 47
showed a guard written on the book's own history cannot remove it. This batch tries a marker from outside the book, the
pool's own tape, and a wider overlap rule. Base book: batch 56's crowd_weighted_short (score = supply count + 2 x
short-selling bursts over 126 sessions, names with score >= 2, short weights by score, long SPY; same engine, costs and
filters). Marker, known at each month's last session: the equal-weight return of every eligible pool name over the
trailing 21 sessions (ew21) and over 63 sessions against SPY (ew63 - spy63).

  crowd_guard21_short       base book, but flat (in T-bills) for the coming month when ew21 > +10% at the rebalance.
  crowd_guard63_short       base book, flat when ew63 - spy63 > +15%.
  crowd_overlap12_short     names with >= 1 supply event AND >= 1 burst over 252 sessions, equal weight (batch 56's
                            overlap, which held 4 names on a 6-month window, widened to 12 months and one event each).
  crowd_overlap12_weighted_short  the same names, weights by score.

The first two are variants of crowd_weighted_short and the last two of crowd_both_short; each result carries
"(variant)" and none replaces a base book without an exam. Prints how many month ends each marker fires at and when.
Under 30 shorts a month (median) or under 252 sessions reads "not in data" and the trial counts. Four trials, no blend,
ledger 344 -> 348.

  cd ~/abg-next && .venv/bin/python scripts/squeeze_guard_batch57.py fingerprint | run

Writes research/books/batch57.json and batch57_<book>.csv. Research, not advice.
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
import finra_shvol_batch42 as B42  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
from supply_rank_batch54 import book_returns, event_counts  # noqa: E402
from etf_books_batch import period_end  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch57", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "base": {"name": "crowd_weighted_short (batch 56)", "supply_w": 1.0, "burst_w": 2.0, "window": 126, "min_score": 2.0, "weight": "score"},
    "burst_rule": B42.SPEC["signal"],
    "filters": {"min_price": 5.0, "min_dollar_volume": 2e6, "dv_window": 63, "min_short_names": 30},
    "engine": {"vol_target_pa": 0.10, "vol_window": 63, "gross_cap": 2.0, "bps": {"stock": 10.0, "etf": 3.0}, "borrow_pa": 0.05, "rebalance": "month"},
    "markers": {"ew21": {"window": 21, "threshold": 0.10, "vs_spy": False}, "ew63x": {"window": 63, "threshold": 0.15, "vs_spy": True}},
    "books": {"crowd_guard21_short": {"kind": "base", "guard": "ew21"},
              "crowd_guard63_short": {"kind": "base", "guard": "ew63x"},
              "crowd_overlap12_short": {"kind": "overlap", "window": 252, "min_supply": 1.0, "min_burst": 1.0, "weight": "equal"},
              "crowd_overlap12_weighted_short": {"kind": "overlap", "window": 252, "min_supply": 1.0, "min_burst": 1.0, "weight": "score"}},
    "variants_of": {"crowd_guard21_short": "crowd_weighted_short", "crowd_guard63_short": "crowd_weighted_short",
                    "crowd_overlap12_short": "crowd_both_short", "crowd_overlap12_weighted_short": "crowd_both_short"},
    "hedge": "SPY", "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 344, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 57 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def weights(score: pd.DataFrame, ok_mask: pd.DataFrame, reb: np.ndarray, weight: str, cols: pd.Index, stand_aside: pd.Series | None) -> tuple[pd.DataFrame, dict]:
    W = pd.DataFrame(np.nan, index=score.index, columns=cols)
    n_short, aside = [], []
    for i in np.flatnonzero(reb):
        if stand_aside is not None and bool(stand_aside.iloc[i]):
            W.iloc[i] = 0.0
            aside.append(str(score.index[i].date()))
            n_short.append(0)
            continue
        row = score.iloc[i]
        sel = row[ok_mask.iloc[i].to_numpy()]
        n = len(sel)
        if n == 0:
            n_short.append(0)
            continue
        w = pd.Series(0.0, index=cols)
        if weight == "score":
            w[sel.index] = -sel / sel.sum()
        else:
            w[sel.index] = -1.0 / n
        w["SPY"] += 1.0
        W.iloc[i] = w.to_numpy()
        n_short.append(n)
    nz = [x for x in n_short if x > 0]
    return W, {"rebalances": int(len(n_short)), "rebalances_with_positions": int(len(nz)), "short_names_median": float(np.median(nz)) if nz else 0.0,
               "short_names_min": int(min(nz)) if nz else 0, "short_names_max": int(max(nz)) if nz else 0, "months_stood_aside": len(aside), "stood_aside_at": aside}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/squeeze_guard_batch57.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 57 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch57", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch57.json"
    if res_file.exists():
        sys.exit("batch 57 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    refs = {"crowd_weighted_short": folder / "batch56_crowd_weighted_short.csv", "crowd_both_short": folder / "batch56_crowd_both_short.csv"}
    shv = sorted((data / "research" / "finra_shvol").glob("CNMSshvol*.csv"))
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv"] + list(refs.values())
    missing = [str(p) for p in need if not p.exists()]
    if missing or not shv:
        sys.exit("missing: " + ", ".join(missing + ([] if shv else ["research/finra_shvol/*.csv"])))
    idx_files = sorted((data / "research" / "sec_index").glob("form_*.csv")) + sorted((data / "research" / "sec_index_supply").glob("form_*.csv"))
    prov = RG.provenance(Path(__file__), need + idx_files + shv, base=data)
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
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    supply = pd.concat([ev30["form_d"][["symbol", "date"]], ev24["unregistered_sale"][["symbol", "date"]], ev22["late_filer"][["symbol", "date"]]], ignore_index=True)
    supply["date"] = pd.to_datetime(supply["date"])
    supply = supply[supply["date"] <= end].drop_duplicates(["symbol", "date"])
    S, T, _ = B42.load_shvol(data, C)
    bev, rep_b = B42.all_events(S, T, C, V)
    bursts = bev["sv_spike"][["symbol", "date"]]
    bursts = bursts[bursts["date"] <= end]
    f, en, base = SPEC["filters"], SPEC["engine"], SPEC["base"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    elig_stock = (B22.quoted_frame(C) >= f["min_price"]) & (dv >= f["min_dollar_volume"])
    cols = C.columns.append(pd.Index(["SPY"]))
    elig = elig_stock.reindex(columns=cols).fillna(False)
    R = pd.concat([C, E[["SPY"]]], axis=1).pct_change(fill_method=None)
    bps_col = pd.Series({c: (en["bps"]["etf"] if c == "SPY" else en["bps"]["stock"]) for c in cols})
    borrow_col = pd.Series({c: (0.0 if c == "SPY" else en["borrow_pa"]) for c in cols})
    reb = period_end(idx, en["rebalance"])
    # ---- the markers: the pool's own tape, equal weight over eligible names, known at the close they are read on
    Rs = C.pct_change(fill_method=None)
    ew = Rs.where(elig_stock.shift(1).fillna(False)).mean(axis=1).fillna(0.0)
    markers, fired = {}, {}
    for k, m in SPEC["markers"].items():
        cum = (1 + ew).rolling(m["window"]).apply(np.prod, raw=True) - 1
        if m["vs_spy"]:
            cum = cum - (spy / spy.shift(m["window"]) - 1)
        markers[k] = (cum > m["threshold"]).fillna(False)
        fired[k] = {"month_ends_on": int(markers[k][reb].sum()), "of": int(reb.sum()), "dates": [str(d.date()) for d in idx[reb][markers[k][reb].to_numpy()]]}
    # ---- scores
    cnt = {w: (event_counts(supply, idx, C.columns, w), event_counts(bursts, idx, C.columns, w)) for w in sorted({base["window"]} | {b["window"] for b in SPEC["books"].values() if b["kind"] == "overlap"})}
    sup126, bur126 = (x.reindex(columns=cols).fillna(0.0) for x in cnt[base["window"]])
    base_score = base["supply_w"] * sup126 + base["burst_w"] * bur126
    base_ok = elig & (base_score >= base["min_score"])
    refser = {k: pd.read_csv(p, index_col=0, parse_dates=True)["ret"] for k, p in refs.items()}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    info = {"bursts": rep_b.get("sv_spike"), "supply_events": int(len(supply)), "markers": fired, "last_bar": str(idx[-1].date())}
    books, books0, thin = {}, {}, {}
    for k, b in SPEC["books"].items():
        if b["kind"] == "base":
            W, inf = weights(base_score, base_ok, reb, base["weight"], cols, markers[b["guard"]])
        else:
            sup_w, bur_w = (x.reindex(columns=cols).fillna(0.0) for x in cnt[b["window"]])
            ok = elig & (sup_w >= b["min_supply"]) & (bur_w >= b["min_burst"])
            W, inf = weights(base["supply_w"] * sup_w + base["burst_w"] * bur_w, ok, reb, b["weight"], cols, None)
        net, gross = book_returns(W, R, rf, bps_col, borrow_col, en["vol_target_pa"], en["vol_window"], en["gross_cap"])
        books[k], books0[k] = net, gross
        ref = refser[SPEC["variants_of"][k]]
        info[k] = {**inf, "variant_of": SPEC["variants_of"][k], "corr_with_base": round(float(net.corr(ref.reindex(net.index))), 3) if len(net) else None}
        thin[k] = inf["short_names_median"] < f["min_short_names"] or len(net) < 252
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "info": info, "results": {}, "regimes": {}, "reference": {}}
    for k, ref in refser.items():
        rr = ref[ref.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        res["reference"][k] = {x: B19.score(rr, rf, spy_ret, None, bar).get(x) for x in ("recent_wf_sharpe", "recent_cagr", "pf_monthly_recent", "recent_max_dd")}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        if len(r) < 252:
            res["results"][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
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
        base_ok_ = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["hindsight"] = False
        tier = ("not in data" if thin.get(k) else "passes" if base_ok_ and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base_ok_ and rs >= 1.0 else "close to goal" if base_ok_ and rs >= 0.8 else "below")
        sc["tier_v33"] = tier if tier in ("not in data", "below") else tier + " (variant)"
        if thin.get(k):
            sc["why"] = f"too few names or sessions: {info[k]}"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch57_{k}.csv", header=True)
    row = RG.record(name="batch57", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 57: squeeze stand-aside markers from the pool's tape on the crowding book, and the supply-and-burst overlap over 12 months")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("INFO " + json.dumps(info, default=str))
    print("REFERENCE " + json.dumps(res["reference"], default=str))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "near_stretch", "stretch_2_0", "why", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
