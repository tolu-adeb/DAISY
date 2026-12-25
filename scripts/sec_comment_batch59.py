"""Batch 59: SEC staff comment letters (protocol v3.3 rules, v3.4 sample; server runner; auto queue).

New data for the search. When the SEC's Division of Corporation Finance reviews a company's filings it sends comment
letters (EDGAR form type UPLOAD) and the company answers (CORRESP). Both are made public on EDGAR together, no earlier
than 20 business days after the review closes, so the filing date in form.idx is the day the market could first read
them. The question: does a public comment-letter release carry a drift, and does a protracted or repeated review carry
more? Rules fixed here before any return is read:
  cl20_short        short 20 sessions after a release day (UPLOAD or CORRESP, one per company per day), counting at most
                    one release per company per 90 days (the letters of one review are posted in a burst)
  cl20_long         the same release days, long 20 sessions (the other side, registered so a sign surprise is a trial)
  cl_heavy20_short  short 20 sessions after a release day when the company has had >= 4 release days in the trailing 126
                    sessions, this one included (a long-running or repeated review), one per company per 90 days
  cl_count12_short  batch 54's monthly book: at each month end, every eligible name (price >= $5, 63-day median dollar
                    volume >= $2m) with >= 3 release days in the trailing 252 sessions, equal-weight short, SPY long,
                    10% vol target, gross cap 2, 10 bps a side + 5%/yr borrow on stocks, 3 bps on SPY
Event books: batch 22 engine (2% an event, short gross capped 50%, SPY hedge, borrow 5%, 10 bps a side). Scoring v3.3
(Sharpe 1.2 + profit-factor goal, alpha t at the ledger bar, DSR, cost stress, regimes, per-year PF, 2.0 stretch flag);
a book with fewer than MIN_EVENTS events used, or a count book with a median under 30 names, reads "not in data" and its
trial still counts. Data: form.idx rows for UPLOAD and CORRESP kept for pool CIKs (fetch step, research/sec_index_comment,
2015 to the current quarter), pool bars to SAMPLE_END. Trials 4 (353 -> 357).

  cd ~/abg-next && .venv/bin/python scripts/sec_comment_batch59.py fetch | fingerprint | run   (or the batch runner)
Writes <data>/research/books/batch59.json and batch59_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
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
import sec_events_batch22 as B22  # noqa: E402
from etf_books_batch import period_end  # noqa: E402
from supply_rank_batch54 import book_returns, event_counts, weights  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": 1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch59", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "index_years": [2015, 2026], "index_forms": ["UPLOAD", "CORRESP"], "store": "sec_index_comment",
    "release_dedupe_days": 90, "heavy": {"window": 126, "min_release_days": 4},
    "event_books": {"cl20_short": {"events": "release", "rule": SHORT20}, "cl20_long": {"events": "release", "rule": LONG20},
                    "cl_heavy20_short": {"events": "heavy", "rule": SHORT20}},
    "count_books": {"cl_count12_short": {"window": 252, "min_events": 3, "hedge": "SPY"}},
    "filters": {"min_price": 5.0, "min_dollar_volume": 2e6, "dv_window": 63, "min_short_names": 30},
    "engine": {"vol_target_pa": 0.10, "vol_window": 63, "gross_cap": 2.0, "bps": {"stock": 10.0, "etf": 3.0}, "borrow_pa": 0.05, "rebalance": "month"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 353, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 59 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def pool_ciks(data: Path) -> set[int]:
    clean = data / "research" / S26.POOL
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    return {int(v["cik"]) for k, v in sic.items() if k in kept and v and v.get("cik")}


def fetch(s, data: Path) -> dict:
    """form.idx rows for UPLOAD and CORRESP, kept only for pool CIKs. The current quarter is fetched again on every call
    (its file is not treated as cached) so the last complete month is in it."""
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / SPEC["store"]
    out.mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    forms = set(SPEC["index_forms"])
    ciks = pool_ciks(data)
    now = pd.Timestamp.now(tz="America/New_York")
    cur = (now.year, (now.month - 1) // 3 + 1)
    rep = {}
    with httpx.Client(timeout=180.0, follow_redirects=True) as cl:
        for y in range(SPEC["index_years"][0], SPEC["index_years"][1] + 1):
            for q in range(1, 5):
                if (y, q) > cur:
                    continue
                f = out / f"form_{y}Q{q}.csv"
                if f.exists() and (y, q) != cur:
                    rep[f"{y}Q{q}"] = "cached"
                    continue
                time.sleep(0.2)
                r = cl.get(f"https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{q}/form.idx", headers=sh)
                if r.status_code != 200:
                    rep[f"{y}Q{q}"] = f"HTTP {r.status_code}"
                    continue
                df = B22.parse_index(r.text, forms)
                total = {k: int(v) for k, v in df["form"].value_counts().items()}
                df = df[df["cik"].isin(ciks)]
                df.to_csv(f, index=False)
                rep[f"{y}Q{q}"] = {"all": total, "pool": {k: int(v) for k, v in df["form"].value_counts().items()}}
    return rep


def _dedupe(e: pd.DataFrame, days: int) -> pd.DataFrame:
    keep, last = [], {}
    for sym, d in zip(e["symbol"], e["date"]):
        p = last.get(sym)
        ok = p is None or (d - p).days > days
        keep.append(ok)
        if ok:
            last[sym] = d
    return e[pd.Series(keep, index=e.index)]


def all_events(data: Path, sic: dict, kept: set, idx: pd.DatetimeIndex) -> tuple[dict[str, pd.DataFrame], dict]:
    """release: one row per company per release day (UPLOAD or CORRESP). heavy: release days with >= heavy.min_release_days
    release days in the trailing heavy.window sessions (this one included). Both then at most one per company per
    release_dedupe_days. days: every release day, undeduped, for the count book."""
    sym_of = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    files = sorted((data / "research" / SPEC["store"]).glob("form_*.csv"))
    df = pd.concat([pd.read_csv(f, dtype={"form": str}) for f in files], ignore_index=True) if files else pd.DataFrame(columns=["form", "company", "cik", "date"])
    df["symbol"] = df["cik"].map(sym_of)
    df = df[df["symbol"].notna() & df["form"].isin(SPEC["index_forms"])].copy()
    df["date"] = pd.to_datetime(df["date"])
    days = df.drop_duplicates(["symbol", "date"]).sort_values(["symbol", "date"])[["symbol", "date"]].copy()
    days["form"] = "release"
    rep = {"index_rows_mapped": int(len(df)), "forms": {k: int(v) for k, v in df["form"].value_counts().items()},
           "release_days": int(len(days)), "names": int(days["symbol"].nunique())}
    # trailing release-day count at each release day (sessions): position of the day on the pool calendar
    pos = idx.searchsorted(days["date"].values, side="left")
    days = days.assign(pos=pos)
    heavy_rows = []
    hw, hmin = SPEC["heavy"]["window"], SPEC["heavy"]["min_release_days"]
    for sym, g in days.groupby("symbol"):
        p = g["pos"].to_numpy()
        n = np.array([int(((p > x - hw) & (p <= x)).sum()) for x in p])
        heavy_rows.append(g[n >= hmin])
    heavy = pd.concat(heavy_rows, ignore_index=True) if heavy_rows else days.iloc[0:0]
    out = {"release": _dedupe(days, SPEC["release_dedupe_days"])[["symbol", "date", "form"]].sort_values("date"),
           "heavy": _dedupe(heavy.sort_values(["symbol", "date"]), SPEC["release_dedupe_days"])[["symbol", "date", "form"]].sort_values("date"),
           "days": days[["symbol", "date"]].sort_values("date")}
    for k in ("release", "heavy"):
        e = out[k]
        rep[k] = {"events": int(len(e)), "names": int(e["symbol"].nunique()),
                  "by_year": {int(a): int(b) for a, b in e["date"].dt.year.value_counts().sort_index().items()}}
    return out, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/sec_comment_batch59.py fetch | fingerprint | run")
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
    if argv[0] == "fetch":
        print(json.dumps(fetch(s, data)))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 59 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch59", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch59.json"
    if res_file.exists():
        sys.exit("batch 59 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    ires = sorted((data / "research" / SPEC["store"]).glob("form_*.csv"))
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv"]
    missing = [str(p) for p in need if not p.exists()]
    if missing or not ires:
        sys.exit("needs the fold-in data and `fetch` first; missing: " + ", ".join(missing + ([] if ires else [SPEC["store"]])))
    prov = RG.provenance(Path(__file__), need + ires, base=data)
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
    ev, ev_rep = all_events(data, sic, kept, idx)
    ev = {k: v[v["date"] <= end] for k, v in ev.items()}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    for k, b in SPEC["event_books"].items():
        e = ev[b["events"]]
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
    f, en = SPEC["filters"], SPEC["engine"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    elig = (B22.quoted_frame(C) >= f["min_price"]) & (dv >= f["min_dollar_volume"])
    reb = period_end(idx, en["rebalance"])
    hedges = ["SPY"]
    cols = C.columns.append(pd.Index(hedges))
    R = pd.concat([C, E[hedges]], axis=1).pct_change(fill_method=None)
    bps_col = pd.Series({c: (en["bps"]["etf"] if c in hedges else en["bps"]["stock"]) for c in cols})
    borrow_col = pd.Series({c: (0.0 if c in hedges else en["borrow_pa"]) for c in cols})
    info["eligible_names_median"] = float(elig[reb].sum(axis=1).median())
    for k, b in SPEC["count_books"].items():
        cnt = event_counts(ev["days"], idx, C.columns, b["window"]).reindex(columns=cols).fillna(0.0)
        el = elig.reindex(columns=cols).fillna(False)
        W, inf = weights(cnt, el, reb, b, None, None, cols)
        net, gross = book_returns(W, R, rf, bps_col, borrow_col, en["vol_target_pa"], en["vol_window"], en["gross_cap"])
        books[k], books0[k], info[k] = net, gross, inf
        thin[k] = inf["short_names_median"] < f["min_short_names"] or len(net) < 252
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}}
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
            sc["why"] = f"too few events, names or sessions: {info[k]}"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch59_{k}.csv", header=True)
    row = RG.record(name="batch59", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 59: SEC comment-letter releases (UPLOAD/CORRESP) as event shorts and longs, heavy reviews, and a monthly count book; sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep, default=str))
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
