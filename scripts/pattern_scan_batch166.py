"""Batch 166 (stocks; NOVELTY-FIRST pattern discovery, Toluwani Dec 8 2026: "comb through the data and test patterns").
Pre-registered scan of 20 close-and-volume event patterns on the DISCOVERY half only: pool names whose sha1(symbol) is
even, events 2016-07-01 .. 2021-12-31. Report only for books: no strategy is scored here. 20 trials (every pattern
looked at counts), ledger 540 -> 560; step run. The other half of names and 2022-01 .. 2026-11 stay unseen for batch 168.

Each pattern marks event days on the clean pool (price >= $2, 20-day median dollar volume >= $0.5M on the event day);
one event per name per 20 sessions. Outcome: the name's return from the close of the event day over the next 20
sessions minus SPY's over the same sessions (beta 1, gross of costs). Stats per pattern: events, mean bp, hit rate, and
t from MONTHLY averages of event outcomes (clustered by month). "published" = a pattern we know from the literature
(named in PUBLISHED); those are reported but never taken forward.
Rule for batch 168 (written first): take forward up to 3 unpublished patterns with >= 300 events and |t| >= 3.0, best
|t| first, with the sign seen here; batch 168 tests them on the other half of names over 2022-01 .. 2026-11 as books.

  cd ~/abg-next && .venv/bin/python scripts/pattern_scan_batch166.py fingerprint | run | selftest
Writes research/books/batch166.json. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
PATTERNS = {
    "vol_spike_up":        "volume >= 5x its 60-day median and the day's return > +5%",
    "vol_spike_down":      "volume >= 5x its 60-day median and the day's return < -5%",
    "vol_spike_flat":      "volume >= 5x its 60-day median and |day's return| < 1% (heavy volume absorbed, no move)",
    "dryup_after_spike":   "5-day average volume < 0.5x 60-day median, 10-30 sessions after a 5x volume day",
    "quiet_52w_high":      "close at a 252-day high while 20-day volume < 0.8x 250-day median",
    "loud_52w_low":        "close at a 252-day low with volume >= 3x 60-day median",
    "up_streak_vol_rising":   "5 up closes in a row, volume higher each day",
    "down_streak_vol_rising": "5 down closes in a row, volume higher each day",
    "down_streak_vol_falling":"5 down closes in a row, volume lower each day",
    "squeeze_quiet":       "20-day return sd at its 250-day low and 20-day volume in the bottom fifth of 250 days",
    "volume_erratic":      "20-day coefficient of variation of volume in the name's own top decile over 250 days",
    "round_cross_up":      "close crosses above $10/$20/$50/$100 after 60 sessions below that level",
    "five_dollar_cross":   "close crosses above $5 after 60 sessions below $5",
    "dv_rank_jump":        "pool percentile of 20-day dollar volume up >= 50 points vs 60 sessions earlier",
    "neglect":             "20-day dollar volume < 0.3x its 250-day median",
    "crash_low_volume":    "3-day return < -20% with 3-day average volume < 2x 60-day median",
    "crash_high_volume":   "3-day return < -20% with 3-day average volume >= 5x 60-day median",
    "drift_no_volume":     "60-day return > +30% while 60-day average volume < 250-day median",
    "snapback_50":         "close >= 1.5x its 10-day low (fast rebound)",
    "volume_leads_flat":   "5-day average volume >= 3x 60-day median with |5-day return| < 2%",
}
PUBLISHED = {"vol_spike_up": "Gervais, Kaniel, Mingelgrin 2001 (high-volume return premium)",
             "vol_spike_down": "Gervais, Kaniel, Mingelgrin 2001",
             "quiet_52w_high": "George, Hwang 2004 (52-week high)",
             "loud_52w_low": "George, Hwang 2004",
             "neglect": "Arbel, Strebel 1983 (neglected firms); low-turnover premium",
             "crash_low_volume": "Conrad, Hameed, Niden 1994 (reversal x volume)",
             "crash_high_volume": "Conrad, Hameed, Niden 1994",
             "drift_no_volume": "Lee, Swaminathan 2000 (momentum x volume)",
             "five_dollar_cross": "low-priced stock thresholds (institutional rules); treated as known"}
SPEC = {
    "batch": "batch166", "protocol": "v3.3 discovery scan (report only)", "sample_end": S26.SAMPLE_END,
    "patterns": PATTERNS, "published": PUBLISHED, "half": "sha1(symbol) even", "from": "2016-07-01", "to": "2021-12-31",
    "filters": {"min_price": 2.0, "min_dollar_volume": 5e5, "dv_window": 20}, "hold": 20, "gap": 20,
    "forward": {"max": 3, "min_events": 300, "min_abs_t": 3.0, "published_excluded": True},
    "ledger": {"before": 540, "this_batch": 20, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 166 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def discovery(sym: str) -> bool:
    return int(hashlib.sha1(sym.encode()).hexdigest(), 16) % 2 == 0


def masks(C: pd.DataFrame, V: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Boolean event frames, one per pattern (True on the event day's close)."""
    R = C.pct_change(fill_method=None)
    vm60 = V.rolling(60, min_periods=40).median().shift(1)
    vm250 = V.rolling(250, min_periods=200).median().shift(1)
    vr = V / vm60
    spike = vr >= 5
    since = spike.astype(float).rolling(30, min_periods=1).max().shift(10).fillna(0) > 0   # a spike 10-30 sessions back
    hi252, lo252 = C.rolling(252, min_periods=200).max(), C.rolling(252, min_periods=200).min()
    v20, v5, v3, v60 = V.rolling(20).mean(), V.rolling(5).mean(), V.rolling(3).mean(), V.rolling(60).mean()
    up, dn = R > 0, R < 0
    vup, vdn = V.diff() > 0, V.diff() < 0
    def run5(x: pd.DataFrame) -> pd.DataFrame:
        return x.astype(float).rolling(5).sum() == 5
    sd20 = R.rolling(20).std()
    cv20 = V.rolling(20).std() / v20
    DV = C * V
    dv20 = DV.rolling(20).mean()
    rank = dv20.rank(axis=1, pct=True)
    def cross(level: float) -> pd.DataFrame:
        below = (C < level).astype(float).rolling(60).sum().shift(1) == 60
        return below & (C >= level)
    rc = cross(10) | cross(20) | cross(50) | cross(100)
    r3, r5, r60 = C / C.shift(3) - 1, C / C.shift(5) - 1, C / C.shift(60) - 1
    return {
        "vol_spike_up": spike & (R > 0.05),
        "vol_spike_down": spike & (R < -0.05),
        "vol_spike_flat": spike & (R.abs() < 0.01),
        "dryup_after_spike": since & (v5 < 0.5 * vm60),
        "quiet_52w_high": (C >= hi252) & (v20 < 0.8 * vm250),
        "loud_52w_low": (C <= lo252) & (vr >= 3),
        "up_streak_vol_rising": run5(up) & run5(vup),
        "down_streak_vol_rising": run5(dn) & run5(vup),
        "down_streak_vol_falling": run5(dn) & run5(vdn),
        "squeeze_quiet": (sd20 <= sd20.rolling(250, min_periods=200).min()) & (v20 <= v20.rolling(250, min_periods=200).quantile(0.2)),
        "volume_erratic": cv20 >= cv20.rolling(250, min_periods=200).quantile(0.9),
        "round_cross_up": rc,
        "five_dollar_cross": cross(5),
        "dv_rank_jump": (rank - rank.shift(60)) >= 0.5,
        "neglect": dv20 < 0.3 * DV.rolling(250, min_periods=200).median(),
        "crash_low_volume": (r3 < -0.2) & (v3 < 2 * vm60),
        "crash_high_volume": (r3 < -0.2) & (v3 >= 5 * vm60),
        "drift_no_volume": (r60 > 0.3) & (v60 < vm250),
        "snapback_50": C >= 1.5 * C.rolling(10).min(),
        "volume_leads_flat": (v5 >= 3 * vm60) & (r5.abs() < 0.02),
    }


