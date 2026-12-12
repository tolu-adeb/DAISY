"""Market context for the Day desk's live posts: Bollinger Bands, squeeze state and nearby price levels.

DISPLAY ONLY ("context, not a signal"): nothing here is read by any rule, sizes anything or places an order. Using any
of it as a trade filter is a rule change and needs its own registered test (docs/29). On 5-minute regular-hours bars
{hh:mm: (o, h, l, c, v)} up to a check:
  Bollinger Bands   20-bar mean of closes +/- 2 standard deviations (population).
  squeeze           the bands sit inside the Keltner channel (20-bar mean +/- 1.5 x the 20-bar mean true range): a quiet
                    market. "released" = it was on within the last 6 bars and is off now. It says nothing about direction.
  levels            yesterday's high, low and close, today's opening range (09:30-10:00 high and low), VWAP and the
                    nearest round number (a multiple of 5 above 100, of 1 below); the nearest one above and below is named.
Needs 20 bars; before that the line says so. Research, not advice.
"""
from __future__ import annotations

from statistics import fmean, pstdev

N, BB_K, KC_K, RELEASE_BARS = 20, 2.0, 1.5, 6
LABEL = "context, not a signal"


def _squeeze(rows: list[tuple]) -> tuple[bool, float, float, float] | None:
    """(squeeze on, lower band, mid, upper band) from the last N bars of ``rows`` (needs N + 1 for the true range)."""
    if len(rows) < N + 1:
        return None
    w = rows[-N:]
    closes = [r[3] for r in w]
    mid, sd = fmean(closes), pstdev(closes)
    prev = [r[3] for r in rows[-N - 1:-1]]
    atr = fmean(max(r[1] - r[2], abs(r[1] - pc), abs(r[2] - pc)) for r, pc in zip(w, prev))
    return BB_K * sd < KC_K * atr, mid - BB_K * sd, mid, mid + BB_K * sd


def levels(bars: dict[str, tuple], key: str, prev: dict | None, vwap: float | None) -> dict[str, float]:
    out = {}
    for name, k in (("yesterday's high", "prev_high"), ("yesterday's low", "prev_low"), ("yesterday's close", "prev_close")):
        if prev and prev.get(k):
            out[name] = float(prev[k])
    orb = [bars[k] for k in bars if "09:30" <= k < "10:00" and k <= key]
    if key >= "09:55" and orb:
        out["opening-range high"], out["opening-range low"] = max(r[1] for r in orb), min(r[2] for r in orb)
    if vwap:
        out["VWAP"] = float(vwap)
    return out


def context(bars: dict[str, tuple], key: str, prev: dict | None = None, vwap: float | None = None) -> dict:
    """The context at the bar ``key``: bands, squeeze state, nearest level above and below, and one line of text."""
    rows = [bars[k] for k in sorted(bars) if k <= key]
    if not rows:
        return {"text": "not in data", "label": LABEL}
    p = rows[-1][3]
    lv = levels(bars, key, prev, vwap)
    step = 5.0 if p >= 100 else 1.0
    lv[f"round {int((p // step + 1) * step)}"], lv[f"round {int(p // step * step)}"] = (p // step + 1) * step, p // step * step
    up = min(((v, k) for k, v in lv.items() if v > p), default=None)
    dn = max(((v, k) for k, v in lv.items() if v < p), default=None)
    out = {"price": p, "above": {"name": up[1], "level": up[0], "away": up[0] / p - 1} if up else None,
           "below": {"name": dn[1], "level": dn[0], "away": dn[0] / p - 1} if dn else None, "label": LABEL}
    sq = _squeeze(rows)
    parts = []
    if sq is None:
        parts.append(f"bands need {N + 1} bars ({len(rows)} so far)")
    else:
        on, lo, mid, hi = sq
        was = [x[0] for x in (_squeeze(rows[:-i]) for i in range(1, RELEASE_BARS + 1)) if x is not None]
        state = "on (quiet market)" if on else "released in the last half hour" if any(was) else "off"
        out.update(bb_low=lo, bb_mid=mid, bb_high=hi, squeeze=state)
        where = "above the upper Bollinger Band" if p > hi else "below the lower Bollinger Band" if p < lo else "inside the Bollinger Bands"
        parts += [f"{where} ({lo:.2f} to {hi:.2f})", f"squeeze {state}"]
    if up:
        parts.append(f"next level up {up[1]} {up[0]:.2f} ({up[0] / p - 1:+.2%})")
    if dn:
        parts.append(f"next level down {dn[1]} {dn[0]:.2f} ({dn[0] / p - 1:+.2%})")
    out["text"] = " · ".join(parts)
    return out
