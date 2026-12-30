"""AI forward test, part B: the AI's paper book and its plain twin (his card, Dec 29 2026; docs/22.17). UNTESTED.

Written down on Dec 30 2026, before any vote was registered, and never changed from the book's own result:

  which pitches   every rule buy pitch that has a REGISTERED vote row (mode "on") saved before the next open, whatever
                  the answer. Dry-run rows and late rows are left out of both books.
  ai_pitch_book   holds each pitch at the size the AI gave (0, 5 or 10% of the account); "no answer" is size 0.
  ai_pitch_twin   holds every one of the same pitches at TWIN (5%).
  the rest        the pitch watch books' own: in at the open after the signal, out when the pitch closes, at most
                  MAX_OPEN at once (a size-0 pitch takes no slot), 5 bp a side, the rest in cash at 0%.
  first reading   at 100 closed trades in the twin or after six months, whichever is first: the AI book must beat
                  the twin and SPY over the same days with a worst drop no deeper than the twin's.

Paper only. Nothing is sent to a broker and no rule reads it. Votes are read from this site's desk database, pitches
and bars from the live site's (read-only), as scripts/paper_pitch_books.py does.
    python scripts/paper_ai_book.py            # nightly, from paper_track --futures
    python scripts/paper_ai_book.py selftest
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import paper_pitch_books as B

TWIN = 0.05
TIER = "AI forward test, untested (docs/22.17): paper only, not a pass"
WORDS = {"ai_pitch_book": "Each rule buy pitch at the size the AI gave before the open: 0, 5 or 10% of the account.",
         "ai_pitch_twin": "The same pitches, every one at 5%: what the AI book has to beat."}


def books(ps: list[dict], votes: dict) -> dict:
    """{book: pitches with sizes}. ``votes`` = {pitch id: size or None}, registered and on time only."""
    mine = [p for p in ps if p["id"] in votes]
    return {"ai_pitch_book": [{**p, "size": votes[p["id"]]} for p in mine if votes[p["id"]]],
            "ai_pitch_twin": [{**p, "size": TWIN} for p in mine]}


def build(data: Path, src: Path) -> dict:
    votes = {r["pitch"]: r["size"] for r in B._ro(data / "stocks" / "desk.sqlite3",
                                                  "SELECT pitch, size FROM ai_vote WHERE mode='on' AND late=0")}
    ps = B.pitches(src)
    bars = src / "stocks.sqlite3"
    days = [r["day"][:10] for r in B._ro(bars, "SELECT day FROM bars WHERE symbol='SPY' AND day>? ORDER BY day", (B.START,))]
    close = {s: {r["day"][:10]: r["close"] for r in B._ro(bars, "SELECT day, close FROM bars WHERE symbol=? AND day>? AND close IS NOT NULL", (s, B.START))}
             for s in {p["symbol"] for p in ps if p["id"] in votes}}
    paper = data / "research" / "paper"
    paper.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, held in books(ps, votes).items():
        first = min((p["in"] for p in ps if p["id"] in votes), default=None)
        ds = [d for d in days if first and d >= first]
        ret, trs = B.book_returns(held, ds, close) if ds else ({}, [])
        total = 1.0
        for v in ret.values():
            total *= 1 + v
        rec = {"book": name, "paper_only": True, "sent_to_broker": False, "tier": TIER, "track_from": ds[0] if ds else None,
               "as_of": ds[-1] if ds else None, "sessions": len(ds), "total_return": round(total - 1, 6) if ds else None,
               "pitches": len(trs), "registered_votes": len(votes), "max_open": B.MAX_OPEN, "cost_per_side": B.COST,
               "note": None if ds else "not in data: no registered vote has been entered yet", "words": WORDS[name]}
        (paper / f"{name}.json").write_text(json.dumps(rec, indent=1))
        (paper / f"{name}.csv").write_text("day,ret\n" + "".join(f"{d},{v:.8f}\n" for d, v in ret.items()))
        (paper / f"{name}_trades.csv").write_text("pitch,symbol,in,out,ret\n" + "".join(f"{t['pitch']},{t['symbol']},{t['in']},{t['out']},{t['ret']}\n" for t in trs))
        out[name] = {k: rec[k] for k in ("as_of", "sessions", "total_return", "pitches", "note")}
    return out


def main() -> dict:
    sys.path.insert(0, str(B.ROOT))
    from abg.config import Settings
    from abg.research_bot.livemirror import live_dir
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    out = build(data, live_dir(data) or data)
    print(json.dumps({"ai_books": out}))
    return out


def selftest() -> None:
    ps = [{"id": "a", "symbol": "AAA", "book": "trend_pullback", "in": "2026-12-30", "entry": 100.0, "out": None, "exit": None},
          {"id": "b", "symbol": "BBB", "book": "trend_pullback", "in": "2026-12-30", "entry": 50.0, "out": None, "exit": None},
          {"id": "c", "symbol": "CCC", "book": "trend_pullback", "in": "2026-12-30", "entry": 10.0, "out": None, "exit": None}]
    bk = books(ps, {"a": 0.10, "b": 0.0, "c": None, "zzz": 0.05})          # b skipped, c no answer; neither is held by the AI
    assert [p["id"] for p in bk["ai_pitch_book"]] == ["a"] and bk["ai_pitch_book"][0]["size"] == 0.10
    assert [p["id"] for p in bk["ai_pitch_twin"]] == ["a", "b", "c"] and {p["size"] for p in bk["ai_pitch_twin"]} == {TWIN}
    close = {"AAA": {"2026-12-30": 110.0}, "BBB": {"2026-12-30": 50.0}, "CCC": {"2026-12-30": 9.0}}
    ai, _ = B.book_returns(bk["ai_pitch_book"], ["2026-12-30"], close)
    tw, _ = B.book_returns(bk["ai_pitch_twin"], ["2026-12-30"], close)
    assert abs(ai["2026-12-30"] - (0.10 * 0.10 - 0.10 * B.COST)) < 1e-12
    assert abs(tw["2026-12-30"] - (TWIN * (0.10 + 0.0 - 0.10) - 3 * TWIN * B.COST)) < 1e-12
    print("paper_ai_book selftest ok")


if __name__ == "__main__":
    selftest() if sys.argv[1:] == ["selftest"] else main()
