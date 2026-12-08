"""Nightly internal paper record for the NQ first-hour follow rule (batch 84 fut_first60_follow, decide at 10:30).

Toluwani, Dec 7 2026 7:05 PM ET: "i approve the nightly pull". Tier: close to goal, not a pass (batch 84: Sharpe 0.89,
alpha t 2.47 under the bar; lost in 2025 and 2026 Q1). Internal paper only: no broker order, no Alpaca account, the kill
switch is not touched, and no search or batch may read these bars (forward paper is the futures exam, docs/29).

Rule = scripts/fut_first30v_batch84.py book_first30(..., "fut_first60_follow") unchanged: at 10:30 ET follow the
09:30-10:29 direction, stop at the other end of that range clipped to 0.3%-1.2% (one tick of slip, gap fills at the
open), exit at the 15:59 close; 2x notional (0.5 NQ contract per $100k), NQ 1 point a side.
Bars: NQ.v.0 ohlcv-1m 09:30-16:00 ET from Databento through paper_tb_validated.session_bars (same cache
~/minute-data/futures_paper/, same priced-first caps of $1 a run and $3 a month shared with that tracker).
Writes <data>/research/paper/fut_first60_follow.json and .csv (day,ret; 0 on a day with no trade).

  python scripts/paper_fut_first60.py run        # from ~/abg-next after 16:20 ET (paper_track calls it)
  python scripts/paper_fut_first60.py check      # key present + free price quote for one session; buys nothing
  python scripts/paper_fut_first60.py selftest   # synthetic, no network
Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fut_first30v_batch84 as B  # noqa: E402  (the registered rule, unchanged)
import paper_tb_validated as V  # noqa: E402  (Databento pull, cache and caps)

BOOK, RULE, TRACK_FROM = "fut_first60_follow", "fut_first60_follow", "2026-12-08"
TIER = "close to goal, not a pass (batch 84, docs/29); forward paper is its exam"


def arrays(b: pd.DataFrame) -> dict:
    """session_bars frame (ET index) -> the minute-array dict the batch engine reads."""
    mm = (b.index.hour * 60 + b.index.minute).values
    return {"mm": mm, "o": b["open"].values.astype(float), "h": b["high"].values.astype(float), "l": b["low"].values.astype(float),
            "c": b["close"].values.astype(float), "v": np.ones(len(b)), "sym": "NQ.v.0"}


def score(bars: dict) -> tuple[dict, list[dict]]:
    """{day: bars frame} -> ({day: net return}, trades)."""
    trades = B.book_first30({pd.Timestamp(d): arrays(b) for d, b in bars.items()}, RULE)
    ret = {str(d): 0.0 for d in bars}
    for t in trades:
        ret[str(t["day"].date())] += float(t["gross"]) - float(t["cost"])
    return ret, trades


def main() -> dict:
    sys.path.insert(0, str(ROOT))
    import httpx

    from abg.config import Settings
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    now = pd.Timestamp.now(tz="America/New_York").tz_localize(None)
    last = now.normalize() if (now.hour, now.minute) >= (16, 20) else now.normalize() - pd.Timedelta(days=1)
    days = [d.date() for d in pd.bdate_range(TRACK_FROM, last)]
    spent_f = V.BARS / "spent.json"
    spent = {**(json.loads(spent_f.read_text()) if spent_f.exists() else {}), "run": 0.0}
    key = V.KEY.read_text().strip() if V.KEY.exists() else ""
    bars, note = {}, None
    with httpx.Client(timeout=120.0) as cl:
        for d in days:
            try:
                b = V.session_bars(d, cl, key, spent) if key else None
            except Exception as e:  # noqa: BLE001  (cap, network or not yet published: retried next night)
                note, b = f"{d}: {type(e).__name__}: {str(e)[:160]}", None
            if b is not None and len(b) >= 300:          # whole sessions only (holidays and half days skipped)
                bars[d] = b
    if spent["run"]:
        V.BARS.mkdir(parents=True, exist_ok=True)
        spent_f.write_text(json.dumps({k: round(v, 4) for k, v in spent.items() if k != "run"}))
    ret, trades = score(bars)
    rec = {"book": BOOK, "name": "NQ first-hour follow (10:30)", "track_from": TRACK_FROM, "tier": TIER, "paper_only": True,
           "sent_to_broker": False, "as_of": max(ret) if ret else None, "sessions": len(ret), "trades": len(trades),
           "wins": sum(t["pts"] > 2 * V.COST for t in trades), "nq_pts_net": round(sum(t["pts"] - 2 * V.COST for t in trades), 2),
           "total_return": round(float(np.prod([1 + x for x in ret.values()]) - 1), 6) if ret else None,
           "last_trades": [{"day": str(t["day"].date()), "side": t["side"], "entry": t["entry"], "exit": t["exit"], "how": t["exit_kind"],
                            "pts_net": round(t["pts"] - 2 * V.COST, 2)} for t in trades[-10:]],
           "bought_usd_this_run": round(spent["run"], 4), "rule": "scripts/fut_first30v_batch84.py fut_first60_follow, 2x notional, 1 pt a side",
           "note": note or ("no Databento key" if not key else None)}
    folder = data / "research" / "paper"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{BOOK}.json").write_text(json.dumps(rec, indent=1, default=str))
    (folder / f"{BOOK}.csv").write_text("day,ret\n" + "".join(f"{k},{v:.8f}\n" for k, v in sorted(ret.items())))
    print(json.dumps({k: rec[k] for k in ("as_of", "sessions", "trades", "nq_pts_net", "total_return", "bought_usd_this_run", "note")}))
    return rec


def check() -> None:
    """Key readable + a free price quote for the last weekday session; never buys or prints the key."""
    import httpx
    key = V.KEY.read_text().strip() if V.KEY.exists() else ""
    d = (pd.Timestamp.now(tz="America/New_York").normalize() - pd.offsets.BDay(1)).date()
    p = {"dataset": "GLBX.MDP3", "symbols": "NQ.v.0", "stype_in": "continuous", "schema": "ohlcv-1m",
         "start": pd.Timestamp(f"{d} 09:30", tz="America/New_York").tz_convert("UTC").isoformat(),
         "end": pd.Timestamp(f"{d} 16:00", tz="America/New_York").tz_convert("UTC").isoformat()}
    out = {"key_present": bool(key), "session": str(d)}
    if key:
        r = httpx.post(V.API + "metadata.get_cost", data=p, auth=(key, ""), timeout=60.0)
        out.update({"http": r.status_code, "quote_usd": float(r.json()) if r.status_code == 200 else None})
    print(json.dumps(out))


def selftest() -> None:
    def day(d: str, drift: float) -> pd.DataFrame:
        idx = pd.date_range(f"{d} 09:30", f"{d} 15:59", freq="min")
        c = 20000.0 + drift * np.arange(len(idx))
        return pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c}, index=idx)
    ret, trades = score({dt.date(2026, 12, 8): day("2026-12-08", 0.5), dt.date(2026, 12, 9): day("2026-12-09", -0.5)})
    assert [t["side"] for t in trades] == [1, -1] and all(t["exit_kind"] == "time" for t in trades), trades
    pts = trades[0]["pts"]                                            # entry 10:30 open, exit 15:59 close: 329 minutes x 0.5
    assert abs(pts - 0.5 * 329) < 1e-9 and abs(ret["2026-12-08"] - 2 * (pts - 2) / trades[0]["entry"]) < 1e-12, (pts, ret)
    short = day("2026-12-10", 0.0)
    short.loc["2026-12-10 10:00":"2026-12-10 10:29", ["open", "high", "low", "close"]] = 19990.0   # first hour falls 10 pts
    ret, trades = score({dt.date(2026, 12, 10): short})               # then flat: short, out at the close, -2 pts of cost
    assert len(trades) == 1 and trades[0]["side"] == -1 and ret["2026-12-10"] < 0, trades
    print("selftest ok")


if __name__ == "__main__":
    {"run": main, "check": check, "selftest": selftest}.get((sys.argv[1:] or ["run"])[0], lambda: sys.exit("usage: run | check | selftest"))()
