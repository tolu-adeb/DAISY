"""Batch 14 (docs/29, "Batch 14: mixes and return-scaled mixes"), laptop data route. Registered before it runs.
Toluwani (Dec 4): test more mixes of the books we have, and push returns, not only Sharpe. Searches only returns up to
2025-06-30; the holdout is not read. No new book: every trial here is a mix of books already tested.

Books it mixes (daily returns as their batches wrote them, or rebuilt here with their frozen rule on Yahoo bars):
  new, never examined: vol_managed_spy, auction_cycle_tlt, fomc_drift_spy (batch 9); fomc_cycle_spy, vix_term_spy,
                       turn_of_year_iwm (batch 10); vix_carry_short, dual_mom_spy_ief (batch 12);
                       bond_me_ief_lqd (batch 5's rule)
  holdout spent (paper only, never exam credit): SPY, tlt_month_end, rebal_flow_ls

Mixes (each at two risk levels: 10% expected volatility, batch 3's rule, and 15%, about SPY's, with gross up to 3x and
1.5% a year paid on gross above 1x; 8 trials):
  mix_new_all       every new book above, inverse-volatility weights (batch 3's blend rule)
  mix_new_lowcorr   vol_managed_spy + the new books whose daily corr with SPY is under 0.3 over the search window
                    (auction_cycle_tlt, fomc_drift_spy, turn_of_year_iwm, bond_me_ief_lqd: fixed now, from batches 9-12)
  mix_new_eqw       every new book, equal weights (each 1/N of the 10% or 15% risk budget scaled as a whole), set
                    monthly; a check on whether inverse-volatility weights help
  mix_kept_plus     blend_flow_long's three parts + every new book (contains spent parts: paper only, no exam)

Each result reports annual return next to SPY's over the same days. Tiers and bars as batch 9 (pass 1.2 / halves 0.8 /
worst drop -15% / t at the ledger bar; kept 1.0; close to goal 0.8).

  python scripts/laptop_batch14.py fingerprint | run
Writes <DAISY_RESEARCH_DATA>/books/batch14.json and batch14_<mix>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import SPEC as B3, calendar_book, drift_book, month_pos, period_end, stats, yearly  # noqa: E402
from flow_batch5 import SPEC as B5, flow_weights, held_book  # noqa: E402
import laptop_data as LD  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NEW = ["vol_managed_spy", "auction_cycle_tlt", "fomc_drift_spy", "fomc_cycle_spy", "vix_term_spy", "turn_of_year_iwm",
       "vix_carry_short", "dual_mom_spy_ief", "bond_me_ief_lqd"]
SPEC = {
    "batch": "batch14", "data": "laptop route: prior batches' daily returns + Yahoo adjclose rebuilds", "holdout_from": "2025-07-01",
    "files": {"vol_managed_spy": "batch9_book_vol_managed_spy.csv", "auction_cycle_tlt": "batch9_book_auction_cycle_tlt.csv",
              "fomc_drift_spy": "batch9_book_fomc_drift_spy.csv", "fomc_cycle_spy": "batch10_book_fomc_cycle_spy.csv",
              "vix_term_spy": "batch10_book_vix_term_spy.csv", "turn_of_year_iwm": "batch10_book_turn_of_year_iwm.csv",
              "vix_carry_short": "batch12_book_vix_carry_short.csv", "dual_mom_spy_ief": "batch12_book_dual_mom_spy_ief.csv"},
    "mixes": {
        "mix_new_all": {"books": NEW, "weights": "inverse_vol"},
        "mix_new_lowcorr": {"books": ["vol_managed_spy", "auction_cycle_tlt", "fomc_drift_spy", "turn_of_year_iwm", "bond_me_ief_lqd"],
                            "weights": "inverse_vol"},
        "mix_new_eqw": {"books": NEW, "weights": "equal"},
        "mix_kept_plus": {"books": ["SPY", "tlt_month_end", "rebal_flow_ls"] + NEW, "weights": "inverse_vol", "paper_only": True},
    },
    "risk_levels": {"v10": {"target_vol": 0.10, "gross_cap": 2.0}, "v15": {"target_vol": 0.15, "gross_cap": 3.0}},
    "blend": {**B3["blend"], "min_books": 3, "spread_pa": 0.015},
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "keeper": {"sharpe": 1.0}, "close_to_goal": {"sharpe": 0.8, "t": 2.0},
    "pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 136, "this_batch": 8, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 14 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    lg = (sp or SPEC)["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def mix(books: pd.DataFrame, rf: pd.Series, b: dict, weights: str, target_vol: float, gross_cap: float) -> pd.DataFrame:
    """Batch 3's blend (trailing-year weights set at month ends, traded the next close), with an equal-weight option,
    a chosen risk level, and the spread on gross above 1x charged."""
    ex = books.sub(rf.reindex(books.index).fillna(0.0), axis=0)
    pe = period_end(books.index, "month")
    tgt = pd.DataFrame(np.nan, index=books.index, columns=books.columns)
    win = b["vol_window"]
    for i in np.flatnonzero(pe):
        x = ex.iloc[max(0, i - win + 1):i + 1]
        x = x.loc[:, x.notna().sum() >= win * 0.95].dropna()
        x = x.loc[:, x.std() > 0]  # a book flat for the whole window (e.g. no auctions) is left out, not allowed to zero the mix (fix Dec 4, batch 15)
        if x.shape[1] < b["min_books"] or len(x) < win * 0.9:
            continue
        v = x.std() * math.sqrt(252)
        w = (1 / v) / (1 / v).sum() if weights == "inverse_vol" else pd.Series(1.0 / x.shape[1], index=x.columns)
        e = math.sqrt(float(w @ (x.cov() * 252) @ w))
        w = w * target_vol / e
        w = w * min(1.0, gross_cap / w.abs().sum())
        tgt.iloc[i] = w.reindex(books.columns).fillna(0.0).to_numpy()
    return drift_book(books, tgt, rf, {c: b["rebalance_bps"] for c in books.columns}, {"default": 0.0}, b["spread_pa"], lag=1)


def rebuild(close: pd.DataFrame, rf: pd.Series) -> dict[str, pd.Series]:
    """SPY, tlt_month_end, rebal_flow_ls and bond_me_ief_lqd with their batches' frozen rules on Yahoo bars."""
    ret = close.pct_change(fill_method=None)
    _, e_pos = month_pos(close.index)
    tme = calendar_book(ret["TLT"], e_pos < B3["books"]["tlt_month_end"]["last_days"], rf, B3["bps"]["TLT"]).where(ret["TLT"].notna())
    flow = held_book(ret[["SPY", "TLT"]], flow_weights(close[["SPY", "TLT"]], B5["books"]["rebal_flow_ls"]), rf, B5["bps"], B5["borrow_pa"])
    b = B5["books"]["bond_me_ief_lqd"]
    Wb = pd.DataFrame({c: np.where(e_pos < b["hold_last"], b["assets"][c], 0.0) for c in b["assets"]}, index=close.index)
    bond = held_book(ret[list(b["assets"])], Wb, rf, B5["bps"], B5["borrow_pa"])
    out = {"SPY": ret["SPY"], "tlt_month_end": tme, "rebal_flow_ls": flow, "bond_me_ief_lqd": bond}
    return {k: v.where(v.notna().cumsum() > 0) for k, v in out.items()}


