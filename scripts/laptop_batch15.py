"""Batch 15 (docs/29, "Batch 15: corrected rerun of the inverse-volatility mixes"), laptop data route. Registered first.

Why: the laptop session found that batch 3's blend rule (and batch 14's copy of it) sent the WHOLE mix to T-bills at any
month end where one book was flat for the full trailing year (zero volatility -> 1/0 -> NaN weights -> all weights 0).
auction_cycle_tlt is flat in 2003-2006 (no 30-year auctions 2002-2005) and dual_mom_spy_ief twice in 2023, so
blend_v9..v12 and batch 14's inverse-volatility mixes sat in cash about 2.5 years. Fixed Dec 4: a book flat for the whole
window is left out at that month end (etf_books_batch.blend, laptop_batch14.mix). Equal-weight mixes were not affected.

Reruns with the fix, same books, same rules, search window only (to 2025-06-30, holdout not read); each counts as a new
trial (7):
  blend_v10                         batch 10's blend (close-to-goal watchlist member), batch 3's blend rule
  mix_new_all / mix_new_lowcorr / mix_kept_plus, at v10 and v15   batch 14's inverse-volatility mixes
Diagnostic, not a trial: month ends forced to cash under the old rule for each mix, and for blend_flow_long's parts
(if zero there, the kept blend's registered numbers stand unchanged).

  python scripts/laptop_batch15.py fingerprint | run
Writes <DAISY_RESEARCH_DATA>/books/batch15.json and batch15_<name>.csv. Research, not advice.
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
from etf_books_batch import SPEC as B3, blend, period_end, stats, yearly  # noqa: E402
import laptop_batch14 as B14  # noqa: E402
import laptop_data as LD  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch15", "data": "laptop route, as batch 14", "holdout_from": "2025-07-01",
    "fix": "drop a book whose excess return has zero std over the trailing window, before the min_books check",
    "files": B14.SPEC["files"],
    "blend_v10": {"books": ["vol_managed_spy", "auction_cycle_tlt", "fomc_drift_spy", "fomc_cycle_spy", "vix_term_spy"],
                  "blend": B3["blend"]},
    "mixes": {k: v for k, v in B14.SPEC["mixes"].items() if v["weights"] == "inverse_vol"},
    "risk_levels": B14.SPEC["risk_levels"], "blend": B14.SPEC["blend"],
    "keeper": {"sharpe": 1.0}, "close_to_goal": {"sharpe": 0.8, "t": 2.0},
    "pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 144, "this_batch": 7, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 15 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def cash_month_ends(books: pd.DataFrame, rf: pd.Series, win: int) -> dict:
    """Month ends where the old rule zeroed the mix: some book with enough data had zero std over the window."""
    ex = books.sub(rf.reindex(books.index).fillna(0.0), axis=0)
    hits, who = 0, {}
    for i in np.flatnonzero(period_end(books.index, "month")):
        x = ex.iloc[max(0, i - win + 1):i + 1]
        x = x.loc[:, x.notna().sum() >= win * 0.95].dropna()
        flat = [c for c in x.columns if not x[c].std() > 0]
        if flat and len(x) >= win * 0.9:
            hits += 1
            for c in flat:
                who[c] = who.get(c, 0) + 1
    return {"month_ends": hits, "flat_books": who}


def grade(st: dict, bar: float) -> dict:
    p = SPEC["pass"]
    ch = {"sharpe": st["sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
          "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar}
    tier = ("passes" if all(ch.values()) else "kept" if st["sharpe"] >= SPEC["keeper"]["sharpe"] and st["t"] >= bar
            else "close to goal" if st["sharpe"] >= SPEC["close_to_goal"]["sharpe"] and st["t"] >= SPEC["close_to_goal"]["t"]
            else "below")
    return {"checks": ch, "verdict": "passes" if all(ch.values()) else "fails", "tier": tier}


def study(close: pd.DataFrame, tb: pd.Series, prior: dict[str, pd.Series]) -> dict:
    cut = pd.Timestamp(SPEC["holdout_from"])
    close = close[(close.index < cut) & close["SPY"].notna()]
    rf = tb.reindex(close.index).ffill().fillna(0.0) / 252
    books = pd.DataFrame({**B14.rebuild(close, rf), **{k: v.reindex(close.index) for k, v in prior.items()}})
    spy, bar, win = books["SPY"], ledger_bar(), SPEC["blend"]["vol_window"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "ledger_t_bar": bar,
           "trials_after": SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"], "results": {},
           "old_rule_cash": {"blend_flow_long_parts": cash_month_ends(books[["SPY", "tlt_month_end", "rebal_flow_ls"]], rf, win)}}
    runs = {"blend_v10": (SPEC["blend_v10"]["books"], lambda b: blend(books[b], rf, SPEC["blend_v10"]["blend"]), False)}
    for name, m in SPEC["mixes"].items():
        for lvl, r in SPEC["risk_levels"].items():
            runs[f"{name}_{lvl}"] = (m["books"], lambda b, r=r, m=m: B14.mix(books[b], rf, SPEC["blend"], m["weights"],
                                                                           r["target_vol"], r["gross_cap"]), bool(m.get("paper_only")))
    series = {}
    for key, (bk, fn, paper) in runs.items():
        res["old_rule_cash"][key] = cash_month_ends(books[bk], rf, win)
        out = fn(bk)
        bl = out["ret"]
        bl = bl[bl.index >= bl.dropna().index[0]]
        st = stats(bl, rf)
        if "note" in st:
            res["results"][key] = st
            continue
        sw = stats(spy.reindex(bl.dropna().index), rf)
        res["results"][key] = {**st, **grade(st, bar), "paper_only": paper, "books": bk,
                               "avg_gross": round(float(out["gross"][bl.index].mean()), 2),
                               "spy_cagr": sw.get("cagr"), "spy_sharpe": sw.get("sharpe"), "spy_max_dd": sw.get("max_dd"),
                               "beats_spy_return": bool(st["cagr"] > (sw.get("cagr") or 0)), "years_ret": yearly(bl)}
        series[key] = bl
    try:
        from sharpe_windows import window_table
        res["sharpe_table"] = {k: window_table(v, rf, SPEC["holdout_from"]) for k, v in {"SPY": spy, **series}.items()}
    except Exception as e:
        res["sharpe_table_error"] = repr(e)
    res["_series"] = series
    return res


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/laptop_batch15.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 15 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = LD.DATA / "books"
    res_file = folder / "batch15.json"
    if res_file.exists():
        sys.exit("batch 15 already ran; a rerun would be a new trial. Register a new batch instead")
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in SPEC["files"].items()}
    res = study(LD.closes(["SPY", "TLT", "IEF", "LQD"]), LD.tbill(), prior)
    series = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch15_{k}.csv", header=True)
    print("OLD_RULE_CASH " + json.dumps(res["old_rule_cash"]))
    keys = ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "spy_cagr", "beats_spy_return", "vol", "max_dd",
            "avg_gross", "checks", "tier", "paper_only")
    print(json.dumps({"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"],
                      "results": {k: {x: v.get(x) for x in keys} for k, v in res["results"].items()}}, default=str))
    print("YEARS " + json.dumps({k: v.get("years_ret") for k, v in res["results"].items()}))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
