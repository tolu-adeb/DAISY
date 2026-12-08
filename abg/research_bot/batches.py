"""The "Running now" page: what the batch runner is doing this minute, read-only.

The runner works on the test site only. The live site reads the same runner folder through its research symlink
(ops.research_home), so this view is the same on both sites. It starts nothing and changes nothing: it reads the
committed queue (docs/batch_queue.json), the runner's status files and the tail of the running batch's log.

Progress is the script's own count when it prints one (a line like ``PROGRESS 40/120``); otherwise it is the time
it has run against how long finished batches took, and it is labelled an estimate. Log lines are scrubbed of secrets.
Research, not advice.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import statistics
from pathlib import Path

from . import ops as OPS

NY = OPS.NY
ROOT = Path(__file__).resolve().parents[2]
QUEUE = ROOT / "docs" / "batch_queue.json"
DESIGN = ROOT / "docs" / "batch_design.json"       # what a research thread is designing now (it commits this file)
TICK_MINUTES = 10                                   # the runner's timer on the test site, unless <runner>/tick_minutes says otherwise
TAIL_BYTES = 200_000
STEP_WORDS = {"registered": "Registered", "fetch": "Getting data", "run": "Testing", "grade": "Grading", "publish": "Published"}
_PROGRESS = re.compile(r"\bprogress\b[^\d\n]{0,12}(\d+)\s*(?:/|of)\s*(\d+)", re.I)
_SKIP = ("last_tick.json",)


def _j(f: Path):
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return None


def _when(s) -> dt.datetime | None:
    try:
        t = dt.datetime.fromisoformat(str(s))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=NY)


def _secs(st: dict) -> float | None:
    a, b = _when(st.get("started")), _when(st.get("ended"))
    return (b - a).total_seconds() if a and b and b >= a else None


def _row(st: dict) -> dict:
    """What the batch's ledger row says: trials added, the count after and its plain note."""
    for line in st.get("ledger_rows") or []:
        try:
            p = next(csv.reader(io.StringIO(line)))
        except (csv.Error, StopIteration):
            continue
        if len(p) > 4 and p[3].strip().isdigit() and p[4].strip().isdigit():
            return {"trials_added": int(p[3]), "ledger_after": int(p[4]), "note": (p[9] if len(p) > 9 else "")[:240]}
    return {}


def _about(script: str | None) -> str:
    """The first line of the batch script's own description (queued batches have no ledger note yet)."""
    try:
        text = (ROOT / str(script)).read_text(errors="replace")[:4000]
    except OSError:
        return ""
    m = re.search(r'"""\s*(.+?)(?:\n\s*\n|""")', text, re.S)
    return " ".join(m.group(1).split())[:240] if m else ""


def _tail(log: Path) -> tuple[str, float | None]:
    try:
        size = log.stat().st_size
        with log.open("rb") as fh:
            fh.seek(max(0, size - TAIL_BYTES))
            return fh.read().decode("utf-8", "replace"), log.stat().st_mtime
    except OSError:
        return "", None


def _steps(entry: dict, st: dict, text: str, graded: bool) -> tuple[list[dict], str]:
    """The step bar: registered, the entry's own steps, grading, published. Returns (steps, the current step's key)."""
    own = [s for s in entry.get("steps", ["run"]) if s in ("fetch", "run")]
    order = ["registered", *own, "grade", "publish"]
    status = st.get("status") or "waiting"
    if status == "running":
        begun = [s for s in own if re.search(rf"^\$ .*\s{s}(?:\s|$)", text, re.M)]
        now = begun[-1] if begun else own[0]
    elif status == "done":
        now = "done" if st.get("published") else "publish" if graded or st.get("publish_held") else "grade"
    else:
        now = "registered"
    out, seen = [], now == "done"
    for s in reversed(order):
        if now == s:
            seen = True
            state = "held" if s == "publish" and st.get("publish_held") else "failed" if status == "failed" else "now"
        else:
            state = "done" if seen else "todo"
        out.append({"key": s, "words": STEP_WORDS[s], "state": state})
    out.reverse()
    if status == "failed":                              # a failed batch stopped inside its own steps
        for x in out:
            x["state"] = "done" if x["key"] == "registered" else "todo"
        out[1]["state"] = "failed"
    return out, now


