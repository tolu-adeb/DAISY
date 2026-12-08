"""NQ timing x VIX regime scan, walk-forward (report only, 0 trials). Dec 8 2026.

Lessons (docs/lessons-futures.md): the clock alone has no edge on NQ; the morning move carrying on to the close is the one
effect that holds. Published work finds intraday momentum stronger on high-volatility days (e.g. Gao, Han, Li and Zhou,
"Market intraday momentum", JFE 2018). This scan asks whether the VIX regime known the evening before decides when
that effect, or any half hour, works. Same machinery and rules as scripts/nq_timing_scan.py (walk-forward folds,
Bonferroni or top-20 selection, survive = selected 4/4 + check sign 4/4 + Stouffer t >= 2 + 5 of 7 years, sign-flip null).

Regimes from FRED closes of the trading day before each globex day (VIXCLS, VXVCLS = VIX3M), fixed published bands, no fit:
  calm VIX < 15 | normal 15-25 | stressed > 25 | backwardation VIX >= VIX3M | spike VIX >= 1.10x the day before
Maps per regime: A (46 half-hour buckets, NQ) and C (follow-through of the move since 09:30, 12 decision times, NQ):
5 x 58 = 290 cells. Survivors become counted rule trials (label "found by scan") and go to forward paper.

  cd ~/abg-next && .venv/bin/python scripts/nq_vix_scan.py fingerprint | fetch | run
  python scripts/nq_vix_scan.py selftest
Writes <data>/research/futures/nq_vix_scan.json and prints VIX_* lines. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fut_search_batch48 as F  # noqa: E402  (loader)
import fut_hours_batch50 as H  # noqa: E402  (minute arrays)
import fut_macro_batch75 as B75  # noqa: E402  (FRED csv reader)
import nq_timing_scan as S  # noqa: E402  (buckets, cells, folds: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"report": "nq_vix_scan", "market": "NQ", "since": "2020-01-02", "until": "2026-04-01", "fred": ["VIXCLS", "VXVCLS"],
        "regimes": {"calm": "vix < 15", "normal": "15 <= vix <= 25", "stressed": "vix > 25", "backwardation": "vix >= vix3m",
                    "spike": "vix >= 1.10 x previous close"},
        "folds": S.SPEC["folds"], "select_top": 20, "min_years_same_sign": 5, "forward_t": 2.0, "alpha": 0.05, "null_runs": 20,
        "report_only": True, "trials_added": 0}
LABELS, R0, RX = S.LABELS, S.R0, S.RX


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"NQ VIX scan fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def regimes(days: pd.DatetimeIndex, vix: pd.Series, vix3m: pd.Series) -> pd.DataFrame:
    """Flags per globex day from the last FRED close strictly before that day (known by the 18:00 reopen)."""
    v = vix.dropna().sort_index()
    v3 = vix3m.dropna().sort_index()
    prev = days - pd.Timedelta(days=1)
    x = v.reindex(v.index.union(prev)).ffill().reindex(prev).values
    x3 = v3.reindex(v3.index.union(prev)).ffill().reindex(prev).values
    vb = v.shift(1)
    xb = vb.reindex(vb.index.union(prev)).ffill().reindex(prev).values
    return pd.DataFrame({"calm": x < 15, "normal": (x >= 15) & (x <= 25), "stressed": x > 25, "backwardation": x >= x3,
                         "spike": x >= 1.10 * xb}, index=days)


def maps(b: pd.DataFrame, reg: pd.DataFrame) -> dict:
    out = {}
    r = b.iloc[:, R0:RX + 1]
    for k in reg.columns:
        m = reg[k].reindex(b.index).fillna(False).values.astype(bool)
        out[f"A_{k}"] = {c: S.cell(b[c][m]) for c in LABELS}
        out[f"C_{k}"] = {}
        for i in range(R0, RX):
            sig = r.loc[:, LABELS[R0]:LABELS[i]].sum(axis=1, min_count=1)
            resp = r.loc[:, LABELS[i + 1]:LABELS[RX]].sum(axis=1, min_count=1)
            out[f"C_{k}"][LABELS[i + 1]] = S.cell((np.sign(sig) * resp)[m])
    return out


def scan(b: pd.DataFrame, reg: pd.DataFrame) -> dict:
    """nq_timing_scan.scan's walk-forward with these maps (selection, checks and labels unchanged)."""
    folds, cells = [], {}
    for lo_, hi_ in SPEC["folds"]:
        lo, hi = pd.Timestamp(lo_), pd.Timestamp(hi_)
        disc, conf = maps(b[b.index < lo], reg), maps(b[(b.index >= lo) & (b.index < hi)], reg)
        n_cells = sum(len(v) for v in disc.values())
        bar = NormalDist().inv_cdf(1 - SPEC["alpha"] / (2 * n_cells))
        ranked = sorted(((abs(v["t"]), mp, k) for mp, cs in disc.items() for k, v in cs.items() if v["t"] is not None), reverse=True)
        top = {(mp, k) for _, mp, k in ranked[:SPEC["select_top"]]}
        for mp, cs in disc.items():
            for k, v in cs.items():
                w = conf[mp].get(k, {})
                r = cells.setdefault((mp, k), {"map": mp, "cell": k, "folds": []})
                r["folds"].append({"scan_t": v["t"], "check_t": w.get("t"), "check_bps": w.get("bps"), "check_n": w.get("n"),
                                   "selected": v["t"] is not None and (abs(v["t"]) >= bar or (mp, k) in top)})
        folds.append({"check": [lo_, hi_], "n_cells": n_cells, "bar": round(bar, 3)})
    years = sorted(set(b.index.year))
    yearly = {y: maps(b[b.index.year == y], reg) for y in years}
    rows = []
    for (mp, k), r in cells.items():
        f = r["folds"]
        sgn = np.sign(f[-1]["scan_t"] or 0)
        r["n_selected"] = sum(x["selected"] for x in f)
        r["n_check_same_sign"] = sum(1 for x in f if x["check_t"] is not None and x["scan_t"] is not None and np.sign(x["check_t"]) == np.sign(x["scan_t"]))
        r["forward_t"] = round(float(np.nansum([x["check_t"] for x in f if x["check_t"] is not None]) / np.sqrt(len(f))) * sgn, 2) if sgn else None
        r["years_same_sign"] = sum(1 for y in years if (t := yearly[y].get(mp, {}).get(k, {}).get("t")) is not None and np.sign(t) == sgn)
        r["survives"] = bool(sgn and r["n_selected"] == len(f) and r["n_check_same_sign"] == len(f)
                             and (r["forward_t"] or 0) >= SPEC["forward_t"] and r["years_same_sign"] >= SPEC["min_years_same_sign"])
        rows.append(r)
    rows.sort(key=lambda r: (-r["n_selected"], -(r["forward_t"] or -9)))
    return {"folds": folds, "n_cells": folds[-1]["n_cells"], "survivors": [r for r in rows if r["survives"]],
            "watch": [r for r in rows if not r["survives"] and r["n_selected"] >= 3][:20], "cells": rows,
            "regime_days": {k: int(reg[k].reindex(b.index).fillna(False).sum()) for k in reg.columns}}


