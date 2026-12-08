"""NQ/ES timing pattern scan (report only, 0 trials; Toluwani Dec 8 2026: "when looking for timing strategies look for
patterns in the Data").

Splits every globex day (18:00-16:59 New York) into 46 half-hour buckets and measures, on 1-minute closes of the front
month, the return of each bucket (bucket-end price over the previous bucket-end price). Six maps, every cell counted:
  A  time of day: mean return, t, hit rate per bucket, NQ and ES                                 (2 x 46 cells)
  B  weekday x time of day, NQ                                                                    (5 x 46 cells)
  C  follow-through, NQ and ES: deciding at the end of each regular-hours bucket (10:00 .. 15:30),
     the move since 09:30 times the move from there to 15:59 (positive = the day's move carries on)  (2 x 12 cells)
  D  after a big half hour, NQ: previous bucket's size in its top 10% (threshold from the discovery
     years), next bucket signed by the previous one (positive = momentum, negative = reversal)     (45 cells)
  E  release days vs other days, NQ (batch 74's definition): difference in bucket mean            (46 cells)
  F  after a big regular session (|09:30-15:59| >= 1.5%), NQ: next day's buckets signed by it      (46 cells)
Walk-forward (Toluwani chose rolling checks, Dec 8 2026): four folds, each scanning every session before its check
year and checking that year untouched: scan 2020-21 -> check 2022; 2020-22 -> 2023; 2020-23 -> 2024; 2020-24 -> 2025 to
2026-03-31. In each fold a cell is "selected" when its scan |t| reaches the Bonferroni bar for all cells (two-sided 5%)
or it is among the 20 largest |t|. A pattern SURVIVES only if it is selected in all four folds, its check-year mean has
the scan's sign in all four, the four check years together give t >= 2 (Stouffer), and its calendar-year means have that
sign in at least 5 of the 7 years. Each cell carries a plausible-cause tag where one is known (open, close, release
times, FOMC, Europe open, globex reopen); a survivor without one is labelled "no known cause". Chance control: the
whole walk-forward is re-run 20 times on the same data with every half-hour return's sign flipped at random (keeps the
volatility, kills every pattern); the survivor count means something only if it clearly beats that null's count. Survivors become rule
trials (counted, labelled "found by scan, walk-forward checked") and go on the nightly futures paper track.
No book, no ledger row. The exam window (2026-04-01 on) is not read.

  cd ~/abg-next && .venv/bin/python scripts/nq_timing_scan.py fingerprint | run
  python scripts/nq_timing_scan.py selftest
Writes <data>/research/futures/nq_timing_scan.json and prints SCAN_* lines. Research, not advice.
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
import fut_search_batch48 as F  # noqa: E402  (loader)
import fut_hours_batch50 as H  # noqa: E402  (minute arrays)
import fut_inputs_batch74 as B74  # noqa: E402  (release-day definition)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"report": "nq_timing_scan", "markets": ["NQ", "ES"], "since": "2020-01-02", "until": "2026-04-01",
        "folds": [["2022-01-01", "2023-01-01"], ["2023-01-01", "2024-01-01"], ["2024-01-01", "2025-01-01"], ["2025-01-01", "2026-04-01"]],
        "select_top": 20, "min_years_same_sign": 5, "null_runs": 20, "bucket_min": 30, "first": "18:00", "n_buckets": 46, "big_bucket_pctile": 0.9,
        "big_day_pct": 0.015, "forward_t": 2.0, "alpha": 0.05,
        "causes": {"18:00": "globex reopen", "03:00": "Europe open", "08:30": "08:30 releases", "09:30": "cash open",
                   "10:00": "10:00 releases / first half hour", "14:00": "FOMC 14:00", "15:30": "close and imbalances",
                   "16:00": "cash close"}, "report_only": True, "trials_added": 0}
MIN = H.MIN
T0, NB, BM = MIN(SPEC["first"]), SPEC["n_buckets"], SPEC["bucket_min"]
EDGES = [T0 + BM * (k + 1) - 1 for k in range(NB)]                          # last minute of each bucket
LABELS = [f"{((T0 + BM * k) // 60) % 24:02d}:{(T0 + BM * k) % 60:02d}" for k in range(NB)]
R0, RX = LABELS.index("09:30"), LABELS.index("15:30")                       # regular-hours buckets R0..RX


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"NQ timing scan fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def bucket_returns(days: dict) -> pd.DataFrame:
    """Rows = globex days, columns = 46 bucket returns; NaN where a bucket end has no bar in its own bucket."""
    out = {}
    for day, a in days.items():
        mm, c = a["mm"], a["c"]
        if not len(mm):
            continue
        idx = np.searchsorted(mm, EDGES, side="right") - 1
        px = np.where((idx >= 0) & (mm[np.clip(idx, 0, None)] > np.array(EDGES) - BM), c[np.clip(idx, 0, None)], np.nan)
        prev = np.r_[a["o"][0] if mm[0] < T0 + BM else np.nan, px[:-1]]
        out[day] = px / prev - 1
    return pd.DataFrame.from_dict(out, orient="index", columns=LABELS).sort_index()


def cell(x) -> dict:
    x = pd.Series(x, dtype=float).dropna()
    n = len(x)
    if n < 30 or x.std() == 0:
        return {"n": n, "bps": None, "t": None, "hit": None}
    return {"n": n, "bps": round(float(x.mean() * 1e4), 2), "t": round(float(x.mean() / (x.std() / np.sqrt(n))), 2),
            "hit": round(float((x > 0).mean()), 3)}


def maps(b: pd.DataFrame, es: pd.DataFrame | None, release: set) -> dict:
    """All six maps on one sample; each value is {cell name: cell()}."""
    out = {"A_NQ": {k: cell(b[k]) for k in LABELS}}
    if es is not None:
        out["A_ES"] = {k: cell(es[k]) for k in LABELS}
    wd = b.index.weekday
    out["B"] = {f"{d}|{k}": cell(b[k][wd == i]) for i, d in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri"]) for k in LABELS}
    for mk, x in (("NQ", b), ("ES", es)):
        if x is None:
            continue
        r = x.iloc[:, R0:RX + 1]
        out[f"C_{mk}"] = {}
        for i in range(R0, RX):
            sig = r.loc[:, LABELS[R0]:LABELS[i]].sum(axis=1, min_count=1)
            resp = r.loc[:, LABELS[i + 1]:LABELS[RX]].sum(axis=1, min_count=1)
            out[f"C_{mk}"][LABELS[i + 1]] = cell(np.sign(sig) * resp)                   # named by the decision time
    out["E"] = {}
    rel = np.array([d.normalize() in release for d in b.index])
    for k in LABELS:
        a_, o_ = b[k][rel].dropna(), b[k][~rel].dropna()
        se = np.sqrt(a_.var() / max(len(a_), 1) + o_.var() / max(len(o_), 1)) if len(a_) > 30 else np.nan
        out["E"][k] = {"n": int(len(a_)), "bps": round(float((a_.mean() - o_.mean()) * 1e4), 2) if len(a_) > 30 else None,
                       "t": round(float((a_.mean() - o_.mean()) / se), 2) if len(a_) > 30 and se > 0 else None, "hit": None}
    day = b.iloc[:, R0:RX + 1].sum(axis=1, min_count=1).shift(1)
    big = day.abs() >= SPEC["big_day_pct"]
    out["F"] = {k: cell((np.sign(day) * b[k])[big]) for k in LABELS}
    return out


def map_d(b: pd.DataFrame, thr: pd.Series) -> dict:
    """D: next bucket signed by a big previous bucket (threshold per bucket, fixed from discovery)."""
    o = {}
    for j in range(1, NB):
        p, k = LABELS[j - 1], LABELS[j]
        m = b[p].abs() >= thr[p]
        o[k] = cell((np.sign(b[p]) * b[k])[m])
    return o


def one_fold(nq: pd.DataFrame, es: pd.DataFrame | None, release: set, lo: pd.Timestamp, hi: pd.Timestamp) -> tuple[dict, dict]:
    """Scan maps on sessions before lo, check maps on [lo, hi); the big-bucket threshold comes from the scan part."""
    d, c = nq[nq.index < lo], nq[(nq.index >= lo) & (nq.index < hi)]
    de, ce = (None, None) if es is None else (es[es.index < lo], es[(es.index >= lo) & (es.index < hi)])
    thr = d.abs().quantile(SPEC["big_bucket_pctile"])
    disc, conf = maps(d, de, release), maps(c, ce, release)
    disc["D"], conf["D"] = map_d(d, thr), map_d(c, thr)
    return disc, conf


def cause(mp: str, k: str) -> str | None:
    t = k.split("|")[-1]
    if mp.startswith("C_"):
        return "follow-through of the day's move"
    return SPEC["causes"].get(t) or ("08:30 releases" if mp == "E" and t in ("08:00", "08:30") else None)


def scan(nq: pd.DataFrame, es: pd.DataFrame | None, release: set) -> dict:
    folds, cells = [], {}
    for lo_, hi_ in SPEC["folds"]:
        disc, conf = one_fold(nq, es, release, pd.Timestamp(lo_), pd.Timestamp(hi_))
        n_cells = sum(len(v) for v in disc.values())
        bar = NormalDist().inv_cdf(1 - SPEC["alpha"] / (2 * n_cells))
        ranked = sorted(((abs(v["t"]), mp, k) for mp, cs in disc.items() for k, v in cs.items() if v["t"] is not None), reverse=True)
        top = {(mp, k) for _, mp, k in ranked[:SPEC["select_top"]]}
        for mp, cs in disc.items():
            for k, v in cs.items():
                w = conf[mp].get(k, {})
                r = cells.setdefault((mp, k), {"map": mp, "cell": k, "cause": cause(mp, k), "folds": []})
                r["folds"].append({"scan_t": v["t"], "scan_bps": v["bps"], "check_t": w.get("t"), "check_bps": w.get("bps"),
                                   "check_n": w.get("n"), "selected": v["t"] is not None and (abs(v["t"]) >= bar or (mp, k) in top)})
        folds.append({"check": [lo_, hi_], "scan_sessions": int((nq.index < pd.Timestamp(lo_)).sum()), "n_cells": n_cells, "bar": round(bar, 3)})
    years = sorted(set(nq.index.year))
    yearly = {y: maps(nq[nq.index.year == y], None if es is None else es[es.index.year == y], release) for y in years}
    for y, m in yearly.items():
        m["D"] = map_d(nq[nq.index.year == y], nq.abs().quantile(SPEC["big_bucket_pctile"]))   # shortcut: full-sample threshold for the year split only
    rows = []
    for (mp, k), r in cells.items():
        f = r["folds"]
        sgn = np.sign(f[-1]["scan_t"] or 0)
        ct = [x["check_t"] for x in f]
        r["n_selected"] = sum(x["selected"] for x in f)
        r["n_check_same_sign"] = sum(1 for x in f if x["check_t"] is not None and x["scan_t"] is not None and np.sign(x["check_t"]) == np.sign(x["scan_t"]))
        r["forward_t"] = round(float(np.nansum([c for c in ct if c is not None]) / np.sqrt(len(f))) * sgn, 2) if sgn else None
        ys = [yearly[y].get(mp, {}).get(k, {}).get("t") for y in years]
        r["years_same_sign"] = sum(1 for t in ys if t is not None and np.sign(t) == sgn)
        r["survives"] = bool(sgn and r["n_selected"] == len(f) and r["n_check_same_sign"] == len(f)
                             and (r["forward_t"] or 0) >= SPEC["forward_t"] and r["years_same_sign"] >= SPEC["min_years_same_sign"])
        r["label"] = None if not r["survives"] else ("found by scan, walk-forward checked" + ("" if r["cause"] else "; no known cause"))
        rows.append(r)
    rows.sort(key=lambda r: (-r["n_selected"], -(r["forward_t"] or -9)))
    return {"folds": folds, "n_cells": folds[-1]["n_cells"], "survivors": [r for r in rows if r["survives"]],
            "watch": [r for r in rows if not r["survives"] and r["n_selected"] >= 3][:20], "cells": rows, "years": years}


def null_counts(nq: pd.DataFrame, es: pd.DataFrame | None, release: set) -> list[int]:
    """Survivor counts with each bucket return's sign flipped at random (same flips for NQ and ES)."""
    rng = np.random.default_rng(20261208)
    out = []
    for _ in range(SPEC["null_runs"]):
        f = pd.DataFrame(rng.choice([-1.0, 1.0], size=nq.shape), index=nq.index, columns=nq.columns)
        out.append(len(scan(nq * f, None if es is None else es * f.reindex(es.index).fillna(1.0), release)["survivors"]))
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/nq_timing_scan.py fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'NQ timing scan fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    root = F.fut_root()
    nf = root / "news_calendar.csv"
    release = B74.release_days(pd.read_csv(nf)) if nf.exists() else set()
    st, cut = pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["until"])
    br = {}
    for mk in SPEC["markets"]:
        days = {k: v for k, v in H.day_arrays(F.load_fut(root, mk, SPEC["since"], SPEC["until"])).items() if st <= k < cut}
        br[mk] = bucket_returns(days)
    rep = {**scan(br["NQ"], br.get("ES"), release), "news_file": nf.exists(), "fingerprint": fingerprint(), "labels": LABELS}
    rep["null_survivors"] = null_counts(br["NQ"], br.get("ES"), release)
    out = data / "research" / "futures"
    out.mkdir(parents=True, exist_ok=True)
    (out / "nq_timing_scan.json").write_text(json.dumps(rep, indent=1, default=str))
    print("SCAN_SUMMARY " + json.dumps({"folds": rep["folds"], "n_cells": rep["n_cells"], "survivors": len(rep["survivors"]),
                                         "null_survivors_mean": round(float(np.mean(rep["null_survivors"])), 2), "null_survivors_max": max(rep["null_survivors"]),
                                         "watch": len(rep["watch"]), "news_file": rep["news_file"]}))
    slim = lambda r: {k: r[k] for k in ("map", "cell", "cause", "n_selected", "n_check_same_sign", "forward_t", "years_same_sign", "label")} | {
        "scan_t": [x["scan_t"] for x in r["folds"]], "check_t": [x["check_t"] for x in r["folds"]], "check_bps": [x["check_bps"] for x in r["folds"]]}
    print("SCAN_SURVIVORS " + json.dumps([slim(r) for r in rep["survivors"]], default=str))
    print("SCAN_WATCH " + json.dumps([slim(r) for r in rep["watch"]], default=str))
    grid = {}
    for r in rep["cells"]:                                            # compact grid for the heatmaps: last scan t, forward t, folds selected
        grid.setdefault(r["map"], {})[r["cell"]] = [r["folds"][-1]["scan_t"], r["forward_t"], r["n_selected"]]
    for mp, g in grid.items():
        print(f"SCAN_GRID_{mp} " + json.dumps(g))


