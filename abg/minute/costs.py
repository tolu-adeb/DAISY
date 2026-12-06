"""Measured trading costs from the minute store's quote bars: half the bid/ask spread, per side.

    costs = SpreadCosts("data/minute")
    bps, source = costs.half_spread_bps("AAPL", date(2024, 1, 3))     # e.g. (0.6, "measured")

For each ticker-day it uses, in order:
  1. "measured"       - that day's quote bars: the mean time-weighted spread (spread_bps_twa) over the
                        first ``open_minutes`` regular-hours minutes (at="open", the default, because the
                        tradebook fills at the open), the last ``open_minutes`` (at="close") or the whole
                        regular session (at="day"), halved;
  2. "ticker_median"  - the ticker's median regular-hours spread from quotes_qa.csv, halved, for days
                        that were not sampled;
  3. "flat"           - ``fallback_bps`` (the config's flat slippage) when the ticker has no quotes at all.
``extra_bps`` (market impact, default 0) is added to every side. ``usage`` counts which source each
lookup used, so a backtest can report how much of its cost was measured.

Quote prices are unadjusted, but a spread in basis points does not change with a split, so no
adjustment is needed here.
"""
from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path

import pandas as pd

from .quotes import quotes_path, read_quotes


class SpreadCosts:
    def __init__(self, root: str | Path, at: str = "open", open_minutes: int = 5,
                 fallback_bps: float = 5.0, extra_bps: float = 0.0):
        if at not in ("open", "close", "day"):
            raise ValueError(f"at must be open, close or day (got {at!r})")
        self.root = Path(root)
        self.at, self.n = at, max(1, int(open_minutes))
        self.fallback_bps, self.extra_bps = float(fallback_bps), float(extra_bps)
        self.usage: Counter = Counter()
        self._days: dict[str, dict[date, float]] = {}
        self._median: dict[str, float] | None = None

    # ------------------------------------------------------------------ lookups
    def half_spread_bps(self, ticker: str, day) -> tuple[float, str]:
        t = str(ticker).upper().replace(".", "-")
        d = pd.Timestamp(day).date()
        v = self._per_day(t).get(d)
        if v is not None:
            src = "measured"
        else:
            v = self._medians().get(t)
            src = "ticker_median" if v is not None else "flat"
        self.usage[src] += 1
        half = self.fallback_bps if src == "flat" else v / 2
        return half + self.extra_bps, src

    def frac(self, ticker: str, day) -> float:
        """Cost per side as a fraction of price (what the tradebook multiplies prices by)."""
        return self.half_spread_bps(ticker, day)[0] / 1e4

    def share_measured(self) -> float:
        n = sum(self.usage.values())
        return self.usage["measured"] / n if n else 0.0

    # ------------------------------------------------------------------ loading
    def _per_day(self, t: str) -> dict[date, float]:
        if t in self._days:
            return self._days[t]
        out: dict[date, float] = {}
        if quotes_path(self.root, t).exists():
            q = read_quotes(self.root, t, rth_only=True)
            q = q[q["spread_bps_twa"].notna()]
            if len(q):
                g = q["spread_bps_twa"].groupby(q.index.date)
                agg = g.apply(lambda s: s.iloc[: self.n].mean()) if self.at == "open" else \
                    g.apply(lambda s: s.iloc[-self.n:].mean()) if self.at == "close" else g.mean()
                out = {d: float(v) for d, v in agg.items() if pd.notna(v)}
        self._days[t] = out
        return out

    def _medians(self) -> dict[str, float]:
        if self._median is None:
            p = self.root / "quotes_qa.csv"
            self._median = {}
            if p.exists():
                qa = pd.read_csv(p)
                if "rth_spread_bps_median" in qa:
                    qa = qa[qa["rth_spread_bps_median"].notna()]
                    self._median = dict(zip(qa["ticker"].astype(str), qa["rth_spread_bps_median"].astype(float)))
        return self._median


def from_config(costs: dict) -> SpreadCosts | None:
    """``costs.spread_model`` block of a tradebook config -> SpreadCosts, or None when it is off.

        costs:
          slippage_bps: 5.0          # still used for tickers with no quotes at all
          spread_model:
            enabled: true
            dir: data/minute         # or set ABG_MINUTE_DIR
            at: open                 # open | close | day
            open_minutes: 5
            extra_bps: 0.0           # market impact on top of half the spread
    """
    sm = (costs or {}).get("spread_model") or {}
    if not sm.get("enabled"):
        return None
    import os
    root = sm.get("dir") or os.environ.get("ABG_MINUTE_DIR")
    if not root:
        raise ValueError("costs.spread_model is on but no dir is set (spread_model.dir or ABG_MINUTE_DIR)")
    return SpreadCosts(root, at=sm.get("at", "open"), open_minutes=sm.get("open_minutes", 5),
                       fallback_bps=float(costs.get("slippage_bps", 5.0)), extra_bps=float(sm.get("extra_bps", 0.0)))
