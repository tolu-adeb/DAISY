"""Forward paper track of the kept books (docs/29; Toluwani's yes, Dec 4 2026). Paper only: no orders, no desk change.

Tracked, each frozen exactly as its batch tested it:
  tlt_month_end    batch 3: TLT held the last five trading days of each month, 2 bps a side, T-bills otherwise
  rebal_flow_ls    batch 5: SPY vs TLT month to date on the close 7 days before the end decides long TLT / short SPY
                   (SPY ahead) or the reverse over the last five days, 1x each leg
  blend_flow_long  batch 5: SPY + the two books above, inverse trailing-12-month volatility, scaled to 10% expected
                   volatility, gross capped at 2x, set at each month end, traded on the next close
                   (Toluwani: "keep this strategy", Sharpe 1.0 as the soft lower bound)

The record scores only sessions from TRACK_FROM (2026-12-01). The blend's weights need the books' last 12 months of
returns, so bars from about November 2025 are read to SIZE the blend; none of those days is scored or printed, and
the holdout's result stays sealed. Every run rebuilds the record from Alpaca bars, so it can run on any day.

  cd ~/abg-next && .venv/bin/python scripts/paper_track.py

Writes <data>/research/paper/<book>.json for each book (tlt_month_end.json, rebal_flow_ls.json, blend_flow_long.json)
and <data>/research/paper/<book>.csv (daily returns from TRACK_FROM). Research, not advice.

Kill bands (set before any record exists), checked after 12 months unless stated:
  each book: flagged if its Sharpe is below its 10-year back-test value minus 2 one-year standard errors
             (tlt_month_end 0.64, rebal_flow_ls 0.69, blend_flow_long 1.14; one-year standard error about 1.0)
  any time:  a single month-end window losing more than 8% (books), or the blend falling 15% from its peak
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import SPEC as B3, blend, calendar_book, month_pos  # noqa: E402
from flow_batch5 import SPEC as B5, flow_weights, held_book  # noqa: E402

TRACK_FROM = "2026-12-01"
SIZE_FROM = "2025-11-01"
BACKTEST_10Y = {"tlt_month_end": 0.64, "rebal_flow_ls": 0.69, "blend_flow_long": 1.14}
KILL = {"after_months": 12, "se_1y": 1.0, "max_window_loss": -0.08, "blend_max_dd": -0.15}


def calendar(cl, ah: dict, start: str, end: str) -> pd.DatetimeIndex:
    r = cl.get("https://paper-api.alpaca.markets/v2/calendar", params={"start": start, "end": end}, headers=ah)
    r.raise_for_status()
    return pd.DatetimeIndex(pd.to_datetime([d["date"] for d in r.json()]))


def bars(cl, ah: dict, syms: list[str], start: str) -> pd.DataFrame:
    out, token = {}, None
    while True:
        p = {"symbols": ",".join(syms), "timeframe": "1Day", "start": start, "adjustment": "all", "feed": "sip", "limit": 10000}
        r = cl.get("https://data.alpaca.markets/v2/stocks/bars", params={**p, **({"page_token": token} if token else {})}, headers=ah)
        r.raise_for_status()
        j = r.json()
        for sym, rows in (j.get("bars") or {}).items():
            for b in rows:
                out.setdefault(sym, {})[b["t"][:10]] = b["c"]
        token = j.get("next_page_token")
        if not token:
            break
    df = pd.DataFrame(out).sort_index()
    df.index = pd.to_datetime(df.index)
    return df


def books(close: pd.DataFrame, rf_daily: pd.Series) -> pd.DataFrame:
    """Daily returns of the three kept books on ``close`` (index = exchange calendar; future days NaN)."""
    ret = close.pct_change(fill_method=None)
    _, e_pos = month_pos(close.index)
    tme = calendar_book(ret["TLT"], e_pos < B3["books"]["tlt_month_end"]["last_days"], rf_daily, B3["bps"]["TLT"])
    tme = tme.where(ret["TLT"].notna())
    W = flow_weights(close[["SPY", "TLT"]], B5["books"]["rebal_flow_ls"])
    flow = held_book(ret[["SPY", "TLT"]], W, rf_daily, B5["bps"], B5["borrow_pa"])
    bk = pd.DataFrame({"SPY": ret["SPY"], "tlt_month_end": tme, "rebal_flow_ls": flow})
    last = close.dropna(how="all").index[-1]
    bl = blend(bk.loc[:last], rf_daily.loc[:last], B3["blend"])
    bk = bk.loc[:last].assign(blend_flow_long=bl["ret"])
    return bk, bl, W


def score(r: pd.Series, rf: pd.Series, name: str) -> dict:
    r = r.dropna()
    if r.empty:
        return {"sessions": 0, "note": "no sessions yet"}
    ex = r - rf.reindex(r.index).fillna(0.0)
    eq = (1 + r).cumprod()
    sh = float(ex.mean() / ex.std() * math.sqrt(252)) if len(r) > 20 and ex.std() > 0 else None
    yrs = len(r) / 252
    months = r.index.to_period("M").nunique()
    flags = []
    if name == "blend_flow_long" and float((eq / eq.cummax() - 1).min()) < KILL["blend_max_dd"]:
        flags.append("blend fell more than 15% from its peak")
    if months >= KILL["after_months"] and sh is not None and sh < BACKTEST_10Y[name] - 2 * KILL["se_1y"]:
        flags.append("12-month Sharpe under the kill band")
    return {"sessions": int(len(r)), "from": str(r.index[0].date()), "to": str(r.index[-1].date()),
            "total_return": round(float(eq.iloc[-1] - 1), 5), "sharpe_so_far": None if sh is None else round(sh, 2),
            "sharpe_std_error": round(math.sqrt((1 + (sh or 0) ** 2 / 2) / yrs), 2),
            "max_drawdown": round(float((eq / eq.cummax() - 1).min()), 4), "backtest_10y_sharpe": BACKTEST_10Y[name],
            "flags": flags, "status": "kill band hit" if flags else "ok",
            "note": "a Sharpe over a few months says almost nothing; the kill band is the check that matters"}


def windows(close: pd.DataFrame, W: pd.DataFrame, today: pd.Timestamp) -> dict:
    """Month-end windows from TRACK_FROM: entry close, held days, and each book's return per window once done."""
    out = []
    _, e_pos = month_pos(close.index)
    per = close.index.to_period("M")
    for p in sorted(set(per)):
        days = close.index[per == p]
        if days[-1] < pd.Timestamp(TRACK_FROM) or len(days) < 7:
            continue
        held = days[-5:]
        entry = days[-6]
        w = W.loc[held[0]]
        side = "not set yet" if (w == 0).all() else ("long TLT / short SPY" if w["TLT"] > 0 else "long SPY / short TLT")
        row = {"month": str(p), "signal_close": str(days[-7].date()), "entry_close": str(entry.date()),
               "exit_close": str(days[-1].date()), "rebal_flow_side": side}
        if held[-1] <= today and close.loc[[entry, held[-1]]].notna().all().all():
            row["tlt_window_return"] = round(float(close.at[held[-1], "TLT"] / close.at[entry, "TLT"] - 1), 5)
            row["status"] = "done"
        else:
            row["status"] = "upcoming" if entry > today else "in progress"
        out.append(row)
    return out


