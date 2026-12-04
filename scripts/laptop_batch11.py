"""Batch 11 (docs/29, "Batch 11: diversifiers away from equities"), laptop data route. Registered before it runs.
Searches only bars up to 2025-06-30; the holdout is not read. Batches 9 and 10 found books that mostly move with SPY;
this batch looks for books that do not.

Books (all new; none is a part of blend_v6):
  commodity_xs_mom   8 commodity ETFs (DBA, DBB, DBE, DBP, USO, UNG, SLV, GLD), 12-1 month momentum: long the top 2,
                     short the bottom 2, monthly, traded the next close.
  fx_xs_mom          6 currency ETFs (FXE, FXB, FXY, FXA, FXC, FXF), the same rule.
  bond_tsmom_tlt     TLT long when its 12-month total return beat T-bills over the same 12 months, short otherwise;
                     monthly, traded the next close.
  gold_tsmom         the same rule on GLD.
  blend_v11_all      every candidate from batches 9, 10 and 11 (vol_managed_spy always in), batch 3's blend rule.
  blend_v11_lowcorr  vol_managed_spy + every candidate from batches 9 to 11 whose full-sample daily correlation with
                     SPY is under 0.3 in absolute value, batch 3's blend rule.

Costs: commodity and currency ETFs 5 bps a side, TLT and GLD 2 bps, borrow 1% a year on commodity/currency shorts and
0.5% on TLT/GLD, 1.5% a year on gross above 1x. Tiers as batch 9; a book can pass.

  python scripts/laptop_batch11.py fingerprint | run
Writes <DAISY_RESEARCH_DATA>/books/batch11.json and batch11_<book>.csv. Research, not advice.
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
from etf_books_batch import SPEC as B3, blend, drift_book, period_end, rank_targets, stats, yearly  # noqa: E402
import laptop_data as LD  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
COMMOD = ["DBA", "DBB", "DBE", "DBP", "USO", "UNG", "SLV", "GLD"]
FX = ["FXE", "FXB", "FXY", "FXA", "FXC", "FXF"]
SPEC = {
    "batch": "batch11", "data": "laptop route: Yahoo adjclose, FRED DTB3",
    "holdout_from": "2025-07-01", "symbols": sorted(set(["SPY", "TLT"] + COMMOD + FX)),
    "bps": {**{c: 5.0 for c in COMMOD + FX}, "TLT": 2.0, "GLD": 2.0},
    "borrow_pa": {"default": 0.01, "TLT": 0.005, "GLD": 0.005}, "spread_pa": 0.015,
    "books": {
        "commodity_xs_mom": {"universe": COMMOD, "look": 252, "skip": 21, "n": 2, "lag": 1},
        "fx_xs_mom": {"universe": FX, "look": 252, "skip": 21, "n": 2, "lag": 1},
        "bond_tsmom_tlt": {"asset": "TLT", "look": 252, "lag": 1},
        "gold_tsmom": {"asset": "GLD", "look": 252, "lag": 1},
    },
    "blend_core": ["vol_managed_spy"], "lowcorr_max": 0.3, "blend": B3["blend"],
    "prior_files": {"vol_managed_spy": "batch9_book_vol_managed_spy.csv", "auction_cycle_tlt": "batch9_book_auction_cycle_tlt.csv",
                    "fomc_drift_spy": "batch9_book_fomc_drift_spy.csv", "fomc_cycle_spy": "batch10_book_fomc_cycle_spy.csv",
                    "vix_term_spy": "batch10_book_vix_term_spy.csv"},
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "keeper": {"sharpe": 1.1},
    "pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 124, "this_batch": 6, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 11 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    lg = (sp or SPEC)["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def tsmom_targets(close: pd.Series, rf_daily: pd.Series, look: int) -> pd.DataFrame:
    """+1 when the trailing ``look``-session total return beat T-bills over the same sessions, else -1, at month ends."""
    past = close / close.shift(look) - 1
    bills = (1 + rf_daily.reindex(close.index).fillna(0.0)).rolling(look).apply(np.prod, raw=True) - 1
    sig = np.sign(past - bills)
    pe = period_end(close.index, "month")
    return pd.DataFrame({close.name: np.where(pe & sig.notna().to_numpy(), sig, np.nan)}, index=close.index)


def build(close: pd.DataFrame, rf: pd.Series, sp: dict) -> tuple[pd.DataFrame, dict]:
    ret = close.pct_change(fill_method=None)
    out, info = {}, {}
    for name in ("commodity_xs_mom", "fx_xs_mom"):
        b = sp["books"][name]
        c = close[b["universe"]]
        tgt = rank_targets(c, b["look"], b["skip"], b["n"], "month")
        first = tgt.dropna(how="all").index
        info[name] = {"first_trade": str(first[0].date()) if len(first) else None,
                      "names_from": {k: str(v.first_valid_index().date()) for k, v in c.items() if v.first_valid_index() is not None}}
        out[name] = drift_book(ret[b["universe"]], tgt, rf, sp["bps"], sp["borrow_pa"], sp["spread_pa"], b["lag"])["ret"].where(
            pd.Series(np.arange(len(c)) >= (c.index.get_loc(first[0]) if len(first) else len(c)), index=c.index))
    for name in ("bond_tsmom_tlt", "gold_tsmom"):
        b = sp["books"][name]
        tgt = tsmom_targets(close[b["asset"]], rf, b["look"])
        first = tgt.dropna().index
        info[name] = {"first_trade": str(first[0].date()) if len(first) else None,
                      "share_long": round(float((tgt.dropna() > 0).mean().iloc[0]), 3) if len(first) else None}
        bk = drift_book(ret[[b["asset"]]], tgt, rf, sp["bps"], sp["borrow_pa"], sp["spread_pa"], b["lag"])["ret"]
        out[name] = bk.where(pd.Series(np.arange(len(bk)) >= (bk.index.get_loc(first[0]) if len(first) else len(bk)), index=bk.index))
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
    for name, cols in (("blend_v11_all", every), ("blend_v11_lowcorr", low)):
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
        sys.exit("usage: python scripts/laptop_batch11.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 11 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = LD.DATA / "books"
    res_file = folder / "batch11.json"
    if res_file.exists():
        sys.exit("batch 11 already ran; a rerun would be a new trial. Register a new batch instead")
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in SPEC["prior_files"].items()}
    close = LD.closes(SPEC["symbols"])
    res = study(close, LD.tbill(), prior)
    series = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch11_{k}.csv", header=True)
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
