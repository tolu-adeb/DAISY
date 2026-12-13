"""NQ timing x day-state scan, walk-forward (report only, 0 trials). Dec 13 2026.

Toluwani (Dec 13 2026, six-indicator handoff thread): "keep looking and go through all 3"; route 3 = lift the futures
pause for a walk-forward scan on new inputs, not more rules on the same prices. Lessons (docs/lessons-futures.md): new
inputs go through the scan first, and only what survives becomes a counted rule. The handoff tested the six
indicators as entry rules (they failed); it never asked whether the STATE they put a day in, known before the session
opens, changes when NQ's half hours or its morning follow-through work. Day types that traders and books report as
working are added: narrow-range and inside days (Crabel 1990) and the narrow pivot range.

Same machinery and rules as scripts/nq_vix_scan.py (its maps, walk-forward folds, Bonferroni or top-20 selection,
survive = selected 4/4 + check sign 4/4 + Stouffer t >= 2 + 5 of 7 years, 20-run sign-flip null), imported unchanged.

13 states, each a yes/no known by the 18:00 reopen (from sessions before that day only; prices chained across rolls):
  squeeze_on / squeeze_fired   daily TTM squeeze: Bollinger(20, 2) inside Keltner(20, 1.5 x ATR) at the prior close /
                               on two sessions ago and off at the prior close
  z_high / z_low               40-bar z-score of 15-minute closes at the prior 15:59 >= +2 / <= -2 (BUY/SELL's maths)
  ema_up / ema_down            15-minute EMA 13 > 33 and 50 > 200 at the prior 15:59 / both the other way (EMA cloud)
  closed_above_cpr / closed_below_cpr   prior session settled above the top / below the bottom of its own pivot range
  cpr_narrow                   today's pivot range (from the prior session) is in the narrowest quarter of the last 60
  nr7 / inside_day             prior session's range the smallest of 7 / inside the session before it
  band_up_yday / band_dn_yday  the prior session's morning closed a 15-minute bar above / below the Sequencing band
                               (batch 202's signal, no CPR filter)
Maps per state: A (46 half-hour buckets, NQ) and C (follow-through of the move since 09:30, 12 decision times):
13 x 58 = 754 cells. Survivors become counted rule trials (label "found by scan") and go to forward paper.

  cd ~/abg-next && .venv/bin/python scripts/nq_states_scan.py fingerprint | run
  python scripts/nq_states_scan.py selftest
Writes <data>/research/futures/nq_states_scan.json and prints STATES_* lines. Research, not advice.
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
import fut_search_batch48 as F  # noqa: E402  (loader)
import fut_hours_batch50 as H  # noqa: E402  (minute arrays)
import fut_trend_batch68 as B68  # noqa: E402  (15:59 marks and the same-contract chain: unchanged)
import fut_bandbreak_batch202 as B202  # noqa: E402  (day facts, band and pivot levels, band signal: unchanged)
import nq_timing_scan as S  # noqa: E402  (buckets)
import nq_vix_scan as V  # noqa: E402  (maps, walk-forward scan and null: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"report": "nq_states_scan", "market": "NQ", "since": "2020-01-02", "until": "2026-04-01",
        "states": {"squeeze": {"n": 20, "bb_k": 2.0, "kc_k": 1.5}, "z": {"bars": 40, "bar_min": 15, "at": "15:59", "level": 2.0},
                   "ema": {"fast": [13, 33], "slow": [50, 200], "bar_min": 15, "at": "15:59"},
                   "cpr_narrow": {"lookback": 60, "quantile": 0.25}, "nr": 7, "band": "batch202 signal, cpr False"},
        "scan": {k: V.SPEC[k] for k in ("folds", "select_top", "min_years_same_sign", "forward_t", "alpha", "null_runs")},
        "report_only": True, "trials_added": 0}
COLS = ["squeeze_on", "squeeze_fired", "z_high", "z_low", "ema_up", "ema_down", "closed_above_cpr", "closed_below_cpr", "cpr_narrow",
        "nr7", "inside_day", "band_up_yday", "band_dn_yday"]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"NQ states scan fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def bars15(a: dict, upto: int) -> np.ndarray:
    """Closes of the session's 15-minute bars that end at or before minute upto (all globex hours)."""
    m = a["mm"] <= upto
    k = (a["mm"][m] - S.T0) // SPEC["states"]["z"]["bar_min"]
    last = np.r_[k[1:] != k[:-1], True] if len(k) else np.array([], bool)
    return a["c"][m][last]


