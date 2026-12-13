"""The Lab's What's new debrief: ledger rows joined with their stored results, exams and data, newest first."""
import json

from abg.research_bot import lab as LB
from abg.research_bot import whatsnew as WN

HEAD = "name,script,spec_fingerprint,trials_added,trials_after,where,provenance,result_sha256,ran_at,note"


def test_batches_exams_newest_first(tmp_path, monkeypatch):
    import datetime as dt
    now = dt.datetime.now(dt.timezone.utc)
    led = tmp_path / "ledger.csv"
    led.write_text(HEAD + "\nold,s.py,cc,1,200,server,p,s,2020-01-01T00:00:00Z,old" + f"\nbatch98,s.py,aa,2,240,server,p,s,{(now - dt.timedelta(days=2)).isoformat()},docs/29 batch 98: made-up\n"
                   f"batch99,s.py,bb,1,241,server,p,s,{(now - dt.timedelta(hours=3)).isoformat()},docs/29 batch 99: made-up\n")
    monkeypatch.setattr(LB, "ledger_files", lambda: [led])
    b = tmp_path / "research" / "books"
    b.mkdir(parents=True)
    sc = {"full_wf_sharpe": 1.5, "recent_wf_sharpe": 1.5, "full_max_dd": -0.13, "recent_cagr": 0.17, "spy_recent_cagr": 0.14, "alpha_t": 3.9,
          "tier_v33": "passes", "v32_significant": True, "checks": {"recent_t": True}}
    (b / "batch99.json").write_text(json.dumps({"batch": "batch99", "ledger_t_bar": 3.7, "results": {"zz_short": sc,
                                     "zz_long": {**sc, "full_wf_sharpe": 0.3, "tier_v33": "below", "checks": {"recent_t": False}}}}))
    (b / "exam_zz.json").write_text(json.dumps({"exam_passed": True, "costs_ok": True, "halves_ok": False}))
    v = WN.view(tmp_path, 14)
    ids = [i["id"] for i in v["items"]]
    assert "batch:old" not in ids and ids.index("batch:batch99") < ids.index("batch:batch98")
    b99 = next(i for i in v["items"] if i["id"] == "batch:batch99")
    assert [r["test"] for r in b99["rows"]][-1] == "zz_long" and b99["trials"] == {"added": 1, "after": 241} and b99["best"]["sharpe"] == 1.5
    ex = next(i for i in v["items"] if i["kind"] == "exam")
    assert ex["tone"] == "pass" and ex["checks"] == {"costs_ok": True, "halves_ok": False}
    assert v["kinds"]["batch"] == 2 and v["now"]["trials"] == 241


def test_family_trial_count_reads_only_batches_that_ran(monkeypatch):
    from abg.research_bot import lab as LB
    monkeypatch.setattr(LB, "_ledger_rows", lambda: [{"name": "batch27"}, {"name": "batch196"}, {"name": "batch999"}])
    fam = {f["family"]: f for f in LB.family_trials()}["noise-band day rule"]
    assert fam == {"family": "noise-band day rule", "trials": 7, "batches": 2}
