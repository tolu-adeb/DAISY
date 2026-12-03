"""The Bots section's two views (docs/28 section 13): the Day desk and the Swing desk.

Both are read-only summaries of what already exists on disk: the paper tracker, the edge-search ledger and the
research books' result files. Nothing here trades, and a number that has not been measured reads None so the page
can say "not in data". No bot is armed until a strategy passes every bar and its paper weeks, so the loss limit and
the kill switch report "not armed" instead of pretending to guard something.
Research, not a signal. Research, not advice.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
GOAL_SHARPE = 1.2
# research books: file stem -> (name, desk, where the judged rows live, how to run). Registered in docs/29.
BOOKS = [("etf_trend_v1", "ETF trend book", "swing", "arms"),
         ("composite_v1", "Composite score on SEC records", "swing", "arms"),
         ("rules_batch_1", "Rules batch 1 (the desk's own rules)", "swing", "variants"),
         ("book_mix_v1", "Mix of books (diagnostic)", "swing", "blends")]


def _load(p: Path):
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except (OSError, ValueError):
        return None


def _num(x, n=3):
    return None if x is None or isinstance(x, bool) or x != x else round(float(x), n)


def book_rows(data_dir: Path) -> list[dict]:
    """One row per research book: not run yet, or each arm's verdict and Sharpe as stored by its own script."""
    out = []
    for stem, name, desk, key in BOOKS:
        d = _load(Path(data_dir) / "research" / "books" / f"{stem}.json")
        row = {"id": stem, "name": name, "desk": desk, "ran": d is not None, "arms": []}
        items = []
        for arm, v in ((d or {}).get(key) or {}).items():            # the mix stores one row per blend and weighting
            if isinstance(v, dict) and isinstance(v.get("schemes"), dict):
                items += [(f"{arm}, {k} weights", {"full": x, "verdict": "diagnostic"}) for k, x in v["schemes"].items() if isinstance(x, dict)]
            elif isinstance(v, dict):
                items.append((arm, v))
        for arm, v in items:
            full = v.get("full") or v.get("wf") or {}
            row["arms"].append({"arm": arm, "verdict": v.get("verdict"), "checks": v.get("checks") if isinstance(v.get("checks"), dict) else None,
                                "passed": v.get("passed"), "of": v.get("of"), "sharpe": _num(full.get("sharpe")),
                                "max_dd": _num(full.get("max_dd"), 4),
                                "gap_to_goal": None if _num(full.get("sharpe")) is None else _num(full["sharpe"] - GOAL_SHARPE)})
        row["passing"] = [a["arm"] for a in row["arms"] if a["verdict"] == "passes"]
        row["curves"] = {a["arm"]: c for a in row["arms"] if (c := growth_curve(Path(data_dir) / "research" / "books" / f"{stem}_{a['arm']}.csv"))}
        corr = next((v["corr"] for v in ((d or {}).get(key) or {}).values() if isinstance(v, dict) and isinstance(v.get("corr"), dict)), None)
        if corr:
            row["corr"] = corr
        out.append(row)
    return out


