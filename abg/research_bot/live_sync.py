"""Live follows the test site (Toluwani, Dec 6 2026: "let the live and main site always be the same" and "auto update the
live site with what's on the test site until I say so").

Called from the test site's ops tick (every minute, after it pulls ``next``) when ABG_LIVE_SYNC=yes:
  1. TEST: when the test checkout moved past the version the test site serves and the change touches served code
     (abg/, configs/, swingdesk/, deploy/, pyproject.toml), restart the test site and wait for health 200. A failed
     restart holds that commit: live is not touched.
  2. LIVE: once the test site has served it healthy for SETTLE_MIN minutes (at once when only docs, scripts or tests
     changed), outside quiet hours, tag live's HEAD (pre-sync-<time>), fast-forward ~/abg to the same commit, install
     dependencies if pyproject.toml changed, restart only when served code changed, and wait for health 200. No 200
     within 3 minutes: reset live to the tag, restart, and hold that commit for a person.
  3. MAIN: push the same commit to GitHub main with the runner's deploy key (fast-forward only).

Never a non-fast-forward, never live's .env or data, never during the live daily pass (16:20-17:05 New York time on
weekdays) or the morning catch-up (06:25-07:00). Stop: touch <research>/ops/LIVE_SYNC_PAUSE, or drop ABG_LIVE_SYNC.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

from . import ops as OPS

NY = OPS.NY
TEST = OPS.ROOT
SETTLE_MIN = 3                       # his ask of Dec 7 2026: live within about 5 minutes of the test site (was 10)
SERVED = ("abg/", "configs/", "swingdesk/", "deploy/", "pyproject.toml")


def live_dir() -> Path:
    return Path(os.environ.get("ABG_LIVE_DIR", "~/abg")).expanduser()


def quiet(now: dt.datetime) -> str | None:
    t = (now.hour, now.minute)
    if now.weekday() < 5 and (16, 20) <= t < (17, 5):
        return "quiet hours: the live site's daily pass (16:20 to 17:05 New York time)"
    if (6, 25) <= t < (7, 0):
        return "quiet hours: the morning catch-up (06:25 to 07:00 New York time)"
    return None


def _git(repo: Path, *args: str, timeout: int = 120) -> tuple[int, str]:
    return OPS._sh(["git", "-C", str(repo), *args], timeout)


def _rev(repo: Path, ref: str = "HEAD") -> str | None:
    code, txt = _git(repo, "rev-parse", ref)
    return txt.strip() if code == 0 else None


def changed(repo: Path, a: str | None, b: str) -> list[str] | None:
    if not a:
        return None
    code, txt = _git(repo, "diff", "--name-only", f"{a}..{b}")
    return txt.split() if code == 0 else None


def needs_restart(paths: list[str] | None) -> bool:
    return paths is None or any(p == "pyproject.toml" or p.startswith(SERVED) for p in paths)


def restart(unit: str, port: int, wait: int = 180) -> tuple[bool, str]:
    code, txt = OPS._sh(["sudo", "-n", "systemctl", "restart", unit], timeout=240)
    if code != 0:
        return False, "restart refused or failed: " + OPS.scrub(txt.strip()[-200:])
    for _ in range(max(1, wait // 5)):
        time.sleep(5)
        if OPS._health(port) == "200":
            return True, "health 200"
    return False, f"health {OPS._health(port)} after {wait} s"


def install_deps(repo: Path, paths: list[str] | None) -> tuple[bool, str]:
    if paths is not None and "pyproject.toml" not in paths:
        return True, "no dependency change"
    try:
        import tomllib
        deps = tomllib.loads((repo / "pyproject.toml").read_text())["project"]["dependencies"]
    except Exception as e:  # noqa: BLE001
        return False, f"could not read pyproject.toml: {type(e).__name__}"
    code, txt = OPS._sh([str(repo / ".venv" / "bin" / "pip"), "install", "-q", *deps], timeout=600)
    return code == 0, "dependencies installed" if code == 0 else "pip failed: " + OPS.scrub(txt.strip()[-200:])


def push_main(sha: str) -> str:
    """Fast-forward GitHub main to ``sha`` from the runner's publish clone, with its deploy key."""
    sys.path.insert(0, str(TEST / "scripts"))
    import runner_publish as RP
    if RP.REMOTE.startswith("git@") and not RP._key().exists():
        return f"not pushed: no write key at {RP._key()}"
    with RP.locked():
        try:
            RP._clone()
            RP._g("fetch", "-q", "origin", "next", "main", check=True)
        except Exception as e:  # noqa: BLE001
            return f"not pushed: {e}"[:200]
        p = RP._g("push", "-q", "origin", f"{sha}:refs/heads/main")
    return "pushed" if p.returncode == 0 else "not pushed: " + OPS.scrub((p.stderr or p.stdout).strip()[-200:])


def state_file(data: Path) -> Path:
    return OPS.ops_dir(data) / "live_sync.json"


def state(data: Path) -> dict | None:
    f = state_file(data)
    try:
        return json.loads(f.read_text()) if f.exists() else None
    except ValueError:
        return None


def _short(s: str | None) -> str:
    return (s or "?")[:7]


