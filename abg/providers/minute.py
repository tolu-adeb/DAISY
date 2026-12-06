"""Local minute store (built by scripts/fetch_ohlcv1m.py from the OHLCV-1m Finnhub dataset).

Historical only - the dump ends in early 2026 - so it is opt-in: set ABG_MINUTE_DIR and name
"minute" in ABG_PROVIDER_ORDER / ABG_HISTORY_ORDER only where you want it (backtests, research).
Serves 1m/5m/15m/30m/1h bars (regular session by default) and 1d/1wk/1mo built from them.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from ..errors import NoDataError
from ..models import Capability, PriceHistory
from .base import Provider, register_provider


@register_provider
class MinuteStoreProvider(Provider):
    name = "minute"
    label = "Local minute store (OHLCV-1m)"
    capabilities = frozenset({Capability.HISTORY})
    intraday = True
    rate_limit = (1000, 1.0)
    notes = "Reads <ABG_MINUTE_DIR>/bars/<SYMBOL>.parquet built by scripts/fetch_ohlcv1m.py. Historical only."

    def is_configured(self) -> bool:
        d = getattr(self.settings, "minute_dir", None)
        if not d or not (Path(d) / "bars").is_dir():
            return False
        try:
            import pyarrow  # noqa: F401
        except ImportError:
            return False
        return True

    def map_symbol(self, symbol: str) -> str:
        return symbol.upper().replace(".", "-")

    async def get_history(self, symbol, start, end, interval="1d"):
        from ..minute.store import bars_path, read_bars, resample
        root = Path(self.settings.minute_dir)
        sym = self.map_symbol(symbol)
        if not bars_path(root, sym).exists():
            raise NoDataError(f"{sym} not in the minute store", provider=self.name)
        rth = bool(getattr(self.settings, "minute_rth_only", True))
        try:
            bars = await asyncio.to_thread(read_bars, root, sym, start, end, rth)
            df = resample(bars, interval)
        except ValueError as e:
            raise NoDataError(str(e), provider=self.name) from e
        if df.empty:
            raise NoDataError("no rows in range", provider=self.name)
        return PriceHistory.from_frame(symbol, df, self.name, interval,
                                       meta={"store": str(root), "rth_only": rth, "adjusted": "splits only"})
