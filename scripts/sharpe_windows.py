"""The standard Sharpe table every test reports (Toluwani, Dec 3 2026): this year, last year, the last 5 years and
the last 10 years. Reporting only: it judges nothing and changes no rule.

The holdout stays sealed. Days on or after ``holdout_from`` are never read here unless ``holdout_open`` is true (one
holdout run for a variant that passed every bar). A window that falls wholly inside the holdout reads "sealed"; a
window that straddles it uses only the open part and says so. The 5 and 10 year windows end on the last open day.

Each row carries its own uncertainty: the standard error of a Sharpe over T years is about sqrt((1 + S*S/2) / T), so a
one-year Sharpe is uncertain by about 1.0 either way and a five-year one by about 0.45. Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import math

import pandas as pd

MIN_DAYS = 60


def _row(ret: pd.Series, rf_daily: pd.Series, a: pd.Timestamp, b: pd.Timestamp, want_years: float | None = None) -> dict:
    r = ret[(ret.index >= a) & (ret.index <= b)].dropna()
    if len(r) < MIN_DAYS:
        return {"sharpe": None, "note": "not in data", "n_days": int(len(r))}
    yrs = len(r) / 252
    if want_years and yrs < want_years * 0.95:
        return {"sharpe": None, "note": f"not in data (only {yrs:.1f} years)", "n_days": int(len(r))}
    ex = r - rf_daily.reindex(r.index).fillna(0.0)
    if not ex.std() > 0:
        return {"sharpe": None, "note": "not in data", "n_days": int(len(r))}
    sh = float(ex.mean() / ex.std() * math.sqrt(252))
    se = math.sqrt((1 + sh * sh / 2) / yrs)
    return {"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "n_days": int(len(r)), "sharpe": round(sh, 3),
            "std_error": round(se, 2), "range_95": [round(sh - 1.96 * se, 2), round(sh + 1.96 * se, 2)],
            "return": round(float((1 + r).prod() - 1), 4)}


def window_table(ret: pd.Series, rf_daily: pd.Series, holdout_from: str | None, today: dt.date | None = None,
                 holdout_open: bool = False) -> dict:
    """``ret`` are daily returns. Returns the four rows keyed this_year, last_year, five_years, ten_years."""
    today = today or dt.date.today()
    ret = ret.dropna().sort_index()
    cut = pd.Timestamp(holdout_from) if holdout_from and not holdout_open else None
    if cut is not None:
        ret = ret[ret.index < cut]                              # nothing from the holdout is read below
    out = {}
    for key, year in (("this_year", today.year), ("last_year", today.year - 1)):
        a, b = pd.Timestamp(year, 1, 1), pd.Timestamp(year, 12, 31)
        if cut is not None and a >= cut:
            out[key] = {"label": str(year), "sharpe": None, "note": "sealed (inside the holdout)"}
            continue
        row = _row(ret, rf_daily, a, b)
        if cut is not None and b >= cut:
            row["note"] = (row.get("note", "") + "; " if row.get("note") else "") + \
                f"open part only, up to {(cut - pd.Timedelta(days=1)).date()}; the rest is sealed"
        out[key] = {"label": str(year), **row}
    if len(ret):
        end = ret.index[-1]
        for key, n in (("five_years", 5), ("ten_years", 10)):
            out[key] = {"label": f"{n} years to {end.date()}", **_row(ret, rf_daily, end - pd.DateOffset(years=n) + pd.Timedelta(days=1), end, n)}
    else:
        out["five_years"] = out["ten_years"] = {"sharpe": None, "note": "not in data"}
    return out


def as_text(tables: dict[str, dict]) -> str:
    """A plain table: one line per stream, one column per window."""
    cols = ("this_year", "last_year", "five_years", "ten_years")

    def cell(r):
        if r.get("sharpe") is None:
            return r.get("note", "not in data").split(";")[0].split(" (")[0]
        return f"{r['sharpe']:.2f} (+/-{r['std_error']:.2f})" + ("*" if "open part" in r.get("note", "") else "")
    lines = [f"{'Sharpe':<22}" + "".join(f"{c:<20}" for c in cols)]
    for name, t in tables.items():
        lines.append(f"{name:<22}" + "".join(f"{cell(t.get(c, {})):<20}" for c in cols))
    return "\n".join(lines) + "\n* open part of the year only; the rest is sealed in the holdout"


def main() -> None:
    """Print the table for every daily-return file the research runs have stored, beside SPY. Reads no holdout day."""
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root)); sys.path.insert(0, str(root / "scripts"))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    cut = "2025-07-01"
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut].pct_change().dropna()
    rf = tbill(data / "research" / "dtb3.csv").reindex(spy.index).ffill().fillna(0.0) / 252
    tables = {"SPY": window_table(spy, rf, cut)}
    for f in sorted((data / "research" / "books").glob("*.csv")):
        try:
            df = pd.read_csv(f, index_col=0, parse_dates=True)
        except Exception:
            continue
        if "ret" in df.columns and len(df) >= MIN_DAYS:
            tables[f.stem[:21]] = window_table(df["ret"], rf, cut)
    print(as_text(tables))


if __name__ == "__main__":
    main()
