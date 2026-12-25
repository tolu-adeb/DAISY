"""Batch 55: faster versions of the supply-count book (variants of batch 54's supply6_short; diversified 3 of 5).

Registered Dec 7 2026 (docs/29, batch 55). Protocol v3.3 rules, v3.4 sample (scripts/sample26.py, bars to 2026-11-30).
Batch 54 found that counting a name's supply events (Form D, 8-K item 3.02, NT 10-K/10-Q) over six months and shorting
the heavy issuers against SPY is a real broad book (0.93 since 2020) but slow: most of each monthly position's life is
after the 20-session edge has faded. Four variants aimed at speed, same engine (batch 54: per-leg costs 10 bps + 5%/yr
borrow on stocks, 3 bps on SPY; 10% volatility target, gross cap 2; eligible price >= $5, $2m a day), all against SPY:

  supply3_short           any supply event in the last 63 sessions (>= 1), monthly rebalance.
  supply_decay_short      score = 3 x events in the last 21 sessions + 2 x events in sessions 22-63 + 1 x events in
                          sessions 64-126; short names with score >= 3 (a fresh event, or two older ones), monthly.
  supply6_weekly_short    batch 54's rule (>= 2 events in 126 sessions) rebalanced at every week's last session.
  supply6_weighted_short  batch 54's rule, short weights proportional to the count instead of equal.

Each result is labelled "(variant)"; none replaces supply6_short without an exam. Under 30 shorts a period (median), or
under 252 sessions, reads "not in data" and the trial counts. Four trials, no blend, ledger 336 -> 340.

  cd ~/abg-next && .venv/bin/python scripts/supply_speed_batch55.py fingerprint | run

Writes research/books/batch55.json and batch55_<book>.csv. Research, not advice.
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
from supply_rank_batch54 import book_returns, event_counts  # noqa: E402
from etf_books_batch import period_end  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch55", "protocol": "v3.3 rules, v3.4 sample", "variants_of": "batch 54 supply6_short", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "filters": {"min_price": 5.0, "min_dollar_volume": 2e6, "dv_window": 63, "min_short_names": 30},
    "engine": {"vol_target_pa": 0.10, "vol_window": 63, "gross_cap": 2.0, "bps": {"stock": 10.0, "etf": 3.0}, "borrow_pa": 0.05},
    "books": {"supply3_short": {"windows": {"63": 1.0}, "min_score": 1.0, "rebalance": "month", "weight": "equal"},
              "supply_decay_short": {"windows": {"21": 3.0, "63": 2.0, "126": 1.0}, "nested": True, "min_score": 3.0, "rebalance": "month", "weight": "equal"},
              "supply6_weekly_short": {"windows": {"126": 1.0}, "min_score": 2.0, "rebalance": "week", "weight": "equal"},
              "supply6_weighted_short": {"windows": {"126": 1.0}, "min_score": 2.0, "rebalance": "month", "weight": "score"}},
    "hedge": "SPY", "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 336, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 55 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def score_frame(cnts: dict[int, pd.DataFrame], b: dict) -> pd.DataFrame:
    """Weighted event score. Nested windows (21, 63, 126) count each event once, in its freshest band."""
    ws = sorted((int(k), v) for k, v in b["windows"].items())
    if not b.get("nested"):
        return sum(v * cnts[k] for k, v in ws)
    out, prev = None, None
    for k, v in ws:
        band = cnts[k] - (cnts[prev] if prev is not None else 0.0)
        out = v * band if out is None else out + v * band
        prev = k
    return out


def weights(score: pd.DataFrame, elig: pd.DataFrame, reb: np.ndarray, b: dict, cols: pd.Index) -> tuple[pd.DataFrame, dict]:
    W = pd.DataFrame(np.nan, index=score.index, columns=cols)
    n_short = []
    for i in np.flatnonzero(reb):
        row = score.iloc[i].where(elig.iloc[i])
        sel = row[(row >= b["min_score"]).to_numpy()]
        n = len(sel)
        if n == 0:
            n_short.append(0)
            continue
        w = pd.Series(0.0, index=cols)
        if b["weight"] == "score":
            w[sel.index] = -sel / sel.sum()
        else:
            w[sel.index] = -1.0 / n
        w["SPY"] += 1.0
        W.iloc[i] = w.to_numpy()
        n_short.append(n)
    nz = [x for x in n_short if x > 0]
    return W, {"rebalances": int(len(n_short)), "rebalances_with_positions": int(len(nz)), "short_names_median": float(np.median(nz)) if nz else 0.0,
               "short_names_min": int(min(nz)) if nz else 0, "short_names_max": int(max(nz)) if nz else 0}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/supply_speed_batch55.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 55 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch55", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch55.json"
    if res_file.exists():
        sys.exit("batch 55 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    ref_file = folder / "batch54_supply6_short.csv"
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", ref_file]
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
    E = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy_ret = E["SPY"].pct_change(fill_method=None)
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    events = pd.concat([ev30["form_d"][["symbol", "date"]], ev24["unregistered_sale"][["symbol", "date"]], ev22["late_filer"][["symbol", "date"]]], ignore_index=True)
    events["date"] = pd.to_datetime(events["date"])
    events = events[(events["date"] <= end)].drop_duplicates(["symbol", "date"])
    f, en = SPEC["filters"], SPEC["engine"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    cols = C.columns.append(pd.Index(["SPY"]))
    elig = ((B22.quoted_frame(C) >= f["min_price"]) & (dv >= f["min_dollar_volume"])).reindex(columns=cols).fillna(False)
    R = pd.concat([C, E[["SPY"]]], axis=1).pct_change(fill_method=None)
    bps_col = pd.Series({c: (en["bps"]["etf"] if c == "SPY" else en["bps"]["stock"]) for c in cols})
    borrow_col = pd.Series({c: (0.0 if c == "SPY" else en["borrow_pa"]) for c in cols})
    wins = sorted({int(k) for b in SPEC["books"].values() for k in b["windows"]})
    cnts = {w: event_counts(events, idx, C.columns, w).reindex(columns=cols).fillna(0.0) for w in wins}
    ref = pd.read_csv(ref_file, index_col=0, parse_dates=True)["ret"]
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    info = {"events": {"total": int(len(events)), "names": int(events["symbol"].nunique()), "last": str(events["date"].max().date())}, "last_bar": str(idx[-1].date()),
            "reference": "batch54_supply6_short"}
    books, books0, thin = {}, {}, {}
    for k, b in SPEC["books"].items():
        reb = period_end(idx, b["rebalance"])
        W, inf = weights(score_frame(cnts, b), elig, reb, b, cols)
        net, gross = book_returns(W, R, rf, bps_col, borrow_col, en["vol_target_pa"], en["vol_window"], en["gross_cap"])
        books[k], books0[k] = net, gross
        info[k] = {**inf, "corr_with_reference": round(float(net.corr(ref.reindex(net.index))), 3) if len(net) else None}
        thin[k] = inf["short_names_median"] < f["min_short_names"] or len(net) < 252
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "info": info, "results": {}, "regimes": {}}
    rref = ref[ref.index >= pd.Timestamp(SPEC["score_from"])].dropna()
    res["reference"] = {x: B19.score(rref, rf, spy_ret, None, bar).get(x) for x in ("recent_wf_sharpe", "recent_cagr", "pf_monthly_recent", "recent_max_dd")}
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
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["hindsight"] = False
        tier = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        sc["tier_v33"] = tier if tier in ("not in data", "below") else tier + " (variant)"
        if thin.get(k):
            sc["why"] = f"too few names or sessions: {info[k]}"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch55_{k}.csv", header=True)
    row = RG.record(name="batch55", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 55: faster supply-count books (3-month, recency-weighted, weekly, count-weighted), variants of batch 54")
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
