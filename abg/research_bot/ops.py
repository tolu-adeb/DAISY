"""Hands-off operations for the TEST site (items 1-4 of the hands-off plan, Toluwani's yes Dec 5, 8:15 PM ET):

1. an allow-listed ops job queue: ``docs/ops_queue.json`` on ``next`` names jobs by id; a timer on the test site runs each
   new id once, from a fixed list of read-mostly jobs (no free-form commands), saves the output with secrets scrubbed
   and can post a short line to the test Discord channel;
2. the automation policy (``docs/automation_policy.yaml``): a DRAFT until Toluwani signs it; signing writes its hash to a
   hash-chained log; a changed file after signing shows a red light. Nothing acts on the policy yet;
3. auto-grading of finished runner batches against the registered verdict and protocol v3.3's profit factor goal,
   saved beside the runner's status (the rules are read, never changed);
4. a daily digest with status lights (Numerai's words: pending, running, success, error, failed).

It refuses the live site's folder, places no order, opens no holdout and changes no rule. Moving live to the test site's
version is live_sync.py's job (ABG_LIVE_SYNC=yes, Toluwani's standing ask of Dec 6 2026), not a queue job.
Research, not a signal. Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parents[2]
QUEUE = ROOT / "docs" / "ops_queue.json"
POLICY = ROOT / "docs" / "automation_policy.yaml"
ID_RE = re.compile(r"[\w.-]{1,60}")
LIGHTS = ("success", "pending", "running", "error", "failed")
TEST_PORT, LIVE_PORT = 8001, 8000

# --------------------------------------------------------------------------- secrets never leave the server
_SECRET = [re.compile(p, re.I) for p in (
    r"https://(?:\w+\.)?discord(?:app)?\.com/api/webhooks/\S+",
    r"(?:token|secret|key|password|webhook)[\"']?\s*[:=]\s*\S+",
    r"\b(?:sk|pk|AK|PK)[A-Za-z0-9_-]{16,}\b",
    r"\b[A-Za-z0-9_-]{40,}\b",
)]


def scrub(text: str) -> str:
    for p in _SECRET:
        text = p.sub("[hidden]", text)
    return text


def research_home(data: Path) -> Path:
    """Where the batch runner and the ops queue keep their files. The live site's research/books is a symlink into the
    test site's data folder (the runner and the ops timer run there only), so live reads the test site's runner and
    ops files through it, read-only. Without the symlink: this site's own research folder."""
    b = Path(data) / "research" / "books"
    return b.resolve().parent if b.is_symlink() else Path(data) / "research"


def ops_dir(data: Path) -> Path:
    d = research_home(data) / "ops"
    d.mkdir(parents=True, exist_ok=True)
    return d


def refuse_live(data: Path, root: Path = ROOT) -> str | None:
    if Path(data).name == "abg-data" or root.name == "abg":
        return "refused: this is the live site's folder; the ops queue works on the test site only"
    return None


# --------------------------------------------------------------------------- 1. the allow-list
def _sh(args: list[str], timeout: int = 120) -> tuple[int, str]:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr)
    except FileNotFoundError:
        return 127, f"{args[0]}: not installed"
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout} s"


def pull_next(repo: Path = ROOT, tries: int = 3) -> tuple[int, str]:
    """Fast-forward ``repo`` to origin/next. The batch runner and the ops tick both pull the test checkout, often in the
    same second: two ``git pull`` runs write one FETCH_HEAD and the merge then sees two heads ("Cannot fast-forward to
    multiple branches"). So: one puller at a time (a lock file in .git), fetch into origin/next, merge that ref (never
    FETCH_HEAD), and try again on a busy ref."""
    import fcntl
    import time
    lockf = Path(repo) / ".git" / "abg-pull.lock"
    txt = ""
    paper = (Path(repo) / ".git" / "abg-paper.lock").open("w")   # the nightly paper run holds it: never change its code mid-run
    try:
        fcntl.flock(paper, fcntl.LOCK_SH | fcntl.LOCK_NB)   # shared: pullers never block each other, only a paper run (LOCK_EX)
    except OSError:
        paper.close()
        return 1, "paper run in progress, pull skipped until it ends"
    with paper, lockf.open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        for i in range(tries):
            code, txt = _sh(["git", "-C", str(repo), "fetch", "-q", "origin", "+refs/heads/next:refs/remotes/origin/next"], timeout=180)
            if code == 0:
                code, txt = _sh(["git", "-C", str(repo), "merge", "-q", "--ff-only", "refs/remotes/origin/next"], timeout=120)
                if code == 0:
                    return 0, ""
            time.sleep(3 * (i + 1))
    return 1, txt.strip()[-300:]


