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
Discovery = sessions 2020-01-02 .. 2023-12-29; confirmation = 2024-01-02 .. 2026-03-31, which the scan's choices never
see. A cell "stands out" when its discovery |t| reaches the Bonferroni bar for all cells scanned (two-sided 5%); the
top 10 by discovery |t| are listed with their confirmation t whatever it is. A cell "confirms" when the confirmation
mean has the same sign with t >= 2. Rules built from confirmed cells are new counted trials, labelled "found by scan".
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
        "confirm_from": "2024-01-01", "bucket_min": 30, "first": "18:00", "n_buckets": 46, "big_bucket_pctile": 0.9,
        "big_day_pct": 0.015, "confirm_t": 2.0, "alpha": 0.05, "top_n": 10, "report_only": True, "trials_added": 0}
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


def scan(nq: pd.DataFrame, es: pd.DataFrame | None, release: set) -> dict:
    cut = pd.Timestamp(SPEC["confirm_from"])
    d, c = nq[nq.index < cut], nq[nq.index >= cut]
    de, ce = (None, None) if es is None else (es[es.index < cut], es[es.index >= cut])
    thr = d.abs().quantile(SPEC["big_bucket_pctile"])
    disc, conf = maps(d, de, release), maps(c, ce, release)
    disc["D"], conf["D"] = map_d(d, thr), map_d(c, thr)
    n_cells = sum(len(v) for v in disc.values())
    bar = NormalDist().inv_cdf(1 - SPEC["alpha"] / (2 * n_cells))
    rows = []
    for mp, cells in disc.items():
        for k, v in cells.items():
            if v["t"] is None:
                continue
            w = conf[mp].get(k, {})
            ok = w.get("t") is not None and np.sign(w["t"]) == np.sign(v["t"]) and abs(w["t"]) >= SPEC["confirm_t"]
            rows.append({"map": mp, "cell": k, "disc_bps": v["bps"], "disc_t": v["t"], "disc_hit": v["hit"], "n": v["n"],
                         "conf_bps": w.get("bps"), "conf_t": w.get("t"), "conf_hit": w.get("hit"), "conf_n": w.get("n"),
                         "stands_out": abs(v["t"]) >= bar, "confirms": bool(ok)})
    rows.sort(key=lambda r: -abs(r["disc_t"]))
    return {"n_cells": n_cells, "bonferroni_t": round(bar, 3), "discovery_sessions": len(d), "confirm_sessions": len(c),
            "stand_out": [r for r in rows if r["stands_out"]], "top": rows[:SPEC["top_n"]],
            "confirmed": [r for r in rows if r["confirms"] and (r["stands_out"] or r in rows[:SPEC["top_n"]])],
            "confirmed_any": sum(r["confirms"] for r in rows), "expected_by_chance": round(len(rows) * 0.0228, 1),
            "disc": disc, "conf": conf}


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
    out = data / "research" / "futures"
    out.mkdir(parents=True, exist_ok=True)
    (out / "nq_timing_scan.json").write_text(json.dumps(rep, indent=1, default=str))
    print("SCAN_SUMMARY " + json.dumps({k: rep[k] for k in ("n_cells", "bonferroni_t", "discovery_sessions", "confirm_sessions",
                                                             "confirmed_any", "expected_by_chance", "news_file")}))
    for k in ("stand_out", "top", "confirmed"):
        print(f"SCAN_{k.upper()} " + json.dumps(rep[k], default=str))
    for part in ("disc", "conf"):                                     # compact t / bps grids for the heatmaps
        for mp, cells in rep[part].items():
            print(f"SCAN_{part.upper()}_{mp} " + json.dumps({k: [v["t"], v["bps"]] for k, v in cells.items()}))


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
    top = {(r["map"], r["cell"]) for r in rep["stand_out"]}
    assert ("B", "Fri|14:00") in top and ("A_NQ", "10:00") in top, rep["top"][:5]
    assert any(r["cell"] == "Fri|14:00" and r["confirms"] for r in rep["confirmed"])
    for d in days:                                                       # no planted effect: nothing should stand out
        days[d]["c"] = days[d]["o"][0] * np.exp(np.cumsum(rng.normal(0, 3e-4, len(days[d]["mm"]))))
        days[d]["o"] = np.r_[days[d]["o"][0], days[d]["c"][:-1]]
    null = scan(bucket_returns(days), None, set())
    assert len(null["stand_out"]) <= 1, null["stand_out"]
    print(json.dumps({"n_cells": rep["n_cells"], "bar": rep["bonferroni_t"], "stand_out": [(r["map"], r["cell"], r["disc_t"], r["conf_t"]) for r in rep["stand_out"]][:8],
                      "confirmed_any": rep["confirmed_any"], "expected": rep["expected_by_chance"],
                      "null_stand_out": len(null["stand_out"]), "null_confirmed_any": null["confirmed_any"]}))
    print("selftest ok")


if __name__ == "__main__":
    main()
