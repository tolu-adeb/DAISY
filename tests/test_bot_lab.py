"""The Lab page (abg/research_bot/lab.py): stored tests read as stored, the rating, odds, plain words and the queue."""
import json

import pytest

from abg.research_bot import lab as LB


def _data(tmp_path):
    b = tmp_path / "research" / "books"
    b.mkdir(parents=True)
    (b / "flow_batch5.json").write_text(json.dumps({"batch": "flow_batch5", "fingerprint": "abc", "ledger_t_bar": 3.49, "books": {
        "rebal_flow_ls": {"from": "2003-01-02", "years": 22.5, "sharpe": 0.6, "t": 2.87, "halves_sharpe": [0.7, 0.5], "cagr": 0.086,
                          "max_dd": -0.205, "checks": {"sharpe": False, "t": False, "halves": True, "max_dd": False}, "verdict": "fails"}},
        "blends": {"blend_flow_long": {"from": "2003-01-02", "years": 22.5, "sharpe": 1.065, "t": 4.98, "halves_sharpe": [1.0, 1.1], "cagr": 0.125,
                                       "max_dd": -0.171, "spy_same_window": {"sharpe": 0.55}, "books": ["SPY", "tlt_month_end", "rebal_flow_ls"], "checks": {"sharpe": False, "t": True, "halves": True, "max_dd": False},
                                       "verdict": "fails"}}}))
    (b / "pead_batch13.json").write_text(json.dumps({"batch": "pead_batch13", "ledger_t_bar": 3.56, "book": {
        "from": "2005-09-27", "years": 19.7, "sharpe": 0.193, "t": 0.86, "halves_sharpe": [0.367, -0.002], "max_dd": -0.2862,
        "checks": {"sharpe": False, "halves": False, "max_dd": False, "t": False}, "verdict": "fails"}}))
    (b / "rules_batch.json").write_text(json.dumps({"arms": {"crisis_off": {"verdict": "passes", "wf": {"sharpe": 0.425, "max_dd": -0.185}}}}))
    return tmp_path



@pytest.fixture(autouse=True)
def no_repo_ledger(monkeypatch):
    """The Lab's count also reads the committed ledger; these tests use only their own made-up result files."""
    monkeypatch.setattr(LB, "ledger_files", lambda: [])


def test_view_reads_ranks_and_rates(tmp_path):
    v = LB.view(_data(tmp_path))
    names = [t["name"] for t in v["tests"]]
    assert set(names) == {"rebal_flow_ls", "blend_flow_long", "pead_batch13", "crisis_off"} and names[0] == "blend_flow_long"
    top = v["tests"][0]
    assert top["verdict"] == "fails" and top["spy_sharpe"] == 0.55 and top["rating"]["meets"]["sharpe"] is False
    assert top["rating"]["grade"] == "B" and top["rating"]["capped_by_goals"] and top["rank"] == 1 and "_csv" not in top
    assert v["summary"]["tests"] == 4 and v["summary"]["passed_registered"] == 1 and v["summary"]["meet_goals"] == 0
    pead = next(t for t in v["tests"] if t["name"] == "pead_batch13")
    assert pead["rating"]["grade"] == "F" and pead["odds"]["p_goal"] < 0.01
    crisis = next(t for t in v["tests"] if t["name"] == "crisis_off")
    assert "the t statistic" in crisis["rating"]["missing"] and crisis["odds"] is None


def test_goals_change_the_view_not_the_verdict(tmp_path):
    d = _data(tmp_path)
    easy = LB.view(d, goal=1.0, dd_limit=-0.25, beat_spy=True)
    top = next(t for t in easy["tests"] if t["name"] == "blend_flow_long")
    assert top["rating"]["meets_all"] is True and top["rating"]["grade"] == "A" and top["verdict"] == "fails" and easy["summary"]["meet_goals"] == 1
    assert easy["goals"] == {"sharpe": 1.0, "max_dd": -0.25, "beat_spy": True}


