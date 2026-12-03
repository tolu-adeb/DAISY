"""Test pitch and the signals log: the replay, the factors, the signal rules, the paper tracker link and the routes.
No network, no keys, no Discord."""
from __future__ import annotations

import asyncio
import warnings

import numpy as np
import pandas as pd
import pytest

from abg.stocks import sandbox as SB
from abg.stocks import signals as SG


def _bars(n=1500, drift=0.0, seed=1):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(drift, 0.015, n)))
    idx = pd.bdate_range("2020-01-02", periods=n)
    return pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e6}, index=idx)


# --------------------------------------------------------------------------- the replay
def test_replay_counts_target_stop_and_time_and_a_planted_drift_shows():
    up = SB.level_replay(_bars(drift=0.004), "buy", 100, 95, 110, 20)
    flat = SB.level_replay(_bars(drift=0.0), "buy", 100, 95, 110, 20)
    for r in (up, flat):
        assert r["available"] and r["levels"]
        assert r["target_first"] + r["stop_first"] + r["neither"] == pytest.approx(1.0, abs=1e-3)
        assert "not a back-test" in r["label"]
    assert up["target_first"] > flat["target_first"] and up["avg_r"] > flat["avg_r"]
    down = SB.level_replay(_bars(drift=-0.004), "sell", 100, 105, 90, 20)
    assert down["side"] == "short" and down["target_first"] > down["stop_first"]


def test_replay_without_levels_or_with_wrong_side_levels_says_so():
    r = SB.level_replay(_bars(), "buy", 100, None, None, 20)
    assert r["available"] and not r["levels"] and "Add a stop and a target" in r["text"]
    w = SB.level_replay(_bars(), "buy", 100, 105, 110, 20)                    # stop above a buy's entry
    assert not w["levels"] and "not on the two sides" in w["why_no_levels"]
    assert SB.level_replay(_bars(n=50), "buy", 100, 95, 110, 20)["why"].startswith("not in data")


def test_a_bar_touching_both_counts_as_the_stop():
    idx = pd.bdate_range("2024-01-02", periods=200)
    c = np.full(200, 100.0)
    df = pd.DataFrame({"open": c, "high": c * 1.2, "low": c * 0.8, "close": c}, index=idx)
    r = SB.level_replay(df, "buy", 100, 95, 110, 10)
    assert r["stop_first"] == 1.0 and r["target_first"] == 0.0


def test_factors_lean_by_direction_and_label_the_ml_reading():
    row = {"sent": "negative"}
    tech = {"trend": {"dist_200": 0.12}, "momentum": {"mom_12_1": 0.3, "pct": 0.85}, "rsi": {"rsi14": 75}}
    ml = {"scored": True, "pct": 0.9, "as_of": "2026-12-02"}
    gates = [{"book": "trend_pullback", "passes": False, "checks": [{"check": "a", "pass": True}, {"check": "b", "pass": False}]}]
    f = SB.factors("AAA", "buy", row, tech, ml, gates, [], {"stress": {"on": True, "k": 2.4}})
    pro, con = " ".join(x["text"] for x in f["for"]), " ".join(x["text"] for x in f["against"])
    assert "200-day" in pro and "momentum" in pro and "research, not a signal" in pro
    assert "stretched" in con and "No tested rule backs it" in con and "2.40x" in con and "negative" in con
    s = SB.factors("AAA", "sell", row, tech, ml, gates, [], None)
    assert "200-day" in " ".join(x["text"] for x in s["against"])
    none = SB.factors("AAA", "buy", None, {}, None, [], [], None)
    assert "not in data" in none["notes"][0]["text"]


def test_test_query_needs_no_name_or_thesis_but_still_validates():
    v = SB.clean_query({"symbol": "aapl", "direction": "buy"})
    assert v["symbol"] == "AAPL" and v["analyst"] == "test"
    with pytest.raises(ValueError, match="ticker"):
        SB.clean_query({"symbol": "bad sym"})


# --------------------------------------------------------------------------- the signal rules
def _tag(**k):
    return {"id": 1, "symbol": "AAA", "list": "watchlist", "state": "waiting", "trigger_kind": "above", **k}