def outcomes(M: pd.DataFrame, C: pd.DataFrame, ok: pd.DataFrame, spy: pd.Series, lo: str, hi: str) -> pd.DataFrame:
    """Event rows (date, symbol, excess 20-session return vs SPY), one per name per `gap` sessions."""
    h, gap = SPEC["hold"], SPEC["gap"]
    idx = C.index
    fwd = C.shift(-h) / C - 1
    sfwd = spy.reindex(idx).shift(-h) / spy.reindex(idx) - 1
    E = (M & ok).loc[lo:hi]
    rows = []
    for sym in E.columns:
        days = np.flatnonzero(E[sym].to_numpy())
        last = -10**9
        for i in days:
            if i - last < gap:
                continue
            last = i
            d = E.index[i]
            f = fwd.at[d, sym]
            if np.isfinite(f) and np.isfinite(sfwd.at[d]):
                rows.append((d, sym, f - sfwd.at[d]))
    return pd.DataFrame(rows, columns=["date", "symbol", "x"])


def stats(ev: pd.DataFrame) -> dict:
    if len(ev) < 3:
        return {"events": int(len(ev)), "mean_bp": None, "hit": None, "t_month": None, "months": 0}
    mo = ev.groupby(ev["date"].dt.to_period("M"))["x"].mean()
    t = float(mo.mean() / mo.std() * np.sqrt(len(mo))) if len(mo) > 2 and mo.std() > 0 else None
    return {"events": int(len(ev)), "mean_bp": round(float(ev["x"].mean()) * 1e4, 1), "hit": round(float((ev["x"] > 0).mean()), 3),
            "t_month": round(t, 2) if t is not None else None, "months": int(len(mo))}


