"""The maintenance bot's rules (abg/research_bot/maint.py): small / major / blocked, approvals tied to a commit, the
auto-merge switch, the daily cap, revert and pause after bad patches, the rescue of a push that breaks the test site,
and the Ops deck's data. Made-up pull requests and fake git; no network."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from abg.research_bot import maint as MT
from abg.research_bot import ops as OPS

NOW = dt.datetime(2026, 12, 8, 3, 0, tzinfo=OPS.NY)
DEBRIEF = '<!-- daisy-debrief {"what_broke": "Lab row had no name", "cause": "title not set", "fix": "set it", "tests": "test_x"} -->'


@pytest.fixture()
def data(tmp_path):
    d = tmp_path / "abg-next-data"
    (d / "research").mkdir(parents=True)
    return d


def f(path, n=5):
    return {"path": path, "added": n, "deleted": 0}


def test_classify_small_major_blocked():
    assert MT.classify([f("abg/api/static/daisy/lab.js"), f("tests/test_lab.py")])["size"] == "small"
    m = MT.classify([f("abg/research_bot/builder.py"), f("tests/test_b.py")])
    assert m["size"] == "major" and "scoring" in m["reasons"][0]
    assert MT.classify([f("abg/api/static/daisy/lab.js")])["size"] == "major"                      # no test
    assert MT.classify([f("abg/api/static/daisy/lab.js", 90), f("tests/t.py")])["size"] == "major"   # too big
    assert MT.classify([f(f"abg/api/static/daisy/x{i}.js") for i in range(4)] + [f("tests/t.py")])["size"] == "major"
    for p in ("docs/automation_policy.yaml", "docs/ledger.csv", ".github/workflows/tests.yml", "docs/maint/known_failures.txt",
              "abg/research_bot/maint.py", "configs/stocks.yaml", ".env", "research/books/x.json", "abg/research_bot/guard.py"):
        assert MT.classify([f(p), f("tests/t.py")])["size"] == "blocked", p


def test_parse_debrief():
    d = MT.parse_debrief("Fixes the row.\n" + DEBRIEF)
    assert d["what_broke"] == "Lab row had no name" and d["fix"] == "set it"
    assert MT.parse_debrief("no block")["missing"]


def pr(n, size="small", checks="success", sha="abc1234def", body=True, state="open"):
    files = [f("abg/api/static/daisy/lab.js"), f("tests/t.py")] if size == "small" else [f("abg/research_bot/lab.py"), f("tests/t.py")]
    return {"number": n, "title": f"fix {n}", "branch": f"maint/{n}", "sha": sha, "state": state, "checks": checks, "files": files,
            "class": MT.classify(files), "debrief": MT.parse_debrief(DEBRIEF if body else "")}


def test_plan_waits_for_switch_approval_and_checks(data):
    prs = {"1": pr(1), "2": pr(2, "major"), "3": pr(3, checks="pending"), "4": pr(4, body=False)}
    p = {x["number"]: x for x in MT.plan(data, prs, NOW)}
    assert not p[1]["merge"] and "auto-merge is off" in p[1]["why"]
    assert not p[2]["merge"] and "major" in p[2]["why"]
    assert "tests" in p[3]["why"] and "debrief" in p[4]["why"]
    MT.set_switch(data, True, "Toluwani", NOW)
    p = {x["number"]: x for x in MT.plan(data, prs, NOW)}
    assert p[1]["merge"] and not p[2]["merge"]                    # the switch never merges a major fix
    MT.decide(data, 2, "approve", "Toluwani", "abc1234", now=NOW)
    assert {x["number"]: x for x in MT.plan(data, prs, NOW)}[2]["merge"]


def test_approval_covers_only_the_commit_seen(data):
    MT.decide(data, 2, "approve", "Toluwani", "0dd0000", now=NOW)
    p = MT.plan(data, {"2": pr(2, "major", sha="abc1234def")}, NOW)[0]
    assert not p["merge"] and "major" in p["why"]
    with pytest.raises(ValueError):
        MT.decide(data, 2, "approve", "x", "")
    MT.decide(data, 2, "deny", "Toluwani", "abc1234", now=NOW)
    assert "denied" in MT.plan(data, {"2": pr(2, "major")}, NOW)[0]["why"]


def test_blocked_never_merges_even_approved(data):
    files = [f("docs/ledger.csv"), f("tests/t.py")]
    p = {**pr(9), "files": files, "class": MT.classify(files)}
    MT.set_switch(data, True, "T", NOW)
    MT.decide(data, 9, "approve", "T", "abc1234", now=NOW)
    assert "blocked" in MT.plan(data, {"9": p}, NOW)[0]["why"]


def fake_gh(checks_by_sha, prs=()):
    def gh(path):
        if path.startswith("pulls?"):
            return list(prs)
        if path.startswith("commits/"):
            st = checks_by_sha.get(path.split("/")[1], "success")
            return {"check_runs": [{"status": "completed", "conclusion": st}]}
        raise AssertionError(path)
    return gh


def test_tick_merges_caps_reverts_and_pauses(data, monkeypatch):
    MT.set_switch(data, True, "T", NOW)
    prs = {str(n): pr(n, sha=f"{n:07d}aaa") for n in range(1, 6)}
    (MT.mdir(data) / "prs.json").write_text(json.dumps({"at": NOW.isoformat(), "prs": prs}))
    merged = []
    r = MT.tick(data, NOW, gh=fake_gh({}), merge_fn=lambda p: (merged.append(p["number"]) or True, "merged", f"m{p['number']:06d}"),
                do_watch=False, rescue_fn=None)
    assert merged == [1, 2, 3] and len(r["merged"]) == 3          # daily cap of 3
    # fix 1's merge then fails its tests on next: reverted, one bad patch, not paused yet
    reverts = []
    later = NOW + dt.timedelta(minutes=30)
    MT.tick(data, later, gh=fake_gh({"m000001": "failure"}), merge_fn=lambda p: (False, "x", None),
            revert_fn=lambda sha, n: (reverts.append(n) or True, "reverted", "r1"), do_watch=False, rescue_fn=None)
    assert reverts == [1] and not MT.switch(data)["paused"]
    MT.tick(data, later, gh=fake_gh({"m000002": "failure"}), merge_fn=lambda p: (False, "x", None),
            revert_fn=lambda sha, n: (reverts.append(n) or True, "reverted", "r2"), do_watch=False, rescue_fn=None)
    assert reverts == [1, 2] and "2 bad patches" in MT.switch(data)["paused"]
    assert "paused" in MT.plan(data, {"9": pr(9)}, later)[0]["why"]
    MT.resume(data, "T", later)
    assert not MT.switch(data)["paused"]


def fake_git(head, held_log):
    def git(*a):
        if a[0] == "rev-parse":
            return 0, head + "\n"
        if a[0] == "log":
            return 0, held_log
        if a[0] == "show":
            return 0, {"c1c1c1c": "abg/api/static/daisy/lab.js\n", "c2c2c2c": "docs/ledger.csv\n"}[a[-1]]
        raise AssertionError(a)
    return git


def test_rescue_reverts_code_commits_only(data, monkeypatch):
    from abg.research_bot import live_sync as LS
    LS.state_file(data).write_text(json.dumps({"held": {"c1c1c1c": "test site: health 502 after 180 s"}, "live_sha": "good000"}))
    rec = MT.rescue_plan(data, NOW, git=fake_git("c1c1c1c", "c1c1c1c\tbreak the lab\nc2c2c2c\tLedger: batch row\n"))
    assert rec["status"] == "proposed" and [c["sha"] for c in rec["commits"]] == ["c1c1c1c"]   # the ledger row is kept
    monkeypatch.setattr(MT, "rescue_plan", lambda d, n: json.loads((MT.mdir(d) / "rescue.json").read_text()))
    calls = []
    r = MT.tick(data, NOW, gh=fake_gh({}), do_watch=False, rescue_fn=lambda rec: (calls.append(1) or True, "reverted 1", "rv"),
                post=lambda *a: None)
    assert r["rescue"] == "proposed" and not calls                # switch off: waits for his Approve
    MT.decide(data, 0, "approve", "Toluwani", "c1c1c1c", now=NOW)
    r = MT.tick(data, NOW, gh=fake_gh({}), do_watch=False, rescue_fn=lambda rec: (calls.append(1) or True, "reverted 1", "rv"))
    assert r["rescue"] == "reverted" and calls == [1]
    assert MT.deck(data, NOW)["rescue"]["by"] == "your approval"


def test_rescue_not_needed_once_next_moves_on(data):
    from abg.research_bot import live_sync as LS
    LS.state_file(data).write_text(json.dumps({"held": {"c1c1c1c": "test site: health 502"}, "live_sha": "good000"}))
    MT.rescue_plan(data, NOW, git=fake_git("c1c1c1c", "c1c1c1c\tbreak\n"))
    assert MT.rescue_plan(data, NOW, git=fake_git("c9c9c9c", "")) is None
    assert json.loads((MT.mdir(data) / "rescue.json").read_text())["status"] == "not needed"


def test_watch_confirms_on_second_pass(data, monkeypatch):
    monkeypatch.setattr(MT, "_views", lambda d: [{"kind": "page_error", "key": "Lab", "words": "the Lab page fails"}])
    monkeypatch.setattr(MT, "_stuck_rows", lambda d, n: [])
    monkeypatch.setattr(OPS, "digest", lambda d, n=None, write=False: {"lights": {}})
    w1 = MT.watch(data, NOW, server_errors=lambda: [], health=lambda p: "200")
    assert w1["issues"][0]["confirmed"] is False
    w2 = MT.watch(data, NOW, server_errors=lambda: [], health=lambda p: "200")
    assert w2["issues"][0]["confirmed"] is True
    assert MT.state_for_bot(data)["issues"][0]["kind"] == "page_error"


def test_deck_shows_waiting_cards(data):
    (MT.mdir(data) / "prs.json").write_text(json.dumps({"at": NOW.isoformat(), "prs": {"2": {**pr(2, "major"), "url": "u", "created": None}}}))
    d = MT.deck(data, NOW)
    c = d["cards"][0]
    assert d["waiting_on_you"] == 1 and c["status"] == "waiting" and c["can_decide"] and c["debrief"]["fix"] == "set it"
    assert d["switch"]["automerge"] is False


def test_refuses_live_folder(tmp_path):
    assert MT.tick(tmp_path / "abg-data", NOW)["did"] == "nothing"


def test_read_only_shared_folder_uses_the_site_inbox(tmp_path, monkeypatch):
    """Live reads the test site's maint folder through a symlink but may not write it (Read-only file system, Dec 8)."""
    test_data, live_data = tmp_path / "abg-next-data", tmp_path / "abg-data"
    (test_data / "research").mkdir(parents=True)
    shared = MT.mdir(test_data)
    real = MT._append

    def ro(f, rec):
        if shared in f.parents:
            raise OSError(30, "Read-only file system")
        return real(f, rec)
    monkeypatch.setattr(MT, "mdir", lambda d: shared)           # live sees the same folder
    monkeypatch.setattr(MT, "_append", ro)
    monkeypatch.setattr(MT, "_apply_switch", lambda d, r: (_ for _ in ()).throw(OSError(30, "Read-only file system")))
    MT.decide(live_data, 3, "approve", "Toluwani", "abc1234", now=NOW)
    MT.set_switch(live_data, True, "Toluwani", NOW)
    assert MT.decisions(live_data)[3]["decision"] == "approve"   # the deck shows it at once
    assert MT.switch(live_data)["pending"] == "on" and not MT.switch(live_data)["automerge"]
    monkeypatch.undo()
    assert MT.import_inbox(test_data, src=live_data) == 2       # the test site's tick moves both across, once
    assert MT.import_inbox(test_data, src=live_data) == 0
    assert MT.decisions(test_data)[3]["decision"] == "approve" and MT.switch(test_data)["automerge"]
    p = MT.plan(test_data, {"3": pr(3, "major")}, NOW)[0]
    assert p["merge"]


