"""Day family: opening-range breakout (long side first; shorts stay untested until the long side passes).

Hypothesis. The first minutes of the session gather the overnight news into a range. A close above that range
says buyers won the opening auction; if late buyers and stops above the range keep coming, the move
continues into the day. Who is on the other side: early sellers fading the open and short-sellers whose stops
sit above the range.

Rule. Opening range = the high and low of the first `or_bars` bars. The first bar to close above the range high
before `cutoff` fires a long at that close. Stop: the range low (or its middle, if `stop` is "mid"). Target:
`target_r` times the risk, or none. Out at the session's last bar either way. One signal per name per day.
Data: intraday bars (Polygon minute history for the back-test; real-time only once Alpaca keys are in).
"""
from __future__ import annotations

import pandas as pd

from ..paper import Signal
from ..tester import Family

CUTOFF = pd.Timestamp("11:30").time()


def run(bars: dict, p: dict) -> list[Signal]:
    or_bars, target_r = int(p.get("or_bars", 6)), p.get("target_r", 2.0)
    stop_at, cutoff = p.get("stop", "low"), p.get("cutoff", CUTOFF)
    out: list[Signal] = []
    for sym, b in bars.items():
        if b is None or len(b) < or_bars + 2:
            continue
        adv = None
        if "volume" in b:
            dv = (b["close"] * b["volume"]).groupby(b.index.normalize()).sum()
            adv_s = dv.rolling(20, min_periods=5).mean().shift(1)      # ADV known before the day starts
        for day, g in b.groupby(b.index.normalize()):
            if len(g) <= or_bars:
                continue
            hi, lo = float(g["high"].iloc[:or_bars].max()), float(g["low"].iloc[:or_bars].min())
            rest = g.iloc[or_bars:]
            hit = rest[(rest["close"] > hi) & (rest.index.time <= cutoff)]
            if hit.empty:
                continue
            ts, px = hit.index[0], float(hit["close"].iloc[0])
            stop = lo if stop_at == "low" else (hi + lo) / 2
            if px <= stop:
                continue
            tgt = None if target_r in (None, 0) else px + float(target_r) * (px - stop)
            if "volume" in b:
                a = adv_s.get(day)
                adv = None if a is None or a != a else float(a)
            out.append(Signal(ts, sym, "long", px, stop, tgt, None, True,
                              f"closed above the {or_bars}-bar opening range high {hi:.2f}", adv,
                              {"or_high": hi, "or_low": lo}))
    return out


ORB = Family(
    name="Opening-range breakout (long)", style="day",
    hypothesis=__doc__.split("Hypothesis. ")[1].split(" Who is on the other side")[0].replace("\n", " "),
    rule_words="Long when a bar closes above the opening range's high before 11:30; stop at the range low; "
               "target a multiple of the risk or none; out by the session's last bar.",
    run=run,
    grid=[{"or_bars": ob, "target_r": tr} for ob in (3, 6) for tr in (1.5, 2.0, None)],
    data_used="intraday bars (5-minute in the scaffold); ADV from the prior 20 sessions",
    other_side="early sellers fading the open, and short-sellers whose stops sit above the range",
)