def test_explain_and_holdout(tmp_path):
    d = _data(tmp_path)
    (d / "research" / "books" / "holdout_v6.json").write_text(json.dumps({"verdict": "does not hold up", "holdout": {"sharpe": -0.132, "from": "2025-07-01", "to": "2026-11-30"},
                                                                         "spy_holdout": {"sharpe": 0.728}, "parts_sharpe_holdout": {"rebal_flow_ls": 0.17, "tlt_month_end": -0.463}}))
    v = LB.view(d, detail="flow_batch5:books/rebal_flow_ls")
    why = " ".join(v["detail"]["why"])
    assert "0.60" in why and "did not pass" in why and "Final exam" in why and "0.17" in why and v["detail"]["fan"] is None
    assert len(v["tests"]) == 4                                      # the holdout file is not listed as a test
    vm = LB.view(d, goal=1.0, dd_limit=-0.25, detail="flow_batch5:blends/blend_flow_long")
    tm = next(t for t in vm["tests"] if t["name"] == "blend_flow_long")
    assert tm["rating"]["grade"] == "D" and tm["rating"]["weak_parts"] == ["tlt_month_end", "rebal_flow_ls"] and vm["summary"]["best"]["name"] != "blend_flow_long" and tm["holdout"] == "parts spent"
    mix = " ".join(vm["detail"]["why"])
    assert "its part rebal_flow_ls was inside the one final-exam look" in mix and "3.56" in mix     # today's ledger bar, not its own
    other = " ".join(LB.view(d, detail="pead_batch13:book")["detail"]["why"])
    assert "edge faded" in other and "has not been tested on the sealed" in other


def test_queue_waits_for_a_yes(tmp_path):
    with pytest.raises(ValueError):
        LB.add_request(tmp_path, "short", "T")
    r = LB.add_request(tmp_path, "Buy the three strongest sectors each month and hold SPY otherwise.", "Toluwani", {"sharpe": 1.2})
    assert r["status"] == "waiting for approval" and LB.queue(tmp_path)[0]["id"] == r["id"]
    done = LB.decide(tmp_path, r["id"], "approved", "Toluwani")
    assert done["status"] == "approved" and "has not run" in done["note"] and LB.queue(tmp_path)[0]["status"] == "approved"
    with pytest.raises(ValueError):
        LB.decide(tmp_path, r["id"], "denied")
    with pytest.raises(KeyError):
        LB.decide(tmp_path, "nope", "denied")


def test_lab_twin_caveat_and_recent_walk_forward_keys(tmp_path):
    import json
    from abg.research_bot import lab as L
    books = tmp_path / "research" / "books"
    books.mkdir(parents=True)
    (books / "flow_batch7.json").write_text(json.dumps({"books": {"ief_month_end": {"sharpe": 0.749, "max_dd": -0.09, "from": "2002-07-01", "verdict": "candidate"}}}))
    (books / "batch19.json").write_text(json.dumps({"books": {"new_book": {"sharpe": 0.9, "from": "2010-01-01", "recent_wf_sharpe": 0.71,
                                                    "recent_wf_se": 0.4, "spy_recent_sharpe": 0.66, "full_wf_sharpe": 0.8, "verdict": "fails"}}}))
    (books / "holdout_v6.json").write_text(json.dumps({"holdout": {"sharpe": -0.132}, "parts_sharpe_holdout": {"tlt_month_end": -0.463}}))
    t = {x["name"]: x for x in L.view(tmp_path)["tests"]}
    assert "tlt_month_end" in t["ief_month_end"]["twin_caveat"] and "0.91" in t["ief_month_end"]["twin_caveat"] and "-0.46" in t["ief_month_end"]["twin_caveat"]
    assert t["ief_month_end"]["recent"] == {"recent_wf_sharpe": None, "recent_wf_se": None, "spy_recent_sharpe": None, "full_wf_sharpe": None}
    assert t["new_book"]["recent"]["recent_wf_sharpe"] == 0.71 and t["new_book"]["recent"]["spy_recent_sharpe"] == 0.66 and t["new_book"]["twin_caveat"] is None
    assert t["new_book"]["rating"]["basis"].startswith("since 2020") and t["new_book"]["rating"]["headline_sharpe"] == 0.71
    assert t["ief_month_end"]["rating"]["basis"].startswith("full history") and t["ief_month_end"]["rating"]["headline_sharpe"] == 0.749