def _health(port: int) -> str:
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=15) as r:
            return str(r.status)
    except Exception as e:                     # noqa: BLE001 - a status word, never a traceback
        code = getattr(e, "code", None)
        return str(code) if code else type(e).__name__


def _job_health(data, args):
    return 0, json.dumps({"test": _health(TEST_PORT), "live": _health(LIVE_PORT)})


def _job_heads(data, args):
    out = {}
    for name, path in (("test", ROOT), ("live", Path.home() / "abg")):
        code, txt = _sh(["git", "-C", str(path), "log", "-1", "--format=%h %cs %s"])
        out[name] = txt.strip()[:160] if code == 0 else "not in data"
    return 0, json.dumps(out)


def _job_services(data, args):
    code, txt = _sh(["systemctl", "is-active", "abg", "abg-next", "abg-batch-runner.timer", "abg-ops.timer"])
    names = ["abg (live)", "abg-next (test)", "batch runner timer", "ops timer"]
    return 0, json.dumps(dict(zip(names, txt.split())))


def _job_restart_test(data, args):
    code, txt = _sh(["sudo", "-n", "systemctl", "restart", "abg-next"], timeout=150)
    if code != 0:
        return code, "restart refused or failed: " + txt.strip()[-300:]
    import time
    for _ in range(30):
        time.sleep(3)
        if _health(TEST_PORT) == "200":
            return 0, "test site restarted, health 200"
    return 1, "test site restarted but health is not 200 after 90 s"


def _job_logs_test(data, args):
    # fixed arguments: the server's sudo rule allows exactly this command and nothing wider
    return _sh(["sudo", "-n", "journalctl", "-u", "abg-next", "-n", "100", "--no-pager"])


def _job_runner_status(data, args):
    code, txt = _sh([str(ROOT / ".venv" / "bin" / "python"), str(ROOT / "scripts" / "batch_runner.py"), "status"], timeout=60)
    return code, txt


def _job_paper_files(data, args):
    p = Path(data) / "research" / "paper"
    rows = []
    for f in sorted(p.glob("*"))[:300] if p.exists() else []:
        if f.is_file():
            st = f.stat()
            rows.append(f"{dt.datetime.fromtimestamp(st.st_mtime, NY):%Y-%m-%d %H:%M}  {st.st_size:>9}  {f.name}")
    return 0, "\n".join(rows) or "no paper folder"


def _job_disk(data, args):
    u = shutil.disk_usage(Path.home())
    code, mem = _sh(["free", "-m"])
    return 0, f"disk: {u.used / 2**30:.1f} GB used of {u.total / 2**30:.1f} GB ({u.free / 2**30:.1f} GB free)\n{mem}"


def _job_crontab(data, args):
    code, txt = _sh(["crontab", "-l"])
    return 0, "\n".join(ln for ln in txt.splitlines() if "paper_" in ln or "batch" in ln) or "no paper or batch line"


def _job_rerun_batch(data, args):
    """A failed batch waits for a new registration; this clears its failed status so the runner tries it once more.
    The runner's own gates still hold: the registered fingerprint and the ledger count."""
    name = str(args.get("name", ""))
    if not ID_RE.fullmatch(name):
        return 2, "not a batch name"
    f = Path(data) / "research" / "runner" / f"{name}.json"
    if not f.exists():
        return 2, f"no runner status for {name}"
    st = json.loads(f.read_text())
    if st.get("status") != "failed":
        return 2, f"{name} is {st.get('status')}, not failed: nothing to re-run"
    f.rename(f.with_name(f"{name}.failed-{dt.datetime.now(NY):%Y%m%d-%H%M%S}.json"))
    return 0, f"{name}: failed status set aside; the runner picks it up at its next tick if its gates pass"


