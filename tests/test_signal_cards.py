"""Dec 30 2026 (his card "Build display items, register tests"): one open-pitches message edited in place, signals
found by a run that does not post go out late and say so, zero-weight context tags, and the stricter scorecard line."""
from __future__ import annotations

import asyncio
import warnings

import pandas as pd
import pytest

from abg.stocks import news as N
from abg.stocks import pitchbook as PB
from abg.stocks import signals as SG
from abg.stocks import station as S

HOOK = "https://discord.example/api/webhooks/1/abc"


class _HTTP:
    """Stands in for Discord: remembers each call and hands back a message id."""
    def __init__(self, fail_edit=False):
        self.calls, self.fail_edit = [], fail_edit

    async def request(self, method, url, provider=None, json=None, **kw):
        self.calls.append((method, url, json))
        if method == "PATCH" and self.fail_edit:
            raise RuntimeError("HTTP 404")
        return type("R", (), {"json": lambda self_: {"id": "777"}})()


@pytest.fixture(scope="module")
def desk(tmp_path_factory):
    from tests.test_stocks import _desk
    d = _desk(tmp_path_factory.mktemp("cards"))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        asyncio.run(d.daily(post=False))
    yield d
    d.store.close()


def test_an_edit_rewrites_the_old_message_and_a_new_post_keeps_its_id(desk):
    http = _HTTP()
    desk.engine = type("E", (), {"http": http})()
    assert asyncio.run(desk._post_to(HOOK + "?thread_id=5", [{"title": "t"}], silent=True)) == "posted"
    m, url, body = http.calls[-1]
    assert (m, url) == ("POST", HOOK + "?thread_id=5&wait=true") and body["flags"] == 4096 and desk.last_post_id == "777"
    assert asyncio.run(desk._post_to(HOOK + "?thread_id=5", [{"title": "t"}], edit="42", silent=True)) == "posted"
    m, url, body = http.calls[-1]
    assert (m, url) == ("PATCH", HOOK + "/messages/42?thread_id=5")
    assert "flags" not in body and "username" not in body and body["allowed_mentions"] == {"parse": []}


def test_the_board_is_sent_once_then_edited_and_resent_only_when_the_edit_fails(desk):
    desk.s.stocks_signals_webhook_url = HOOK
    desk.db.kv_set(SG.BOARD_KEY, None)
    http = _HTTP()
    desk.engine = type("E", (), {"http": http})()
    assert asyncio.run(desk.post_open_board("2026-12-29")) == "posted" and desk.db.kv_get(SG.BOARD_KEY) == "777"
    assert asyncio.run(desk.post_open_board("2026-12-30")) == "edited"
    assert [c[0] for c in http.calls] == ["POST", "PATCH"] and http.calls[1][1].endswith("/messages/777")
    http.fail_edit = True                                          # the message was deleted: send a fresh one
    assert asyncio.run(desk.post_open_board("2026-12-31")) == "posted"
    assert [c[0] for c in http.calls][-2:] == ["PATCH", "POST"]


def test_open_board_lists_open_buys_only():
    rows = [{"symbol": "AAA", "book": "mean_reversion", "as_of": "2026-12-28", "status": "active", "rating": "BUY",
             "entry_open": 50.0, "days_open": 2, "plan": {"stop": 47.5, "t1": 55, "max_hold": 7}, "track": {"ret": 0.012, "spy": 0.004}},
            {"symbol": "BBB", "book": "trend_pullback", "as_of": "2026-12-29", "status": "new", "rating": "BUY", "plan": {}},
            {"symbol": "CCC", "book": "trend_pullback", "as_of": "2026-12-01", "status": "closed", "rating": "BUY"},
            {"symbol": "DDD", "book": "trend_pullback", "as_of": "2026-12-29", "status": "new", "rating": "SELL"}]
    e = SG.open_board(rows, "2026-12-29")
    assert "(2)" in e["title"] and "CCC" not in e["description"] and "DDD" not in e["description"]
    assert "**AAA** mean reversion, pitched 2026-12-28, in at $50.00, stop $47.50, target $55.00, day 2 of 7, +1.2% (SPY +0.4%)" in e["description"]
    assert "**BBB** trend pullback, pitched 2026-12-29, enters at the next open" in e["description"]
    assert SG.open_board([], "2026-12-29")["description"].startswith("No open buy pitches.")


