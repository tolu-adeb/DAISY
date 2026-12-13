"""The Lab's "What's new" debrief (Toluwani, Dec 6 2026): everything that changed lately in one list, newest first, in plain
words with the key numbers picked out. Read-only: it reads what the batches, exams, paper accounts, reports and data
already wrote, and applies no rule of its own. Each item carries a colour from the Lab's own grade (pass / watch / fail)."""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import subprocess
from pathlib import Path

from . import lab as LB
from . import ops as OPS
from . import paper_desk as PD

ROOT = Path(__file__).resolve().parents[2]
TONE = {"proven": "pass", "hindsight": "watch", "promising": "watch", "failed": "fail"}
GOAL = LB.GOAL_SHARPE


def _iso(x) -> str | None:
    if not x:
        return None
    try:
        d = dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)).isoformat(timespec="seconds")
    except ValueError:
        return None


def _ledger() -> list[dict]:
    rows, seen = [], set()
    for p in LB.ledger_files():
        try:
            with p.open(newline="") as fh:
                for r in csv.DictReader(fh):
                    if r.get("name") and r["name"] not in seen:
                        seen.add(r["name"])
                        rows.append(r)
        except OSError:
            continue
    return rows


def _result_row(t: dict) -> dict:
    c, g = t["card"], t.get("pf_goal") or {}
    return {"id": t["id"], "name": c["plain_name"], "test": t["name"], "group": c["group"], "tone": TONE.get(c["group"], "info"),
            "sharpe": t["headline"], "cagr": t["cagr"], "spy_cagr": t["spy_cagr"], "spy_sharpe": t.get("spy_sharpe") if t.get("spy_sharpe") is not None else (t.get("recent") or {}).get("spy_recent_sharpe"),
            "pf": g.get("monthly"), "spy_pf": g.get("spy_monthly"), "max_dd": t["max_dd"], "t": t["t"], "bar": t["t_bar"],
            "verdict": t["verdict"], "hindsight": bool(t.get("hindsight")), "why": c.get("why_not")}


def _batch_items(tests: list[dict], since: str) -> list[dict]:
    by_file: dict[str, list[dict]] = {}
    for t in tests:
        by_file.setdefault(t["file"], []).append(t)
    out = []
    for r in _ledger():
        at = _iso(r.get("ran_at"))
        if not at or at < since:
            continue
        name = r["name"]
        rows = [_result_row(t) for t in by_file.get(name, []) if not t["name"].endswith("_same_days")]
        rows.sort(key=lambda x: (["proven", "hindsight", "promising", "failed"].index(x["group"]) if x["group"] in TONE else 9, -(x["sharpe"] if x["sharpe"] is not None else -9)))
        best = rows[0] if rows else None
        n_pass = sum(1 for x in rows if x["group"] == "proven")
        n_watch = sum(1 for x in rows if x["group"] in ("promising", "hindsight"))
        tone = "pass" if n_pass else "watch" if n_watch else "fail" if rows else "info"
        lab = str(r.get("note") or "").startswith("lab:")
        if rows:
            head = (f"{n_pass} passed, {n_watch} worth watching, {len(rows) - n_pass - n_watch} failed. "
                    + (f"Best: {best['name']}, Sharpe {best['sharpe']:.2f}." if best and best["sharpe"] is not None else ""))
        else:
            head = "Its result file is not on this server yet."
        out.append({"id": f"batch:{name}", "at": at, "kind": "build" if lab else "batch", "tone": tone,
                    "title": (f"Lab build {name}" if lab else f"Batch {name.replace('batch', '')}" if name.startswith("batch") else name.replace("_", " ")),
                    "about": str(r.get("note") or "").split(": ", 1)[-1][:160], "headline": head,
                    "trials": {"added": int(r.get("trials_added") or 0), "after": int(r.get("trials_after") or 0)},
                    "best": best, "rows": rows,
                    "asset": "futures" if any(t.get("asset") == "futures" for t in by_file.get(name, [])) else "stocks"})
    return out