def test_deck_buttons_and_writes_are_admin_only(monkeypatch, tmp_path):
    for k, v in {"ABG_ALLOW_SYNTHETIC": "true", "ABG_PROVIDER_ORDER": "synthetic", "ABG_CACHE_DIR": str(tmp_path),
                 "ABG_AI_ENABLED": "false", "ABG_DATA_DIR": str(tmp_path / "data"), "ABG_MONITOR_ON_SERVE": "false",
                 "ABG_ADMIN_TOKEN": "admin-secret", "ABG_VIEW_TOKEN": "view-secret"}.items():
        monkeypatch.setenv(k, v)
    from fastapi.testclient import TestClient
    from abg.api.server import app
    v, a = {"Authorization": "Bearer view-secret"}, {"Authorization": "Bearer admin-secret"}
    body = {"pr": 3, "decision": "approve", "sha": "abc1234", "by": "t"}
    with TestClient(app) as c:
        assert c.get("/api/research-bot/ops/deck", headers=v).json()["admin"] is False
        assert c.get("/api/research-bot/ops/deck", headers=a).json()["admin"] is True
        assert c.post("/api/research-bot/ops/fix-decision", json=body, headers=v).status_code == 403
        assert c.post("/api/research-bot/ops/maint-switch", json={"on": True}, headers=v).status_code == 403
        assert c.post("/api/research-bot/ops/fix-decision", json=body, headers=a).json()["ok"] is True