def test_lab_lists_v31_scores_and_never_calls_a_kept_tier_a_pass(tmp_path):
    b = tmp_path / "research" / "books"
    b.mkdir(parents=True)
    sc = {"recent_wf_sharpe": 1.493, "recent_wf_se": 0.6, "spy_recent_sharpe": 0.61, "full_wf_sharpe": 1.44, "full_t": 4.1, "alpha_t": 3.54,
          "recent_cagr": 0.1735, "full_max_dd": -0.16, "from": "2017-01-03", "crash_dd": {"covid": -0.1},
          "checks": {"recent_t": True, "beats_spy_recent": True, "crash_safe": True, "full_sharpe": True, "full_t_at_bar": True},
          "tier": "passes", "tier_v32": "kept", "v32_significant": False}
    assert LB._verdict({"tier": "passes", "v32_significant": False}, None) == "candidate, not a pass"
    low = {**sc, "recent_wf_sharpe": -0.2, "full_wf_sharpe": -0.1, "tier": "below", "tier_v32": "below"}
    (b / "batch24.json").write_text(json.dumps({"batch": "batch24", "trials_after": 209, "ledger_t_bar": 3.674,
                                                "results": {"blend_v24": sc, "officer_change20_short": low}, "regimes": {"blend_v24": {"robust": True}}}))
    (b / "exam_v23.json").write_text(json.dumps({"batch": "exam_v23", "results": {"blend_v23": {**sc, "tier": "passes"}}}))    # a report, never a row
    v = LB.view(tmp_path)
    rows = {t["name"]: t for t in v["tests"]}
    assert set(rows) == {"blend_v24", "officer_change20_short"} and v["summary"]["ledger_trials"] == 209
    top = rows["blend_v24"]
    assert top["verdict"] == "candidate, not a pass" and top["tier"] == "kept" and top["sharpe"] == 1.44 and top["t"] == 3.54
    assert top["max_dd"] == -0.16 and top["recent"]["recent_wf_sharpe"] == 1.493 and rows["officer_change20_short"]["verdict"] == "fails"
    assert v["summary"]["passed_registered"] == 0


