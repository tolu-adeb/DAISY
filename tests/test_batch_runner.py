"""The batch auto-runner (scripts/batch_runner.py): guards only. It never runs a real batch here."""
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import batch_runner as BR  # noqa: E402


def test_runner_refuses_live_and_needs_its_switch(tmp_path, monkeypatch):
    monkeypatch.delenv("ABG_BATCH_RUNNER", raising=False)
    assert "live" in BR.refuse_live(tmp_path / "abg-data")
    assert "ABG_BATCH_RUNNER" in BR.refuse_live(tmp_path / "abg-next-data")
    monkeypatch.setenv("ABG_BATCH_RUNNER", "yes")
    assert BR.refuse_live(tmp_path / "abg-next-data") is None and "live" in BR.refuse_live(tmp_path / "abg-data")


def test_quiet_hours_and_pause(tmp_path):
    fri = lambda h, m: dt.datetime(2026, 12, 4, h, m, tzinfo=BR.NY)        # noqa: E731
    assert BR.quiet_now(fri(16, 30)) and BR.quiet_now(fri(6, 30)) and BR.quiet_now(fri(16, 19)) is None and BR.quiet_now(fri(17, 5)) is None
    assert BR.quiet_now(dt.datetime(2026, 12, 5, 16, 30, tzinfo=BR.NY)) is None                      # Saturday
    assert BR.paused(tmp_path, fri(12, 0)) is None
    (tmp_path / "PAUSE").write_text(json.dumps({"why": "presentation", "until": fri(17, 0).isoformat()}))
    assert "presentation" in BR.paused(tmp_path, fri(14, 0))
    assert BR.paused(tmp_path, fri(17, 1)) is None and not (tmp_path / "PAUSE").exists()
    (tmp_path / "PAUSE").write_text(json.dumps({"why": "later", "from": fri(14, 0).isoformat(), "until": fri(17, 0).isoformat()}))
    assert BR.paused(tmp_path, fri(11, 0)) is None and "later" in BR.paused(tmp_path, fri(14, 0)) and (tmp_path / "PAUSE").exists()


def test_queue_entries_may_only_fetch_and_run_registered_scripts():
    ok = {"name": "batch25", "script": "scripts/run_guard.py", "fingerprint": "2eb38bf8a8ac032e", "ledger_before": 216, "steps": ["fetch", "run"]}
    assert BR.valid_entry(ok) is None
    assert BR.valid_entry({**ok, "steps": ["holdout"]}) and BR.valid_entry({**ok, "script": "../x.py"}) and BR.valid_entry({**ok, "script": "scripts/nope.py"})
    assert BR.valid_entry({**ok, "fingerprint": "short"}) and BR.valid_entry({**ok, "ledger_before": "216"}) and BR.valid_entry({**ok, "name": "a b; rm"})
    assert BR.valid_entry("x") and BR.valid_entry({**ok, "not_before": "soon"}) and BR.valid_entry({**ok, "not_before": "2026-12-05T17:05"}) is None


def test_tick_does_nothing_when_paused_or_off(tmp_path, monkeypatch):
    monkeypatch.setattr(BR, "data_dir", lambda: tmp_path / "abg-next-data")
    monkeypatch.delenv("ABG_BATCH_RUNNER", raising=False)
    assert BR.tick()["did"] == "nothing"
    monkeypatch.setenv("ABG_BATCH_RUNNER", "yes")
    rd = BR.runner_dir(tmp_path / "abg-next-data")
    (rd / "PAUSE").write_text(json.dumps({"why": "test"}))
    out = BR.tick(dt.datetime(2026, 12, 5, 12, 0, tzinfo=BR.NY))
    assert out["did"] == "nothing" and "paused" in out["why"] and json.loads((rd / "last_tick.json").read_text())["why"] == out["why"]


def test_next_count_is_the_one_place_to_claim_ledger_counts():
    ok = {"name": "b", "script": "scripts/run_guard.py", "fingerprint": "2eb38bf8a8ac032e", "ledger_before": 596}
    assert BR.valid_entry({**ok, "trials": 3}) is None and BR.valid_entry({**ok, "trials": -1}) and BR.valid_entry({**ok, "trials": "3"})
    q = [{**ok, "ledger_before": 590, "trials": 2}, {**ok, "trials": 3}, {**ok, "ledger_before": 599}]
    assert BR.next_count(q, have=596) == 599 and BR.next_count(q, have=601) == 601 and BR.next_count([], have=5) == 5


def test_fetch_preflight_stops_a_fetch_that_would_pass_the_step_limit(tmp_path, monkeypatch):
    import io
    monkeypatch.setattr(BR, "ROOT", tmp_path)
    (tmp_path / "scripts").mkdir()
    def script(name, plan):
        (tmp_path / "scripts" / name).write_text(f"import sys\nif sys.argv[1] == 'preflight':\n    print({plan!r})\n")
        return f"scripts/{name}"
    log = io.StringIO()
    assert "past 80%" in BR.preflight(script("big.py", '{"calls": 50000, "per_minute": 190}'), [], log)
    assert BR.preflight(script("small.py", '{"calls": 1000, "per_minute": 190}'), [], log) is None
    assert BR.preflight(script("free.py", '{"calls": 1000, "per_minute": null}'), [], log) is None
    assert "did not print" in BR.preflight(script("bad.py", 'oops'), [], log)
    (tmp_path / "scripts" / "none.py").write_text("print(1)\n")
    assert BR.preflight("scripts/none.py", [], log) is None and "has none" in log.getvalue()
