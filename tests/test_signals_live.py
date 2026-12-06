"""The live look at tagged names: log lines only, the close still decides. Made-up tickers only."""
import json

import httpx

from abg.stocks import signals as SG


def _t(**kw):
    return {"id": 1, "symbol": "AAA", "list": "watchlist", "state": "waiting", "trigger_kind": "above", **kw}


def _q(price, lo=None, hi=None):
    return {"price": price, "day_low": lo, "day_high": hi, "source": "test"}


def test_a_held_name_gets_stop_and_target_lines_from_the_days_range():
    t = _t(list="portfolio", stop=90.0, target=120.0)
    s = SG.check_tag_live(t, _q(95.0, lo=89.5, hi=96.0), "2026-12-03", "11:45")      # touched the stop between looks, then came back
    assert [x["action"] for x in s] == ["live_stop"] and s[0]["source"] == SG.LIVE_SOURCE
    assert s[0]["data"]["level"] == 90.0 and s[0]["data"]["why"] == "stop" and "acts on the close" in s[0]["text"]
    assert [x["action"] for x in SG.check_tag_live(t, _q(121.0), "2026-12-03", "11:45")] == ["live_target"]
    assert SG.check_tag_live(t, _q(100.0, lo=95.0, hi=110.0), "2026-12-03", "11:45") == []


def test_a_waiting_name_gets_the_trigger_and_no_target_line():
    t = _t(trigger=100.0, stop=90.0, target=120.0)
    s = SG.check_tag_live(t, _q(125.0), "2026-12-03", "10:00")
    assert [x["action"] for x in s] == ["live_trigger"] and "only if the close" in s[0]["text"]
    assert SG.check_tag_live(t, _q(89.0), "2026-12-03", "10:00")[0]["data"]["why"] == "broke"
    below = _t(trigger=100.0, trigger_kind="below")
    assert [x["action"] for x in SG.check_tag_live(below, _q(101.0, lo=99.0), "2026-12-03", "10:00")] == ["live_trigger"]


def test_no_price_or_a_finished_tag_gives_nothing():
    assert SG.check_tag_live(_t(stop=90.0), None, "2026-12-03", "10:00") == []
    assert SG.check_tag_live(_t(stop=90.0), {"price": None}, "2026-12-03", "10:00") == []
    assert SG.check_tag_live(_t(stop=90.0, state="cut"), _q(80.0), "2026-12-03", "10:00") == []


def test_the_live_look_never_changes_a_tag_and_logs_once_a_day(tmp_path):
    st = SG.SignalStore(tmp_path / "signals.sqlite3")
    tid = st.add_tag({"symbol": "AAA", "list": "portfolio", "stop": 90, "target": 120})
    t = st.tags()[0]
    first = [st.log(s) for s in SG.check_tag_live(t, _q(89.0), "2026-12-03", "10:00")]
    again = [st.log(s) for s in SG.check_tag_live(t, _q(88.0), "2026-12-03", "10:15")]
    assert all(first) and again == [None]
    assert st.tags()[0]["state"] == "waiting" and st.tags()[0]["id"] == tid         # the close decides, not the live look
    sigs, change = SG.check_tag(t, 89.0, None, "2026-12-03")
    assert sigs[0]["action"] == "sell" and st.log(sigs[0])                          # the close rule still logs its own line
    assert st.recent()[0]["action_words"] == "Sell" and st.recent()[1]["action_words"] == "Live: at the stop"


def test_record_pairs_each_live_look_with_the_close():
    rows = [
        {"day": "2026-12-01", "symbol": "AAA", "action": "live_stop", "source": "live", "source_id": "1", "price": 89.5, "data": {"level": 90.0}},
        {"day": "2026-12-01", "symbol": "AAA", "action": "sell", "source": "tag", "source_id": "1", "price": 88.2, "data": {"why": "stop"}},
        {"day": "2026-12-02", "symbol": "BBB", "action": "live_trigger", "source": "live", "source_id": "2", "price": 51.0, "data": {"level": 50.0}},
        {"day": "2026-12-03", "symbol": "CCC", "action": "live_target", "source": "live", "source_id": "3", "price": 71.0, "data": {"level": 70.0}},
        {"day": "2026-12-02", "symbol": "BBB", "action": "buy", "source": "rule", "source_id": "x", "price": 50.5, "data": {}},   # not this tag's call
    ]
    r = SG.live_vs_close(rows, "2026-12-02")
    assert (r["looks"], r["agreed"], r["not_agreed"], r["pending"]) == (3, 1, 1, 1)
    a = r["rows"][0]
    assert a["agreed"] is True and a["close_px"] == 88.2 and round(a["close_vs_level"], 4) == -0.02
    assert r["rows"][1]["agreed"] is False and r["rows"][2]["agreed"] is None


