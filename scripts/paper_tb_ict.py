"""Nightly internal paper record for TB-ICT (lab request c4ddb74b2d), put on paper by the owner's choice ahead of its test.

Toluwani, Dec 7 2026: "still add it to papertrading I veto". Tier: owner veto, untested, not a pass. Internal paper only:
no broker order, no Alpaca account, and the kill switch is not touched.

Each run fetches QQQ 1-minute regular-session bars from Alpaca (from 30 calendar days before the first tracked day to
the last finished session) and replays the registered rule exactly as batch 77 tests it (scripts/tb_ict_batch77.py
run_rule: limit fills only on a 1-tick trade-through, a bar touching stop and target counts as the stop, 1 bp a side,
0.5% of equity risked a trade). The rule is causal, so recomputing every tracked day each night gives the same rows;
the csv is rewritten whole (day,ret: the day's sum of gross minus cost, 0 on a day with no trade).
Writes <data>/research/paper/tb_ict.json and tb_ict.csv. Run after 16:20 ET (paper_track calls it at its end).
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
NY = ZoneInfo("America/New_York")
BOOK, TRACK_FROM = "tb_ict", "2026-12-07"
TIER = "owner veto: untested, not a pass (lab request c4ddb74b2d; back-test batch 77 runs separately)"


def minute_days(cl, ah: dict, start: str, end: str) -> dict:
    """{date: (minute_of_day, open, high, low, close)} for QQQ's regular session, 09:30-15:59 ET."""
    rows, token = [], None
    while True:
        p = {"symbols": "QQQ", "timeframe": "1Min", "start": start, "end": end, "adjustment": "raw", "feed": "sip", "limit": 10000}
        r = cl.get("https://data.alpaca.markets/v2/stocks/bars", params={**p, **({"page_token": token} if token else {})}, headers=ah)
        r.raise_for_status()
        j = r.json()
        rows += (j.get("bars") or {}).get("QQQ") or []
        token = j.get("next_page_token")
        if not token:
            break
    by: dict = {}
    for b in rows:
        t = dt.datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(NY)
        m = t.hour * 60 + t.minute
        if 570 <= m < 960:
            by.setdefault(t.date(), []).append((m, b["o"], b["h"], b["l"], b["c"]))
    out = {}
    import pandas as pd
    for d, xs in sorted(by.items()):
        a = np.array(sorted(xs), dtype=float)
        out[pd.Timestamp(d)] = (a[:, 0].astype(int), a[:, 1], a[:, 2], a[:, 3], a[:, 4])
    return out


def main() -> dict:
    sys.path.insert(0, str(ROOT))
    import httpx
    import tb_ict_batch77 as B
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    now = dt.datetime.now(NY)
    last = now.date() if (now.hour, now.minute) >= (16, 20) else now.date() - dt.timedelta(days=1)   # finished sessions only
    start = (dt.date.fromisoformat(TRACK_FROM) - dt.timedelta(days=30)).isoformat()
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    with httpx.Client(timeout=60.0) as cl:
        end = min(dt.datetime.combine(last + dt.timedelta(days=1), dt.time(), dt.timezone.utc),
                  dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=16))   # SIP on our plan refuses the last 15 min (403)
        days = minute_days(cl, ah, start + "T00:00:00Z", end.strftime("%Y-%m-%dT%H:%M:%SZ"))
    days = {d: v for d, v in days.items() if d.date() <= last and len(v[0]) >= 300}       # whole sessions only
    trades = B.run_rule(days, 0.01, B.cost_fn(B.SPEC["books"]["tb_ict_qqq"]))
    ret = {d.date().isoformat(): 0.0 for d in days if d.date().isoformat() >= TRACK_FROM}
    for t in trades:
        k = str(t["day"])[:10]
        if k in ret:
            ret[k] += float(t["gross"]) - float(t["cost"])
    folder = data / "research" / "paper"
    folder.mkdir(parents=True, exist_ok=True)
    tracked = [t for t in trades if str(t["day"])[:10] >= TRACK_FROM]
    rec = {"book": BOOK, "name": "TB-ICT", "track_from": TRACK_FROM, "tier": TIER, "paper_only": True, "sent_to_broker": False,
           "as_of": max(ret) if ret else None, "sessions": len(ret), "trades": len(tracked),
           "total_return": round(float(np.prod([1 + x for x in ret.values()]) - 1), 6) if ret else None,
           "rule": "scripts/tb_ict_batch77.py RULE on QQQ 1-minute bars (Alpaca SIP), 1 bp a side", "status": "ok" if days else "data fetch failed"}
    (folder / f"{BOOK}.json").write_text(json.dumps(rec, indent=1, default=str))
    if ret:
        (folder / f"{BOOK}.csv").write_text("day,ret\n" + "".join(f"{k},{v:.8f}\n" for k, v in sorted(ret.items())))
    print(json.dumps({k: rec[k] for k in ("as_of", "sessions", "trades", "total_return", "status")}))
    return rec


if __name__ == "__main__":
    main()
