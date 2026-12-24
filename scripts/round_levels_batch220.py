"""Batch 220: round-number price levels (server, Dec 24 2026 round, scripts/round212.py rules: graded at per-event real
spreads, drop limit -35%, correlation with the hungry-union short reported). Registered first; two trials, ledger
610 -> 612; steps fetch (shared raw OHLC) + run. From his Dec 11 ask to use levels in strategy finding (Osler has the
strongest published evidence).

Idea: orders cluster at round prices, so a round number tends to hold the first test and, once broken, gives way to a run
of stop orders (Osler 2000/2003 in currencies; Donaldson and Kim 1993 on the Dow; Bhattacharya, Holden, Jacobsen 2012 on
stock round-number effects). Raw (unadjusted) prices, since a round number only matters at the price people see.
Levels: 5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 75, 80, 90, 100, 125, 150, 175, 200, 250, 300, 400, 500, 600, 700, 750,
800, 900, 1000. Label: "published".
  round_hold10_long    raw close within [L, 1.01 L], raw low at or below 1.005 L (the level was touched), and the highest
                       raw close of the 10 sessions before at or above 1.05 L (it came down to it). Long 10 sessions.
  round_break10_short  raw close below 0.98 L where all 20 raw closes before sat at or above L. Short 10 sessions.
Both: one event per name per 20 days, 2% an event, gross cap 50%, SPY hedged.
Expectations, written first: thousands of events each; Sharpe -0.3 to 0.4 (published effects are small and short-lived
after costs); correlation with the union near 0.

  cd ~/abg-next && .venv/bin/python scripts/round_levels_batch220.py fingerprint | fetch | run | selftest
Writes research/books/batch220.json and batch220_<book>.csv. Research, not advice.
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
NAME = "batch220"
NOTE = "docs/29 batch 220: round-number price levels (published; Dec 24 round, real costs)"
LONG10 = {"hold": 10, "per_event": 0.02, "cap": 0.5, "side": 1}
SHORT10 = {"hold": 10, "per_event": 0.02, "cap": 0.5, "side": -1}
LEVELS = [5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 75, 80, 90, 100, 125, 150, 175, 200, 250, 300, 400, 500, 600, 700, 750, 800, 900, 1000]
SPEC = {"batch": NAME, "levels": LEVELS, "hold": {"band": 0.01, "touch": 1.005, "from_above": 1.05, "look": 10},
        "break": {"below": 0.98, "look": 20}, "dedupe_days": 20,
        "books": {"round_hold10_long": {"kind": "hold", "rule": LONG10}, "round_break10_short": {"kind": "break", "rule": SHORT10}},
        "ledger": {"before": 610, "this_batch": 2}}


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



def level_events(Cr: pd.DataFrame, Lr: pd.DataFrame) -> dict:
    h, b = SPEC["hold"], SPEC["break"]
    hi = Cr.shift(1).rolling(h["look"], min_periods=h["look"]).max()
    lo = Cr.shift(1).rolling(b["look"], min_periods=b["look"]).min()
    hold = pd.DataFrame(False, Cr.index, Cr.columns)
    brk = hold.copy()
    for L in LEVELS:
        hold |= (Cr >= L) & (Cr <= L * (1 + h["band"])) & (Lr <= L * h["touch"]) & (hi >= L * h["from_above"])
        brk |= (lo >= L) & (Cr < L * b["below"])
    return {"hold": to_events(hold, SPEC["dedupe_days"]), "break": to_events(brk, SPEC["dedupe_days"])}


def build(ctx: dict):
    end = pd.Timestamp(R.S26.SAMPLE_END)
    Cr, Lr = ctx["O"]["close"].reindex(ctx["idx"]), ctx["O"]["low"].reindex(ctx["idx"])
    ev = level_events(Cr, Lr)
    sets = {k: ev[b["kind"]][ev[b["kind"]]["date"] <= end] for k, b in SPEC["books"].items()}
    return sets, {k: b["rule"] for k, b in SPEC["books"].items()}, {}, {k: int(len(v)) for k, v in sets.items()}


def selftest() -> None:
    idx = pd.bdate_range("2020-01-01", periods=40)
    c = np.r_[np.full(15, 22.0), np.linspace(21.5, 20.1, 5), np.full(20, 20.1)]     # falls from 22 to just over 20
    l = c - 0.05
    d = np.r_[np.full(25, 31.0), np.full(15, 29.0)]                                # 25 sessions over 30, then 29 (< 0.98 x 30)
    ev = level_events(pd.DataFrame({"A": c, "B": d}, idx), pd.DataFrame({"A": l, "B": d - 0.1}, idx))
    assert list(ev["hold"]["symbol"]) == ["A"] and list(ev["break"]["symbol"]) == ["B"] and ev["break"]["date"].iloc[0] == idx[25], ev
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