def _job_reconcile(data, args):
    """Alpaca paper positions against DAISY's books (scripts/paper_reconcile.py). Read-only: it sends nothing."""
    return _sh([str(ROOT / ".venv" / "bin" / "python"), str(ROOT / "scripts" / "paper_reconcile.py")], timeout=120)


def _job_digest(data, args):
    d = digest(data, write=True)
    return 0, json.dumps({"lights": {k: v["light"] for k, v in d["lights"].items()}, "headline": d["headline"]})


def _job_grade(data, args):
    name = str(args.get("name", ""))
    if not ID_RE.fullmatch(name):
        return 2, "not a batch name"
    return 0, json.dumps(grade_batch(data, name, write=True))


JOBS = {
    "health": (_job_health, "Health of the test and live sites (read-only)"),
    "heads": (_job_heads, "Which commit each site runs (read-only)"),
    "services": (_job_services, "Whether the four services are running (read-only)"),
    "restart_test": (_job_restart_test, "Restart the TEST site and wait for health 200"),
    "logs_test": (_job_logs_test, "The test site's last 100 log lines"),
    "runner_status": (_job_runner_status, "The batch runner's queue and statuses (read-only)"),
    "paper_files": (_job_paper_files, "The paper folder's files with times and sizes (read-only)"),
    "disk": (_job_disk, "Disk and memory (read-only)"),
    "crontab": (_job_crontab, "The paper and batch lines of the crontab (read-only)"),
    "rerun_batch": (_job_rerun_batch, "Let the runner retry one FAILED batch (args: name); its gates still apply"),
    "grade": (_job_grade, "Grade one finished batch again (args: name)"),
    "digest": (_job_digest, "Build the daily digest now"),
    "reconcile": (_job_reconcile, "Alpaca paper positions against the books (read-only)"),
}


def valid_entry(e) -> str | None:
    if not isinstance(e, dict):
        return "not an object"
    if not ID_RE.fullmatch(str(e.get("id", ""))):
        return "id must be letters, digits, dot, dash or underscore"
    if e.get("job") not in JOBS:
        return f"job {e.get('job')!r} is not on the allow-list"
    if not isinstance(e.get("args", {}), dict) or any(not isinstance(v, (str, int)) for v in e.get("args", {}).values()):
        return "args must be a flat object of words or numbers"
    return None


def load_queue(path: Path = QUEUE) -> list:
    try:
        q = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    return q if isinstance(q, list) else []


def run_pending(data: Path, queue: list | None = None, post=None) -> list[dict]:
    """Run every queue entry this server has not run yet, in order. Each id runs once."""
    od = ops_dir(data)
    done_dir = od / "done"
    done_dir.mkdir(exist_ok=True)
    out = []
    for e in (load_queue() if queue is None else queue):
        bad = valid_entry(e)
        if bad:
            out.append({"id": str(e.get("id", "?")) if isinstance(e, dict) else "?", "status": "failed", "why": bad})
            continue
        f = done_dir / f"{e['id']}.json"
        if f.exists():
            continue
        start = dt.datetime.now(NY)
        try:
            code, txt = JOBS[e["job"]][0](data, e.get("args", {}))
        except Exception as x:                 # noqa: BLE001 - one job failing never stops the queue
            code, txt = 1, f"{type(x).__name__}: {str(x)[:300]}"
        rec = {"id": e["id"], "job": e["job"], "args": e.get("args", {}), "status": "success" if code == 0 else "error", "code": code,
               "started": start.isoformat(timespec="seconds"), "ended": dt.datetime.now(NY).isoformat(timespec="seconds"),
               "output": scrub(str(txt))[-12000:]}
        f.write_text(json.dumps(rec, indent=1))
        out.append(rec)
        if post:
            post(f"ops {rec['id']} · {rec['job']} · {rec['status']}\n{rec['output'][:1500]}")
    return out


