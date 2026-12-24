"""Nightly paper run check for the runner (REPORT ONLY, 0 trials): what the last paper_track run wrote, read from its files, so
it can be checked without a browser. Prints book dates and returns, the filing shorts at real costs, the Alpaca dry plan for
the three ETF books and its match with the books. No stock names, keys or account ids are printed.
  python scripts/paper_run_check.py fingerprint | run
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = {"report": "paper_run_check", "trials": 0, "version": 1}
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
        out["log_steps_failed"] = sorted({x.split('"')[1] for x in lines if "not updated (" in x or '"failed"' in x or "data fetch failed" in x})
        out["short_real_costs_step"] = next((x[:200] for x in reversed(lines) if x.startswith('{"short_real_costs": "')), "ran" if any(x.startswith('{"short_real_costs"') for x in lines) else "no line")
        out["split_rescaled"] = next((len(j["rescaled"]) for x in lines for j in [_walk(x)] if j), 0)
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
        for k, v in out.items():
            print(k.upper(), json.dumps(v, default=str))
    else:
        sys.exit("usage: paper_run_check.py fingerprint | run")


if __name__ == "__main__":
    main()
