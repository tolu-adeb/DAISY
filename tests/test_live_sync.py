"""Live follows the test site: restart test on served-code changes, settle, fast-forward live with a tag, roll back on a
bad health check, push main. Uses local git repos and fake restarts; nothing touches a real site."""
from __future__ import annotations

import datetime as dt
import json
import subprocess
from pathlib import Path

from abg.research_bot import live_sync as LS

NY = LS.NY


def _git(repo: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True).stdout.strip()


def _setup(tmp: Path):
    origin = tmp / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "next", str(origin)], check=True)
    seed = tmp / "seed"
    subprocess.run(["git", "clone", "-q", str(origin), str(seed)], check=True)
    for r in (seed,):
        _git(r, "config", "user.email", "t@x.invalid"), _git(r, "config", "user.name", "t")
    (seed / "abg").mkdir()
    (seed / "abg" / "a.py").write_text("x = 1\n")
    _git(seed, "checkout", "-q", "-b", "next")
    _git(seed, "add", "-A"), _git(seed, "commit", "-qm", "one"), _git(seed, "push", "-q", "origin", "next")
    test, live = tmp / "test", tmp / "live"
    for r in (test, live):
        subprocess.run(["git", "clone", "-q", "-b", "next", str(origin), str(r)], check=True)
        _git(r, "config", "user.email", "t@x.invalid"), _git(r, "config", "user.name", "t")
    data = tmp / "data"
    (data / "research").mkdir(parents=True)
    return seed, test, live, data


def _commit(seed: Path, test: Path, path: str, text: str, msg: str) -> str:
    f = seed / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    _git(seed, "add", "-A"), _git(seed, "commit", "-qm", msg), _git(seed, "push", "-q", "origin", "next")
    _git(test, "pull", "-q", "--ff-only", "origin", "next")
    return _git(test, "rev-parse", "HEAD")


class Fake:
    def __init__(self, live_ok=True):
        self.restarts, self.pushed, self.live_ok = [], [], live_ok

    def restart(self, unit, port):
        self.restarts.append(unit)
        return (True, "health 200") if unit == "abg-next" or self.live_ok else (False, "health 502 after 180 s")

    def push(self, sha):
        self.pushed.append(sha)
        return "pushed"


def _run(data, test, live, fake, now, **kw):
    return LS.sync(data, now=now, restart_fn=fake.restart, push_fn=fake.push, deps_fn=lambda repo, paths: (True, "ok"),
                   live=live, test=test, health=lambda port: "200", **kw)


def test_code_change_restarts_test_settles_then_moves_live_and_main(tmp_path):
    seed, test, live, data = _setup(tmp_path)
    head = _commit(seed, test, "abg/a.py", "x = 2\n", "code")
    fake, t0 = Fake(), dt.datetime(2026, 12, 7, 10, 0, tzinfo=NY)
    r = _run(data, test, live, fake, t0)
    assert fake.restarts == ["abg-next"] and r["step"] == "waiting" and "0 of 3" in r["words"]
    assert _git(live, "rev-parse", "HEAD") != head
    assert _run(data, test, live, fake, t0 + dt.timedelta(minutes=2))["step"] == "waiting"      # the 3 healthy minutes are not up
    r = _run(data, test, live, fake, t0 + dt.timedelta(minutes=11))
    assert r["step"] == "synced", r
    assert _git(live, "rev-parse", "HEAD") == head and fake.restarts == ["abg-next", "abg"] and fake.pushed == [head]
    assert "pre-sync-2026-12-07-1011" in _git(live, "tag")
    r = _run(data, test, live, fake, t0 + dt.timedelta(minutes=16))
    assert r["step"] == "level" and fake.pushed == [head]


def test_docs_only_change_moves_live_without_restart(tmp_path):
    seed, test, live, data = _setup(tmp_path)
    fake, t0 = Fake(), dt.datetime(2026, 12, 7, 10, 0, tzinfo=NY)
    _run(data, test, live, fake, t0)                                  # first run: test restarted once
    _run(data, test, live, fake, t0 + dt.timedelta(minutes=11))
    fake.restarts.clear()
    head = _commit(seed, test, "docs/ledger.csv", "name\nb\n", "Ledger: row")
    r = _run(data, test, live, fake, t0 + dt.timedelta(minutes=12))
    assert r["step"] == "synced" and "no restart needed" in r["words"] and fake.restarts == []
    assert _git(live, "rev-parse", "HEAD") == head


def test_quiet_hours_wait(tmp_path):
    seed, test, live, data = _setup(tmp_path)
    _commit(seed, test, "abg/a.py", "x = 3\n", "code")
    fake = Fake()
    r = _run(data, test, live, fake, dt.datetime(2026, 12, 7, 16, 30, tzinfo=NY))
    assert r["step"] == "waiting" and "quiet hours" in r["words"] and fake.restarts == []


def test_bad_live_health_rolls_back_and_holds(tmp_path):
    seed, test, live, data = _setup(tmp_path)
    before = _git(live, "rev-parse", "HEAD")
    head = _commit(seed, test, "abg/a.py", "x = 4\n", "code")
    fake, t0 = Fake(live_ok=False), dt.datetime(2026, 12, 7, 10, 0, tzinfo=NY)
    _run(data, test, live, fake, t0)
    posts = []
    r = _run(data, test, live, fake, t0 + dt.timedelta(minutes=11), post=lambda text, title: posts.append(text))
    assert r["step"] == "held" and "rolled back" in r["words"] and posts
    assert _git(live, "rev-parse", "HEAD") == before and fake.pushed == []
    st = json.loads((data / "research" / "ops" / "live_sync.json").read_text())
    assert head in st["held"]
    r = _run(data, test, live, fake, t0 + dt.timedelta(minutes=20))
    assert r["step"] == "held" and _git(live, "rev-parse", "HEAD") == before


def test_pause_file_stops_everything(tmp_path):
    seed, test, live, data = _setup(tmp_path)
    _commit(seed, test, "abg/a.py", "x = 5\n", "code")
    (data / "research" / "ops").mkdir(parents=True, exist_ok=True)
    (data / "research" / "ops" / "LIVE_SYNC_PAUSE").write_text("")
    fake = Fake()
    r = _run(data, test, live, fake, dt.datetime(2026, 12, 7, 10, 0, tzinfo=NY))
    assert r["step"] == "paused" and fake.restarts == []


def test_live_ahead_or_diverged_is_held(tmp_path):
    seed, test, live, data = _setup(tmp_path)
    (live / "abg" / "b.py").write_text("y = 1\n")
    _git(live, "add", "-A"), _git(live, "commit", "-qm", "live only")
    _commit(seed, test, "docs/x.md", "x\n", "docs")
    fake, t0 = Fake(), dt.datetime(2026, 12, 7, 10, 0, tzinfo=NY)
    _run(data, test, live, fake, t0)
    r = _run(data, test, live, fake, t0 + dt.timedelta(minutes=11))
    assert r["step"] == "held" and "fast-forward" in r["words"]
