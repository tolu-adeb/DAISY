"""Book B of the Sharpe plan (docs/29, "ETF trend book"): cross-asset trend on the ETFs the desk already stores.

Toluwani said yes to testing ETFs and short selling on Dec 3 2026 (paper only). The rule is fixed here before any
run and has no fitted number: every setting is a round, standard one from the trend-following literature.

  universe   nine ETFs across asset classes: SPY, IWM, EFA, EEM (stocks), IEF, TLT (Treasuries), GLD (gold),
             HYG, LQD (credit). An ETF joins once it has 273 sessions of history. Commodities: not in data.
  signal     at each month end, for the 12-month and the 3-month look-back: +1 if the ETF's total return beat
             T-bills over that stretch, else -1. The signal is the average of the two: +1, 0 or -1.
  size       each ETF gets the same risk: signal x (10% / its 63-day volatility) / the number of ETFs live.
             Total long plus short is capped at 2.0x of the book.
  two arms   long_short (shorts when the trend is down) and long_flat (cash instead of shorts): 2 trials.
  timing     decided on the month-end close, traded on the next session's close; positions drift in between.
  costs      12 bps per unit traded (twice the desk's stock assumption); shorts pay 0.5% a year to borrow and earn
             T-bills on the proceeds; cash earns T-bills; borrowing above 1x long costs T-bills + 1.5% a year.
  window     scored from the first day five ETFs are live to 2025-06-30. Bars from 2025-07-01 (the holdout shared
             with the edge search) are never read in `run`.

Pass (all three, from research/sharpe-plan/plan.md, set before the run):
  1. Sharpe after costs of 0.4 or more
  2. correlation of its monthly returns with SPY's of 0.2 or less
  3. a positive month in at least 5 of SPY's 10 worst months
Reported but not judged: both halves, drawdown, t-stat, exposure, turnover, each year.

  cd ~/abg-next && .venv/bin/python scripts/trend_book_test.py fingerprint
  cd ~/abg-next && .venv/bin/python scripts/trend_book_test.py run        # refuses the live data directory
  cd ~/abg-next && .venv/bin/python scripts/trend_book_test.py holdout long_short   # once, only for an arm that passed

Writes <data>/research/books/etf_trend_v1.json and one daily-return file per arm (for the book correlation matrix).
Research, not advice: nothing here changes the desk or a rule, and nothing is traded.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"book": "etf_trend_v1", "universe": ["SPY", "IWM", "EFA", "EEM", "IEF", "TLT", "GLD", "HYG", "LQD"],
        "lookbacks": [252, 63], "vol_window": 63, "asset_vol": 0.10, "vol_floor": 0.03, "gross_cap": 2.0,
        "min_history": 273, "min_assets": 5, "rebalance": "month_end", "lag": 2, "switch_bps": 12.0,
        "borrow_pa": 0.005, "spread_pa": 0.015, "arms": ["long_short", "long_flat"], "holdout_from": "2025-07-01",
        "pass": {"sharpe": 0.4, "corr_spy": 0.2, "worst_spy_months": 10, "positive_in": 5}}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered(doc: Path | None = None) -> str | None:
    doc = doc or DOC
    if not doc.exists():
        return None
    m = re.search(r"Trend book fingerprint: `([0-9a-f]{16})`", doc.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def targets(close: pd.DataFrame, rf_daily: pd.Series, arm: str, sp: dict | None = None) -> pd.DataFrame:
    """Target weights decided on each month-end close, NaN on every other day. Uses nothing after that close."""
    sp = sp or SPEC
    r = close.pct_change()
    rf = rf_daily.reindex(close.index).fillna(0.0)
    sig = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    for lb in sp["lookbacks"]:
        ex = close / close.shift(lb) - 1 - ((1 + rf).rolling(lb).apply(np.prod, raw=True) - 1).to_numpy()[:, None]
        sig += np.sign(ex)
    sig /= len(sp["lookbacks"])
    if arm == "long_flat":
        sig = sig.clip(lower=0.0)
    vol = (r.rolling(sp["vol_window"]).std() * math.sqrt(252)).clip(lower=sp["vol_floor"])
    live = close.notna().rolling(sp["min_history"]).sum() >= sp["min_history"]
    n = live.sum(axis=1)
    w = (sig * sp["asset_vol"] / vol).where(live).div(n.where(n >= sp["min_assets"]), axis=0)
    gross = w.abs().sum(axis=1)
    w = w.mul((sp["gross_cap"] / gross).clip(upper=1.0), axis=0)
    me = pd.Series(close.index.to_period("M"), index=close.index)
    month_end = (me != me.shift(-1)).to_numpy().copy()
    month_end[-1] = False                                  # the last bar is a month end only if the month has ended
    out = w.where(pd.Series(month_end, index=close.index), np.nan)
    return out.where(n >= sp["min_assets"], np.nan)


def book_returns(close: pd.DataFrame, tgt: pd.DataFrame, rf_daily: pd.Series, sp: dict | None = None) -> pd.DataFrame:
    """Daily returns of the book: targets are traded ``lag - 1`` sessions after they are decided and earn from the
    day after; between trades the positions drift with prices."""
    sp = sp or SPEC
    r = close.pct_change().fillna(0.0).to_numpy()
    rf = rf_daily.reindex(close.index).fillna(0.0).to_numpy()
    t = tgt.shift(sp["lag"] - 1).to_numpy()                # row i: the weights traded on day i's close
    n, k = r.shape
    w = np.zeros(k)
    out = np.full(n, np.nan)
    gross, net, turn = np.zeros(n), np.zeros(n), np.zeros(n)
    started, owed = False, 0.0
    for i in range(n):
        if started:
            ri = np.nan_to_num(r[i])
            longs, shorts = w[w > 0].sum(), -w[w < 0].sum()
            carry = shorts * (rf[i] - sp["borrow_pa"] / 252) + max(1 - longs, 0.0) * rf[i] \
                - max(longs - 1, 0.0) * (rf[i] + sp["spread_pa"] / 252)
            rp = float(w @ ri) + carry - owed             # the first trade's cost comes out of the first day held
            owed = 0.0
            out[i] = rp
            w = w * (1 + ri) / (1 + rp) if 1 + rp > 0 else w
        row = t[i]
        if not np.isnan(row).all():
            new = np.nan_to_num(row)
            tr = float(np.abs(new - w).sum())
            turn[i] = tr
            if started:
                out[i] -= tr * sp["switch_bps"] / 1e4
            else:
                owed = tr * sp["switch_bps"] / 1e4
            w, started = new, True
        gross[i], net[i] = np.abs(w).sum(), w.sum()
    return pd.DataFrame({"ret": out, "gross": gross, "net": net, "turnover": turn}, index=close.index)


def stats(ret: pd.Series, rf_daily: pd.Series) -> dict:
    ret = ret.dropna()
    if len(ret) < 60:
        return {"n_days": len(ret)}
    eq = (1 + ret).cumprod()
    yrs = len(ret) / 252
    ex = ret - rf_daily.reindex(ret.index).fillna(0.0)
    sh = float(ex.mean() / ex.std() * math.sqrt(252)) if ex.std() > 0 else None
    return {"from": str(ret.index[0].date()), "to": str(ret.index[-1].date()), "cagr": round(float(eq.iloc[-1] ** (1 / yrs) - 1), 4),
            "vol": round(float(ret.std() * math.sqrt(252)), 4), "sharpe": None if sh is None else round(sh, 3),
            "max_dd": round(float((eq / eq.cummax() - 1).min()), 4), "growth_of_1": round(float(eq.iloc[-1]), 2)}


def monthly(ret: pd.Series) -> pd.Series:
    return (1 + ret.dropna()).groupby(ret.dropna().index.to_period("M")).prod() - 1


def judge(book: pd.Series, spy: pd.Series, rf_daily: pd.Series, sp: dict | None = None) -> dict:
    p = (sp or SPEC)["pass"]
    full = stats(book, rf_daily)
    bm, sm = monthly(book), monthly(spy.reindex(book.dropna().index))
    bm, sm = bm.align(sm, join="inner")
    corr = float(bm.corr(sm)) if len(bm) > 12 else None
    worst = sm.nsmallest(p["worst_spy_months"])
    pos = int((bm.reindex(worst.index) > 0).sum())
    rfm = monthly(rf_daily.reindex(book.dropna().index).fillna(0.0)).reindex(bm.index).fillna(0.0)
    exm = bm - rfm
    t = float(exm.mean() / (exm.std(ddof=1) / math.sqrt(len(exm)))) if len(exm) > 12 and exm.std() > 0 else None
    idx = book.dropna().index
    mid = idx[len(idx) // 2]
    halves = [stats(book[book.index < mid], rf_daily), stats(book[book.index >= mid], rf_daily)]
    checks = {"sharpe": (full.get("sharpe") or -9) >= p["sharpe"], "corr_spy": corr is not None and corr <= p["corr_spy"],
              "worst_spy_months": pos >= p["positive_in"]}
    years = {str(k): round(float(v), 4) for k, v in ((1 + book.dropna()).groupby(book.dropna().index.year).prod() - 1).items()}
    return {"full": full, "halves_sharpe": [h.get("sharpe") for h in halves], "corr_spy_monthly": None if corr is None else round(corr, 3),
            "months": int(len(bm)), "t_monthly_excess": None if t is None else round(t, 2),
            "worst_spy_months": [{"month": str(m), "spy": round(float(v), 4), "book": round(float(bm[m]), 4)} for m, v in worst.items()],
            "positive_in_worst": pos, "years": years, "checks": checks, "passed": sum(checks.values()), "of": len(checks),
            "verdict": "passes" if all(checks.values()) else "fails"}


def study(close: pd.DataFrame, tbill_pa: pd.Series, sp: dict | None = None, holdout: bool = False) -> dict:
    """The search run reads nothing from the holdout window. The holdout run scores only that window, with the
    same rule (its signals need the earlier bars, which are history by then)."""
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    close = close[[c for c in sp["universe"] if c in close.columns]].sort_index()
    if not holdout:
        close = close[close.index < cut]
    close = close.dropna(how="all")
    rf_daily = tbill_pa.reindex(close.index).ffill().fillna(0.0) / 252
    spy = close["SPY"].pct_change()
    out = {"book": sp["book"], "fingerprint": fingerprint(), "spec": sp, "trials": len(sp["arms"]), "window": "holdout" if holdout else "search",
           "etfs": {c: {"first": str(close[c].first_valid_index().date()), "bars": int(close[c].notna().sum())} for c in close.columns},
           "missing": [c for c in sp["universe"] if c not in close.columns], "arms": {}, "series": {}}
    for arm in sp["arms"]:
        b = book_returns(close, targets(close, rf_daily, arm, sp), rf_daily, sp)
        ret = b["ret"]
        if holdout:
            ret, b = ret[ret.index >= cut], b[b.index >= cut]
        live = ret.dropna()
        if len(live) < 60:
            out["arms"][arm] = {"verdict": "not in data", "n_days": int(len(live))}
            continue
        j = judge(ret, spy, rf_daily, sp) if not holdout else {"full": stats(ret, rf_daily),
                                                                "corr_spy_monthly": round(float(monthly(ret).corr(monthly(spy.reindex(live.index)))), 3)}
        b = b.loc[live.index[0]:]
        out["arms"][arm] = {**j, "spy": stats(spy.reindex(live.index), rf_daily), "avg_gross": round(float(b["gross"].mean()), 3),
                            "avg_net": round(float(b["net"].mean()), 3), "turnover_per_year": round(float(b["turnover"].sum() / (len(b) / 252)), 2)}
        out["series"][arm] = live
    out["found"] = [k for k, v in out["arms"].items() if v.get("verdict") == "passes"]
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "holdout"):
        sys.exit("usage: python scripts/trend_book_test.py fingerprint | run | holdout <arm>")
    if argv[0] == "fingerprint":
        print(json.dumps({"book": SPEC["book"], "fingerprint": fingerprint(), "registered": registered()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Trend book fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "scripts"))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    folder.mkdir(parents=True, exist_ok=True)
    res_file = folder / f"{SPEC['book']}.json"
    prior = json.loads(res_file.read_text()) if res_file.exists() else None
    hold = argv[0] == "holdout"
    if hold:
        arm = argv[1] if len(argv) > 1 else ""
        if not prior or arm not in (prior.get("found") or []):
            sys.exit(f"no holdout run: '{arm}' has not passed the search")
        if arm in (prior.get("holdout") or {}):
            sys.exit(f"'{arm}' already used its one holdout run")
    elif prior:
        sys.exit("this book already ran; a rerun would be a new trial. Register a new version instead")
    store = BarStore.from_settings(s)
    close = pd.DataFrame({c: store.frame(c)["close"] for c in SPEC["universe"] if len(store.frame(c))})
    res = study(close, tbill(data / "research" / "dtb3.csv"), holdout=hold)
    series = res.pop("series")
    if hold:
        prior.setdefault("holdout", {})[arm] = res["arms"].get(arm)
        res_file.write_text(json.dumps(prior, default=str, indent=1))
        print(json.dumps({"holdout": arm, **(res["arms"].get(arm) or {})}, default=str))
        return
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for arm, ser in series.items():                        # daily returns, for the book correlation matrix later
        ser.rename("ret").to_csv(folder / f"{SPEC['book']}_{arm}.csv", header=True)
    slim = {"etfs": res["etfs"], "missing": res["missing"], "found": res["found"],
            **{k: {x: v.get(x) for x in ("verdict", "passed", "checks", "full", "spy", "halves_sharpe", "corr_spy_monthly",
                                         "positive_in_worst", "t_monthly_excess", "months", "avg_gross", "avg_net", "turnover_per_year")}
               for k, v in res["arms"].items()}}
    print(json.dumps(slim, default=str))


if __name__ == "__main__":
    main()
