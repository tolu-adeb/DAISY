"""The test site's ops queue, policy signature, batch grades and digest (abg/research_bot/ops.py). Made-up data only."""
import datetime as dt
import json

import pytest

from abg.research_bot import ops as OPS


def test_only_allow_listed_jobs_run_once_and_secrets_are_scrubbed(tmp_path, monkeypatch):
    monkeypatch.setitem(OPS.JOBS, "health", (lambda d, a: (0, "ok https://discord.com/api/webhooks/123/abcdefghijklmnop token=zzsecret"), "x"))
    q = [{"id": "a1", "job": "health"}, {"id": "a2", "job": "rm -rf /"}, {"id": "a3", "job": "disk", "args": {"x": ["y"]}}]
    posted = []
    out = OPS.run_pending(tmp_path, q, post=posted.append)
    by = {r["id"]: r for r in out}
    assert by["a1"]["status"] == "success" and "discord.com" not in by["a1"]["output"] and "zzsecret" not in by["a1"]["output"]
    assert by["a2"]["status"] == "failed" and "allow-list" in by["a2"]["why"] and by["a3"]["status"] == "failed"
    assert len(posted) == 1 and "zzsecret" not in posted[0]
    assert OPS.run_pending(tmp_path, q) == [by["a2"], by["a3"]]            # a1 ran once; the bad ones are refused again, never run
    assert OPS.refuse_live(tmp_path / "abg-data") and OPS.refuse_live(tmp_path) is None


def test_rerun_batch_only_sets_aside_a_failed_status(tmp_path):
    rd = tmp_path / "research" / "runner"
    rd.mkdir(parents=True)
    (rd / "zzb.json").write_text(json.dumps({"status": "done"}))
    assert OPS._job_rerun_batch(tmp_path, {"name": "zzb"})[0] == 2
    (rd / "zzb.json").write_text(json.dumps({"status": "failed"}))
    assert OPS._job_rerun_batch(tmp_path, {"name": "zzb"})[0] == 0 and not (rd / "zzb.json").exists()
    assert OPS._job_rerun_batch(tmp_path, {"name": "../x"})[0] == 2


def test_policy_is_a_draft_until_signed_and_turns_red_when_changed(tmp_path):
    pol = tmp_path / "policy.yaml"
    pol.write_text("version: 1\n")
    assert OPS.policy_state(tmp_path, pol)["state"] == "draft"
    row = OPS.sign_policy(tmp_path, "T", pol)
    st = OPS.policy_state(tmp_path, pol)
    assert st["state"] == "signed" and st["chain_ok"] and st["signed"]["policy_hash"] == row["policy_hash"] and st["acts_on_it"] is False
    with pytest.raises(ValueError):
        OPS.sign_policy(tmp_path, "T", pol)
    pol.write_text("version: 2\n")
    assert OPS.policy_state(tmp_path, pol)["state"] == "changed"
    OPS.sign_policy(tmp_path, "T", pol)
    assert OPS.policy_state(tmp_path, pol)["state"] == "signed" and OPS.policy_state(tmp_path, pol)["chain_ok"]


def test_the_repo_policy_changes_no_rule_and_keeps_live_settings_human():
    import yaml
    p = yaml.safe_load(OPS.POLICY.read_text())
    assert p["status"] == "draft"
    human = p["lanes"]["4_always_human"]                      # live follows the test site (his yes, Dec 6 2026); its settings do not
    assert any("live's settings and keys" in x for x in human) and any("real money" in x for x in human) and any("pass-bar rule" in x for x in human)
    assert any("rollback tag first" in x for x in p["lanes"]["1_does_it_then_logs_it"])
    assert all(v.get("active") is False for v in p["thresholds"].values() if isinstance(v, dict) and "active" in v)


def test_grade_and_digest_read_the_lab_and_light_up(tmp_path):
    b = tmp_path / "research" / "books"
    b.mkdir(parents=True)
    sc = {"recent_wf_sharpe": 1.49, "spy_recent_sharpe": 0.61, "full_wf_sharpe": 1.44, "alpha_t": 3.54, "recent_cagr": 0.17, "full_max_dd": -0.16,
          "from": "2017-01-03", "checks": {"recent_t": True}, "tier_v32": "kept", "dsr": 0.97}
    (b / "zzbatch.json").write_text(json.dumps({"batch": "zzbatch", "trials_after": 9, "ledger_t_bar": 3.0,
                                                "results": {"zz_a": sc, "zz_b": {**sc, "full_wf_sharpe": -0.1, "recent_wf_sharpe": -0.2, "tier_v32": "below"}}}))
    g = OPS.grade_batch(tmp_path, "zzbatch", write=True)
    assert [r["test"] for r in g["rows"]] == ["zz_a", "zz_b"] and g["rows"][0]["group"] == "promising" and g["rows"][0]["dsr"] == 0.97
    assert g["rows"][1]["group"] == "failed" and "zzbatch: 2 results" in g["line"] and "zzbatch" in OPS.grades(tmp_path)
    rd = tmp_path / "research" / "runner"
    (rd / "zzbatch.json").write_text(json.dumps({"status": "failed"}))
    now = dt.datetime(2026, 12, 7, 8, 0, tzinfo=OPS.NY)
    d = OPS.digest(tmp_path, now, write=True)
    assert set(d["lights"]) == {"data", "daily_pass", "batches", "paper", "alpaca", "policy", "ops", "fixes"}
    assert all(v["light"] in OPS.LIGHTS for v in d["lights"].values())
    assert d["lights"]["batches"]["light"] == "failed" and d["lights"]["data"]["light"] == "failed" and "batches" in d["headline"]
    assert OPS.latest_digest(tmp_path)["day"] == "2026-12-07" and "DAISY daily digest" in OPS.digest_text(d)
    assert OPS._last_session(dt.datetime(2026, 12, 7, 8, 0, tzinfo=OPS.NY)) == "2026-12-04"       # Monday morning: Friday


def test_data_light_is_green_after_a_market_holiday(tmp_path, monkeypatch):
    monkeypatch.setattr(OPS, "_last_bar", lambda data: "2026-12-24")
    data_light = lambda *a: OPS.digest(tmp_path, dt.datetime(*a, tzinfo=OPS.NY))["lights"]["data"]["light"]  # noqa: E731
    assert data_light(2026, 12, 25, 16, 40) == "success"      # Christmas, a Friday: no bar is due
    assert data_light(2026, 12, 28, 8, 0) == "success"        # Monday morning, still Thursday's bar
    assert data_light(2026, 12, 28, 17, 0) == "error"         # Monday after the close: a really missing bar still shows