def test_tag_rules_buy_then_sell_and_cut_before_entry():
    s, ch = SG.check_tag(_tag(trigger=50, stop=45, target=60, horizon_days=10), 51.0, 40.0, "2026-12-03")
    assert s[0]["action"] == "buy" and ch["state"] == "entered" and "Buy AAA at the next open" in s[0]["text"]
    held = _tag(state="entered", stop=45, target=60, horizon_days=10, entered_day="2026-12-03")
    assert SG.check_tag(held, 44.0, None, "2026-12-04")[0][0]["data"]["why"] == "stop"
    assert SG.check_tag(held, 61.0, None, "2026-12-04")[0][0]["data"]["why"] == "target"
    assert SG.check_tag(held, 50.0, None, "2026-12-18")[0][0]["data"]["why"] == "time"
    rv, ch = SG.check_tag(held, 50.0, 55.0, "2026-12-05")
    assert rv[0]["action"] == "review" and ch == {"reviewed": 1}
    assert SG.check_tag({**held, "reviewed": 1}, 50.0, 55.0, "2026-12-05") == ([], {})
    cut, ch = SG.check_tag(_tag(list="plan", trigger=50, stop=45), 44.0, None, "2026-12-03")
    assert cut[0]["action"] == "cut_plan" and ch["state"] == "cut"
    exp, _ = SG.check_tag(_tag(trigger=50, expires="2026-12-01"), 49.0, None, "2026-12-03")
    assert exp[0]["action"] == "cut_watchlist" and "end date" in exp[0]["text"]
    port, _ = SG.check_tag(_tag(list="portfolio", stop=45), 44.0, None, "2026-12-03")
    assert port[0]["action"] == "sell" and "Cut it from the portfolio" in port[0]["text"]
    assert SG.check_tag(_tag(), 51.0, None, "2026-12-03") == ([], {})        # no trigger: watch only


def test_tag_input_is_validated():
    with pytest.raises(ValueError, match="list"):
        SG.clean_tag({"symbol": "AAA", "list": "elsewhere"})
    with pytest.raises(ValueError, match="stop must be under the target"):
        SG.clean_tag({"symbol": "AAA", "stop": 60, "target": 50})
    ok = SG.clean_tag({"symbol": " aaa ", "trigger": "$50", "expires": "2026-12-31"})
    assert ok["symbol"] == "AAA" and ok["trigger"] == 50.0 and ok["list"] == "watchlist"


def test_rule_calls_and_watchlist_cuts_become_log_lines():
    cands = [{"id": "p1", "symbol": "AAA", "book": "trend_pullback", "price": 10.0, "max_hold": 15,
              "rec": {"rating": "BUY"}, "plan": {"targets": {"stop": 9.0, "t1": 12.0}}},
             {"id": "p2", "symbol": "BBB", "book": "xs_momentum", "price": 20.0, "rec": {"rating": "SELL"}, "reason": "rank_exit"},
             {"id": "p3", "symbol": "CCC", "book": "analyst", "rec": {"rating": "BUY"}}]
    out = SG.rule_signals(cands, {"AAA"}, "2026-12-03")
    assert [s["action"] for s in out] == ["buy", "sell"] and out[0]["source"] == "watchlist"
    assert out[0]["data"]["horizon"] == 15 and "rank exit" in out[1]["text"]
    rows = [{"symbol": "DDD", "status": "dropped", "updated": "2026-12-02", "card": {}},
            {"symbol": "EEE", "status": "watching", "updated": "2026-12-02", "card": {}},
            {"symbol": "FFF", "status": "exited", "updated": "2026-10-01", "card": {}}]
    cuts = SG.watch_cuts(rows, ("watching", "triggered", "in_play"), "2026-11-28")
    assert [c["symbol"] for c in cuts] == ["DDD"] and cuts[0]["day"] == "2026-12-02"


