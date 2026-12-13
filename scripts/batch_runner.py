"""Auto-runner for registered research batches. Test site only. Research, not advice.

A timer calls ``python scripts/batch_runner.py tick`` every few minutes. One tick does at most one thing:

1. stops if paused, in quiet hours, on the live data folder, or if another tick is still running (a file lock);
2. pulls ``next`` (fast-forward only) after putting back any local ledger edit;
3. takes the first entry of ``docs/batch_queue.json`` that this server has not finished;
4. runs it only if its script prints the registered fingerprint and the ledger count the entry expects;
5. saves the log, the ledger row the run wrote and a status file under ``<data>/research/runner/``, then puts the
   ledger file back. The row is committed by hand from that status file, so the next batch waits until the count on
   ``next`` matches what it expects. That wait is the gate: a batch never runs on a ledger it was not registered against.

It never places an order, never reads or writes the live site's folder, never opens a holdout (a queue entry may only
call the steps ``fetch`` and ``run`` of a script under ``scripts/``), and never changes a rule.

Queue entry: {"name": "batch25", "script": "scripts/sec_filing_lag_batch25.py", "fingerprint": "2eb3...", "ledger_before": 216,
              "steps": ["fetch", "run"], "not_before": "2026-12-05T17:05", "trials": 3}
(not_before is optional, New York time; trials is the count the batch adds, its claim on the ledger, read by next-count)

Fetch pre-flight (review change 7, Dec 12 2026): before a fetch step the runner calls the script's ``preflight`` step
when the script has one. It prints {"calls": n, "per_minute": r}; if n / r minutes passes 80% of the step limit the
batch fails before fetching, so no time is lost on a run that would be cut off (batch 188 hit the 3-hour cap).

    python scripts/batch_runner.py tick | status | next-count | pause "<why>" | resume
"""
from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
QUEUE = ROOT / "docs" / "batch_queue.json"
NY = ZoneInfo("America/New_York")
QUIET = ((16, 20), (17, 5))            # the daily pass on the live site, New York time, weekdays
MORNING = ((6, 25), (7, 0))            # the live site's morning catch-up
STEPS = ("fetch", "run")
STEP_TIMEOUT = 3 * 3600
NAME_RE = re.compile(r"[\w.-]{1,60}")
SCRIPT_RE = re.compile(r"scripts/[\w.-]+\.py")


def data_dir() -> Path:
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    return Path(Settings().data_dir).expanduser().resolve()


def runner_dir(data: Path) -> Path:
    d = data / "research" / "runner"
    d.mkdir(parents=True, exist_ok=True)
    return d


def refuse_live(data: Path) -> str | None:
    """Words for why this folder is refused, or None. The live site is ~/abg with ~/abg-data."""
    if data.name == "abg-data" or ROOT.name == "abg":
        return "refused: this is the live site's folder; the runner works on the test site only"
    if os.environ.get("ABG_BATCH_RUNNER", "").lower() != "yes":
        return "off: set ABG_BATCH_RUNNER=yes in the test site's environment to allow it"
    return None


def quiet_now(now: dt.datetime) -> str | None:
    t = (now.hour, now.minute)
    if now.weekday() < 5 and QUIET[0] <= t < QUIET[1]:
        return "quiet hours: the live site's daily pass (16:20 to 17:05 New York time)"
    if now.weekday() < 5 and MORNING[0] <= t < MORNING[1]:
        return "quiet hours: the live site's morning catch-up"
    return None


def paused(rd: Path, now: dt.datetime) -> str | None:
    f = rd / "PAUSE"
    if not f.exists():
        return None
    try:
        p = json.loads(f.read_text())
    except ValueError:
        return "paused"
    until, start = p.get("until"), p.get("from")
    try:
        if until and now >= dt.datetime.fromisoformat(until):
            f.unlink()
            return None
        if start and now < dt.datetime.fromisoformat(start):
            return None                                  # a pause set ahead of time has not begun
    except ValueError:
        pass
    return f"paused: {p.get('why') or 'no reason given'}" + (f" (until {until})" if until else "")


