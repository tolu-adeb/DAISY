"""Before the daily pass, a benchmark that is a session behind the store is fetched again, so the pass
does not run a day late (the panel's calendar is the benchmark's sessions)."""
import asyncio
from types import SimpleNamespace

from abg.stocks.desk import StockDesk


class _Store:
    def __init__(self, days):
        self.days = dict(days)

    def stats(self):
        return {"last_day": max(self.days.values())}

    def coverage(self, symbols=None):
        return {k: SimpleNamespace(last_day=v) for k, v in self.days.items() if symbols is None or k in symbols}


class _Sweeper:
    def __init__(self, store, fixes):
        self.store, self.fixes, self.calls = store, fixes, []

    def u_alias(self, s):
        return s.lstrip("^")

    async def refresh(self, sym, period):
        self.calls.append(sym)
        if sym in self.fixes:
            self.store.days[self.u_alias(sym)] = self.fixes[sym]
        return 1


def _desk(days, fixes):
    d = StockDesk.__new__(StockDesk)
    d.cfg = {"benchmark": "SPY"}
    d.store = _Store(days)
    d.sweeper = _Sweeper(d.store, fixes)
    d.u = SimpleNamespace(etfs=["SPY", "XLK"], gauges=["^VIX"])
    d.errors = []
    return d


def test_stale_benchmark_is_refetched():
    d = _desk({"SPY": "2026-12-01", "XLK": "2026-12-02", "VIX": "2026-12-02", "AAPL": "2026-12-02"},
              {"SPY": "2026-12-02"})
    out = asyncio.run(d.fresh_calendar())
    assert d.sweeper.calls == ["SPY"]
    assert out["benchmark_day"] == "2026-12-02" and not out["behind"]
    assert out["refetched"] == ["SPY"] and not d.errors


def test_gap_that_remains_is_reported():
    d = _desk({"SPY": "2026-12-01", "XLK": "2026-12-02", "VIX": "2026-12-01", "AAPL": "2026-12-02"}, {})
    out = asyncio.run(d.fresh_calendar())
    assert set(d.sweeper.calls) == {"SPY", "^VIX"}
    assert out["behind"] and d.errors and "2026-12-01" in d.errors[0]["error"]


def test_fresh_store_fetches_nothing():
    d = _desk({"SPY": "2026-12-02", "XLK": "2026-12-02", "VIX": "2026-12-02"}, {})
    out = asyncio.run(d.fresh_calendar())
    assert d.sweeper.calls == [] and not out["behind"]
