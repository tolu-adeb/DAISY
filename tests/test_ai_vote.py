"""The AI forward test (docs/22.17): one saved answer per pitch, a hard spend stop, and counts only until its reading."""
import asyncio
import json
from types import SimpleNamespace as NS

import pytest

from abg.stocks import ai_vote as AV
from abg.stocks.deskdb import DeskDB


class _HTTP:
    def __init__(self, reply=None, stop="end_turn", boom=False):
        self.calls, self.reply, self.stop, self.boom = [], reply, stop, boom

    async def request(self, method, url, provider=None, json=None, headers=None, **kw):
        self.calls.append(json)
        if self.boom:
            raise RuntimeError("secret-key-in-here")
        body = {"model": AV.MODEL, "stop_reason": self.stop, "usage": {"input_tokens": 5000, "output_tokens": 1200},
                "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": __import__("json").dumps(self.reply)}]}
        return type("R", (), {"json": lambda self_: body})()


GOOD = {"vote": "take", "prob": 0.6, "size_pct": 10, "reason": "no bad news"}
S = NS(anthropic_api_key="k", ai_vote="dry", ai_vote_monthly_usd=50.0, anthropic_base_url=None)
PACK = {"id": "2099-01-05-mean_reversion-AAA", "as_of": "2099-01-05", "symbol": "AAA", "book": "mean_reversion", "price": 10.0,
        "context_tags": {"news_day": "none"}}
NEWS = lambda sym, since: [{"at": "2099-01-04T10:00", "kind": "news", "title": "before"},      # noqa: E731
                           {"at": "2099-01-06T10:00", "kind": "news", "title": "AFTER the signal"}]


@pytest.fixture
def db(tmp_path):
    d = DeskDB(tmp_path / "desk.sqlite3")
    yield d
    d.close()


def run(db, http, settings=S, packs=(PACK,)):
    return asyncio.run(AV.vote_on(settings, http, db, list(packs), NS(regime="risk_on", crisis=False), NEWS))


def test_off_by_default_asks_nothing(db):
    http = _HTTP(GOOD)
    assert run(db, http, NS(anthropic_api_key="k"))["asked"] == 0 and not http.calls
    assert run(db, http, NS(anthropic_api_key=None, ai_vote="on"))["asked"] == 0 and not http.calls


def test_one_answer_per_pitch_saved_with_cost_and_never_asked_again(db):
    http = _HTTP(GOOD)
    assert run(db, http)["asked"] == 1 and run(db, http)["asked"] == 0 and len(http.calls) == 1
    r = dict(db.q("SELECT * FROM ai_vote")[0])
    assert (r["vote"], r["prob"], r["size"], r["mode"], r["late"]) == ("take", 0.6, 0.10, "dry", 0)
    assert r["cost"] == pytest.approx((5000 * 4 + 1200 * 20) / 1e6) and len(r["fingerprint"]) == 16
    sent = http.calls[0]
    assert sent["model"] == AV.MODEL and sent["output_config"]["format"]["type"] == "json_schema" and "thinking" not in sent
    assert "AFTER the signal" not in sent["messages"][0]["content"] and "before" in sent["messages"][0]["content"]


@pytest.mark.parametrize("reply,stop", [({"vote": "take", "prob": 0.6, "size_pct": 0, "reason": ""}, "end_turn"),
                                        ({"vote": "skip", "prob": 0.4, "size_pct": 5, "reason": ""}, "end_turn"),
                                        ({"vote": "take", "prob": 1.4, "size_pct": 5, "reason": ""}, "end_turn"),
                                        ({"vote": "buy", "prob": 0.5, "size_pct": 5, "reason": ""}, "end_turn"),
                                        (GOOD, "refusal"), (GOOD, "schema_enforcement_failed"), (GOOD, "max_tokens")])
def test_a_bad_or_refused_reply_is_no_answer_and_still_costs(db, reply, stop):
    run(db, _HTTP(reply, stop))
    r = dict(db.q("SELECT * FROM ai_vote")[0])
    assert r["vote"] is None and r["size"] is None and r["error"] and r["cost"] > 0


def test_a_failed_call_never_stores_the_error_text(db):
    run(db, _HTTP(boom=True))
    r = dict(db.q("SELECT * FROM ai_vote")[0])
    assert r["error"] == "RuntimeError" and r["vote"] is None and r["cost"] == 0


def test_the_cap_stops_asking_before_it_can_be_passed(db):
    AV.save(db, "old", AV.now_iso()[:10], "dry", None, {"cost": 50.0 - AV.WORST + 0.001})
    http = _HTTP(GOOD)
    out = run(db, http)
    assert out["held_by_cap"] == 1 and not http.calls
    assert dict(db.q("SELECT * FROM ai_vote WHERE pitch=?", (PACK["id"],))[0])["error"] == "monthly cap reached"


def test_late_means_saved_at_or_after_the_next_weekday_open():
    assert AV.next_open("2026-12-31").isoformat().startswith("2027-01-01T09:30")      # a Thursday: the next weekday
    assert AV.next_open("2027-01-01").isoformat().startswith("2027-01-04T09:30")      # a Friday: over the weekend


def test_score_counts_only_until_the_reading_then_reads_once(db):
    import numpy as np
    rng = np.random.default_rng(1)
    rows = []
    for i in range(900):
        take, day = i % 2 == 0, f"2099-02-{1 + i % 25:02d}"
        ex = float(rng.normal(0.03 if take else -0.03, 0.05))
        db.x("INSERT INTO ai_vote (pitch, as_of, asked_at, mode, vote, prob, size, late, cost) VALUES (?,?,?,?,?,?,?,?,0)",
             (f"p{i}", day, "2099-02-01T16:30:00-05:00", "dry" if i >= 850 else "on", "take" if take else "skip",
              0.75 if take else 0.25, 0.05 if take else 0.0, int(i < 10)))
        rows.append({"id": f"p{i}", "status": "closed" if i < 830 else "active", "excess": ex})
    few = AV.score(db, rows[:300])
    assert few["reading"] is None and few["scored"] == 290 and "Not read before then" in few["words"]
    full = AV.score(db, rows)
    assert (full["dry"], full["registered"], full["late"], full["scored"]) == (50, 850, 10, 820)
    assert full["reading"]["passed"] and full["reading"]["take_minus_skip"] > 0.04
    flat = AV.score(db, [{**r, "excess": float(rng.normal(0, 0.05))} for r in rows])
    assert flat["reading"] and not flat["reading"]["passed"]
