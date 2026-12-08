"""Pitch challenge (pilot, Dec 8 2026): an AI devil's advocate on each pitch desk memo. Untested.

The rules' verdict is never read back from the reply: the challenge is a note shown beside the memo, labelled
"AI note, untested". It uses the stock desk's validator (abg/stocks/writeup.py), so any field quoting a number,
ticker or date that is not in the pitch's data pack is dropped and the reason kept.

    on        ABG_PITCH_CHALLENGE=true and an API key: LONG verdicts only, sent through the Message Batches API at half
              price (results within hours; collected by the desk's loop every 15 min). Any pitch on demand
              (POST /api/pitch/challenge/{id}) at the standard price, answered at once.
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


# $ per million tokens (input, output), Claude API list prices Nov 2026; an unknown model counts at Opus prices
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}
CHEAP = "claude-haiku-5-5"
DEGRADE_AT = 0.8


def cost(c: dict) -> float:
    u = c.get("usage") or {}
    pin, pout = PRICES.get(c.get("model") or "", PRICES["claude-opus-5-5"])
    usd = ((u.get("input_tokens") or 0) * pin + (u.get("output_tokens") or 0) * pout) / 1e6
    return usd / 2 if c.get("via") == "batch" else usd


def budget(items: list[dict], cap: float, now: datetime) -> dict:
    """This calendar month's spend (ET) against the cap: mode "full", "cheap" (Haiku from 80%) or "paused"."""
    month = now.strftime("%Y-%m")
    spent = sum(cost(c) for c in items if (c.get("made_at") or "").startswith(month))
    mode = "paused" if cap <= 0 or spent >= cap else "cheap" if spent >= DEGRADE_AT * cap else "full"
    return {"month": month, "spent_usd": round(spent, 4), "cap_usd": cap, "mode": mode,
            "words": "paused: monthly cap reached" if mode == "paused" else
                     "Haiku until next month (80% of the cap used)" if mode == "cheap" else "full model"}


class _Model:
    """Settings with another model (the cap's cheap mode); everything else passes through."""
    def __init__(self, settings, model):
        self._s, self.anthropic_model = settings, model

    def __getattr__(self, k):
        return getattr(self._s, k)


def with_mode(settings, mode: str):
    return _Model(settings, CHEAP) if mode == "cheap" else settings


def payload(pack: dict) -> dict:
    """What the model sees: the decision inputs, never ids, provider names or sources."""
    keys = ("symbol", "name", "sector", "price", "fundamentals", "screen", "valuation", "verdict", "verdict_basis",
            "risks")
    out = {k: pack.get(k) for k in keys}
    out["headlines"] = [n.get("title") for n in pack.get("news") or []]
    return out


def _api(settings) -> tuple[str, dict]:
    base = (getattr(settings, "anthropic_base_url", None) or "https://api.anthropic.com").rstrip("/")
    return base, {"x-api-key": settings.anthropic_api_key, "anthropic-version": "2023-06-01",
                  "content-type": "application/json"}


def params(settings, pack: dict) -> dict:
    import json
    return {"model": getattr(settings, "anthropic_model", None) or "claude-opus-5-5", "max_tokens": 16000,
            "system": SYSTEM, "messages": [{"role": "user", "content": json.dumps(payload(pack), default=str)[:30000]}]}


def from_reply(pack: dict, text: str | None, model: str | None, usage: dict | None, error: str | None,
               via: str) -> dict:
    """The stored challenge for one reply text (validated against the pack) or one error."""
    from abg.stocks import writeup as W
    fields, rejected = {}, []
    if text is not None and not error:
        try:
            fields, rejected = W.validate(W.parse(text), pack, FIELDS, LIST_FIELDS)
        except Exception as e:
            error = type(e).__name__
    return {"label": LABEL, "made_at": datetime.now(NY).isoformat(timespec="seconds"), "symbol": pack.get("symbol"),
            "verdict": pack.get("verdict"), "price": pack.get("price"), "spy": pack.get("spy"),
            "bear_value": bear_value(pack), "fields": fields, "rejected": rejected, "model": model, "error": error,
            "via": via, "usage": {k: (usage or {}).get(k) for k in ("input_tokens", "output_tokens")}, "checks": {}}


def cid(pid: str) -> str:
    """A batch custom_id may hold only letters, digits, _ and - (64 at most): "BRK.B" pitches need this."""
    import re
    return re.sub(r"[^A-Za-z0-9_-]", "_", pid)[:64]


def submit_batch(settings, packs: dict[str, dict]) -> str:
    """Send {pitch id: pack} as one Message Batch (half price). Returns the batch id; raises on failure."""
    import httpx
    base, h = _api(settings)
    body = {"requests": [{"custom_id": cid(pid), "params": params(settings, pk)} for pid, pk in packs.items()]}
    r = httpx.post(base + "/v1/messages/batches", headers=h, json=body, timeout=60)
    r.raise_for_status()
    return r.json()["id"]


def collect_batch(settings, batch_id: str) -> dict[str, dict] | None:
    """None while the batch runs; else {custom_id: {"text", "usage", "model", "error"}}. Results come in any order."""
    import json

    import httpx
    base, h = _api(settings)
    st = httpx.get(f"{base}/v1/messages/batches/{batch_id}", headers=h, timeout=60)
    st.raise_for_status()
    b = st.json()
    if b.get("processing_status") != "ended":
        return None
    out = {}
    res = httpx.get(b["results_url"], headers=h, timeout=120)
    res.raise_for_status()
    for line in res.text.splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        r = row.get("result") or {}
        if r.get("type") == "succeeded":
            m = r.get("message") or {}
            text = "".join(c.get("text", "") for c in m.get("content") or [] if c.get("type") == "text")
            out[row["custom_id"]] = {"text": text, "usage": m.get("usage"), "model": m.get("model"), "error": None}
        else:
            out[row["custom_id"]] = {"text": None, "usage": None, "model": None, "error": f"batch {r.get('type')}"}
    return out


def run(settings, pack: dict) -> dict:
    """One challenge for one pack. Never raises; an error is recorded in the result."""
    from abg.stocks import writeup as W

    from .memo import SyncHttp
    res = asyncio.run(W.generate(settings, SyncHttp(), pack, system=SYSTEM, payload=payload(pack),
                                 fields=FIELDS, list_fields=LIST_FIELDS))
    out = from_reply(pack, None, res.get("model"), res.get("usage"), res.get("error"), "now")
    out["fields"], out["rejected"] = res.get("fields") or {}, res.get("rejected") or []
    return out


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
           "errors": sum(1 for c in items if c.get("error")),
           "tokens_in": sum((c.get("usage") or {}).get("input_tokens") or 0 for c in items),
           "tokens_out": sum((c.get("usage") or {}).get("output_tokens") or 0 for c in items)}
    for d in CHECK_DAYS:
        cs = [c["checks"][str(d)] for c in items if str(d) in (c.get("checks") or {})]
        ex = [c["excess"] for c in cs if c.get("excess") is not None]
        out[f"day{d}"] = {"checked": len(cs), "lagged_spy": sum(1 for x in ex if x < 0),
                          "hit_bear": sum(1 for c in cs if c.get("at_or_below_bear"))}
    return out
