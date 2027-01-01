"""A rule exit on a name that had no bar that day (halted, or its data is late) carries no price. Marking it must not stop the
daily pass, and the pitch must close at the next real open, as tested."""
from __future__ import annotations

import pandas as pd
import pytest

from test_stocks import _desk


def test_a_rule_exit_with_no_price_waits_for_the_next_bar(tmp_path):
    d = _desk(tmp_path, n_stocks=2, days=300)
    idx = d.store.frame("T00").index
    signal, exit_day = str(idx[-3].date()), str((idx[-1] + pd.offsets.BDay(1)).date())
    d.book.add({"id": "p1", "as_of": signal, "symbol": "T00", "book": "xs_momentum", "action": "BUY", "rating": "BUY", "price": 40.0})
    d.mark_pitches()
    d.book.exit_signal("T00", "xs_momentum", exit_day, None, "left_top_n")      # no bar on the exit day: no price

    row = next(r for r in d.mark_pitches() if r["id"] == "p1")                  # used to raise TypeError and end the pass
    assert row["status"] == "active" and row.get("close_price") is None

    nxt = pd.Timestamp(exit_day) + pd.offsets.BDay(1)
    d.store.upsert("T00", pd.DataFrame({"open": 51.0, "high": 52.0, "low": 50.0, "close": 51.5, "volume": 1e6}, index=[nxt]))
    row = next(r for r in d.mark_pitches() if r["id"] == "p1")
    assert row["status"] == "closed" and row["close_reason"] == "rule exit"
    assert row["close_price"] == pytest.approx(51.0) and row["closed_at"] == str(nxt.date())
    d.store.close()
