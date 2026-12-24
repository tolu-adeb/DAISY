"""Batch 214: overnight-return momentum across the pool (server, Dec 24 2026 round, scripts/round212.py rules: graded at
per-event real spreads, drop limit -35%, correlation with the hungry-union short reported). Registered first; two trials,
ledger 605 -> 607; steps fetch (shared raw OHLC) + run.

Idea: a stock's past close-to-open (overnight) returns persist: names that keep gapping up overnight keep doing so (Lou,
Polk, Skouras 2019 "A tug of war"; Barardehi, Bogousslavsky, Muravyev 2023). Label: "published". It is a monthly,
low-turnover cross-section, unlike our event shorts, so it is a candidate for low correlation.
  onmom_long21   each month end, among the 1,000 pool names with the largest 20-day median dollar volume (and the event
                 engine's $2 / $500k filters), rank the sum of log overnight returns (raw open / prior raw close; a gap over
                 40% counts 0 as a split or data fault) over the past 252 sessions (200 valid needed). Long the top 100 for
                 21 sessions, 1% each (gross cap 100%), SPY hedged.
  onmom_ls21     long the top 100 and short the bottom 100, 0.5% each (each leg capped at 50%), each leg SPY hedged.
Expectations, written first: Sharpe 0.2-0.7 long, 0.3-0.9 long-short; correlation with the union near 0 (the short leg may
hold some weak names, 0.1-0.2). Most likely below: published signals have mostly faded since 2016.

  cd ~/abg-next && .venv/bin/python scripts/onmom_batch214.py fingerprint | fetch | run | selftest
Writes research/books/batch214.json and batch214_<book>.csv. Research, not advice.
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
NAME = "batch214"
NOTE = "docs/29 batch 214: overnight-return momentum (published; Dec 24 round, real costs)"
LONG21 = {"hold": 21, "per_event": 0.01, "cap": 1.0, "side": 1}
LEG_L = {"hold": 21, "per_event": 0.005, "cap": 0.5, "side": 1}
LEG_S = {"hold": 21, "per_event": 0.005, "cap": 0.5, "side": -1}
SPEC = {"batch": NAME, "universe_top_dv": 1000, "dv_window": 20, "lookback": 252, "min_valid": 200, "split_gap": 0.4, "n_side": 100,
        "books": {"onmom_long21": {"rule": LONG21}, "onmom_ls21": {"legs": [LEG_L, LEG_S]}}, "ledger": {"before": 605, "this_batch": 2}}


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



def signal(O: dict, C: pd.DataFrame, V: pd.DataFrame, idx: pd.DatetimeIndex) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Sum of log overnight returns over the look-back (NaN under min_valid), and the 20-day median dollar volume."""
    op, cl = O["open"].reindex(idx), O["close"].reindex(idx)
    g = np.log(op / cl.shift(1))
    g = g.where(g.abs() <= np.log(1 + SPEC["split_gap"]), 0.0).where(op.notna() & cl.shift(1).notna())
    sig = g.rolling(SPEC["lookback"], min_periods=SPEC["min_valid"]).sum()
    dv = (C * V).rolling(SPEC["dv_window"], min_periods=SPEC["dv_window"]).median().reindex(columns=sig.columns)
    return sig, dv


def picks(sig: pd.DataFrame, dv: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Month-end top and bottom n_side names by signal among the top_dv most traded; events dated that month end."""
    me = sig.index[sig.index.to_series().dt.to_period("M").ne(sig.index.to_series().shift(-1).dt.to_period("M"))]
    top, bot = [], []
    for d in me:
        s, v = sig.loc[d].dropna(), dv.loc[d].dropna()
        s = s[s.index.isin(v.nlargest(SPEC["universe_top_dv"]).index)]
        if len(s) < 4 * SPEC["n_side"]:
            continue
        top += [(x, d) for x in s.nlargest(SPEC["n_side"]).index]
        bot += [(x, d) for x in s.nsmallest(SPEC["n_side"]).index]
    f = lambda v: pd.DataFrame(v, columns=["symbol", "date"]).sort_values("date").reset_index(drop=True)
    return f(top), f(bot)


def build(ctx: dict):
    end = pd.Timestamp(R.S26.SAMPLE_END)
    sig, dv = signal(ctx["O"], ctx["C"], ctx["V"], ctx["idx"])
    top, bot = picks(sig, dv)
    top, bot = top[top["date"] <= end], bot[bot["date"] <= end]

    def ls(built):
        bl, bs = R.books(top, LEG_L, ctx), R.books(bot, LEG_S, ctx)
        rf = ctx["rf"]
        return (R.combine([bl["real"][0], bs["real"][0]], rf), R.combine([bl["flat"][0], bs["flat"][0]], rf),
                R.combine([bl["zero"][0], bs["zero"][0]], rf), min(len(top), len(bot)) < R.COMMON["min_events"])
    state = {"months": int(top["date"].nunique()), "long_events": int(len(top)), "short_events": int(len(bot))}
    return {"onmom_long21": top}, {"onmom_long21": LONG21}, {"onmom_ls21": ls}, state


def selftest() -> None:
    idx = pd.bdate_range("2019-01-01", periods=300)
    n = 500
    rng = np.random.default_rng(4)
    cl = pd.DataFrame(100 + rng.normal(0, 1, (300, n)).cumsum(0), idx, [f"S{i}" for i in range(n)]).abs() + 10
    drift = np.linspace(-0.004, 0.004, n)                      # S0 gaps down every night, S499 gaps up
    op = cl.shift(1) * np.exp(drift)
    sig, dv = signal({"open": op, "close": cl}, cl, pd.DataFrame(1e6, idx, cl.columns), idx)
    old = dict(SPEC)
    SPEC.update({"universe_top_dv": 1000, "n_side": 100})
    top, bot = picks(sig, dv)
    SPEC.update(old)
    assert len(top) and "S499" in set(top["symbol"]) and "S0" in set(bot["symbol"]) and "S0" not in set(top["symbol"]), (top.head(), bot.head())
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
