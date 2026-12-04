"""Flow batch 5 (docs/29, "Flow batch 5"): month-end flow books that follow up batch 3's one lead (Treasuries held the
last five trading days of each month), plus two blends. Registered before it runs. Needs batches 3 and 4 to have run
(it reads their daily-return files for the blends).

  rebal_flow_ls     pension rebalancing (Harvey, Mazzoleni and Melone): when SPY has beaten TLT month to date, funds
                    sell stocks and buy bonds near the month end, and the reverse. On the close 7 trading days before
                    the month's end, compare SPY's and TLT's returns since the last month end. Over the last five
                    trading days hold long TLT / short SPY if SPY was ahead, else long SPY / short TLT, 1x each leg.
                    Positions are taken on the close 6 days before the end (a day after the signal).
  bond_me_ief_lqd   the Treasury month-end trade on two other index-tracked bond funds: IEF and LQD, half each, held
                    the last five trading days of each month (a test of whether the TLT effect is general).
  blend_flow_long   SPY + tlt_month_end + rebal_flow_ls, batch 3's blend rule, from the longest common history
  blend_v5          SPY + tlt_month_end + rebal_flow_ls + resid_rev_weekly + resid_mom_monthly, batch 3's blend rule.
                    The two stock books are included after batch 4 showed them near the bar, so this blend is partly
                    chosen on data already seen (stated now); its trial counts and its t bar is the ledger's. It starts only once
                    all five books are live (mid-2019), so its weights need a further year of their history.

Accounting, costs, splice check and holdout are batch 3's (scripts/etf_books_batch.py). Bars from 2025-07-01 are
never read.

  cd ~/abg-next && .venv/bin/python scripts/flow_batch5.py fingerprint
  cd ~/abg-next && .venv/bin/python scripts/flow_batch5.py run

Writes <data>/research/books/flow_batch5.json and flow5_<book>.csv. Research, not advice.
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
from etf_books_batch import SPEC as B3, blend, fetch_alpaca, month_pos, splice, stats, yearly  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "flow_batch5", "holdout_from": "2025-07-01", "alpaca_from": "2016-01-01", "alpaca_to": "2025-06-30",
    "symbols": ["SPY", "TLT", "IEF", "LQD"], "splice": B3["splice"],
    "bps": {"SPY": 0.75, "TLT": 2.0, "IEF": 2.0, "LQD": 3.0}, "borrow_pa": 0.005,
    "books": {
        "rebal_flow_ls": {"signal_day_from_end": 6, "hold_last": 5, "leg": 1.0},
        "bond_me_ief_lqd": {"assets": {"IEF": 0.5, "LQD": 0.5}, "hold_last": 5},
    },
    "blends": {"blend_flow_long": ["SPY", "tlt_month_end", "rebal_flow_ls"],
               "blend_v5": ["SPY", "tlt_month_end", "rebal_flow_ls", "resid_rev_weekly", "resid_mom_monthly"]},
    "prior_files": {"tlt_month_end": "etf3_book_tlt_month_end.csv", "resid_rev_weekly": "stock4_book_resid_rev_weekly.csv",
                    "resid_mom_monthly": "stock4_book_resid_mom_monthly.csv"},
    "all_live_only": ["blend_v5"],
    "blend": B3["blend"],
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "blend_pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 99, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Flow batch 5 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    lg = (sp or SPEC)["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def held_book(ret: pd.DataFrame, W: pd.DataFrame, rf: pd.Series, bps: dict, borrow_pa: float) -> pd.Series:
    """W[i] earns day i's return (entered at the close before). Costs on every change, borrow on shorts."""
    rfa = rf.reindex(ret.index).fillna(0.0)
    ex = ret.sub(rfa, axis=0).fillna(0.0)
    w = W.reindex(ret.index).fillna(0.0)
    trade = (w.shift(-1).fillna(0.0) - w).abs()             # day i's close moves w[i] -> w[i+1]
    cost = (trade * pd.Series(bps)).sum(axis=1) / 1e4
    borrow = (-w.clip(upper=0)).sum(axis=1) * borrow_pa / 252
    out = rfa + (w * ex).sum(axis=1) - cost - borrow
    live = ret.notna().all(axis=1)
    return out.where(live)


def flow_weights(close: pd.DataFrame, b: dict) -> pd.DataFrame:
    """Long/short SPY vs TLT over the last ``hold_last`` days, set by month-to-date returns up to the close
    ``signal_day_from_end`` days before the end (a day before the entry close)."""
    s_pos, e_pos = month_pos(close.index)
    per = close.index.to_period("M")
    W = pd.DataFrame(0.0, index=close.index, columns=["SPY", "TLT"])
    last_me = None
    idx = close.index
    for i in range(len(idx)):
        if i > 0 and per[i] != per[i - 1]:
            last_me = i - 1
        if e_pos[i] == b["signal_day_from_end"] and last_me is not None:
            mtd = close.iloc[i] / close.iloc[last_me] - 1
            if mtd[["SPY", "TLT"]].isna().any():
                continue
            sign = 1.0 if mtd["SPY"] > mtd["TLT"] else -1.0        # SPY ahead -> long TLT, short SPY
            for j in range(i + 1, min(i + 1 + b["signal_day_from_end"], len(idx))):
                if e_pos[j] < b["hold_last"]:
                    W.iloc[j] = [-sign * b["leg"], sign * b["leg"]]
    return W