def test_lab_cards_group_plainly_and_paper_approval_is_append_only(tmp_path):
    b, pp = tmp_path / "research" / "books", tmp_path / "research" / "paper"
    b.mkdir(parents=True); pp.mkdir(parents=True)
    sc = {"recent_wf_sharpe": 1.493, "spy_recent_sharpe": 0.61, "full_wf_sharpe": 1.44, "alpha_t": 3.54, "recent_cagr": 0.1735, "full_max_dd": -0.16,
          "from": "2017-01-03", "checks": {"recent_t": True}, "tier_v32": "kept"}
    low = {**sc, "recent_wf_sharpe": -0.2, "full_wf_sharpe": -0.1, "tier_v32": "below"}
    (b / "batch24.json").write_text(json.dumps({"batch": "batch24", "trials_after": 209, "ledger_t_bar": 3.674, "results": {"blend_v24": sc, "officer_change20_short": low}}))
    v = LB.view(tmp_path)
    rows = {t["name"]: t for t in v["tests"]}
    top, shut = rows["blend_v24"]["card"], rows["officer_change20_short"]["card"]
    assert top["group"] == "promising" and top["badge"] == "candidate" and top["plain_name"] == "Kept mix + late-filer and dilution shorts" and top["can_approve"]
    assert "3.54" in top["why_not"] and "3.67" in top["why_not"] and "209" in top["why_not"]
    assert shut["group"] == "failed" and shut["badge"] == "closed" and not shut["can_approve"]
    assert v["groups"]["promising"][0] == rows["blend_v24"]["id"] and v["plain"]["passed_at_goal"] == 0 and v["plain"]["best"]["sharpe"] == 1.493
    assert "209 trials counted" in v["plain"]["line"] and "0 passed every bar" in v["plain"]["line"]
    with pytest.raises(ValueError):
        LB.approve_paper(tmp_path, rows["officer_change20_short"]["id"])
    with pytest.raises(KeyError):
        LB.approve_paper(tmp_path, "nope")
    row = LB.approve_paper(tmp_path, rows["blend_v24"]["id"], "T")
    assert row["label"] == "under test" and row["paper_only"] is True and row["sent_to_broker"] is False and row["start_equity"] == 100000.0
    with pytest.raises(ValueError):
        LB.approve_paper(tmp_path, rows["blend_v24"]["id"])
    log = LB.paper_approvals(tmp_path)
    assert log["chain_ok"] and list(log["books"]) == ["blend_v24"]
    ut = {t["name"]: t for t in LB.view(tmp_path)["tests"]}["blend_v24"]["card"]
    assert ut["under_test"]["value"] is None and ut["under_test"]["sessions"] == 0 and not ut["can_approve"] and ut["group"] == "promising"
    assert ut["paper_status"] == "internal" and shut["paper_status"] == "none"
    day = row["at"][:10]
    (pp / "blend_v24.csv").write_text(f",ret\n2020-01-02,0.5\n{day},0.5\n2099-01-04,0.01\n2099-01-05,-0.02\n")
    ut = {t["name"]: t for t in LB.view(tmp_path)["tests"]}["blend_v24"]["card"]["under_test"]
    assert ut["sessions"] == 2 and ut["value"] == round(100000 * 1.01 * 0.98, 2) and ut["as_of"] == "2099-01-05"
    f = tmp_path / "research_bot" / "lab_paper.jsonl"
    f.write_text(f.read_text().replace('"under test"', '"kept"'))
    assert LB.paper_approvals(tmp_path)["chain_ok"] is False


def test_lab_never_counts_a_hindsight_pass_as_passed_at_goal(tmp_path):
    b = tmp_path / "research" / "books"
    b.mkdir(parents=True)
    sc = {"recent_wf_sharpe": 1.663, "recent_wf_se": 0.66, "spy_recent_sharpe": 0.61, "full_wf_sharpe": 1.694, "alpha_t": 4.26,
          "recent_cagr": 0.1998, "spy_recent_cagr": 0.1435, "full_max_dd": -0.152, "from": "2017-01-03",
          "checks": {"recent_t": True, "beats_spy_recent": True, "crash_safe": True, "full_sharpe": True, "full_t_at_bar": True},
          "tier_v32": "passes", "v32_significant": True}
    (b / "batch25.json").write_text(json.dumps({"batch": "batch25", "trials_after": 227, "ledger_t_bar": 3.69,
                                                "results": {"mix_h": {**sc, "hindsight": "a part chosen after its result"}, "mix_clean": sc}}))
    v = LB.view(tmp_path)
    rows = {t["name"]: t for t in v["tests"]}
    h, c = rows["mix_h"]["card"], rows["mix_clean"]["card"]
    assert h["badge"] == "candidate" and "hindsight" in h["why_not"] and h["group"] == "hindsight"
    assert c["badge"] == "candidate" and "profit factor goal" in c["why_not"] and v["plain"]["passed_at_goal"] == 0     # no stored series: not in data
    import pandas as pd
    idx = pd.bdate_range("2019-01-01", "2024-12-31")
    pd.Series([-0.001 if d.month % 4 == 0 else 0.002 for d in idx], index=idx).rename("ret").to_csv(b / "batch25_mix_clean.csv", header=True)
    (b / "profit_factor_report.json").write_text(json.dumps({"regrade": {"batch25_mix_clean": {"window_used": "recent", "recent": {"spy": {"pf_daily": 1.15, "pf_monthly": 1.8}}}}}))
    v = LB.view(tmp_path)
    c = {t["name"]: t for t in v["tests"]}["mix_clean"]
    assert c["pf_goal"]["meets"] and c["card"]["badge"] == "pass" and v["plain"]["passed_at_goal"] == 1 and v["plain"]["reach_both_goals"] == [c["card"]["plain_name"]]
    assert v["pf_regrade"]["meets_with_sharpe_goal"] == [c["id"]]
    d = json.loads((b / "batch25.json").read_text())
    d["results"]["mix_clean_same_days"] = sc
    (b / "batch25.json").write_text(json.dumps(d))
    pd.read_csv(b / "batch25_mix_clean.csv").to_csv(b / "batch25_mix_clean_same_days.csv", index=False)
    assert LB.view(tmp_path)["plain"]["reach_both_goals"] == [c["card"]["plain_name"]]       # the comparison copy is not counted