def test_a_line_logged_by_a_run_that_does_not_post_goes_out_late_and_once(desk):
    desk.s.stocks_signals_webhook_url, desk.s.stocks_post_signals = HOOK, True
    sym = next(iter(desk.screen_rows()))
    close = desk.screen_rows()[sym]["close"]
    desk.signal_store().add_tag({"symbol": sym, "trigger": close * 0.5, "stop": close * 0.4, "target": close * 2})
    http = _HTTP()
    desk.engine = type("E", (), {"http": http})()
    out = asyncio.run(desk.check_signals(post=False, hold=True))            # the morning catch-up
    held = [s for s in out["new"] if s["source"] == "tag"]
    assert held and out["posted"] == "dashboard" and not http.calls
    assert desk.signal_store().held("2000-01-01")
    out = asyncio.run(desk.check_signals())                                 # the next posting run
    assert out["late"] >= 1 and out["posted"] == "posted"
    text = next(c[2]["embeds"][0]["description"] for c in http.calls if "Signals log" in c[2]["embeds"][0]["title"])
    assert SG.LATE_WORDS in text and sym in text and "may have passed" in text
    assert not desk.signal_store().held("2000-01-01")                       # marked with the message id: never sent twice
    assert asyncio.run(desk.check_signals())["late"] == 0


def _art(kind="news", at="2026-12-29T10:00:00-05:00", sent=0.0, rel=1.0, title="x", form=None):
    return {"kind": kind, "at": at, "sent": sent, "rel": rel, "title": title, "data": {"form": form} if form else {}}


def test_context_tags_say_not_in_data_when_they_cannot_know():
    assert N.context_tags([], "2026-12-29")["news_day"] is None             # no stored news is not "no news"
    quiet = [_art(at="2026-12-20T10:00:00-05:00")]
    assert N.context_tags(quiet, "2026-12-29")["news_day"] == "no news"
    assert N.context_tags(quiet + [_art(title="Acme opens a plant")], "2026-12-29")["news_day"] == "news"
    assert N.context_tags(quiet + [_art(title="Acme cuts guidance")], "2026-12-29")["news_day"] == "bad news"
    assert N.context_tags(quiet + [_art(sent=-0.9, rel=0.2)], "2026-12-29")["news_day"] == "no news"   # not about the company
    f = [_art("filing", "2026-12-10T00:00:00-05:00", form="424B5"), _art("filing", "2026-11-05T00:00:00-05:00", form="NT 10-Q"),
         _art("filing", "2026-12-20T00:00:00-05:00", form="S-3"), _art("filing", "2026-10-01T00:00:00-05:00", form="424B5")]
    t = N.context_tags(f, "2026-12-29")
    assert t["offering_30d"] and t["shelf_30d"] and t["late_filing_60d"]
    t = N.context_tags(f[2:], "2026-12-29")
    assert not t["offering_30d"] and t["shelf_30d"] and not t["late_filing_60d"]   # a shelf alone is not a sale


def test_tag_lines_carry_the_no_weight_label_and_reach_the_thesis():
    lines = N.tag_lines({"news_day": None, "offering_30d": False, "shelf_30d": False, "late_filing_60d": False,
                         "earnings_in_hold": True, "looked_up": False})
    assert "not in data" in lines[0] and lines[-1] == N.TAG_WORDS and any("Only the top few" in x for x in lines)
    assert N.tag_lines(None) == []
    pack = {"symbol": "AAA", "book": "mean_reversion", "as_of": "2026-12-29", "price": 50.0, "rec": {"rating": "BUY"}, "plan": {}}
    b = S.from_pack(pack, {"tags": {"news_day": "bad news", "offering_30d": True}})
    texts = [x["text"] for x in b["fundamental"]["lines"]]
    assert any("bad company news" in x for x in texts) and any("share sale was filed" in x for x in texts) and N.TAG_WORDS in texts
    assert N.TAG_WORDS not in [x["text"] for x in S.from_pack(pack, {})["fundamental"]["lines"]]


