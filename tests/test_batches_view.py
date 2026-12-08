"""The Lab's Running now page (abg/research_bot/batches.py). Made-up batches only; nothing is run."""
import datetime as dt
import json

from abg.research_bot import batches as BT
from abg.research_bot import ops as OPS

Q = [{"name": "zz1", "script": "scripts/batch_runner.py", "fingerprint": "a" * 16, "ledger_before": 10, "steps": ["fetch", "run"]},
     {"name": "zz2", "script": "scripts/batch_runner.py", "fingerprint": "b" * 16, "ledger_before": 13, "steps": ["fetch", "run"]},
     {"name": "zz3", "script": "scripts/batch_runner.py", "fingerprint": "c" * 16, "ledger_before": 15, "steps": ["run"], "lab": "An idea"}]


def _setup(tmp_path, log):
    rd = tmp_path / "research" / "runner"
    rd.mkdir(parents=True)
    (rd / "zz1.json").write_text(json.dumps({"status": "done", "fingerprint": "a" * 16, "started": "2026-12-07T00:00:00-05:00", "ended": "2026-12-07T00:20:00-05:00",
                                             "published": {"at": "x"}, "ledger_rows": ['zz1,scripts/x.py,aaaa,3,13,server,p,h,2026-12-07T05:20:00Z,"a made-up test, with a comma"']}))
    (rd / "zz2.json").write_text(json.dumps({"status": "running", "fingerprint": "b" * 16, "started": "2026-12-07T00:30:00-05:00", "ledger_before": 13}))
    (rd / "zz2.log").write_text(log)
    (rd / "last_tick.json").write_text(json.dumps({"at": "2026-12-07T00:30:00-05:00", "did": "nothing", "why": "a batch is still running"}))
    return rd


def test_running_batch_shows_step_estimate_and_scrubbed_log(tmp_path):
    _setup(tmp_path, "$ scripts/x.py fingerprint\nok\n\n$ py -W ignore scripts/x.py fetch\nrows 10\n\n$ py -W ignore scripts/x.py run\nscoring token=zzsecret\n")
    now = dt.datetime(2026, 12, 7, 0, 35, tzinfo=OPS.NY)
    v = BT.view(tmp_path, now, Q)
    r = v["running"]
    assert r["name"] == "zz2" and r["step"] == "run" and r["elapsed_seconds"] == 300 and "Running zz2" in v["headline"]
    assert [s["state"] for s in r["steps"]] == ["done", "done", "now", "todo", "todo"]
    assert r["progress"]["estimate"] is True and r["progress"]["share"] == 0.25 and r["progress"]["usual_seconds"] == 1200
    assert "zzsecret" not in json.dumps(v) and r["log"][-1].startswith("scoring")
    assert [w["name"] for w in v["waiting"]] == ["zz3"] and v["waiting"][0]["title"] == "Lab idea: An idea"
    f = v["finished"][0]
    assert f["name"] == "zz1" and f["trials_added"] == 3 and f["ledger_after"] == 13 and f["about"] == "a made-up test, with a comma" and f["seconds"] == 1200
    assert v["counts"] == {"done": 1, "failed": 0, "running": 1, "waiting": 1, "all": 3}
    assert v["runner"]["next_tick"] == "2026-12-07T00:40:00-05:00" and v["read_only"] is True
    (tmp_path / "research" / "runner" / "tick_minutes").write_text("2\n")                 # the timer was set to every 2 minutes
    v2 = BT.view(tmp_path, now, Q)
    assert v2["runner"]["every_minutes"] == 2 and v2["runner"]["next_tick"] == "2026-12-07T00:36:00-05:00"
    assert BT.view(tmp_path, dt.datetime(2026, 12, 7, 1, 30, tzinfo=OPS.NY), Q)["running"]["progress"]["share"] == 0.95     # an estimate never reads finished


def test_the_scripts_own_count_wins_and_an_empty_server_reads_plainly(tmp_path):
    rd = _setup(tmp_path, "$ py scripts/x.py run\nPROGRESS 30/120\n")
    v = BT.view(tmp_path, dt.datetime(2026, 12, 7, 0, 35, tzinfo=OPS.NY), Q)
    assert v["running"]["progress"] == {"share": 0.25, "estimate": False, "words": "30 of 120 (the script's own count)"}
    (rd / "zz2.json").write_text(json.dumps({"status": "failed", "fingerprint": "b" * 16, "started": "2026-12-07T00:30:00-05:00", "ended": "2026-12-07T00:31:00-05:00", "why": "step run ended with code 1"}))
    (rd / "PAUSE").write_text(json.dumps({"why": "made-up pause"}))
    v = BT.view(tmp_path, dt.datetime(2026, 12, 7, 0, 35, tzinfo=OPS.NY), Q)
    assert v["running"] is None and v["finished"][0]["status"] == "failed" and v["headline"] == "Paused: made-up pause"
    e = BT.view(tmp_path / "nowhere", dt.datetime(2026, 12, 7, 0, 35, tzinfo=OPS.NY), [])
    assert e["running"] is None and e["runner"]["installed"] is False and e["finished"] == [] and e["runner"]["next_tick"] is None


def test_a_batch_being_designed_shows_until_it_is_queued(tmp_path):
    _setup(tmp_path, "$ py scripts/x.py run\n")
    f = tmp_path / "design.json"
    f.write_text(json.dumps([{"name": "zz9", "topic": "a made-up topic token=zzsecret", "started": "2026-12-07T00:20", "waiting_on": "the design", "by": "search"},
                             {"name": "zz3", "topic": "already queued"}, {"name": "bad name!"}, "junk"]))
    now = dt.datetime(2026, 12, 7, 0, 35, tzinfo=OPS.NY)
    v = BT.view(tmp_path, now, Q, [f])
    assert [d["name"] for d in v["designing"]] == ["zz9"] and "zzsecret" not in json.dumps(v) and v["designing"][0]["started"] == "2026-12-07T00:20:00-05:00"
    rd = tmp_path / "research" / "runner"
    (rd / "zz2.json").write_text(json.dumps({"status": "done", "fingerprint": "b" * 16, "started": "2026-12-07T00:30:00-05:00", "ended": "2026-12-07T00:31:00-05:00"}))
    (rd / "zz3.json").write_text(json.dumps({"status": "done", "fingerprint": "c" * 16, "started": "2026-12-07T00:32:00-05:00", "ended": "2026-12-07T00:33:00-05:00"}))
    v = BT.view(tmp_path, now, Q, [f])
    assert v["running"] is None and v["waiting"] == [] and v["headline"].startswith("Designing next: zz9 (a made-up topic")
    assert BT.view(tmp_path, now, Q, [tmp_path / "none.json"])["designing"] == []
    assert BT.view(tmp_path, now, Q, [tmp_path / "none.json"])["headline"] == (
        "Idle 2 min: everything queued has run; waiting for a search thread to queue the next batch")