def test_store_logs_each_signal_once(tmp_path):
    st = SG.SignalStore(tmp_path / "s.sqlite3")
    tid = st.add_tag({"symbol": "AAA", "trigger": 50})
    st.edit_tag(tid, {"note": "breakout watch"})
    assert st.tags()[0]["note"] == "breakout watch"
    s = SG._sig("2026-12-03", "AAA", "buy", "tag", tid, 51.0, "Buy AAA")
    assert st.log(s) and st.log(dict(s)) is None
    assert st.recent()[0]["action_words"] == "Buy"
    st.delete_tag(tid)
    assert st.tags() == []
    st.close()


# --------------------------------------------------------------------------- on a desk, and the routes
@pytest.fixture(scope="module")
def desk(tmp_path_factory):
    from tests.test_stocks import _desk
    d = _desk(tmp_path_factory.mktemp("sandbox"))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        asyncio.run(d.daily(post=False))
        asyncio.run(d.morning(post=False))
    yield d
    d.store.close()


def test_test_pitch_on_a_desk_name_writes_nothing(desk):
    sym = next(iter(desk.screen_rows()))
    before = desk.db.q("SELECT COUNT(*) n FROM pitch")[0]["n"]
    t = asyncio.run(desk.test_pitch({"symbol": sym, "direction": "buy", "horizon_days": 20}))
    px = t["price"]
    t2 = asyncio.run(desk.test_pitch({"symbol": sym, "direction": "buy", "horizon_days": 20, "stop": px * 0.95, "t1": px * 1.1}))
    assert desk.db.q("SELECT COUNT(*) n FROM pitch")[0]["n"] == before
    for x in (t, t2):
        assert x["label"].startswith("Test pitch, not filed") and x["verdict"].endswith("pitch book.")
        assert {"for", "against", "notes"} <= set(x["factors"]) and isinstance(x["fit"], list)
        assert "options_play" in x and "scenarios" in x and x["gates"]
    assert t2["replay"]["levels"] and t2["of"] >= 3
    with pytest.raises(ValueError):
        asyncio.run(desk.test_pitch({"symbol": "bad sym"}))


def test_signals_check_logs_rule_buys_and_feeds_the_paper_tracker(desk):
    sym = next(iter(desk.screen_rows()))
    close = desk.screen_rows()[sym]["close"]
    desk.signal_store().add_tag({"symbol": sym, "trigger": close * 0.5, "stop": close * 0.4, "target": close * 2})
    out = asyncio.run(desk.check_signals(post=False))
    acts = {(s["source"], s["action"]) for s in out["new"]}
    assert ("tag", "buy") in acts and out["posted"] == "dashboard"
    assert out["paper"].get("strategy") == SG.PAPER_ID
    again = asyncio.run(desk.check_signals(post=False))
    assert not any(s["source"] == "tag" for s in again["new"])               # logged once; the tag is now entered
    v = desk.signals_view()
    assert v["log"] and v["tags"][0]["state"] == "entered" and v["discord"] is False
    logged = next(r for r in v["log"] if r["source"] == "tag")
    assert logged["paper_id"]


