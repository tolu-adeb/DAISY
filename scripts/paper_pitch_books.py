"""Pitch watch books: the stock desk's own rule pitches followed forward on paper (his card, Dec 29 2026).

One book per rule (pitch_trend_pullback, pitch_mean_reversion, pitch_xs_momentum, pitch_dual_momentum). Written down
on Dec 29 2026, before any day was scored (docs/29), and never changed from a book's own result:

  which pitches   every BUY or ADD the rule pitched at a close on or after START. Analyst pitches are left out.
  entry, exit     the pitch book's own: in at the open after the signal, out at the price and day the pitch closed
                  (target, stop, time limit or rule exit).
  size            SIZE (10%) of the account per open pitch, at most MAX_OPEN at once, earliest first; the rest is cash at 0%.
  costs           COST (5 bp of the position) going in and again coming out. Assumed, not measured.

WATCH BOOKS, UNTESTED: the pitch rules did not beat SPY after costs in the Dec 2026 alpha study, and the 41 pitches
scored to Dec 29 rest on three names. This is a forward measurement so a record exists to look back on. Never a pass,
nothing is sent to a broker, and no rule reads it.

Reads the live site's pitch book and bars read-only (ABG_LIVE_DATA, default ~/abg-data; this site's own when live's
folder is not here). Writes <data>/research/paper/<book>.json, .csv (day,ret) and _trades.csv (pitch,symbol,in,out,ret).
    python scripts/paper_pitch_books.py            # nightly, from paper_track --futures
    python scripts/paper_pitch_books.py selftest
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START, SIZE, MAX_OPEN, COST = "2026-12-29", 0.10, 10, 0.0005
RULES = ("trend_pullback", "mean_reversion", "xs_momentum", "dual_momentum")
TIER = "watch book: the desk's own pitches followed forward, untested (docs/29); not a pass"


def _ro(path: Path, sql: str, args: tuple = ()) -> list[dict]:
    if not path.is_file():
        return []
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10.0)
    db.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in db.execute(sql, args)]
    finally:
        db.close()


def pitches(src: Path) -> list[dict]:
    """Rule buy pitches from START on, with the pitch book's own entry and close, oldest first."""
    out = []
    for r in _ro(src / "stocks" / "desk.sqlite3", "SELECT * FROM pitch WHERE as_of>=? ORDER BY as_of, id", (START,)):
        d = json.loads(r["data"])
        if r["book"] not in RULES or str(r["rating"] or d.get("rating") or "").upper() not in ("BUY", "ADD"):
            continue
        if not d.get("entry_date") or not d.get("entry_open"):
            continue                                         # pitched, not entered yet
        out.append({"id": r["id"], "symbol": r["symbol"], "book": r["book"], "in": d["entry_date"], "entry": float(d["entry_open"]),
                    "out": r["closed_at"] if r["status"] == "closed" else None,
                    "exit": float(d["close_price"]) if r["status"] == "closed" and d.get("close_price") else None})
    return out


def book_returns(ps: list[dict], days: list[str], close: dict) -> tuple[dict, list[dict]]:
    """Daily returns of one book (``days`` = the market's sessions, ``close[symbol][day]``), and each pitch's own result.
    A pitch may carry its own ``size`` (the AI book). A pitch over the MAX_OPEN limit on its entry day is skipped for good; a day with no bar for a held name counts 0."""
    ret, held, trades = {d: 0.0 for d in days}, [], []
    for d in days:
        held = [p for p in held if not (p["out"] and p["out"] < d)]
        for p in ps:
            if p["in"] == d and len(held) < MAX_OPEN:
                held.append({**p, "last": None, "got": 1.0})
        for p in held:
            px = p["exit"] if p["out"] == d and p["exit"] else (close.get(p["symbol"]) or {}).get(d)
            base = p["entry"] if p["in"] == d else p["last"]
            if px and base:
                r = px / base - 1
                p["last"], p["got"] = px, p["got"] * (1 + r)
                ret[d] += p.get("size", SIZE) * r
            ret[d] -= p.get("size", SIZE) * COST * ((p["in"] == d) + (p["out"] == d))
            if p["out"] == d:
                trades.append({"pitch": p["id"], "symbol": p["symbol"], "in": p["in"], "out": d, "ret": round(p["got"] - 1 - 2 * COST, 6)})
    trades += [{"pitch": p["id"], "symbol": p["symbol"], "in": p["in"], "out": "", "ret": round(p["got"] - 1 - COST, 6)} for p in held if not p["out"] or p["out"] > days[-1]]
    return ret, trades