def _exam_items(books: Path, since: str) -> list[dict]:
    out = []
    for f in sorted(books.glob("exam_*.json")):
        at = dt.datetime.fromtimestamp(f.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds")
        if at < since:
            continue
        d = LB._load(f) or {}
        ok = d.get("exam_passed")
        checks = {k: v for k, v in d.items() if isinstance(v, (bool,)) and k != "exam_passed"}
        out.append({"id": f"exam:{f.stem}", "at": at, "kind": "exam", "tone": "pass" if ok is True else "fail" if ok is False else "info",
                    "title": f"Exam {f.stem[5:].replace('_', ' ')}", "about": "A report-only exam of a kept result: halves, 3x costs, deflated Sharpe, regimes. Adds no trial.",
                    "headline": "Exam passed." if ok is True else "Exam failed." if ok is False else "Exam result not in data.",
                    "checks": checks})
    return out


def _paper_item(data: Path) -> list[dict]:
    try:
        pv = PD.view(data)
    except Exception:  # noqa: BLE001 - the debrief never fails because one source did
        return []
    books = [b for b in pv["books"] if b.get("as_of") and b.get("total_return") is not None]
    if not books:
        return []
    as_of = max(b["as_of"] for b in books)
    ahead = sum(1 for b in books if (b.get("vs_spy") or 0) > 0)
    bars = [{"name": b["name"], "ret": b["total_return"], "spy": b.get("spy_return"), "vs_spy": b.get("vs_spy"), "sessions": b.get("sessions"),
             "on_alpaca": b.get("on_alpaca"), "stopped": bool(b.get("stopped"))} for b in books]
    return [{"id": f"paper:{as_of}", "at": f"{as_of}T22:40:00-05:00", "kind": "paper", "tone": "info",
             "title": f"Paper accounts updated through {as_of}",
             "about": "Each $100,000 paper account follows its strategy after the close. Early days: a few sessions say little.",
             "headline": f"{len(books)} accounts; {ahead} ahead of SPY over the same days.", "books": bars}]


def _report_items(since: str) -> list[dict]:
    p = subprocess.run(["git", "-C", str(ROOT), "log", f"--since={since}", "--format=%cI\t%h\t%s", "--", "docs/29-edge-search.md", "docs/handoff",
                        "docs/30-testing-audit.md", "docs/28-trading-bots.md"], capture_output=True, text=True, timeout=20)
    out = []
    for ln in p.stdout.splitlines()[:25]:
        try:
            at, sha, subj = ln.split("\t", 2)
        except ValueError:
            continue
        if subj.startswith("Ledger:"):                          # a batch row: the batch item already covers it
            continue
        out.append({"id": f"report:{sha}", "at": _iso(at), "kind": "report", "tone": "info", "title": subj[:120],
                    "about": "A write-up in the project's docs.", "headline": "" if len(subj) <= 120 else subj[:300], "commit": sha})
    return out


def _data_items(data: Path) -> list[dict]:
    out = []
    bar = OPS._last_bar(data)
    if bar:
        out.append({"id": f"data:spy:{bar}", "at": f"{bar}T17:05:00-05:00", "kind": "data", "tone": "info", "title": f"Daily prices through {bar}",
                    "about": "The daily bar store both sites use.", "headline": f"SPY and the stock pool have closes through {bar}."})
    store = Path(os.environ.get("ABG_MINUTE_DIR", "~/minute-data/store")).expanduser()
    if store.exists():
        at = dt.datetime.fromtimestamp(store.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds")
        n = sum(1 for _ in store.iterdir())
        out.append({"id": "data:minute", "at": at, "kind": "data", "tone": "info", "title": "1-minute price archive",
                    "about": "Research only: minute bars for S&P 500 names (past and present) to March 2026, checked for splits and gaps.",
                    "headline": f"The archive folder holds {n} entries. It feeds intraday research only, never the live desk."})
    return out


def view(data_dir: Path, days: int = 14) -> dict:
    data = Path(data_dir).expanduser()
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=max(1, min(60, int(days))))).isoformat(timespec="seconds")
    lab = LB.view(data)
    items = _batch_items(lab["tests"], since) + _exam_items(data / "research" / "books", since) + _paper_item(data) + _report_items(since) + _data_items(data)
    items = [i for i in items if i.get("at")]
    items.sort(key=lambda i: i["at"], reverse=True)
    s = lab["summary"]
    return {"since": since, "days": days, "items": items,
            "kinds": {k: sum(1 for i in items if i["kind"] == k) for k in ("batch", "build", "exam", "paper", "report", "data")},
            "now": {"trials": s.get("ledger_trials"), "bar": LB.bar_at(s["ledger_trials"]) if s.get("ledger_trials") else None,
                    "groups": {k: len(v) for k, v in lab["groups"].items()}, "families": LB.family_trials(), "goal": GOAL, "line": lab["plain"]["line"]},
            "note": "Read from what each batch, exam, paper account and report already wrote. Nothing here changes a result or a rule."}
