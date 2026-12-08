"""Write the roll-aware NQ buy-and-hold daily series for the site's futures charts (report only, 0 trials).

Build thread / Toluwani, Dec 8 2026: futures charts compare against NQ buy and hold, not SPY. This writes
<data>/research/books/nq_buy_hold.csv (day,ret): NQ front month held long, 15:59 close to 15:59 close of the same
contract (batch 50's buy_hold, unchanged), on SPY's trading days from 2020-01-02 through 2026-03-31. A session with no
15:49-15:59 bar for the front contract reads 0 (the batches score it the same way); the count is printed.

  cd ~/abg-next && .venv/bin/python scripts/nq_buy_hold_series.py fingerprint | run
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fut_search_batch48 as F  # noqa: E402  (loader)
import fut_hours_batch50 as H  # noqa: E402  (roll-aware buy and hold, unchanged)

SPEC = {"report": "nq_buy_hold_series", "since": "2020-01-02", "until": "2026-04-01", "close": "15:59", "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/nq_buy_hold_series.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    st, cut = pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["until"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    idx = spy.index[(spy.index >= st) & (spy.index < cut)]
    bh = H.buy_hold(H.load_all(F.fut_root(), SPEC["since"], SPEC["until"]), idx)
    assert bh.index.max() < cut                                           # never a day from 2026-04-01 on
    missing = int(bh.isna().sum())
    out = data / "research" / "books" / "nq_buy_hold.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    bh.fillna(0.0).rename("ret").rename_axis("day").to_frame().to_csv(out, date_format="%Y-%m-%d", float_format="%.8f")
    sharpe = F._sharpe(bh.fillna(0.0))
    print("NQ_HOLD " + json.dumps({"file": str(out.relative_to(data)), "days": len(bh), "first": str(idx[0].date()), "last": str(idx[-1].date()),
                                   "missing_as_zero": missing, "sharpe_no_rf": sharpe, "growth": round(float((1 + bh.fillna(0.0)).prod()), 4),
                                   "fingerprint": fingerprint()}))


if __name__ == "__main__":
    main()
