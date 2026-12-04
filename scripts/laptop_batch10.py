"""Batch 10 (docs/29, "Batch 10: FOMC cycle, options-expiry week, turn of the year, VIX term structure"), laptop data
route. Registered before it runs. Searches only bars up to 2025-06-30; the holdout is not read.

Books (all new; none is a part of blend_v6):
  fomc_cycle_spy      SPY held in the even weeks of the FOMC cycle (Cieslak, Morse & Vissing-Jorgensen 2019): with
                      day 0 the scheduled announcement day, the sessions -1..3, 9..13, 19..23 and 29..33; T-bills
                      otherwise. Day t earns close t-1 to close t.
  opex_week_spy       SPY held over each monthly options-expiration week: the sessions from that week's Monday to the
                      third Friday (the session before it when that Friday is a holiday).
  turn_of_year_iwm    long IWM, short SPY on sessions from December 15 to January 15 (small caps' turn-of-year effect).
  vix_term_spy        SPY when the VIX closes below the 3-month VIX (^VIX3M) at the close before, else T-bills.
  blend_v10           vol_managed_spy + batch 9's candidates (auction_cycle_tlt, fomc_drift_spy) + every book here that
                      clears the candidate bars, batch 3's blend rule.

Costs SPY 0.75 bps, IWM 1 bp a side, borrow 0.5% a year. Tiers as batch 9; a book can pass.

  python scripts/laptop_batch10.py fingerprint | run
Writes <DAISY_RESEARCH_DATA>/books/batch10.json and batch10_<book>.csv. Research, not advice.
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
from etf_books_batch import SPEC as B3, blend, stats, yearly  # noqa: E402
from flow_batch5 import held_book  # noqa: E402
import laptop_data as LD  # noqa: E402
import laptop_batch9 as B9  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch10", "data": "laptop route: Yahoo adjclose (SPY, IWM, ^VIX, ^VIX3M), FRED DTB3, federalreserve.gov FOMC",
    "holdout_from": "2025-07-01", "symbols": ["SPY", "IWM", "^VIX", "^VIX3M"],
    "bps": {"SPY": 0.75, "IWM": 1.0}, "borrow_pa": 0.005,
    "books": {
        "fomc_cycle_spy": {"days": [[-1, 3], [9, 13], [19, 23], [29, 33]]},
        "opex_week_spy": {},
        "turn_of_year_iwm": {"from": [12, 15], "to": [1, 15]},
        "vix_term_spy": {},
    },
    "blend_core": ["vol_managed_spy", "auction_cycle_tlt", "fomc_drift_spy"], "blend": B3["blend"],
    "prior_files": {"vol_managed_spy": "batch9_book_vol_managed_spy.csv", "auction_cycle_tlt": "batch9_book_auction_cycle_tlt.csv",
                    "fomc_drift_spy": "batch9_book_fomc_drift_spy.csv"},
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "keeper": {"sharpe": 1.1},
    "pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 119, "this_batch": 5, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 10 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    lg = (sp or SPEC)["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def fomc_cycle(idx: pd.DatetimeIndex, events: np.ndarray, days: list) -> np.ndarray:
    """True on sessions in the listed day ranges relative to the latest announcement (day -1 = the session before)."""
    held = np.zeros(len(idx), dtype=bool)
    for e in events:
        for a, b in days:
            held[max(0, e + a):min(len(idx), e + b + 1)] = True
    return held


def opex_weeks(idx: pd.DatetimeIndex) -> np.ndarray:
    held = np.zeros(len(idx), dtype=bool)
    for p in sorted(set(idx.to_period("M"))):
        first = pd.Timestamp(p.start_time).normalize()
        fri = first + pd.Timedelta(days=(4 - first.weekday()) % 7 + 14)        # third Friday
        exp = idx[idx <= fri]
        if not len(exp) or exp[-1] < fri - pd.Timedelta(days=3):
            continue
        mon = fri - pd.Timedelta(days=4)
        held |= (idx >= mon) & (idx <= exp[-1])
    return held


def build(close: pd.DataFrame, rf: pd.Series, fom: pd.DataFrame, sp: dict) -> tuple[pd.DataFrame, dict]:
    idx = close.index
    ret = close[["SPY", "IWM"]].pct_change(fill_method=None)
    out, info = {}, {}
    ev = B9.snap(fom["date"], idx)
    held = fomc_cycle(idx, ev, sp["books"]["fomc_cycle_spy"]["days"])
    info["fomc_cycle_spy"] = {"events": int(len(ev)), "share_of_days": round(float(held.mean()), 3)}
    fc = held_book(ret[["SPY"]], pd.DataFrame({"SPY": held.astype(float)}, index=idx), rf, sp["bps"], sp["borrow_pa"])
    out["fomc_cycle_spy"] = fc.where(np.arange(len(idx)) >= (ev[0] - 2 if len(ev) else len(idx)))   # from the first cycle
    held = opex_weeks(idx)
    info["opex_week_spy"] = {"share_of_days": round(float(held.mean()), 3)}
    out["opex_week_spy"] = held_book(ret[["SPY"]], pd.DataFrame({"SPY": held.astype(float)}, index=idx), rf, sp["bps"], sp["borrow_pa"])
    b = sp["books"]["turn_of_year_iwm"]
    md = idx.month * 100 + idx.day
    held = (md >= b["from"][0] * 100 + b["from"][1]) | (md <= b["to"][0] * 100 + b["to"][1])
    W = pd.DataFrame({"IWM": held * 1.0, "SPY": held * -1.0}, index=idx)
    out["turn_of_year_iwm"] = held_book(ret[["IWM", "SPY"]], W, rf, sp["bps"], sp["borrow_pa"])
    sig = (close["^VIX"] < close["^VIX3M"]).where(close["^VIX3M"].notna() & close["^VIX"].notna())
    w = sig.shift(1)                                  # decided at the close before
    W = pd.DataFrame({"SPY": w.fillna(0.0).astype(float)}, index=idx)
    vb = held_book(ret[["SPY"]], W, rf, sp["bps"], sp["borrow_pa"])
    out["vix_term_spy"] = vb.where(w.notna())
    info["vix_term_spy"] = {"from": str(w.dropna().index[0].date()) if w.notna().any() else None,
                            "share_in_spy": round(float(w.dropna().mean()), 3) if w.notna().any() else None}
    books = pd.DataFrame(out)
    return books.where(books.notna().cumsum() > 0), info


def study(close: pd.DataFrame, tb: pd.Series, fom: pd.DataFrame, prior: dict, sp: dict | None = None) -> dict:
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    close = close[(close.index < cut)]
    close = close[close["SPY"].notna()]                      # SPY's sessions are the calendar
    rf = tb.reindex(close.index).ffill().fillna(0.0) / 252
    books, info = build(close, rf, fom[fom["date"] < cut], sp)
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

    cand = []
    for k in books.columns:
        st = stats(books[k], rf)
        ok = "note" not in st and st["sharpe"] >= c["sharpe"] and min(st["halves_sharpe"]) > 0 and st["t"] >= c["t"]
        r = books[k].dropna()
        res["books"][k] = {**st, **grade(st), "candidate": bool(ok),
                           "corr_spy_daily": round(float(r.corr(spy.reindex(r.index))), 3) if len(r) > 120 else None,
                           "years_ret": yearly(books[k])}
        if ok:
            cand.append(k)
    res["candidates"] = cand
    allb = books.join(pd.DataFrame(prior).reindex(books.index)).join(spy.rename("SPY"))
    res["corr_monthly"] = (((1 + allb).groupby(allb.index.to_period("M")).prod(min_count=1) - 1).corr().round(2)).to_dict()
    cols = [x for x in dict.fromkeys(sp["blend_core"] + cand) if x in allb.columns]
    bl = blend(allb[cols], rf, sp["blend"])["ret"]
    bl = bl[bl.index >= bl.dropna().index[0]] if bl.notna().any() else bl
    st = stats(bl, rf)
    res["blends"]["blend_v10"] = {**st, **grade(st), "books": cols, "years_ret": yearly(bl),
                                  "gap_to_goal": None if "note" in st else round(st["sharpe"] - p["sharpe"], 3),
                                  "spy_same_window": stats(spy.reindex(bl.dropna().index), rf)}
    series = {**{f"book_{k}": books[k] for k in books.columns}, "blend_v10": bl}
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
        sys.exit("usage: python scripts/laptop_batch10.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 10 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = LD.DATA / "books"
    res_file = folder / "batch10.json"
    if res_file.exists():
        sys.exit("batch 10 already ran; a rerun would be a new trial. Register a new batch instead")
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in SPEC["prior_files"].items()}
    close = LD.closes(SPEC["symbols"])
    res = study(close, LD.tbill(), B9.fomc(), prior)
    series = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch10_{k}.csv", header=True)
    print("EVENTS " + json.dumps(res["events"]))
    print("YEARS " + json.dumps({k: v["years_ret"] for k, v in {**res["books"], **res["blends"]}.items()}))
    print("CORR " + json.dumps(res["corr_monthly"]))
    keys = ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "corr_spy_daily", "candidate", "verdict", "keeper")
    print(json.dumps({"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"], "candidates": res["candidates"],
                      "books": {k: {x: v.get(x) for x in keys} for k, v in res["books"].items()},
                      "blend": {x: res["blends"]["blend_v10"].get(x) for x in keys + ("books", "checks", "gap_to_goal")},
                      "spy_same_window": res["blends"]["blend_v10"]["spy_same_window"].get("sharpe")}, default=str))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
