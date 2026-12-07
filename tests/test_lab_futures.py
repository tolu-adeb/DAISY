"""Futures results are listed apart from stock books, and each test carries its family's explanation. Made-up data only."""
import json

from abg.research_bot import lab as LB

SC = {"recent_wf_sharpe": 1.3, "spy_recent_sharpe": 0.61, "full_wf_sharpe": 1.2, "alpha_t": 2.0, "recent_cagr": 0.12, "full_max_dd": -0.1,
      "from": "2017-01-03", "checks": {"recent_t": True}, "tier_v32": "kept", "dsr": 0.9}


def _books(tmp_path):
    b = tmp_path / "research" / "books"
    b.mkdir(parents=True)
    (b / "zzstock.json").write_text(json.dumps({"batch": "zzstock", "trials_after": 9, "ledger_t_bar": 3.0, "results": {"zz_a": SC, "zz_b": SC}}))
    (b / "zzfut.json").write_text(json.dumps({"batch": "zzfut", "asset": "futures", "trials_after": 10, "ledger_t_bar": 3.0, "results": {
        "zz_nq": {**SC, "futures": {"instrument": "NQ", "points_per_trade": 4.5, "usd_per_contract_per_trade": 72.0, "cost_per_contract_usd": 4.5,
                                    "trades": 800, "sessions": 2000, "benchmark": "NQ buy and hold", "not_a_key": "x", "hold_style": "intraday", "avg_hold_min": 4.2}},
        "zz_es": {**SC, "futures": {"instrument": "ES", "hold_style": "overnight"}}, "zz_ym": SC}}))
    (b / "zzfut2.json").write_text(json.dumps({"batch": "zzfut2", "asset": "futures", "trials_after": 11, "ledger_t_bar": 3.0, "results": {"zz_fade": SC},
                                               "trade_stats": {"zz_fade": {"trades": 900, "avg_hold_min": 3.0, "win_rate": 0.4}}}))
    return tmp_path


def test_futures_are_tagged_and_kept_out_of_the_stock_counts(tmp_path, monkeypatch):
    monkeypatch.setattr(LB, "EXPLAINED", tmp_path / "none.json")
    v = LB.view(_books(tmp_path))
    by = {t["name"]: t for t in v["tests"]}
    assert by["zz_nq"]["asset"] == "futures" and by["zz_a"]["asset"] == "stocks" and by["zz_a"]["futures"] is None
    assert by["zz_nq"]["futures"]["instrument"] == "NQ" and "not_a_key" not in by["zz_nq"]["futures"]
    stock_ids = {i for g in v["groups"].values() for i in g}
    assert by["zz_nq"]["id"] not in stock_ids and by["zz_a"]["id"] in stock_ids and by["zz_nq"]["id"] not in v["pf_regrade"]["order"]
    f = v["futures"]
    assert set(f["tests"]) == {by[k]["id"] for k in ("zz_nq", "zz_es", "zz_ym", "zz_fade")} and f["with_units"] == 3 and f["line"].startswith("4 futures results listed") and len(f["units"]) == 4
    assert by["zz_nq"]["hold"] == {"style": "scalp", "avg_hold_min": 4.2, "basis": "measured average hold"}        # 5 minutes or less is a scalp, whatever it was called
    assert by["zz_es"]["hold"]["style"] == "overnight" and by["zz_ym"]["hold"] is None and by["zz_a"]["hold"] is None
    assert by["zz_fade"]["hold"]["style"] == "scalp" and by["zz_fade"]["futures"]["trades"] == 900          # read from the file's trade_stats block
    assert f["groups"]["hidden"] == [] and set(f["groups"]) == set(v["groups"])                  # the Futures tab lays out the same groups as the stock page
    assert f["plain"]["line"].startswith("4 futures results listed. 0 passed") and f["summary"]["tests"] == 4 and f["plain"]["best"]["name"]      # its own At a glance
    assert f["styles"] == {"scalp": 2, "intraday": 0, "overnight": 1, "swing": 0, "not labelled": 1} and f["scalp_minutes"] == 5.0
    assert v["summary"]["tests"] == 2 and "2 results listed" in v["plain"]["line"]                # the stock line counts stocks only
    assert LB.view(tmp_path, detail=by["zz_nq"]["id"])["detail"]["id"] == by["zz_nq"]["id"]        # a futures test still opens on its own page
    assert LB._futures_idea({"title": "NQ signal calls"}) and LB._futures_idea({"idea": "an MES futures rule"}) and not LB._futures_idea({"idea": "buy TLT at month end"})


def test_each_test_carries_its_familys_explanation(tmp_path, monkeypatch):
    ex = tmp_path / "ex.json"
    ex.write_text(json.dumps({"families": [
        {"key": "zzfam", "title": "A made-up family", "matches": ["zzstock"], "what": "It buys a made-up thing.", "summary": ["It failed for a made-up reason."], "worked": False, "rules": ["rule one", "rule two"],
         "variants": {"zz_b": "The version with a made-up twist."}, "hold_style": {"zz_a": "swing"}, "by": "tester", "updated": "2026-12-07", "untested": True},
        {"no_key": True}, "junk"]}))
    monkeypatch.setattr(LB, "EXPLAINED", ex)
    by = {t["name"]: t for t in LB.view(_books(tmp_path))["tests"]}
    a, b = by["zz_a"]["explained"], by["zz_b"]["explained"]
    assert a["title"] == "A made-up family" and a["what"].startswith("It buys") and a["rules"] == ["rule one", "rule two"] and a["why"] is None
    assert a["summary"] == ["It failed for a made-up reason."] and a["worked"] is False and a["hold_style"] == "swing" and b["hold_style"] is None
    assert LB.hold_style({"futures": None, "explained": {"hold_style": "swing"}})["style"] == "swing"            # the write-up's label when nothing is measured
    assert a["variant"] is None and b["variant"].startswith("The version") and a["untested"] is True and by["zz_nq"]["explained"] is None
    monkeypatch.setattr(LB, "EXPLAINED", LB.Path(LB.__file__).resolve().parents[2] / "docs" / "lab_explained.json")
    fams = LB.explained()["families"]                                                          # the committed file is well formed
    assert fams and all(f.get("title") and f.get("matches") and f.get("what") and f.get("result") and f.get("summary") and isinstance(f.get("worked"), bool) for f in fams)
