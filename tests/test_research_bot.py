"""Phase 6 scaffold: tester statistics on known edges, paper fills, mixes, side-by-side numbers, trackers, routes."""
import json

import pandas as pd
import pytest

from abg.research_bot import report as RP
from abg.research_bot import tester as T
from abg.research_bot.costs import CostModel, capacity_usd, half_spread_bps
from abg.research_bot.families.orb import ORB
from abg.research_bot.families.rulebook import rulebook_signals
from abg.research_bot.mix import combine
from abg.research_bot.paper import Signal, fill, fill_all
from abg.research_bot.run import sample, synthetic_minute
from abg.research_bot.side import side_by_side
from abg.research_bot.tracker import Tracker


def _bars(rows, start="2026-01-05 09:30", freq="5min"):
    idx = pd.date_range(start, periods=len(rows), freq=freq)
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


# ------------------------------------------------------------------ the tester on known truths
@pytest.fixture(scope="module")
def edge_and_noise():
    edge = T.test(ORB, synthetic_minute(n_days=160, edge=True, seed=1), draws=30, shuffles=8)
    noise = T.test(ORB, synthetic_minute(n_days=160, edge=False, seed=2), draws=30, shuffles=8)
    return edge, noise


def test_tester_finds_a_planted_edge(edge_and_noise):
    edge, _ = edge_and_noise
    assert edge["realistic"]["mean_r"] > 0 and edge["realistic"]["t"] > 2
    rail = {g["bar"]: g["pass"] for g in edge["gate_rail"]}
    assert rail["t_stat"] and rail["beats_shuffled"] and rail["beats_random"] and rail["keeps_edge"]
    assert edge["trials"] == len(ORB.grid) and len(edge["walk_forward"]) == 4


def test_tester_rejects_noise(edge_and_noise):
    _, noise = edge_and_noise
    assert noise["passed"] < noise["of"] and noise["verdict"].startswith("not good enough yet")
    rail = {g["bar"]: g["pass"] for g in noise["gate_rail"]}
    assert not rail["t_stat"] and not rail["deflated_sharpe"]


def test_walk_forward_never_picks_on_the_fold_it_trades():
    bars = synthetic_minute(n_days=100, edge=True, seed=3)
    wf = T.walk_forward(ORB, bars, CostModel(), folds=3)
    starts = [pd.Timestamp(c["from"]) for c in wf["chosen"]]
    assert all(pd.Timestamp(s.ts) >= starts[0] for s in wf["signals"])     # fold 0 is training only


def test_deflated_sharpe_punishes_many_trials():
    r = pd.Series([0.3, -0.2, 0.5, -0.1, 0.4, 0.2, -0.3, 0.6, 0.1, -0.2] * 3)
    one = T.deflated_sharpe(r, [0.2])
    many = T.deflated_sharpe(r, [0.2, 0.5, -0.3, 0.8, -0.6, 0.1, 0.9, -0.4])
    assert one is not None and many is not None and many < one


def test_card_has_every_layer(edge_and_noise):
    c = RP.card(ORB, edge_and_noise[1], sample="synthetic")
    for k in ("1_verdict", "2_why", "3_how", "4_projections", "5_pros_cons", "6_style", "7_full"):
        assert k in c
    assert "not good enough yet" in c["1_verdict"] and c["label"].startswith("Research, not a signal")
    assert "Gate rail" in RP.text(c)


# ------------------------------------------------------------------ paper fills
def test_ideal_and_realistic_fills():
    b = _bars([(10, 10.1, 9.9, 10.0), (10.2, 10.3, 10.1, 10.25), (10.25, 10.6, 10.2, 10.5), (10.5, 10.55, 10.4, 10.45)])
    sig = Signal(b.index[0], "X", "long", 10.0, stop=9.5, target=10.5, adv_usd=5e8)
    f = fill(sig, b, CostModel(latency_bars=1))
    assert f["status"] == "closed"
    assert f["ideal"]["entry"] == 10.0 and f["ideal"]["exit"] == 10.5 and f["ideal"]["r"] == 1.0
    assert f["realistic"]["entry"] > 10.2                     # next bar's open plus costs
    assert f["realistic"]["r"] < f["ideal"]["r"]


