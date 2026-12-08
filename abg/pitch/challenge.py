"""Pitch challenge (pilot, Dec 8 2026): an AI devil's advocate on each pitch desk memo. Untested.

The rules' verdict is never read back from the reply: the challenge is a note shown beside the memo, labelled
"AI note, untested". It uses the stock desk's validator (abg/stocks/writeup.py), so any field quoting a number,
ticker or date that is not in the pitch's data pack is dropped and the reason kept.

    on        ABG_PITCH_CHALLENGE=true and an API key; runs after each memo, or on demand (POST /api/pitch/challenge/{id})
    stored    <data_dir>/pitch/challenges/<pitch id>.json
    checked   PitchDesk.score() records, at the first mark 30 and 90 days after the pitch, the return vs SPY and
              whether the price was at or below the pack's bear-case value: a forward record of the warnings
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
LABEL = "AI note, untested"
CHECK_DAYS = (30, 90)
FIELDS = ("case_against", "premortem", "bear", "base", "bull", "early_signs", "questions")
LIST_FIELDS = {"early_signs": 3, "questions": 3}
TITLES = {"case_against": "The case against", "premortem": "Pre-mortem: a year from now it lost money. Why?",
          "bear": "Bear case", "base": "Base case", "bull": "Bull case",
          "early_signs": "Early signs to watch", "questions": "Questions for the pitcher"}

SYSTEM = (
    "You are the risk officer on the University of Michigan AI Business Group's AI Investment Fund. You receive a "
    "JSON data pack for a stock pitch. Its verdict was set by tested rules; you do not change it. Your job is to "
    "challenge the pitch so the committee sees what could go wrong. Use only facts and numbers that appear in the "
    "pack. Don't calculate new numbers. Use no outside facts, prices, estimates or news beyond the headlines given. "
    "If something isn't in the data, write \"not in data\". Plain words for a smart analyst who is not a quant. "
    "No hype words.\n"
    "Return only JSON:\n"
    '{"case_against": "the strongest case against owning it, <=4 sentences",\n'
    ' "premortem": "it is a year from now and the stock lost money: the most likely story, <=3 sentences",\n'
    ' "bear": "what has to happen for the bear-case value in the pack, <=2 sentences",\n'
    ' "base": "the same for the base case", "bull": "the same for the bull case",\n'
    ' "early_signs": ["<=3 signs that would show early that the case against is playing out"],\n'
    ' "questions": ["2-3 questions the pitcher must answer, each naming the number behind it"]}'
)


def payload(pack: dict) -> dict:
    """What the model sees: the decision inputs, never ids, provider names or sources."""
    keys = ("symbol", "name", "sector", "price", "fundamentals", "screen", "valuation", "verdict", "verdict_basis",
            "risks")
    out = {k: pack.get(k) for k in keys}
    out["headlines"] = [n.get("title") for n in pack.get("news") or []]
    return out


def run(settings, pack: dict) -> dict:
    """One challenge for one pack. Never raises; an error is recorded in the result."""
    from abg.stocks import writeup as W

    from .memo import SyncHttp
    res = asyncio.run(W.generate(settings, SyncHttp(), pack, system=SYSTEM, payload=payload(pack),
                                 fields=FIELDS, list_fields=LIST_FIELDS))
    return {"label": LABEL, "made_at": datetime.now(NY).isoformat(timespec="seconds"), "symbol": pack.get("symbol"),
            "verdict": pack.get("verdict"), "price": pack.get("price"), "spy": pack.get("spy"),
            "bear_value": bear_value(pack), "fields": res.get("fields") or {}, "rejected": res.get("rejected") or [],
            "model": res.get("model"), "error": res.get("error"), "checks": {}}


def bear_value(pack: dict) -> float | None:
    v = (((pack.get("valuation") or {}).get("scenarios") or {}).get("bear") or {}).get("value")
    return float(v) if isinstance(v, (int, float)) else None


def check(ch: dict, made_at: str, mark: float | None, mark_spy: float | None, now: datetime) -> bool:
    """Record the 30- and 90-day checks that are due at this mark. True if anything was added."""
    if mark is None or not ch.get("price"):
        return False
    age = (now - datetime.fromisoformat(made_at)).days
    added = False
    for d in CHECK_DAYS:
        if age < d or str(d) in ch["checks"]:
            continue
        ret = mark / ch["price"] - 1
        spy = (mark_spy / ch["spy"] - 1) if mark_spy and ch.get("spy") else None
        bv = ch.get("bear_value")
        ch["checks"][str(d)] = {"marked_at": now.isoformat(timespec="seconds"), "age_days": age, "return": ret,
                                "spy_return": spy, "excess": ret - spy if spy is not None else None,
                                "at_or_below_bear": (mark <= bv) if bv else None}
        added = True
    return added


def summary(items: list[dict]) -> dict:
    """The pilot's running record: how many pitches were challenged and how the checked ones did."""
    out = {"challenged": len(items), "with_text": sum(1 for c in items if c.get("fields")),
           "errors": sum(1 for c in items if c.get("error"))}
    for d in CHECK_DAYS:
        cs = [c["checks"][str(d)] for c in items if str(d) in (c.get("checks") or {})]
        ex = [c["excess"] for c in cs if c.get("excess") is not None]
        out[f"day{d}"] = {"checked": len(cs), "lagged_spy": sum(1 for x in ex if x < 0),
                          "hit_bear": sum(1 for c in cs if c.get("at_or_below_bear"))}
    return out
