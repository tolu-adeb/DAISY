"""The Dec 29 2026 pitch-review changes: the scorecard's day count and carried-over exits, the signals log's
folded cuts, repeat sells, pitch results and rule record, and the thesis headline and stale-profile helpers."""
from abg.stocks import pitchbook as PB
from abg.stocks import signals as SG
from abg.stocks import station as ST


def _row(sym, day, ret, spy=0.0, rating="BUY"):
    return {"symbol": sym, "as_of": day, "rating": rating, "status": "closed", "track": {"ret": ret, "excess_spy": ret - spy, "spy": spy}}


def test_spread_counts_the_days_the_pitches_came_from():
    rows = [_row("A", "2026-11-06", 0.5), _row("B", "2026-11-06", 0.1), _row("C", "2026-11-06", -0.1), _row("D", "2026-12-01", 0.0)]
    sp = PB.spread(rows)
    assert sp["days"] == 2 and sp["top_day"] == {"day": "2026-11-06", "n": 3}


def test_carried_exits_count_one_call_per_name():
    rows = [_row("X", "2026-11-09", 0.2, rating="SELL"), _row("X", "2026-11-06", 0.3, rating="SELL"), _row("Y", "2026-11-06", -0.1, rating="TRIM")]
    one = PB.first_per_name(rows)
    assert sorted((r["symbol"], r["as_of"]) for r in one) == [("X", "2026-11-06"), ("Y", "2026-11-06")]
    rec = PB.exit_record(one)
    assert rec["n"] == 2 and rec["right_rate"] == 0.5          # X rose after the sell (wrong), Y fell (right)


def test_a_days_watchlist_cuts_fold_into_one_line():
    cut = lambda d, s: SG._sig(d, s, "cut_watchlist", "watchlist", s, 1.0, f"Cut from watchlist: {s} left the list.")   # noqa: E731
    rows = [SG._sig("2026-12-29", "PKG", "buy", "rule", "p1", 10.0, "Buy PKG"), cut("2026-12-29", "VFC"), cut("2026-12-29", "ARM"), cut("2026-12-28", "ZZ")]
    out = SG.fold_cuts(rows)
    assert [r["action"] for r in out] == ["buy", "cut_watchlist", "cut_watchlist"]
    assert out[1]["symbol"] == "2 names" and "ARM, VFC" in out[1]["text"] and out[1]["symbols"] == ["VFC", "ARM"]
    assert out[2]["symbol"] == "ZZ"                              # a single cut keeps its own line
    assert rows[1]["symbol"] == "VFC"                            # the stored rows are not changed


def test_a_rule_sell_repeats_only_when_the_last_call_was_a_sell():
    s = SG._sig("2026-12-07", "RNR", "sell", "rule", "x", 1.0, "Sell RNR")
    assert SG.repeat_sell(s, "sell") and not SG.repeat_sell(s, "buy") and not SG.repeat_sell(s, None)
    assert not SG.repeat_sell({**s, "source": "tag"}, "sell")    # a tag's own exit is a different rule


def test_pitch_results_say_how_a_buy_ended_against_spy():
    rows = [{"id": "p1", "symbol": "MRNA", "book": "mean_reversion", "rating": "ADD", "status": "closed", "closed_at": "2026-12-29",
             "close_reason": "target", "close_price": 248.28, "track": {"ret": 0.05645, "spy": -0.00138}},
            {"id": "p2", "symbol": "OLD", "book": "xs_momentum", "rating": "BUY", "status": "closed", "closed_at": "2026-12-08",
             "close_reason": "time", "close_price": 1.0, "track": {"ret": 0.1, "spy": 0.0}},
            {"id": "p3", "symbol": "XLK", "book": "dual_momentum", "rating": "SELL", "status": "closed", "closed_at": "2026-12-29",
             "close_reason": "rule exit", "close_price": 1.0, "track": {"ret": 0.1, "spy": 0.0}},
            {"id": "p4", "symbol": "OPEN", "book": "trend_pullback", "rating": "BUY", "status": "active", "track": {"ret": 0.1, "spy": 0.0}}]
    out = SG.pitch_results(rows, "2026-12-24")
    assert [s["symbol"] for s in out] == ["MRNA"] and out[0]["action"] == "result" and out[0]["day"] == "2026-12-29"
    assert "reached its target" in out[0]["text"] and "+5.6% from the entry against SPY -0.1%" in out[0]["text"]
    assert SG.pitch_card({**out[0]}, None, None) is None         # a result reports; it is not a card to act on


def test_a_buy_line_carries_the_rules_record_only_when_there_is_one():
    by = {"trend_pullback": {"marked": 6, "avg_excess_spy": 0.00383}, "mean_reversion": {"marked": 0, "avg_excess_spy": None}}
    assert "6 scored, +0.4% against SPY" in SG.record_words(by, "trend_pullback")
    assert SG.record_words(by, "mean_reversion") is None and SG.record_words(by, "nope") is None


def test_the_quoted_headline_names_the_company():
    news = [{"title": "5 stocks to watch", "rel": 0.3, "sent": 0.9, "at": "2026-12-29"},
            {"title": "ZZCO filed: 8-K", "rel": 1.0, "sent": 0.0, "kind": "filing", "at": "2026-12-29"},
            {"title": "ZZCO wins a contract", "rel": 1.0, "sent": 0.6, "at": "2026-12-27"},
            {"title": "ZZCO holds a meeting", "rel": 1.0, "sent": 0.0, "at": "2026-12-28"}]
    assert ST.best_headline(news) == "ZZCO wins a contract"
    assert ST.best_headline(news[:2]) is None and ST.best_headline(None) is None


def test_pitch_watch_books_selftest_and_listing():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import paper_pitch_books as PPB
    from abg.research_bot import paper_desk as PD
    PPB.selftest()
    assert all(f"pitch_{r}" in PD.tracked_books() for r in PPB.RULES) and PD.family("pitch_mean_reversion") == "Pitch watch books"


def test_profile_age_in_days():
    assert ST.profile_age("2026-12-01", "2026-12-29") == 28 and ST.profile_age(None, "2026-12-29") is None