def test_cancelled_run_is_not_a_failure(data):
    """Fix #3 was reverted because a newer push cancelled the tests run on its merge commit (Dec 8 2026)."""
    def gh(runs):
        return lambda path: [] if path.startswith("pulls?") else {"check_runs": runs}
    assert MT._checks("m1", gh([{"status": "completed", "conclusion": "cancelled"}])) == "pending"
    assert MT._checks("m1", gh([{"status": "completed", "conclusion": "cancelled"}, {"status": "completed", "conclusion": "success"}])) == "success"
    assert MT._checks("m1", gh([{"status": "completed", "conclusion": "failure"}])) == "failure"
    (MT.mdir(data) / "merges.jsonl").write_text(json.dumps({"at": NOW.isoformat(), "kind": "merge", "pr": 3, "sha": "m1"}) + "\n")
    reverts = []
    MT.tick(data, NOW, gh=gh([{"status": "completed", "conclusion": "cancelled"}]), revert_fn=lambda s, n: (reverts.append(n) or True, "r", "x"),
            do_watch=False, rescue_fn=None)
    assert reverts == [] and not MT.bad_patches(data, NOW)


def test_merged_fix_shows_merged_before_github_catches_up(data):
    """Dec 8 2026: fix #4 merged, but the deck (GitHub read up to 15 minutes old) still listed it open, the next tick
    recorded it again and the deck said "daily cap of 3 reached"."""
    MT.decide(data, 4, "approve", "Toluwani", "abc1234", now=NOW)
    (MT.mdir(data) / "prs.json").write_text(json.dumps({"at": NOW.isoformat(), "prs": {"4": {**pr(4, "major"), "url": "u", "created": None}}}))
    calls = []
    MT.tick(data, NOW, gh=fake_gh({}), merge_fn=lambda p: (calls.append(1) or True, "merged", "m4"), do_watch=False, rescue_fn=None)
    MT.tick(data, NOW, gh=fake_gh({}), merge_fn=lambda p: (calls.append(1) or True, "merged", "m4"), do_watch=False, rescue_fn=None)
    assert calls == [1]                                   # merged once
    c = MT.deck(data, NOW)["cards"][0]
    assert c["status"] == "merged" and c["waits_for"] is None and not c["can_decide"]
    with (MT.mdir(data) / "merges.jsonl").open("a") as fh:   # an old duplicate record does not use up the cap
        fh.write(json.dumps({"at": NOW.isoformat(), "kind": "merge", "pr": 4, "sha": "m4"}) + "\n")
    assert MT.deck(data, NOW)["merged_today"] == 1
