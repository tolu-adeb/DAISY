"""Drop limit report: every stored result re-graded with the worst-drop limit at -20% (today), -25% and -35%, and the
size each limit allows for the books that pass (server, report only, 0 trials). The before/after the project rules ask
for before a rule change; Toluwani decides the rule after seeing it (his yes to the forecaster plan, Dec 23 2026).

Written before the run:
- A limit L moves every drop guard the scorer uses together: the 2020-on historical worst drop (PF rule), the
  2008/2020/2022 crash windows, the bootstrap median worst drop (>= L) and the bootstrap worst-5% drop (>= L - 10 points,
  today -20% / -30%). Results stored before the bootstrap rule (no dd_boot_* keys) are graded on the historical drops only.
  Significance (v32_significant, each batch's own bar), Sharpe 1.2, monthly PF >= 2 and above SPY's, return above SPY's:
  unchanged. Hindsight / variant tags carry over.
- Size each limit allows: for every result that passes at some limit at 1x, its stored daily series
  (<batch>_<book>.csv, column ret) since 2020-01-02 is scaled on its excess return (rf + k x (r - rf), T-bill from
  research/dtb3.csv), k on a 0.25 grid from 0.25 to 6. The allowed size is the largest k whose historical worst drop,
  bootstrap median and bootstrap worst 5% (500 stationary block-bootstrap paths, mean block 21, seed 7, the same draws for
  every k) all sit inside L's marks. Reported at that size: return a year, average and median month, Sharpe, the three
  drops. Leverage costs beyond the T-bill (financing spread, borrow on a bigger short book) are not modelled: an upper
  bound. Crash windows before 2020 are not re-checked at size (series start 2016 for most books).

  cd ~/abg-next && .venv/bin/python scripts/drop_limit_report.py fingerprint | run | selftest   (or the batch runner)
Writes research/books/drop_limit_report.json and drop_limit_report.csv. Research, not advice.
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
DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"report": "drop_limit_report", "limits": [-0.20, -0.25, -0.35], "p95_gap": 0.10, "from": "2020-01-02",
        "k_grid": [0.25, 6.0, 0.25], "paths": 500, "block": 21, "seed": 7, "pf_min": 2.0, "goal": 1.2,
        "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Drop limit fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def drops_ok(hist, med, p95, lim: float) -> bool:
    """The drop marks at limit L; a missing bootstrap figure is not judged (results stored before that rule)."""
    return hist is not None and hist >= lim and (med is None or med >= lim) and (p95 is None or p95 >= lim - SPEC["p95_gap"])


def passes(sc: dict, lim: float) -> bool:
    ch = sc.get("checks") or {}
    crash = sc.get("crash_dd") or {}
    rs = sc.get("recent_wf_sharpe") or -9
    pfm, spf, cg, scg = (sc.get(k) for k in ("pf_monthly_recent", "spy_pf_monthly_recent", "recent_cagr", "spy_recent_cagr"))
    pf_ok = None not in (pfm, spf, cg, scg) and pfm >= SPEC["pf_min"] and pfm > spf and cg > scg
    crash_ok = all(v is None or v >= lim for v in crash.values())
    return bool(ch.get("recent_t") and ch.get("beats_spy_recent") and ch.get("full_sharpe") and crash_ok and sc.get("v32_significant")
                and rs >= SPEC["goal"] and pf_ok and drops_ok(sc.get("recent_max_dd"), sc.get("dd_boot_median"), sc.get("dd_boot_p95"), lim))


def tag(t: str) -> str:
    m = re.search(r"\(([^)]*)\)\s*$", t or "")
    return f" ({m.group(1)})" if m else ""


def walk(x, path=()):
    if isinstance(x, dict):
        yield path, x
        for k, v in x.items():
            yield from walk(v, path + (str(k),))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from walk(v, path + (str(i),))


def boot_idx(T: int, n: int, block: int, rng) -> np.ndarray:
    """Stationary block bootstrap row indices (geometric blocks, mean `block`), as review_rules_report.boot draws them."""
    out = np.empty((n, T), dtype=int)
    for i in range(n):
        t = 0
        while t < T:
            s, L = rng.integers(T), rng.geometric(1 / block)
            seg = (np.arange(s, s + L) % T)[: T - t]
            out[i, t:t + len(seg)] = seg
            t += len(seg)
    return out


def worst(paths: np.ndarray) -> np.ndarray:
    eq = np.cumprod(1 + paths, axis=1)
    return (eq / np.maximum.accumulate(eq, axis=1) - 1).min(axis=1)


def sized(r: pd.Series, rf: pd.Series, idx: np.ndarray) -> list[dict]:
    """Drops and returns at every k of the grid (same bootstrap draws for every k)."""
    ex = (r - rf).to_numpy()
    rfm = float(rf.mean())
    a, b, st = SPEC["k_grid"]
    out = []
    for k in np.arange(a, b + 1e-9, st):
        rk = rf + k * (r - rf)
        bd = worst(k * ex[idx] + rfm)
        eq = (1 + rk).cumprod()
        mo = (1 + rk).groupby(rk.index.to_period("M")).prod() - 1
        out.append({"k": round(float(k), 2), "hist_dd": round(float((eq / eq.cummax() - 1).min()), 4), "boot_median": round(float(np.median(bd)), 4),
                    "boot_p95": round(float(np.percentile(bd, 5)), 4), "ret_pa": round(float(eq.iloc[-1] ** (252 / len(rk)) - 1), 4),
                    "avg_month": round(float(mo.mean()), 4), "median_month": round(float(mo.median()), 4),
                    "sharpe": round(float((rk - rf).mean() / (rk - rf).std() * np.sqrt(252)), 3) if (rk - rf).std() > 0 else None})
    return out


def allowed(grid: list[dict], lim: float) -> dict | None:
    """The largest k on the grid inside L's drop marks (drops deepen with k, so the first miss ends the scan)."""
    best = None
    for g in grid:
        if not drops_ok(g["hist_dd"], g["boot_median"], g["boot_p95"], lim):
            break
        best = g
    return best


