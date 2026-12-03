"""The paper tracker's fills. Two prices for every signal:

* ideal: entered at the price the signal named, at the moment it was sent; stops and targets fill exactly at
  their level.
* realistic: entered at the open of the bar `latency_bars` after the signal, paying the cost model on both
  sides; a bar that opens beyond the stop or target fills at that open (a gap), not at the level.

Both exit by the signal's own rules: stop, target, a time limit in bars, and, for day strategies, the last bar
of the session. A bar that touches both stop and target counts as the stop (the cautious reading).
Pure functions over a bar frame (DatetimeIndex; open, high, low, close[, volume]).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from .costs import CostModel

SESSION_LAST = pd.Timestamp("15:55").time()          # a bar at or after this is the session's last


@dataclass
class Signal:
    ts: pd.Timestamp                 # the bar the signal fired on (its close)
    symbol: str
    side: str                        # "long" | "short"
    price: float                     # the price the signal said
    stop: float | None = None
    target: float | None = None
    max_bars: int | None = None      # time limit, in bars after entry
    session_exit: bool = False       # day strategies: out by the session's last bar
    reason: str = ""
    adv_usd: float | None = None
    meta: dict = field(default_factory=dict)
    limit: float | None = None       # a limit entry: buy only if the price trades through this level
    limit_bars: int = 6              # how many bars the limit order lives before it is cancelled

    def as_row(self) -> dict:
        d = asdict(self)
        d["ts"] = pd.Timestamp(self.ts).isoformat()
        return d


def _walk(o, h, lo, c, start, end, entry, stop, target, sgn, gap_aware):
    """First exit from bar index `start` to `end` inclusive. Returns (index, price, reason)."""
    for i in range(start, end + 1):
        if stop is not None:
            hit = lo[i] <= stop if sgn > 0 else h[i] >= stop
            if hit:
                gapped = (o[i] <= stop) if sgn > 0 else (o[i] >= stop)
                return i, (o[i] if gap_aware and gapped else stop), "stop"
        if target is not None:
            hit = h[i] >= target if sgn > 0 else lo[i] <= target
            if hit:
                gapped = (o[i] >= target) if sgn > 0 else (o[i] <= target)
                return i, (o[i] if gap_aware and gapped else target), "target"
    return end, c[end], "time"


def fill(sig: Signal, bars: pd.DataFrame, cost: CostModel | None = None) -> dict:
    """Ideal and realistic fills for one signal. Open trades (no exit yet) come back with status 'open'."""
    cost = cost or CostModel()
    out = {"symbol": sig.symbol, "ts": pd.Timestamp(sig.ts).isoformat(), "side": sig.side, "status": "no fill"}
    if bars is None or bars.empty:
        return out
    idx = bars.index
    i0 = int(idx.searchsorted(pd.Timestamp(sig.ts), side="right")) - 1      # the signal's bar (or the last before it)
    if i0 < 0:
        return {**out, "status": "missed", "why": "the signal is older than the bars"}
    o, h, lo, c = (bars[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
    n, sgn = len(bars), (1 if sig.side == "long" else -1)
    last = n - 1
    if sig.session_exit:                                   # the session's last bar
        day = idx[max(i0, 0)].normalize()
        last = int(idx.searchsorted(day + pd.Timedelta(days=1), side="left")) - 1
    ie = i0 + max(int(cost.latency_bars), 1)                 # realistic entry bar
    if ie > last:
        return {**out, "status": "missed", "why": "no bar to enter on before the session or data ended"}
    lim = sig.limit
    risk = abs((lim if lim is not None else sig.price) - sig.stop) if sig.stop is not None else None
    bps = cost.side_bps(sig.adv_usd) / 1e4
    # a resting limit order pays no spread and no impact on the way in, only the fee allowance
    in_bps = cost.commission_bps / 1e4 if lim is not None else bps

    def leg(start, entry, gap_aware, charge):
        limit_end = None if sig.max_bars is None else start + int(sig.max_bars) - 1
        end = last if limit_end is None else min(last, limit_end)
        j, px, why = _walk(o, h, lo, c, start, end, entry, sig.stop, sig.target, sgn, gap_aware)
        closed = why != "time"
        if not closed and limit_end is not None and end == limit_end:
            closed = True                                  # the time limit was reached
        if not closed and sig.session_exit and (last < n - 1 or idx[last].time() >= SESSION_LAST):
            why, closed = "session end", True
        e_px = entry * (1 + sgn * in_bps) if charge else entry
        x_px = px * (1 - sgn * bps) if charge else px
        ret = sgn * (x_px / e_px - 1)
        r = sgn * (x_px - e_px) / risk if risk else None
        return {"entry_ts": idx[start].isoformat(), "entry": round(e_px, 4), "exit_ts": idx[j].isoformat(),
                "exit": round(x_px, 4), "exit_reason": why if closed else "open", "ret": round(ret, 6),
                "r": None if r is None else round(r, 4), "bars": j - start + 1, "closed": bool(closed)}

    if lim is not None:
        # ideal: filled at the limit when a bar touches it; realistic: only when a bar trades through it (strictly),
        # at the better of the open and the limit. Unfilled orders are missed trades, never assumed.
        def first(start, strict):
            for j in range(start, min(last, start + int(sig.limit_bars) - 1) + 1):
                through = (lo[j] < lim if strict else lo[j] <= lim) if sgn > 0 else (h[j] > lim if strict else h[j] >= lim)
                if through:
                    return j
            return None
        ji, jr = (first(i0 + 1, False) if i0 + 1 <= last else None), first(ie, True)
        ideal = leg(ji, lim, False, False) if ji is not None else None
        if jr is None:                 # the ideal record keeps its touch fill; the realistic record has no trade
            return {**out, "status": "closed" if ideal and ideal["closed"] else "no fill", "ideal": ideal, "realistic": None,
                    "risk": risk, "entry": "limit", "why": "the limit was not traded through before the order expired"}
        rpx = min(o[jr], lim) if sgn > 0 else max(o[jr], lim)
        real = leg(jr, rpx, True, True)
        status = "closed" if real["closed"] and (ideal is None or ideal["closed"]) else "open"
        return {**out, "status": status, "ideal": ideal, "realistic": real, "risk": risk, "entry": "limit",
                "cost_bps_per_side": round(bps * 1e4, 2), "entry_cost_bps": round(in_bps * 1e4, 2),
                "latency_bars": cost.latency_bars}
    ideal = leg(i0 + 1, sig.price, False, False) if i0 + 1 <= last else None
    if ideal:
        ideal["entry_ts"] = idx[i0].isoformat()
    real = leg(ie, o[ie], True, True)
    status = "closed" if real["closed"] and (ideal is None or ideal["closed"]) else "open"
    return {**out, "status": status, "ideal": ideal, "realistic": real, "risk": risk,
            "cost_bps_per_side": round(bps * 1e4, 2), "latency_bars": cost.latency_bars}


def fill_all(signals: list[Signal], bars_by_symbol: dict[str, pd.DataFrame], cost: CostModel | None = None) -> list[dict]:
    return [fill(s, bars_by_symbol.get(s.symbol), cost) for s in signals]


def trades_frame(fills: list[dict], which: str = "realistic") -> pd.DataFrame:
    """Closed trades as rows: ts, symbol, r, ret, bars, exit_reason (from the ideal or realistic leg)."""
    rows = []
    for f in fills:
        leg = f.get(which)
        if f.get("status") != "closed" or not leg:
            continue
        rows.append({"ts": pd.Timestamp(f["ts"]), "symbol": f["symbol"], "r": leg["r"], "ret": leg["ret"],
                     "bars": leg["bars"], "exit_reason": leg["exit_reason"], "exit_ts": pd.Timestamp(leg["exit_ts"])})
    df = pd.DataFrame(rows, columns=["ts", "symbol", "r", "ret", "bars", "exit_reason", "exit_ts"])
    return df.sort_values("ts").reset_index(drop=True) if len(df) else df


def gap_through_stops(fills: list[dict]) -> dict:
    """Realistic stop exits that filled beyond the stop (overnight or bar-to-bar gaps), and what that cost in R."""
    n, extra = 0, []
    for f in fills:
        real, ideal = f.get("realistic") or {}, f.get("ideal") or {}
        if real.get("exit_reason") == "stop" and real.get("r") is not None and ideal.get("r") is not None:
            if real["r"] < ideal["r"] - 0.05:
                n += 1
                extra.append(ideal["r"] - real["r"])
    return {"gapped_stops": n, "avg_extra_loss_r": round(float(np.mean(extra)), 3) if extra else None}
