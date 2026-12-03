"""Phase 4: SELL/TRIM pitches are scored as exits, not as buys, and empty columns say why."""
import pandas as pd

from abg.stocks import pitchbook as PB


def _row(rating, ret, spy, book="xs_momentum", sector=None, stop=None, status="active"):
    t = {"ret": ret, "spy": spy, "excess_spy": round(ret - spy, 5), "sector": None, "excess_sector": None, "r": None}
    return {"id": f"{rating}-{ret}", "symbol": "AAA", "book": book, "rating": rating, "status": status,
            "sector": sector, "plan": {"stop": stop} if stop else None, "track": t}


def test_is_exit_reads_the_rating():
    assert PB.is_exit({"rating": "SELL"}) and PB.is_exit({"rating": "trim"})
    assert not PB.is_exit({"rating": "BUY"}) and not PB.is_exit({"rating": None}) and not PB.is_exit({})


def test_exit_record_counts_a_lagging_name_as_a_right_call():
    rows = [_row("SELL", -0.05, 0.01), _row("SELL", 0.04, 0.01), _row("TRIM", 0.00, 0.02, book="dual_momentum")]
    e = PB.exit_record(rows)
    assert e["n"] == 3 and e["marked"] == 3
    assert e["right_rate"] == round(2 / 3, 4)                     # -6% and -2% vs SPY: right; +3%: wrong
    assert e["by_rating"] == {"SELL": 2, "TRIM": 1}
    assert e["by_book"] == {"dual_momentum": 1, "xs_momentum": 2}
    assert e["avg_excess_spy_after"] == round((-0.06 + 0.03 - 0.02) / 3, 5)


def test_exit_record_empty():
    e = PB.exit_record([])
    assert e["n"] == 0 and e["right_rate"] is None and e["avg_ret_after"] is None


def test_buy_record_leaves_exits_out():
    rows = [_row("BUY", 0.10, 0.02), _row("SELL", -0.10, 0.02)]
    buys = PB.track_record([r for r in rows if not PB.is_exit(r)])
    assert buys["all"]["n"] == 1 and buys["all"]["avg_ret"] == 0.1
    both = PB.track_record(rows)
    assert both["all"]["avg_ret"] == 0.0                         # the old record nets the SELL as a loss


def test_gaps_say_why_columns_are_empty():
    rows = [_row("BUY", 0.01, 0.0), _row("BUY", 0.02, 0.0, sector="Technology")]
    g = PB.gaps(rows)
    assert g["avg_excess_sector"].startswith("not in data: 1 of 2 pitches have no sector")
    assert g["avg_r"].startswith("not in data: 0 of 2 pitches carry a stop")
    rows[0]["track"]["r"] = 0.5
    rows[0]["track"]["excess_sector"] = 0.01
    assert PB.gaps(rows) == {}
    assert PB.gaps([]) == {}