def valid_entry(e) -> str | None:
    if not isinstance(e, dict):
        return "not an object"
    if not NAME_RE.fullmatch(str(e.get("name") or "")):
        return "bad name"
    if not SCRIPT_RE.fullmatch(str(e.get("script") or "")) or not (ROOT / e["script"]).is_file():
        return "script must be an existing file under scripts/"
    if not re.fullmatch(r"[0-9a-f]{16}", str(e.get("fingerprint") or "")):
        return "fingerprint must be 16 hex characters"
    if not isinstance(e.get("ledger_before"), int):
        return "ledger_before must be a whole number"
    if e.get("not_before") is not None:
        try:
            dt.datetime.fromisoformat(str(e["not_before"]))
        except ValueError:
            return "not_before must be a date and time like 2026-12-05T17:05"
    if e.get("trials") is not None and not (isinstance(e["trials"], int) and e["trials"] >= 0):
        return "trials must be a whole number of 0 or more"
    steps = e.get("steps", ["run"])
    if not isinstance(steps, list) or not steps or any(s not in STEPS for s in steps):
        return "steps may only be fetch and run"
    return None


def load_queue(path: Path = QUEUE) -> list[dict]:
    if not path.exists():
        return []
    q = json.loads(path.read_text())
    return q if isinstance(q, list) else []


