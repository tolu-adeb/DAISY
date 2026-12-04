"""Sharpe windows (this year, last year, 5 years, 10 years) for the three kept ETF books, for the book pages.
Reporting only: judges nothing, changes no rule, reads no holdout day (cut 2025-07-01, as scripts/sharpe_windows.py).

Reads the daily returns the batches stored (research/books/etf3_tlt_month_end.csv, flow5_rebal_flow_ls.csv,
flow5_blend_flow_long.csv) and SPY from the bar store; writes research/books/<book>_windows.json with SPY's table beside.

  cd ~/abg-next && .venv/bin/python scripts/kept_windows.py
Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "scripts"))
from sharpe_windows import as_text, window_table  # noqa: E402

CUT = "2025-07-01"
KEPT = {"tlt_month_end": "etf3_tlt_month_end.csv", "rebal_flow_ls": "flow5_rebal_flow_ls.csv",
        "blend_flow_long": "flow5_blend_flow_long.csv"}


def main() -> None:
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < CUT].pct_change().dropna()
    rf = tbill(data / "research" / "dtb3.csv").reindex(spy.index).ffill().fillna(0.0) / 252
    today = dt.date.today()
    spy_t = window_table(spy, rf, CUT, today)
    tables = {"SPY": spy_t}
    for name, fn in KEPT.items():
        f = folder / fn
        if not f.exists():
            rec = {"book": name, "note": "not in data", "missing": fn}
        else:
            r = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
            t = window_table(r, rf.reindex(r.index).fillna(0.0) if len(rf) else rf, CUT, today)
            tables[name] = t
            rec = {"book": name, "windows": t, "spy_windows": spy_t, "holdout_from": CUT,
                   "note": "back-test windows end before the holdout (sealed from 2025-07-01); reporting only",
                   "source": fn, "as_of": str(today)}
        (folder / f"{name}_windows.json").write_text(json.dumps(rec, indent=1, default=str))
    print(as_text(tables))


if __name__ == "__main__":
    main()
