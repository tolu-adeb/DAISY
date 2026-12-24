"""Report only, 0 trials (Dec 24 2026): at what bid-ask spread does batch 248's credit spread stop working? Re-prices
batch 248's real-price trades (same events, same Alpaca daily option VWAPs in research/options_wide/bars_248.pkl) at
fixed half-spreads of 0, 0.25, 0.5, 1, 2, 3 and 5% of each leg's value. Batch 248's verdict ("fails" at the archive's
7% median, from the free indicative feed) is unchanged; this shows how tight real quotes would need to be, which decides
whether paid quote data (OPRA) is worth buying. Nothing is selected or traded from it.

  cd ~/abg-next && .venv/bin/python scripts/options_breakeven_report.py fingerprint | run
"""
from __future__ import annotations

import hashlib
import json
import pickle
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import options_credit_batch248 as B248  # noqa: E402
import options_wide_batch208 as B208  # noqa: E402

LEVELS = [0.0, 0.0025, 0.005, 0.01, 0.02, 0.03, 0.05]
SPEC = {"report": "options_breakeven_report", "of": "batch248", "levels": LEVELS, "trials": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def main() -> None:
    arg = (sys.argv[1:] or ["?"])[0]
    if arg == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint()}))
        return
    if arg != "run":
        sys.exit("usage: options_breakeven_report.py fingerprint | run")
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit("refusing to run against the live data directory")
    st = BarStore.from_settings(s)
    spy = st.frame("SPY", "2015-01-01")["close"]
    cols = {n: st.frame(n, "2015-01-01")["close"] for n in B248.SPEC["names"]}
    closes = pd.DataFrame({k: v for k, v in cols.items() if len(v) >= 260}).reindex(spy.index)
    E = B248.rsi_events(closes, spy, B248.SPEC["real_since"])
    E = E[E["entry_day"] <= pd.Timestamp("2026-12-23")]                     # batch 248's events only
    bars = pickle.loads((data / "research" / "options_wide" / "bars_248.pkl").read_bytes())
    days = spy.index[spy.index >= pd.Timestamp(B248.SPEC["real_since"])]
    out = {}
    for h in LEVELS:
        T = pd.DataFrame([B248.real_trade(e, bars, h, 1) for _, e in E.iterrows()])
        r = B248.summarize(T, "ret", days)
        out[f"{h * 100:g}%"] = {k: r.get(k) for k in ("trades", "win_pct", "avg_pct", "pf", "t", "book_sharpe", "max_dd_pct", "cagr_pct", "monthly_multiple")}
    print("BREAKEVEN " + json.dumps({"label": "report only, 0 trials; batch 248 verdict unchanged", "half_spread_per_leg": out}))


if __name__ == "__main__":
    main()