def test_alpaca_snapshots_keep_only_trades_from_today():
    body = {"AAA": {"latestTrade": {"p": 101.5, "t": "2026-12-03T15:01:02.123456789Z"},
                    "dailyBar": {"t": "2026-12-03T05:00:00Z", "o": 100, "h": 102, "l": 99, "c": 101.5},
                    "prevDailyBar": {"t": "2026-12-02T05:00:00Z", "c": 100.2}},
            "BBB": {"latestTrade": {"p": 50.0, "t": "2026-12-02T20:59:00Z"}, "dailyBar": {"t": "2026-12-02T05:00:00Z", "h": 51, "l": 49, "c": 50}}}
    seen = {}

    def handler(req):
        seen["url"], seen["feed"] = str(req.url), req.url.params.get("feed")
        return httpx.Response(200, content=json.dumps(body))
    q, err = SG.alpaca_snapshots("KEYID", "SECRETVAL", ["AAA", "BBB"], "2026-12-03", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert err is None and list(q) == ["AAA"] and seen["feed"] == "iex" and "KEYID" not in seen["url"] and "SECRETVAL" not in seen["url"]
    assert q["AAA"] == {"price": 101.5, "day_high": 102.0, "day_low": 99.0, "prev_close": 100.2, "source": "Alpaca iex"}
    q, err = SG.alpaca_snapshots("k", "s", ["AAA"], "2026-12-03", client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403))))
    assert q == {} and err == "http 403"


def test_a_signal_becomes_a_small_pitch_card():
    from abg.stocks import signals as SG
    buy = {"action": "buy", "price": 100.0, "data": {"stop": 95.0, "target": None}}
    c = SG.pitch_card(buy, {"trigger": 99.0, "horizon_days": 20}, 2.0, 2.0)
    assert c["entry"] == 100.0 and c["entry_max"] == 101.0 and c["stop"] == 95.0 and c["target"] == 110.0 and c["rr"] == 2.0
    assert c["suggested"] == ["target"] and c["horizon_days"] == 20 and "99.00" in c["why"]
    bare = SG.pitch_card({"action": "buy", "price": 50.0, "data": {}}, None, 1.5, 2.0)        # a tag with no stop gets one
    assert bare["stop"] == 47.0 and bare["target"] == 56.0 and bare["suggested"] == ["stop", "target"]
    none = SG.pitch_card({"action": "buy", "price": 50.0, "data": {}}, None, None)
    assert none["stop"] is None and none["rr"] is None and none["entry_max"] is None
    sell = SG.pitch_card({"action": "sell", "price": 94.0, "data": {"stop": 95.0, "why": "stop"}}, None, 2.0)
    assert sell["kind"] == "exit" and sell["level"] == 95.0 and "stop" in sell["why"]
    assert SG.pitch_card({"action": "cut_watchlist", "price": 9.0, "data": {"why": "expired"}}, None, 1.0)["do"].startswith("Remove")
    assert SG.pitch_card({"action": "live_stop", "price": 9.0, "data": {}}, None, 1.0) is None


