"""Fast sleeve forward paper test (his yes, Dec 23 2026; registered in docs/29 before any result; paper only).

One book, fast_sleeve_r05, that sizes each trade of three fast rules by what the trade risks, not by the account:
every trade risks 0.5% of the account, so a day's return is 0.005 x the sum of that day's results in R.

  nq_1030     NQ 10:30 follow (fut_first60_follow's paper file). The rule has no stop, so 1R is the average losing
              day of its own back-test from 2020 on, read once and frozen in the book's json.
  day_rule    the Day desk's long rule (noise_lev_long), closed trades as the live watcher logged them (r, after costs).
  bot_signal  the bot's validated signals (tb_validated's csv, r_net after costs); empty until an export is uploaded.

UNTESTED: the parts were picked with hindsight, the day rule failed its sealed exam, and no back-test of this sizing
exists. It is a forward measurement, never a pass, and nothing is sent to a broker. Days are the NQ file's days, so
the book ends on the last day futures reported and later trades wait for it.
Writes <data>/research/paper/fast_sleeve_r05.json, .csv (day,ret) and _trades.csv (day,part,r).
    python scripts/paper_fast_sleeve.py            # nightly, from paper_track --futures
    python scripts/paper_fast_sleeve.py selftest
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOOK, RISK, START = "fast_sleeve_r05", 0.005, "2026-12-24"
NQ, DAY_RULE, BOT = "fut_first60_follow", "noise_lev_long", "tb_validated"
TIER = "untested forward paper test of sizing by risk per trade (docs/29); not a pass"


def _rows(f: Path) -> list[dict]:
    if not f.exists():
        return []
    with f.open() as fh:
        return list(csv.DictReader(fh))


def _num(x) -> float | None:
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def trades(data: Path, unit: float | None) -> tuple[list[str], list[dict]]:
    """The calendar (NQ file's days from START) and every part's trades on it, oldest first."""
    paper = data / "research" / "paper"
    nq = [(r["day"], _num(r.get("ret"))) for r in _rows(paper / f"{NQ}.csv") if r.get("day", "") >= START]
    days = [d for d, _ in nq]
    out = [{"day": d, "part": "nq_1030", "r": x / unit} for d, x in nq if unit and x]
    sig = data / "research" / "live_signals" / "signals.jsonl"
    for line in sig.read_text().splitlines() if sig.exists() else []:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("event") == "closed" and e.get("strategy") == DAY_RULE and _num(e.get("r")) is not None:
            out.append({"day": str(e.get("day"))[:10], "part": "day_rule", "r": float(e["r"])})
    out += [{"day": str(r.get("day"))[:10], "part": "bot_signal", "r": _num(r["r_net"])} for r in _rows(paper / f"{BOT}.csv")
            if r.get("status") == "ok" and _num(r.get("r_net")) is not None]
    keep = set(days)
    return days, sorted((t for t in out if t["day"] in keep), key=lambda t: t["day"])


def build(data: Path) -> dict:
    sys.path.insert(0, str(ROOT))
    from abg.research_bot.paper_desk import backtest_stats
    paper = data / "research" / "paper"
    paper.mkdir(parents=True, exist_ok=True)
    jf = paper / f"{BOOK}.json"
    old = json.loads(jf.read_text()) if jf.exists() else {}
    unit = old.get("nq_unit")
    if not unit:                                             # frozen on the first run that finds the back-test
        st = backtest_stats(data, NQ)
        unit = round(-st[2], 6) if st and st[2] else None
    days, trs = trades(data, unit)
    ret = {d: RISK * sum(t["r"] for t in trs if t["day"] == d) for d in days}
    total = 1.0
    for v in ret.values():
        total *= 1 + v
    rec = {"book": BOOK, "paper_only": True, "sent_to_broker": False, "track_from": START, "tier": TIER,
           "as_of": days[-1] if days else None, "sessions": len(days), "total_return": round(total - 1, 6) if days else None,
           "risk_per_trade": RISK, "nq_unit": unit, "trades": {p: sum(t["part"] == p for t in trs) for p in ("nq_1030", "day_rule", "bot_signal")},
           "note": None if unit else "not in data: no back-test file for the NQ rule, so its trades are left out",
           "words": "NQ 10:30 follow, the Day desk's long rule and the bot's validated signals, each trade risking 0.5% of the account."}
    jf.write_text(json.dumps(rec, indent=1))
    (paper / f"{BOOK}.csv").write_text("day,ret\n" + "".join(f"{d},{v:.8f}\n" for d, v in ret.items()))
    (paper / f"{BOOK}_trades.csv").write_text("day,part,r\n" + "".join(f"{t['day']},{t['part']},{t['r']:.4f}\n" for t in trs))
    return rec


def main() -> dict:
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    rec = build(data)
    print(json.dumps({BOOK: {k: rec[k] for k in ("as_of", "sessions", "total_return", "trades", "note")}}))
    return rec


def selftest() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)
        paper, books, live = data / "research" / "paper", data / "research" / "books", data / "research" / "live_signals"
        for p in (paper, books, live):
            p.mkdir(parents=True)
        (books / "batch84_fut_first60_follow.csv").write_text("day,ret\n" + "".join(f"2021-01-{i:02d},{'-0.004' if i % 2 else '0.006'}\n" for i in range(1, 29))
                                                              + "".join(f"2021-03-{i:02d},{'-0.004' if i % 2 else '0.006'}\n" for i in range(1, 29))
                                                              + "".join(f"2021-05-{i:02d},{'-0.004' if i % 2 else '0.006'}\n" for i in range(1, 29)))
        (paper / f"{NQ}.csv").write_text("day,ret,nq_ret\n2026-12-23,0.01,\n2026-12-24,0.008,\n2026-12-28,0.00000000,\n2026-12-29,-0.004,\n")
        (live / "signals.jsonl").write_text("\n".join(json.dumps(e) for e in [
            {"event": "opened", "day": "2026-12-24", "strategy": DAY_RULE},
            {"event": "closed", "day": "2026-12-24", "strategy": DAY_RULE, "r": -1.0},
            {"event": "closed", "day": "2026-12-24", "strategy": "noise_day4_both", "r": 5.0},      # another rule: left out
            {"event": "closed", "day": "2026-12-30", "strategy": DAY_RULE, "r": 2.0}]) + "\nnot json\n")   # after the NQ file ends: waits
        (paper / f"{BOT}.csv").write_text("ts,day,status,r_net\nx,2026-12-28,ok,0.5\nx,2026-12-28,no bars,\nx,2026-12-22,ok,3\n")
        rec = build(data)
        assert rec["nq_unit"] == 0.004 and rec["sessions"] == 3 and rec["as_of"] == "2026-12-29", rec
        assert rec["trades"] == {"nq_1030": 2, "day_rule": 1, "bot_signal": 1}, rec
        got = {r["day"]: float(r["ret"]) for r in _rows(paper / f"{BOOK}.csv")}
        assert got == {"2026-12-24": 0.005, "2026-12-28": 0.0025, "2026-12-29": -0.005}, got       # (2R - 1R), 0.5R, -1R at 0.5% each
        assert abs(rec["total_return"] - (1.005 * 1.0025 * 0.995 - 1)) < 1e-6
        (books / "batch84_fut_first60_follow.csv").unlink()                                          # the unit stays frozen
        assert build(data)["nq_unit"] == 0.004
        (paper / f"{BOOK}.json").unlink()
        rec = build(data)                                                                            # no back-test: NQ trades left out, said so
        assert rec["nq_unit"] is None and rec["trades"]["nq_1030"] == 0 and rec["note"], rec
    print("selftest ok")


if __name__ == "__main__":
    selftest() if sys.argv[1:] == ["selftest"] else main()