def test_routes(desk, monkeypatch, tmp_path):
    for k, val in (("ABG_ALLOW_SYNTHETIC", "true"), ("ABG_PROVIDER_ORDER", "synthetic"), ("ABG_CACHE_DIR", str(tmp_path / "c")),
                   ("ABG_AI_ENABLED", "false"), ("ABG_DATA_DIR", str(tmp_path / "api")), ("ABG_MONITOR_ON_SERVE", "false")):
        monkeypatch.setenv(k, val)
    from fastapi.testclient import TestClient
    from abg.api.server import app
    sym = next(iter(desk.screen_rows()))
    with TestClient(app) as cl:
        app.state.stock_desk = desk
        try:
            r = cl.get(f"/api/stocks/pitch-test?symbol={sym}&direction=buy&horizon_days=10")
            assert r.status_code == 200 and r.json()["input"]["symbol"] == sym
            assert cl.get("/api/stocks/pitch-test?symbol=bad%20sym").status_code == 400
            saved = cl.post("/api/stocks/pitch-tests", json={"symbol": sym, "thesis": "a test idea", "verdict": "x"}).json()
            assert cl.get("/api/stocks/pitch-tests").json()["rows"][0]["id"] == saved["id"]
            assert cl.delete(f"/api/stocks/pitch-tests/{saved['id']}").json()["ok"]
            tid = cl.post("/api/stocks/signals/tags", json={"symbol": sym, "list": "plan"}).json()["id"]
            assert cl.post(f"/api/stocks/signals/tags/{tid}", json={"state": "cut"}).json()["ok"]
            assert cl.post("/api/stocks/signals/tags", json={"symbol": sym, "list": "nowhere"}).status_code == 400
            assert cl.post("/api/stocks/signals/check", json={}).status_code == 200
            assert "log" in cl.get("/api/stocks/signals").json()
            assert cl.delete(f"/api/stocks/signals/tags/{tid}").json()["ok"]
            # portfolio mode (on by default): a logged holding tags itself, and leaves the list when it is closed
            assert cl.get("/api/stocks/signals").json()["auto_portfolio"] is True
            add = cl.post("/api/stocks/portfolio", json={"symbol": sym, "shares": 3, "cost": 10.0}).json()
            assert add["signals"] == {"on": True, "added": 1, "removed": 0}
            mine = [t for t in cl.get("/api/stocks/signals").json()["tags"] if t["holding_id"] == add["row"]["id"]]
            assert len(mine) == 1 and mine[0]["list"] == "portfolio" and mine[0]["symbol"] == sym
            assert cl.post("/api/stocks/signals/check", json={}).status_code == 200                 # a second look adds nothing
            assert len([t for t in cl.get("/api/stocks/signals").json()["tags"] if t["holding_id"] == add["row"]["id"]]) == 1
            auto = lambda: [t for t in cl.get("/api/stocks/signals").json()["tags"] if t["by"] == "portfolio (auto)"]  # noqa: E731
            assert cl.post("/api/stocks/signals/settings", json={"auto_portfolio": False}).json() == {"on": False, "added": 0, "removed": 1}
            assert auto() == []
            assert cl.post("/api/stocks/signals/settings", json={"auto_portfolio": True}).json()["added"] == 1
            assert cl.post(f"/api/stocks/portfolio/{add['row']['id']}", json={"action": "close", "exit_price": 11.0}).status_code == 200
            assert auto() == []
            assert cl.post("/api/stocks/signals/settings", json={}).status_code == 400
            assert cl.post(f"/api/stocks/portfolio/{add['row']['id']}", json={"action": "delete"}).json()["deleted"]
            # the live look: off until switched on; one look logs a line and changes no tag
            v = cl.get("/api/stocks/signals").json()
            assert v["live_check"] is False and v["live_state"] is None and v["live_record"]["looks"] == 0
            assert cl.post("/api/stocks/signals/settings", json={"live_check": True}).json() == {"live_check": True}
            tid = cl.post("/api/stocks/signals/tags", json={"symbol": sym, "list": "portfolio", "stop": 1e9}).json()["id"]

            async def fake(syms, today):
                return {x: {"price": 5.0, "day_low": 4.0, "day_high": 6.0, "source": "test"} for x in syms}, "test", None
            monkeypatch.setattr(desk, "_signal_quotes", fake)
            look = cl.post("/api/stocks/signals/check-live").json()
            mine = [x for x in look["list"] if x["source_id"] == str(tid)]         # the shared desk may hold other tags
            assert [x["action"] for x in mine] == ["live_stop"] and look["posted"] == "dashboard"
            assert cl.post("/api/stocks/signals/check-live").json()["new"] == 0                      # once a day per tag and level
            v = cl.get("/api/stocks/signals").json()
            assert v["live_check"] is True and v["live_state"]["quotes"] >= 1 and v["live_record"]["looks"] >= 1
            assert [t["state"] for t in v["tags"] if t["id"] == tid] == ["waiting"]                  # the close decides
            assert cl.delete(f"/api/stocks/signals/tags/{tid}").json()["ok"]
            assert cl.post("/api/stocks/signals/settings", json={"live_check": False}).json() == {"live_check": False}
            # the ML page: empty until the shadow model has run here, never an error
            ml = cl.get("/api/stocks/ml").json()
            assert ml["latest"] is None and ml["backtest"] is None and ml["empty"].startswith("not in data") and len(ml["inputs"]) == 15
        finally:
            app.state.stock_desk = None
