"""Batch 12 (docs/29, "Batch 12: volatility carry, panic rebounds, dual momentum"), laptop data route. Registered
before it runs. Searches only bars up to 2025-06-30; the holdout is not read.

Books (all new; none is a part of blend_v6):
  vix_carry_short   short VIXY (short-term VIX futures ETF) at weight 0.5 on sessions after a close where the VIX is
                    below the 3-month VIX (contango), else T-bills (the volatility risk premium, Simon & Campasano 2014).
  vix_spike_spy     SPY held for the 5 sessions after any close where the VIX is at least 20% above its own 20-session
                    average (buying panics), else T-bills.
  dual_mom_spy_ief  each month end: SPY if SPY's 12-month return beat T-bills and IEF's, else IEF if IEF beat T-bills,
                    else T-bills (Antonacci-style dual momentum), traded the next close.
  blend_v12_all     every candidate from batches 9 to 12 (vol_managed_spy always in), batch 3's blend rule.
  blend_v12_lowcorr vol_managed_spy + every candidate from batches 9 to 12 with |daily corr with SPY| under 0.3.

Costs SPY 0.75 bps, IEF 2 bps, VIXY 10 bps a side, borrow 0.5% (VIXY 3% a year). Tiers as batch 9; a book can pass.

  python scripts/laptop_batch12.py fingerprint | run
Writes <DAISY_RESEARCH_DATA>/books/batch12.json and batch12_<book>.csv. Research, not advice.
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
from etf_books_batch import SPEC as B3, blend, drift_book, period_end, stats, yearly  # noqa: E402
from flow_batch5 import held_book  # noqa: E402
import laptop_data as LD  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch12", "data": "laptop route: Yahoo adjclose (SPY, IEF, VIXY, ^VIX, ^VIX3M), FRED DTB3",
    "holdout_from": "2025-07-01", "symbols": ["SPY", "IEF", "VIXY", "^VIX", "^VIX3M"],
    "bps": {"SPY": 0.75, "IEF": 2.0, "VIXY": 10.0},
    "borrow_pa": {"default": 0.005, "VIXY": 0.03}, "spread_pa": 0.015,
    "books": {
        "vix_carry_short": {"asset": "VIXY", "weight": -0.5},
        "vix_spike_spy": {"ratio": 1.2, "avg": 20, "hold": 5},
        "dual_mom_spy_ief": {"look": 252, "lag": 1},
    },
    "blend_core": ["vol_managed_spy"], "lowcorr_max": 0.3, "blend": B3["blend"],
    "prior_files": {"vol_managed_spy": "batch9_book_vol_managed_spy.csv", "auction_cycle_tlt": "batch9_book_auction_cycle_tlt.csv",
                    "fomc_drift_spy": "batch9_book_fomc_drift_spy.csv", "fomc_cycle_spy": "batch10_book_fomc_cycle_spy.csv",
                    "vix_term_spy": "batch10_book_vix_term_spy.csv"},
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "keeper": {"sharpe": 1.1},
    "pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 130, "this_batch": 5, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 12 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    lg = (sp or SPEC)["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def build(close: pd.DataFrame, rf: pd.Series, sp: dict) -> tuple[pd.DataFrame, dict]:
    idx = close.index
    ret = close[["SPY", "IEF", "VIXY"]].pct_change(fill_method=None)
    out, info = {}, {}
    vix, v3 = close["^VIX"], close["^VIX3M"]
    b = sp["books"]["vix_carry_short"]
    sig = (vix < v3).where(vix.notna() & v3.notna()).shift(1)            # decided at the close before
    live = sig.notna() & ret["VIXY"].notna()
    W = pd.DataFrame({"VIXY": sig.fillna(0.0).astype(float) * b["weight"]}, index=idx)
    out["vix_carry_short"] = held_book(ret[["VIXY"]].fillna(0.0), W, rf, sp["bps"], sp["borrow_pa"]["VIXY"]).where(live.cumsum() > 0)
    info["vix_carry_short"] = {"from": str(idx[live.to_numpy()][0].date()) if live.any() else None,
                               "share_short": round(float(sig[live].mean()), 3) if live.any() else None}
    b = sp["books"]["vix_spike_spy"]
    spike = (vix >= b["ratio"] * vix.rolling(b["avg"]).mean()).fillna(False).to_numpy()
    held = np.zeros(len(idx), dtype=bool)
    for i in np.flatnonzero(spike):
        held[i + 1:i + 1 + b["hold"]] = True
    out["vix_spike_spy"] = held_book(ret[["SPY"]], pd.DataFrame({"SPY": held.astype(float)}, index=idx), rf, sp["bps"], sp["borrow_pa"]["default"])
    info["vix_spike_spy"] = {"spikes": int(spike.sum()), "share_of_days": round(float(held.mean()), 3)}
    b = sp["books"]["dual_mom_spy_ief"]
    bills = (1 + rf).rolling(b["look"]).apply(np.prod, raw=True) - 1
    rs, ri = close["SPY"] / close["SPY"].shift(b["look"]) - 1, close["IEF"] / close["IEF"].shift(b["look"]) - 1
    pe = period_end(idx, "month") & rs.notna().to_numpy() & ri.notna().to_numpy()
    tgt = pd.DataFrame(np.nan, index=idx, columns=["SPY", "IEF"])
    for i in np.flatnonzero(pe):
        if rs.iloc[i] > bills.iloc[i] and rs.iloc[i] > ri.iloc[i]:
            tgt.iloc[i] = [1.0, 0.0]
        elif ri.iloc[i] > bills.iloc[i]:
            tgt.iloc[i] = [0.0, 1.0]
        else:
            tgt.iloc[i] = [0.0, 0.0]
    dm = drift_book(ret[["SPY", "IEF"]], tgt, rf, sp["bps"], sp["borrow_pa"], sp["spread_pa"], b["lag"])["ret"]
    first = tgt.dropna().index
    out["dual_mom_spy_ief"] = dm.where(pd.Series(idx >= (first[0] if len(first) else idx[-1] + pd.Timedelta(days=1)), index=idx))
    t = tgt.dropna()
    info["dual_mom_spy_ief"] = {"months": int(len(t)), "share_spy": round(float(t["SPY"].mean()), 3) if len(t) else None,
                                "share_ief": round(float(t["IEF"].mean()), 3) if len(t) else None}
    books = pd.DataFrame(out)
    return books.where(books.notna().cumsum() > 0), info


def study(close: pd.DataFrame, tb: pd.Series, prior: dict, sp: dict | None = None) -> dict:
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    close = close[(close.index < cut)]
    close = close[close["SPY"].notna()]                      # SPY's sessions are the calendar
    rf = tb.reindex(close.index).ffill().fillna(0.0) / 252
    books, info = build(close, rf, sp)
    spy = close["SPY"].pct_change(fill_method=None)
    bar = ledger_bar(sp)
    p, c = sp["pass"], sp["candidate"]
    res = {"batch": sp["batch"], "fingerprint": fingerprint(), "ledger_t_bar": bar, "events": info,
           "trials_after": sp["ledger"]["before"] + sp["ledger"]["this_batch"], "books": {}, "blends": {}}

    def grade(st: dict) -> dict:
        if "note" in st:
            return {"checks": {}, "verdict": "not in data", "keeper": False}
        ch = {"sharpe": st["sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
              "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar}
        return {"checks": ch, "verdict": "passes" if all(ch.values()) else "fails",
                "keeper": bool(st["sharpe"] >= sp["keeper"]["sharpe"] and st["t"] >= bar)}

    def corr_spy(r: pd.Series) -> float | None:
        r = r.dropna()
        return round(float(r.corr(spy.reindex(r.index))), 3) if len(r) > 120 else None

    cand = []
    for k in books.columns:
        st = stats(books[k], rf)
        ok = "note" not in st and st["sharpe"] >= c["sharpe"] and min(st["halves_sharpe"]) > 0 and st["t"] >= c["t"]
        res["books"][k] = {**st, **grade(st), "candidate": bool(ok), "corr_spy_daily": corr_spy(books[k]),
                           "years_ret": yearly(books[k])}
        if ok:
            cand.append(k)
    res["candidates"] = cand
    pri = pd.DataFrame(prior).reindex(books.index)
    allb = books.join(pri).join(spy.rename("SPY"))
    res["corr_monthly"] = (((1 + allb).groupby(allb.index.to_period("M")).prod(min_count=1) - 1).corr().round(2)).to_dict()
    every = list(dict.fromkeys(sp["blend_core"] + list(pri.columns) + cand))
    low = [k for k in every if k in sp["blend_core"] or abs(corr_spy(allb[k]) or 1.0) < sp["lowcorr_max"]]
    res["prior_corr_spy"] = {k: corr_spy(pri[k]) for k in pri.columns}
    series = {f"book_{k}": books[k] for k in books.columns}
    for name, cols in (("blend_v12_all", every), ("blend_v12_lowcorr", low)):
        bl = blend(allb[cols], rf, sp["blend"])["ret"]
        bl = bl[bl.index >= bl.dropna().index[0]] if bl.notna().any() else bl
        st = stats(bl, rf)
        res["blends"][name] = {**st, **grade(st), "books": cols, "years_ret": yearly(bl),
                               "gap_to_goal": None if "note" in st else round(st["sharpe"] - p["sharpe"], 3),
                               "spy_same_window": stats(spy.reindex(bl.dropna().index), rf)}
        series[name] = bl
    try:
        from sharpe_windows import window_table
        res["sharpe_table"] = {k: window_table(v, rf, sp["holdout_from"]) for k, v in {"SPY": spy, **series}.items()}
    except Exception as e:
        res["sharpe_table_error"] = repr(e)
    res["_series"] = series
    return res


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/laptop_batch12.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 12 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = LD.DATA / "books"
    res_file = folder / "batch12.json"
    if res_file.exists():
        sys.exit("batch 12 already ran; a rerun would be a new trial. Register a new batch instead")
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in SPEC["prior_files"].items()}
    close = LD.closes(SPEC["symbols"])
    res = study(close, LD.tbill(), prior)
    series = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch12_{k}.csv", header=True)
    print("EVENTS " + json.dumps(res["events"]))
    print("YEARS " + json.dumps({k: v["years_ret"] for k, v in {**res["books"], **res["blends"]}.items()}))
    print("CORR " + json.dumps(res["corr_monthly"]) + " PRIOR_CORR_SPY " + json.dumps(res["prior_corr_spy"]))
    keys = ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "corr_spy_daily", "candidate", "verdict", "keeper")
    print(json.dumps({"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"], "candidates": res["candidates"],
                      "books": {k: {x: v.get(x) for x in keys} for k, v in res["books"].items()},
                      "blends": {n: {**{x: b.get(x) for x in keys + ("books", "checks", "gap_to_goal")},
                                     "spy_same_window": b["spy_same_window"].get("sharpe")} for n, b in res["blends"].items()}}, default=str))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