def test_gap_through_stop_fills_at_the_open():
    b = _bars([(10, 10.1, 9.9, 10.0), (10.0, 10.1, 9.9, 10.0), (9.0, 9.2, 8.9, 9.1)], freq="1D", start="2026-01-05")
    sig = Signal(b.index[0], "X", "long", 10.0, stop=9.5, max_bars=10)
    f = fill(sig, b, CostModel(latency_bars=1))
    assert f["ideal"]["exit"] == 9.5 and f["ideal"]["exit_reason"] == "stop"
    assert f["realistic"]["exit"] < 9.0                         # gapped open, less costs


def test_day_trades_close_at_session_end():
    rows = [(10, 10.05, 9.95, 10.0)] * 4
    b = pd.concat([_bars(rows, "2026-01-05 15:40"), _bars(rows, "2026-01-06 09:30")])
    sig = Signal(b.index[0], "X", "long", 10.0, stop=9.0, session_exit=True)
    f = fill(sig, b, CostModel())
    assert f["realistic"]["exit_reason"] == "session end"
    assert pd.Timestamp(f["realistic"]["exit_ts"]).date() == pd.Timestamp("2026-01-05").date()


def test_costs_grow_for_illiquid_names():
    assert half_spread_bps(5e9) < half_spread_bps(1e6)
    m = CostModel(order_usd=10_000)
    assert m.side_bps(1e9) < m.side_bps(5e6)
    assert capacity_usd(1e8, 5) == pytest.approx(1e8 * (5 / 100) ** 2)


# ------------------------------------------------------------------ mixes, trackers, side by side
def _closed(sym, ts, exit_ts, r=1.0):
    return {"symbol": sym, "ts": ts, "side": "long", "status": "closed",
            "ideal": {"entry": 10, "exit": 11, "r": r, "ret": 0.1, "exit_ts": exit_ts},
            "realistic": {"entry": 10.01, "exit": 10.99, "r": r * 0.9, "ret": 0.098, "exit_ts": exit_ts,
                          "exit_reason": "target", "bars": 3}}


def test_mix_makes_one_combined_set():
    a = [_closed("AAA", "2026-01-05T10:00", "2026-01-05T12:00"), _closed("BBB", "2026-01-05T10:05", "2026-01-05T15:00")]
    b = [_closed("AAA", "2026-01-05T11:00", "2026-01-08T16:00"), _closed("CCC", "2026-01-05T11:00", "2026-01-09T16:00"),
         _closed("DDD", "2026-01-05T11:30", "2026-01-09T16:00")]
    mx = combine({"day": a, "swing": b}, {"day": 1.0, "swing": 0.5}, max_positions=3)
    syms = [f["symbol"] for f in mx["accepted"]]
    assert syms == ["AAA", "BBB", "CCC"]                      # AAA held by day; DDD finds the book full
    assert mx["skipped"] == {"book full": 1, "name already held": 1}
    assert mx["trades"]["r"].tolist() == pytest.approx([0.9, 0.9, 0.45])


def test_tracker_versions_and_paper_is_final(tmp_path):
    tr = Tracker(tmp_path / "t.sqlite3")
    v1 = tr.define_strategy("orb", "ORB", "day", "long", "orb", {"or_bars": 6}, "rule")
    assert tr.define_strategy("orb", "ORB", "day", "long", "orb", {"or_bars": 6}, "rule") == v1
    v2 = tr.define_strategy("orb", "ORB", "day", "long", "orb", {"or_bars": 3}, "rule")
    assert v2 == v1 + 1
    s = Signal(pd.Timestamp("2026-01-05 10:00"), "AAA", "long", 10.0, 9.5, 11.0)
    sid = tr.add_signal("strategy", "orb", v1, s)
    assert tr.add_signal("strategy", "orb", v1, s) == sid       # idempotent
    tr.record_fill(sid, _closed("AAA", "2026-01-05T10:00", "2026-01-05T12:00"))
    tr.record_fill(sid, {**_closed("AAA", "2026-01-05T10:00", "2026-01-05T12:00", r=-5), "status": "closed"})
    assert tr.signals("strategy", "orb", v1)[0]["ideal_r"] == 1.0
    assert tr.signals("strategy", "orb", v2) == []              # versions never mix
    with pytest.raises(ValueError):
        tr.add_live("strategy", "orb", v1, {"symbol": "AAA", "side": "long", "entry_ts": "x", "entry_price": -1, "size": 1})
    with pytest.raises(ValueError):
        tr.add_live("strategy", "orb", v2, {"signal_id": sid, "symbol": "AAA", "side": "long", "entry_ts": "x",
                                            "entry_price": 10, "size": 1})
    tr.close()


