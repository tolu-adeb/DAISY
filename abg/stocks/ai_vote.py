"""AI forward test (his cards, Dec 29 2026; docs/22.17). UNTESTED, and it decides nothing.

For every buy the rules pitch, one question to one fixed model, asked once, before the next open:
take or skip, the chance the pitch beats SPY over its hold, and a paper size (0, 5 or 10%).
The answer is saved with its time, the model and a fingerprint of exactly what the model was shown, and is never
changed. No rule, size, rank or post reads it. Part A scores the take/skip vote; part B (scripts/paper_ai_book.py)
follows the sizes as a paper book beside a twin that takes every pitch.

  off (default)   nothing is asked
  dry             asked and saved, marked "dry": for measuring cost and plumbing, never scored
  on              asked, saved and scored. Only after the test is registered and he says yes.

What the model is shown: the pitch as the rules made it, the context tags, the stored headlines and filings of the
60 days up to the signal day, and the market reading. Nothing after the signal, no web, not its own past results.
A failed, refused, malformed or over-budget ask is saved as "no answer" and is not asked again.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime, time as dtime, timedelta

from .deskdb import NY, now_iso

log = logging.getLogger(__name__)

MODEL = "claude-opus-5-6"            # fixed for the whole test: another model is another test
PRICE = (4.0, 20.0)                  # $ per million tokens read / written (list price, Dec 2026)
MAX_TOKENS = 8000
WORST = (15000 * PRICE[0] + MAX_TOKENS * PRICE[1]) / 1e6      # the most one ask can cost; kept free under the cap
READ_AT, MIN_SIDE = 800, 200         # one reading, at 800 scored votes with 200 or more on each side (the Dec 30 sim)
HEADLINES = 60

SYSTEM = (
    "You judge one stock pitch made by a fixed trading rule. Use only the data given. "
    "Say whether you would take or skip it, the probability (0 to 1) that the stock beats SPY from the next open "
    "over the planned hold, and a paper position size in percent: 0 if you skip, 5 or 10 if you take. "
    "Give one sentence of reason. Reply with the JSON object only.")
FORMAT = {"type": "json_schema", "schema": {
    "type": "object", "additionalProperties": False, "required": ["vote", "prob", "size_pct", "reason"],
    "properties": {"vote": {"type": "string", "enum": ["take", "skip"]}, "prob": {"type": "number"},
                   "size_pct": {"type": "integer", "enum": [0, 5, 10]}, "reason": {"type": "string"}}}}


def payload(pack: dict, headlines: list[dict], state, open_names: list[str]) -> dict:
    """Exactly what the model sees. Headlines dated after the signal day are dropped here, not trusted upstream."""
    day = str(pack["as_of"])[:10]
    pl = pack.get("plan") or {}
    return {"symbol": pack["symbol"], "name": pack.get("name"), "sector": pack.get("sector"), "rule": pack["book"],
            "signal_day": day, "action": pack.get("action"), "close": pack.get("price"), "stop": pack.get("stop"),
            "why_the_rule_fired": pack.get("reason"),
            "plan": {k: pl.get(k) for k in ("entry", "targets", "stop", "hold", "earnings_in_hold") if pl.get(k) is not None},
            "context_tags": pack.get("context_tags"),
            "market": {"regime": getattr(state, "regime", None), "crisis": getattr(state, "crisis", None)},
            "open_ai_book_positions": sorted(open_names),
            "headlines_and_filings": [{"day": str(h.get("at"))[:10], "kind": h.get("kind"), "title": h.get("title")}
                                      for h in headlines if str(h.get("at"))[:10] <= day][:HEADLINES]}


def fingerprint(shown: dict) -> str:
    return hashlib.sha256(json.dumps(shown, sort_keys=True, default=str).encode()).hexdigest()[:16]


def check(reply) -> dict:
    """The reply, validated. Raises ValueError on anything outside the question."""
    if not isinstance(reply, dict):
        raise ValueError("not an object")
    vote, prob, size = reply.get("vote"), reply.get("prob"), reply.get("size_pct")
    if vote not in ("take", "skip") or isinstance(prob, bool) or not isinstance(prob, (int, float)) or not 0 <= prob <= 1:
        raise ValueError("vote or probability out of range")
    if size not in (0, 5, 10) or isinstance(size, bool) or (vote == "skip") != (size == 0):
        raise ValueError("size does not match the vote")
    return {"vote": vote, "prob": float(prob), "size": size / 100, "reason": str(reply.get("reason") or "")[:300]}


def next_open(as_of: str) -> datetime:
    """09:30 New York on the next weekday after the signal day. A market holiday is not known here, so a vote
    saved on a holiday morning can be marked late when it was not: the strict side."""
    d = date.fromisoformat(str(as_of)[:10]) + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return datetime.combine(d, dtime(9, 30), NY)


def spent(db, month: str | None = None) -> float:
    month = month or now_iso()[:7]
    return float(db.q("SELECT COALESCE(SUM(cost), 0) FROM ai_vote WHERE asked_at LIKE ?", (month + "%",))[0][0])


def open_names(db) -> list[str]:
    return [r[0] for r in db.q("SELECT p.symbol FROM ai_vote v JOIN pitch p ON p.id = v.pitch "
                               "WHERE v.size > 0 AND v.mode = 'on' AND p.status != 'closed'")]


async def ask(settings, http, shown: dict) -> dict:
    """One question. Never raises, never retries: a failure is the answer 'no answer'."""
    out = {"model": MODEL, "error": None, "tokens_in": 0, "tokens_out": 0, "cost": 0.0}
    try:
        resp = await http.request(
            "POST", (getattr(settings, "anthropic_base_url", None) or "https://api.anthropic.com").rstrip("/") + "/v1/messages",
            provider="anthropic", timeout=180,
            headers={"x-api-key": settings.anthropic_api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": MODEL, "max_tokens": MAX_TOKENS, "system": SYSTEM,
                  "output_config": {"effort": "medium", "format": FORMAT},
                  "messages": [{"role": "user", "content": json.dumps(shown, sort_keys=True, default=str)}]})
        body = resp.json()
        use = body.get("usage") or {}
        out["tokens_in"], out["tokens_out"] = int(use.get("input_tokens") or 0), int(use.get("output_tokens") or 0)
        out["cost"] = round((out["tokens_in"] * PRICE[0] + out["tokens_out"] * PRICE[1]) / 1e6, 6)
        out["model"] = body.get("model") or MODEL
        if body.get("stop_reason") != "end_turn":           # refusal, max_tokens, schema_enforcement_failed, an API error body
            raise ValueError(str(body.get("stop_reason") or (body.get("error") or {}).get("type") or "no reply"))
        text = next(b.get("text", "") for b in reversed(body.get("content") or []) if b.get("type") == "text")
        out.update(check(json.loads(text)))
    except Exception as e:                                   # never echo the request: it carries the key
        out["error"] = f"{type(e).__name__}: {str(e)[:60]}" if isinstance(e, ValueError) else type(e).__name__
    return out


def save(db, pitch: str, as_of: str, mode: str, shown: dict | None, res: dict) -> bool:
    """Insert once. A pitch that already has a row keeps it: the first answer is the only answer."""
    at = now_iso()
    late = int(datetime.fromisoformat(at) >= next_open(as_of))
    return bool(db.x(
        "INSERT OR IGNORE INTO ai_vote (pitch, as_of, asked_at, mode, model, fingerprint, vote, prob, size, reason, "
        "tokens_in, tokens_out, cost, late, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pitch, str(as_of)[:10], at, mode, res.get("model"), fingerprint(shown) if shown else None, res.get("vote"),
         res.get("prob"), res.get("size"), res.get("reason"), res.get("tokens_in", 0), res.get("tokens_out", 0),
         res.get("cost", 0.0), late, res.get("error"))))


async def vote_on(settings, http, db, packs: list[dict], state, headlines) -> dict:
    """Ask about each new buy pitch that has no row yet. ``headlines(symbol, since)`` reads the stored archive."""
    mode = str(getattr(settings, "ai_vote", "off") or "off").lower()
    if mode not in ("dry", "on") or not getattr(settings, "anthropic_api_key", None):
        return {"mode": "off", "asked": 0}
    cap = float(getattr(settings, "ai_vote_monthly_usd", 50.0))
    asked = held = 0
    for p in packs:
        if db.q("SELECT 1 FROM ai_vote WHERE pitch=?", (p["id"],)):
            continue
        if spent(db) + WORST > cap:                          # the hard stop: saved as no answer, at no cost
            save(db, p["id"], p["as_of"], mode, None, {"model": MODEL, "error": "monthly cap reached"})
            held += 1
            continue
        since = (date.fromisoformat(str(p["as_of"])[:10]) - timedelta(days=60)).isoformat()
        shown = payload(p, headlines(p["symbol"], since), state, open_names(db))
        save(db, p["id"], p["as_of"], mode, shown, await ask(settings, http, shown))
        asked += 1
    out = {"mode": mode, "asked": asked, "held_by_cap": held, "spent_this_month": round(spent(db), 4), "cap": cap}
    log.info("ai vote: %s", out)
    return out


def score(db, rows: list[dict]) -> dict:
    """Part A. Counts only, until READ_AT scored votes; then ONE reading, written down before any vote existed:
    takes beat skips against SPY (results shuffled within each signal day, p under 0.05), AND the model's
    probability beats always saying the base rate by more than two standard errors, days as the unit.
    Scored = a registered (mode on), on-time, answered vote on a pitch that has closed."""
    from . import pitchbook as PB
    votes = {r["pitch"]: dict(r) for r in db.q("SELECT * FROM ai_vote")}
    on = [v for v in votes.values() if v["mode"] == "on"]
    ok = [v for v in on if not v["late"] and v["vote"]]
    by = {r["id"]: r for r in rows}
    sc = [(v, by[v["pitch"]]) for v in ok if (by.get(v["pitch"]) or {}).get("status") == "closed"
          and by[v["pitch"]].get("excess") is not None]
    takes = sum(v["vote"] == "take" for v, _ in sc)
    out = {"status": "UNTESTED", "model": MODEL, "dry": sum(v["mode"] == "dry" for v in votes.values()), "registered": len(on),
           "no_answer": sum(not v["vote"] for v in on), "late": sum(bool(v["late"]) for v in on),
           "scored": len(sc), "take": takes, "skip": len(sc) - takes, "read_at": READ_AT,
           "spent_this_month": round(spent(db), 4), "reading": None}
    if len(sc) < READ_AT or min(takes, len(sc) - takes) < MIN_SIDE:
        out["words"] = (f"AI vote, untested: {len(sc)} of {READ_AT} scored votes ({takes} take, {len(sc) - takes} skip). "
                        "Not read before then. It carries no weight in any call.")
        return out
    import numpy as np
    x = np.array([float(r["excess"]) for _, r in sc])
    take = np.array([v["vote"] == "take" for v, _ in sc])
    days = [v["as_of"] for v, _ in sc]
    luck = PB.tag_luck({"take": take}, x, days=days)
    y, pr = (x > 0).astype(float), np.array([float(v["prob"]) for v, _ in sc])
    gain = (y.mean() - y) ** 2 - (pr - y) ** 2               # how much closer the model's probability is than the base rate
    per_day = np.array([gain[[i for i, d in enumerate(days) if d == day]].mean() for day in sorted(set(days))])
    se = per_day.std(ddof=1) / len(per_day) ** 0.5 if len(per_day) > 1 else 0.0
    z = float(per_day.mean() / se) if se > 0 else 0.0
    gap = float(x[take].mean() - x[~take].mean())
    out["reading"] = {"take_minus_skip": round(gap, 5), "p_within_day": luck["p_family"], "prob_z": round(z, 2),
                      "days": len(per_day), "passed": bool(gap > 0 and luck["p_family"] < 0.05 and z > 2)}
    out["words"] = (f"AI vote reading at {len(sc)} scored votes: takes minus skips {gap * 100:+.2f} points vs SPY "
                    f"(luck check p {luck['p_family']}), probability score z {z:.1f}. "
                    + ("Passed its written mark." if out["reading"]["passed"] else "Not shown: this is not proof it does not work."))
    return out