def test_profit_factor_is_display_only_and_computed_from_the_stored_series(tmp_path):
    import pandas as pd
    from abg.research_bot import desks as DK
    b = tmp_path / "research" / "books"
    b.mkdir(parents=True)
    idx = pd.bdate_range("2019-01-01", periods=600)
    r = pd.Series([0.02 if i % 2 == 0 else -0.01 for i in range(600)], index=idx)       # wins twice the size of losses, half the days
    r[[d.month == 6 for d in idx]] = -0.001                                              # and some losing months
    r.rename("ret").to_csv(b / "batchx_mix_a.csv", header=True)
    pf = DK.profit_factor(b / "batchx_mix_a.csv")
    assert 1.8 < pf["full"] < 2.0 and 1.8 < pf["recent"] < 2.05 and pf["spy_daily"] is None and 0.4 < pf["win_days"] <= 0.5 and pf["days"] == 600
    assert pf["monthly_full"] is not None and pf["monthly_full"] > 2
    assert DK.profit_factor(b / "missing.csv") is None
    sc = {"recent_wf_sharpe": 0.9, "spy_recent_sharpe": 0.61, "full_wf_sharpe": 0.9, "alpha_t": 1.0, "recent_cagr": 0.1, "full_max_dd": -0.1,
          "from": "2019-01-01", "tier_v32": "below", "v32_significant": False,
          "checks": {"recent_t": False, "beats_spy_recent": True, "crash_safe": True, "full_sharpe": False, "full_t_at_bar": False}}
    (b / "batchx.json").write_text(json.dumps({"batch": "batchx", "trials_after": 5, "ledger_t_bar": 3.0, "results": {"mix_a": sc, "mix_b": {**sc, "recent_wf_sharpe": 1.5}}}))
    v = LB.view(tmp_path)
    rows = {t["name"]: t for t in v["tests"]}
    assert 1.8 < rows["mix_a"]["pf"]["recent"] < 2.05 and rows["mix_b"]["pf"] is None
    assert rows["mix_a"]["verdict"] == "fails"                                             # a high profit factor never changes a verdict
    g = v["pf_regrade"]
    (b / "profit_factor_report.json").write_text(json.dumps({"regrade": {"batchx_mix_a": {"window_used": "recent", "full": {"spy": {"pf_daily": 1.1}},
                                                                                           "recent": {"spy": {"pf_daily": 1.12, "pf_monthly": 1.9}}}}}))
    v2 = {t["name"]: t for t in LB.view(tmp_path)["tests"]}
    assert set(v2) == {"mix_a", "mix_b"} and v2["mix_a"]["pf"]["spy_daily"] == 1.12 and v2["mix_a"]["pf"]["spy_monthly"] == 1.9     # the report is never a row
    q = v2["mix_a"]["pf_goal"]       # return a year is under SPY's in this fixture, so the goal is not met however high the profit factor
    assert q["meets"] is False and v2["mix_b"]["pf_goal"]["not_in_data"]
    from abg.research_bot.desks import pf_goal
    ok = pf_goal({"monthly_recent": 4.2, "spy_monthly": 1.8}, 0.199, 0.143, -0.152)
    assert ok["meets"] and not pf_goal({"monthly_recent": 3.3, "spy_monthly": 1.8}, 0.05, 0.143, -0.04)["meets"]          # tiny-return book: no
    assert pf_goal({"monthly_recent": 3.0, "spy_monthly": None}, 0.2, 0.1, -0.1)["not_in_data"] == ["above_spy_profit_factor"]
    assert not pf_goal({"monthly_recent": 2.6, "spy_monthly": 1.8}, 0.18, 0.143, -0.33)["meets"]
    assert g["with_series"] == 1 and g["without_series"] == 1 and g["above_1"] == 1 and g["order"] == [rows["mix_a"]["id"]]


