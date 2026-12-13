"""Market trend scanner: flags trends forming across the market during the session (display and alerts only).

Toluwani, Dec 12 2026: "a bot that during market hours looks for trends as they're forming across the market so that I
can make informed decisions live, and can we test for that". No paper book trades on these flags; a manual trade made
off them never counts on a paper book's record.

Every 5 minutes, on regular-hours 5-minute bars (index 0 = 09:30-09:35 ET, 77 = 15:55-16:00), four kinds of flag:
  breakout   a stock's first 5-minute close today past yesterday's regular-hours high (+1) or low (-1), with relative
             volume >= 2 at that bar
  volume     a stock's first bar today with relative volume >= 3 and a move of at least 1% since the open; the flag's
             direction is the move's sign
  sector     a sector ETF's move since the open minus SPY's, divided by the sd of that same-bar number over the prior 60
             sessions, first reaching |z| >= 2; direction = sign
  breadth    share of the stock list above today's VWAP moving >= 25 points within 30 minutes (6 bars), first time
             today each way; direction = sign (read on SPY)
Relative volume = cumulative volume through the bar / median cumulative volume through the same bar over the prior
20 sessions (same feed both sides, so the free IEX slice compares like with like).

The SAME functions below score the 1-minute archive in scripts/market_scan_batch199.py, so the live flags and the
tested flags are one piece of code. Until that test's result says otherwise every flag is labelled
"untested, context only". Live data: Alpaca IEX (free). Settings: ABG_MARKET_SCAN=yes (off by default).
"""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

import numpy as np

NB = 78
SPEC = {"breakout_rv": 2.0, "volume_rv": 3.0, "volume_move": 0.01, "sector_z": 2.0, "breadth_jump": 0.25, "breadth_bars": 6,
        "rv_days": 20, "sector_days": 60, "first_bar": 5, "last_bar": 63}
SECTORS = ["XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY", "SMH"]
UNTESTED = "untested, context only"


# --------------------------------------------------------------------------- shared flag logic (live and back-test)
def first_true(m: np.ndarray) -> np.ndarray:
    """True only at the first True of each row (last axis = the day's bars)."""
    return m & (np.cumsum(m, axis=-1) == 1)


def window(ev: np.ndarray) -> np.ndarray:
    """Events allowed only at bars first_bar..last_bar (10:00 to 15:00 bar closes); earlier first triggers are dropped."""
    out = np.zeros_like(ev)
    out[..., SPEC["first_bar"]:SPEC["last_bar"] + 1] = ev[..., SPEC["first_bar"]:SPEC["last_bar"] + 1]
    return out


def ffill(c: np.ndarray) -> np.ndarray:
    """Forward-fill missing closes within each day (a thin name can skip 5-minute bars)."""
    c = np.array(c, dtype=float)
    idx = np.where(np.isnan(c), 0, np.arange(c.shape[-1]))
    np.maximum.accumulate(idx, axis=-1, out=idx)
    out = np.take_along_axis(c, idx, axis=-1)
    return out


def cum_volume(v: np.ndarray) -> np.ndarray:
    return np.nancumsum(np.nan_to_num(v, nan=0.0), axis=-1)


def trailing(x: np.ndarray, n: int, fn) -> np.ndarray:
    """fn over the prior n rows (days) for each row; NaN until n rows exist. x: days x bars."""
    out = np.full(x.shape, np.nan)
    for d in range(n, x.shape[0]):
        out[d] = fn(x[d - n:d], axis=0)
    return out


