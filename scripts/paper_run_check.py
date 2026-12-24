"""Nightly paper run check for the runner (REPORT ONLY, 0 trials): what the last paper_track run wrote, read from its files, so
it can be checked without a browser. Prints book dates and returns, the filing shorts at real costs, the Alpaca dry plan for
the three ETF books and its match with the books. No stock names, keys or account ids are printed.
  python scripts/paper_run_check.py fingerprint | run
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = {"report": "paper_run_check", "trials": 0, "version": 2}
FAULT_BOOKS = ("namechg20_short", "mix_v132a", "mix_v132b", "mix_v156a", "mix_v156b", "mix_v158b")


def _json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def check(paper: Path, log: Path) -> dict:
    books, days = {}, {}
    for f in sorted(paper.glob("*.csv")):
        rows = [x.split(",") for x in f.read_text().split()[1:]]
        rows = [(d[:10], float(r)) for d, r in rows if r] if rows and all(len(x) == 2 for x in rows) else []
        if not rows:
            continue
        t = 1.0
        for _, r in rows:
            t *= 1 + r
        books[f.stem] = {"as_of": rows[-1][0], "total": round(t - 1, 4)}
        if f.stem in FAULT_BOOKS:
            days[f.stem] = {d[5:]: round(r, 4) for d, r in rows}
    dates: dict = {}
    for b in books.values():
        dates[b["as_of"]] = dates.get(b["as_of"], 0) + 1
    rc = _json(paper / "short_real_costs.json", {})
    plan = _json(paper / "alpaca_plan.json", {})
    m = (paper / "alpaca_match.jsonl").read_text().splitlines()[-4:] if (paper / "alpaca_match.jsonl").exists() else []
    out = {"books_by_last_day": dates, "books": books, "fault_books": days,
           "real_costs": [{k: v for k, v in r.items() if k != "daily"} for r in rc.get("rows", [])] or "not in data",
           "plan": {k: plan.get(k) for k in ("decided_on_close", "trade_close", "orders", "flags", "closes")} if plan else "not in data",
           "match": [json.loads(x) for x in m] or "not in data"}
    if log.exists():                                       # step names and their failures only: other lines can hold stock names
        lines = [x for x in log.read_text(errors="replace").splitlines() if x.startswith("{")]
        out["log_steps_failed"] = failures(lines)
        out["short_real_costs_step"] = next((x[:200] for x in reversed(lines) if x.startswith('{"short_real_costs": "')), "ran" if any(x.startswith('{"short_real_costs"') for x in lines) else "no line")
        out["split_rescaled"] = next((len(j["rescaled"]) for x in lines for j in [_walk(x)] if j), 0)
    return out


def rewrites(paper: Path, before: str, books: tuple = ()) -> dict:
    """{book: {day: today's return minus the one in that evening's snapshot}} for changes above 0.05 points."""
    def rets(f: Path) -> dict:
        rows = [x.split(",") for x in f.read_text().split()[1:]] if f.exists() else []
        return {x[0][:10]: float(x[1]) for x in rows if len(x) == 2 and x[1]}
    out = {}
    for f in sorted((paper / "snapshots" / before).glob("*.csv")):
        a, b = rets(f), rets(paper / f.name)
        d = {k[5:]: round((b[k] - v) * 100, 2) for k, v in a.items() if k in b and abs(b[k] - v) > 5e-4}
        if d and (not books or f.stem in books):
            out[f.stem] = {"total_pts": round(sum(d.values()), 2), "days": d}
    return out


def price_change(paper: Path, last: str) -> dict:
    """How the reloaded price history differs from the cache it replaced, in counts only (no stock names)."""
    import numpy as np
    import pandas as pd
    if not (paper / "stock_close.pkl").exists():
        return {"note": "the old cache is gone"}
    A, B = pd.read_pickle(paper / "stock_close.pkl"), pd.read_pickle(paper / "stock_close_v2.pkl")
    held = set()
    for f in paper.glob("decided_*_2026-12-*.json"):
        held |= set(_json(f, {}).get("weights") or {})
    cols = A.columns.intersection(B.columns)
    ra, rb = (x[cols].loc["2026-12-01":last].pct_change(fill_method=None) for x in (A, B))
    ra, rb = ra.align(rb, join="inner")
    diff = (ra - rb).abs() > 0.005
    gap = ra.isna() != rb.isna()
    q = (B[cols].loc[:"2026-11-30"].iloc[-1] / A[cols].loc[:"2026-11-30"].iloc[-1] - 1).abs()
    h = [c for c in cols if c in held]
    return {"old_rows": [str(A.index[0].date()), str(A.index[-1].date())], "names_old_new_both": [A.shape[1], B.shape[1], len(cols)],
            "names_with_other_returns": int(diff.any().sum()), "held_names": len(h), "held_with_other_returns": int(diff[h].any().sum()),
            "held_missing_in_one": int(gap[h].any().sum()), "other_returns_by_day": {str(d.date())[5:]: int(x) for d, x in diff[h].sum(axis=1).items()},
            "rescaled_over_20pct": int((q > 0.2).sum()), "held_rescaled_over_20pct": int((q[h] > 0.2).sum()),
            "held_biggest_return_gaps_pct": sorted((round(float(x) * 100, 1) for x in (ra - rb)[h].abs().max().dropna().replace(np.inf, np.nan).dropna()), reverse=True)[:10]}


def failures(lines: list[str]) -> dict:
    """Failed steps with their messages; words in capitals are masked, since a message can name a stock."""
    out = {}
    for x in lines:
        if "not updated (" in x or '"failed"' in x or "data fetch failed" in x or '"edgar_index"' in x or '"replay_check"' in x:
            out[x.split('"')[1]] = re.sub(r"\b[A-Z][A-Z.]{1,5}\b", "#", x)[:420]
    return out


def _walk(line: str) -> dict | None:
    """The dict in a log line that holds "rescaled", at any depth."""
    try:
        todo = [json.loads(line)]
    except ValueError:
        return None
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            if x.get("rescaled"):
                return x
            todo += x.values()
    return None


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint()}))
    elif cmd == "run":
        sys.path.insert(0, str(ROOT))
        from abg.config import Settings
        out = check(Path(Settings().data_dir).expanduser().resolve() / "research" / "paper", Path.home() / "paper.log")
        paper = Path(Settings().data_dir).expanduser().resolve() / "research" / "paper"
        snaps = sorted(p.name for p in (paper / "snapshots").glob("20??-??-??"))
        out["snapshots"] = snaps[-4:]
        if len(snaps) > 1:
            out["rewritten_since_" + snaps[-2]] = rewrites(paper, snaps[-2])
            out["prices"] = price_change(paper, snaps[-2])
        for k, v in out.items():
            print(k.upper(), json.dumps(v, default=str))
    else:
        sys.exit("usage: paper_run_check.py fingerprint | run")


if __name__ == "__main__":
    main()