def test_lab_hide_and_stop_paper_are_undoable_view_choices(tmp_path):
    b = tmp_path / "research" / "books"
    b.mkdir(parents=True)
    sc = {"recent_wf_sharpe": 1.493, "spy_recent_sharpe": 0.61, "full_wf_sharpe": 1.44, "alpha_t": 3.54, "recent_cagr": 0.1735, "full_max_dd": -0.16,
          "from": "2017-01-03", "checks": {"recent_t": True}, "tier_v32": "kept"}
    (b / "batch24.json").write_text(json.dumps({"batch": "batch24", "trials_after": 209, "ledger_t_bar": 3.674, "results": {"blend_v24": sc, "zz_low": {**sc, "full_wf_sharpe": -0.1, "recent_wf_sharpe": -0.2, "tier_v32": "below"}}}))
    v = LB.view(tmp_path)
    ids = {t["name"]: t["id"] for t in v["tests"]}
    with pytest.raises(KeyError):
        LB.set_hidden(tmp_path, "nope", True)
    LB.set_hidden(tmp_path, ids["zz_low"], True, "T")
    v = LB.view(tmp_path)
    assert v["groups"]["hidden"] == [ids["zz_low"]] and ids["zz_low"] not in v["groups"]["failed"] and "1 hidden by you" in v["plain"]["line"]
    assert {t["name"]: t for t in v["tests"]}["zz_low"]["verdict"] == "fails"            # the record is untouched
    with pytest.raises(ValueError):
        LB.set_hidden(tmp_path, ids["zz_low"], True)
    LB.set_hidden(tmp_path, ids["zz_low"], False)
    assert LB.view(tmp_path)["groups"]["hidden"] == []
    with pytest.raises(ValueError):
        LB.stop_paper(tmp_path, ids["blend_v24"], True)                                    # nothing on paper yet
    LB.approve_paper(tmp_path, ids["blend_v24"], "T")
    c = {t["name"]: t for t in LB.view(tmp_path)["tests"]}["blend_v24"]["card"]
    assert c["can_stop"] and not c["can_resume"] and c["paper_stopped"] is None
    LB.stop_paper(tmp_path, ids["blend_v24"], True, "T")
    c = {t["name"]: t for t in LB.view(tmp_path)["tests"]}["blend_v24"]["card"]
    assert c["paper_words"] == "Paper stopped" and c["can_resume"] and c["paper_stopped"]["by"] == "T"
    LB.stop_paper(tmp_path, ids["blend_v24"], False)
    c = {t["name"]: t for t in LB.view(tmp_path)["tests"]}["blend_v24"]["card"]
    assert c["paper_words"] == "On paper: inside DAISY" and c["can_stop"]