def study(close: pd.DataFrame, tbill_pa: pd.Series, prior: dict[str, pd.Series], sp: dict | None = None) -> dict:
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    close = close[close.index < cut]                         # nothing from the holdout is read
    rf = tbill_pa.reindex(close.index).ffill().fillna(0.0) / 252
    ret = close.pct_change(fill_method=None)
    books = {}
    b = sp["books"]["rebal_flow_ls"]
    W = flow_weights(close[["SPY", "TLT"]], b)
    books["rebal_flow_ls"] = held_book(ret[["SPY", "TLT"]], W, rf, sp["bps"], sp["borrow_pa"])
    b = sp["books"]["bond_me_ief_lqd"]
    cols = list(b["assets"])
    _, e_pos = month_pos(close.index)
    W = pd.DataFrame({c: np.where(e_pos < b["hold_last"], b["assets"][c], 0.0) for c in cols}, index=close.index)
    books["bond_me_ief_lqd"] = held_book(ret[cols], W, rf, sp["bps"], sp["borrow_pa"])
    books = pd.DataFrame(books)
    books = books.where(books.notna().cumsum() > 0)
    spy = ret["SPY"]
    bar = ledger_bar(sp)
    out = {"batch": sp["batch"], "fingerprint": fingerprint(), "ledger_t_bar": bar,
           "trials_after": sp["ledger"]["before"] + sp["ledger"]["this_batch"], "books": {}, "blends": {}}
    for k in books.columns:
        st = stats(books[k], rf)
        c = sp["candidate"]
        ok = "note" not in st and st["sharpe"] >= c["sharpe"] and min(st["halves_sharpe"]) > 0 and st["t"] >= c["t"]
        r = books[k].dropna()
        out["books"][k] = {**st, "corr_spy_daily": round(float(r.corr(spy.reindex(r.index))), 3) if len(r) > 120 else None,
                           "candidate": bool(ok), "clears_ledger_bar": bool(ok and st["t"] >= bar), "years_ret": yearly(books[k])}
    allb = books.join(pd.DataFrame(prior).reindex(books.index)).join(spy.rename("SPY"))
    out["corr_monthly"] = (((1 + allb).groupby(allb.index.to_period("M")).prod(min_count=1) - 1).corr().round(2)).to_dict()
    series = {f"book_{k}": books[k] for k in books.columns}
    p = sp["blend_pass"]
    for name, cols in sp["blends"].items():
        have = [c for c in cols if c in allb.columns]
        x = allb[have]
        if name in sp["all_live_only"]:                      # scored only once every book in it is live
            x = x[x.notna().all(axis=1).cumsum() > 0]
        bl = blend(x, rf, sp["blend"])["ret"]
        bl = bl[bl.index >= bl.dropna().index[0]] if bl.notna().any() else bl
        st = stats(bl, rf)
        checks = {} if "note" in st else {"sharpe": st["sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
                                          "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar}
        out["blends"][name] = {**st, "books": have, "missing": [c for c in cols if c not in have], "checks": checks,
                               "verdict": "passes" if checks and all(checks.values()) else "fails",
                               "gap_to_goal": None if "note" in st else round(st["sharpe"] - p["sharpe"], 3), "years_ret": yearly(bl),
                               "spy_same_window": stats(spy.reindex(bl.dropna().index), rf)}
        series[name] = bl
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
        sys.exit("usage: python scripts/flow_batch5.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Flow batch 5 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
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
    prior = {}
    for k, f in SPEC["prior_files"].items():
        if (folder / f).exists():
            prior[k] = pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"]
    cache = data / "research" / "flow5"
    cache.mkdir(parents=True, exist_ok=True)
    cf = cache / "alp_close.pkl"
    if not cf.exists():
        C, _ = fetch_alpaca(s, SPEC["symbols"], SPEC, SPEC["alpaca_from"], SPEC["alpaca_to"] + "T23:59:59Z")
        C.to_pickle(cf)
    C = pd.read_pickle(cf)
    store = BarStore.from_settings(s)
    close, rep = {}, {}
    for sym in SPEC["symbols"]:
        if sym not in C.columns:
            rep[sym] = "not in data"
            continue
        fr = store.frame(sym)
        close[sym], rep[sym] = splice(C[sym], fr["close"] if len(fr) else None, SPEC)
    close = pd.DataFrame(close).sort_index()
    res = study(close, tbill(data / "research" / "dtb3.csv"), prior)
    series = res.pop("_series")
    res["data"] = rep
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"flow5_{k}.csv", header=True)
    slim = {"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"],
            "starts": {k: (v.get("first") if isinstance(v, dict) and v.get("spliced") else "2016") for k, v in rep.items()},
            "books": {k: {x: v.get(x) for x in ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "corr_spy_daily", "candidate", "clears_ledger_bar")}
                      for k, v in res["books"].items()},
            "blends": {k: {x: v.get(x) for x in ("from", "books", "missing", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "checks", "verdict", "gap_to_goal")}
                       | {"spy_same_window": v["spy_same_window"].get("sharpe")} for k, v in res["blends"].items()}}
    print("YEARS " + json.dumps({k: v["years_ret"] for k, v in {**res["books"], **res["blends"]}.items()}))
    print("CORR " + json.dumps(res["corr_monthly"]))
    print(json.dumps(slim, default=str))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
