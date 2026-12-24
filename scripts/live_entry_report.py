"""Live entry report (Toluwani, Dec 23 2026: "a fully sped up version of the day where it would still make its decisions the
way it would but under a live like simulation"). REPORT ONLY: 0 trials, no rule, tier or book changes.

  replay   the REAL live watcher (abg/research_bot/noise_live.Watcher, the code cron runs every minute) fed 1-minute SIP
           bars one minute at a time: at 10:00 it can read only bars that finished by 10:00, and it is filled at the
           first price of a later minute (fill_delay_min). Nothing is posted or sent. Set beside (a) the nightly paper
           score of the same days, (b) the live log of the same days.
  day      the three day books' tested rule with every entry and exit filled m minutes after the check, from 2020.
  futures  the morning futures rules with the entry m minutes late (at most 5: the rules refuse a later bar), and what the
           price does in the seconds after the entry (stored 1-second bars). Same sample as their batches.
  daily    books traded at a close, moved whole sessions later; the two stock-pool books also at the next open and at the
           very close that picks them (that last one cannot be traded: it is the ceiling).
Reading rule, written first: an edge is "robust to entry" if its since-2020 Sharpe at the slowest realistic fill (day and
futures: 2 minutes; daily: next session) keeps at least 70% of its zero-delay value and stays positive. Anything picked
from these tables for a new version is hindsight and needs its own registered batch and trials.

  cd ~/abg-next && .venv/bin/python scripts/live_entry_report.py fingerprint | preflight | fetch | run | selftest
Writes research/live_entry/*.pkl and research/books/live_entry_report.json. Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "report": "live_entry_report", "trials": 0, "minute_from": "2019-11-15", "score_from": "2020-01-01", "day_end": "2026-11-30",
    "signals": {"SPY": "UPRO", "QQQ": "TQQQ", "XLK": "TECL", "SOXX": "SOXL"},
    "bps_side": {"UPRO": 1.26, "TQQQ": 1.03, "TECL": 2.33, "SOXL": 2.49}, "locate_bps": 0.5,
    "day_delays_min": [0, 1, 2, 3, 5, 10, 15, 25], "replay": {"from": "2026-09-01", "to": "2026-12-23", "fill_delay_min": [0, 1], "prices": "raw, as the live feed"},
    "fut_delays_min": [0, 1, 2, 3, 5], "fut_seconds": [1, 2, 5, 10, 30, 60], "filing_delays": [0, 1, 2, 3, 5],
    "pool_steps": {"same_close": 0, "next_open": 1, "next_close": 2, "open_after": 3, "close_after": 4}, "keep_share": 0.7,
}
DAY_BOOKS = {"noise_lev_long": ("long", ["SPY", "QQQ"]), "noise_lev_both_short3x": ("short3x", ["SPY", "QQQ"]),
             "noise_day4_both": ("short3x", ["SPY", "QQQ", "XLK", "SOXX"])}
WATCH = {"long": "noise_lev_long", "both": "noise_lev_both_short3x", "four": "noise_day4_both"}
URL = "https://data.alpaca.markets/v2/stocks/bars"
PACE_S = 0.35


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Live entry report fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def symbols() -> list[str]:
    return [*SPEC["signals"], *SPEC["signals"].values()]


def stats(x: pd.Series) -> dict:
    """Of daily returns above T-bills."""
    x = x.dropna()
    if len(x) < 5 or not x.std() > 0:
        return {"days": len(x), "sharpe": None}
    eq = (1 + x).cumprod()
    return {"days": len(x), "sharpe": round(float(x.mean() / x.std() * math.sqrt(252)), 2), "pct_yr": round(float(x.mean() * 252) * 100, 1),
            "max_dd_pct": round(float((eq / eq.cummax().clip(lower=1)).min() - 1) * 100, 1)}


# ---------------------------------------------------------------- data

def rth(b: pd.DataFrame) -> pd.DataFrame:
    """Alpaca bar rows -> regular-session rows on a New York clock."""
    if not len(b):
        return pd.DataFrame(columns=["o", "h", "l", "c", "v"], dtype="float32")
    ts = pd.to_datetime(b["t"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    m = ts.dt.hour * 60 + ts.dt.minute
    return b.assign(ts=ts)[(m >= 570) & (m < 960)].set_index("ts")[["o", "h", "l", "c", "v"]].astype("float32")


def _pages(cl, ah: dict, prm: dict, adjustment: str = "all"):
    token = None
    while True:
        for wait in (PACE_S, 2, 5, 15):
            time.sleep(wait)
            r = cl.get(URL, params={**prm, "limit": 10000, "feed": "sip", "adjustment": adjustment, **({"page_token": token} if token else {})}, headers=ah)
            if r.status_code == 200:
                break
        r.raise_for_status()                                   # an incomplete file is never written
        j = r.json()
        yield j.get("bars") or {}
        token = j.get("next_page_token")
        if not token:
            return


def fetch(s, data: Path) -> dict:
    import httpx
    import reversal_batch210 as B210
    out = data / "research" / "live_entry"
    out.mkdir(parents=True, exist_ok=True)
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    end, rep = SPEC["replay"]["to"] + "T23:59:59Z", {}
    with httpx.Client(timeout=120.0) as cl:
        for sym in symbols():
            f = out / f"m1_{sym}.pkl"
            if not f.exists():
                parts = []
                for bars in _pages(cl, ah, {"symbols": sym, "timeframe": "1Min", "start": SPEC["minute_from"], "end": end}):
                    parts.append(rth(pd.DataFrame(bars.get(sym) or [])))
                pd.to_pickle(pd.concat(parts).sort_index(), f)
            rep[sym] = len(pd.read_pickle(f))
            print(json.dumps({sym: rep[sym]}), flush=True)
            f = out / f"m1raw_{sym}.pkl"                           # the live feed is unadjusted: a dividend moves every earlier adjusted price
            if not f.exists():
                a = str((pd.Timestamp(SPEC["replay"]["from"]) - pd.Timedelta(days=45)).date())
                parts = [rth(pd.DataFrame(bars.get(sym) or [])) for bars in _pages(cl, ah, {"symbols": sym, "timeframe": "1Min", "start": a, "end": end}, "raw")]
                pd.to_pickle(pd.concat(parts).sort_index(), f)
        f = out / "pool_open_close.pkl"
        if not f.exists():
            syms = sorted({x for m in B210.load(data)[3].values() for x in m["names"]})
            got: dict = {"o": {}, "c": {}}
            for i in range(0, len(syms), 100):
                for bars in _pages(cl, ah, {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day", "start": "2016-01-01", "end": S26.SAMPLE_END + "T23:59:59Z"}):
                    for sym, rows in bars.items():
                        for b in rows or []:
                            for k in got:
                                got[k].setdefault(sym, {})[b["t"][:10]] = b[k]
            dfs = {k: pd.DataFrame(v).sort_index() for k, v in got.items()}
            for d in dfs.values():
                d.index = pd.to_datetime(d.index)
            pd.to_pickle(dfs, f)
        rep["pool_names"] = pd.read_pickle(f)["c"].shape[1]
        import paper_track as PT
        import sec_events_batch22 as B22
        now = pd.Timestamp.now(tz="America/New_York")              # how fresh is the filing list the nightly paper run reads?
        r = cl.get(f"https://www.sec.gov/Archives/edgar/full-index/{now.year}/QTR{now.quarter}/form.idx", headers=PT.edgar_headers(s))
        rep["edgar_index"] = {"read_at_et": now.strftime("%Y-%m-%d %H:%M"), "http": r.status_code,
                              "last_filing_date": str(pd.to_datetime(B22.parse_index(r.text, PT.PAPER_FORMS)["date"]).max().date()) if r.status_code == 200 else None}
    return rep


def grid(b: pd.DataFrame) -> pd.DataFrame:
    """Every minute of every session (390, or 210 on a half day). A minute with no trade carries the last price, volume 0."""
    day = b.index.normalize()
    last = b.index.to_series().groupby(day).max()
    keep = []
    for d, t in last.items():
        n = 390 if t.hour * 60 + t.minute >= 14 * 60 else 210
        keep.append(pd.date_range(d + pd.Timedelta(minutes=570), periods=n, freq="min"))
    g = b[~b.index.duplicated()].reindex(keep[0].append(keep[1:]) if len(keep) > 1 else keep[0])
    c = g["c"].groupby(g.index.normalize()).ffill()
    for k in ("o", "h", "l", "c"):
        g[k] = g[k].fillna(c)
    first = g["o"].groupby(g.index.normalize()).bfill()        # minutes before a session's first trade
    for k in ("o", "h", "l", "c"):
        g[k] = g[k].fillna(first)
    return g.assign(v=g["v"].fillna(0.0)).astype(float)


def five(g: pd.DataFrame) -> pd.DataFrame:
    x = g.groupby(g.index.floor("5min")).agg(open=("o", "first"), high=("h", "max"), low=("l", "min"), close=("c", "last"), volume=("v", "sum"))
    return x


# ---------------------------------------------------------------- the sped-up day

class TapeFeed:
    """The live feed's two calls, answered from stored minutes: nothing after ``now`` is ever returned as a bar."""

    def __init__(self, minutes: dict[str, pd.DataFrame], fill_delay_min: int = 0):
        self.delay, self.now = fill_delay_min, None
        self.m = {s: {str(d.date()): x for d, x in g.groupby(g.index.normalize())} for s, g in minutes.items()}
        self.b = {}
        for s in minutes:
            self.b[s] = {d: [(t.strftime("%Y-%m-%d %H:%M"), *map(float, r)) for t, r in zip(x5.index, x5.to_numpy())]
                         for d, x5 in ((d, five(x)) for d, x in self.m[s].items())}

    def bars5(self, syms, start, end):
        lim = (self.now - dt.timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
        return {s: [r for d in self.b[s] if start <= d <= end for r in self.b[s][d] if r[0] <= lim] for s in syms}, None

    def latest(self, syms):
        out, day = {}, self.now.date().isoformat()
        for s in syms:
            x = self.m[s].get(day)
            if x is None:
                continue
            i = self.now.hour * 60 + self.now.minute - 570 + self.delay
            out[s] = (float(x["o"].iloc[i]) if i < len(x) else float(x["c"].iloc[-1]), self.now)
        return out, None


def replay(minutes: dict, days: list[str], book: str, delay: int) -> tuple[pd.Series, list[dict]]:
    """Every minute from 09:31 to 16:06 of each day through the live Watcher. Returns daily return and the trade log."""
    from abg.research_bot import live_signals as LS
    from abg.research_bot import noise_live as NL
    feed = TapeFeed(minutes, delay)
    with tempfile.TemporaryDirectory() as tmp:
        w = NL.Watcher(SimpleNamespace(), tmp, feed, post=lambda *a: 200, book=book)      # empty settings: every channel off
        for d in days:
            t = dt.datetime.fromisoformat(f"{d}T09:31:05").replace(tzinfo=LS.NY)
            for _ in range(396):
                feed.now = t
                w.tick(t)
                t += dt.timedelta(minutes=1)
        p = LS.log_path(tmp)
        rows = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    share = 1 / len(NL.BOOKS[book].get("exec", NL.SPEC["exec"]))
    r = pd.Series(0.0, index=days)
    for x in rows:
        if x["event"] == "closed":
            r[x["day"]] += x["leg_pnl"] * share
    r.index = pd.to_datetime(r.index)
    return r, rows


def log_rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def against_live(live: list[dict], mine: list[dict], strategy: str) -> dict:
    """Same day, ETF, check and side in both logs? And how late and how far off the live entry was."""
    key = lambda r: (r["day"], r["signal_on"], r["check"], r["side"])  # noqa: E731
    a = {key(r): r for r in live if r.get("event") == "open" and r.get("strategy") == strategy}
    if not a:
        return {"live_entries": 0}
    b = {key(r): r for r in mine if r["event"] == "open" and r["day"] in {k[0] for k in a}}
    both = sorted(set(a) & set(b))
    sec = [(dt.datetime.fromisoformat(f"{k[0]}T{a[k]['time']}") - dt.datetime.fromisoformat(f"{k[0]}T{k[2]}")).total_seconds() for k in a]
    gap = [(1 if k[3] == "long" else -1) * (a[k]["entry"] / b[k]["entry"] - 1) * 1e4 for k in both]
    return {"live_entries": len(a), "replay_entries_same_days": len(b), "in_both": len(both),
            "only_live": [list(k) for k in sorted(set(a) - set(b))][:12], "only_replay": [list(k) for k in sorted(set(b) - set(a))][:12],
            "live_seconds_after_check": {"median": float(np.median(sec)), "max": float(np.max(sec))},
            "live_entry_worse_by_bps": {"median": round(float(np.median(gap)), 1), "mean": round(float(np.mean(gap)), 1)} if gap else None}


# ---------------------------------------------------------------- delays

def late_open(g: pd.DataFrame, m5: dict, delay: int) -> dict:
    """The traded ETF's 5-minute matrices with every fill price read ``delay`` minutes after the check. The engine fills a
    check at the next 5-minute bar's open, so only that one table changes."""
    x = g[g.index.normalize().isin(m5["days"])]
    P = x["o"].to_numpy().reshape(-1, 390)
    j = np.minimum(np.arange(78) * 5 + delay, 389)
    return {**m5, "open": pd.DataFrame(P[:, j], index=m5["days"], columns=range(78))}


def day_books(minutes: dict, delays: list[int]) -> tuple[dict, dict]:
    import intraday_batch27 as B27
    import noise_short_batch180 as B180
    mats = {s: B27.day_matrices(five(g)) for s, g in minutes.items()}
    out, trips = {}, {}
    for book, (mode, sigs) in DAY_BOOKS.items():
        for k in delays:
            parts = []
            for sg in sigs:
                ex = SPEC["signals"][sg]
                b = SPEC["bps_side"][ex]
                g, c, tl, ts = B180.noise_both(mats[sg], late_open(minutes[ex], mats[ex], k), None, b, b, mode)
                parts.append(g - c)
                trips[book] = trips.get(book, 0) + (int(tl.sum() + ts.sum()) if k == delays[0] else 0)
            out[(book, k)] = pd.concat(parts, axis=1).fillna(0.0).mean(axis=1)
    return out, trips


def drop_minutes(nq: dict, at: dict, k: int) -> dict:
    """Without the ``k`` minutes from each day's entry minute, the tested rules enter k minutes late, all else unchanged."""
    out = {}
    for d, a in nq.items():
        t = at.get(d)
        keep = np.ones(len(a["mm"]), bool) if t is None else (a["mm"] < t) | (a["mm"] >= t + k)
        out[d] = {q: (v[keep] if isinstance(v, np.ndarray) else v) for q, v in a.items()}
    return out


def futures(nq: dict, idx: pd.DatetimeIndex, wins: dict) -> dict:
    import fut_bandbreak_batch202 as B202
    import fut_first30v_batch84 as B84
    import fut_search_batch48 as F
    import fut_yday_band_batch206 as B206
    lv, real = B202.levels(nq), B202.levels
    rules = {n: (lambda x, n=n: B84.book_first30(x, n), B84.MIN(B84.SPEC["books"][n]["decide"])) for n in ("fut_first15_follow", "fut_first60_follow")}
    rules["fut_bandbreak_cpr"] = (lambda x: B202.book_band(x, "fut_bandbreak_cpr"), None)
    rules["fut_yday_band_0700"] = (B206.book_0700, 7 * 60)
    out = {}
    B202.levels = lambda days: lv                               # levels come from whole sessions, never from the cut ones
    try:
        for n, (fn, t0) in rules.items():
            base = fn(nq)
            at = {t["day"]: t0 if t0 is not None else t["t_in"] for t in base}
            rec = {"trades": len(base), "delay_min": {}}
            for k in SPEC["fut_delays_min"]:
                tr = fn(drop_minutes(nq, at, k)) if k else base
                g, c = F.daily_series(tr, idx)
                rec["delay_min"][k] = {**stats(g - c), "trades": len(tr), "net_pts_a_trade": round(float(np.mean([t["pts"] - 2 for t in tr])), 2) if tr else None}
            sec = {q: [] for q in SPEC["fut_seconds"]}
            for t in base:
                a, k0 = wins.get((t["day"], "am")), (at[t["day"]] - 570) * 60
                if a is None or k0 < 0 or k0 + max(sec) >= a["n"]:
                    continue
                for q in sec:
                    sec[q].append(t["side"] * (a["c"][k0 + q] - a["o"][k0]))
            rec["worse_by_pts_after_seconds"] = {q: {"n": len(v), "mean": round(float(np.mean(v)), 2), "median": round(float(np.median(v)), 2)} if v else "not in data" for q, v in sec.items()}
            out[n] = rec
    finally:
        B202.levels = real
    return out


def half_day_book(O: pd.DataFrame, C: pd.DataFrame, tgt: pd.DataFrame, rf: pd.Series, bps: float, borrow: float, spread: float, steps: int) -> pd.Series:
    """etf_books_batch.drift_book on a grid of opens and closes: a pick made at a close trades ``steps`` half-days later."""
    from etf_books_batch import drift_book
    n, cols = len(C), list(C.columns)
    P = np.empty((2 * n, len(cols)))
    P[0::2], P[1::2] = O.to_numpy(), C.to_numpy()
    T = np.full_like(P, np.nan)
    T[1::2] = tgt.to_numpy()
    r = pd.DataFrame(P, columns=cols).pct_change(fill_method=None)
    x = drift_book(r, pd.DataFrame(T, columns=cols), pd.Series(np.repeat(rf.to_numpy() / 2, 2)), {c: bps for c in cols}, {"default": borrow / 2}, spread / 2, steps)["ret"]
    x = x.to_numpy().reshape(-1, 2)
    return pd.Series((1 + x[:, 0]) * (1 + x[:, 1]) - 1, index=C.index)


def daily(s, data: Path) -> dict:
    import auditor_batch136 as B136
    import borrow_cost_report as BCR
    import flow_batch5 as B5
    import reversal_batch210 as B210
    import sec_events_batch22 as B22
    import stock_ls_batch as S4
    import stock_ls_batch6 as S6
    import copy
    from etf_books_batch import SECTORS, drift_book, month_pos
    from etf_books_batch import SPEC as B3
    from overlay_test import tbill
    C, V, E, maps = B210.load(data)
    idx = C.index
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy, sf = E["SPY"].ffill(), pd.Timestamp(SPEC["score_from"])
    cut = lambda r: stats((r - rf)[r.index >= sf])  # noqa: E731
    out: dict = {"filing_shorts": {}, "etf_books": {}, "pool_books": {}}
    def filing() -> None:
        ev, _ = BCR.events(s, data)
        for name in BCR.SPEC["anchors"][:3]:
            e, rec = ev[name], {}
            k = idx.searchsorted(pd.DatetimeIndex(e["date"]), side="right")
            for lag in SPEC["filing_delays"]:
                ok = k + lag - 1 < len(idx) - 1
                x = pd.DataFrame({"symbol": e["symbol"].to_numpy()[ok], "date": idx[k[ok] + lag - 1] if lag else e["date"].to_numpy()[ok]})
                rec[f"{lag}_sessions_late"] = cut(B22.event_book(x, C, V, spy, rf, B136.SHORT20, B22.SPEC["bps"], B136.SPEC["borrow_pa"])[0])
            out["filing_shorts"][name] = rec

    def etf() -> None:
        Re = E[["SPY", "TLT"]].pct_change(fill_method=None)
        _, e_pos = month_pos(idx)
        held = {"tlt_month_end": pd.DataFrame({"SPY": 0.0, "TLT": (e_pos < B3["books"]["tlt_month_end"]["last_days"]).astype(float)}, index=idx),
                "rebal_flow_ls": B5.flow_weights(E[["SPY", "TLT"]], B5.SPEC["books"]["rebal_flow_ls"]).reindex(columns=["SPY", "TLT"]).fillna(0.0)}
        for name, W in held.items():
            rec = {}
            for lag in (0, 1, 2):
                w = W.shift(lag).fillna(0.0)
                cost = (w.shift(-1).fillna(0.0) - w).abs() @ np.array([0.75e-4, 2.0e-4])
                rec[f"{lag}_sessions_late"] = cut(rf + (w * Re.sub(rf, axis=0)).sum(axis=1) - cost - (-w.clip(upper=0)).sum(axis=1) * 0.005 / 252)
            out["etf_books"][name] = rec

    def pool() -> None:
        sp = copy.deepcopy(S4.SPEC)
        sp["books"] = copy.deepcopy(S6.SPEC["batch4_books"])
        tg, _ = S4.build_books(C, V, E[SECTORS], E["SPY"], sp)
        D = pd.read_pickle(data / "research" / "live_entry" / "pool_open_close.pkl")
        for name, old in S6.SPEC["books_from_batch4"].items():
            cols = tg[old].columns
            gap = (D["o"].reindex(index=idx, columns=cols) / D["c"].reindex(index=idx, columns=cols)).clip(0.5, 2.0)   # today's open over today's close, on one download
            O = C[cols] * gap.where(C[cols].notna()).fillna(1.0)
            rec = {q: cut(half_day_book(O, C[cols], tg[old], rf, sp["bps"], sp["borrow_pa"], sp["spread_pa"], k)) for q, k in SPEC["pool_steps"].items()}
            ref = drift_book(C[cols].pct_change(fill_method=None), tg[old], rf, {c: sp["bps"] for c in cols}, {"default": sp["borrow_pa"]}, sp["spread_pa"], sp["books"][old]["lag"])["ret"]
            out["pool_books"][name] = {"as_scored": cut(ref), "scored_lag_sessions": sp["books"][old]["lag"], "opens_missing_share": round(float(gap[C[cols].notna()].isna().sum().sum() / max(C[cols].notna().sum().sum(), 1)), 4), **rec}

    for part in (filing, etf, pool):                           # a part that fails says so; the others still report
        try:
            part()
        except Exception as e:  # noqa: BLE001
            out[f"{part.__name__}_error"] = f"{type(e).__name__}: {str(e)[:300]}"
    return out


# ---------------------------------------------------------------- run

def run(s, data: Path) -> dict:
    import fut_hours_batch50 as H
    import fut_scalp_batch52 as S52
    import fut_search_batch48 as F
    folder, books = data / "research" / "live_entry", data / "research" / "books"
    minutes = {x: grid(pd.read_pickle(folder / f"m1_{x}.pkl")) for x in symbols()}
    res = {"report": SPEC["report"], "fingerprint": fingerprint(), "trials": 0}
    a, z = SPEC["replay"]["from"], SPEC["replay"]["to"]
    days = [str(d.date()) for d in sorted(set(minutes["SPY"].index.normalize())) if a <= str(d.date()) <= z]
    near = {x: grid(pd.read_pickle(folder / f"m1raw_{x}.pkl")) for x in symbols()}
    from abg.research_bot import noise_live as NL
    engine, _ = day_books(near, [0])
    live = log_rows(data / "research" / "live_signals" / "signals.jsonl")
    res["replay"] = {"days": len(days), "minutes_stepped_per_book": 396 * len(days)}
    for wb, name in WATCH.items():
        need = NL.BOOKS[wb].get("exec", NL.SPEC["exec"])
        sub = {x: near[x] for x in [*need, *need.values()]}
        rec, t0 = {}, time.time()
        for k in SPEC["replay"]["fill_delay_min"]:
            r, rows = replay(sub, days, wb, k)
            rec[f"fill_{k}_min_late"] = {**stats(r), "total_pct": round(float((1 + r).prod() - 1) * 100, 2), "trades": sum(x["event"] == "closed" for x in rows)}
            if k == 0:
                rec["against_live_log"] = against_live(live, rows, name)
                e = engine[(name, 0)].reindex(r.index).fillna(0.0)
                rec["against_back_test_engine"] = {"engine_total_pct": round(float((1 + e).prod() - 1) * 100, 2), "daily_corr": round(float(e.corr(r)), 4), "worst_day_gap_pct": round(float((e - r).abs().max()) * 100, 3),
                                                   "worst_day": str((e - r).abs().idxmax().date()), "days_apart_over_1bp": int(((e - r).abs() > 1e-4).sum())}
                f = data / "research" / "paper" / f"{name}.csv"
                if f.exists():
                    p = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
                    x = pd.concat([p, r], axis=1, join="inner").dropna()
                    x.columns = ["nightly", "replay"]
                    rec["against_nightly_paper"] = {"days": len(x), "nightly_total_pct": round(float((1 + x["nightly"]).prod() - 1) * 100, 2), "replay_total_pct": round(float((1 + x["replay"]).prod() - 1) * 100, 2),
                                                    "by_day_pct": {str(d.date()): [round(float(v) * 100, 2) for v in q] for d, q in zip(x.index, x.to_numpy())}}
                if wb == "both":
                    n = pd.Series([x["day"] for x in rows if x["event"] == "open" and x["day"] >= "2026-12-01"]).value_counts()
                    rec["sample_day"] = [x for x in rows if len(n) and x["day"] == n.index[0]]
        rec["seconds"] = round(time.time() - t0, 1)
        res["replay"][name] = rec
        print("REPLAY " + json.dumps({name: rec}), flush=True)
    ser, trips = day_books({x: g[g.index <= pd.Timestamp(SPEC["day_end"] + " 23:59")] for x, g in minutes.items()}, SPEC["day_delays_min"])
    sf = pd.Timestamp(SPEC["score_from"])
    res["day"] = {b: {"round_trips": trips[b], "delay_min": {k: stats(ser[(b, k)][ser[(b, k)].index >= sf]) for k in SPEC["day_delays_min"]}} for b in DAY_BOOKS}
    print("DAY " + json.dumps(res["day"]), flush=True)
    del minutes, near
    root = F.fut_root()
    nq = {k: v for k, v in H.day_arrays(F.load_fut(root, "NQ", F.SPEC["since"], "2026-04-01")).items() if pd.Timestamp("2020-01-02") <= k < pd.Timestamp("2026-04-01")}
    one = S52.load_windows(S52.root_1s()) if S52.root_1s().exists() else {}
    res["futures"] = futures(nq, pd.DatetimeIndex(sorted(nq)), one)
    print("FUTURES " + json.dumps(res["futures"]), flush=True)
    res["daily"] = daily(s, data)
    print("DAILY " + json.dumps(res["daily"]), flush=True)
    (books / "live_entry_report.json").write_text(json.dumps(res, indent=1, default=str))
    sh = lambda d: {k: v.get("sharpe") for k, v in d.items() if isinstance(v, dict) and "sharpe" in v}  # noqa: E731
    print("SUMMARY " + json.dumps({                             # the runner publishes the log's tail: the short version goes last
        "replay": {b: {k: v for k, v in r.items() if k != "sample_day"} for b, r in res["replay"].items() if isinstance(r, dict)},
        "sample_day": [{k: x.get(k) for k in ("event", "signal_on", "side", "check", "time", "exit_time", "entry", "exit", "leg_pnl", "why") if x.get(k) is not None}
                       for x in res["replay"][WATCH["both"]].get("sample_day", [])][:14],
        "day": {b: sh(v["delay_min"]) for b, v in res["day"].items()},
        "futures": {b: {"sharpe": sh(v["delay_min"]), "pts": {k: x["net_pts_a_trade"] for k, x in v["delay_min"].items()}} for b, v in res["futures"].items()},
        "daily": {g: {b: {**sh(v), **{k: x for k, x in v.items() if not isinstance(x, dict)}} for b, v in d.items()} if isinstance(d, dict) else d for g, d in res["daily"].items()}}), flush=True)
    return res


def selftest() -> None:
    from etf_books_batch import drift_book
    rng = np.random.default_rng(3)
    ds = pd.bdate_range("2026-01-05", periods=26)
    mi, half = {}, ds[-6]                                        # one half day: the live code must still agree on the days after it
    ix = pd.DatetimeIndex(np.concatenate([pd.date_range(d + pd.Timedelta(minutes=570), periods=210 if d == half else 390, freq="min") for d in ds]))
    for sg, ex in list(SPEC["signals"].items())[:2]:
        r = rng.normal(0, 4e-4, len(ix)) + np.repeat(rng.normal(0, 3e-5, len(ds)), [210 if d == half else 390 for d in ds])
        for sym, lev, base in ((sg, 1, 400.0), (ex, 3, 80.0)):
            c = base * np.exp(np.cumsum(lev * r))
            o = np.r_[base, c[:-1]]
            mi[sym] = grid(pd.DataFrame({"o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": 1000.0}, index=ix))
    global DAY_BOOKS
    keep, DAY_BOOKS = DAY_BOOKS, {k: v for k, v in DAY_BOOKS.items() if k != "noise_day4_both"}
    try:
        eng, trips = day_books(mi, [0, 1, 5])
    finally:
        DAY_BOOKS = keep
    days = [str(d.date()) for d in ds[-8:]]
    r, rows = replay(mi, days, "both", 0)
    full = r.index != half                                       # the tested engine sits out a half day; the live code trades it
    e = eng[("noise_lev_both_short3x", 0)].reindex(r.index)
    assert sum(x["event"] == "open" for x in rows) == sum(x["event"] == "closed" for x in rows) > 3 and (e - r)[full].abs().max() < 1e-5, (e - r)   # the live code makes the back-test's decisions
    assert not [x for x in rows if x["day"] == str(half.date()) and x.get("check", "") > "13:00"]      # nothing opens after a 13:00 close
    r1, _ = replay(mi, days, "both", 1)
    e1 = eng[("noise_lev_both_short3x", 1)].reindex(r1.index)
    assert (e1 - r1)[full].abs().max() < 1e-5 and (r1 - r).abs().max() > 1e-6
    feed = TapeFeed(mi, 0)                                       # no bar that has not finished is visible
    feed.now = dt.datetime.fromisoformat(f"{days[0]}T10:00:05")
    b = feed.bars5(["SPY"], days[0], days[0])[0]["SPY"]
    assert b[-1][0].endswith("09:55") and len(b) == 6
    a = against_live(rows, rows, "noise_lev_both_short3x")
    assert a["in_both"] == a["live_entries"] and not a["only_live"] and a["live_entry_worse_by_bps"]["median"] == 0
    # pool grid: one session later on the half-day grid equals the tested engine at lag 1
    ix, cols = pd.bdate_range("2024-01-01", periods=60), list("abcd")
    C = pd.DataFrame(50 * np.exp(np.cumsum(rng.normal(0, 0.01, (60, 4)), 0)), index=ix, columns=cols)
    O = C.shift(1).fillna(50.0) * (1 + rng.normal(0, 0.003, C.shape))
    T = pd.DataFrame(np.nan, index=ix, columns=cols)
    T.iloc[4::5] = [0.5, -0.5, 0.5, -0.5]
    T.iloc[9::10] = [-0.5, 0.5, -0.5, 0.5]
    rf = pd.Series(0.0001, index=ix)
    x, y = half_day_book(O, C, T, rf, 5.0, 0.005, 0.015, 2), drift_book(C.pct_change(fill_method=None), T, rf, {}, {"default": 0.005}, 0.015, 1)["ret"]
    assert (x - y).dropna().abs().max() < 2e-4 and x.corr(y) > 0.9999, (x - y).abs().max()
    # dropped minutes: the rule enters at the later minute's open
    nq = {pd.Timestamp("2026-01-05"): {"mm": np.arange(570, 960), "o": np.arange(390) + 20000.0, "h": np.arange(390) + 20001.0, "l": np.arange(390) + 19999.0, "c": np.arange(390) + 20000.5, "v": np.ones(390), "sym": "x"}}
    import fut_first30v_batch84 as B84
    t0, t3 = (B84.book_first30(drop_minutes(nq, {pd.Timestamp("2026-01-05"): 630}, k), "fut_first60_follow")[0] for k in (0, 3))
    assert t3["entry"] - t0["entry"] == 3 and t3["exit"] == t0["exit"]
    print("selftest ok")


def main(argv=None) -> None:
    cmd = (list(sys.argv[1:] if argv is None else argv) or [""])[0]
    if cmd == "selftest":
        return selftest()
    if cmd == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    if cmd == "preflight":                                       # up to 960 minute bars a day with extended hours, 10,000 a page
        print(json.dumps({"calls": 8 * 190 + 800, "per_minute": 100}))
        return
    if cmd not in ("fetch", "run"):
        sys.exit("usage: python scripts/live_entry_report.py fingerprint | preflight | fetch | run | selftest")
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Live entry report fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    if cmd == "fetch":
        print(json.dumps({"fetch": fetch(s, data)}))
        return
    RG.require_clean()
    run(s, data)


if __name__ == "__main__":
    main()
