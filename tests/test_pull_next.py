"""Two pullers of the test checkout at once (batch runner and ops tick) both succeed: a lock and no FETCH_HEAD merge."""
import subprocess
import threading
from pathlib import Path

from abg.research_bot import ops as OPS


def _git(*a):
    subprocess.run(["git", *a], check=True, capture_output=True)


def test_concurrent_pulls_fast_forward(tmp_path):
    bare, seed, work = tmp_path / "o.git", tmp_path / "seed", tmp_path / "work"
    _git("init", "-q", "--bare", "-b", "next", str(bare))
    _git("init", "-q", "-b", "next", str(seed))
    for r in (seed,):
        _git("-C", str(r), "config", "user.email", "t@x.invalid")
        _git("-C", str(r), "config", "user.name", "t")
    (seed / "a").write_text("1")
    _git("-C", str(seed), "add", "-A")
    _git("-C", str(seed), "commit", "-qm", "one")
    _git("-C", str(seed), "push", "-q", str(bare), "next")
    _git("clone", "-q", "-b", "next", str(bare), str(work))
    (seed / "a").write_text("2")
    _git("-C", str(seed), "commit", "-qam", "two")
    _git("-C", str(seed), "push", "-q", str(bare), "next")
    out = []
    ts = [threading.Thread(target=lambda: out.append(OPS.pull_next(work))) for _ in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert [c for c, _ in out] == [0, 0, 0]
    assert (work / "a").read_text() == "2"


def test_pull_skipped_while_paper_run_holds_lock(tmp_path):
    import fcntl
    work = tmp_path / "work"
    _git("init", "-q", "-b", "next", str(work))
    with (work / ".git" / "abg-paper.lock").open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        code, txt = OPS.pull_next(work)
    assert code == 1 and "paper run in progress" in txt