def test_the_stricter_record_books_a_gapped_stop_at_the_open_and_takes_costs_off():
    px = pd.DataFrame({"open": [100.0, 90.0], "close": [99.0, 91.0]}, index=pd.to_datetime(["2026-12-01", "2026-12-02"]))
    rows = [{"symbol": "AAA", "status": "closed", "close_reason": "stop", "closed_at": "2026-12-02", "entry_open": 100.0,
             "plan": {"stop": 95.0}, "track": {"ret": -0.05, "spy": 0.01}},                    # opened at 90, under the 95 stop
            {"symbol": "BBB", "status": "active", "entry_open": 10.0, "plan": {"stop": 9.0}, "track": {"ret": 0.03, "spy": 0.01}},
            {"symbol": "CCC", "status": "new", "track": None}]
    h = PB.honest(rows, lambda s: px)
    assert h["n"] == 2 and h["gapped"] == 1 and h["avg_ret"] == -0.01
    assert h["avg_ret_gap"] == pytest.approx((-0.10 + 0.03) / 2) and h["avg_ret_net"] == pytest.approx(-0.035 - 0.001)
    assert h["avg_excess_net"] == pytest.approx(-0.035 - 0.001 - 0.01) and "1 opened below the stop" in h["words"]
    assert PB.honest([], lambda s: px) == {"n": 0, "available": False}


def test_the_record_splits_by_tag_and_says_it_is_too_early():
    rows = [{"tags": {"news_day": "bad news", "offering_30d": False}, "track": {"excess_spy": -0.02}},
            {"tags": {"news_day": "no news", "offering_30d": False}, "track": {"excess_spy": 0.04}},
            {"tags": {"news_day": None, "offering_30d": False}, "track": None}, {"track": {"excess_spy": 0.5}}]
    t = PB.by_tag(rows)
    assert t["tagged"] == 3 and set(t["tags"]["news_day"]["groups"]) == {"bad news", "no news"}
    assert t["tags"]["offering_30d"]["groups"]["False"] == {"n": 3, "marked": 2, "avg_excess_spy": 0.01} and "100" in t["words"]
    assert t["tags"]["offering_30d"]["expected"] == "worse" and t["luck"] is None      # too few a side for the luck check
    assert set(N.TAG_EXPECT) >= set(N.context_tags([], "2026-12-29")) - {"shelf_30d"}   # every tag has its expectation written down


def test_the_luck_check_passes_a_planted_effect_and_not_noise():
    import numpy as np
    rng = np.random.default_rng(3)
    mk = lambda eff: [{"tags": {"offering_30d": bool(i % 3 == 0), "late_filing_60d": bool(rng.random() < 0.4), "news_day": "no news"},  # noqa: E731
                       "as_of": f"2026-12-{1 + i % 20:02d}",
                       "track": {"excess_spy": float(rng.normal(0, 0.05) - (eff if i % 3 == 0 else 0))}} for i in range(240)]
    real, noise = PB.by_tag(mk(0.06))["luck"], PB.by_tag(mk(0.0))["luck"]
    assert real["splits"] == 2 and real["largest"].startswith("offering_30d") and real["p_family"] < 0.01 and real["t"] < 0
    assert real["within_day"] and noise["p_family"] > 0.05 and "Luck check across all 2 splits" in PB.by_tag(mk(0.0))["words"]


def test_a_tag_that_only_rides_one_good_day_does_not_pass_the_within_day_check():
    import numpy as np
    rng = np.random.default_rng(5)
    rows = []
    for i in range(200):                                   # one big up day; the tag is common on it and does nothing itself
        good = i < 60
        rows.append({"as_of": "2026-12-01" if good else f"2026-12-{2 + i % 15:02d}",
                     "tags": {"offering_30d": bool(rng.random() < (0.8 if good else 0.1))},
                     "track": {"excess_spy": float(rng.normal(0.08 if good else 0.0, 0.03))}})
    x = np.array([r["track"]["excess_spy"] for r in rows])
    m = {"offering_30d=True": np.array([r["tags"]["offering_30d"] for r in rows])}
    plain = PB.tag_luck(m, x)["p_family"]
    by_day = PB.by_tag(rows)["luck"]["p_family"]
    assert plain < 0.01 and by_day > 0.05                  # fooled without the day; not fooled with it


