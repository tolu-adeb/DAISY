"""Pitch challenge pilot: the AI note is checked against the pack, stored apart and never changes the verdict."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

from abg.pitch import challenge as C
from abg.pitch import memo as M
from tests.test_pitch import _Eng, _settings


class _Resp:
    def __init__(self, reply):
        self._b = {"content": [{"type": "text", "text": json.dumps(reply)}]}

    def json(self):
        return self._b


def _fake_http(reply, seen):
    class H:
        async def request(self, method, url, *, provider, timeout=None, headers=None, json=None):
            seen.append(json)
            return _Resp(reply)
    return H


REPLY = {"case_against": "The screen rank could fade if momentum turns.",
         "premortem": "Earnings fell 37.5% and the multiple shrank.",           # 37.5 is not in the pack
         "early_signs": ["Momentum turns negative", "Margins slip"], "questions": ["What breaks the thesis?"]}


def _desk(tmp_path, **kw):
    from abg.pitch.desk import PitchDesk
    return PitchDesk(_settings(tmp_path, anthropic_api_key="k", anthropic_model="m", pitch_challenge=True, **kw), _Eng())


def test_on_demand_challenge_keeps_checked_fields_and_leaves_the_verdict(tmp_path, monkeypatch):
    seen = []
    d = _desk(tmp_path)
    monkeypatch.setattr(M, "SyncHttp", _fake_http(REPLY, seen))
    r = asyncio.run(d.make("AAA"))
    c = asyncio.run(d.challenge(r["id"]))
    assert c["label"] == "AI note, untested" and c["verdict"] == r["verdict"] and c["via"] == "now"
    assert "case_against" in c["fields"] and "early_signs" in c["fields"]
    assert "premortem" not in c["fields"] and c["rejected"][0]["field"] == "premortem"
    assert d.challenge_get(r["id"])["fields"] == c["fields"]
    sent = seen[0]
    assert "sources" not in json.loads(sent["messages"][0]["content"]) and sent["system"] == C.SYSTEM
    assert d.pitches()[0]["verdict"] == r["verdict"]                             # pitch record untouched


def test_only_long_pitches_are_queued_then_sent_and_collected_as_a_batch(tmp_path, monkeypatch):
    d = _desk(tmp_path)
    made = [asyncio.run(d.make(s)) for s in ("AAA", "BBB", "CCC", "DDD")]
    longs = [r["id"] for r in made if r["verdict"] == "LONG"]
    if not longs:                                    # the fixtures decide the verdicts: force one LONG for the test
        items = d.pitches()
        items[0]["verdict"] = items[0]["pack"]["verdict"] = "LONG"
        d._save("pitches.json", items)
        longs = [items[0]["id"]]
        st = d._load("state.json", {})
        st["challenge_queue"] = longs
        d._save("state.json", st)
    assert d._load("state.json", {})["challenge_queue"] == longs
    sent = {}
    monkeypatch.setattr(C, "submit_batch", lambda s, packs: sent.update(packs) or "msgbatch_1")
    state = {"done": False}
    monkeypatch.setattr(C, "collect_batch", lambda s, bid: None if not state["done"] else
                        {C.cid(pid): {"text": json.dumps(REPLY), "usage": {"input_tokens": 1200, "output_tokens": 900},
                               "model": "m", "error": None} for pid in sent})
    asyncio.run(d.challenge_tick(now=1000.0))
    assert set(sent) == set(longs) and d.status()["challenge"]["waiting"] == len(longs)
    asyncio.run(d.challenge_tick(now=1500.0))                                   # under 15 min: no poll
    state["done"] = True
    asyncio.run(d.challenge_tick(now=1950.0))
    c = d.challenge_get(longs[0])
    assert c["via"] == "batch" and "case_against" in c["fields"] and c["usage"]["output_tokens"] == 900
    st = d.status()["challenge"]
    assert st["waiting"] == 0 and st["queued"] == 0 and st["tokens_in"] == 1200 * len(longs)


def test_switch_off_or_no_key_writes_no_challenge(tmp_path):
    from abg.pitch.desk import PitchDesk
    d = PitchDesk(_settings(tmp_path, pitch_challenge=True), _Eng())             # switch on, no key
    r = asyncio.run(d.make("AAA"))
    assert "challenge" not in r and d.challenges() == []
    assert d.status()["challenge"]["on"] is False


def test_checks_record_30_and_90_days_once():
    ch = {"price": 100.0, "spy": 400.0, "bear_value": 80.0, "checks": {}}
    made = datetime(2026, 1, 1, 16, 0)
    assert not C.check(ch, made.isoformat(), 90.0, 404.0, made + timedelta(days=10))
    assert C.check(ch, made.isoformat(), 79.0, 404.0, made + timedelta(days=31))
    k = ch["checks"]["30"]
    assert abs(k["return"] + 0.21) < 1e-9 and abs(k["excess"] + 0.22) < 1e-9 and k["at_or_below_bear"] is True
    assert not C.check(ch, made.isoformat(), 120.0, 404.0, made + timedelta(days=40))
    assert C.check(ch, made.isoformat(), 120.0, 404.0, made + timedelta(days=95)) and ch["checks"]["90"]["at_or_below_bear"] is False
    assert C.cid("20261208-BRK.B") == "20261208-BRK_B"
    s = C.summary([ch])
    assert s["day30"] == {"checked": 1, "lagged_spy": 1, "hit_bear": 1} and s["day90"]["hit_bear"] == 0


def test_monthly_cap_degrades_to_haiku_then_pauses(tmp_path, monkeypatch):
    now = datetime(2026, 12, 8, 12, 0)
    c = {"made_at": "2026-12-03T16:30:00", "model": "claude-opus-5-5", "via": "batch",
         "usage": {"input_tokens": 1_000_000, "output_tokens": 100_000}}          # (4 + 2) / 2 = $3.00
    assert abs(C.cost(c) - 3.0) < 1e-9
    assert C.budget([c], 5.0, now)["mode"] == "full"
    assert C.budget([c, dict(c, via="now", usage={"input_tokens": 250_000})], 5.0, now)["mode"] == "cheap"   # $4
    old = dict(c, made_at="2026-11-30T10:00:00")
    assert C.budget([c, old, old], 5.0, now)["mode"] == "full"                   # last month does not count
    assert C.budget([c, c], 5.0, now)["words"] == "paused: monthly cap reached"
    assert C.with_mode(SimpleNamespace(anthropic_model="m", k=1), "cheap").anthropic_model == C.CHEAP

    d = _desk(tmp_path, pitch_challenge_monthly_usd=5.0)
    r = asyncio.run(d.make("AAA"))
    monkeypatch.setattr(d, "challenge_budget", lambda: {"mode": "cheap", "spent_usd": 4.1, "cap_usd": 5.0, "words": ""})
    st = d._load("state.json", {})
    st["challenge_queue"] = [r["id"]]
    d._save("state.json", st)
    models = []
    monkeypatch.setattr(C, "submit_batch", lambda s, packs: models.append(s.anthropic_model) or "msgbatch_2")
    asyncio.run(d.challenge_tick(now=1000.0))
    assert models == [C.CHEAP]
    monkeypatch.setattr(d, "challenge_budget", lambda: {"mode": "paused", "spent_usd": 5.2, "cap_usd": 5.0,
                                                        "words": "paused: monthly cap reached"})
    st = d._load("state.json", {})
    st["challenge_queue"] = [r["id"]]
    d._save("state.json", st)
    asyncio.run(d.challenge_tick(now=1100.0))
    st = d._load("state.json", {})
    assert st["challenge_queue"] == [] and st["challenge_skipped"] == 1 and len(models) == 1
    try:
        asyncio.run(d.challenge(r["id"]))
        raise AssertionError("should refuse at the cap")
    except ValueError as e:
        assert "paused: monthly cap reached" in str(e)
