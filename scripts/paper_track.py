"""Forward paper track of tlt_month_end (docs/29; Toluwani's yes, Dec 4 2026). Paper only: no orders, no desk change.

The rule is frozen exactly as batch 3 tested it: hold TLT over the last five trading days of each month (in at the
close six trading days before the month's end, out at the month's last close), 2 bps a side, cash in T-bills
otherwise. The record scores only sessions from TRACK_FROM (2026-12-01), after the rule was frozen, so the sealed
holdout (2025-07-01 to 2026-11-30) is not read. Every run rebuilds the record from Alpaca bars, so it can be run any
day, or weekly by the strategy lab; nothing needs to run at a fixed time.

  cd ~/abg-next && .venv/bin/python scripts/paper_track.py        # prints the plan and the record so far

Writes <data>/research/paper/tlt_month_end.json. Research, not advice.

Kill band (set now, before any record exists): after 12 months, the book is flagged if its Sharpe is below
0.64 - 2 x 1.0 (its 10-year back-test value minus two one-year standard errors), or at any time if a holding period
loses more than 8% (worse than any month-end window in 2002-2025H1 by a wide margin; to be checked, not assumed).
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TRACK_FROM = "2026-12-01"
RULE = {"book": "tlt_month_end", "asset": "TLT", "last_days": 5, "bps_side": 2.0, "frozen": "2026-12-04",
        "kill": {"after_months": 12, "min_sharpe": -1.36, "max_window_loss": -0.08}}


def calendar(cl, ah: dict, start: str, end: str) -> list[str]:
    r = cl.get("https://paper-api.alpaca.markets/v2/calendar", params={"start": start, "end": end}, headers=ah)
    r.raise_for_status()
    return [d["date"] for d in r.json()]


def bars(cl, ah: dict, sym: str, start: str) -> pd.Series:
    out, token = {}, None
    while True:
        p = {"symbols": sym, "timeframe": "1Day", "start": start, "adjustment": "all", "feed": "sip", "limit": 10000}
        r = cl.get("https://data.alpaca.markets/v2/stocks/bars", params={**p, **({"page_token": token} if token else {})}, headers=ah)
        r.raise_for_status()
        j = r.json()
        for b in (j.get("bars") or {}).get(sym, []):
            out[b["t"][:10]] = b["c"]
        token = j.get("next_page_token")
        if not token:
            break
    s = pd.Series(out, dtype=float).sort_index()
    s.index = pd.to_datetime(s.index)
    return s


def plan(days: list[str]) -> list[dict]:
    """Each month's window from the exchange calendar: entry close and the held sessions."""
    cal = pd.DatetimeIndex(pd.to_datetime(days))
    out = []
    for per, grp in pd.Series(cal, index=cal).groupby(cal.to_period("M")):
        g = list(grp.index)
        if len(g) <= RULE["last_days"]:
            continue
        out.append({"month": str(per), "entry_close": str(g[-RULE["last_days"] - 1].date()),
                    "held": [str(d.date()) for d in g[-RULE["last_days"]:]], "exit_close": str(g[-1].date())})
    return out


def record(px: pd.Series, windows: list[dict], rf_pa: pd.Series) -> dict:
    rows = []
    for w in windows:
        need = [w["entry_close"]] + w["held"]
        if not all(pd.Timestamp(d) in px.index for d in need):
            if len(px) and any(pd.Timestamp(d) <= px.index[-1] for d in need):
                rows.append({**w, "status": "in progress"})
            continue
        gross = float(px[pd.Timestamp(w["exit_close"])] / px[pd.Timestamp(w["entry_close"])] - 1)
        net = (1 + gross) * (1 - RULE["bps_side"] / 1e4) ** 2 - 1
        rows.append({"month": w["month"], "entry_close": w["entry_close"], "exit_close": w["exit_close"], "status": "done",
                     "tlt_return": round(gross, 5), "book_return_net": round(net, 5)})
    done = [r for r in rows if r["status"] == "done"]
    # daily book series: TLT on held days, T-bills otherwise, from TRACK_FROM
    idx = px.index[px.index >= pd.Timestamp(TRACK_FROM)]
    rf = rf_pa.reindex(idx).ffill().fillna(0.0) / 252
    held = {pd.Timestamp(d) for w in windows for d in w["held"]}
    r = px.pct_change().reindex(idx).fillna(0.0)
    book = pd.Series([r[d] if d in held else rf[d] for d in idx], index=idx)
    for w in done:
        book[pd.Timestamp(w["exit_close"])] -= 2 * RULE["bps_side"] / 1e4
    ex = book - rf
    sh = float(ex.mean() / ex.std() * math.sqrt(252)) if len(ex) > 20 and ex.std() > 0 else None
    yrs = len(idx) / 252
    flags = []
    if any(w["book_return_net"] < RULE["kill"]["max_window_loss"] for w in done):
        flags.append("a holding window lost more than 8%")
    if len(done) >= RULE["kill"]["after_months"] and sh is not None and sh < RULE["kill"]["min_sharpe"]:
        flags.append("12-month Sharpe under the kill band")
    return {"windows": rows, "sessions": int(len(idx)), "total_return": round(float((1 + book).prod() - 1), 5),
            "sharpe_so_far": None if sh is None else round(sh, 2),
            "sharpe_std_error": None if not yrs else round(math.sqrt((1 + (sh or 0) ** 2 / 2) / max(yrs, 1e-9)), 2),
            "note": "a Sharpe over a few months says almost nothing; the kill band is the check that matters",
            "flags": flags, "status": "kill band hit" if flags else "ok"}


def main() -> None:
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "scripts"))
    import httpx
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    today = dt.date.today()
    start = (pd.Timestamp(TRACK_FROM) - pd.Timedelta(days=14)).date().isoformat()   # the entry close may fall in the prior month's end
    with httpx.Client(timeout=60.0) as cl:
        days = calendar(cl, ah, TRACK_FROM, (today + dt.timedelta(days=62)).isoformat())
        px = bars(cl, ah, RULE["asset"], start)
    windows = [w for w in plan(days) if w["held"][0] >= TRACK_FROM]
    rf = tbill(data / "research" / "dtb3.csv")
    rec = record(px, windows, rf)
    upcoming = [w for w in windows if w["exit_close"] >= today.isoformat()][:2]
    out = {"rule": RULE, "track_from": TRACK_FROM, "as_of": today.isoformat(), "last_bar": str(px.index[-1].date()) if len(px) else None,
           "next_windows": upcoming, **rec}
    folder = data / "research" / "paper"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "tlt_month_end.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out))


if __name__ == "__main__":
    main()