def test_tags_that_arrive_together_are_listed():
    rows = [{"tags": {"offering_30d": True, "news_day": "bad news", "late_filing_60d": False}} for _ in range(4)]
    rows += [{"tags": {"offering_30d": False, "news_day": "bad news", "earnings_last": "miss"}} for _ in range(2)]
    t = PB.together(rows)
    assert t[0] == {"a": "news_day", "b": "offering_30d", "both": 4, "a_n": 6, "b_n": 4, "share": 1.0} and len(t) == 1
    assert "news_day with offering_30d (4 pitches)" in PB.by_tag(rows)["words"]


def test_event_tags_read_the_feeds_as_known_on_the_day():
    raw = {"earnings": [{"date": "2027-02-04", "epsActual": None, "epsEstimated": 2.9}, {"date": "2026-11-02", "epsActual": 2.05, "epsEstimated": 1.99},
                        {"date": "2026-07-30", "epsActual": 1.0, "epsEstimated": 2.0}],
           "grades": [{"date": "2026-12-14", "action": "maintain"}, {"date": "2026-12-20", "action": "downgrade"}, {"date": "2026-10-01", "action": "upgrade"}],
           "dividends": [{"declarationDate": "2026-11-02", "adjDividend": 0.20}, {"declarationDate": "2026-07-30", "adjDividend": 0.27}],
           "short": [{"settlementDate": "2026-12-15", "daysToCoverQuantity": 6.25}, {"settlementDate": "2026-11-28", "daysToCoverQuantity": 1.0},
                     {"settlementDate": "2026-12-31", "daysToCoverQuantity": 9.0}]}
    mergers = [{"symbol": "BUYR", "targetedSymbol": "AAA", "transactionDate": "2026-12-22"}]
    t = N.event_tags(raw, mergers, "AAA", "2026-12-29")
    assert t == {"earnings_last": "beat", "rating_change_30d": "downgrade", "dividend_cut": True, "takeover_60d": "target",
                 "days_to_cover": 6.25, "dtc_high": True}                   # the Dec 31 short row is after the signal: ignored
    assert N.event_tags(raw, mergers, "BUYR", "2026-12-29")["takeover_60d"] == "buyer"
    assert N.event_tags(raw, mergers, "ZZZ", "2026-12-29")["takeover_60d"] is None      # absent from a 5-row feed proves nothing
    none = N.event_tags({}, None, "AAA", "2026-12-29")
    assert set(none.values()) == {None}                                     # a feed that did not answer is not in data
    assert N.event_tags({"grades": []}, [], "AAA", "2026-12-29")["rating_change_30d"] == "none"
    lines = N.tag_lines(t)
    assert any("beat the estimate" in x for x in lines) and any("6.25 days" in x and "high" in x for x in lines)
    assert any("target of a merger" in x for x in lines) and set(t) - {"days_to_cover"} <= set(N.TAG_EXPECT)


def test_8k_items_become_tags_and_old_rows_without_items_read_not_in_data():
    k = lambda at, items: {"kind": "filing", "at": at, "data": {"form": "8-K", **({"items": items} if items is not None else {})}}  # noqa: E731
    t = N.context_tags([k("2026-12-20T00:00:00-05:00", ["4.01", "9.01"]), k("2026-12-22T00:00:00-05:00", ["5.02"]),
                        _art("filing", "2026-12-15T00:00:00-05:00", form="SC 13D")], "2026-12-29")
    assert t["auditor_change_60d"] and t["officer_change_30d"] and t["activist_13d_30d"]
    assert t["non_reliance_60d"] is False and t["unregistered_sale_30d"] is False
    old = N.context_tags([k("2026-12-20T00:00:00-05:00", None)], "2026-12-29")          # stored before items were kept
    assert old["auditor_change_60d"] is None and old["unregistered_sale_30d"] is None
    assert any("auditor" in x for x in N.tag_lines(t)) and any("routine appointments" in x for x in N.tag_lines(t))


def test_a_daily_pass_stores_tags_on_new_pitches_and_the_scorecard_carries_both_keys(desk):
    sc = desk.scorecard()
    assert "words" in sc["by_tag"] and "available" in sc["honest"]
    new = [r for r in desk.pitches() if not r.get("migrated")]
    assert all(r.get("tags") is None or {"news_day", "offering_30d", "auditor_change_60d", "looked_up", "earnings_in_hold"} <= set(r["tags"]) for r in new)
