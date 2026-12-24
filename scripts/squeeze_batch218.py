"""Batch 218: volatility squeeze breakouts (server, Dec 24 2026 round, scripts/round212.py rules: graded at per-event
real spreads, drop limit -35%, correlation with the hungry-union short reported). Registered first; two trials, ledger
608 -> 610; steps fetch (shared raw OHLC) + run. From his Dec 11 ask to use indicator context (Bollinger bands, squeeze)
in strategy finding.

Idea: a stock whose Bollinger band width falls to its own 1-year low is coiled; the first close outside the band after
the squeeze sets the direction for weeks (Bollinger 2001; academic tests of band rules find little after costs, e.g.
Lento, Gradojevic, Wright 2007). Label: "published (technical rule)".
  squeeze_up20_long     20-session band (mean +/- 2 standard deviations of the adjusted close). Squeeze = band width
                        (4 sd / mean) at or below the 5th percentile of its own past 252 sessions (200 needed). Event = the
                        first close above the upper band within 5 sessions of a squeeze day; one per name per 20 days.
                        Long 20 sessions, 2% an event, gross cap 50%, SPY hedged.
  squeeze_down20_short  the same with the first close below the lower band. Short 20 sessions.
Expectations, written first: thousands of events each; Sharpe -0.2 to 0.5 for both; correlation with the union near 0
for the long, 0.1-0.3 for the short. Most likely both below.

  cd ~/abg-next && .venv/bin/python scripts/squeeze_batch218.py fingerprint | fetch | run | selftest
Writes research/books/batch218.json and batch218_<book>.csv. Research, not advice.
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
NAME = "batch218"
NOTE = "docs/29 batch 218: Bollinger squeeze breakouts (published technical rule; Dec 24 round, real costs)"
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": 1}
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
SPEC = {"batch": NAME, "band": {"window": 20, "k": 2.0}, "squeeze": {"pct": 0.05, "window": 252, "min": 200, "within": 5}, "dedupe_days": 20,
        "books": {"squeeze_up20_long": {"side": "up", "rule": LONG20}, "squeeze_down20_short": {"side": "down", "rule": SHORT20}},
        "ledger": {"before": 608, "this_batch": 2}}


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



def breaks(C: pd.DataFrame) -> dict:
    b, q = SPEC["band"], SPEC["squeeze"]
    ma = C.rolling(b["window"], min_periods=b["window"]).mean()
    sd = C.rolling(b["window"], min_periods=b["window"]).std()
    width = 2 * b["k"] * sd / ma
    low = width.rolling(q["window"], min_periods=q["min"]).quantile(q["pct"])
    sq = (width <= low).astype(float).rolling(q["within"], min_periods=1).max() > 0
    up, dn = sq & (C > ma + b["k"] * sd), sq & (C < ma - b["k"] * sd)
    return {"up": to_events(up, SPEC["dedupe_days"]), "down": to_events(dn, SPEC["dedupe_days"])}


def build(ctx: dict):
    end = pd.Timestamp(R.S26.SAMPLE_END)
    ev = breaks(ctx["C"][sorted(ctx["kept"])])
    sets = {k: ev[b["side"]][ev[b["side"]]["date"] <= end] for k, b in SPEC["books"].items()}
    return sets, {k: b["rule"] for k, b in SPEC["books"].items()}, {}, {k: int(len(v)) for k, v in sets.items()}


def selftest() -> None:
    idx = pd.bdate_range("2019-01-01", periods=400)
    rng = np.random.default_rng(5)
    a = 50 + np.cumsum(rng.normal(0, 0.5, 400))
    a[330:360] = a[329] + rng.normal(0, 0.01, 30)              # a tight month, then a jump up
    a[360:] = a[359] * 1.08 + np.cumsum(rng.normal(0, 0.3, 40))
    ev = breaks(pd.DataFrame({"A": a}, idx))
    assert len(ev["up"]) >= 1 and idx[360] in set(ev["up"]["date"]), ev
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