def selftest() -> None:
    sc = {"checks": {"recent_t": True, "beats_spy_recent": True, "full_sharpe": True}, "v32_significant": True, "recent_wf_sharpe": 1.9,
          "pf_monthly_recent": 4.0, "spy_pf_monthly_recent": 1.8, "recent_cagr": 0.4, "spy_recent_cagr": 0.14, "recent_max_dd": -0.22,
          "dd_boot_median": -0.18, "dd_boot_p95": -0.31, "crash_dd": {"covid_2020": -0.1}}
    assert not passes(sc, -0.20) and passes(sc, -0.25) and passes(sc, -0.35)
    assert not passes({**sc, "dd_boot_p95": -0.36}, -0.25) and passes({**sc, "dd_boot_p95": -0.36}, -0.35)
    assert not passes({**sc, "crash_dd": {"x": -0.30}}, -0.25) and passes({**sc, "crash_dd": {"x": -0.30}}, -0.35)
    assert passes({**sc, "dd_boot_median": None, "dd_boot_p95": None}, -0.25)          # stored before the bootstrap rule
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2020-01-02", periods=1500)
    rf = pd.Series(0.0001, idx)
    r = rf + pd.Series(rng.normal(0.0005, 0.006, len(idx)), idx)
    g = sized(r, rf, boot_idx(len(r), 200, 21, np.random.default_rng(7)))
    assert all(g[i + 1]["hist_dd"] <= g[i]["hist_dd"] + 1e-12 for i in range(len(g) - 1))      # deeper with size
    assert abs(g[3]["sharpe"] - g[0]["sharpe"]) < 1e-6                                           # Sharpe does not move with size
    a20, a35 = allowed(g, -0.20), allowed(g, -0.35)
    assert a20 and a35 and a35["k"] > a20["k"] and a35["ret_pa"] > a20["ret_pa"]
    assert drops_ok(a35["hist_dd"], a35["boot_median"], a35["boot_p95"], -0.35)
    assert allowed([{"hist_dd": -0.5, "boot_median": -0.5, "boot_p95": -0.6, "k": 0.25}], -0.2) is None
    assert tag("passes (hindsight)") == " (hindsight)" and tag("kept") == ""
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/drop_limit_report.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered(), "report_only": True}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    from overlay_test import tbill
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Drop limit fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = data / "research" / "books"
    rf_all = tbill(data / "research" / "dtb3.csv") / 252
    L = SPEC["limits"]
    rows, seen = [], set()
    for p in sorted(folder.glob("batch*.json")):
        try:
            res = json.loads(p.read_text())
        except Exception:                                       # noqa: BLE001
            continue
        for path, d in walk(res):
            if "tier_v33" not in d or "checks" not in d or not path or (p.stem, path[-1]) in seen:
                continue
            seen.add((p.stem, path[-1]))
            t = str(d["tier_v33"])
            row = {"batch": p.stem, "book": path[-1], "stored_tier": t, "recent_wf_sharpe": d.get("recent_wf_sharpe"), "recent_cagr": d.get("recent_cagr"),
                   "recent_max_dd": d.get("recent_max_dd"), "dd_boot_median": d.get("dd_boot_median"), "dd_boot_p95": d.get("dd_boot_p95"),
                   "worst_crash_dd": min([v for v in (d.get("crash_dd") or {}).values() if v is not None], default=None), "tag": tag(t).strip(" ()")}
            for lim in L:
                row[f"pass_{int(-lim * 100)}"] = passes(d, lim)
            if any(row[f"pass_{int(-x * 100)}"] for x in L):
                f = folder / f"{p.stem}_{path[-1]}.csv"
                r = pd.read_csv(f, index_col=0, parse_dates=True)["ret"].astype(float).loc[SPEC["from"]:].dropna() if f.exists() else pd.Series(dtype=float)
                r = r[~r.index.duplicated()]
                if len(r) > 250:
                    rf = rf_all.reindex(r.index).ffill().fillna(0.0)
                    grid = sized(r, rf, boot_idx(len(r), SPEC["paths"], SPEC["block"], np.random.default_rng(SPEC["seed"])))
                    row["at_1x"] = next((g for g in grid if g["k"] == 1.0), None)
                    for lim in L:
                        row[f"size_{int(-lim * 100)}"] = allowed(grid, lim)
                else:
                    row["sized"] = "not in data (no stored daily series)"
            rows.append(row)
    df = pd.DataFrame(rows)
    flat = df.drop(columns=[c for c in df.columns if c.startswith("size_") or c == "at_1x"])
    for lim in L:
        n = int(-lim * 100)
        if f"size_{n}" in df:
            for k in ("k", "ret_pa", "avg_month", "median_month", "hist_dd", "boot_median", "boot_p95"):
                flat[f"size{n}_{k}"] = df[f"size_{n}"].map(lambda g, k=k: g.get(k) if isinstance(g, dict) else None)
    flat.to_csv(folder / "drop_limit_report.csv", index=False)
    count = lambda lim, clean: int((df[f"pass_{int(-lim * 100)}"] & ((df["tag"] == "") if clean else True)).sum()) if len(df) else 0
    out = {"report": SPEC["report"], "fingerprint": fingerprint(), "results": int(len(df)),
           "passes": {str(lim): {"all": count(lim, False), "clean": count(lim, True)} for lim in L},
           "new_at_25": df[df["pass_25"] & ~df["pass_20"]][["batch", "book", "tag"]].to_dict("records") if len(df) else [],
           "new_at_35": df[df["pass_35"] & ~df["pass_25"]][["batch", "book", "tag"]].to_dict("records") if len(df) else [],
           "sized": [{k: v for k, v in rr.items() if k in ("batch", "book", "tag", "recent_wf_sharpe", "at_1x", "sized") or k.startswith(("size_", "pass_"))}
                     for rr in rows if "at_1x" in rr or "sized" in rr]}
    (folder / "drop_limit_report.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: out[k] for k in ("report", "fingerprint", "results", "passes")}))
    for k in ("new_at_25", "new_at_35"):
        print(k.upper() + " " + json.dumps(out[k]))
    for s in sorted(out["sized"], key=lambda s: -((s.get("size_35") or {}).get("ret_pa") or -9))[:25]:
        print("SIZED " + json.dumps(s, default=str))


if __name__ == "__main__":
    main()