def test_side_by_side_numbers(tmp_path):
    tr = Tracker(tmp_path / "t.sqlite3")
    v = tr.define_strategy("orb", "ORB", "day", "long", "orb", {}, "rule")
    ids = []
    for i, sym in enumerate(("AAA", "BBB")):
        s = Signal(pd.Timestamp(f"2026-01-0{5 + i} 10:00"), sym, "long", 10.0, 9.5, 11.0)
        ids.append(tr.add_signal("strategy", "orb", v, s))
        tr.record_fill(ids[-1], _closed(sym, s.ts.isoformat(), f"2026-01-0{5 + i}T12:00"))
    tr.add_live("strategy", "orb", v, {"signal_id": ids[0], "symbol": "AAA", "side": "long", "entry_ts": "2026-01-05T10:01",
                                       "entry_price": 10.05, "size": 100, "exit_price": 10.9, "exit_ts": "2026-01-05T12:01"})
    tr.add_live("strategy", "orb", v, {"symbol": "ZZZ", "side": "long", "entry_ts": "2026-01-05T10:00",
                                       "entry_price": 5, "size": 10})
    sb = side_by_side(tr.signals("strategy", "orb", v), tr.live("strategy", "orb", v))
    assert (sb["sent"], sb["taken"], sb["missed"], sb["own_ideas"]) == (2, 1, 1, 1)
    assert sb["avg_entry_gap"]["usd"] == pytest.approx(0.05) and sb["avg_entry_gap"]["r"] == pytest.approx(0.1)
    assert sb["avg_exit_gap"]["usd"] == pytest.approx(0.1) and sb["avg_exit_gap"]["r"] == pytest.approx(0.2)
    assert sb["total_r"]["ideal"] == pytest.approx(2.0) and sb["total_r"]["live"] == pytest.approx(1.7)
    tr.close()


def test_rulebook_signals_from_pitches():
    rows = [{"id": "p1", "symbol": "AAA", "book": "xs_momentum", "as_of": "2026-01-05",
             "data": json.dumps({"price": 50.0, "plan": {"stop": 45.0, "t1": 55.0, "max_hold": 20}})},
            {"id": "p2", "symbol": "BBB", "book": "xs_momentum", "as_of": "2026-01-05", "data": json.dumps({"price": 20.0})},
            {"id": "p3", "symbol": "CCC", "book": "dual_momentum", "as_of": "2026-01-05", "data": json.dumps({"price": 9})}]
    s = rulebook_signals(rows, "xs_momentum")
    assert [x.symbol for x in s] == ["AAA", "BBB"]
    assert s[0].stop == 45.0 and s[0].target == 55.0 and s[0].max_bars == 20
    assert s[1].stop is None and s[1].max_bars == 21


