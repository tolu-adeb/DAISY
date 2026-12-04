"""Flow batch 7 (docs/29, "Flow batch 7"): three more calendar and flow books with 20+ years of data, and one blend
with the kept blend's parts. Registered before it runs. Reads batch 5's bar cache and daily returns.

  tlt_month_start_short  short TLT over the first three trading days of each month: the give-back after the
                         month-end index-extension buying that tlt_month_end rides (untested idea, stated now)
  ief_month_end          tlt_month_end's rule on IEF (7-10 year Treasuries) on the long history: does the effect
                         hold on a second Treasury fund over 2002 to mid-2025
  pre_holiday_spy        hold SPY over each session that comes right before a market holiday (in on the close
                         before it, out on its close); the dates come from the exchange's own session calendar
  blend_v7               SPY + tlt_month_end + rebal_flow_ls + every book here that clears the candidate bars,
                         batch 3's blend rule

Accounting, costs (SPY 0.75 bps, TLT and IEF 2 bps a side), borrow (0.5% a year), splice check and holdout as batches 3
and 5. Bars from 2025-07-01 are never read.

  cd ~/abg-next && .venv/bin/python scripts/flow_batch7.py fingerprint
  cd ~/abg-next && .venv/bin/python scripts/flow_batch7.py run

Writes <data>/research/books/flow_batch7.json and flow7_<book>.csv. Research, not advice.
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
from etf_books_batch import SPEC as B3, blend, month_pos, splice, stats, yearly  # noqa: E402
from flow_batch5 import SPEC as B5, held_book  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "flow_batch7", "holdout_from": "2025-07-01", "symbols": ["SPY", "TLT", "IEF"], "splice": B3["splice"],
    "bps": {"SPY": 0.75, "TLT": 2.0, "IEF": 2.0}, "borrow_pa": 0.005,
    "books": {
        "tlt_month_start_short": {"asset": "TLT", "first_days": 3, "weight": -1.0},
        "ief_month_end": {"asset": "IEF", "last_days": 5, "weight": 1.0},
        "pre_holiday_spy": {"asset": "SPY", "weight": 1.0},
    },
    "blend_base": ["SPY", "tlt_month_end", "rebal_flow_ls"],
    "prior_files": {"tlt_month_end": "etf3_book_tlt_month_end.csv", "rebal_flow_ls": "flow5_book_rebal_flow_ls.csv"},
    "blend": B3["blend"],
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "keeper": {"sharpe": 1.0},
    "blend_pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 106, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Flow batch 7 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    lg = (sp or SPEC)["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def pre_holiday(idx: pd.DatetimeIndex) -> np.ndarray:
    """True on a session whose next session is further away than the next weekday (a market holiday in between).
    The final session is never one (its next session is not in the data)."""
    out = np.zeros(len(idx), dtype=bool)
    for i in range(len(idx) - 1):
        nxt_weekday = idx[i] + pd.offsets.BDay(1)
        out[i] = idx[i + 1] > nxt_weekday
    return out


def build(close: pd.DataFrame, rf: pd.Series, sp: dict) -> pd.DataFrame:
    ret = close.pct_change(fill_method=None)
    s_pos, e_pos = month_pos(close.index)
    out = {}
    b = sp["books"]["tlt_month_start_short"]
    W = pd.DataFrame({b["asset"]: np.where(s_pos <= b["first_days"], b["weight"], 0.0)}, index=close.index)
    out["tlt_month_start_short"] = held_book(ret[[b["asset"]]], W, rf, sp["bps"], sp["borrow_pa"])
    b = sp["books"]["ief_month_end"]
    W = pd.DataFrame({b["asset"]: np.where(e_pos < b["last_days"], b["weight"], 0.0)}, index=close.index)
    out["ief_month_end"] = held_book(ret[[b["asset"]]], W, rf, sp["bps"], sp["borrow_pa"])
    b = sp["books"]["pre_holiday_spy"]
    spy_idx = close["SPY"].dropna().index
    ph = pd.Series(pre_holiday(spy_idx), index=spy_idx).reindex(close.index).fillna(False).to_numpy()
    W = pd.DataFrame({b["asset"]: np.where(ph, b["weight"], 0.0)}, index=close.index)
    out["pre_holiday_spy"] = held_book(ret[[b["asset"]]], W, rf, sp["bps"], sp["borrow_pa"])
    books = pd.DataFrame(out)
    return books.where(books.notna().cumsum() > 0)


def study(close: pd.DataFrame, tbill_pa: pd.Series, prior: dict[str, pd.Series], sp: dict | None = None) -> dict:
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    close = close[close.index < cut]                         # nothing from the holdout is read
    rf = tbill_pa.reindex(close.index).ffill().fillna(0.0) / 252
    books = build(close, rf, sp)
    spy = close["SPY"].pct_change(fill_method=None)
    bar = ledger_bar(sp)
    out = {"batch": sp["batch"], "fingerprint": fingerprint(), "ledger_t_bar": bar,
           "trials_after": sp["ledger"]["before"] + sp["ledger"]["this_batch"], "books": {}, "blends": {}}
    cand = []
    for k in books.columns:
        st = stats(books[k], rf)
        c = sp["candidate"]
        ok = "note" not in st and st["sharpe"] >= c["sharpe"] and min(st["halves_sharpe"]) > 0 and st["t"] >= c["t"]
        r = books[k].dropna()
        out["books"][k] = {**st, "corr_spy_daily": round(float(r.corr(spy.reindex(r.index))), 3) if len(r) > 120 else None,
                           "candidate": bool(ok), "clears_ledger_bar": bool(ok and st["t"] >= bar), "years_ret": yearly(books[k])}
        if ok:
            cand.append(k)
    out["candidates"] = cand
    si = close["SPY"].dropna().index
    out["pre_holiday_days_per_year"] = round(float(pre_holiday(si).sum() / (len(si) / 252)), 1)   # about 9 expected; more means gaps in the bars
    allb = books.join(pd.DataFrame(prior).reindex(books.index)).join(spy.rename("SPY"))
    out["corr_monthly"] = (((1 + allb).groupby(allb.index.to_period("M")).prod(min_count=1) - 1).corr().round(2)).to_dict()
    cols = [c for c in sp["blend_base"] + cand if c in allb.columns]
    bl = blend(allb[cols], rf, sp["blend"])["ret"]
    bl = bl[bl.index >= bl.dropna().index[0]] if bl.notna().any() else bl
    st = stats(bl, rf)
    p = sp["blend_pass"]
    checks = {} if "note" in st else {"sharpe": st["sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
                                      "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar}
    keeper = "note" not in st and st["sharpe"] >= sp["keeper"]["sharpe"] and st["t"] >= bar
    out["blends"]["blend_v7"] = {**st, "books": cols, "checks": checks, "verdict": "passes" if checks and all(checks.values()) else "fails",
                                 "keeper": bool(keeper), "gap_to_goal": None if "note" in st else round(st["sharpe"] - p["sharpe"], 3),
                                 "years_ret": yearly(bl), "spy_same_window": stats(spy.reindex(bl.dropna().index), rf)}
    series = {**{f"book_{k}": books[k] for k in books.columns}, "blend_v7": bl}
    try:
        from sharpe_windows import window_table
        out["sharpe_table"] = {k: window_table(v, rf, sp["holdout_from"]) for k, v in {"SPY": spy, **series}.items()}
    except Exception as e:
        out["sharpe_table_error"] = repr(e)
    out["_series"] = series
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/flow_batch7.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Flow batch 7 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    res_file = folder / f"{SPEC['batch']}.json"
    if res_file.exists():
        sys.exit("this batch already ran; a rerun would be a new trial. Register a new batch instead")
    cf = data / "research" / "flow5" / "alp_close.pkl"
    if not cf.exists():
        sys.exit("needs flow batch 5's bar cache (research/flow5/alp_close.pkl) first")
    C = pd.read_pickle(cf)
    store = BarStore.from_settings(s)
    close, rep = {}, {}
    for sym in SPEC["symbols"]:
        fr = store.frame(sym)
        close[sym], rep[sym] = splice(C[sym], fr["close"] if len(fr) else None, SPEC)
    close = pd.DataFrame(close).sort_index()
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in SPEC["prior_files"].items() if (folder / f).exists()}
    res = study(close, tbill(data / "research" / "dtb3.csv"), prior)
    series = res.pop("_series")
    res["data"] = rep
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"flow7_{k}.csv", header=True)
    print("YEARS " + json.dumps({k: v["years_ret"] for k, v in {**res["books"], **res["blends"]}.items()}))
    print("CORR " + json.dumps(res["corr_monthly"]))
    slim = {"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"], "candidates": res["candidates"],
            "pre_holiday_days_per_year": res["pre_holiday_days_per_year"],
            "starts": {k: (v.get("first") if isinstance(v, dict) and v.get("spliced") else "2016") for k, v in rep.items()},
            "books": {k: {x: v.get(x) for x in ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "corr_spy_daily", "candidate")}
                      for k, v in res["books"].items()},
            "blend": {x: res["blends"]["blend_v7"].get(x) for x in ("from", "books", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "checks", "verdict", "keeper", "gap_to_goal")},
            "spy_same_window": res["blends"]["blend_v7"]["spy_same_window"].get("sharpe")}
    print(json.dumps(slim, default=str))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
