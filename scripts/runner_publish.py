"""Publish a finished batch from the test site's runner to GitHub, so nobody has to carry it by hand (Toluwani, Dec 6 2026:
"will the rest of everything continue to run automated now").

Two writes, from a separate clone (default ~/abg-runner-publish) so the test site's checkout is never touched:
  1. the batch's ledger row(s), appended to docs/ledger.csv on ``next`` exactly as run_guard wrote them, only when the
     row follows the committed ledger (its trials_after - trials_added equals the last committed trials_after) and is not
     already there. Anything else is held for a person. No rule changes: the row is the one the run itself recorded.
  2. the status, grade, log head and log tail (secrets scrubbed) under results/<name>/ on the ``runner-results`` branch,
     where the research threads read them.

Off unless ABG_RUNNER_PUBLISH=yes and the write key (default ~/.ssh/daisy_runner, a repository deploy key) exists.
"""
from __future__ import annotations

import contextlib
import csv
import datetime as dt
import fcntl
import io
import json
import os
import subprocess
from pathlib import Path

REMOTE = os.environ.get("ABG_RUNNER_REMOTE", "git@github.com:tolu-adeb/DAISY.git")
RESULTS_BRANCH = "runner-results"


def _pub_dir() -> Path:
    return Path(os.environ.get("ABG_RUNNER_PUBLISH_DIR", "~/abg-runner-publish")).expanduser()


def _key() -> Path:
    return Path(os.environ.get("ABG_RUNNER_KEY", "~/.ssh/daisy_runner")).expanduser()


def enabled() -> str | None:
    """None when publishing is on, else the reason it is off."""
    if os.environ.get("ABG_RUNNER_PUBLISH") != "yes":
        return "publishing is off (ABG_RUNNER_PUBLISH is not yes)"
    if REMOTE.startswith("git@") and not _key().exists():
        return f"no write key at {_key()}"
    return None


def _env() -> dict:
    env = {**os.environ, "GIT_AUTHOR_NAME": "DAISY batch runner", "GIT_AUTHOR_EMAIL": "runner@daisy.invalid",
           "GIT_COMMITTER_NAME": "DAISY batch runner", "GIT_COMMITTER_EMAIL": "runner@daisy.invalid", "GIT_TERMINAL_PROMPT": "0"}
    if REMOTE.startswith("git@"):
        env["GIT_SSH_COMMAND"] = f"ssh -i {_key()} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
    return env


