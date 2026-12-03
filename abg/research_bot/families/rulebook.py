"""Swing: an existing DAISY rule book brought into the trackers (not a new strategy).

The desk's pitch table already holds every signal a book fired: the signal close (`price`), its plan (stop,
targets, max hold) and its rule exit. This adapter turns those pitches into tracker signals, so the paper
tracker and the side-by-side pages treat 12-1 momentum the same way as any new family. The book's own
back-test lives in docs/25 and docs/26; nothing here changes the rule.
"""
from __future__ import annotations

import json

import pandas as pd

from ..paper import Signal

NO_STOP_HOLD = 21           # books without a stop or a max hold are timed out here, as the pitch book does


def rulebook_signals(pitch_rows: list[dict], book: str) -> list[Signal]:
    out = []
    for row in pitch_rows:
        d = row.get("data")
        d = json.loads(d) if isinstance(d, str) else (d or row)
        if (row.get("book") or d.get("book")) != book or d.get("price") is None:
            continue
        plan = d.get("plan") or {}
        stop, t2, t1 = plan.get("stop"), plan.get("t2"), plan.get("t1")
        hold = int(plan.get("max_hold") or 0) or (None if stop else NO_STOP_HOLD)
        out.append(Signal(pd.Timestamp(row.get("as_of") or d["as_of"]), row.get("symbol") or d["symbol"], "long",
                          float(d["price"]), None if stop is None else float(stop),
                          None if (t2 or t1) is None else float(t2 or t1), hold, False,
                          f"{book} rule fired on the close", None, {"pitch_id": row.get("id") or d.get("id")}))
    return out