def null_counts(b: pd.DataFrame, reg: pd.DataFrame) -> list[int]:
    rng = np.random.default_rng(20261208)
    return [len(scan(b * pd.DataFrame(rng.choice([-1.0, 1.0], size=b.shape), index=b.index, columns=b.columns), reg)["survivors"])
            for _ in range(SPEC["null_runs"])]


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run", "selftest"):
        sys.exit("usage: python scripts/nq_vix_scan.py fingerprint | fetch | run | selftest")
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
    files = {k: data / "research" / f"{k.lower()}.csv" for k in SPEC["fred"]}
    if argv[0] == "fetch":
        for k, f in files.items():
            f.parent.mkdir(parents=True, exist_ok=True)
            r = subprocess.run(["curl", "-sSfL", "-m", "60", "-o", str(f), f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={k}"], capture_output=True)
            if r.returncode or not f.exists():
                sys.exit(f"{k} download failed: nothing run")
            s = B75.load_fred(f)
            print(json.dumps({k: {"first": str(s.index.min().date()), "last": str(s.index.max().date()), "n": int(s.notna().sum())}}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'NQ VIX scan fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    vix, v3 = (B75.load_fred(files[k]) for k in SPEC["fred"])
    st, cut = pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["until"])
    days = {k: v for k, v in H.day_arrays(F.load_fut(F.fut_root(), "NQ", SPEC["since"], SPEC["until"])).items() if st <= k < cut}
    b = S.bucket_returns(days)
    reg = regimes(b.index, vix[vix.index < cut], v3[v3.index < cut])
    rep = {**scan(b, reg), "fingerprint": fingerprint(), "labels": LABELS}
    rep["null_survivors"] = null_counts(b, reg)
    out = data / "research" / "futures"
    out.mkdir(parents=True, exist_ok=True)
    (out / "nq_vix_scan.json").write_text(json.dumps(rep, indent=1, default=str))
    print("VIX_SUMMARY " + json.dumps({"folds": rep["folds"], "n_cells": rep["n_cells"], "regime_days": rep["regime_days"],
                                       "survivors": len(rep["survivors"]), "null_survivors_mean": round(float(np.mean(rep["null_survivors"])), 2),
                                       "null_survivors_max": max(rep["null_survivors"]), "watch": len(rep["watch"])}))
    slim = lambda r: {k: r[k] for k in ("map", "cell", "n_selected", "n_check_same_sign", "forward_t", "years_same_sign")} | {
        "scan_t": [x["scan_t"] for x in r["folds"]], "check_t": [x["check_t"] for x in r["folds"]], "check_bps": [x["check_bps"] for x in r["folds"]]}
    print("VIX_SURVIVORS " + json.dumps([slim(r) for r in rep["survivors"]], default=str))
    print("VIX_WATCH " + json.dumps([slim(r) for r in rep["watch"]], default=str))
    grid = {}
    for r in rep["cells"]:
        grid.setdefault(r["map"], {})[r["cell"]] = [r["folds"][-1]["scan_t"], r["forward_t"], r["n_selected"]]
    for mp, g in grid.items():
        print(f"VIX_GRID_{mp} " + json.dumps(g))


def selftest() -> None:
    rng = np.random.default_rng(11)
    days, vix = {}, {}
    level = 18.0
    for d in pd.bdate_range("2020-01-02", "2026-03-31"):
        level = float(np.clip(level * np.exp(rng.normal(0, 0.08)), 10, 60))
        vix[d] = level
        mm = np.arange(S.T0, 17 * 60)
        r = rng.normal(0, 3e-4, len(mm))
        prev = vix.get(d - pd.offsets.BDay(1), 18.0)
        if prev > 25:                                                    # stressed days: the morning move carries on strongly
            am = r[(mm >= S.MIN("09:30")) & (mm < S.MIN("11:00"))].sum()
            r[(mm >= S.MIN("11:00")) & (mm <= S.MIN("15:59"))] += np.sign(am) * 1e-4
        c = 15000 * np.exp(np.cumsum(r))
        days[d] = {"mm": mm, "o": np.r_[15000.0, c[:-1]], "c": c}
    v = pd.Series(vix)
    b = S.bucket_returns(days)
    reg = regimes(b.index, v, v * 1.05)
    d0 = b.index[10]
    assert reg.at[d0, "stressed"] == (v[v.index < d0].iloc[-1] > 25)             # uses the close before the day, not the day's own
    rep = scan(b, reg)
    surv = {(r["map"], r["cell"]) for r in rep["survivors"]}
    assert ("C_stressed", "11:00") in surv, [(r["map"], r["cell"], r["forward_t"]) for r in rep["cells"][:5]]
    for d in days:
        days[d]["c"] = days[d]["o"][0] * np.exp(np.cumsum(rng.normal(0, 3e-4, len(days[d]["mm"]))))
        days[d]["o"] = np.r_[days[d]["o"][0], days[d]["c"][:-1]]
    null = scan(S.bucket_returns(days), reg)
    print(json.dumps({"n_cells": rep["n_cells"], "survivors": sorted(surv)[:6], "null_survivors": len(null["survivors"]), "regime_days": rep["regime_days"]}))
    assert len(null["survivors"]) <= 1
    print("selftest ok")


if __name__ == "__main__":
    main()