def regimes(days: dict) -> pd.DataFrame:
    """One row a session, 13 yes/no states, each from sessions BEFORE that one."""
    st = SPEC["states"]
    ds = sorted(days)
    marks = B68.marks_of(days, ds)
    adj = B68.adjusted(days, ds, marks)
    f = np.array([adj[i] / marks[i] if marks[i] else np.nan for i in range(len(ds))])   # chains prices across contract rolls
    facts = [B202.day_facts(days[d]) for d in ds]
    lv = B202.levels(days)
    hi = pd.Series([x["hi"] if x else np.nan for x in facts]) * f
    lo = pd.Series([x["lo"] if x else np.nan for x in facts]) * f
    cl = pd.Series(adj).where(pd.Series([m is not None for m in marks]))
    n = st["squeeze"]["n"]
    tr = pd.concat([hi - lo, (hi - cl.shift(1)).abs(), (lo - cl.shift(1)).abs()], axis=1).max(axis=1)
    on = st["squeeze"]["bb_k"] * cl.rolling(n).std(ddof=0) < st["squeeze"]["kc_k"] * tr.rolling(n).mean()
    rng = hi - lo
    e = pd.DataFrame({"squeeze_on": on, "squeeze_fired": on.shift(1, fill_value=False) & ~on & tr.rolling(n).mean().notna(),
                      "nr7": rng == rng.rolling(st["nr"]).min(), "inside_day": (hi < hi.shift(1)) & (lo > lo.shift(1))})
    # 15-minute series over every session, chained by the day's factor; the state is read at each day's 15:59
    at = S.MIN(st["z"]["at"])
    parts = [bars15(days[d], at) * (f[i] if np.isfinite(f[i]) else 1.0) for i, d in enumerate(ds)]
    rest = [days[d]["c"][days[d]["mm"] > at][-1:] * (f[i] if np.isfinite(f[i]) else 1.0) for i, d in enumerate(ds)]   # the evening hour as one bar
    seq, ends = [], []
    for p_, r_ in zip(parts, rest):
        seq.extend(p_)
        ends.append(len(seq) - 1 if len(p_) else -1)
        seq.extend(r_)
    c15 = pd.Series(seq, dtype=float)
    z = (c15 - c15.rolling(st["z"]["bars"]).mean()) / c15.rolling(st["z"]["bars"]).std(ddof=0)
    em = {s: c15.ewm(span=s, adjust=False, min_periods=s).mean() for s in st["ema"]["fast"] + st["ema"]["slow"]}
    up = (em[13] > em[33]) & (em[50] > em[200])
    dn = (em[13] < em[33]) & (em[50] < em[200])
    pick = lambda x: pd.Series([bool(x.iloc[i]) if i >= 0 and pd.notna(x.iloc[i]) else False for i in ends])  # noqa: E731
    e["z_high"], e["z_low"], e["ema_up"], e["ema_down"] = pick(z >= st["z"]["level"]), pick(z <= -st["z"]["level"]), pick(up), pick(dn)
    own = [lv.get(d) for d in ds]                                         # a day's own pivot range and band (from the session before it)
    e["closed_above_cpr"] = [bool(x and o and not o["rolled"] and x["settle"] > o["tc"]) for x, o in zip(facts, own)]
    e["closed_below_cpr"] = [bool(x and o and not o["rolled"] and x["settle"] < o["bc"]) for x, o in zip(facts, own)]
    sig = [B202.signal(days[d], o, False) if o and o["sigma"] > 0 else None for d, o in zip(ds, own)]
    e["band_up_yday"], e["band_dn_yday"] = [bool(s and s[0] > 0) for s in sig], [bool(s and s[0] < 0) for s in sig]
    out = e.fillna(False).astype(bool).shift(1, fill_value=False)         # everything above is as of a day's close: it describes the NEXT day
    w = pd.Series([(o["tc"] - o["bc"]) / o["open"] if o else np.nan for o in own])      # today's range is known before today opens
    q = st["cpr_narrow"]
    out["cpr_narrow"] = (w < w.shift(1).rolling(q["lookback"], min_periods=q["lookback"]).quantile(q["quantile"])).fillna(False)
    out.index = pd.DatetimeIndex(ds)
    return out[COLS]


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/nq_states_scan.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'NQ states scan fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    st, cut = pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["until"])
    days = {k: v for k, v in H.day_arrays(F.load_fut(F.fut_root(), "NQ", SPEC["since"], SPEC["until"])).items() if st <= k < cut}
    b = S.bucket_returns(days)
    reg = regimes(days).reindex(b.index).fillna(False)
    rep = {**V.scan(b, reg), "fingerprint": fingerprint(), "labels": S.LABELS}
    rep["null_survivors"] = V.null_counts(b, reg)
    out = data / "research" / "futures"
    out.mkdir(parents=True, exist_ok=True)
    (out / "nq_states_scan.json").write_text(json.dumps(rep, indent=1, default=str))
    print("STATES_SUMMARY " + json.dumps({"folds": rep["folds"], "n_cells": rep["n_cells"], "regime_days": rep["regime_days"],
                                          "survivors": len(rep["survivors"]), "null_survivors_mean": round(float(np.mean(rep["null_survivors"])), 2),
                                          "null_survivors_max": max(rep["null_survivors"]), "watch": len(rep["watch"])}))
    slim = lambda r: {k: r[k] for k in ("map", "cell", "n_selected", "n_check_same_sign", "forward_t", "years_same_sign")} | {  # noqa: E731
        "scan_t": [x["scan_t"] for x in r["folds"]], "check_t": [x["check_t"] for x in r["folds"]], "check_bps": [x["check_bps"] for x in r["folds"]]}
    print("STATES_SURVIVORS " + json.dumps([slim(r) for r in rep["survivors"]], default=str))
    print("STATES_WATCH " + json.dumps([slim(r) for r in rep["watch"]], default=str))
    best = {}                                                             # per state: its strongest forward cell in each map
    for r in rep["cells"]:
        if r["forward_t"] is not None and (r["map"] not in best or r["forward_t"] > best[r["map"]][1]):
            best[r["map"]] = [r["cell"], r["forward_t"], r["n_selected"], r["years_same_sign"]]
    print("STATES_BEST " + json.dumps(best))