def rel_volume(v: np.ndarray, med_cum: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(med_cum > 0, cum_volume(v) / med_cum, np.nan)


def breakout_events(c: np.ndarray, prev_h, prev_l, rv: np.ndarray) -> np.ndarray:
    c = ffill(c)
    ph, pl = np.asarray(prev_h, float)[..., None], np.asarray(prev_l, float)[..., None]
    up, dn = first_true(c > ph), first_true(c < pl)
    ok = rv >= SPEC["breakout_rv"]
    return window((up & ok).astype(np.int8) - (dn & ok).astype(np.int8))


def volume_events(c: np.ndarray, o, rv: np.ndarray) -> np.ndarray:
    c = ffill(c)
    mv = c / np.asarray(o, float)[..., None] - 1
    m = first_true((rv >= SPEC["volume_rv"]) & (np.abs(mv) >= SPEC["volume_move"]))
    return window((m * np.nan_to_num(np.sign(mv))).astype(np.int8))


def sector_rel(c, o, c_spy, o_spy) -> np.ndarray:
    return ffill(c) / np.asarray(o, float)[..., None] - ffill(c_spy) / np.asarray(o_spy, float)[..., None]


def sector_events(rel: np.ndarray, rel_sd: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        z = rel / rel_sd
    m = first_true(np.abs(z) >= SPEC["sector_z"])
    return window((m * np.nan_to_num(np.sign(z))).astype(np.int8))


def breadth_events(b: np.ndarray) -> np.ndarray:
    """b: share above VWAP per bar (days x bars). +1 at the first 25-point jump up in 30 min, -1 at the first drop."""
    k = SPEC["breadth_bars"]
    s = np.full(b.shape, np.nan)
    s[..., k:] = b[..., k:] - b[..., :-k]
    return window(first_true(s >= SPEC["breadth_jump"]).astype(np.int8) - first_true(s <= -SPEC["breadth_jump"]).astype(np.int8))


def above_vwap(c, v, pv) -> np.ndarray:
    """1 where the bar close is above today's running VWAP, 0 below, NaN with no volume yet."""
    cv = cum_volume(v)
    with np.errstate(divide="ignore", invalid="ignore"):
        vw = np.where(cv > 0, np.nancumsum(np.nan_to_num(pv, nan=0.0), axis=-1) / cv, np.nan)
    c = ffill(c)
    return np.where(np.isnan(vw) | np.isnan(c), np.nan, (c > vw).astype(float))


# --------------------------------------------------------------------------- live
def _ny():
    from .live_signals import NY as Z
    return Z


def bar_index(hhmm: str) -> int:
    h, m = int(hhmm[:2]), int(hhmm[3:5])
    return (h * 60 + m - 570) // 5


def matrices(rows: list[tuple], days: list[str]) -> dict:
    """Alpaca bars5 rows ('YYYY-MM-DD HH:MM', o, h, l, c, v) -> per-day 78-bar arrays (regular hours only)."""
    pos = {d: i for i, d in enumerate(days)}
    shp = (len(days), NB)
    o, h, l, c, v = (np.full(shp, np.nan) for _ in range(5))
    for t, bo, bh, bl, bc, bv in rows:
        d, k = pos.get(t[:10]), bar_index(t[11:16])
        if d is None or not 0 <= k < NB:
            continue
        o[d, k], h[d, k], l[d, k], c[d, k], v[d, k] = bo, bh, bl, bc, bv
    return {"o": o, "h": h, "l": l, "c": c, "v": v}


def day_open(m: dict) -> np.ndarray:
    """First traded open of each day."""
    o = m["o"]
    first = np.argmax(~np.isnan(o), axis=-1)
    return np.where(np.isnan(o).all(axis=-1), np.nan, np.take_along_axis(o, first[..., None], axis=-1)[..., 0])


def build_context(hist: dict, days: list[str]) -> dict:
    """From the prior sessions' bars: yesterday's high/low, median cumulative volume by bar, sector z denominators."""
    ctx = {"days": days, "stocks": {}, "sectors": {}}
    spy = matrices(hist.get("SPY", []), days)
    for sym, rows in hist.items():
        m = matrices(rows, days)
        if np.isnan(m["c"]).all():
            continue
        cv = cum_volume(m["v"])[-SPEC["rv_days"]:]
        ent = {"prev_h": float(np.nanmax(m["h"][-1])) if not np.isnan(m["h"][-1]).all() else None,
               "prev_l": float(np.nanmin(m["l"][-1])) if not np.isnan(m["l"][-1]).all() else None,
               "med_cum": np.nanmedian(cv, axis=0).round(1).tolist() if len(cv) >= SPEC["rv_days"] // 2 else None}
        if sym in SECTORS:
            rel = sector_rel(m["c"], day_open(m), spy["c"], day_open(spy))[-SPEC["sector_days"]:]
            ctx["sectors"][sym] = np.nanstd(rel, axis=0, ddof=1).round(6).tolist() if len(rel) >= 20 else None
        ctx["stocks"][sym] = ent
    return ctx


def scan(today: dict, ctx: dict, k: int) -> dict:
    """Flags and context readings at bar k (the latest complete bar) from today's bars. today: sym -> matrices (1 day)."""
    out = {"bar": k, "flags": [], "sectors": [], "breadth": []}
    spy = today.get("SPY")
    av = []
    for sym, m in today.items():
        cx = ctx["stocks"].get(sym) or {}
        c = m["c"][:, :k + 1]
        if np.isnan(c).all():
            continue
        o = day_open(m)
        if sym in SECTORS:
            sd = ctx["sectors"].get(sym)
            if spy is not None and sd:
                rel = sector_rel(c, o, spy["c"][:, :k + 1], day_open(spy))
                ev = sector_events(rel, np.array(sd)[None, :k + 1])
                z = rel[0, k] / sd[k] if sd[k] else None
                out["sectors"].append({"sym": sym, "rel_pct": round(float(rel[0, k]) * 100, 2),
                                       "z": None if z is None or np.isnan(z) else round(float(z), 2)})
                _add(out, ev, sym, "sector", c, o, None)
            continue
        if sym == "SPY" or not cx.get("med_cum"):
            continue
        rv = rel_volume(m["v"][:, :k + 1], np.array(cx["med_cum"])[None, :k + 1])
        if cx.get("prev_h") is not None:
            _add(out, breakout_events(c, [cx["prev_h"]], [cx["prev_l"]], rv), sym, "breakout", c, o, rv)
        _add(out, volume_events(c, o, rv), sym, "volume", c, o, rv)
        av.append(above_vwap(c, m["v"][:, :k + 1], (m["c"] * m["v"])[:, :k + 1])[0])
    if av:
        b = np.nanmean(np.vstack(av), axis=0)
        out["breadth"] = [None if np.isnan(x) else round(float(x), 3) for x in b]
        ev = breadth_events(b[None, :])
        for j in np.flatnonzero(ev[0]):
            out["flags"].append({"bar": int(j), "time": bar_time(j), "sym": "SPY", "kind": "breadth", "dir": int(ev[0, j]),
                                 "detail": f"{round(float(b[j]) * 100)}% above VWAP"})
    out["sectors"].sort(key=lambda r: -(r["rel_pct"]))
    out["flags"].sort(key=lambda r: (-r["bar"], r["kind"], r["sym"]))
    return out


def bar_time(k: int) -> str:
    """End time of bar k, e.g. 0 -> 09:35."""
    t = 570 + 5 * (int(k) + 1)
    return f"{t // 60:02d}:{t % 60:02d}"


def _add(out, ev, sym, kind, c, o, rv) -> None:
    for j in np.flatnonzero(ev[0]):
        cc = ffill(c)[0, j]
        out["flags"].append({"bar": int(j), "time": bar_time(j), "sym": sym, "kind": kind, "dir": int(ev[0, j]),
                             "move_pct": round(float(cc / o[0] - 1) * 100, 2) if o[0] else None,
                             "rel_vol": None if rv is None or np.isnan(rv[0, j]) else round(float(rv[0, j]), 1)})


def status(data: Path) -> str:
    """The flags' label: the batch's verdicts once it has run, else 'untested, context only'."""
    f = Path(data).expanduser() / "research" / "books" / "batch199.json"
    try:
        v = json.loads(f.read_text())["verdicts"]
        good = sorted(k for k, x in v.items() if x != "no edge after costs")
        if not good:
            return "tested 2016-25 (batch 199): no flag predicted the next hour or the rest of the day after costs; context only"
        return "tested 2016-25 (batch 199): " + "; ".join(f"{k.replace('_', ' ')} {v[k]}" for k in good) + "; the rest no edge after costs"
    except (OSError, ValueError, AttributeError, KeyError):
        return UNTESTED


class Scanner:
    """Runs from scripts/live_signals.py tick (every minute); does work only on a new complete 5-minute bar."""

    def __init__(self, data: Path, feed, symbols: list[str]):
        self.dir = Path(data).expanduser() / "research" / "market_scan"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.data, self.feed = Path(data).expanduser(), feed
        self.symbols = sorted(set(symbols) | set(SECTORS) | {"SPY"})

    def _bars(self, start: str, end: str, symbols: list[str] | None = None, pause: float = 0.0) -> tuple[dict, list]:
        """5-minute bars in 50-name requests; pause between requests keeps the history pull under the free 200 calls a minute."""
        syms, rows, errs = symbols or self.symbols, {}, []
        for i in range(0, len(syms), 50):
            if i and pause:
                time.sleep(pause)
            got, err = self.feed.bars5(syms[i:i + 50], start, end)
            if err:
                errs.append(err)
            for s_, r in got.items():
                rows.setdefault(s_, []).extend(r)
        return rows, errs

    def context(self, now: dt.datetime) -> dict:
        day = now.date().isoformat()
        f = self.dir / f"context-{day}.json"
        if f.exists():
            return json.loads(f.read_text())
        prev = (now - dt.timedelta(days=1)).date().isoformat()
        etfs = sorted(set(SECTORS) | {"SPY"})               # 60 sessions for the sector z; stocks need only 20
        rows, errs = self._bars((now - dt.timedelta(days=95)).date().isoformat(), prev, etfs)
        more, e2 = self._bars((now - dt.timedelta(days=32)).date().isoformat(), prev, [x for x in self.symbols if x not in etfs], pause=3.0)
        rows.update(more)
        errs += e2
        days = sorted({t[:10] for r in rows.values() for t, *_ in r if t[:10] < day})
        if errs and not days:
            return {"error": errs[0]}
        ctx = build_context(rows, days[-SPEC["sector_days"]:])
        ctx["errors"] = sorted(set(errs))
        if not errs:                                 # a partial pull is used now but rebuilt on the next tick
            f.write_text(json.dumps(ctx))
        return ctx

    def tick(self, now: dt.datetime) -> dict:
        now = now.astimezone(_ny())
        if now.weekday() >= 5:
            return {"scan": "weekend"}
        mins = now.hour * 60 + now.minute
        if mins < 540:
            return {"scan": "before 09:00"}
        ctx = self.context(now)                      # built in the pre-open ticks, so market-hours ticks stay quick
        if "error" in ctx:
            return {"scan": f"context error: {ctx['error']}"}
        k = (mins - 570) // 5 - 1                    # latest complete bar
        if k < 0:
            return {"scan": "context ready", "names": len(ctx["stocks"])}
        k = min(k, NB - 1)
        day = now.date().isoformat()
        out_f = self.dir / f"{day}.json"
        if out_f.exists() and json.loads(out_f.read_text()).get("bar") == k:
            return {"scan": "up to date", "bar": k}
        rows, errs = self._bars(day, day)
        today = {s_: matrices(r, [day]) for s_, r in rows.items() if r}
        res = scan(today, ctx, k)
        res.update({"day": day, "as_of": now.isoformat(timespec="seconds"), "bar_end": bar_time(k), "names": len(today),
                    "errors": sorted(set(errs)), "status": status(self.data),
                    "data": "Alpaca IEX feed (free; a slice of all trades, volume read against its own 20-day history)"})
        out_f.write_text(json.dumps(res))
        return {"scan": "ok", "bar": k, "flags": len(res["flags"]), "names": len(today)}


def latest(data: Path) -> dict | None:
    """Newest saved scan for the site (read-only)."""
    d = Path(data).expanduser() / "research" / "market_scan"
    files = sorted(p for p in d.glob("20??-??-??.json")) if d.exists() else []
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text())
    except (OSError, ValueError):
        return None
