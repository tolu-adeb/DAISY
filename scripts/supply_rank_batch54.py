"""Batch 54: the SEC supply signals as a monthly cross-sectional book across hundreds of names (diversified 2 of 5;
Toluwani's direction, Dec 7 2026). First batch on the extended sample (scripts/sample26.py: bars to 2026-11-30).

Registered Dec 7 2026 (docs/29, batch 54). Protocol v3.3 rules, v3.4 sample. One event at a time, a Form D notice,
an 8-K item 3.02 (unregistered share sale) or a late-filing notice (NT 10-K/10-Q) predicts weakness over the next 20
sessions (batches 22, 24, 30). This batch asks whether the same information works as a slow, broad book: at every
month end count each eligible pool name's supply events (the three kinds, de-duplicated by day) over a trailing window,
and hold a position for the next month.

  supply6_short         short, equal weight, every eligible name with >= 2 supply events in the last 126 sessions;
                        long SPY for the same dollars (market hedge).
  supply12_short        the same with a 252-session window.
  supply12_ls           dollar-neutral: the supply12 shorts against an equal-weight long of every eligible name with no
                        supply event in the last 504 sessions (the "clean" names), same gross each side.
  supply6_sector_short  supply6_short hedged with each name's sector ETF (SIC group -> XLE, XLU, XLF, XLV, XLK, XLP,
                        XLY, XLI; names outside those groups hedge with SPY) instead of SPY.

Engine as batch 53: positions decided at the month's last session, held from the next; 10% volatility target with
gross capped at 2; costs on every weight change (10 bps a side on stocks, 3 bps on ETFs and SPY), 5%/yr borrow on
short stock. Eligible: price >= $5 and 63-session median dollar volume >= $2m at the rebalance. A book whose median
short count is under 30 names, or with under 252 sessions of returns, reads "not in data". Four trials, no blend,
ledger 332 -> 336.

  cd ~/abg-next && .venv/bin/python scripts/supply_rank_batch54.py fingerprint | run

Writes research/books/batch54.json and batch54_<book>.csv. Research, not advice.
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
from composite_wide_test import sic_group  # noqa: E402
from etf_books_batch import period_end  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SECTOR_ETF = {"energy and mining": "XLE", "utilities": "XLU", "real estate": "XLF", "financials": "XLF", "health care": "XLV",
              "technology": "XLK", "communications": "XLK", "consumer staples": "XLP", "consumer": "XLY", "industrials and materials": "XLI"}
SPEC = {
    "batch": "batch54", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "events": {"form_d": "batch 30 index store (Form D)", "unregistered_sale": "batch 24 8-K store item 3.02", "late_filer": "batch 22 index store NT 10-K/10-Q"},
    "filters": {"min_price": 5.0, "min_dollar_volume": 2e6, "dv_window": 63, "min_short_names": 30},
    "engine": {"vol_target_pa": 0.10, "vol_window": 63, "gross_cap": 2.0, "bps": {"stock": 10.0, "etf": 3.0}, "borrow_pa": 0.05, "rebalance": "month"},
    "books": {"supply6_short": {"window": 126, "min_events": 2, "hedge": "SPY"},
              "supply12_short": {"window": 252, "min_events": 2, "hedge": "SPY"},
              "supply12_ls": {"window": 252, "min_events": 2, "hedge": "clean_names", "clean_window": 504},
              "supply6_sector_short": {"window": 126, "min_events": 2, "hedge": "sector"}},
    "sector_etf": SECTOR_ETF, "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 332, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 54 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def book_returns(W_target: pd.DataFrame, R: pd.DataFrame, rf: pd.Series, bps: pd.Series, borrow_pa: pd.Series, vol_target: float, vol_window: int,
                 gross_cap: float) -> tuple[pd.Series, pd.Series]:
    """Batch 53's engine with costs and borrow per column: daily net return of holding the target weights from the
    session after each rebalance, scaled to the vol target from the book's own trailing volatility (known at the
    rebalance); bps and borrow_pa are per-column series (stocks 10 bps + 5%/yr borrow on shorts, ETFs 3 bps, no borrow).
    Returns (net, gross-of-cost) series."""
    W = W_target.ffill().shift(1)
    W = W.where(R.notna(), 0.0).fillna(0.0)
    raw = (W * R.fillna(0.0)).sum(axis=1)
    vol = raw.rolling(vol_window, min_periods=vol_window).std() * np.sqrt(252)
    lev = (vol_target / vol).shift(1).clip(upper=gross_cap).ffill().fillna(0.0)
    lev = lev.where(W.abs().sum(axis=1) > 0, 0.0)
    gross_w = W.abs().sum(axis=1) * lev
    lev = np.where(gross_w > gross_cap, lev * gross_cap / gross_w.replace(0, np.nan), lev)
    lev = pd.Series(lev, index=W.index).fillna(0.0)
    Wl = W.mul(lev, axis=0)
    ret_gross = (Wl * R.fillna(0.0)).sum(axis=1) + (1 - Wl.sum(axis=1)) * rf.reindex(W.index).fillna(0.0)
    cost = (Wl.diff().abs().fillna(0.0) * (bps.reindex(W.columns).fillna(bps.max()) / 1e4)).sum(axis=1)
    borrow = ((-Wl.clip(upper=0)) * (borrow_pa.reindex(W.columns).fillna(0.0) / 252)).sum(axis=1)
    net = ret_gross - cost - borrow
    held = Wl.abs().sum(axis=1).gt(0)
    if not held.any():
        return pd.Series(dtype=float), pd.Series(dtype=float)
    first = held.idxmax()
    return net[net.index >= first], ret_gross[ret_gross.index >= first]


def event_counts(events: pd.DataFrame, idx: pd.DatetimeIndex, cols: pd.Index, window: int) -> pd.DataFrame:
    """Per session and name: supply events (any kind, one per name per day) in the trailing `window` sessions, the
    event day itself counted only from the next session (known at the close after the filing day)."""
    e = events.drop_duplicates(["symbol", "date"])
    e = e[e["symbol"].isin(cols)]
    k = idx.searchsorted(e["date"].values, side="right")          # first session after the event day
    e = e.assign(pos=k)[lambda d: d["pos"] < len(idx)]
    M = pd.DataFrame(0.0, index=idx, columns=cols)
    for sym, g in e.groupby("symbol"):
        M.iloc[g["pos"].to_numpy(), M.columns.get_loc(sym)] += 1.0
    return M.rolling(window, min_periods=1).sum()


def weights(cnt: pd.DataFrame, elig: pd.DataFrame, reb: np.ndarray, b: dict, hedge_col: dict[str, str] | None, clean: pd.DataFrame | None,
            cols: pd.Index) -> tuple[pd.DataFrame, dict]:
    W = pd.DataFrame(np.nan, index=cnt.index, columns=cols)
    n_short, n_long = [], []
    for i in np.flatnonzero(reb):
        row = cnt.iloc[i].where(elig.iloc[i])
        shorts = row.index[(row >= b["min_events"]).to_numpy()]
        n = len(shorts)
        if n == 0:
            n_short.append(0)
            continue
        w = pd.Series(0.0, index=cols)
        w[shorts] = -1.0 / n
        if b["hedge"] == "SPY":
            w["SPY"] += 1.0
        elif b["hedge"] == "sector":
            for s_ in shorts:
                w[hedge_col.get(s_, "SPY")] += 1.0 / n
        else:
            longs = clean.iloc[i].index[(clean.iloc[i].where(elig.iloc[i]) == 0).to_numpy()]
            longs = [x for x in longs if x not in set(shorts)]
            if len(longs) == 0:
                n_short.append(0)
                continue
            w[longs] += 1.0 / len(longs)
            n_long.append(len(longs))
        W.iloc[i] = w.to_numpy()
        n_short.append(n)
    nz = [x for x in n_short if x > 0]
    return W, {"rebalances": int(len(n_short)), "rebalances_with_positions": int(len(nz)), "short_names_median": float(np.median(nz)) if nz else 0.0,
               "short_names_min": int(min(nz)) if nz else 0, "short_names_max": int(max(nz)) if nz else 0,
               "long_names_median": float(np.median(n_long)) if n_long else None}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/supply_rank_batch54.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 54 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch54", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch54.json"
    if res_file.exists():
        sys.exit("batch 54 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv"]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("needs the fold-in data step first; missing: " + ", ".join(missing))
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
    elig = (B22.quoted_frame(C) >= f["min_price"]) & (dv >= f["min_dollar_volume"])
    reb = period_end(idx, en["rebalance"])
    hedges = sorted(set(SECTOR_ETF.values()) | {"SPY"})
    hedge_col = {sym: SECTOR_ETF.get(sic_group((sic.get(sym) or {}).get("sic")) or "", "SPY") for sym in C.columns}
    cols = C.columns.append(pd.Index(hedges))
    R = pd.concat([C, E[hedges]], axis=1).pct_change(fill_method=None)
    bps_col = pd.Series({c: (en["bps"]["etf"] if c in hedges else en["bps"]["stock"]) for c in cols})
    borrow_col = pd.Series({c: (0.0 if c in hedges else en["borrow_pa"]) for c in cols})
    cnts = {w: event_counts(events, idx, C.columns, w) for w in sorted({b["window"] for b in SPEC["books"].values()} | {SPEC["books"]["supply12_ls"]["clean_window"]})}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    info = {"events": {"total": int(len(events)), "names": int(events["symbol"].nunique()), "first": str(events["date"].min().date()), "last": str(events["date"].max().date()),
                       "by_year": {int(k): int(v) for k, v in events["date"].dt.year.value_counts().sort_index().items()}},
            "eligible_names_median": float(elig[reb].sum(axis=1).median()), "last_bar": str(idx[-1].date())}
    books, books0, thin = {}, {}, {}
    for k, b in SPEC["books"].items():
        cnt = cnts[b["window"]].reindex(columns=cols).fillna(0.0)
        cl = cnts[b["clean_window"]].reindex(columns=cols).fillna(0.0) if b["hedge"] == "clean_names" else None
        el = elig.reindex(columns=cols).fillna(False)
        W, inf = weights(cnt, el, reb, b, hedge_col, cl, cols)
        net, gross = book_returns(W, R, rf, bps_col, borrow_col, en["vol_target_pa"], en["vol_window"], en["gross_cap"])
        books[k], books0[k] = net, gross
        info[k] = inf
        thin[k] = inf["short_names_median"] < f["min_short_names"] or len(net) < 252
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "info": info, "results": {}, "regimes": {}}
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
        sc["tier_v33"] = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                          else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        if thin.get(k):
            sc["why"] = f"too few names or sessions: {info[k]}"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch54_{k}.csv", header=True)
    row = RG.record(name="batch54", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 54: SEC supply events as a monthly cross-sectional book (6m/12m counts, SPY, clean-name and sector hedges); first on the sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("INFO " + json.dumps(info, default=str))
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