def pick(table: dict) -> list[str]:
    f = SPEC["forward"]
    ok = [k for k, v in table.items() if k not in PUBLISHED and v["events"] >= f["min_events"] and v["t_month"] is not None
          and abs(v["t_month"]) >= f["min_abs_t"]]
    return sorted(ok, key=lambda k: -abs(table[k]["t_month"]))[: f["max"]]


def selftest() -> None:
    idx = pd.bdate_range("2016-01-01", periods=400)
    rng = np.random.default_rng(0)
    C = pd.DataFrame(100 * np.exp(np.cumsum(rng.normal(0, 0.01, (400, 4)), axis=0)), index=idx, columns=list("ABCD"))
    V = pd.DataFrame(1e5, index=idx, columns=C.columns)
    V.iloc[300, 0] = 1e6
    C.iloc[300:, 0] = C.iloc[299, 0] * 1.06
    M = masks(C, V)
    assert set(M) == set(PATTERNS) and M["vol_spike_up"].iloc[300, 0] and not M["vol_spike_up"].iloc[300, 1]
    assert not M["vol_spike_up"].iloc[301, 0]
    ok = pd.DataFrame(True, index=idx, columns=C.columns)
    spy = pd.Series(100.0, index=idx)
    E = pd.DataFrame(False, index=idx, columns=C.columns)
    E.iloc[[250, 255, 280], 1] = True                     # 255 falls inside the 20-session gap
    ev = outcomes(E, C, ok, spy, str(idx[0].date()), str(idx[-1].date()))
    assert len(ev) == 2 and abs(ev["x"].iloc[0] - (C.iloc[270, 1] / C.iloc[250, 1] - 1)) < 1e-12
    tab = {k: {"events": 500, "t_month": 0.0} for k in PATTERNS}
    tab["vol_spike_flat"]["t_month"], tab["vol_spike_up"]["t_month"], tab["snapback_50"]["t_month"] = -3.5, 9.0, 3.1
    assert pick(tab) == ["vol_spike_flat", "snapback_50"]
    assert isinstance(discovery("AAPL"), bool)
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/pattern_scan_batch166.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 166 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch166", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch166.json"
    if res_file.exists():
        sys.exit("batch 166 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "_pool.json"]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    prov = RG.provenance(Path(__file__), need, base=data)
    C, V = pd.read_pickle(clean / "close.pkl").sort_index(), pd.read_pickle(clean / "volume.pkl").sort_index()
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    cols = sorted(c for c in C.columns if c in kept and c in V.columns and discovery(c))
    hi = pd.Timestamp(SPEC["to"]) + pd.Timedelta(days=45)                   # room for the 20-session outcome only
    C, V = C.loc[:hi, cols], V.reindex(index=C.loc[:hi].index, columns=cols)
    f = SPEC["filters"]
    ok = (C >= f["min_price"]) & ((C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median() >= f["min_dollar_volume"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy.index = pd.to_datetime(spy.index).tz_localize(None) if getattr(spy.index, "tz", None) else pd.to_datetime(spy.index)
    M = masks(C, V)
    table = {k: {**stats(outcomes(m, C, ok, spy, SPEC["from"], SPEC["to"])), "published": PUBLISHED.get(k)} for k, m in M.items()}
    fwd = pick(table)
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": ledger_bar(),
           "names_discovery": len(cols), "window": [SPEC["from"], SPEC["to"]], "table": table, "forward_to_168": fwd,
           "forward_signs": {k: int(np.sign(table[k]["t_month"])) for k in fwd}, "provenance": prov}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch166", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 166: pattern discovery scan, 20 close/volume patterns, discovery half 2016-07..2021-12 (report only)")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "names_discovery", "window")}))
    for k, v in sorted(table.items(), key=lambda kv: -abs(kv[1]["t_month"] or 0)):
        print("PATTERN " + json.dumps({"name": k, **v}))
    print("FORWARD " + json.dumps({"to_batch168": fwd, "signs": res["forward_signs"]}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