def test_ask_the_lab_drafts_an_idea_and_follows_it_into_the_ledger(tmp_path, monkeypatch):
    d = LB.draft("Short stocks after a late 10-K filing, and try options skew too", 3, ledger_now=239)
    assert d["family"] == "filings" and d["not_in_data"] == ["options prices"] and d["trials"] == 3
    assert d["ledger_after"] == 242 and d["bar_after"] == LB.bar_at(242) and LB.bar_at(209) == 3.674
    assert LB.draft("something entirely new here", 99, ledger_now=10)["trials"] == LB.MAX_VARIANTS
    r = LB.add_request(tmp_path, "Hold the best sector ETFs each month", "Admin", variants=2, parent="batch9:x")
    assert r["draft"]["family"] == "sector" and r["parent"] == "batch9:x" and r["status"] == "waiting for approval"
    led = tmp_path / "ledger.csv"
    led.write_text(f"name,trials_added,trials_after,recorded_at,note\nbatch40,2,241,2026-12-07,lab:{r['id']} sector months\n")
    monkeypatch.setattr(LB, "ledger_files", lambda: [led])
    q = LB.queue(tmp_path)[0]
    assert q["status"] == "registered and run" and q["ledger_row"]["name"] == "batch40"


def test_pf_goal_falls_back_to_the_runs_own_spy_profit_factor(tmp_path):
    """A v3.3 result stores SPY's monthly PF itself; the Lab uses it when the regrade report has no entry for the file."""
    import numpy as np
    import pandas as pd
    b = tmp_path / "research" / "books"
    b.mkdir(parents=True)
    sc = {"full_wf_sharpe": 1.4, "recent_wf_sharpe": 1.5, "full_max_dd": -0.13, "recent_cagr": 0.17, "spy_recent_cagr": 0.14, "alpha_t": 3.9,
          "spy_pf_monthly_recent": 1.8, "tier_v33": "passes", "v32_significant": True,
          "checks": {"recent_t": True, "beats_spy_recent": True, "crash_safe": True, "full_sharpe": True, "pf_rule": True}}
    (b / "batch99.json").write_text(json.dumps({"batch": "batch99", "ledger_t_bar": 3.7, "results": {"zz_short": sc}}))
    idx = pd.bdate_range("2019-01-01", periods=1500)
    r = pd.Series(np.random.default_rng(1).normal(0.001, 0.01, 1500), index=idx)
    r.rename("ret").to_csv(b / "batch99_zz_short.csv", header=True)
    t = next(x for x in LB.view(tmp_path)["tests"] if x["name"] == "zz_short")
    assert t["pf_goal"]["spy_monthly"] == 1.8 and "above_spy_profit_factor" not in t["pf_goal"]["not_in_data"]


def test_soft_drop_tier_read_from_the_drop_report(tmp_path):
    from abg.research_bot import lab as LB
    b = tmp_path / "research" / "books"
    b.mkdir(parents=True)
    (b / "pead_batch13.json").write_text(json.dumps({"batch": "pead_batch13", "ledger_t_bar": 3.56, "book": {
        "from": "2005-09-27", "years": 19.7, "sharpe": 1.3, "t": 4.0, "halves_sharpe": [1.2, 1.4], "max_dd": -0.22,
        "checks": {"sharpe": True, "halves": True, "max_dd": False, "t": True}, "verdict": "fails"}}))
    t0 = LB.view(tmp_path)["tests"][0]
    assert t0["soft_drop"] is None
    (b / "drop_tier_report.json").write_text(json.dumps({"moved": [{"batch": t0["file"], "book": t0["name"], "tier_soft": "passes (soft drop)"}]}))
    assert LB.view(tmp_path)["tests"][0]["soft_drop"] == "passes (soft drop)"


def test_each_row_finds_its_series_file_as_the_old_per_row_glob_did(tmp_path):
    _data(tmp_path)
    b = tmp_path / "research" / "books"
    for n in ("a_rebal_flow_ls.csv", "rebal_flow_ls.csv", "zz_blend_flow_long_v2.csv", "rebal_flow_ls.json.bak", "pead_batch13.csv"):
        (b / n).write_text(",ret\n")
    got = {t["name"]: t["_csv"] for t in LB.tests(tmp_path)}
    old = {n: next(iter(sorted(b.glob(f"*{n}*.csv"))), None) for n in got}
    assert got == old and got["rebal_flow_ls"].name == "a_rebal_flow_ls.csv" and got["pead_batch13"].name == "pead_batch13.csv"