async def test_bot_signals_post_once_to_the_signals_channel_and_only_when_switched_on(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from abg.research_bot import desks as DK
    from abg.research_bot import tracker as TK
    rows = [{"ts": "2026-12-04T10:05:00", "day": "2026-12-04", "symbol": "ZZQ", "side": "long", "price": 10.0, "stop": 9.5, "why": "broke out",
             "book": "ZZ day", "book_id": "zz_day", "untested": True}]
    monkeypatch.setattr(DK, "book_signals", lambda tr, today, days=7, skip=(), limit=200: list(rows))
    monkeypatch.setattr(TK.Tracker, "for_data_dir", classmethod(lambda cls, d: SimpleNamespace(close=lambda: None)))
    kv, sent = {}, []

    class Desk(SG.SignalsMixin):
        def __init__(self, on):
            self.s = SimpleNamespace(stocks_post_bots=on, stocks_signals_webhook_url="https://example.invalid/hook", stocks_tag="TEST SITE", data_dir=str(tmp_path))
            self.db = SimpleNamespace(kv_get=kv.get, kv_set=kv.__setitem__)

        def _webhook(self):
            return None

        async def _post_to(self, url, embeds, **kw):
            sent.append((url, embeds))
            return "posted"

    assert (await Desk(False).post_bot_signals("2026-12-04"))["posted"] == "off" and not sent
    assert (await Desk(True).post_bot_signals("2026-12-04")) == {"posted": "posted", "new": 1}
    assert sent[0][0].endswith("/hook") and sent[0][1][0]["title"].startswith("[TEST SITE] Bot paper signals")
    assert "(untested)" in sent[0][1][0]["description"] and "Research, not advice" in sent[0][1][0]["description"]
    assert (await Desk(True).post_bot_signals("2026-12-04"))["posted"] == "nothing new" and len(sent) == 1


async def test_live_look_rolls_crossings_up_every_30_minutes(tmp_path):
    from datetime import datetime
    from types import SimpleNamespace
    kv, sent = {}, []

    class Desk(SG.SignalsMixin):
        def __init__(self):
            self.s = SimpleNamespace(stocks_post_signals=True, stocks_signals_webhook_url="https://example.invalid/sig", stocks_tag="TEST SITE",
                                     stocks_signals_live_rollup_minutes=30)
            self.db = SimpleNamespace(kv_get=kv.get, kv_set=kv.__setitem__)

        def _webhook(self):
            return None

        async def _post_to(self, url, embeds, **kw):
            sent.append((url, embeds, kw))
            return "posted"

    d, at = Desk(), lambda h, m: datetime(2026, 12, 7, h, m, tzinfo=SG.NY)
    line = lambda t: {"action": "live_stop", "text": t}                 # noqa: E731
    assert await d._live_rollup([line("ZZA near its stop")], at(9, 45)) == "waiting for the roll-up (1)" and not sent
    assert await d._live_rollup([line("ZZB crossed its trigger")], at(10, 0)) == "posted"
    assert len(sent) == 1 and sent[0][2]["kind"] == "signals" and "2 crossings" in sent[0][2]["title"] and "ZZA" in sent[0][1][0]["description"]
    assert await d._live_rollup([line("ZZC hit its target")], at(10, 15)) == "waiting for the roll-up (1)"
    assert await d._live_rollup([], at(10, 30)) == "posted" and len(sent) == 2
    assert await d._live_rollup([], at(11, 0)) == "nothing new"
    assert await d._live_rollup([line("ZZD late")], at(15, 50)) == "posted" and len(sent) == 3          # the day's last ones are not held


def test_every_post_kind_gets_one_header_colour_and_footer():
    from datetime import datetime
    from types import SimpleNamespace
    from abg.stocks import discord_style as DS
    h = DS.header("signals", "Live look roll-up · 3 crossings", datetime(2026, 12, 7, 10, 30, tzinfo=DS.NY), "TEST SITE")
    assert h.startswith("🔔 **DAISY · SIGNALS** [TEST SITE] — Live look roll-up") and h.endswith("Mon Dec 7 · 10:30 AM ET")
    e = DS.style("paper", [{"title": "x"}], "https://d.example")[0]
    assert e["color"] == DS.KINDS["paper"][2] and "Research, not advice" in e["footer"]["text"] and e["url"].endswith("#/lab/paper")
    s = SimpleNamespace(stocks_webhook_url="desk", stocks_signals_webhook_url="sig", stocks_paper_webhook_url=None, ops_webhook_url=None)
    assert DS.channel(s, "picks") == "desk" and DS.channel(s, "signals") == "sig" and DS.channel(s, "paper") == "sig" and DS.channel(s, "ops") == "desk"
    s.stocks_paper_webhook_url, s.ops_webhook_url = "paper", "ops"
    assert DS.channel(s, "paper") == "paper" and DS.channel(s, "ops") == "ops"