def build(data: Path, src: Path) -> dict:
    paper = data / "research" / "paper"
    paper.mkdir(parents=True, exist_ok=True)
    ps = pitches(src)
    bars = src / "stocks.sqlite3"
    days = [r["day"][:10] for r in _ro(bars, "SELECT day FROM bars WHERE symbol='SPY' AND day>? ORDER BY day", (START,))]
    close: dict = {}
    for sym in {p["symbol"] for p in ps}:
        close[sym] = {r["day"][:10]: r["close"] for r in _ro(bars, "SELECT day, close FROM bars WHERE symbol=? AND day>? AND close IS NOT NULL", (sym, START))}
    out = {}
    for rule in RULES:
        name = f"pitch_{rule}"
        ret, trs = book_returns([p for p in ps if p["book"] == rule], days, close) if days else ({}, [])
        total = 1.0
        for v in ret.values():
            total *= 1 + v
        rec = {"book": name, "paper_only": True, "sent_to_broker": False, "track_from": days[0] if days else None, "tier": TIER,
               "as_of": days[-1] if days else None, "sessions": len(days), "total_return": round(total - 1, 6) if days else None,
               "pitches": len(trs), "size_per_pitch": SIZE, "max_open": MAX_OPEN, "cost_per_side": COST,
               "source": "the live site's pitch book" if src != data else "this site's pitch book",
               "note": None if days else "not in data: no session after the start date has bars yet",
               "words": f"Every buy the {rule.replace('_', ' ')} rule pitches, 10% of the account each (at most 10), in at the next open and out when the pitch closes."}
        (paper / f"{name}.json").write_text(json.dumps(rec, indent=1))
        (paper / f"{name}.csv").write_text("day,ret\n" + "".join(f"{d},{v:.8f}\n" for d, v in ret.items()))
        (paper / f"{name}_trades.csv").write_text("pitch,symbol,in,out,ret\n" + "".join(f"{t['pitch']},{t['symbol']},{t['in']},{t['out']},{t['ret']}\n" for t in trs))
        out[name] = {k: rec[k] for k in ("as_of", "sessions", "total_return", "pitches", "note")}
    return out


def main() -> dict:
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    from abg.research_bot.livemirror import live_dir
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    out = build(data, live_dir(data) or data)
    print(json.dumps({"pitch_books": out}))
    return out


def selftest() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        (data / "stocks").mkdir()
        db = sqlite3.connect(data / "stocks" / "desk.sqlite3")
        db.execute("CREATE TABLE pitch (id TEXT PRIMARY KEY, symbol TEXT, book TEXT, as_of TEXT, status TEXT, rating TEXT, closed_at TEXT, close_reason TEXT, data TEXT)")
        rows = [("p1", "AAA", "trend_pullback", "2026-12-29", "closed", "BUY", "2026-12-31", "target", {"entry_date": "2026-12-30", "entry_open": 100.0, "close_price": 110.0}),
                ("p2", "BBB", "trend_pullback", "2026-12-30", "active", "BUY", None, None, {"entry_date": "2026-12-31", "entry_open": 50.0}),
                ("p3", "CCC", "trend_pullback", "2026-12-24", "active", "BUY", None, None, {"entry_date": "2026-12-28", "entry_open": 10.0}),     # before START: left out
                ("p4", "DDD", "analyst", "2026-12-29", "active", "BUY", None, None, {"entry_date": "2026-12-30", "entry_open": 10.0}),            # not a rule: left out
                ("p5", "EEE", "mean_reversion", "2026-12-29", "active", "SELL", None, None, {"entry_date": "2026-12-30", "entry_open": 10.0}),    # an exit call: left out
                ("p6", "FFF", "mean_reversion", "2026-12-31", "new", "BUY", None, None, {})]                                                         # not entered yet
        db.executemany("INSERT INTO pitch VALUES (?,?,?,?,?,?,?,?,?)", [(*r[:8], json.dumps(r[8])) for r in rows])
        db.commit(); db.close()
        db = sqlite3.connect(data / "stocks.sqlite3")
        db.execute("CREATE TABLE bars (symbol TEXT, day TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL)")
        px = {"SPY": {"2026-12-29": 1, "2026-12-30": 1, "2026-12-31": 1, "2027-01-04": 1},
              "AAA": {"2026-12-30": 102.0, "2026-12-31": 111.0, "2027-01-04": 120.0}, "BBB": {"2026-12-31": 49.0, "2027-01-04": 49.98}}
        db.executemany("INSERT INTO bars VALUES (?,?,?,?,?,?,?)", [(s, d, c, c, c, c, 1) for s, m in px.items() for d, c in m.items()])
        db.commit(); db.close()
        out = build(data, data)
        tp = out["pitch_trend_pullback"]
        assert tp["sessions"] == 3 and tp["as_of"] == "2027-01-04" and tp["pitches"] == 2, tp
        got = {ln.split(",")[0]: float(ln.split(",")[1]) for ln in (data / "research" / "paper" / "pitch_trend_pullback.csv").read_text().splitlines()[1:]}
        want = {"2026-12-30": SIZE * 0.02 - SIZE * COST,                                             # AAA in at 100, closes 102
                "2026-12-31": SIZE * (110 / 102 - 1) - SIZE * COST + SIZE * (49 / 50 - 1) - SIZE * COST,   # AAA out at its 110 close price, not the 111 bar; BBB in
                "2027-01-04": SIZE * (49.98 / 49 - 1)}                                                 # AAA gone; BBB still held
        assert all(abs(got[d] - want[d]) < 1e-7 for d in want) and len(got) == 3, (got, want)
        tr = (data / "research" / "paper" / "pitch_trend_pullback_trades.csv").read_text().splitlines()
        assert tr[1] == f"p1,AAA,2026-12-30,2026-12-31,{round(1.10 - 1 - 2 * COST, 6)}", tr
        assert out["pitch_mean_reversion"]["pitches"] == 0 and out["pitch_mean_reversion"]["total_return"] == 0.0
        ps = [{"id": f"x{i}", "symbol": f"S{i}", "book": "xs_momentum", "in": "2026-12-30", "entry": 1.0, "out": None, "exit": None} for i in range(12)]
        r, t = book_returns(ps, ["2026-12-30"], {f"S{i}": {"2026-12-30": 1.1} for i in range(12)})
        assert len(t) == MAX_OPEN and abs(r["2026-12-30"] - MAX_OPEN * SIZE * (0.1 - COST)) < 1e-9, (r, len(t))     # the 11th and 12th are skipped
    print("selftest ok")


if __name__ == "__main__":
    selftest() if sys.argv[1:] == ["selftest"] else main()