def server_state(data: Path, now: dt.datetime | None = None) -> tuple[dict, dict]:
    """What the runner, the live sync and the ops queue are doing, for results/_server/state.json on runner-results.
    Returns (payload, key): the key holds only what matters for a change (no clock times), so a push happens on change."""
    now = now or dt.datetime.now(NY)
    rd = research_home(data) / "runner"
    def _j(f):
        try:
            return json.loads(f.read_text())
        except (OSError, ValueError):
            return None
    last = _j(rd / "last_tick.json") or {}
    running = []
    for f in sorted(rd.glob("*.json")) if rd.exists() else []:
        if f.name.endswith(".grade.json") or f.name == "last_tick.json" or ".failed-" in f.name:
            continue
        st = _j(f) or {}
        if st.get("status") == "running":
            running.append({"name": f.stem, "step": st.get("step"), "started": st.get("started") or st.get("at")})
    pause = rd / "PAUSE"
    paused = (pause.read_text()[:300] or "paused") if pause.exists() else None
    from . import live_sync as LS
    ls = (LS.state(data) or {}).get("last") or {}
    ops = [{k: r.get(k) for k in ("id", "job", "status", "ended")} for r in results(data, 3)]
    runner = {k: last.get(k) for k in ("did", "why", "batch", "status")}
    summary = (f"running {running[0]['name']} ({running[0]['step']})" if running else
               f"paused: {paused[:60]}" if paused else f"runner {runner.get('did') or '?'}: {runner.get('why') or runner.get('batch') or ''}")
    from . import maint as MT
    mt = MT.state_for_bot(data)
    payload = {"checked": now.isoformat(timespec="seconds"), "summary": summary, "runner_last_tick": last, "running": running,
               "paused": paused, "live_sync": ls, "ops_latest": ops, "maint": mt,
               "note": "Written by the test site's ops tick when something changes. Research, not advice."}
    key = {"runner": runner, "running": [(r["name"], r["step"]) for r in running], "paused": paused,
           "live_sync": (ls.get("step"), ls.get("light")), "ops": [(o["id"], o["status"]) for o in ops],
           "maint": ([i["id"] for i in mt["issues"]], sorted(mt["decisions"].items()), mt["switch"]["automerge"], bool(mt["switch"]["paused"]),
                     (mt.get("rescue") or {}).get("held"), (mt.get("rescue") or {}).get("status"))}
    return payload, key


def results(data: Path, limit: int = 40) -> list[dict]:
    d = ops_dir(data) / "done"
    fs = sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit] if d.exists() else []
    out = []
    for f in fs:
        try:
            out.append(json.loads(f.read_text()))
        except ValueError:
            continue
    return out


# --------------------------------------------------------------------------- 2. the policy file
def policy_hash(path: Path = POLICY) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def _sig_file(data: Path) -> Path:
    return ops_dir(data) / "policy_signatures.jsonl"


def policy_state(data: Path, path: Path = POLICY) -> dict:
    """draft (never signed), signed (the file matches the last signature) or changed (edited after signing: red light)."""
    h, rows, prev, ok = policy_hash(path), [], "", True
    f = _sig_file(data)
    for line in (f.read_text().splitlines() if f.exists() else []):
        try:
            r = json.loads(line)
        except ValueError:
            ok = False
            continue
        body = {k: v for k, v in r.items() if k != "hash"}
        if r.get("prev") != prev or r.get("hash") != hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]:
            ok = False
        prev = r.get("hash") or prev
        rows.append(r)
    last = rows[-1] if rows else None
    state = "draft" if last is None else "signed" if last.get("policy_hash") == h else "changed"
    return {"file": "docs/automation_policy.yaml", "hash": h, "state": state, "chain_ok": ok, "signed": last,
            "acts_on_it": False, "note": "Drafted for a one-time signature. Nothing acts on it yet: items 5 and 6 of the plan need their own yes."}


