"""DAY-LS (batch 180 long+short day rule): short side lifecycle in the watcher, dry-run short orders on their own log,
the long-only book ignores the same down day, and the live mark signs short trades."""
import datetime as dt

from abg.research_bot import live_signals as LS
from abg.research_bot import noise_live as NL
from abg.research_bot import paper_live as PL
from abg.research_bot.day_paper import DayPaper
from test_day_paper import FakeApi
from test_live_signals import Feed, _s

NY, TODAY = LS.NY, "2026-12-07"


def _down(sym, hm):
    if sym != "QQQ":
        return 100.0
    if hm < "09:50":
        return 99.8
    if hm < "10:25":
        return 98.5           # below the lower band (~99.5) at the 10:00 check
    if hm < "10:55":
        return 98.2           # still below at 10:30
    return 99.9               # back above at 11:00: cover


def _run(tmp_path, book, dp=None, stop="16:00"):
    posts, feed = [], Feed(TODAY, _down)
    w = NL.Watcher(_s(), tmp_path, feed, post=lambda url, body: posts.append(body) or 204, orders=dp, book=book)
    for hm in ("09:48", "10:01", "10:31", "11:01", "16:00"):
        if hm > stop:
            break
        feed.now_hm = hm
        w.tick(dt.datetime.fromisoformat(f"{TODAY}T{hm}").replace(tzinfo=NY))
    return posts


def test_short_lifecycle_posts_and_logs(tmp_path):
    posts = _run(tmp_path, "both")
    orders = [p["content"] for p in posts if p["content"].startswith(("SELL SHORT ", "COVER ", "BUY ", "CLOSE "))]
    assert orders[0].startswith("SELL SHORT TQQQ @ ") and "| DAY-LS " in orders[0] and orders[1].startswith("COVER TQQQ @ ")
    tr = LS.trades(tmp_path)
    assert len(tr) == 1 and tr[0]["strategy"] == "noise_lev_both_short3x" and tr[0]["side"] == "short"
    assert tr[0]["r"] < 0                                   # shorted ~48.0, covered ~49.85
    assert (tmp_path / "research" / "live_signals" / f"noise_ls-{TODAY}.json").exists()


def test_long_only_book_ignores_the_down_day(tmp_path):
    _run(tmp_path, "long")
    assert LS.trades(tmp_path) == []


def test_dry_short_orders_on_own_log_and_daynb_refuses_shorts(tmp_path):
    api = FakeApi()
    dp = DayPaper(tmp_path, api, send=False, book="dayls")
    _run(tmp_path, "both", dp)
    rows = [r for r in dp.rows() if r["event"] != "settled"]
    assert [(r["event"], r["side"], r["symbol"]) for r in rows] == [("dry", "sell", "TQQQ"), ("dry", "buy", "TQQQ")]
    assert rows[0]["client_order_id"].startswith("dayls-") and api.posted == []
    assert (tmp_path / "research" / "live_signals" / "day_orders_ls.jsonl").exists()
    assert not DayPaper(tmp_path, api, send=False).rows()   # DAY-NB's log untouched
    try:
        DayPaper(tmp_path, api, send=False).open("x-1", "UPRO", 50.0, 1.0, side="sell")
        raise AssertionError("daynb must refuse a short")
    except ValueError:
        pass


def test_live_mark_signs_an_open_short(tmp_path):
    _run(tmp_path, "both", stop="10:31")
    acct = {"as_of": TODAY, "equity": 100_000.0, "start_equity": 100_000.0}
    up = PL.mark_day_leg(acct, tmp_path, {"TQQQ": {"price": 45.0}}, TODAY, "noise_lev_both_short3x")
    assert up["available"] is not False and up["today_pct"] > 0      # TQQQ fell after the short: the book is up


def test_four_etf_book_trades_its_own_sleeves_at_quarter_size(tmp_path):
    api = FakeApi()
    dp4 = DayPaper(tmp_path, api, send=False, book="day4e")
    posts, feed = [], Feed(TODAY, _down)
    w = NL.Watcher(_s(), tmp_path, feed, post=lambda url, body: posts.append(body) or 204, orders=dp4, book="four")
    for hm in ("09:48", "10:01", "10:31", "11:01", "16:00"):
        feed.now_hm = hm
        w.tick(dt.datetime.fromisoformat(f"{TODAY}T{hm}").replace(tzinfo=NY))
    tr = LS.trades(tmp_path)
    assert len(tr) == 1 and tr[0]["strategy"] == "noise_day4_both" and tr[0]["side"] == "short"
    st = (tmp_path / "research" / "live_signals" / f"noise_4e-{TODAY}.json").read_text()
    assert all(s_ in st for s_ in ('"XLK"', '"SOXX"'))
    rows = [r for r in dp4.rows() if r["event"] != "settled"]
    ls = DayPaper(tmp_path / "ls", FakeApi(), send=False, book="dayls")
    _run(tmp_path / "ls", "both", ls)
    q2 = [r for r in ls.rows() if r["event"] == "dry"][0]["qty"]
    assert rows[0]["side"] == "sell" and rows[0]["client_order_id"].startswith("day4e-") and abs(rows[0]["qty"] - q2 / 2) <= 1