def growth_curve(csv: Path, max_points: int = 240) -> list | None:
    """Growth of 1 at each month end from a book's stored daily returns ([[month, value], ...]); None if not stored."""
    if not csv.exists():
        return None
    try:
        import pandas as pd
        r = pd.read_csv(csv, index_col=0, parse_dates=True)["ret"].dropna()
        g = (1 + r).cumprod().groupby(r.index.to_period("M")).last()
    except Exception:
        return None
    step = max(1, len(g) // max_points)
    return [[str(k), round(float(v), 4)] for k, v in list(g.items())[::step]] or None


def lab_status(data_dir: Path) -> dict:
    """The edge-search ledger: batches run, variants passing, trials counted there (the total is kept in docs/29)."""
    led = _load(Path(data_dir) / "research_bot" / "search" / "ledger.json") or {}
    batches = []
    for k, b in sorted((led.get("batches") or {}).items(), key=lambda kv: str(kv[0])):
        rows = b.get("rows") or []
        best = max(rows, key=lambda r: (r.get("passed") or 0, r.get("mean_r") or -9), default=None)
        batches.append({"batch": k, "variants": len(rows), "passing": [r["variant"] for r in rows if r.get("passed") == r.get("of")],
                        "rows": [{x: r.get(x) for x in ("variant", "passed", "of", "mean_r", "t", "signals", "filled", "trades")} for r in rows],
                        "best": None if best is None else {x: best.get(x) for x in ("variant", "passed", "of", "mean_r", "t", "trades")}})
    return {"batches": batches, "ledger_trials": len(led.get("trials") or []), "holdout_used": sorted((led.get("holdout_used") or {}).keys())}


def paper_today(tracker, style: str, today: str) -> dict:
    """Paper signals of one style dated today, and the R of those that closed today (after costs)."""
    ids = [(s["id"], s["version"]) for s in tracker.strategies() if (s.get("style") or "") == style]
    sig = closed = 0
    r_sum = 0.0
    for sid, ver in ids:
        rows = tracker.q("SELECT s.ts, f.real_exit_ts, f.real_r FROM signal s LEFT JOIN paper_fill f ON f.signal_id = s.id "
                         "WHERE s.owner_kind='strategy' AND s.owner_id=? AND s.owner_version=?", (sid, ver))
        for r in rows:
            if str(r["ts"])[:10] == today:
                sig += 1
            if r.get("real_exit_ts") and str(r["real_exit_ts"])[:10] == today and r.get("real_r") is not None:
                closed += 1
                r_sum += float(r["real_r"])
    return {"day": today, "signals": sig, "closed": closed, "r": round(r_sum, 3) if closed else None}


def desks(data_dir: Path, tracker, now: datetime | None = None) -> dict:
    today = (now or datetime.now(NY)).astimezone(NY).date().isoformat()
    strat = [{"id": s["id"], "version": s["version"], "name": s["name"], "style": s.get("style"), "status": s["status"]}
             for s in tracker.strategies()]
    books = book_rows(data_dir)
    lab = lab_status(data_dir)
    out = {"label": "Research, not a signal. Research, not advice.", "goal_sharpe": GOAL_SHARPE, "lab": lab}
    for desk in ("day", "swing"):
        mine = [s for s in strat if s["style"] == desk]
        approved = [s for s in mine if s["status"] not in ("research", "retired")]
        passing = [f"{b['name']}: {a}" for b in books if b["desk"] == desk for a in b["passing"]]
        if desk == "day":
            passing += [v for b in lab["batches"] for v in b["passing"]]
        armed = bool(approved)
        out[desk] = {"strategies": mine, "paper_today": paper_today(tracker, desk, today),
                     "books": [b for b in books if b["desk"] == desk], "passing_tests": passing,
                     "armed": armed, "loss_limit": None, "kill_switch": "not armed" if not armed else "off",
                     "state": ("A strategy is past research: check its tracker." if armed else
                               "No strategy has passed every bar and its paper weeks, so this desk only watches and records.")}
    return out


def book_signals(tracker, today: str, days: int = 7, skip: tuple = ("signals_log",), limit: int = 200) -> list[dict]:
    """Paper signals the bots' strategies made in the last ``days`` days, newest first, for the Signals page. Each
    row names its book and carries the strategy's status, so a research strategy reads as untested."""
    from datetime import date, timedelta
    since = (date.fromisoformat(today) - timedelta(days=days)).isoformat()
    out = []
    for s in tracker.strategies():
        if s["id"] in skip:
            continue
        rows = tracker.q("SELECT ts, symbol, side, price, stop, target, max_bars, session_exit, reason FROM signal WHERE owner_kind='strategy' AND owner_id=? "
                         "AND owner_version=? AND substr(ts, 1, 10) >= ? AND substr(ts, 1, 10) <= ?", (s["id"], s["version"], since, today))
        for r in rows:
            out.append({"ts": r["ts"], "day": str(r["ts"])[:10], "symbol": r["symbol"], "side": r["side"], "price": r["price"],
                        "stop": r["stop"], "target": r["target"], "why": r["reason"],
                        "time_limit": ("out by the session's close" if r.get("session_exit") else
                                       f"{r['max_bars']} bars" if r.get("max_bars") else None), "book": s["name"], "book_id": s["id"],
                        "version": s["version"], "desk": s.get("style"), "status": s["status"],
                        "untested": s["status"] in ("research", "retired")})
    out.sort(key=lambda r: str(r["ts"]), reverse=True)
    return out[:limit]
