"""NYSE trading days, 1992 onward, from rules plus the one-off closures.

Used by the minute store to drop bars stamped on days the market was shut and to count the days a
ticker *should* have bars, so a gap in the data can be told apart from a holiday.

Rules (NYSE):
- New Year's Day, Independence Day, Christmas: Saturday -> the Friday before is closed, Sunday -> the
  Monday after. Exception: when Jan 1 is a Saturday nothing is observed (the exchange stays open on
  Dec 31, as on 2021-12-31).
- MLK Day from 1998, Presidents' Day, Good Friday, Memorial Day, Labor Day, Thanksgiving.
- Juneteenth from 2022 (same weekend rule).
- One-off closures listed in SPECIAL_CLOSURES (state funerals, 9/11, Hurricane Sandy).

Early closes (13:00 ET on some half days) are not modelled; the coverage report judges thin days
against each ticker's own typical bar count instead of a fixed 390.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

SPECIAL_CLOSURES = {
    date(1994, 4, 27),                       # Nixon funeral
    date(2001, 9, 11), date(2001, 9, 12), date(2001, 9, 13), date(2001, 9, 14),
    date(2004, 6, 11),                       # Reagan funeral
    date(2007, 1, 2),                        # Ford funeral
    date(2012, 10, 29), date(2012, 10, 30),  # Hurricane Sandy
    date(2018, 12, 5),                       # G.H.W. Bush funeral
    date(2025, 1, 9),                        # Carter funeral
}


def _easter(y: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month = (h + l_ - 7 * m + 114) // 31
    day = ((h + l_ - 7 * m + 114) % 31) + 1
    return date(y, month, day)


def _nth_weekday(y: int, m: int, weekday: int, n: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(y: int, m: int, weekday: int) -> date:
    d = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d: date) -> date | None:
    if d.weekday() == 5:
        return None if (d.month, d.day) == (1, 1) else d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


@lru_cache(maxsize=None)
def holidays(year: int) -> frozenset[date]:
    out = {
        _observed(date(year, 1, 1)),
        _nth_weekday(year, 2, 0, 3),                     # Presidents' Day
        _easter(year) - timedelta(days=2),               # Good Friday
        _last_weekday(year, 5, 0),                       # Memorial Day
        _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),                     # Labor Day
        _nth_weekday(year, 11, 3, 4),                    # Thanksgiving
        _observed(date(year, 12, 25)),
    }
    if year >= 1998:
        out.add(_nth_weekday(year, 1, 0, 3))             # MLK Day
    if year >= 2022:
        out.add(_observed(date(year, 6, 19)))            # Juneteenth
    # Jan 1 of next year falling on a Saturday is not observed on Dec 31 (handled by _observed).
    out.discard(None)
    out |= {d for d in SPECIAL_CLOSURES if d.year == year}
    return frozenset(out)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays(d.year)


def trading_days(start: date, end: date) -> list[date]:
    """Every NYSE trading day in [start, end]."""
    out, d = [], start
    while d <= end:
        if is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out
