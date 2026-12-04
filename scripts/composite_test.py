"""Book C of the Sharpe plan (docs/29, "Composite score"): a slow composite stock score on SEC records, tested as a
30-name long-only book and as a market-neutral long-short book.

The rule is fixed here before any run. No number is fitted: each is a round, standard one from the factor
literature (research/edges, shortlist row 2; research/sharpe-plan/plan.md, P3).

  universe   the S&P core stocks in the store, each from the day it has 273 sessions of prices and a usable SEC
             annual record. These are TODAY's index members, so survivorship flatters both arms; the long-only arm is
             therefore judged against the equal-weight average of the same names, not against SPY.
  records    scripts/edgar_facts.py: one record per fiscal year, values as first filed. At a month end a record
             may be used only if its 10-K reached the SEC before that day, and only while its fiscal year end is
             under 550 days old. Nothing after the decision day is read.
  the score  four parts, each turned into a rank from 0 to 1 inside the stock's own sector (a sector with fewer
             than 8 ranked names is ranked against the whole universe instead):
               momentum          the return from 252 sessions ago to 21 sessions ago
               profitability     gross profit / total assets (revenue minus cost of revenue when gross profit is
                                 not reported; "not in data" for banks and insurers, which report neither)
               value             book equity / market value. Market value is the public float on the 10-K cover
                                 carried forward with the stock's return, so it understates companies with big
                                 insider holdings; negative book equity is "not in data"
               low asset growth  minus the change in total assets from the prior fiscal year
             The score is the plain average of the parts a stock has. It needs momentum and two of the other three.
  two arms   long_only: the 30 best scores, equal weight; a holding stays until it leaves the best 60.
             market_neutral: long the best fifth, short the worst fifth, equal weight in each leg; a name stays
             until it leaves the best (worst) two fifths. The short leg is sized so the two legs' trailing 252-day
             betas to SPY cancel, held between 0.5x and 1.5x of the long leg. 2 trials.
  timing     decided on the month-end close, traded on the next session's close; positions drift in between.
  costs      12 bps per unit traded (twice the desk's stock assumption); shorts pay 1.0% a year to borrow and earn
             T-bills on the proceeds.
  window     scored from the first month with 100 scored names to 2025-06-30. Bars from 2025-07-01 (the holdout
             shared with the edge search) are never read in `run`.

Pass, set before the run. The t bar is the ledger's: Bonferroni at 5% over every trial so far plus these two.
  long_only        1. at least 1% a year more than the equal-weight universe, after costs
                   2. t of the monthly return over the equal-weight universe above the ledger bar
                   3. Sharpe at or above the equal-weight universe's
  market_neutral   1. Sharpe after costs of 0.4 or more
                   2. correlation of monthly returns with SPY, and with the ETF trend book, within -0.2 to 0.2
                   3. t of the monthly return over T-bills above the ledger bar
Reported but not judged: both halves, drawdown, exposure, turnover, each year, names scored, the hedge size.

  cd ~/abg-next && .venv/bin/python scripts/composite_test.py fingerprint
  cd ~/abg-next && .venv/bin/python scripts/composite_test.py run        # refuses the live data directory
  cd ~/abg-next && .venv/bin/python scripts/composite_test.py holdout market_neutral   # once, only for an arm that passed

Writes <data>/research/books/composite_v1.json and one daily-return file per arm (for the book correlation matrix).
Research, not advice: nothing here changes the desk or a rule, and nothing is traded.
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
from trend_book_test import book_returns, monthly, stats  # noqa: E402  (the same return and cost arithmetic as book B)

DOC = ROOT / "docs" / "29-edge-search.md"
PARTS = ("momentum", "profitability", "value", "low_asset_growth")
SPEC = {"book": "composite_v1", "parts": list(PARTS), "mom_from": 252, "mom_skip": 21, "min_history": 273,
        "max_record_age_days": 550, "min_fundamental": 2, "sector_ranks": True, "min_group": 8, "min_names": 100,
        "arms": {"long_only": {"enter_top_n": 30, "keep_top_n": 60},
                 "market_neutral": {"enter_pct": 0.20, "keep_pct": 0.40, "beta_window": 252, "hedge_clip": [0.5, 1.5]}},
        "rebalance": "month_end", "lag": 2, "switch_bps": 12.0, "borrow_pa": 0.01, "spread_pa": 0.015,
        "holdout_from": "2025-07-01", "trials_before": 71,
        "pass": {"long_only": {"excess_pa": 0.01}, "market_neutral": {"sharpe": 0.4, "abs_corr": 0.2}, "alpha": 0.05}}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered(doc: Path | None = None) -> str | None:
    doc = doc or DOC
    if not doc.exists():
        return None
    m = re.search(r"Composite fingerprint: `([0-9a-f]{16})`", doc.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def t_bar(sp: dict | None = None) -> float:
    """The ledger's bar: two-sided 5% shared over every trial counted so far and this book's arms."""
    sp = sp or SPEC
    n = sp["trials_before"] + len(sp["arms"])
    return round(NormalDist().inv_cdf(1 - sp["pass"]["alpha"] / 2 / n), 2)


def month_ends(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """The last session of every month that has ended inside the index."""
    m = pd.Series(idx.to_period("M"), index=idx)
    last = (m != m.shift(-1)).to_numpy().copy()
    last[-1] = False
    return idx[last]


def record_asof(years: list[dict], day: pd.Timestamp, max_age_days: int) -> tuple[dict | None, dict | None]:
    """(the newest fiscal year whose 10-K was filed before ``day``, the fiscal year before it), or (None, None).
    A record is stale once its fiscal year end is more than ``max_age_days`` old."""
    iso = day.strftime("%Y-%m-%d")                          # ISO days compare correctly as text
    seen = [r for r in years if r.get("filed") and r.get("end") and r["filed"][:10] < iso]
    if not seen:
        return None, None
    cur = max(seen, key=lambda r: r["end"])
    if (day - pd.Timestamp(cur["end"])).days > max_age_days:
        return None, None
    end = pd.Timestamp(cur["end"])
    prev = [r for r in seen if 350 <= (end - pd.Timestamp(r["end"])).days <= 380]
    return cur, (prev[0] if prev else None)


def fundamentals(records: dict, close: pd.DataFrame, day: pd.Timestamp, sp: dict | None = None) -> pd.DataFrame:
    """The three record-based parts for every stock on one decision day (NaN = not in data). ``close`` may hold
    later rows: only rows up to ``day`` are read."""
    sp = sp or SPEC
    rows = {}
    for sym in close.columns:
        cur, prev = record_asof(records.get(sym) or [], day, sp["max_record_age_days"])
        if cur is None:
            continue
        a = cur.get("assets")
        gp = cur.get("gross_profit")
        if gp is None and cur.get("revenue") is not None and cur.get("cost") is not None:
            gp = cur["revenue"] - cur["cost"]
        prof = gp / a if gp is not None and a and a > 0 else np.nan
        val = np.nan
        eq, fl, fd = cur.get("equity"), cur.get("float"), cur.get("float_date")
        if eq is not None and eq > 0 and fl and fl > 0 and fd:
            px = close[sym].loc[:day].dropna()
            then = px.loc[:pd.Timestamp(fd)]
            if len(then) and len(px) and px.index[-1] == day:
                val = eq / (fl * px.iloc[-1] / then.iloc[-1])
        pa = prev.get("assets") if prev else None
        grow = -(a / pa - 1) if a and pa and pa > 0 else np.nan
        rows[sym] = {"profitability": prof, "value": val, "low_asset_growth": grow}
    return pd.DataFrame.from_dict(rows, orient="index", columns=["profitability", "value", "low_asset_growth"])


def group_rank(x: pd.Series, sector: pd.Series, min_group: int, by_sector: bool = True) -> pd.Series:
    """Rank from 0 to 1 (1 = best) inside the sector; a sector with too few ranked names uses the whole universe."""
    overall = x.rank(pct=True)
    if not by_sector:
        return overall
    g = sector.reindex(x.index).fillna("?")
    n = x.notna().groupby(g).transform("sum")
    return x.groupby(g).rank(pct=True).where(n >= min_group, overall)


def scores(close: pd.DataFrame, records: dict, sectors: dict, sp: dict | None = None, eligible: pd.DataFrame | None = None) -> pd.DataFrame:
    """The composite score on every month end (rows) for every stock (columns); NaN where it cannot be scored."""
    sp = sp or SPEC
    days = month_ends(close.index)
    mom = close.shift(sp["mom_skip"]) / close.shift(sp["mom_from"]) - 1
    seasoned = close.notna().rolling(sp["min_history"]).sum() >= sp["min_history"]
    sec = pd.Series(sectors, dtype=object)
    out = pd.DataFrame(np.nan, index=days, columns=close.columns)
    first = pd.Timestamp(sp["score_from"]) if sp.get("score_from") else None      # a later version may start its window late
    for d in days:
        if first is not None and d < first:
            continue
        live = seasoned.loc[d] & close.loc[d].notna()
        if eligible is not None:                             # a wider pool may add its own floor (price, volume) per day
            live &= eligible.loc[d].reindex(live.index).fillna(False).astype(bool)
        f = fundamentals(records, close.loc[:, live[live].index], d, sp)
        if f.empty:
            continue
        parts = pd.DataFrame({"momentum": mom.loc[d].reindex(f.index)}).join(f)
        ranks = pd.DataFrame({c: group_rank(parts[c], sec, sp["min_group"], sp["sector_ranks"]) for c in PARTS})
        ok = ranks["momentum"].notna() & (ranks[list(PARTS[1:])].notna().sum(axis=1) >= sp["min_fundamental"])
        s = ranks.mean(axis=1).where(ok).dropna()
        if len(s) >= sp["min_names"]:
            out.loc[d, s.index] = s
    return out


def targets(close: pd.DataFrame, score: pd.DataFrame, spy: pd.Series, arm: str, sp: dict | None = None) -> pd.DataFrame:
    """Target weights on each scored month end, NaN on every other day. Uses nothing after that close."""
    sp = sp or SPEC
    a = sp["arms"][arm]
    out = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
    out.attrs["hedge"] = {}
    r = close.pct_change()
    longs: set = set()
    shorts: set = set()
    for d, row in score.iterrows():
        s = row.dropna()
        if s.empty:
            continue
        order = s.sort_values(ascending=False)
        w = pd.Series(0.0, index=close.columns)
        if arm == "long_only":
            keep = set(order.index[:a["keep_top_n"]])
            longs = longs & keep
            for sym in order.index:
                if len(longs) >= a["enter_top_n"]:
                    break
                longs.add(sym)
            w[sorted(longs)] = 1.0 / len(longs)
        else:
            pct = s.rank(pct=True)
            longs = (longs & set(pct[pct >= 1 - a["keep_pct"]].index)) | set(pct[pct > 1 - a["enter_pct"]].index)
            shorts = (shorts & set(pct[pct <= a["keep_pct"]].index)) | set(pct[pct <= a["enter_pct"]].index)
            shorts -= longs
            if not longs or not shorts:
                continue
            win = r.loc[:d].tail(a["beta_window"])
            m = spy.reindex(win.index)
            beta = win.apply(lambda c: c.cov(m)) / m.var()
            bl, bs = beta.reindex(sorted(longs)).mean(), beta.reindex(sorted(shorts)).mean()
            h = float(np.clip(bl / bs, *a["hedge_clip"])) if bs and bs > 0 and bl == bl else 1.0
            w[sorted(longs)] = 1.0 / len(longs)
            w[sorted(shorts)] = -h / len(shorts)
            out.attrs["hedge"][d] = h
        out.loc[d] = w
    return out


def _t(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / (x.std(ddof=1) / math.sqrt(len(x)))), 2) if len(x) > 12 and x.std() > 0 else None


def judge(arm: str, book: pd.Series, bench: pd.Series, spy: pd.Series, rf_daily: pd.Series, trend: pd.Series | None = None,
          sp: dict | None = None) -> dict:
    """``bench`` is the equal-weight universe (daily), ``trend`` the ETF trend book's daily returns if stored."""
    sp = sp or SPEC
    p, bar = sp["pass"], t_bar(sp)
    book = book.dropna()
    full, ref = stats(book, rf_daily), stats(bench.reindex(book.index), rf_daily)
    bm, um, sm = monthly(book), monthly(bench.reindex(book.index)), monthly(spy.reindex(book.index))
    rfm = monthly(rf_daily.reindex(book.index).fillna(0.0))
    corr = {"spy": round(float(bm.corr(sm)), 3), "universe": round(float(bm.corr(um)), 3)}
    if trend is not None:
        tm = monthly(trend.reindex(book.index).dropna())
        both = pd.concat([bm, tm], axis=1, join="inner").dropna()
        corr["trend_book"] = round(float(both.iloc[:, 0].corr(both.iloc[:, 1])), 3) if len(both) > 12 else None
    mid = book.index[len(book) // 2]
    halves = [stats(book[book.index < mid], rf_daily).get("sharpe"), stats(book[book.index >= mid], rf_daily).get("sharpe")]
    years = {str(k): round(float(v), 4) for k, v in ((1 + book).groupby(book.index.year).prod() - 1).items()}
    from sharpe_windows import window_table
    win = {k: window_table(v, rf_daily, sp.get("holdout_from")) for k, v in
           (("book", book), ("universe", bench.reindex(book.index)), ("spy", spy.reindex(book.index)))}
    out = {"full": full, "universe": ref, "spy": stats(spy.reindex(book.index), rf_daily), "halves_sharpe": halves,
           "corr_monthly": corr, "months": int(len(bm)), "t_bar": bar, "years": years, "windows": win}
    if arm == "long_only":
        out["excess_pa"] = round(full["cagr"] - ref["cagr"], 4)
        out["t_over_universe"] = _t(bm - um)
        out["t_over_tbills"] = _t(bm - rfm)
        checks = {"excess_pa": out["excess_pa"] >= p["long_only"]["excess_pa"],
                  "t_over_universe": (out["t_over_universe"] or -9) > bar,
                  "sharpe_vs_universe": (full.get("sharpe") or -9) >= (ref.get("sharpe") or 9)}
    else:
        out["t_over_tbills"] = _t(bm - rfm)
        cs = [corr["spy"]] + ([corr["trend_book"]] if corr.get("trend_book") is not None else [])
        checks = {"sharpe": (full.get("sharpe") or -9) >= p["market_neutral"]["sharpe"],
                  "abs_corr": all(abs(c) <= p["market_neutral"]["abs_corr"] for c in cs),
                  "t_over_tbills": (out["t_over_tbills"] or -9) > bar}
        out["corr_judged_against"] = ["spy"] + (["trend_book"] if corr.get("trend_book") is not None else [])
    return {**out, "checks": checks, "passed": sum(checks.values()), "of": len(checks),
            "verdict": "passes" if all(checks.values()) else "fails"}


def study(close: pd.DataFrame, spy_close: pd.Series, records: dict, sectors: dict, tbill_pa: pd.Series,
          trend: pd.Series | None = None, sp: dict | None = None, holdout: bool = False, eligible: pd.DataFrame | None = None) -> dict:
    """The search run reads nothing from the holdout window: prices are cut there, and a record filed on or after
    the cut can never be used because every decision day is before it. The holdout run scores only that window."""
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    close = close.sort_index()
    spy_close = spy_close.sort_index()
    if not holdout:
        close, spy_close = close[close.index < cut], spy_close[spy_close.index < cut]
    close = close.reindex(spy_close.index).dropna(how="all", axis=1)
    rf_daily = tbill_pa.reindex(close.index).ffill().fillna(0.0) / 252
    spy = spy_close.pct_change()
    sc = scores(close, records, sectors, sp, None if eligible is None else eligible.reindex(index=close.index, columns=close.columns))
    n_scored = sc.notna().sum(axis=1)
    parts_have = {s: len(records.get(s) or []) for s in close.columns}
    out = {"book": sp["book"], "fingerprint": fingerprint(), "spec": sp, "trials": len(sp["arms"]), "t_bar": t_bar(sp),
           "window": "holdout" if holdout else "search", "names": int(close.shape[1]),
           "names_with_records": int(sum(1 for v in parts_have.values() if v)),
           "names_scored": {"first_month": str(n_scored[n_scored > 0].index[0].date()) if (n_scored > 0).any() else None,
                            "median": int(n_scored[n_scored > 0].median()) if (n_scored > 0).any() else 0,
                            "last": int(n_scored.iloc[-1]) if len(n_scored) else 0},
           "sectors_known": int(sum(1 for s in close.columns if sectors.get(s))), "arms": {}, "series": {}}
    if not (n_scored > 0).any():
        out["found"] = []
        return out
    bench_tgt = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
    for d, row in sc.iterrows():                           # the equal-weight universe: the same scored names, no cost
        live = row.notna()
        if live.any():
            bench_tgt.loc[d] = live.astype(float) / live.sum()
    bench = book_returns(close, bench_tgt, rf_daily, {**sp, "switch_bps": 0.0})["ret"]
    for arm in sp["arms"]:
        tg = targets(close, sc, spy, arm, sp)
        b = book_returns(close, tg, rf_daily, sp)
        ret = b["ret"]
        if holdout:
            ret, b = ret[ret.index >= cut], b[b.index >= cut]
        live = ret.dropna()
        if len(live) < 60:
            out["arms"][arm] = {"verdict": "not in data", "n_days": int(len(live))}
            continue
        if holdout:
            j = {"full": stats(live, rf_daily), "universe": stats(bench.reindex(live.index), rf_daily),
                 "corr_spy_monthly": round(float(monthly(live).corr(monthly(spy.reindex(live.index)))), 3)}
        else:
            j = judge(arm, live, bench, spy, rf_daily, trend, sp)
        b = b.loc[live.index[0]:]
        hedge = list(tg.attrs.get("hedge", {}).values())
        out["arms"][arm] = {**j, "avg_gross": round(float(b["gross"].mean()), 3), "avg_net": round(float(b["net"].mean()), 3),
                            "turnover_per_year": round(float(b["turnover"].sum() / (len(b) / 252)), 2),
                            "avg_hedge": round(float(np.mean(hedge)), 3) if hedge else None}
        out["series"][arm] = live
    out["found"] = [k for k, v in out["arms"].items() if v.get("verdict") == "passes"]
    return out


def load_records(folder: Path, symbols: list[str]) -> dict:
    out = {}
    for s in symbols:
        f = folder / f"{s}.json"
        if f.exists():
            out[s] = json.loads(f.read_text()).get("years") or []
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "holdout"):
        sys.exit("usage: python scripts/composite_test.py fingerprint | run | holdout <arm>")
    if argv[0] == "fingerprint":
        print(json.dumps({"book": SPEC["book"], "fingerprint": fingerprint(), "registered": registered(), "t_bar": t_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Composite fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe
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
    syms = [x for x in Universe.load(store).stocks if x != "SPY"]
    records = load_records(data / "research" / "edgar", syms)
    if len(records) < SPEC["min_names"]:
        sys.exit(f"only {len(records)} SEC records in {data / 'research' / 'edgar'}; run scripts/edgar_facts.py first")
    cut = None if hold else SPEC["holdout_from"]
    frames = {}
    for x in records:
        f = store.frame(x)
        if len(f):
            frames[x] = f["close"] if cut is None else f["close"][f.index < cut]
    close = pd.DataFrame(frames)
    spy_close = store.frame("SPY")["close"]
    tf = folder / "etf_trend_v1_long_short.csv"
    trend = pd.read_csv(tf, index_col=0, parse_dates=True)["ret"] if tf.exists() else None
    res = study(close, spy_close, records, store.sectors(), tbill(data / "research" / "dtb3.csv"), trend, holdout=hold)
    series = res.pop("series")
    if hold:
        prior.setdefault("holdout", {})[arm] = res["arms"].get(arm)
        res_file.write_text(json.dumps(prior, default=str, indent=1))
        print(json.dumps({"holdout": arm, **(res["arms"].get(arm) or {})}, default=str))
        return
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for arm, ser in series.items():                        # daily returns, for the book correlation matrix later
        ser.rename("ret").to_csv(folder / f"{SPEC['book']}_{arm}.csv", header=True)
    keep = ("verdict", "passed", "checks", "full", "universe", "spy", "halves_sharpe", "corr_monthly", "t_bar", "excess_pa",
            "t_over_universe", "t_over_tbills", "months", "avg_gross", "avg_net", "turnover_per_year", "avg_hedge")
    slim = {x: res[x] for x in ("names", "names_with_records", "names_scored", "sectors_known", "t_bar", "found")}
    print(json.dumps({**slim, **{k: {x: v.get(x) for x in keep if x in v} for k, v in res["arms"].items()}}, default=str))


if __name__ == "__main__":
    main()