def study(close: pd.DataFrame, tb: pd.Series, prior: dict[str, pd.Series], sp: dict | None = None) -> dict:
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    close = close[(close.index < cut) & close["SPY"].notna()]
    rf = tb.reindex(close.index).ffill().fillna(0.0) / 252
    books = pd.DataFrame({**rebuild(close, rf), **{k: v.reindex(close.index) for k, v in prior.items()}})
    spy = books["SPY"]
    bar = ledger_bar(sp)
    p = sp["pass"]
    res = {"batch": sp["batch"], "fingerprint": fingerprint(), "ledger_t_bar": bar,
           "trials_after": sp["ledger"]["before"] + sp["ledger"]["this_batch"], "mixes": {},
           "book_corr_spy": {k: round(float(books[k].dropna().corr(spy.reindex(books[k].dropna().index))), 3) for k in books.columns if k != "SPY"}}
    series = {}
    for name, m in sp["mixes"].items():
        for lvl, r in sp["risk_levels"].items():
            out = mix(books[m["books"]], rf, sp["blend"], m["weights"], r["target_vol"], r["gross_cap"])
            bl = out["ret"]
            bl = bl[bl.index >= bl.dropna().index[0]] if bl.notna().any() else bl
            st = stats(bl, rf)
            key = f"{name}_{lvl}"
            if "note" in st:
                res["mixes"][key] = st
                continue
            ch = {"sharpe": st["sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
                  "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar}
            sw = stats(spy.reindex(bl.dropna().index), rf)
            tier = ("passes" if all(ch.values()) else "kept" if st["sharpe"] >= sp["keeper"]["sharpe"] and st["t"] >= bar
                    else "close to goal" if st["sharpe"] >= sp["close_to_goal"]["sharpe"] and st["t"] >= sp["close_to_goal"]["t"] else "below")
            res["mixes"][key] = {**st, "checks": ch, "verdict": "passes" if all(ch.values()) else "fails", "tier": tier,
                                 "paper_only": bool(m.get("paper_only")), "books": m["books"],
                                 "avg_gross": round(float(out["gross"][bl.index].mean()), 2),
                                 "spy_cagr": sw.get("cagr"), "spy_sharpe": sw.get("sharpe"), "spy_max_dd": sw.get("max_dd"),
                                 "beats_spy_return": bool(st["cagr"] > (sw.get("cagr") or 0)),
                                 "years_ret": yearly(bl), "spy_years_ret": yearly(spy.reindex(bl.dropna().index))}
            series[key] = bl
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
        sys.exit("usage: python scripts/laptop_batch14.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 14 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = LD.DATA / "books"
    res_file = folder / "batch14.json"
    if res_file.exists():
        sys.exit("batch 14 already ran; a rerun would be a new trial. Register a new batch instead")
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in SPEC["files"].items()}
    close = LD.closes(["SPY", "TLT", "IEF", "LQD"])
    res = study(close, LD.tbill(), prior)
    series = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch14_{k}.csv", header=True)
    print("CORR_SPY " + json.dumps(res["book_corr_spy"]))
    keys = ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "spy_cagr", "beats_spy_return", "vol", "max_dd", "spy_max_dd",
            "avg_gross", "checks", "verdict", "tier", "paper_only")
    print(json.dumps({"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"],
                      "mixes": {k: {x: v.get(x) for x in keys} for k, v in res["mixes"].items()}}, default=str))
    print("YEARS " + json.dumps({k: v.get("years_ret") for k, v in res["mixes"].items()}))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
