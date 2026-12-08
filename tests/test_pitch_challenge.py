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


def test_challenge_keeps_checked_fields_and_leaves_the_verdict(tmp_path, monkeypatch):
    from abg.pitch.desk import PitchDesk
    seen = []
    d = PitchDesk(_settings(tmp_path, anthropic_api_key="k", anthropic_model="m", pitch_challenge=True), _Eng())
    reply = {"case_against": "The screen rank could fade if momentum turns.",
             "premortem": "Earnings fell 37.5% and the multiple shrank.",          # 37.5 is not in the pack
             "early_signs": ["Momentum turns negative", "Margins slip"], "questions": ["What breaks the thesis?"]}
    monkeypatch.setattr(M, "SyncHttp", _fake_http(reply, seen))
    r = asyncio.run(d.make("AAA"))
    c = r["challenge"]
    assert c["label"] == "AI note, untested" and c["verdict"] == r["verdict"]
    assert "case_against" in c["fields"] and "early_signs" in c["fields"]
    assert "premortem" not in c["fields"] and c["rejected"][0]["field"] == "premortem"
    assert d.challenge_get(r["id"])["fields"] == c["fields"]
    sent = seen[0]
    assert "sources" not in json.loads(sent["messages"][0]["content"]) and sent["system"] == C.SYSTEM
    assert d.pitches()[0]["verdict"] == r["verdict"]                             # pitch record untouched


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
    s = C.summary([ch])
    assert s["day30"] == {"checked": 1, "lagged_spy": 1, "hit_bear": 1} and s["day90"]["hit_bear"] == 0