def test_closed_pitch_gets_its_sector_comparison_once_the_map_knows_it(tmp_path):
    from tests.test_stocks import _desk
    import asyncio
    import warnings
    d = _desk(tmp_path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        asyncio.run(d.daily(post=False))
    rows = d.pitches()
    if not rows:
        d.store.close()
        return
    spy = d.store.frame("SPY")
    r = rows[0]
    r.update({"status": "closed", "sector": None, "as_of": str(spy.index[-11].date()), "entry_date": str(spy.index[-10].date()),
              "closed_at": str(spy.index[-5].date()),
              "track": {"ret": 0.02, "spy": 0.0, "sector": None, "excess_sector": None, "excess_spy": 0.02}})
    d.book.save(r)
    xlk = spy.copy()                                              # a sector ETF with bars
    d.store.upsert("XLK", xlk)
    d.store.set_sectors({r["symbol"]: "Technology"})
    sc = d.scorecard()
    got = next(x for x in sc["pitches"] if x["id"] == r["id"])
    assert got["track"]["sector_etf"] == "XLK" and got["track"]["excess_sector"] is not None
    assert sc["headline"] == "buys" and "exits" in sc and "gaps" in sc and "all" in sc and "track" in sc
    d.store.close()


# ---------------------------------------------------------------- watchlist (Phase 4)
def test_watchlist_annotate_refreshes_price_and_flags():
    from abg.stocks import watchlist as WL
    rows = [{"symbol": "ABSI", "status": "watching",
             "card": {"price": 8.16, "chg_1d": 0.01, "strategy": {"book": "trend_pullback", "steps": 1},
                      "timeline": {"leaves": "2026-11-20"}}},
            {"symbol": "ZZZ", "status": "watching", "card": {"price": 5.0, "strategy": {"book": "dual_momentum"},
                                                              "timeline": {"leaves": "2026-12-20"}}}]
    scr = {"ABSI": {"close": 10.01, "chg_1d": 0.02, "day": "2026-12-01"}}
    cfg = {"books": {"trend_pullback": {"enabled": True, "regimes": {"crisis": 0.0}},
                     "dual_momentum": {"enabled": True, "regimes": {"crisis": 1.0}}}}
    WL.annotate(rows, scr, WL.regime_mults(cfg, "crisis"), "2026-12-03", "crisis")
    a, z = rows[0]["card"], rows[1]["card"]
    assert a["price"] == 10.01 and a["price_built"] == 8.16 and a["price_day"] == "2026-12-01"
    assert a["past_leave"] and a["book_standing_down"] and "stands down in the crisis regime" in a["standing_down_note"]
    assert z["price"] == 5.0 and not z["past_leave"] and z["book_standing_down"] is False
    assert WL.regime_mults(cfg, None) == {}


def test_watchlist_drops_a_name_past_its_leave_date_even_if_scanned_again():
    from datetime import date
    from abg.stocks import watchlist as WL
    card = {"symbol": "AAA", "source": "setup", "drank": 3, "strategy": {"conviction": None},
            "timeline": {"leaves": "2026-12-10"}}
    prev = {"AAA": {"status": "watching", "added": "2026-11-20", "drank": 3,
                    "card": {**card, "timeline": {"leaves": "2026-12-01"}}}}
    rows, ch = WL.advance(prev, [dict(card, timeline=dict(card["timeline"]))], {}, date(2026, 12, 3))
    assert rows[0]["status"] == "watching"          # a setup card moves the clock to its own later leave date
    card2 = {**card, "source": "news", "timeline": {"leaves": "2026-12-10"}}
    rows, ch = WL.advance(prev, [card2], {}, date(2026, 12, 3))
    assert rows[0]["status"] == "dropped" and ch["removed"][0]["symbol"] == "AAA"


def test_setup_card_never_leaves_before_its_earliest_trigger():
    from datetime import date
    from abg.stocks import watchlist as WL
    r = {"symbol": "AAA", "close": 10.0, "day": "2026-12-02"}
    setup = {"book": "xs_momentum", "steps": 1, "trigger": "x", "missing": [], "passing": []}
    c = WL.setup_card(r, setup, date(2026, 12, 3), None, WL.watch_cfg({"watchlist": {"watch_sessions": 2}}))
    assert c["timeline"]["leaves"] > c["timeline"]["earliest"]


# ---------------------------------------------------------------- strategy page (Phase 4)
def test_book_now_reads_the_regime():
    from abg.stocks.insight import _book_now
    tp = {"enabled": True, "regimes": {"bull_trend": 1.0, "bull_chop": 0.5, "crisis": 0.0}, "weight_now": 0.2}
    assert _book_now(tp, {"regime": "crisis"})["standing_down"] is True
    assert _book_now(tp, {"regime": "crisis"})["weight_adjusted"] == 0.0
    chop = _book_now(tp, {"regime": "bull_chop"})
    assert chop["mult_now"] == 0.5 and chop["weight_adjusted"] == 0.1 and "0.5x" in chop["status_now"]
    ca = {"enabled": True, "regimes": {}, "weight_now": None}
    assert _book_now(ca, {"regime": "crisis", "crisis": True})["status_now"].startswith("Active")
    assert _book_now(ca, {"regime": "bull_trend", "crisis": False})["standing_down"] is True
    assert _book_now(tp, {})["status_now"].startswith("In use (regime not in data")
    assert _book_now({"enabled": False}, {"regime": "crisis"})["status_now"] == "Switched off"
