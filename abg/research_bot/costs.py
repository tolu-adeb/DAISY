"""Cost and latency assumptions. Every value is a written assumption, shown on each report.

Spread: half the quoted spread, by the name's average daily dollar volume (ADV).
Impact: the square-root rule, impact_bps = IMPACT_K * sqrt(order / ADV), so small and illiquid names cost more.
Commission: Alpaca charges none on US stocks; COMMISSION_BPS keeps a small allowance for fees.
Latency: a signal on bar t is filled no earlier than the open of bar t + latency_bars.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

HALF_SPREAD_BPS = ((1e9, 1.0), (1e8, 3.0), (2e7, 8.0), (5e6, 15.0), (0.0, 30.0))   # (ADV at least, bps)
IMPACT_K = 100.0
COMMISSION_BPS = 0.5


def half_spread_bps(adv_usd: float | None) -> float:
    a = float(adv_usd or 0.0)
    return next(b for floor, b in HALF_SPREAD_BPS if a >= floor)


def impact_bps(order_usd: float, adv_usd: float | None) -> float:
    a = float(adv_usd or 0.0)
    if a <= 0:
        return 50.0                                    # no volume in data: assume it is expensive
    return IMPACT_K * math.sqrt(max(order_usd, 0.0) / a)


@dataclass(frozen=True)
class CostModel:
    order_usd: float = 10_000.0
    latency_bars: int = 1
    commission_bps: float = COMMISSION_BPS

    def side_bps(self, adv_usd: float | None) -> float:
        """One side's cost: half spread + impact + commission, in basis points."""
        return half_spread_bps(adv_usd) + impact_bps(self.order_usd, adv_usd) + self.commission_bps

    def describe(self) -> dict:
        return {**asdict(self), "half_spread_bps_by_adv": [list(x) for x in HALF_SPREAD_BPS], "impact_k": IMPACT_K,
                "rule": "cost per side = half spread (by ADV) + impact_k*sqrt(order/ADV) + commission"}


def capacity_usd(adv_usd: float, max_impact_bps: float) -> float:
    """The largest order whose impact stays within max_impact_bps."""
    if adv_usd <= 0 or max_impact_bps <= 0:
        return 0.0
    return adv_usd * (max_impact_bps / IMPACT_K) ** 2
