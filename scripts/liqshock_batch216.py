"""Batch 216: liquidity-shock long (server, Dec 24 2026 round, scripts/round212.py rules: graded at per-event real
spreads, drop limit -35%, correlation with the hungry-union short reported). Registered first; one trial, ledger
607 -> 608; steps fetch (shared raw OHLC) + run.

Idea: when a stock's trading cost jumps and its price falls, the sellers are paying for immediacy and the price tends to
come back as liquidity returns (liquidity provision: Nagel 2012; Amihud 2002 on illiquidity). Label: "published channel,
new trigger (the Abdi-Ranaldo spread jump)". A long book of beaten-down names is the opposite side of our shorts, so it is
a candidate for low or negative correlation.
  liqshock20_long   a pool name whose Abdi-Ranaldo half-spread (21 sessions) is above 3x its own 252-session median
                    (120 needed) while its 21-session return is below -10%. Event = the first day of such a run; one per
                    name per 60 days. Long 20 sessions, 2% an event, gross cap 50%, SPY hedged.
Expectations, written first: 2,000-8,000 events; Sharpe 0.2-0.8; correlation with the union -0.3 to 0 (it buys what the
union shorts). Real spreads are by construction high here, so the real-cost book is well below the flat one.

  cd ~/abg-next && .venv/bin/python scripts/liqshock_batch216.py fingerprint | fetch | run | selftest
Writes research/books/batch216.json and batch216_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import round212 as R  # noqa: E402
import run_guard as RG  # noqa: E402
import sec_resale_batch33 as B33  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NAME = "batch216"
NOTE = "docs/29 batch 216: liquidity-shock long (AR spread jump + fall; Dec 24 round, real costs)"
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": 1}
SPEC = {"batch": NAME, "jump_x": 3.0, "median_window": 252, "median_min": 120, "ret_window": 21, "ret_max": -0.10, "dedupe_days": 60,
        "books": {"liqshock20_long": {"rule": LONG20}}, "ledger": {"before": 607, "this_batch": 1}}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "round": R.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(rf"Batch {NAME[5:]} fingerprint: `([0-9a-f]{{16}})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def to_events(cond: pd.DataFrame, dedupe: int) -> pd.DataFrame:
    """First day of each run of True in a (date x symbol) frame -> (symbol, date) events, deduped per name."""
    first = cond & ~cond.shift(1, fill_value=False)
    s = first.stack()
    s = s[s]
    e = pd.DataFrame({"date": s.index.get_level_values(0), "symbol": s.index.get_level_values(1)}).sort_values(["symbol", "date"])
    e = B33._dedupe(e, dedupe) if len(e) else e
    return e[["symbol", "date"]].sort_values("date").reset_index(drop=True)



def shocks(half: pd.DataFrame, C: pd.DataFrame) -> pd.DataFrame:
    med = half.rolling(SPEC["median_window"], min_periods=SPEC["median_min"]).median()
    r = (C / C.shift(SPEC["ret_window"]) - 1).reindex(index=half.index, columns=half.columns)
    return to_events((half > SPEC["jump_x"] * med) & (r < SPEC["ret_max"]), SPEC["dedupe_days"])


def build(ctx: dict):
    end = pd.Timestamp(R.S26.SAMPLE_END)
    hf = R.half_frame(ctx["O"]["high"], ctx["O"]["low"], ctx["O"]["close"]).reindex(ctx["idx"])
    e = shocks(hf, ctx["C"])
    e = e[e["date"] <= end]
    return {"liqshock20_long": e}, {"liqshock20_long": LONG20}, {}, {"events": int(len(e)), "names": int(e["symbol"].nunique()) if len(e) else 0}


def selftest() -> None:
    idx = pd.bdate_range("2019-01-01", periods=400)
    half = pd.DataFrame({"A": 0.002, "B": 0.002}, idx)
    C = pd.DataFrame({"A": 50.0, "B": 50.0}, idx)
    half.iloc[300:305, 0] = 0.01                               # A: spread x5 while price falls 20%
    C.iloc[290:, 0] = 40.0
    half.iloc[300:305, 1] = 0.01                               # B: spread jump, no fall
    e = shocks(half, C)
    assert list(e["symbol"]) == ["A"] and e["date"].iloc[0] == idx[300], e
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run", "selftest"):
        sys.exit(f"usage: python scripts/{Path(__file__).name} fingerprint | fetch | run | selftest")
    if argv[0] == "selftest":
        R.selftest()
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": NAME, "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if argv[0] == "fetch":
        print(json.dumps({"fetch": R.fetch_ohlc(s, data)}, default=str))
        return
    folder = R.guard(NAME, fingerprint(), registered(), SPEC["ledger"]["before"], data)
    ctx = R.load(s, data)
    sets, rules, extra, state = build(ctx)
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = R.grade_all(NAME, sets, rules, ctx, n_tr, extra)
    res["folder"] = folder
    prov = RG.provenance(Path(__file__), [data / R.COMMON["ohlc"]["store"]], base=data)
    R.finish(NAME, Path(__file__), fingerprint(), SPEC["ledger"]["this_batch"], SPEC, res, state, prov, NOTE)


if __name__ == "__main__":
    main()
