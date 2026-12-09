"""ETF books batch 3 (docs/29, "ETF books batch 3"): eight cheap ETF and calendar books plus two blends, aimed at the
1.2 Sharpe goal by adding books that move differently from what the desk holds. Registered before it runs.

Every setting below is a round, standard one from the literature; nothing is fitted. Books:

  overnight_spy      hold SPY from each close to the next open (closing auction in, opening auction out)
  turn_of_month_spy  hold SPY on the last trading day of a month and the first three of the next
  tlt_month_end      hold TLT on the last five trading days of each month (index-extension demand)
  sector_mom_ls      9 SPDR sectors, 12-1 month momentum: long the top 3, short the bottom 3, monthly
  sector_rev_weekly  9 SPDR sectors, last 5 sessions: long the 2 worst, short the 2 best, weekly
  country_mom_ls     18 country ETFs, 12-1 month momentum: long the top 4, short the bottom 4, monthly
  lev_decay_pair     short SSO and short SDS, half each, reset weekly (earns the daily-reset decay; crash risk)
  risk_parity_3      SPY, TLT, GLD sized by inverse 63-day volatility, scaled to 10% expected volatility, monthly

Blends (one trial each):
  blend_candidates   SPY plus every book that clears the candidate bars, inverse-volatility weights from the
                     trailing 12 months, the whole scaled to 10% expected volatility, gross capped at 2x
  blend_all          the same, with all eight books

Accounting: return = T-bills + weights x (ETF return - T-bills) - trading costs - borrow on shorts - 1.5% a year on any
gross above 1x. Costs per side are in SPEC["bps"]. Signal books decide on a close and trade on the next close.
Calendar books trade at the known close (the dates are known in advance).

Data: Alpaca daily bars adjusted for splits and dividends, 2016-01-01 to 2025-06-30. Before 2016 the test store's
bars are spliced in for a symbol only if, on 2016 to mid-2025, the store's daily returns match Alpaca's (correlation
0.995 or more and a mean gap under 0.3% a year), i.e. they are total-return bars. Otherwise the book starts in 2016.
Bars from 2025-07-01 (the holdout) are never read in `run`.

  cd ~/abg-next && .venv/bin/python scripts/etf_books_batch.py fingerprint
  cd ~/abg-next && .venv/bin/python scripts/etf_books_batch.py run          # refuses the live data directory

Writes <data>/research/books/etf_batch3.json and one daily-return file per book (etf3_<book>.csv).
Research, not advice: nothing here changes the desk or a rule, and nothing is traded.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import time
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "29-edge-search.md"
SECTORS = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
COUNTRIES = ["EWJ", "EWG", "EWU", "EWC", "EWA", "EWZ", "EWH", "EWS", "EWT", "EWY", "EWW", "EWP", "EWI", "EWQ", "EWL",
             "EWN", "EWD", "EZA"]
SPEC = {
    "batch": "etf_batch3", "holdout_from": "2025-07-01", "alpaca_from": "2016-01-01", "alpaca_to": "2025-06-30",
    "symbols": sorted(set(["SPY", "TLT", "GLD", "SSO", "SDS"] + SECTORS + COUNTRIES)),
    "splice": {"min_corr": 0.995, "max_gap_pa": 0.003},
    "bps": {"SPY": 0.75, "TLT": 2.0, "GLD": 2.0, "SSO": 5.0, "SDS": 5.0, **{s: 3.0 for s in SECTORS}, **{c: 8.0 for c in COUNTRIES}},
    "borrow_pa": {"default": 0.005, "countries": 0.01, "SSO": 0.01, "SDS": 0.03},
    "spread_pa": 0.015,
    "books": {
        "overnight_spy": {"asset": "SPY"},
        "turn_of_month_spy": {"asset": "SPY", "last_days": 1, "first_days": 3},
        "tlt_month_end": {"asset": "TLT", "last_days": 5},
        "sector_mom_ls": {"universe": "SECTORS", "look": 252, "skip": 21, "n": 3, "rebalance": "month", "lag": 1},
        "sector_rev_weekly": {"universe": "SECTORS", "look": 5, "skip": 0, "n": 2, "reverse": True, "rebalance": "week", "lag": 1},
        "country_mom_ls": {"universe": "COUNTRIES", "look": 252, "skip": 21, "n": 4, "rebalance": "month", "lag": 1},
        "lev_decay_pair": {"weights": {"SSO": -0.5, "SDS": -0.5}, "rebalance": "week"},
        "risk_parity_3": {"assets": ["SPY", "TLT", "GLD"], "vol_window": 63, "target_vol": 0.10, "gross_cap": 2.0,
                          "rebalance": "month", "lag": 1},
    },
    "blend": {"vol_window": 252, "target_vol": 0.10, "gross_cap": 2.0, "rebalance_bps": 2.0, "min_books": 2},
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "blend_pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15, "t": "ledger_bar"},
    "ledger": {"before": 85, "this_batch": 10, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered(doc: Path | None = None) -> str | None:
    doc = doc or DOC
    if not doc.exists():
        return None
    m = re.search(r"ETF books batch 3 fingerprint: `([0-9a-f]{16})`", doc.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    """Two-sided Bonferroni t bar at the trial count after this batch (41 trials gave 3.23)."""
    lg = (sp or SPEC)["ledger"]
    n = lg["before"] + lg["this_batch"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * n)), 2)


# ---------------------------------------------------------------- calendars

def month_pos(idx: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray]:
    """Trading-day position from the start of the month (1 = first) and from the end (0 = last day)."""
    per = pd.Series(idx.to_period("M"), index=idx)
    start = per.groupby(per).cumcount().to_numpy() + 1
    end = per.groupby(per).cumcount(ascending=False).to_numpy()
    return start, end


def period_end(idx: pd.DatetimeIndex, kind: str) -> np.ndarray:
    """True on the last session of each month (or ISO week). The final bar is never one: its period may be open."""
    per = idx.to_period("M") if kind == "month" else pd.Index([f"{d.isocalendar()[0]}-{d.isocalendar()[1]}" for d in idx])
    s = pd.Series(per, index=idx)
    out = (s != s.shift(-1)).to_numpy().copy()
    out[-1] = False
    return out


# ---------------------------------------------------------------- engines

def drift_book(ret: pd.DataFrame, tgt: pd.DataFrame, rf: pd.Series, bps: dict, borrow: dict, spread_pa: float,
               lag: int) -> pd.DataFrame:
    """Daily net returns. ``tgt`` rows hold weights decided on that close (NaN rows: no decision); they are traded
    ``lag`` sessions later at the close and earn from the next session. Positions drift between trades."""
    r = ret.fillna(0.0).to_numpy()
    rfa = rf.reindex(ret.index).fillna(0.0).to_numpy()
    t = tgt.shift(lag).to_numpy()
    cost = np.array([bps.get(c, 5.0) for c in ret.columns]) / 1e4
    brw = np.array([borrow.get(c, borrow["default"]) for c in ret.columns]) / 252
    n, k = r.shape
    w = np.zeros(k)
    out, gross, turn = np.full(n, np.nan), np.zeros(n), np.zeros(n)
    started = False
    for i in range(n):
        if started:
            g = np.abs(w).sum()
            rp = rfa[i] + float(w @ (r[i] - rfa[i])) - float((-w.clip(max=0)) @ brw) - max(g - 1, 0.0) * spread_pa / 252
            out[i] = rp
            gr = 1 + rfa[i] + float(w @ (r[i] - rfa[i]))
            w = w * (1 + r[i]) / gr if gr > 0 else w
        row = t[i]
        if not np.isnan(row).all():
            new = np.nan_to_num(row)
            tc = float(np.abs(new - w) @ cost)
            turn[i] = float(np.abs(new - w).sum())
            if started:
                out[i] -= tc
            else:
                out[i] = rfa[i] - tc                       # the first trade: cash until this close, then the cost
            w, started = new, True
        gross[i] = np.abs(w).sum()
    return pd.DataFrame({"ret": out, "gross": gross, "turnover": turn}, index=ret.index)


def calendar_book(ret: pd.Series, held: np.ndarray, rf: pd.Series, bps: float) -> pd.Series:
    """Weight held[i] earns day i's return (entered at the close before). Cost on every change, on the change day's
    close (charged to the day before the first held day and to the last held day)."""
    rfa = rf.reindex(ret.index).fillna(0.0).to_numpy()
    h = held.astype(float)
    nxt = np.append(h[1:], 0.0)
    trade = np.abs(nxt - h)                                # trade on day i's close moves h[i] -> h[i+1]
    out = rfa + h * (ret.fillna(0.0).to_numpy() - rfa) - trade * bps / 1e4
    return pd.Series(out, index=ret.index)


def rank_targets(close: pd.DataFrame, look: int, skip: int, n: int, kind: str, reverse: bool = False) -> pd.DataFrame:
    """Equal-weight long/short on past return (close t-skip over close t-look-... ), decided at each period end."""
    past = close.shift(skip) / close.shift(look + skip) - 1
    pe = period_end(close.index, kind)
    tgt = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
    for i in np.flatnonzero(pe):
        row = past.iloc[i].dropna()
        if len(row) < 2 * n + 1:
            continue
        o = row.sort_values()
        lo, hi = o.index[:n], o.index[-n:]
        w = pd.Series(0.0, index=close.columns)
        long_, short_ = (lo, hi) if reverse else (hi, lo)
        w[long_], w[short_] = 1.0 / n, -1.0 / n
        tgt.iloc[i] = w.to_numpy()
    return tgt


def fixed_targets(idx: pd.DatetimeIndex, cols, weights: dict, kind: str) -> pd.DataFrame:
    pe = period_end(idx, kind)
    pe[0] = True
    tgt = pd.DataFrame(np.nan, index=idx, columns=cols)
    tgt.loc[pe] = [weights.get(c, 0.0) for c in cols]
    return tgt


def risk_parity_targets(ret: pd.DataFrame, b: dict) -> pd.DataFrame:
    pe = period_end(ret.index, "month")
    tgt = pd.DataFrame(np.nan, index=ret.index, columns=ret.columns)
    win = b["vol_window"]
    for i in np.flatnonzero(pe):
        if i < win:
            continue
        x = ret.iloc[i - win + 1:i + 1].dropna(axis=1, how="any")
        if x.shape[1] < len(b["assets"]):
            continue
        v = x.std() * math.sqrt(252)
        w = (1 / v) / (1 / v).sum()
        ex = math.sqrt(float(w @ (x.cov() * 252) @ w))
        w = w * b["target_vol"] / ex
        w = w * min(1.0, b["gross_cap"] / w.abs().sum())
        tgt.iloc[i] = w.reindex(ret.columns).fillna(0.0).to_numpy()
    return tgt


def blend(books: pd.DataFrame, rf: pd.Series, b: dict) -> pd.DataFrame:
    """Book allocations from trailing data only, decided at month ends, held (drifting) to the next one."""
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
        w = (1 / v) / (1 / v).sum()
        e = math.sqrt(float(w @ (x.cov() * 252) @ w))
        w = w * b["target_vol"] / e
        w = w * min(1.0, b["gross_cap"] / w.abs().sum())
        tgt.iloc[i] = w.reindex(books.columns).fillna(0.0).to_numpy()
    zero_bps = {c: b["rebalance_bps"] for c in books.columns}
    # book returns already carry their own T-bill leg; the blend earns T-bills + w x (book - T-bills)
    out = drift_book(books, tgt, rf, zero_bps, {"default": 0.0}, 0.0, lag=1)
    set_ = tgt.dropna(how="all")
    out.attrs["last_target"] = set_.iloc[-1].to_dict() if len(set_) else None    # for display (paper live marks)
    return out


# ---------------------------------------------------------------- statistics

def stats(ret: pd.Series, rf: pd.Series) -> dict:
    ret = ret.dropna()
    if len(ret) < 120:
        return {"n_days": int(len(ret)), "note": "not in data"}
    ex = ret - rf.reindex(ret.index).fillna(0.0)
    yrs = len(ret) / 252
    eq = (1 + ret).cumprod()
    sh = float(ex.mean() / ex.std() * math.sqrt(252)) if ex.std() > 0 else 0.0
    mid = ret.index[len(ret) // 2]
    h = [ex[ex.index < mid], ex[ex.index >= mid]]
    hs = [round(float(x.mean() / x.std() * math.sqrt(252)), 3) if x.std() > 0 else 0.0 for x in h]
    return {"from": str(ret.index[0].date()), "to": str(ret.index[-1].date()), "years": round(yrs, 1),
            "cagr": round(float(eq.iloc[-1] ** (1 / yrs) - 1), 4), "vol": round(float(ret.std() * math.sqrt(252)), 4),
            "sharpe": round(sh, 3), "t": round(sh * math.sqrt(yrs), 2), "halves_sharpe": hs,
            "max_dd": round(float((eq / eq.cummax() - 1).min()), 4)}


def yearly(ret: pd.Series) -> dict:
    r = ret.dropna()
    return {str(k): round(float(v), 4) for k, v in ((1 + r).groupby(r.index.year).prod() - 1).items()}


# ---------------------------------------------------------------- data

def splice(alp: pd.Series, store: pd.Series, sp: dict) -> tuple[pd.Series, dict]:
    """Extend Alpaca's series back with the store's when the store is total-return (checked on the overlap)."""
    alp = alp.dropna()
    info = {"alpaca_first": str(alp.index[0].date()) if len(alp) else None}
    if store is None or store.dropna().empty or alp.empty:
        return alp, {**info, "spliced": False, "why": "no store bars"}
    store = store.dropna()
    a, s = alp.pct_change(), store.pct_change()
    a, s = a.align(s, join="inner")
    ok = a.notna() & s.notna()
    a, s = a[ok], s[ok]
    if len(a) < 500:
        return alp, {**info, "spliced": False, "why": "short overlap"}
    corr, gap = float(a.corr(s)), float((a - s).mean() * 252)
    info.update({"overlap_corr": round(corr, 4), "gap_pa": round(gap, 4)})
    if corr < sp["splice"]["min_corr"] or abs(gap) > sp["splice"]["max_gap_pa"]:
        return alp, {**info, "spliced": False, "why": "store bars are not total-return or differ"}
    early = store[store.index < alp.index[0]]
    if early.empty:
        return alp, {**info, "spliced": False, "why": "store starts no earlier"}
    j = alp.index[0]
    if j not in store.index:
        return alp, {**info, "spliced": False, "why": "no common join day"}
    early = early * (alp.iloc[0] / store.loc[j])
    out = pd.concat([early, alp]).sort_index()
    return out, {**info, "spliced": True, "first": str(out.index[0].date())}


def fetch_alpaca(s, syms: list[str], sp: dict, start: str, end: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    import httpx
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    close, opn = {}, {}
    with httpx.Client(timeout=120.0) as cl:
        token = None
        while True:
            time.sleep(0.35)
            p = {"symbols": ",".join(syms), "timeframe": "1Day", "start": start, "end": end, "adjustment": "all",
                 "feed": "sip", "limit": 10000}
            r = cl.get("https://data.alpaca.markets/v2/stocks/bars", params={**p, **({"page_token": token} if token else {})}, headers=ah)
            if r.status_code == 429:
                time.sleep(30)
                continue
            if r.status_code != 200:
                sys.exit(f"alpaca bars HTTP {r.status_code}")
            j = r.json()
            for sym, rows in (j.get("bars") or {}).items():
                for b in rows:
                    d = b["t"][:10]
                    close.setdefault(sym, {})[d] = b["c"]
                    opn.setdefault(sym, {})[d] = b["o"]
            token = j.get("next_page_token")
            if not token:
                break
    C, O = pd.DataFrame(close).sort_index(), pd.DataFrame(opn).sort_index()
    C.index, O.index = pd.to_datetime(C.index), pd.to_datetime(O.index)
    return C, O


# ---------------------------------------------------------------- the study

def build_books(close: pd.DataFrame, opn: pd.DataFrame, rf: pd.Series, sp: dict | None = None) -> pd.DataFrame:
    sp = sp or SPEC
    ret = close.pct_change()
    bk = sp["books"]
    bps, brw = sp["bps"], {**{c: sp["borrow_pa"]["countries"] for c in COUNTRIES}, **sp["borrow_pa"]}
    out = {}
    # overnight: close(t-1) -> open(t), both auctions, cash during the day
    spy_on = opn["SPY"] / close["SPY"].shift(1) - 1
    rfa = rf.reindex(close.index).fillna(0.0)
    on = rfa + (spy_on - rfa) - 2 * bps["SPY"] / 1e4
    out["overnight_spy"] = on.where(spy_on.notna())
    s_pos, e_pos = month_pos(close.index)
    tom = bk["turn_of_month_spy"]
    held = (e_pos < tom["last_days"]) | (s_pos <= tom["first_days"])
    x = ret["SPY"].dropna().index
    out["turn_of_month_spy"] = calendar_book(ret["SPY"], held, rf, bps["SPY"]).where(ret["SPY"].notna()).loc[x[0]:]
    tme = bk["tlt_month_end"]
    held = e_pos < tme["last_days"]
    out["tlt_month_end"] = calendar_book(ret["TLT"], held, rf, bps["TLT"]).where(ret["TLT"].notna())
    for name in ("sector_mom_ls", "sector_rev_weekly", "country_mom_ls"):
        b = bk[name]
        cols = SECTORS if b["universe"] == "SECTORS" else COUNTRIES
        cols = [c for c in cols if c in close.columns]
        tgt = rank_targets(close[cols], b["look"], b["skip"], b["n"], b["rebalance"], b.get("reverse", False))
        res = drift_book(ret[cols], tgt, rf, bps, brw, sp["spread_pa"], b["lag"])
        out[name] = res["ret"]
    b = bk["lev_decay_pair"]
    cols = list(b["weights"])
    live = close[cols].notna().all(axis=1)
    idx = close.index[live]
    res = drift_book(ret.loc[idx, cols], fixed_targets(idx, cols, b["weights"], b["rebalance"]), rf, bps, brw, sp["spread_pa"], 0)
    out["lev_decay_pair"] = res["ret"].reindex(close.index)
    b = bk["risk_parity_3"]
    res = drift_book(ret[b["assets"]], risk_parity_targets(ret[b["assets"]], b), rf, bps, brw, sp["spread_pa"], b["lag"])
    out["risk_parity_3"] = res["ret"]
    return pd.DataFrame(out)


def study(close: pd.DataFrame, opn: pd.DataFrame, tbill_pa: pd.Series, sp: dict | None = None) -> dict:
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    close, opn = close[close.index < cut], opn[opn.index < cut]     # nothing from the holdout is read
    rf = tbill_pa.reindex(close.index).ffill().fillna(0.0) / 252
    books = build_books(close, opn, rf, sp)
    books = books.where(books.notna().cumsum() > 0)
    spy = close["SPY"].pct_change()
    bar = ledger_bar(sp)
    res = {"batch": sp["batch"], "fingerprint": fingerprint(), "ledger_t_bar": bar,
           "trials_after": sp["ledger"]["before"] + sp["ledger"]["this_batch"], "books": {}, "blends": {}}
    cand = []
    for name in books.columns:
        st = stats(books[name], rf)
        c = sp["candidate"]
        ok = st.get("sharpe") is not None and "note" not in st and st["sharpe"] >= c["sharpe"] and min(st["halves_sharpe"]) > 0 and st["t"] >= c["t"]
        found = ok and st["t"] >= bar
        r = books[name].dropna()
        corr = float(r.corr(spy.reindex(r.index))) if len(r) > 120 else None
        res["books"][name] = {**st, "corr_spy_daily": None if corr is None else round(corr, 3), "candidate": bool(ok),
                              "clears_ledger_bar": bool(found), "years_ret": yearly(books[name])}
        if ok:
            cand.append(name)
    spy_ret = spy.where(spy.notna())
    res["spy"] = {**stats(spy_ret, rf), "years_ret": yearly(spy_ret)}
    res["candidates"] = cand
    m = books.join(spy_ret.rename("SPY"))
    res["corr_monthly"] = (((1 + m).groupby(m.index.to_period("M")).prod(min_count=1) - 1).corr().round(2)).to_dict()
    series = {f"book_{k}": books[k] for k in books.columns}
    for name, cols in (("blend_candidates", ["SPY"] + cand), ("blend_all", ["SPY"] + list(books.columns))):
        bl = blend(m[cols], rf, sp["blend"])["ret"]
        bl = bl[bl.index >= bl.dropna().index[0]] if bl.notna().any() else bl
        st = stats(bl, rf)
        p = sp["blend_pass"]
        checks = {} if "note" in st else {"sharpe": st["sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
                                          "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar}
        res["blends"][name] = {**st, "books": cols, "checks": checks, "verdict": "passes" if checks and all(checks.values()) else "fails",
                               "gap_to_goal": None if "note" in st else round(st["sharpe"] - p["sharpe"], 3),
                               "years_ret": yearly(bl), "spy_same_window": stats(spy_ret.reindex(bl.dropna().index), rf)}
        series[name] = bl
    try:
        from sharpe_windows import window_table
        res["sharpe_table"] = {k: window_table(v, rf, sp["holdout_from"]) for k, v in {"SPY": spy_ret, **series}.items()}
    except Exception as e:                                  # reporting only
        res["sharpe_table_error"] = repr(e)
    res["_series"] = series
    return res


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/etf_books_batch.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'ETF books batch 3 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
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
    res_file = folder / f"{SPEC['batch']}.json"
    if res_file.exists():
        sys.exit("this batch already ran; a rerun would be a new trial. Register a new batch instead")
    cache = data / "research" / "etf3"
    cache.mkdir(parents=True, exist_ok=True)
    cf, of = cache / "alp_close.pkl", cache / "alp_open.pkl"
    if not cf.exists():
        C, O = fetch_alpaca(s, SPEC["symbols"], SPEC, SPEC["alpaca_from"], SPEC["alpaca_to"] + "T23:59:59Z")
        C.to_pickle(cf)
        O.to_pickle(of)
    C, O = pd.read_pickle(cf), pd.read_pickle(of)
    store = BarStore.from_settings(s)
    close, opn, data_rep = {}, {}, {}
    for sym in SPEC["symbols"]:
        if sym not in C.columns:
            data_rep[sym] = "not in data"
            continue
        fr = store.frame(sym)
        sc = fr["close"] if len(fr) else None
        so = fr["open"] if len(fr) else None
        close[sym], info = splice(C[sym], sc, SPEC)
        if info.get("spliced"):
            ao, oi = splice(O[sym], so, SPEC)
            # the overnight book needs opens on the same basis; keep the spliced open only if it passed too
            opn[sym] = ao if oi.get("spliced") else O[sym].reindex(close[sym].index)
            info["open_spliced"] = bool(oi.get("spliced"))
        else:
            opn[sym] = O[sym]
        data_rep[sym] = info
    close, opn = pd.DataFrame(close).sort_index(), pd.DataFrame(opn).sort_index()
    res = study(close, opn, tbill(data / "research" / "dtb3.csv"))
    series = res.pop("_series")
    res["data"] = data_rep
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"etf3_{k}.csv", header=True)
    slim = {"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"], "candidates": res["candidates"],
            "spy": {k: res["spy"].get(k) for k in ("from", "sharpe", "cagr", "max_dd")},
            "books": {k: {x: v.get(x) for x in ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "corr_spy_daily", "candidate")}
                      for k, v in res["books"].items()},
            "blends": {k: {x: v.get(x) for x in ("from", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "checks", "verdict", "gap_to_goal")}
                       | {"spy_sharpe_same_window": v["spy_same_window"].get("sharpe")} for k, v in res["blends"].items()},
            "spliced": {k: (v.get("first") if isinstance(v, dict) and v.get("spliced") else "2016") for k, v in data_rep.items()}}
    print(json.dumps(slim, default=str))
    print("YEARS " + json.dumps({k: v["years_ret"] for k, v in {**res["books"], **res["blends"], "SPY": res["spy"]}.items()}))
    print("CORR " + json.dumps(res["corr_monthly"]))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
