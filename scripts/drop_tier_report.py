"""Drop tier report: every stored result's tier under the -20% drop guard, a soft -25% guard and a hard -25% guard
(server, report only, 0 trials). The before/after back-test the project rules ask for before a rule change.

Toluwani, Dec 8 2026 (via the coordinator): keep -20% for a full pass; a book whose only miss is a worst drop between
-20% and -25% is labelled "passes (soft drop)", may go to paper by the auto-paper rule, never to real money until paper
confirms, and runs with a brake that halves size while it is more than 15% below its peak.

For every result dict in <data>/research/books/batch*.json that carries tier_v33 + checks (batch 28 on), the pass is
re-derived from the stored keys with drop limit L applied to both drop guards the scorer uses (2020-on worst drop in the
PF rule, and the 2008/2020/2022 crash windows); significance (v32_significant, each batch's own bar), Sharpe 1.2, PF and
return-vs-SPY parts are unchanged. Hindsight/variant/reference tags carry over. For each book that moves, its stored
daily series (<batch>_<book>.csv, column ret) is replayed with the brake (size 0.5 on a day when the prior close was
more than 15% under the peak, full again once back above that line). Exam files (exam_*.json): every step dict with
passes false and a worst drop inside [-25%, -20%) is listed for a hand check.

  cd ~/abg-next && .venv/bin/python scripts/drop_tier_report.py fingerprint | run | selftest   (or the batch runner)
Writes research/books/drop_tier_report.json and drop_tier_report.csv. Research, not advice.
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
DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"report": "drop_tier_report", "hard": -0.20, "soft": -0.25, "brake_dd": -0.15, "brake_size": 0.5, "from": "2020-01-02",
        "pf_min": 2.0, "goal": 1.2, "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Drop tier fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def passes(sc: dict, lim: float) -> bool:
    ch = sc.get("checks") or {}
    dd, crash = sc.get("recent_max_dd"), sc.get("crash_dd") or {}
    rs = sc.get("recent_wf_sharpe") or -9
    pfm, spf, cg, scg = (sc.get(k) for k in ("pf_monthly_recent", "spy_pf_monthly_recent", "recent_cagr", "spy_recent_cagr"))
    pf_ok = None not in (pfm, spf, cg, scg, dd) and pfm >= SPEC["pf_min"] and pfm > spf and cg > scg and dd >= lim
    crash_ok = all(v is None or v >= lim for v in crash.values())
    return bool(ch.get("recent_t") and ch.get("beats_spy_recent") and ch.get("full_sharpe") and crash_ok
                and sc.get("v32_significant") and rs >= SPEC["goal"] and pf_ok)


def brake(r: pd.Series) -> pd.Series:
    """Half size on days whose prior close sits more than 15% under the running peak of the braked book."""
    out, eq, peak = [], 1.0, 1.0
    for x in r.to_numpy():
        w = SPEC["brake_size"] if eq / peak - 1 < SPEC["brake_dd"] else 1.0
        out.append(w * x)
        eq *= 1 + w * x
        peak = max(peak, eq)
    return pd.Series(out, index=r.index)


def stats(r: pd.Series) -> dict:
    eq = (1 + r).cumprod()
    return {"sharpe": round(float(r.mean() / r.std() * np.sqrt(252)), 3) if r.std() > 0 else None,
            "ret_pa": round(float(eq.iloc[-1] ** (252 / len(r)) - 1), 4), "max_dd": round(float((eq / eq.cummax() - 1).min()), 4)}


def walk(x, path=()):
    if isinstance(x, dict):
        yield path, x
        for k, v in x.items():
            yield from walk(v, path + (str(k),))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from walk(v, path + (str(i),))


def tag(t: str) -> str:
    m = re.search(r"\(([^)]*)\)\s*$", t or "")
    return f" ({m.group(1)})" if m else ""


def selftest() -> None:
    sc = {"checks": {"recent_t": True, "beats_spy_recent": True, "full_sharpe": True}, "v32_significant": True, "recent_wf_sharpe": 1.9,
          "pf_monthly_recent": 4.0, "spy_pf_monthly_recent": 1.8, "recent_cagr": 0.4, "spy_recent_cagr": 0.14, "recent_max_dd": -0.22,
          "crash_dd": {"covid_2020": -0.1}}
    assert not passes(sc, SPEC["hard"]) and passes(sc, SPEC["soft"]) and not passes({**sc, "recent_max_dd": -0.26}, SPEC["soft"])
    assert not passes({**sc, "crash_dd": {"x": -0.21}, "recent_max_dd": -0.1}, SPEC["hard"])
    r = pd.Series([-0.1, -0.1, 0.1, 0.1], index=pd.bdate_range("2021-01-01", periods=4))
    b = brake(r)
    assert list(b.round(6)) == [-0.1, -0.1, 0.05, 0.1], list(b)        # 0.81 of peak -> half; 0.8505 -> full again
    assert tag("passes (hindsight)") == " (hindsight)" and tag("kept") == ""
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/drop_tier_report.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Drop tier fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = data / "research" / "books"
    rows, seen = [], set()
    for p in sorted(folder.glob("batch*.json")):
        try:
            res = json.loads(p.read_text())
        except Exception:
            continue
        for path, d in walk(res):
            if "tier_v33" not in d or "checks" not in d or not path or (p.stem, path[-1]) in seen:
                continue
            seen.add((p.stem, path[-1]))
            t = str(d["tier_v33"])
            now, soft = passes(d, SPEC["hard"]), passes(d, SPEC["soft"])
            row = {"batch": p.stem, "book": path[-1], "stored_tier": t, "recent_wf_sharpe": d.get("recent_wf_sharpe"),
                   "recent_max_dd": d.get("recent_max_dd"), "worst_crash_dd": min([v for v in (d.get("crash_dd") or {}).values() if v is not None], default=None),
                   "tier_now": ("passes" if now else "not pass") + tag(t), "tier_soft": ("passes" if now else "passes (soft drop)" if soft else "not pass") + tag(t),
                   "tier_hard25": ("passes" if soft else "not pass") + tag(t), "moves": bool(soft and not now)}
            if row["moves"]:
                f = folder / f"{p.stem}_{path[-1]}.csv"
                if f.exists():
                    r = pd.read_csv(f, index_col=0, parse_dates=True)["ret"].astype(float).loc[SPEC["from"]:].dropna()
                    if len(r) > 250:
                        row.update({f"raw_{k}": v for k, v in stats(r).items()})
                        row.update({f"brake_{k}": v for k, v in stats(brake(r)).items()})
                else:
                    row["brake_sharpe"] = "not in data"
            rows.append(row)
    df = pd.DataFrame(rows)
    df.to_csv(folder / "drop_tier_report.csv", index=False)
    exams = []
    for p in sorted(folder.glob("exam_*.json")):
        try:
            ex = json.loads(p.read_text())
        except Exception:
            continue
        for path, d in walk(ex):
            dd = d.get("recent_max_dd")
            if d.get("passes") is False and isinstance(dd, (int, float)) and SPEC["soft"] <= dd < SPEC["hard"]:
                exams.append({"exam": p.stem, "step": "/".join(path), "recent_max_dd": dd})
    moved = df[df["moves"]] if len(df) else df
    out = {"report": SPEC["report"], "fingerprint": fingerprint(), "results": int(len(df)),
           "pass_now": int((df["tier_now"].str.startswith("passes")).sum()) if len(df) else 0,
           "pass_soft": int((df["tier_soft"].str.startswith("passes")).sum()) if len(df) else 0,
           "clean_now": int((df["tier_now"] == "passes").sum()) if len(df) else 0,
           "clean_soft_drop": int((df["tier_soft"] == "passes (soft drop)").sum()) if len(df) else 0,
           "moved": moved.to_dict(orient="records"), "exam_steps_in_soft_band": exams}
    (folder / "drop_tier_report.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: out[k] for k in ("report", "fingerprint", "results", "pass_now", "pass_soft", "clean_now", "clean_soft_drop")}))
    for m in out["moved"]:
        print("MOVED " + json.dumps(m, default=str))
    for e in exams:
        print("EXAMSTEP " + json.dumps(e))


if __name__ == "__main__":
    main()