def main() -> None:
    sys.path.insert(0, str(ROOT))
    import httpx
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    today = pd.Timestamp(dt.date.today())
    with httpx.Client(timeout=60.0) as cl:
        cal = calendar(cl, ah, SIZE_FROM, (today + pd.Timedelta(days=62)).date().isoformat())
        px = bars(cl, ah, ["SPY", "TLT"], SIZE_FROM)
    month_end = cal[cal.to_period("M") <= (today + pd.offsets.MonthEnd(1)).to_period("M")]
    close = px.reindex(month_end)                          # future sessions NaN, so month positions are right
    rf = (tbill(data / "research" / "dtb3.csv").reindex(close.index).ffill().fillna(0.0) / 252)
    bk, bl, W = books(close, rf)
    track = bk[bk.index >= pd.Timestamp(TRACK_FROM)]
    folder = data / "research" / "paper"
    folder.mkdir(parents=True, exist_ok=True)
    win = windows(close, W, today)
    summary = {}
    for name in ("tlt_month_end", "rebal_flow_ls", "blend_flow_long"):
        rec = {"book": name, "paper_only": True, "track_from": TRACK_FROM, "as_of": str(today.date()),
               "last_bar": str(px.index[-1].date()) if len(px) else None, **score(track[name], rf, name),
               "windows": win if name != "blend_flow_long" else None}
        if name == "blend_flow_long":
            rec["parts"] = ["SPY", "tlt_month_end", "rebal_flow_ls"]
            rec["gross_now"] = round(float(bl["gross"].iloc[-1]), 3) if len(bl) else None
        (folder / f"{name}.json").write_text(json.dumps(rec, indent=1, default=str))
        track[name].dropna().rename("ret").to_csv(folder / f"{name}.csv", header=True)
        summary[name] = {k: rec.get(k) for k in ("sessions", "total_return", "sharpe_so_far", "max_drawdown", "status")}
    print(json.dumps({"as_of": str(today.date()), "last_bar": str(px.index[-1].date()) if len(px) else None,
                      "books": summary, "next_windows": [w for w in win if w["status"] != "done"][:2]}, default=str))


if __name__ == "__main__":
    main()