def sign_policy(data: Path, by: str, path: Path = POLICY) -> dict:
    """Toluwani's one-time signature: the file's hash goes into a hash-chained log. Run by hand on the server only."""
    st = policy_state(data, path)
    if st["hash"] is None:
        raise ValueError("no policy file")
    if st["state"] == "signed":
        raise ValueError("this exact policy is already signed")
    row = {"policy_hash": st["hash"], "by": " ".join(str(by).split())[:40] or "Toluwani",
           "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "prev": (st["signed"] or {}).get("hash") or ""}
    row["hash"] = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()[:16]
    with _sig_file(data).open("a") as fh:
        fh.write(json.dumps(row) + "\n")
    return row


# --------------------------------------------------------------------------- 3. grading a finished batch
GRADE_WORDS = {"proven": "passes both goals with no warning (paper trading is still its final exam)",
               "hindsight": "cleared its bars but is labelled hindsight: not counted as a pass",
               "promising": "worth watching, short of a bar", "failed": "failed its own bars or the keeping floor"}


def grade_batch(data: Path, name: str, write: bool = False) -> dict:
    """Read-only grade of one batch's results with the Lab's own reading: the registered verdict, Sharpe against 1.2 and
    protocol v3.3's profit factor goal. An exam file reports its own exam_passed. No rule is applied that is not already
    in the registered script or in protocol v3.3."""
    from . import lab as LB
    data = Path(data)
    raw = LB._load(data / "research" / "books" / f"{name}.json")
    out = {"batch": name, "graded": dt.datetime.now(NY).isoformat(timespec="seconds"), "rows": [], "exam": None}
    if isinstance(raw, dict) and name.startswith("exam"):
        out["exam"] = {"exam_passed": raw.get("exam_passed"), "keys": sorted(raw)[:30]}
    else:
        v = LB.view(data)
        for t in v["tests"]:
            if t["file"] != name and t["batch"] != name:
                continue
            c, g = t["card"], t["pf_goal"]
            res = ((raw or {}).get("results") or {}).get(t["name"]) if isinstance(raw, dict) else None
            dsr = next((res[k] for k in ("dsr", "deflated_sharpe", "dsr_prob") if isinstance(res, dict) and isinstance(res.get(k), (int, float))), None)
            out["rows"].append({"id": t["id"], "name": c["plain_name"], "test": t["name"], "verdict": t["verdict"], "group": c["group"],
                                "words": GRADE_WORDS[c["group"]], "sharpe": t["headline"], "cagr": t["cagr"], "spy_cagr": t["spy_cagr"],
                                "max_dd": t["max_dd"], "pf_monthly": g["monthly"], "pf_goal_met": g["meets"], "evidence_t": t["t"], "bar": t["t_bar"],
                                "dsr": dsr, "hindsight": bool(t.get("hindsight")), "why": c["why_not"]})
        out["rows"].sort(key=lambda r: ("proven hindsight promising failed".split().index(r["group"]), -(r["sharpe"] or -9)))
    out["line"] = (f"{name}: exam_passed {out['exam']['exam_passed']}" if out["exam"] else
                   f"{name}: {len(out['rows'])} results; " + (", ".join(f"{r['name']} {r['group']} ({'not in data' if r['sharpe'] is None else format(r['sharpe'], '.2f')})" for r in out["rows"][:4]) or "no result rows found"))
    if write:
        (data / "research" / "runner").mkdir(parents=True, exist_ok=True)
        (data / "research" / "runner" / f"{name}.grade.json").write_text(json.dumps(out, indent=1))
    return out


def grades(data: Path) -> dict:
    d = research_home(data) / "runner"
    out = {}
    for f in sorted(d.glob("*.grade.json")) if d.exists() else []:
        try:
            out[f.name[:-len(".grade.json")]] = json.loads(f.read_text())
        except ValueError:
            continue
    return out


# --------------------------------------------------------------------------- 4. the digest
def _last_bar(data: Path) -> str | None:
    db = Path(data) / "stocks.sqlite3"
    if not db.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
        try:
            r = con.execute("SELECT MAX(day) FROM bars WHERE symbol='SPY'").fetchone()
        finally:
            con.close()
        return str(r[0])[:10] if r and r[0] else None
    except sqlite3.Error:
        return None


def _last_session(now: dt.datetime) -> str:
    """The latest NYSE session whose close has passed (weekends and exchange holidays skipped)."""
    from abg.live.market_hours import is_trading_day
    d = now.date() if now.time() >= dt.time(16, 30) else now.date() - dt.timedelta(days=1)
    while not is_trading_day(d):
        d -= dt.timedelta(days=1)
    return d.isoformat()


def _light(state: str, words: str, **extra) -> dict:
    assert state in LIGHTS
    return {"light": state, "words": words, **extra}


def digest(data: Path, now: dt.datetime | None = None, write: bool = False) -> dict:
    from . import lab as LB
    from . import paper_desk as PD
    data, now = Path(data), now or dt.datetime.now(NY)
    want = _last_session(now)
    lights = {}
    bar = _last_bar(data)
    lights["data"] = (_light("success", f"SPY bars through {bar}") if bar and bar >= want else
                      _light("error", f"SPY bars end {bar}, the last session was {want}") if bar else _light("failed", "no bar store on this server"))
    tj = data / "stocks" / "today.json"
    tj = tj if tj.exists() else next(iter(sorted(data.glob("**/today.json"))), None)
    if tj is not None:
        day = dt.datetime.fromtimestamp(tj.stat().st_mtime, NY)
        lights["daily_pass"] = _light("success" if day.date().isoformat() >= want else "error", f"the desk's daily pass last wrote {day:%a %b %d, %I:%M %p} ET")
    else:
        lights["daily_pass"] = _light("pending", "no daily pass file on this server yet")
    rd = research_home(data) / "runner"
    sts = {}
    for f in sorted(rd.glob("*.json")) if rd.exists() else []:
        if f.name.endswith(".grade.json") or f.name == "last_tick.json" or ".failed-" in f.name:
            continue
        try:
            sts[f.stem] = json.loads(f.read_text()).get("status")
        except ValueError:
            continue
    run = [k for k, s in sts.items() if s == "running"]
    bad = [k for k, s in sts.items() if s == "failed"]
    lights["batches"] = (_light("failed", f"failed: {', '.join(bad)}") if bad else _light("running", f"running: {', '.join(run)}") if run
                         else _light("success", f"{sum(1 for s in sts.values() if s == 'done')} batches done, none running") if sts else _light("pending", "no batch has run on the test site's runner"))
    pv = PD.view(data)
    as_of = max((b["as_of"] for b in pv["books"] if b.get("as_of")), default=None)
    prev_session = _last_session(now - dt.timedelta(days=1)) if now.time() < dt.time(22, 50) else want
    lights["paper"] = (_light("success", f"{len(pv['books'])} paper accounts, last close {as_of}") if as_of and as_of >= prev_session else
                       _light("error", f"paper accounts last updated {as_of}; the nightly run should cover {prev_session}") if as_of else
                       _light("pending", "no paper account yet"))
    al = pv["alpaca"]
    rec = al.get("reconcile") or {}
    mism = [r for r in (rec.get("rows") or []) if isinstance(r, dict) and r.get("ok") is False]
    try:                                                   # the nightly reconciliation (scripts/paper_reconcile.py), every account
        nightly = json.loads((Path(data) / "research" / "paper" / "reconcile.json").read_text())
        mism += [r for a in (nightly.get("accounts") or {}).values() for r in a.get("rows") or [] if r.get("ok") is False]
    except (OSError, ValueError):
        pass
    lights["alpaca"] = (_light("failed", f"{len(mism)} positions do not match the internal books") if mism else
                        _light("success" if al["mode"] in ("dry run", "sending") else "pending", al["words"]))
    pol = policy_state(data)
    lights["policy"] = _light({"signed": "success", "draft": "pending", "changed": "failed"}[pol["state"]],
                              {"signed": "signed; the file matches the signature", "draft": "drafted, waiting for your signature",
                               "changed": "the policy file changed after it was signed"}[pol["state"]])
    ops = results(data, 10)
    lights["ops"] = (_light("error", f"last job {ops[0]['id']} ({ops[0]['job']}) ended {ops[0]['status']}") if ops and ops[0]["status"] != "success" else
                     _light("success", f"last job {ops[0]['id']} ({ops[0]['job']}) succeeded") if ops else _light("pending", "no ops job has run yet"))
    from . import live_sync as LS
    ls = LS.state(data)
    if ls and ls.get("last"):
        lights["live_sync"] = _light(ls["last"]["light"] if ls["last"].get("light") in LIGHTS else "pending", ls["last"]["words"])
    try:                                                   # the maintenance bot: fixes waiting for Toluwani, a pause
        from . import maint as MT
        dk = MT.deck(data, now)
        wt = sum(1 for i in ((dk.get("watch") or {}).get("issues") or []) if i.get("confirmed"))
        lights["fixes"] = (_light("failed", f"bot merging paused: {dk['switch']['paused'][:100]}") if dk["switch"]["paused"] else
                           _light("error", f"{dk['waiting_on_you']} fix(es) wait for your Approve or Deny in the Ops deck") if dk["waiting_on_you"] else
                           _light("error", f"the watch found {wt} issue(s); the fix bot looks tonight") if wt else
                           _light("success", f"no fix waiting; auto-merge of small fixes is {'on' if dk['switch']['automerge'] else 'off'}"))
    except (OSError, ValueError, KeyError):
        pass
    lab = LB.view(data)
    books = [{"name": b["name"], "total_return": b["total_return"], "spy_return": b["spy_return"], "vs_spy": b["vs_spy"], "sessions": b["sessions"],
              "stopped": bool(b.get("stopped"))} for b in pv["books"]]
    g = grades(data)
    red = [k for k, v in lights.items() if v["light"] in ("error", "failed")]
    out = {"day": now.date().isoformat(), "at": now.isoformat(timespec="seconds"), "lights": lights, "paper": books,
           "lab": {"line": lab["plain"]["line"], "groups": {k: len(v) for k, v in lab["groups"].items()}},
           "graded": [g[k]["line"] for k in sorted(g, key=lambda k: g[k].get("graded", ""), reverse=True)[:5]],
           "headline": ("All lights green." if not red else f"Needs a look: {', '.join(red)}.")
                       + f" {sum(1 for b in books if b['vs_spy'] is not None and b['vs_spy'] > 0)} of {len(books)} paper accounts ahead of SPY.",
           "label": "Research, not a signal. Research, not advice."}
    if write:
        dd = ops_dir(data) / "digest"
        dd.mkdir(exist_ok=True)
        (dd / f"{out['day']}.json").write_text(json.dumps(out, indent=1))
    return out


def latest_digest(data: Path) -> dict | None:
    dd = Path(data) / "research" / "ops" / "digest"
    fs = sorted(dd.glob("*.json")) if dd.exists() else []
    try:
        return json.loads(fs[-1].read_text()) if fs else None
    except ValueError:
        return None


def digest_text(d: dict) -> str:
    dot = {"success": "🟢", "pending": "⚪", "running": "🔵", "error": "🟠", "failed": "🔴"}
    lines = [f"**DAISY daily digest, {d['day']}** · {d['headline']}"]
    lines += [f"{dot[v['light']]} {k.replace('_', ' ')}: {v['words']}" for k, v in d["lights"].items()]
    top = sorted((b for b in d["paper"] if b["total_return"] is not None), key=lambda b: -b["total_return"])[:5]
    if top:
        lines.append("Paper vs SPY: " + "; ".join(f"{b['name']} {b['total_return'] * 100:+.2f}%" + (f" (SPY {b['spy_return'] * 100:+.2f}%)" if b["spy_return"] is not None else "") for b in top))
    lines.append("Lab: " + d["lab"]["line"])
    lines += [f"Graded: {x}" for x in d["graded"][:3]]
    lines.append(d["label"])
    return "\n".join(lines)[:1950]