def designing(now: dt.datetime, queued: set, files: list[Path] | None = None) -> list[dict]:
    """Batches being designed: docs/batch_design.json, a list of {"name", "topic", "started", "waiting_on", "by"} that
    the designing thread commits when it starts and empties when the batch is queued. An entry whose name is already in
    the queue is dropped here (it is registered, no longer a design). The test site's checkout is read too, because it
    is pulled every few minutes while the live checkout follows later; the newer file wins."""
    files = files if files is not None else [DESIGN, Path.home() / "abg-next" / "docs" / "batch_design.json"]
    found = [f for f in dict.fromkeys(files) if f.exists()]
    if not found:
        return []
    rows = _j(max(found, key=lambda f: f.stat().st_mtime))
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not re.fullmatch(r"[\w.-]{1,60}", str(r.get("name") or "")) or r["name"] in queued:
            continue
        began = _when(r.get("started"))
        hours = (now - began).total_seconds() / 3600 if began else None
        out.append({"name": r["name"], "topic": OPS.scrub(str(r.get("topic") or ""))[:200], "by": str(r.get("by") or "")[:60],
                    "asset": "futures" if r.get("asset") == "futures" else "stocks",
                    "started": began.isoformat(timespec="seconds") if began else None,
                    "waiting_on": OPS.scrub(str(r.get("waiting_on") or ""))[:240],
                    "quiet": bool(hours is not None and hours > 12)})
    return out[:6]


def _idle(now: dt.datetime, finished: list) -> str:
    """Batches run in about a minute; the search threads queue the next one only after reading a result, so an empty
    queue means the runner is waiting on them, not stuck. Say so, with how long it has waited."""
    ended = _when(finished[0]["ended"]) if finished else None
    mins = round((now - ended).total_seconds() / 60) if ended else None
    return ("Idle" + (f" {mins} min" if mins is not None else "") +
            ": everything queued has run; waiting for a search thread to queue the next batch")


