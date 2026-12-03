"""Day family, variants of the opening-range breakout for the edge search (docs/29): limit entries, and fewer
but better setups.

Why these. The plain breakout (families/orb.py) had a thin edge before costs (+0.03R a trade) that costs turned
into a loss (-0.03R). Two ways to keep more of it, written down before any run:

  * Limit entry ("retest"). Instead of paying the spread at the next open after the breakout, rest a buy limit at
    the opening-range high for `limit_bars` bars. It fills only if the price trades back through that level, so it
    pays no spread on the way in and enters closer to the stop. The cost: some breakouts never come back (missed
    trades), and the ones that do come back are more often the failures (adverse selection). The paper tracker
    models both: a fill only when a bar trades strictly through the limit, and every unfilled order counted.
  * Fewer, better setups. Trade only the breakouts with a reason behind them: a gap of at least `gap_min` from the
    prior close (overnight news), opening-range volume at least `rvol_min` times its 20-session average (real
    participation), and SPY above its own open at the signal (the market agrees).

Who is on the other side: as for the plain breakout (early sellers fading the open, shorts with stops above the
range); with a limit entry, also the sellers who push the price back to the level we rest at.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..paper import Signal
from ..tester import Family

CUTOFF = pd.Timestamp("11:30").time()
REF: dict = {}          # bars a filter may read when the name is not among the traded ones (the search sets and clears it)


def _spy_up(bars: dict) -> pd.Series | None:
    """For every SPY bar: is SPY's close above that session's open? SPY's own bars when it is traded here, else
    the reference bars."""
    s = bars.get("SPY")
    if s is None or s.empty:
        s = REF.get("SPY")
    if s is None or s.empty:
        return None
    day = s.index.normalize()
    first_open = s["open"].groupby(day).transform("first")
    return s["close"] > first_open


def run(bars: dict, p: dict) -> list[Signal]:
    or_bars = int(p.get("or_bars", 6))
    target_r = p.get("target_r", 2.0)
    entry = p.get("entry", "market")                       # "market" | "retest"
    limit_bars = int(p.get("limit_bars", 6))
    gap_min, rvol_min, spy_agree = p.get("gap_min"), p.get("rvol_min"), bool(p.get("spy_agree"))
    spy = _spy_up(bars) if spy_agree else None
    if spy_agree and spy is None:
        return []                                          # no SPY bars: the market filter cannot be read, so no trades
    out: list[Signal] = []
    for sym, b in bars.items():
        if b is None or len(b) < or_bars + 2:
            continue
        day = b.index.normalize()
        g = b.groupby(day, sort=False)
        k = g.cumcount().to_numpy()
        in_or = k < or_bars
        hi = b["high"].where(in_or).groupby(day).transform("max").to_numpy()
        lo = b["low"].where(in_or).groupby(day).transform("min").to_numpy()
        close = b["close"].to_numpy()
        ok = (~in_or) & (close > hi) & (b.index.time <= CUTOFF)
        if gap_min is not None:
            o_first = g["open"].first()
            prev_close = g["close"].last().shift(1)
            gap = (o_first / prev_close - 1).reindex(day).to_numpy()
            ok &= np.nan_to_num(gap, nan=-1.0) >= float(gap_min)
        if rvol_min is not None and "volume" in b:
            or_vol = b["volume"].where(in_or).groupby(day).sum()
            avg = or_vol.rolling(20, min_periods=10).mean().shift(1)          # known before the session starts
            rv = (or_vol / avg).reindex(day).to_numpy()
            ok &= np.nan_to_num(rv, nan=0.0) >= float(rvol_min)
        if spy is not None:
            agree = spy.reindex(b.index).fillna(False).to_numpy(dtype=bool)
            ok &= agree
        if not ok.any():
            continue
        adv_by_day = None
        if "volume" in b:
            dv = (b["close"] * b["volume"]).groupby(day).sum()
            adv_by_day = dv.rolling(20, min_periods=5).mean().shift(1)
        first = pd.Series(np.flatnonzero(ok), index=day[ok]).groupby(level=0).first()
        for d, i in first.items():
            px, h_, l_ = float(close[i]), float(hi[i]), float(lo[i])
            stop = l_
            ref = h_ if entry == "retest" else px                     # the price the risk is measured from
            if ref <= stop:
                continue
            tgt = None if target_r in (None, 0) else ref + float(target_r) * (ref - stop)
            a = adv_by_day.get(d) if adv_by_day is not None else None
            adv = None if a is None or a != a else float(a)
            why = f"closed above the {or_bars}-bar opening range high {h_:.2f}"
            out.append(Signal(b.index[i], sym, "long", px, stop, tgt, None, True,
                              why + (f"; buy limit at {h_:.2f} for {limit_bars} bars" if entry == "retest" else ""), adv,
                              {"or_high": h_, "or_low": l_}, limit=h_ if entry == "retest" else None,
                              limit_bars=limit_bars))
    out.sort(key=lambda s: s.ts)
    return out


def variant(vid: str, name: str, fixed: dict, grid_targets=(2.0, None)) -> Family:
    words = ["Long on the first 5-minute close above the 6-bar opening range before 11:30"]
    if fixed.get("gap_min") is not None:
        words.append(f"only on days that open at least {fixed['gap_min']:.0%} above the prior close")
    if fixed.get("rvol_min") is not None:
        words.append(f"only when opening-range volume is at least {fixed['rvol_min']:g}x its 20-session average")
    if fixed.get("spy_agree"):
        words.append("only when SPY is above its own open at that bar")
    words.append("entry: a buy limit at the range high for 6 bars, filled only if traded through"
                 if fixed.get("entry") == "retest" else "entry: the next bar's open")
    words.append("stop at the range low; target 2R or none; out by the session's last bar")
    return Family(
        name=name, style="day",
        hypothesis=__doc__.split("Why these. ")[1].split("Who is on the other side")[0].replace("\n", " ").strip(),
        rule_words="; ".join(words) + ".", run=run,
        grid=[{**fixed, "or_bars": 6, "target_r": t} for t in grid_targets],
        data_used="5-minute bars (Alpaca SIP), SPY's own bars for the market filter; ADV and the volume average "
                  "from prior sessions only",
        other_side="early sellers fading the open, shorts with stops above the range; with a limit, the sellers "
                   "who push the price back to our level",
    )