def _g(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    p = subprocess.run(["git", "-C", str(_pub_dir()), *args], env=_env(), capture_output=True, text=True, timeout=180)
    if check and p.returncode != 0:
        raise RuntimeError(f"git {args[0]}: {(p.stderr or p.stdout).strip()[-300:]}")
    return p


def _clone() -> None:
    d = _pub_dir()
    if not (d / ".git").exists():
        d.parent.mkdir(parents=True, exist_ok=True)
        p = subprocess.run(["git", "clone", "-q", REMOTE, str(d)], env=_env(), capture_output=True, text=True, timeout=600)
        if p.returncode != 0:
            raise RuntimeError("clone failed: " + (p.stderr or p.stdout).strip()[-300:])


@contextlib.contextmanager
def locked():
    """One writer at a time in the publish clone (the batch runner, the ops tick and the live sync share it)."""
    d = _pub_dir()
    d.parent.mkdir(parents=True, exist_ok=True)
    with (d.parent / f".{d.name}.lock").open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _rows(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


def publish_rows(name: str, rows: list[str]) -> str:
    """Append ``rows`` to docs/ledger.csv on next and push. Returns "pushed", "already on next" or raises with the reason."""
    if not rows:
        return "no ledger row"
    for attempt in range(3):
        _g("fetch", "-q", "origin", "next", check=True)
        _g("checkout", "-q", "-B", "next", "origin/next", check=True)
        led = _pub_dir() / "docs" / "ledger.csv"
        text = led.read_text()
        header = text.splitlines()[0]
        have = _rows(text)
        new = []
        for r in rows:
            row = _rows(header + "\n" + r + "\n")
            if len(row) != 1 or not row[0].get("name"):
                raise ValueError(f"not a ledger row: {r[:80]}")
            row = row[0]
            if any(x["name"] == row["name"] and x["spec_fingerprint"] == row["spec_fingerprint"] for x in have):
                continue
            new.append((r, row))
        if not new:
            return "already on next"
        last = int(have[-1]["trials_after"]) if have else 0
        for r, row in new:
            if int(row["trials_after"]) - int(row["trials_added"]) != last:
                raise ValueError(f"{row['name']} was run at ledger {int(row['trials_after']) - int(row['trials_added'])}, the committed ledger reads {last}: held for a person")
            last = int(row["trials_after"])
        led.write_text(text.rstrip("\n") + "\n" + "\n".join(r for r, _ in new) + "\n")
        _g("add", "docs/ledger.csv", check=True)
        _g("commit", "-q", "-m", f"Ledger: {name} row, trials {last} (recorded by the batch runner on the test site)", check=True)
        if _g("push", "-q", "origin", "next").returncode == 0:
            return "pushed"
    raise RuntimeError("push to next failed three times")


def _results_checkout() -> None:
    if _g("fetch", "-q", "origin", RESULTS_BRANCH).returncode == 0:
        _g("checkout", "-q", "-B", RESULTS_BRANCH, f"origin/{RESULTS_BRANCH}", check=True)
    else:
        _g("checkout", "-q", "--orphan", RESULTS_BRANCH, check=True)
        _g("rm", "-rq", "--cached", ".")
        for p in _pub_dir().iterdir():
            if p.name != ".git":
                subprocess.run(["rm", "-rf", str(p)])
        (_pub_dir() / "README.md").write_text("# Batch runner results\n\nWritten by scripts/runner_publish.py on the test site after each batch: "
                                             "status, grade, log head and tail (secrets scrubbed). Never edited by hand.\n")


def _scrubbed(o, k: str = ""):
    """Secrets out of every string value, keeping valid JSON: scrubbing the dumped text cut `"key": "abg-next",` (a
    maint issue's field) down to `"[hidden]`, so state.json stopped parsing. A value hidden only because of its field
    name (token, secret, key, password, webhook) becomes "[hidden]" whole."""
    from abg.research_bot.ops import scrub
    if isinstance(o, dict):
        return {(scrub(kk) if isinstance(kk, str) else kk): _scrubbed(v, str(kk)) for kk, v in o.items()}
    if isinstance(o, list):
        return [_scrubbed(v, k) for v in o]
    if isinstance(o, str) or (isinstance(o, (int, float)) and not isinstance(o, bool)):
        s = str(o)
        if scrub(s) != s:
            return scrub(s)
        return "[hidden]" if scrub(f'{k}": "{s}') != f'{k}": "{s}' else o
    return o


def publish_state(payload: dict, key: dict, cache: Path) -> str:
    """The server's state (runner, live sync, ops) as results/_server/state.json on runner-results, so the research
    threads can see what the runner is doing without a paste. Written only when ``key`` (the parts that matter, no
    clock times) changed since the last push. Scrubbed of secrets."""
    k = json.dumps(key, sort_keys=True)
    if cache.exists() and cache.read_text() == k:
        return "unchanged"
    if REMOTE.startswith("git@") and not _key().exists():
        return f"no write key at {_key()}"
    with locked():
        _clone()
        _results_checkout()
        out = _pub_dir() / "results" / "_server"
        out.mkdir(parents=True, exist_ok=True)
        (out / "state.json").write_text(json.dumps(_scrubbed(payload), indent=1) + "\n")
        _g("add", "-A", check=True)
        if _g("diff", "--cached", "--quiet").returncode != 0:
            _g("commit", "-q", "-m", "server state: " + str(payload.get("summary", ""))[:120], check=True)
            p = _g("push", "-q", "origin", RESULTS_BRANCH)
            if p.returncode != 0:
                raise RuntimeError("push to runner-results failed: " + (p.stderr or p.stdout).strip()[-300:])
    cache.write_text(k)
    return "pushed"


def publish_results(rd: Path, name: str, st: dict) -> str:
    """Status, grade and log head/tail under results/<name>/ on the runner-results branch."""
    from abg.research_bot.ops import scrub
    _results_checkout()
    out = _pub_dir() / "results" / name
    out.mkdir(parents=True, exist_ok=True)
    (out / "status.json").write_text(json.dumps(st, indent=1))
    g = rd / f"{name}.grade.json"
    if g.exists():
        (out / "grade.json").write_text(g.read_text())
    from abg.research_bot.builder import build_file
    b = build_file(rd.parents[1], name[4:])
    if name.startswith("lab_") and b.exists():                  # a Lab build: its card and parameters, for the hand check
        (out / "build.json").write_text(b.read_text())
    log = rd / f"{name}.log"
    lines = log.read_text(errors="replace").splitlines() if log.exists() else []
    (out / "log_head.txt").write_text(scrub("\n".join(lines[:120])) + "\n")
    (out / "log_tail.txt").write_text(scrub("\n".join(lines[-300:])) + "\n")
    _g("add", "-A", check=True)
    if _g("diff", "--cached", "--quiet").returncode == 0:
        return "results unchanged"
    _g("commit", "-q", "-m", f"{name}: {st.get('status')}", check=True)
    p = _g("push", "-q", "origin", RESULTS_BRANCH)
    if p.returncode != 0:
        raise RuntimeError("push to runner-results failed: " + (p.stderr or p.stdout).strip()[-300:])
    return "pushed"


def _graded(g: Path) -> str | None:
    """The "graded" time inside a grade file, or None."""
    try:
        return json.loads(g.read_text()).get("graded") if g.exists() else None
    except (ValueError, OSError, AttributeError):
        return None


def publish_pending(rd: Path) -> list[dict]:
    """Every finished batch not yet published: its rows to next, its results to runner-results. Never raises."""
    off = enabled()
    if off:
        return [{"publish": off}]
    with locked():
        return _publish_pending(rd)


def _publish_pending(rd: Path) -> list[dict]:
    done = []
    for f in sorted(rd.glob("*.json")):
        if f.name.endswith(".grade.json") or f.name == "last_tick.json" or ".failed-" in f.name:
            continue
        try:
            st = json.loads(f.read_text())
        except ValueError:
            continue
        g = rd / f"{f.stem}.grade.json"
        pub = st.get("published") or {}
        if "graded" not in pub and pub.get("at") and g.exists():    # published before this check existed: only a grade written after it counts
            try:
                newer = dt.datetime.fromtimestamp(g.stat().st_mtime, dt.timezone.utc) > dt.datetime.fromisoformat(pub["at"])
            except (ValueError, OSError):
                newer = False
            if not newer:
                pub["graded"] = _graded(g)
        if pub and g.exists() and _graded(g) and _graded(g) != pub.get("graded"):
            try:                                      # graded again after it was published (an ops "grade" job): results only, never the row
                _clone()
                done.append({"batch": f.stem, "regrade": publish_results(rd, f.stem, st)})
                st["published"]["graded"] = _graded(g)
                f.write_text(json.dumps(st, indent=1))
            except Exception as e:  # noqa: BLE001 - tried again at the next tick
                done.append({"batch": f.stem, "error": f"{type(e).__name__}: {e}"[:300]})
            continue
        if st.get("status") not in ("done", "failed") or st.get("published") or st.get("publish_held"):
            continue
        name = f.stem
        res = {"batch": name}
        try:
            _clone()
            res["ledger"] = publish_rows(name, st.get("ledger_rows") or []) if st.get("status") == "done" else "failed run: no row"
            res["results"] = publish_results(rd, name, st)
            st["published"] = {**res, "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "graded": _graded(rd / f"{name}.grade.json")}
        except ValueError as e:                       # a row that does not follow the ledger: a person decides
            st["publish_held"] = res["held"] = str(e)
        except Exception as e:  # noqa: BLE001 - tried again at the next tick
            res["error"] = f"{type(e).__name__}: {e}"[:300]
        f.write_text(json.dumps(st, indent=1))
        done.append(res)
    return done
