"""Earnings batch 8 (docs/29, "Earnings batch 8"): the earnings-announcement premium on the S&P core, from SEC 8-K
dates, plus two blends. Registered before it runs.

The premium (Beaver 1968; Frazzini-Lamont 2007; Barber, De George, Lehavy and Li 2013): stocks earn more in the days
around their scheduled earnings release than at other times. The release date is PREDICTED from the same quarter a
year earlier, so nothing after the decision day is used.

  events      every 8-K with item 2.02 (earnings release) of each S&P core name in the news archive
              (<data>/research/news/news.sqlite, source edgar; item 2.02 exists from August 2004). A release accepted
              at or after 16:00 New York time belongs to the next session.
  prediction  each release's session plus 364 calendar days (52 weeks), moved to the first session on or after it,
              is the predicted next-year release for that name. A prediction is used only if the release it comes
              from was filed before the decision day (always true here: it is a year old).
  book        each day, long every name whose predicted release session E puts the day inside its window, each at a
              fixed weight 1/K (K = the average number of names in a window over the past year, so weights do not
              churn), long leg capped at 1.5x; short the whole eligible universe equal weight at 1x (the long leg's average
              size), reset only at month starts so the hedge does not trade daily (same names, so survivorship mostly
              cancels). Flat for the first year (K unknown) and when fewer than
              10 names are inside a window. Weights set each close for the next session.
  trials      eap_7d   window E-5 to E+1 (in at the close 6 sessions before E, out at the close of E+1)
              eap_3d   window E-1 to E+1
              blend_v8_long  SPY + tlt_month_end + rebal_flow_ls + every eap book that clears the candidate bars,
                             batch 3's blend rule, from the longest common history
              blend_v8_all   blend_v6's five parts + every eap candidate, scored once all are live (about 2018 on)
  costs       5 bps a side on every weight change, borrow 0.5% a year on shorts, 1.5% a year on gross above 1x,
              T-bills on the rest (batch 3's accounting)
  prices      the test store's daily bars for the S&P core (today's members: survivors). Bars from 2025-07-01 (the
              holdout) are never read.

  cd ~/abg-next && .venv/bin/python scripts/eap_batch8.py fingerprint
  cd ~/abg-next && .venv/bin/python scripts/eap_batch8.py run

Writes <data>/research/books/eap_batch8.json and eap8_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import SPEC as B3, blend, stats, yearly  # noqa: E402
from flow_batch5 import held_book  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "eap_batch8", "holdout_from": "2025-07-01", "after_close_hour_ny": 16, "predict_days": 364,
    "books": {"eap_7d": {"before": 5, "after": 1}, "eap_3d": {"before": 1, "after": 1}},
    "min_names": 10, "bps": 5.0, "borrow_pa": 0.005, "spread_pa": 0.015,
    "blends": {"blend_v8_long": ["SPY", "tlt_month_end", "rebal_flow_ls"],
               "blend_v8_all": ["SPY", "tlt_month_end", "rebal_flow_ls", "resid_rev_weekly_x", "resid_mom_monthly_x"]},
    "all_live_only": ["blend_v8_all"],
    "prior_files": {"tlt_month_end": "etf3_book_tlt_month_end.csv", "rebal_flow_ls": "flow5_book_rebal_flow_ls.csv",
                    "resid_rev_weekly_x": "stock6_book_resid_rev_weekly_x.csv", "resid_mom_monthly_x": "stock6_book_resid_mom_monthly_x.csv"},
    "blend": B3["blend"],
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "keeper": {"sharpe": 1.1},
    "blend_pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 110, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Earnings batch 8 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    lg = (sp or SPEC)["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def event_sessions(published_utc: pd.Series, sessions: pd.DatetimeIndex, after_hour: int) -> pd.Series:
    """Map each release time (UTC) to the session whose move it drives: same day before the close, else the next."""
    t = pd.to_datetime(published_utc, utc=True).dt.tz_convert("America/New_York")
    day = t.dt.tz_localize(None).dt.normalize()
    day = day.where(t.dt.hour < after_hour, day + pd.Timedelta(days=1))
    pos = sessions.searchsorted(day.to_numpy())
    ok = pos < len(sessions)
    out = pd.Series(pd.NaT, index=published_utc.index, dtype="datetime64[ns]")
    out[ok] = sessions[pos[ok]]
    return out


def windows(events: dict[str, pd.Series], sessions: pd.DatetimeIndex, before: int, after: int, predict_days: int) -> pd.DataFrame:
    """Boolean frame (session x name): True on the sessions inside a predicted window. The prediction for E comes
    from a release a year earlier, so it was known long before the window opens."""
    W = pd.DataFrame(False, index=sessions, columns=sorted(events))
    for sym, ev in events.items():
        ev = ev.dropna().drop_duplicates()
        pred = sessions.searchsorted((ev + pd.Timedelta(days=predict_days)).to_numpy())
        col = W.columns.get_loc(sym)
        for p in pred:
            if p >= len(sessions):
                continue
            a, b = max(p - before, 0), min(p + after, len(sessions) - 1)
            W.iloc[a:b + 1, col] = True
    return W


def eap_weights(inwin: pd.DataFrame, close: pd.DataFrame, min_names: int, cap: float = 1.5) -> pd.DataFrame:
    """Weights held ON each session (entered at the prior close). Each name in a window gets a FIXED weight 1/K, where
    K is the average number of names in a window over the past 252 sessions (known in advance), so a name's weight
    does not churn as others come and go; the long leg is capped at ``cap``. The short leg is the eligible universe,
    equal weight, sized to the long leg. Flat until K can be measured and while fewer than ``min_names`` qualify."""
    live = close.notna() & close.shift(1).notna()
    L = inwin.reindex_like(close).fillna(False) & live
    nl, nu = L.sum(axis=1), live.sum(axis=1)
    K = nl.rolling(252, min_periods=252).mean().shift(1).clip(lower=min_names)
    on = (nl >= min_names) & K.notna()
    long_w = L.astype(float).div(K, axis=0).where(on, 0.0).fillna(0.0)
    gl = long_w.sum(axis=1)
    long_w = long_w.mul((cap / gl).clip(upper=1.0).fillna(1.0), axis=0)
    # hedge: the universe, equal weight, 1x (the long leg's average size by construction of K), reset at month ends
    # only and held through the month, so the hedge does not trade every day
    per = pd.Series(close.index.to_period("M"), index=close.index)
    first_of_month = (per != per.shift(1)).to_numpy()
    base = live.astype(float).div(nu, axis=0)
    short_w = base.where(pd.Series(first_of_month, index=close.index), np.nan).ffill().fillna(0.0)
    short_w = short_w.where(on.cummax(), 0.0)
    return long_w - short_w


def study(close: pd.DataFrame, events: dict[str, pd.Series], spy: pd.Series, tbill_pa: pd.Series, prior: dict, sp: dict | None = None) -> dict:
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    close, spy = close[close.index < cut], spy[spy.index < cut]       # nothing from the holdout is read
    sessions = spy.dropna().index
    close = close.reindex(sessions)
    rf = tbill_pa.reindex(sessions).ffill().fillna(0.0) / 252
    ret = close.pct_change(fill_method=None)
    ev = {k: event_sessions(v, sessions, sp["after_close_hour_ny"]) for k, v in events.items() if k in close.columns}
    books, info = {}, {}
    for name, b in sp["books"].items():
        inwin = windows(ev, sessions, b["before"], b["after"], sp["predict_days"])
        W = eap_weights(inwin, close, sp["min_names"])
        bps = {c: sp["bps"] for c in W.columns}
        r = held_book(ret[W.columns].fillna(0.0), W, rf, bps, sp["borrow_pa"])
        g = W.abs().sum(axis=1)
        r = r - (g - 1).clip(lower=0) * sp["spread_pa"] / 252
        first = W.index[(W != 0).any(axis=1)]
        books[name] = r[r.index >= first[0]] if len(first) else r * np.nan
        nl = (W > 0).sum(axis=1)
        info[name] = {"avg_names_long": round(float(nl[nl > 0].mean()), 1) if (nl > 0).any() else 0,
                      "days_active_share": round(float((nl > 0).mean()), 3)}
    books = pd.DataFrame(books).reindex(sessions)
    spy_ret = spy.reindex(sessions).pct_change(fill_method=None)
    bar = ledger_bar(sp)
    n_ev = sum(int(v.notna().sum()) for v in ev.values())
    out = {"batch": sp["batch"], "fingerprint": fingerprint(), "ledger_t_bar": bar, "trials_after": sp["ledger"]["before"] + sp["ledger"]["this_batch"],
           "names_with_events": int(sum(1 for v in ev.values() if v.notna().any())), "events": n_ev,
           "first_event": str(min(v.min() for v in ev.values() if v.notna().any()).date()) if n_ev else None,
           "books": {}, "blends": {}}
    cand = []
    for k in books.columns:
        st = stats(books[k], rf)
        c = sp["candidate"]
        ok = "note" not in st and st["sharpe"] >= c["sharpe"] and min(st["halves_sharpe"]) > 0 and st["t"] >= c["t"]
        r = books[k].dropna()
        out["books"][k] = {**st, **info[k], "corr_spy_daily": round(float(r.corr(spy_ret.reindex(r.index))), 3) if len(r) > 120 else None,
                           "candidate": bool(ok), "clears_ledger_bar": bool(ok and st["t"] >= bar), "years_ret": yearly(books[k])}
        if ok:
            cand.append(k)
    out["candidates"] = cand
    allb = books.join(pd.DataFrame(prior).reindex(books.index)).join(spy_ret.rename("SPY"))
    out["corr_monthly"] = (((1 + allb).groupby(allb.index.to_period("M")).prod(min_count=1) - 1).corr().round(2)).to_dict()
    series = {f"book_{k}": books[k] for k in books.columns}
    p = sp["blend_pass"]
    for name, base in sp["blends"].items():
        cols = [c for c in base + cand if c in allb.columns]
        x = allb[cols]
        if name in sp["all_live_only"]:
            x = x[x.notna().all(axis=1).cumsum() > 0]
        bl = blend(x, rf, sp["blend"])["ret"]
        bl = bl[bl.index >= bl.dropna().index[0]] if bl.notna().any() else bl
        st = stats(bl, rf)
        checks = {} if "note" in st else {"sharpe": st["sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
                                          "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar}
        keeper = "note" not in st and st["sharpe"] >= sp["keeper"]["sharpe"] and st["t"] >= bar
        out["blends"][name] = {**st, "books": cols, "missing": [c for c in base if c not in allb.columns], "checks": checks,
                               "verdict": "passes" if checks and all(checks.values()) else "fails", "keeper": bool(keeper),
                               "gap_to_goal": None if "note" in st else round(st["sharpe"] - p["sharpe"], 3), "years_ret": yearly(bl),
                               "spy_same_window": stats(spy_ret.reindex(bl.dropna().index), rf)}
        series[name] = bl
    try:
        from sharpe_windows import window_table
        out["sharpe_table"] = {k: window_table(v, rf, sp["holdout_from"]) for k, v in {"SPY": spy_ret, **series}.items()}
    except Exception as e:
        out["sharpe_table_error"] = repr(e)
    out["_series"] = series
    return out


def load_events(db_path: Path, cut: str) -> dict[str, pd.Series]:
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = db.execute("SELECT symbols, published, extra FROM items WHERE source='edgar' AND published < ?", (cut,)).fetchall()
    db.close()
    ev: dict[str, list] = {}
    for syms, pub, extra in rows:
        try:
            if not json.loads(extra or "{}").get("earnings"):
                continue
        except ValueError:
            continue
        for s in (syms or "").split(","):
            if s and pub:
                ev.setdefault(s, []).append(pub)
    return {k: pd.Series(sorted(v)) for k, v in ev.items()}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/eap_batch8.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Earnings batch 8 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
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
    res_file = folder / f"{SPEC['batch']}.json"
    if res_file.exists():
        sys.exit("this batch already ran; a rerun would be a new trial. Register a new batch instead")
    events = load_events(data / "research" / "news" / "news.sqlite", SPEC["holdout_from"])
    store = BarStore.from_settings(s)
    syms = [x for x in Universe.load(store).stocks if x != "SPY" and x in events]
    frames = {}
    for x in syms:
        f = store.frame(x)
        if len(f):
            frames[x] = f["close"][f.index < SPEC["holdout_from"]]
    close = pd.DataFrame(frames)
    spy = store.frame("SPY")["close"]
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in SPEC["prior_files"].items() if (folder / f).exists()}
    res = study(close, events, spy, tbill(data / "research" / "dtb3.csv"), prior)
    series = res.pop("_series")
    res["names_priced"] = int(close.shape[1])
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"eap8_{k}.csv", header=True)
    print("YEARS " + json.dumps({k: v["years_ret"] for k, v in {**res["books"], **res["blends"]}.items()}))
    print("CORR " + json.dumps(res["corr_monthly"]))
    slim = {"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"], "candidates": res["candidates"],
            "names_priced": res["names_priced"], "names_with_events": res["names_with_events"], "events": res["events"], "first_event": res["first_event"],
            "books": {k: {x: v.get(x) for x in ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "corr_spy_daily",
                                                "avg_names_long", "days_active_share", "candidate", "clears_ledger_bar")} for k, v in res["books"].items()},
            "blends": {k: {x: v.get(x) for x in ("from", "books", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "checks", "verdict", "keeper", "gap_to_goal")}
                       | {"spy_same_window": v["spy_same_window"].get("sharpe")} for k, v in res["blends"].items()}}
    print(json.dumps(slim, default=str))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
