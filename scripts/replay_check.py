"""Nightly replay check (Toluwani's yes, Dec 23 2026, live entry card). REPORT ONLY, 0 trials, display only.

After the close, the day's stored 1-minute prices (unadjusted, as the live feed) go through the real live day watcher
one minute at a time (live_entry_report.replay), and its entries are set beside what the live loop logged that day in
research/live_signals/signals.jsonl. An entry is the same when the ETF, the check time and the side agree. The result is
kept per day in research/paper/replay_check.json (last 60 sessions) and shown on the Paper tab. Nothing is scored or
changed by it; a mismatch is a thing to look at, not a verdict.

  cd ~/abg-next && .venv/bin/python scripts/replay_check.py 2026-12-24 | selftest
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import live_entry_report as L  # noqa: E402

KEEP = 60


def entries(rows: list[dict], day: str, strategy: str | None = None) -> set[tuple]:
    return {(r["signal_on"], r["check"], r["side"]) for r in rows
            if r.get("event") == "open" and r.get("day") == day and (strategy is None or r.get("strategy") == strategy)}


def compare(minutes: dict, live: list[dict], day: str) -> dict:
    """Per day book: entries the live log and the replay share, and the ones only one of them has."""
    from abg.research_bot import noise_live as NL
    out = {}
    for wb, name in L.WATCH.items():
        need = NL.BOOKS[wb].get("exec", NL.SPEC["exec"])
        r, rows = L.replay({x: minutes[x] for x in [*need, *need.values()]}, [day], wb, 0)
        a, b = entries(live, day, name), entries(rows, day)
        out[name] = {"live": len(a), "replay": len(b), "same": len(a & b), "only_live": sorted(map(list, a - b)), "only_replay": sorted(map(list, b - a)),
                     "replay_return_pct": round(float(r.iloc[0]) * 100, 3)}
    return out


def store(path: Path, day: str, rec: dict) -> dict:
    days = json.loads(path.read_text()).get("days", {}) if path.exists() else {}
    days[day] = rec
    days = {d: days[d] for d in sorted(days)[-KEEP:]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"days": days}, indent=1))
    return rec


def check(s, data: Path, day: str) -> dict:
    import httpx
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    # SIP on our plan refuses the last 15 minutes (403), so never ask past now - 16 min (as paper_track.fetch_pool)
    end = min(pd.Timestamp(day + "T23:59:59Z"), pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=16)).strftime("%Y-%m-%dT%H:%M:%SZ")
    a, minutes = str((pd.Timestamp(day) - pd.Timedelta(days=45)).date()), {}
    with httpx.Client(timeout=120.0) as cl:
        for sym in L.symbols():
            parts = [L.rth(pd.DataFrame(bars.get(sym) or [])) for bars in L._pages(cl, ah, {"symbols": sym, "timeframe": "1Min", "start": a, "end": end}, "raw")]
            minutes[sym] = L.grid(pd.concat(parts).sort_index())
            if str(minutes[sym].index[-1].date()) != day:
                return {"skipped": f"{sym}: no minutes for {day} yet"}
    live = L.log_rows(data / "research" / "live_signals" / "signals.jsonl")
    return store(data / "research" / "paper" / "replay_check.json", day, compare(minutes, live, day))


def selftest() -> None:
    import tempfile
    import numpy as np
    rng = np.random.default_rng(3)
    days = pd.bdate_range("2026-03-02", periods=24)
    t = np.concatenate([pd.date_range(d + pd.Timedelta(minutes=570), periods=390, freq="min") for d in days])
    minutes = {}
    for i, sym in enumerate(L.symbols()):
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.0012, len(t)) + 0.00002 * (-1) ** i))
        minutes[sym] = L.grid(pd.DataFrame({"o": c, "h": c * 1.0002, "l": c * 0.9998, "c": c, "v": 1000.0}, index=pd.DatetimeIndex(t)))
    day = str(days[-1].date())
    _, rows = L.replay({x: minutes[x] for x in ("SPY", "QQQ", "UPRO", "TQQQ")}, [day], "long", 0)
    mine = [{**r, "strategy": "noise_lev_long"} for r in rows]
    assert entries(mine, day), "the made-up day must trade, or the check proves nothing"
    same = compare(minutes, mine, day)["noise_lev_long"]
    assert same["live"] == same["replay"] == same["same"] > 0 and not same["only_live"] and not same["only_replay"]
    first = min(r["check"] for r in mine if r["event"] == "open")
    moved = [{**r, "check": "15:30"} if r["event"] == "open" and r["check"] == first else r for r in mine]
    off = compare(minutes, moved, day)["noise_lev_long"]
    assert off["same"] == same["same"] - sum(r["event"] == "open" and r["check"] == first for r in mine) and off["only_live"] and off["only_replay"]
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "x" / "replay_check.json"
        for k in range(KEEP + 3):
            store(p, str((pd.Timestamp("2026-01-01") + pd.Timedelta(days=k)).date()), {"k": k})
        kept = json.loads(p.read_text())["days"]
        assert len(kept) == KEEP and min(kept) == "2026-01-04"
    print("selftest ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        selftest()
    elif len(sys.argv) == 2:
        sys.path.insert(0, str(ROOT))
        from abg.config import Settings
        s = Settings()
        data = Path(s.data_dir).expanduser().resolve()
        if data.name == "abg-data":
            sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
        print(json.dumps(check(s, data, sys.argv[1])))
    else:
        sys.exit("usage: python scripts/replay_check.py YYYY-MM-DD | selftest")