# ------------------------------------------------------------------ end to end and routes
def test_sample_run_and_routes(tmp_path, monkeypatch):
    out = sample(tmp_path, draws=10, shuffles=4)
    assert out["orb"]["stored"] > 0 and out["orb"]["sample"] is True
    assert out["xs_momentum"]["available"] is False             # no pitch table here: says so
    assert out["mix"]["accepted"] == out["orb"]["stored"] or out["mix"]["accepted"] > 0
    for k, v in (("ABG_ALLOW_SYNTHETIC", "true"), ("ABG_PROVIDER_ORDER", "synthetic"), ("ABG_CACHE_DIR", str(tmp_path / "c")),
                 ("ABG_AI_ENABLED", "false"), ("ABG_DATA_DIR", str(tmp_path)), ("ABG_MONITOR_ON_SERVE", "false")):
        monkeypatch.setenv(k, v)
    from fastapi.testclient import TestClient
    from abg.api.server import app
    with TestClient(app) as cl:
        app.state.research_tracker = Tracker.for_data_dir(tmp_path)
        try:
            items = cl.get("/api/research-bot/strategies").json()["items"]
            assert {i["id"] for i in items} >= {"orb_sample", "xs_momentum", "orb_plus_mom_sample"}
            orb = next(i for i in items if i["id"] == "orb_sample")
            t = cl.get(f"/api/research-bot/tracker/strategy/orb_sample/{orb['version']}").json()
            assert t["signals_total"] == orb["signals"] and t["side_by_side"]["sent"] == orb["signals"]
            sid = t["signals"][0]["id"]
            r = cl.post(f"/api/research-bot/live/strategy/orb_sample/{orb['version']}",
                        json={"signal_id": sid, "symbol": t["signals"][0]["symbol"], "side": "long",
                              "entry_ts": "2025-06-02T10:00", "entry_price": 50, "size": 10})
            assert r.status_code == 200
            assert cl.get(f"/api/research-bot/tracker/strategy/orb_sample/{orb['version']}").json()["side_by_side"]["taken"] == 1
            assert cl.post(f"/api/research-bot/live/strategy/orb_sample/{orb['version']}", json={"symbol": "A"}).status_code == 400
            assert cl.get("/api/research-bot/report/orb_sample").json()["1_verdict"]
            dk = cl.get("/api/research-bot/desks").json()                       # the Day desk and Swing desk views
            assert dk["day"]["armed"] is False and dk["day"]["kill_switch"] == "not armed" and len(dk["swing"]["books"]) == 4
            assert any(x["id"] == "orb_sample" for x in dk["day"]["strategies"])
            assert cl.get("/api/research-bot/tracker/strategy/nope/1").status_code == 404
        finally:
            app.state.research_tracker = None


def test_minute_store_and_backtest(tmp_path):
    from abg.research_bot.intraday import MinuteStore, _session_rows
    from abg.research_bot.run import backtest
    rows = _session_rows([{"t": "2026-01-05T14:30:00Z", "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 100},   # 09:30 ET
                          {"t": "2026-01-05T13:00:00Z", "o": 1, "h": 1, "l": 1, "c": 1, "v": 1},         # pre-market
                          {"t": "2026-01-05T21:00:00Z", "o": 1, "h": 1, "l": 1, "c": 1, "v": 1}])        # after hours
    assert [r[0] for r in rows] == ["2026-01-05T09:30"]
    ms = MinuteStore.for_data_dir(tmp_path)
    assert backtest(tmp_path, ms)["available"] is False             # nothing stored yet: says so
    for sym, b in synthetic_minute(n_days=60, syms=2, seed=5).items():
        ms.upsert(sym, [(t.isoformat(timespec="minutes"), *v) for t, v in zip(b.index, b.to_numpy().tolist())])
    out = backtest(tmp_path, ms, since="2020-01-01", symbols=["SYN1", "SYN2"], draws=5, shuffles=2)
    assert out["names"] == 2 and out["stored"] > 0 and out["of"] == 8
    tr = Tracker.for_data_dir(tmp_path)
    assert len(tr.signals("strategy", "orb", out["version"])) == out["stored"]
    tr.close()
    ms.close()


def test_monte_carlo_goal_odds():
    days = pd.bdate_range("2024-01-02", periods=300)
    good = pd.DataFrame({"ts": days, "r": [1.5 if i % 3 else -1.0 for i in range(300)]})
    bad = pd.DataFrame({"ts": days, "r": [-0.5 if i % 2 else 0.4 for i in range(300)]})
    g, b = T.monte_carlo(good, n_sims=500), T.monte_carlo(bad, n_sims=500)
    assert g["available"] and g["base"]["p_positive_year"] > 0.95 and b["base"]["p_positive_year"] < 0.2
    assert g["stress"]["mean_r"] <= g["base"]["mean_r"] <= g["upside"]["mean_r"]
    assert g["base"]["worst_dd_r"]["p10"] <= g["base"]["worst_dd_r"]["p50"] <= 0
    assert g["base"]["longest_losing_streak"]["p90"] >= 1
    assert T.monte_carlo(good.head(5))["available"] is False


def test_montecarlo_command_writes_into_the_report(tmp_path):
    from abg.research_bot.run import montecarlo
    sample(tmp_path, draws=5, shuffles=2)
    out = montecarlo(tmp_path, "orb_sample")
    assert out["trades"] > 20 and out["base"]["p_positive_year"] is not None
    card = json.loads((tmp_path / "research_bot" / "reports" / "orb_sample.json").read_text())
    assert card["4b_monte_carlo"]["available"]
    assert montecarlo(tmp_path, "nope")["available"] is False
