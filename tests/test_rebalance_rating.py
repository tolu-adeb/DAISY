"""A REBALANCE order carries the target size, not the trade. Rating it by the target called a trim a BUY
(Nov 30 2026: ETF rotation trimmed XLE and XLV, the desk pitched them as buys) and would pitch covering an
index short as a buy. The rating now reads the change against what the book holds."""
from abg.stocks import pitch_plan as P
from abg.stocks.live import Candidate


def _c(target, held, book="dual_momentum"):
    return Candidate(book=book, symbol="XLE", action="REBALANCE", shares=target, reason="monthly_rebalance",
                     held=held)


def test_new_long_is_a_buy():
    c = _c(100.0, 0.0)
    assert c.is_entry and P.rating(c.action, c.rating_shares) == "BUY"


def test_adding_to_a_long_is_an_entry():
    c = _c(150.0, 100.0)
    assert c.is_entry and c.rating_shares == 50.0


def test_trimming_a_long_is_not_a_buy():
    c = _c(80.0, 100.0)
    assert not c.is_entry and P.rating(c.action, c.rating_shares) == "HOLD"


def test_target_zero_on_a_long_is_an_exit():
    c = _c(0.0, 100.0)
    assert not c.is_entry and P.rating(c.action, c.rating_shares) == "SELL"


def test_short_side_is_never_pitched():
    assert P.rating("REBALANCE", _c(-37.0, 0.0, "crisis_alpha").rating_shares) == "HOLD"     # open a short
    cover = _c(0.0, -37.0, "crisis_alpha")
    assert not cover.is_entry and P.rating(cover.action, cover.rating_shares) == "HOLD"


def test_unknown_holding_keeps_the_old_reading():
    c = _c(100.0, None)
    assert c.is_entry and c.rating_shares == 100.0


def test_buy_and_sell_orders_unchanged():
    b = Candidate(book="trend_pullback", symbol="A", action="BUY", shares=10.0, reason="x")
    s = Candidate(book="trend_pullback", symbol="A", action="SELL", shares=10.0, reason="x")
    assert b.is_entry and not s.is_entry and b.rating_shares == 10.0
