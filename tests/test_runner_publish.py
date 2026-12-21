"""The batch runner publishes a finished batch by itself: its ledger row to next (only when it follows the committed
ledger) and its logs to the runner-results branch. A local bare repository stands in for GitHub."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
HEAD = "name,script,spec_fingerprint,trials_added,trials_after,where,provenance,result_sha256,ran_at,note"


def _git(cwd, *a):
    subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin"})


@pytest.fixture
def remote(tmp_path, monkeypatch):
    bare, seed = tmp_path / "remote.git", tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "next", str(bare)], check=True)
    (seed / "docs").mkdir(parents=True)
    _git(tmp_path, "init", "-q", "-b", "next", str(seed))
    (seed / "docs" / "ledger.csv").write_text(HEAD + "\nbatch29,scripts/b29.py,aaaa,6,239,server,p,s,2026-12-05T00:00:00Z,n\n")
    _git(seed, "add", ".")
    _git(seed, "commit", "-qm", "seed")
    _git(seed, "push", "-q", str(bare), "next")
    import runner_publish as RP
    monkeypatch.setattr(RP, "REMOTE", str(bare))
    monkeypatch.setenv("ABG_RUNNER_PUBLISH", "yes")
    monkeypatch.setenv("ABG_RUNNER_PUBLISH_DIR", str(tmp_path / "pub"))
    return bare


def _show(bare, ref, path):
    return subprocess.run(["git", "--git-dir", str(bare), "show", f"{ref}:{path}"], capture_output=True, text=True).stdout


def test_publishes_row_and_results_once(remote, tmp_path):
    import runner_publish as RP
    rd = tmp_path / "runner"
    rd.mkdir()
    row = "batch30,scripts/b30.py,bbbb,6,245,server,p,s,2026-12-06T00:00:00Z,docs/29 batch 30"
    (rd / "batch30.json").write_text(json.dumps({"status": "done", "fingerprint": "bbbb", "ledger_rows": [row]}))
    (rd / "batch30.log").write_text("line 1\ntoken=abcdefabcdefabcdefabcdef\nresult\n")
    out = RP.publish_pending(rd)
    assert out[0]["ledger"] == "pushed" and out[0]["results"] == "pushed"
    assert _show(remote, "next", "docs/ledger.csv").strip().endswith(row)
    tail = _show(remote, "runner-results", "results/batch30/log_tail.txt")
    assert "result" in tail and "abcdefabcdef" not in tail
    assert json.loads((rd / "batch30.json").read_text())["published"]["ledger"] == "pushed"
    assert RP.publish_pending(rd) == []                       # published once


def test_a_row_that_does_not_follow_the_ledger_is_held(remote, tmp_path):
    import runner_publish as RP
    rd = tmp_path / "runner"
    rd.mkdir()
    (rd / "batch31.json").write_text(json.dumps({"status": "done", "ledger_rows": ["batch31,scripts/b31.py,cccc,3,248,server,p,s,t,n"]}))
    out = RP.publish_pending(rd)
    assert "held for a person" in out[0]["held"]
    assert "batch31" not in _show(remote, "next", "docs/ledger.csv")


def test_off_without_the_switch(monkeypatch, tmp_path):
    import runner_publish as RP
    monkeypatch.delenv("ABG_RUNNER_PUBLISH", raising=False)
    assert "off" in RP.publish_pending(tmp_path)[0]["publish"]


def test_server_state_pushes_only_on_change(remote, tmp_path):
    import runner_publish as RP
    from abg.research_bot import ops as OPS
    data = tmp_path / "data"
    rd = data / "research" / "runner"
    rd.mkdir(parents=True)
    (rd / "last_tick.json").write_text(json.dumps({"at": "x", "did": "nothing", "why": "a batch is still running"}))
    (rd / "pf_by_period.json").write_text(json.dumps({"status": "running", "step": "run", "started": "2026-12-06T11:10"}))
    cache = tmp_path / "key"
    payload, key = OPS.server_state(data)
    assert payload["summary"] == "running pf_by_period (run)"
    assert RP.publish_state(payload, key, cache) == "pushed"
    assert json.loads(_show(remote, "runner-results", "results/_server/state.json"))["running"][0]["name"] == "pf_by_period"
    payload2, key2 = OPS.server_state(data)
    assert RP.publish_state(payload2, key2, cache) == "unchanged"


def test_a_regraded_batch_pushes_its_new_grade_once(remote, tmp_path):
    """An ops "grade" job after publishing (for example a label fix) reaches runner-results; the ledger row is not sent again."""
    import runner_publish as RP
    rd = tmp_path / "runner"
    rd.mkdir()
    row = "batch30,scripts/b30.py,bbbb,6,245,server,p,s,2026-12-06T00:00:00Z,n"
    (rd / "batch30.json").write_text(json.dumps({"status": "done", "fingerprint": "bbbb", "ledger_rows": [row]}))
    (rd / "batch30.grade.json").write_text(json.dumps({"graded": "2026-12-06T10:00:00-05:00", "rows": [{"group": "proven"}]}))
    RP.publish_pending(rd)
    assert RP.publish_pending(rd) == []
    (rd / "batch30.grade.json").write_text(json.dumps({"graded": "2026-12-07T11:05:00-05:00", "rows": [{"group": "hindsight"}]}))
    out = RP.publish_pending(rd)
    assert out == [{"batch": "batch30", "regrade": "pushed"}]
    assert json.loads(_show(remote, "runner-results", "results/batch30/grade.json"))["rows"][0]["group"] == "hindsight"
    assert _show(remote, "next", "docs/ledger.csv").count("batch30,") == 1 and RP.publish_pending(rd) == []


def test_older_published_batches_are_not_pushed_again(remote, tmp_path):
    import runner_publish as RP
    rd = tmp_path / "runner"
    rd.mkdir()
    (rd / "batch31.grade.json").write_text(json.dumps({"graded": "2026-12-06T10:00:00-05:00", "rows": []}))
    (rd / "batch31.json").write_text(json.dumps({"status": "done", "published": {"ledger": "pushed", "at": "2999-01-01T00:00:00+00:00"}}))
    assert RP.publish_pending(rd) == []


def test_server_state_stays_valid_json_with_secrets_hidden(remote, tmp_path):
    """Dec 21: a maint issue's `"key": "abg-next"` field was scrubbed out of the dumped text and state.json no longer
    parsed. Each value is scrubbed now: the file parses and secrets stay hidden."""
    import runner_publish as RP
    hook = "https://discord.com/api/webhooks/123/" + "a" * 30
    payload = {"summary": "s", "maint": {"issues": [{"id": "46d6842559", "kind": "server_error", "key": "abg-next",
                                                      "words": f"abg-next: 1 tracebacks. Last: posting to {hook}"}]},
               "token": "abc123", "n": 3, "ok": True, "x": None}
    assert RP.publish_state(payload, {"k": 1}, tmp_path / "key") == "pushed"
    txt = _show(remote, "runner-results", "results/_server/state.json")
    got = json.loads(txt)
    issue = got["maint"]["issues"][0]
    assert issue["id"] == "46d6842559" and issue["kind"] == "server_error" and issue["key"] == "[hidden]"
    assert issue["words"].startswith("abg-next: 1 tracebacks. Last: posting to [hidden]")
    assert got["token"] == "[hidden]" and got["n"] == 3 and got["ok"] is True and got["x"] is None
    assert "abc123" not in txt and "webhooks" not in txt
