"""Day leg Alpaca paper orders: dry run by default, sends only when asked, holds on the kill switch, MOC once, settles."""
import datetime as dt

from abg.research_bot import live_signals as LS
from abg.research_bot import noise_live as NL
from abg.research_bot.day_paper import DayPaper
from test_live_signals import Feed, _path, _s

NY = LS.NY


class FakeApi:
    def __init__(self, equity=100_000.0):
        self.acct = {"status": "ACTIVE", "equity": equity, "last_equity": equity, "daytrade_count": 0}
        self.pos, self.posted = {}, []

    def get(self, path, **kw):
        if path == "/v2/account":
            return 200, self.acct
        o = next(p for p in self.posted if p["client_order_id"] == kw["client_order_id"])
        return 200, {"status": "filled", "filled_qty": o["qty"], "filled_avg_price": "50.05"}

    def post(self, path, body):
        self.posted.append(body)
        q = int(body["qty"]) * (1 if body["side"] == "buy" else -1)
        self.pos[body["symbol"]] = self.pos.get(body["symbol"], 0) + q
        return 200, {"id": f"a{len(self.posted)}"}

    def positions(self):
        return {k: v for k, v in self.pos.items() if v}


def _day(tmp_path, dp):
    today, feed = "2026-12-07", Feed("2026-12-07", _path)
    w = NL.Watcher(_s(), tmp_path, feed, post=lambda url, body: 204, orders=dp)
    for hm in ("09:48", "10:01", "10:31", "11:01", "16:00"):
        feed.now_hm = hm
        w.tick(dt.datetime.fromisoformat(f"{today}T{hm}").replace(tzinfo=NY))
    return [r for r in dp.rows() if r["event"] != "settled"]


def test_dry_run_logs_and_sends_nothing(tmp_path):
    api = FakeApi()
    rows = _day(tmp_path, DayPaper(tmp_path, api, send=False))
    assert [(r["event"], r["side"], r["symbol"]) for r in rows] == [("dry", "buy", "TQQQ"), ("dry", "sell", "TQQQ")]
    assert rows[0]["qty"] == rows[1]["qty"] >= 1 and rows[0]["qty"] * rows[0]["price"] <= 12_500
    assert api.posted == [] and all(r["mode"] == "dry run" for r in rows)


def test_send_mode_round_trip_and_settle(tmp_path):
    api = FakeApi()
    dp = DayPaper(tmp_path, api, send=True)
    rows = _day(tmp_path, dp)
    assert [r["event"] for r in rows] == ["sent", "sent"] and api.pos.get("TQQQ", 0) == 0
    assert api.posted[0]["client_order_id"].startswith("daynb-2026-12-07-noise_lev_long-QQQ-1-buy")
    st = dp.settle()
    assert len(st) == 2 and st[0]["gap_bps"] is not None and dp.settle() == []


def test_kill_switch_and_no_key_hold(tmp_path):
    LS.set_kill(tmp_path, True, why="test")
    api = FakeApi()
    rows = _day(tmp_path, DayPaper(tmp_path, api, send=True))
    assert rows[0]["event"] == "held" and "kill switch" in rows[0]["why"][0] and api.posted == []
    assert DayPaper(tmp_path, None, send=True).open("x-1", "UPRO", 50.0, 1.0).startswith("held, not sent: no Alpaca paper key")


def test_moc_once_then_close_is_a_no_op(tmp_path):
    api = FakeApi()
    dp = DayPaper(tmp_path, api, send=True)
    dp.open("2026-12-07-noise_lev_long-SPY-1", "UPRO", 50.0, 1.0)
    assert dp.moc("2026-12-07-noise_lev_long-SPY-1", "UPRO", 50.0).startswith("sent: sell 250 UPRO")
    assert dp.moc("2026-12-07-noise_lev_long-SPY-1", "UPRO", 50.0) is None and api.posted[-1]["time_in_force"] == "cls"
    assert dp.close("2026-12-07-noise_lev_long-SPY-1", "UPRO", 51.0) == "closed by the market-on-close order"


def test_pdt_holds_opens_under_25k(tmp_path):
    api = FakeApi(equity=20_000.0)
    api.acct["daytrade_count"] = 3
    assert "day-trade rule" in DayPaper(tmp_path, api, send=True).open("x-1", "UPRO", 50.0, 1.0)


def test_broker_error_is_held_not_raised(tmp_path):
    class Boom(FakeApi):
        def get(self, path, **kw):
            raise ConnectionError("down")
    assert DayPaper(tmp_path, Boom(), send=True).open("x-1", "UPRO", 50.0, 1.0) == "held, not sent: error ConnectionError"