def view(data: Path, now: dt.datetime | None = None, queue: list | None = None, design: list[Path] | None = None) -> dict:
    now = now or dt.datetime.now(NY)
    rd = OPS.research_home(Path(data)) / "runner"
    if queue is None:
        q = _j(QUEUE)
        queue = q if isinstance(q, list) else []
    queue = [e for e in queue if isinstance(e, dict) and re.fullmatch(r"[\w.-]{1,60}", str(e.get("name") or ""))]
    grades = OPS.grades(Path(data))
    titles = {}
    try:
        from . import builder as BD
        builds = BD.builds(Path(data))
    except Exception:  # noqa: BLE001  the page still works without the Lab's builds
        builds = {}
    for b in builds.values():
        titles[f"lab_{b.get('id')}"] = str(b.get("words") or "")[:240]

    entries = list(queue)
    names = {e["name"] for e in entries}
    for f in sorted(rd.glob("lab_*.json")) if rd.exists() else []:
        if not f.name.endswith(".grade.json") and f.stem not in names:
            entries.append({"name": f.stem, "script": "scripts/lab_build.py", "steps": ["run"], "lab_build": True})
            names.add(f.stem)
    for b in sorted(builds.values(), key=lambda b: b.get("approved_at") or ""):
        if b.get("status") == "approved" and f"lab_{b.get('id')}" not in names:
            entries.append({"name": f"lab_{b['id']}", "script": "scripts/lab_build.py", "steps": ["run"], "lab_build": True})

    try:
        from .lab import ASSET_BY_FILE as FUT_FILES
    except Exception:  # noqa: BLE001
        FUT_FILES = {}
    rows, took = [], []
    for e in entries:
        st = _j(rd / f"{e['name']}.json") or {}
        if e.get("fingerprint") and st.get("fingerprint") and st["fingerprint"] != e["fingerprint"]:
            st = {}                                     # registered again since that run: it waits for a new turn
        status = st.get("status") or "waiting"
        secs = _secs(st)
        if status == "done" and secs:
            took.append((e.get("script"), secs))
        led = _row(st)
        g = grades.get(e["name"]) or {}
        r = {"name": e["name"], "status": status, "kind": "Lab build" if e.get("lab_build") else "exam or report" if not led and status == "done" else "batch",
             "title": "approved in the Lab" if e.get("lab_build") else (f"Lab idea: {e['lab']}" if e.get("lab") else ""),
             "about": (titles.get(e["name"]) if e.get("lab_build") else None) or led.get("note") or _about(e.get("script")), "started": st.get("started"), "ended": st.get("ended"), "seconds": secs,
             "ledger_before": e.get("ledger_before", st.get("ledger_before")), "trials_added": led.get("trials_added"),
             "ledger_after": led.get("ledger_after"), "why": st.get("why"), "grade_line": g.get("line"),
             "asset": "futures" if e.get("asset") == "futures" or e["name"] in FUT_FILES else "stocks",
             "published": bool(st.get("published")), "held": st.get("publish_held"), "_entry": e, "_st": st, "_graded": bool(g)}
        rows.append(r)

    typical = statistics.median(s for _, s in took) if took else None
    running = None
    for r in rows:
        if r["status"] != "running":
            continue
        e, st = r["_entry"], r["_st"]
        text, mtime = _tail(rd / f"{r['name']}.log")
        steps, cur = _steps(e, st, text, r["_graded"])
        begun = _when(st.get("started"))
        elapsed = max(0.0, (now - begun).total_seconds()) if begun else None
        same = [s for sc, s in took if sc == e.get("script")]
        basis, usual = ("this script's last run", same[-1]) if same else ("the usual time of finished batches", typical)
        m = _PROGRESS.findall(text)
        if m and int(m[-1][1]) > 0:
            n, of = int(m[-1][0]), int(m[-1][1])
            prog = {"share": min(1.0, n / of), "estimate": False, "words": f"{n} of {of} (the script's own count)"}
        elif elapsed is not None and usual:
            prog = {"share": min(0.95, elapsed / usual), "estimate": True, "usual_seconds": round(usual), "over": elapsed > usual,
                    "words": f"Estimate: time run against {basis}"}
        else:
            prog = {"share": None, "estimate": True, "words": "No estimate yet: no finished batch to compare with"}
        lines = [ln for ln in OPS.scrub(text).splitlines() if ln.strip()]
        running = {**{k: v for k, v in r.items() if not k.startswith("_")}, "steps": steps, "step": cur, "step_words": STEP_WORDS.get(cur, cur),
                   "elapsed_seconds": round(elapsed) if elapsed is not None else None, "progress": prog,
                   "log": [ln[:240] for ln in lines[-20:]],
                   "log_quiet_seconds": round(max(0.0, now.timestamp() - mtime)) if mtime else None}
        break

    for r in rows:
        if r["status"] != "running":
            r["steps"] = _steps(r["_entry"], r["_st"], "", r["_graded"])[0]
    clean = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
    finished = sorted((r for r in clean if r["status"] in ("done", "failed") and r["ended"]), key=lambda r: str(r["ended"]), reverse=True)
    waiting = [r for r in clean if r["status"] == "waiting"]

    last = _j(rd / "last_tick.json") or {}
    at = _when(last.get("at"))
    try:                                                # written by the block that sets the timer, so the countdown matches it
        every = int((rd / "tick_minutes").read_text().strip())
        every = every if 1 <= every <= 60 else TICK_MINUTES
    except (OSError, ValueError):
        every = TICK_MINUTES
    nxt = None
    if at:
        nxt = at + dt.timedelta(minutes=every)
        while nxt <= now and (now - at).total_seconds() < 3 * 3600:
            nxt += dt.timedelta(minutes=every)
    pause = rd / "PAUSE"
    p = _j(pause) if pause.exists() else None
    paused = None
    if pause.exists():
        start = _when((p or {}).get("from")) if isinstance(p, dict) else None
        if not start or start <= now:
            paused = OPS.scrub(str((p or {}).get("why") or "paused") if isinstance(p, dict) else "paused")[:200]
    quiet = None
    t = (now.hour, now.minute)
    if now.weekday() < 5 and (16, 20) <= t < (17, 5):
        quiet = "quiet hours until 5:05 PM New York time (the live site's daily pass)"
    elif now.weekday() < 5 and (6, 25) <= t < (7, 0):
        quiet = "quiet hours until 7:00 AM New York time (the live site's morning catch-up)"
    try:
        from . import live_sync as LS
        ls = (LS.state(Path(data)) or {}).get("last") or {}
    except Exception:  # noqa: BLE001
        ls = {}
    stale = bool(at and (now - at).total_seconds() > 45 * 60)
    plans = designing(now, {e["name"] for e in entries}, design)
    head = (f"Running {running['name']}: {running['step_words'].lower()}" if running else
            f"Paused: {paused}" if paused else quiet.capitalize() if quiet else
            "The runner has not checked in for a while" if stale else
            f"Waiting: {OPS.scrub(str(last.get('why')))[:200]}" if last.get("why") and waiting else
            f"Designing next: {plans[0]['name']}" + (f" ({plans[0]['topic']})" if plans[0]["topic"] else "") if plans and not waiting else
            _idle(now, finished) if not waiting else "Waiting for the next check")
    return {"at": now.isoformat(timespec="seconds"), "read_only": True, "places_orders": False, "headline": head,
            "running": running, "designing": plans, "waiting": waiting[:12], "waiting_count": len(waiting), "finished": finished[:8],
            "counts": {"done": sum(r["status"] == "done" for r in clean), "failed": sum(r["status"] == "failed" for r in clean),
                       "running": int(bool(running)), "waiting": len(waiting), "all": len(clean)},
            "usual_seconds": round(typical) if typical else None, "usual_from": len(took),
            "runner": {"last_tick": last.get("at"), "did": last.get("did"), "why": OPS.scrub(str(last.get("why") or ""))[:240] or None,
                       "next_tick": nxt.isoformat(timespec="seconds") if nxt and not stale else None, "every_minutes": every,
                       "paused": paused, "quiet": quiet, "stale": stale, "installed": rd.exists() and bool(last)},
            "live_sync": {k: ls.get(k) for k in ("at", "step", "words", "light")} if ls else None,
            "notes": ["The runner works on the test site only. This page only reads its files: nothing here starts, stops or changes a batch.",
                      "A progress figure marked estimate is time run against earlier batches, not a count of work done."]}