def selftest() -> None:
    days = B202._fake(13, 320, False)
    ds = sorted(days)
    reg = regimes(days)
    assert list(reg.columns) == COLS and len(reg) == len(ds) and reg.dtypes.eq(bool).all()
    share = reg.iloc[210:].mean()
    assert 0.05 < share["nr7"] < 0.30 and 0.02 < share["inside_day"] < 0.5 and 0.1 < share["cpr_narrow"] < 0.45, share.to_dict()
    assert not (reg["z_high"] & reg["z_low"]).any() and not (reg["ema_up"] & reg["ema_down"]).any()
    assert not (reg["band_up_yday"] & reg["band_dn_yday"]).any() and reg["band_up_yday"].any() and reg["ema_up"].any()
    # no look-ahead: changing the last session changes no state of any session, the last one included
    d2 = dict(days)
    a = days[ds[-1]]
    d2[ds[-1]] = {**a, "c": a["c"] * 1.04, "h": a["h"] * 1.06, "l": a["l"] * 0.94}
    assert regimes(d2).equals(reg)
    # and changing session k changes states only from k+1 on
    k = 250
    a = days[ds[k]]
    d3 = dict(days)
    d3[ds[k]] = {**a, "c": a["c"] * 1.04, "h": a["h"] * 1.06, "l": a["l"] * 0.94}
    r3 = regimes(d3)
    assert r3.iloc[:k + 1].equals(reg.iloc[:k + 1]) and not r3.iloc[k + 1:].equals(reg.iloc[k + 1:])
    x = {"mm": np.arange(-360, 960), "c": np.arange(1320, dtype=float)}
    assert len(bars15(x, 959)) == 88 and bars15(x, 959)[0] == 14 and bars15(x, 959)[-1] == 1319
    print(json.dumps({"share_of_days": {c: round(float(v), 3) for c, v in share.items()}, "cells": len(COLS) * 58}))
    print("selftest ok")


if __name__ == "__main__":
    main()