def sync(data: Path, now: dt.datetime | None = None, post=None, restart_fn=restart, push_fn=push_main,
         deps_fn=install_deps, live: Path | None = None, test: Path | None = None, health=None) -> dict:
    now = now or dt.datetime.now(NY)
    live, test = live or live_dir(), test or TEST
    health = health or OPS._health
    od = OPS.ops_dir(data)
    st = state(data) or {"held": {}}
    st.setdefault("held", {})
    stamp = now.isoformat(timespec="seconds")

    def done(step: str, words: str, light: str = "success", notify: bool = False) -> dict:
        st["last"] = {"at": stamp, "step": step, "words": words, "light": light}
        state_file(data).write_text(json.dumps(st, indent=1))
        if step not in ("waiting", "level", "paused"):
            with (od / "live_sync.jsonl").open("a") as fh:
                fh.write(json.dumps(st["last"]) + "\n")
        if notify and post:
            post(words, "Live sync")
        return st["last"]

    if (od / "LIVE_SYNC_PAUSE").exists():
        return done("paused", "live sync is paused (LIVE_SYNC_PAUSE file)", "pending")
    head = _rev(test)
    if not head:
        return done("error", "could not read the test checkout", "error")
    if head in st["held"]:
        return done("held", f"{_short(head)} is held for a person: {st['held'][head]}", "failed")

    # 1. the test site serves the checkout
    served = st.get("test_sha")
    if served != head:
        paths = changed(test, served, head)
        if served and not needs_restart(paths):
            st["test_sha"] = head
        else:
            q = quiet(now)
            if q:
                return done("waiting", f"test restart for {_short(head)} waits: {q}", "pending")
            ok, why = deps_fn(test, paths)
            if ok:
                ok, why = restart_fn("abg-next", OPS.TEST_PORT)
            if not ok:
                st["held"][head] = f"test site: {why}"
                return done("held", f"Test site did not come up on {_short(head)} ({why}). Live stays where it is.", "failed", True)
            st.update(test_sha=head, test_since=stamp)

    # 2. live follows
    lhead = _rev(live)
    if lhead == head:
        if st.get("main_sha") != head:
            r = push_fn(head)
            if r == "pushed":
                st["main_sha"] = head
            return done("level", f"live is on {_short(head)}; GitHub main {r}", "success" if r == "pushed" else "error")
        return done("level", f"live, test and GitHub main are on {_short(head)}")
    q = quiet(now)
    if q:
        return done("waiting", f"live update to {_short(head)} waits: {q}", "pending")
    if health(OPS.TEST_PORT) != "200":
        return done("waiting", f"live update waits: test site health {health(OPS.TEST_PORT)}", "error")
    code, txt = _git(live, "fetch", "-q", "origin", "next", timeout=180)
    if code != 0:
        return done("waiting", "live could not fetch next: " + OPS.scrub(txt.strip()[-160:]), "error")
    if not lhead or _git(live, "merge-base", "--is-ancestor", lhead, head)[0] != 0:
        st["held"][head] = f"live ({_short(lhead)}) is not behind {_short(head)}: not a fast-forward"
        return done("held", f"Live was not updated: {st['held'][head]}.", "failed", True)
    paths = changed(live, lhead, head)
    must_restart = needs_restart(paths)
    since = dt.datetime.fromisoformat(st.get("test_since") or stamp)
    mins = (now - since).total_seconds() / 60
    if must_restart and mins < SETTLE_MIN:
        return done("waiting", f"test site has served {_short(head)} for {mins:.0f} of {SETTLE_MIN} minutes", "running")
    dirty = _git(live, "status", "--porcelain", "-uno")[1].strip()
    if dirty:
        return done("waiting", "live has local edits to tracked files; a person decides", "error")
    tag = f"pre-sync-{now:%Y-%m-%d-%H%M}"
    _git(live, "tag", "-f", tag, lhead)
    code, txt = _git(live, "merge", "-q", "--ff-only", head)
    if code != 0:
        st["held"][head] = "fast-forward failed: " + OPS.scrub(txt.strip()[-160:])
        return done("held", f"Live was not updated: {st['held'][head]}.", "failed", True)
    ok, why = deps_fn(live, paths)
    if ok and must_restart:
        ok, why = restart_fn("abg", OPS.LIVE_PORT)
    elif ok and health(OPS.LIVE_PORT) != "200":
        ok, why = False, f"health {health(OPS.LIVE_PORT)}"
    if not ok:
        _git(live, "reset", "-q", "--hard", tag)
        back, why2 = restart_fn("abg", OPS.LIVE_PORT)
        st["held"][head] = f"live: {why}"
        return done("held", f"Live update to {_short(head)} failed ({why}); rolled back to {tag} ({why2}). Held for a person.", "failed", True)
    st.update(live_sha=head, live_at=stamp, live_tag=tag)
    r = push_fn(head)
    if r == "pushed":
        st["main_sha"] = head
    _, subj = _git(live, "log", "-1", "--format=%s", head)
    return done("synced", f"Live updated to {_short(head)} ({subj.strip()[:90]}); "
                f"{'restarted, health 200' if must_restart else 'no restart needed'}; rollback tag {tag}; GitHub main {r}.",
                "success" if r == "pushed" else "error", True)