def _run(args: list[str], log, timeout: int = STEP_TIMEOUT) -> int:
    log.write(f"\n$ {' '.join(args)}\n")
    log.flush()
    try:
        return subprocess.run(args, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        log.write("\nstopped: the step ran past its time limit\n")
        return 124


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def ledger_trials() -> int:
    import run_guard as RG
    return RG.trials(ROOT / "docs" / "ledger.csv")


def next_count(queue: list[dict] | None = None, have: int | None = None) -> int:
    """The one place to claim a ledger count: the committed count or, if higher, the end of the last queued claim."""
    q = load_queue() if queue is None else queue
    have = ledger_trials() if have is None else have
    return max([have] + [e["ledger_before"] + e["trials"] for e in q if isinstance(e.get("trials"), int)
                         and isinstance(e.get("ledger_before"), int)])


def preflight(script: str, extra: list[str], log) -> str | None:
    """None if the fetch fits the step limit or the script has no preflight step; else why it would not."""
    if "preflight" not in (ROOT / script).read_text():
        log.write("\npreflight: the script has none; fetch runs unchecked\n")
        return None
    r = subprocess.run([sys.executable, "-W", "ignore", script, "preflight", *extra], cwd=ROOT, capture_output=True, text=True, timeout=600)
    log.write(f"\n$ {script} preflight\n{r.stdout[-2000:]}{r.stderr[-2000:]}")
    try:
        plan = json.loads(r.stdout.strip().splitlines()[-1])
        if plan.get("per_minute") is None:
            log.write("preflight: no rate limit known; fetch runs unchecked\n")
            return None
        minutes = float(plan["calls"]) / float(plan["per_minute"])
    except (ValueError, KeyError, IndexError, ZeroDivisionError, TypeError):
        return "preflight did not print {\"calls\": n, \"per_minute\": r}; nothing was fetched"
    if minutes > 0.8 * STEP_TIMEOUT / 60:
        return f"preflight: {plan['calls']} calls at {plan['per_minute']}/min is about {minutes:.0f} minutes, past 80% of the {STEP_TIMEOUT // 60}-minute step limit; nothing was fetched"
    log.write(f"preflight: about {minutes:.0f} minutes, inside the limit\n")
    return None


def new_ledger_rows() -> list[str]:
    out = _git("diff", "--unified=0", "--", "docs/ledger.csv").stdout
    return [ln[1:] for ln in out.splitlines() if ln.startswith("+") and not ln.startswith("+++")]


def write_status(rd: Path, name: str, st: dict) -> None:
    (rd / f"{name}.json").write_text(json.dumps(st, indent=1))


def status(rd: Path) -> dict:
    """Everything a reader needs: the queue as this server sees it, each batch's status and its log tail."""
    out = []
    for e in load_queue():
        bad = valid_entry(e)
        name = str(e.get("name")) if isinstance(e, dict) else "?"
        f = rd / f"{name}.json" if NAME_RE.fullmatch(name) else None
        st = json.loads(f.read_text()) if f is not None and f.exists() else {"status": "waiting"}
        log = rd / f"{name}.log" if f is not None else None
        text = log.read_text(errors="replace") if log is not None and log.exists() else ""
        out.append({"name": name, "script": e.get("script") if isinstance(e, dict) else None, "invalid": bad, **st,
                    "log_head": text[:2500], "log_tail": text[-14000:] if len(text) > 2500 else ""})
    for f in sorted(rd.glob("lab_*.json")):                 # the Lab's builds (they are not in docs/batch_queue.json)
        st = json.loads(f.read_text())
        log = rd / f"{f.stem}.log"
        text = log.read_text(errors="replace") if log.exists() else ""
        out.append({"name": f.stem, "script": "scripts/lab_build.py", "invalid": None, **st, "log_head": text[:2500], "log_tail": text[-14000:] if len(text) > 2500 else ""})
    last = rd / "last_tick.json"
    return {"paper_only": True, "places_orders": False, "site": "test", "queue": out,
            "last_tick": json.loads(last.read_text()) if last.exists() else None, "paused": paused(rd, dt.datetime.now(NY))}


def tick(now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now(NY)
    data = data_dir()
    why = refuse_live(data)
    if why:
        return {"did": "nothing", "why": why}
    rd = runner_dir(data)
    PUBLISHED.clear()
    res = _tick(rd, now)
    if PUBLISHED:
        res = {**res, "published": list(PUBLISHED)}
    (rd / "last_tick.json").write_text(json.dumps({"at": now.isoformat(timespec="seconds"), **res}))
    return res


PUBLISHED: list = []


def _publish(rd: Path) -> None:
    """Finished batches go to GitHub by themselves (scripts/runner_publish.py): the ledger row to next, the logs to the
    runner-results branch. Off unless ABG_RUNNER_PUBLISH=yes and the write key exists. A failure never stops the runner."""
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import runner_publish as RP
        PUBLISHED.extend(x for x in RP.publish_pending(rd) if "batch" in x)
    except Exception as e:  # noqa: BLE001
        PUBLISHED.append({"error": f"{type(e).__name__}: {e}"[:300]})


def _tick(rd: Path, now: dt.datetime) -> dict:
    why = paused(rd, now) or quiet_now(now)
    if why:
        return {"did": "nothing", "why": why}
    lock = (rd / "lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return {"did": "nothing", "why": "a batch is still running"}
    _git("checkout", "--", "docs/ledger.csv")
    _publish(rd)                                          # before the pull, so a row it pushes is read in this tick
    from abg.research_bot.ops import pull_next          # one puller at a time with the ops tick (shared lock in .git)
    code, why_pull = pull_next(ROOT)
    if code != 0:
        return {"did": "nothing", "why": "git pull failed: " + why_pull}
    sys.path.insert(0, str(ROOT / "scripts"))
    for e in load_queue():
        bad = valid_entry(e)
        if bad:
            return {"did": "nothing", "why": f"queue entry {e.get('name') if isinstance(e, dict) else '?'} is not valid: {bad}"}
        f = rd / f"{e['name']}.json"
        prev = json.loads(f.read_text()) if f.exists() else {}
        if prev.get("status") in ("done", "failed") and prev.get("fingerprint") == e["fingerprint"]:
            continue                                   # finished (or failed: a failed batch waits for a new registration)
        nb = e.get("not_before")
        if nb and now < dt.datetime.fromisoformat(nb).replace(tzinfo=NY):
            return {"did": "nothing", "why": f"{e['name']} is set not to start before {nb} New York time"}
        have = ledger_trials()
        # A build a person approved in the Lab goes ahead of the next registered batch that has not started (Dec 7 2026:
        # with a batch always queued, builds never got a turn). It adds one trial, so that batch then waits to be
        # registered again at the new count; every waiting build runs before it, so it is displaced once.
        if have >= e["ledger_before"] and prev.get("status") != "running":
            lb = next_lab_build(rd)
            if isinstance(lb, dict):
                return {**_run_batch(rd, lb, now), "ahead_of": e["name"]}
        if have != e["ledger_before"]:
            return {"did": "nothing", "why": f"{e['name']} expects the ledger at {e['ledger_before']}, it reads {have}: "
                                              + ("waiting for the earlier row to be committed on next" if have < e["ledger_before"] else
                                                 "a Lab build or another run added trials; it must be registered again at the new count")}
        return _run_batch(rd, e, now)
    e = next_lab_build(rd)                                # no registered batch is waiting: the Lab's approved builds
    if isinstance(e, str):
        return {"did": "nothing", "why": e}
    if e is not None:
        return _run_batch(rd, e, now)
    return {"did": "nothing", "why": "the queue is empty or finished"}


def next_lab_build(rd: Path) -> dict | str | None:
    """The oldest approved Lab build (abg/research_bot/builder.py) as a queue entry, a reason to wait, or None.
    A build waits while any earlier run's ledger row is not yet committed on next: the count must be settled first."""
    sys.path.insert(0, str(ROOT))
    from abg.research_bot import builder as BD
    data = rd.parents[1]
    have = ledger_trials()
    for f in sorted(rd.glob("*.json")):
        if f.name.endswith(".grade.json") or f.name == "last_tick.json" or ".failed-" in f.name:
            continue
        try:
            st = json.loads(f.read_text())
        except ValueError:
            continue
        for row in st.get("ledger_rows") or []:
            parts = row.split(",")
            if len(parts) > 4 and parts[4].strip().isdigit() and int(parts[4]) > have:
                return f"{f.stem}'s ledger row ({parts[4]}) is not committed on next yet; Lab builds wait for it"
    try:
        BD.adopt_live(data)                           # builds approved on the live site, where live could not hand them over
    except OSError:
        pass
    waiting = [b for b in BD.builds(data).values() if b.get("status") == "approved"]
    waiting.sort(key=lambda b: b.get("approved_at") or "")
    for b in waiting:
        name = f"lab_{b['id']}"
        prev = rd / f"{name}.json"
        if prev.exists() and json.loads(prev.read_text()).get("status") in ("done", "failed", "running"):
            continue
        return {"name": name, "script": "scripts/lab_build.py", "fingerprint": b["fingerprint"], "ledger_before": have,
                "steps": ["run"], "args": [b["id"]]}
    return None


def _run_batch(rd: Path, e: dict, now: dt.datetime) -> dict:
    py, name = sys.executable, e["name"]
    st = {"status": "running", "fingerprint": e["fingerprint"], "started": now.isoformat(timespec="seconds"), "ledger_before": e["ledger_before"],
          "commit": _git("rev-parse", "--short", "HEAD").stdout.strip()}
    write_status(rd, name, st)
    with (rd / f"{name}.log").open("w") as log:
        extra = [str(x) for x in e.get("args") or []]             # a Lab build's id; git queue entries carry none
        fp = subprocess.run([py, e["script"], "fingerprint", *extra], cwd=ROOT, capture_output=True, text=True, timeout=600)
        log.write(f"$ {e['script']} fingerprint\n{fp.stdout}{fp.stderr}")
        if fp.returncode != 0 or e["fingerprint"] not in fp.stdout:
            st.update(status="failed", why="the script does not print the registered fingerprint; nothing was run")
        else:
            for step in e.get("steps", ["run"]):
                if step == "fetch":
                    why = preflight(e["script"], extra, log)
                    if why:
                        st.update(status="failed", why=why)
                        break
                code = _run([py, "-W", "ignore", e["script"], step, *extra], log)
                if code != 0:
                    st.update(status="failed", why=f"step {step} ended with code {code}; see the log")
                    break
            else:
                st["status"] = "done"
    st["ledger_rows"] = new_ledger_rows()
    st["ended"] = dt.datetime.now(NY).isoformat(timespec="seconds")
    _git("checkout", "--", "docs/ledger.csv")          # the row is committed by hand from the status file
    write_status(rd, name, st)
    return {"did": "ran", "batch": name, "status": st["status"], "why": st.get("why")}


def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else ""
    if cmd == "tick":
        print(json.dumps(tick()))
    elif cmd == "status":
        s = status(runner_dir(data_dir()))
        for b in s["queue"]:
            b.pop("log_head", None)
            b["log_tail"] = b.get("log_tail", "")[-600:]
        print(json.dumps(s, indent=1))
    elif cmd == "next-count":
        print(next_count())
    elif cmd == "pause":
        ny = lambda x: dt.datetime.fromisoformat(x).replace(tzinfo=NY).isoformat(timespec="minutes")     # noqa: E731
        until, start = (ny(argv[2]) if len(argv) > 2 else None), (ny(argv[3]) if len(argv) > 3 else None)
        (runner_dir(data_dir()) / "PAUSE").write_text(json.dumps({"why": argv[1] if len(argv) > 1 else "paused by hand", "until": until, "from": start,
                                                                    "at": dt.datetime.now(NY).isoformat(timespec="seconds")}))
        print("paused" + (f" from {start}" if start else "") + (f" until {until}" if until else ""))
    elif cmd == "resume":
        f = runner_dir(data_dir()) / "PAUSE"
        if f.exists():
            f.unlink()
        print("resumed")
    else:
        sys.exit('usage: python scripts/batch_runner.py tick | status | next-count | pause "<why>" [until YYYY-MM-DDTHH:MM] [from YYYY-MM-DDTHH:MM] | resume')


if __name__ == "__main__":
    main(sys.argv[1:])