def selftest() -> None:
    rng = np.random.default_rng(7)
    days = {}
    for d in pd.bdate_range("2020-01-02", "2026-03-31"):
        mm = np.arange(T0, 17 * 60)
        r = rng.normal(0, 3e-4, len(mm))
        r[(mm >= MIN("10:00")) & (mm < MIN("10:30"))] += 1e-4                  # 10:00 bucket drifts up ~30 bps
        if d.weekday() == 4:
            r[(mm >= MIN("14:00")) & (mm < MIN("14:30"))] -= 3e-4             # Friday 14:00 falls ~90 bps
        c = 15000 * np.exp(np.cumsum(r))
        days[d] = {"mm": mm, "o": np.r_[15000.0, c[:-1]], "c": c}
    b = bucket_returns(days)
    assert b.shape[1] == NB and LABELS[0] == "18:00" and LABELS[-1] == "16:30" and LABELS[R0] == "09:30"
    a = days[pd.Timestamp("2020-01-02")]
    assert abs((1 + b.iloc[0].fillna(0)).prod() - a["c"][-1] / a["o"][0]) < 1e-9      # buckets chain to the day's move
    rep = scan(b, None, set())
    surv = {(r["map"], r["cell"]) for r in rep["survivors"]}
    assert ("B", "Fri|14:00") in surv and ("A_NQ", "10:00") in surv, [(r["map"], r["cell"]) for r in rep["cells"][:5]]
    assert len(rep["folds"]) == 4 and rep["folds"][0]["scan_sessions"] < rep["folds"][-1]["scan_sessions"]
    for d in days:                                                       # no planted effect: nothing should survive
        days[d]["c"] = days[d]["o"][0] * np.exp(np.cumsum(rng.normal(0, 3e-4, len(days[d]["mm"]))))
        days[d]["o"] = np.r_[days[d]["o"][0], days[d]["c"][:-1]]
    null = scan(bucket_returns(days), None, set())
    assert not null["survivors"], [(r["map"], r["cell"]) for r in null["survivors"]]
    print(json.dumps({"n_cells": rep["n_cells"], "survivors": sorted(surv)[:8], "null_survivors": len(null["survivors"]), "null_watch": len(null["watch"])}))
    print("selftest ok")


if __name__ == "__main__":
    main()
