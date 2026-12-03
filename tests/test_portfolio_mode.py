"""Portfolio mode: open holdings tag themselves in the signals list. Made-up tickers only."""
from abg.stocks import signals as SG


def _h(i, sym, status="open", opened="2026-11-02"):
    return {"id": i, "symbol": sym, "status": status, "opened": opened}


def test_open_holdings_get_one_tag_each_and_closed_ones_lose_theirs():
    hold = [_h(1, "AAA"), _h(2, "BBB"), _h(3, "CCC", status="closed")]
    tags = [{"id": 10, "symbol": "BBB", "by": SG.AUTO, "holding_id": 2, "state": "waiting"},
            {"id": 11, "symbol": "CCC", "by": SG.AUTO, "holding_id": 3, "state": "waiting"},
            {"id": 12, "symbol": "CCC", "by": "Ada", "holding_id": None, "state": "waiting"}]     # a hand-made tag is never touched
    add, drop = SG.portfolio_sync(hold, tags, {1: {"pitch": "p1", "stop": 90.0, "target": 120.0}})
    assert [a["symbol"] for a in add] == ["AAA"] and drop == [11]
    a = add[0]
    assert a["list"] == "portfolio" and a["by"] == SG.AUTO and a["stop"] == 90.0 and a["target"] == 120.0 and a["holding_id"] == 1
    assert "levels from pitch p1" in a["note"]


def test_a_holding_that_already_gave_its_sell_is_not_tagged_again():
    tags = [{"id": 10, "symbol": "AAA", "by": SG.AUTO, "holding_id": 1, "state": "closed"}]
    assert SG.portfolio_sync([_h(1, "AAA")], tags) == ([], [])
    add, _ = SG.portfolio_sync([_h(2, "AAA")], tags)                       # bought again later: a new holding, a new tag
    assert len(add) == 1 and "200-day average" in add[0]["note"]


def test_bad_levels_do_not_block_the_tag():
    add, _ = SG.portfolio_sync([_h(1, "AAA")], [], {1: {"pitch": "p", "stop": 100.0, "target": 90.0}})
    assert add[0]["stop"] == 100.0 and add[0]["target"] is None


def test_store_keeps_the_holding_link_and_an_auto_tag_acts_as_held(tmp_path):
    st = SG.SignalStore(tmp_path / "signals.sqlite3")
    add, _ = SG.portfolio_sync([_h(7, "AAA")], st.tags(), {7: {"pitch": "p", "stop": 90.0, "target": None}})
    hid = add[0].pop("holding_id")
    tid = st.add_tag(add[0], holding_id=hid)
    t = st.tags()[0]
    assert t["id"] == tid and t["holding_id"] == 7 and t["list"] == "portfolio" and t["state"] == "waiting"
    sigs, change = SG.check_tag(t, 89.0, None, "2026-12-03")               # held, so the stop gives a Sell, not a Cut
    assert sigs[0]["action"] == "sell" and change == {"state": "closed"}
    st.close()
    st2 = SG.SignalStore(tmp_path / "signals.sqlite3")                     # reopening an existing file keeps the column
    assert st2.tags()[0]["holding_id"] == 7
    st2.close()
