"""Forward paper track of the kept books (docs/29; Toluwani's yes, Dec 4 2026). Paper only: no orders, no desk change.

Tracked, each frozen exactly as its batch tested it:
  tlt_month_end    batch 3: TLT held the last five trading days of each month, 2 bps a side, T-bills otherwise
  rebal_flow_ls    batch 5: SPY vs TLT month to date on the close 7 days before the end decides long TLT / short SPY
                   (SPY ahead) or the reverse over the last five days, 1x each leg
  blend_flow_long  batch 5: SPY + the two books above, inverse trailing-12-month volatility, scaled to 10% expected
                   volatility, gross capped at 2x, set at each month end, traded on the next close
                   (Toluwani: "keep this strategy", Sharpe 1.0 as the soft lower bound)
  resid_rev_weekly_x, resid_mom_monthly_x, blend_v6
                   batch 6: the two sector-residual stock books on the moving pool of all US common stocks (top 500
                   by dollar volume each month end) and the five-book blend (SPY + tlt_month_end + rebal_flow_ls +
                   the two stock books), rules frozen as batch 6 ran them. Skipped with --light.

The record scores only sessions from TRACK_FROM (2026-12-01). The blends' weights need the books' last 12 months of
returns and the stock books need 13 months of history before their first signal, so bars from June 2024 are read
to SIZE and SIGNAL only; none of those days is scored or printed, and
the holdout's result stays sealed. Every run rebuilds the record from Alpaca bars, so it can run on any day.

  cd ~/abg-next && .venv/bin/python scripts/paper_track.py            # all books (first run downloads the stock pool)
  cd ~/abg-next && .venv/bin/python scripts/paper_track.py --light    # the three ETF books only

Writes <data>/research/paper/<book>.json for each book (tlt_month_end, rebal_flow_ls, blend_flow_long, and without
--light resid_rev_weekly_x, resid_mom_monthly_x, blend_v6)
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
SIZE_FROM = "2024-06-01"          # sizing and signal history only (blend weights, stock-book look-backs); never scored
BACKTEST_10Y = {"tlt_month_end": 0.64, "rebal_flow_ls": 0.69, "blend_flow_long": 1.14,
                # no 10-year history for these: their full search-window values (batch 6, 2017/2018 to mid-2025)
                "resid_rev_weekly_x": 0.45, "resid_mom_monthly_x": 0.47, "blend_v6": 1.29}
V6_NOTE = "back-test value is batch 6's full search window (2018-03 to 2025-06), not 10 years"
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


def stock_bars(s, cache: Path, today: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame]:
    """All US common stocks (the wide pool's filter), from SIZE_FROM, cached and topped up on each run."""
    import stock_ls_batch6 as S6
    cf, vf = cache / "stock_close.pkl", cache / "stock_volume.pkl"
    if cf.exists():
        C, V = pd.read_pickle(cf), pd.read_pickle(vf)
        start = (C.index[-1] - pd.Timedelta(days=7)).date().isoformat()
    else:
        C, V, start = None, None, SIZE_FROM
    Cn, Vn, _ = S6.fetch_extra(s, {"extra_bars": [start, today.date().isoformat()]})
    if C is not None:
        C = pd.concat([C[C.index < Cn.index[0]], Cn]).sort_index() if len(Cn) else C
        V = pd.concat([V[V.index < Vn.index[0]], Vn]).sort_index() if len(Vn) else V
    else:
        C, V = Cn, Vn
    V = V.reindex_like(C)
    C.to_pickle(cf)
    V.to_pickle(vf)
    return C, V


def v6_books(bk: pd.DataFrame, etf: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame, rf_daily: pd.Series) -> pd.DataFrame:
    """batch 6's two stock books and blend_v6, rules frozen, up to the last bar."""
    import copy
    import stock_ls_batch as S4
    import stock_ls_batch6 as S6
    from etf_books_batch import SECTORS, drift_book
    last = bk.index[-1]
    C = C[(C.index <= last)]
    V = V.reindex_like(C)
    E, spy = etf[SECTORS].reindex(C.index), etf["SPY"].reindex(C.index)
    s4 = copy.deepcopy(S4.SPEC)
    s4["books"] = copy.deepcopy(S6.SPEC["batch4_books"])
    tg, _ = S4.build_books(C, V, E, spy, s4)
    R = C[next(iter(tg.values())).columns].pct_change(fill_method=None)
    rf = rf_daily.reindex(C.index).fillna(0.0)
    out = {}
    for new, old in S6.SPEC["books_from_batch4"].items():
        out[new] = drift_book(R, tg[old], rf, {c: s4["bps"] for c in R.columns}, {"default": s4["borrow_pa"]}, s4["spread_pa"],
                              s4["books"][old]["lag"])["ret"]
    P = bk[["SPY", "tlt_month_end", "rebal_flow_ls"]].join(pd.DataFrame(out).reindex(bk.index))[S6.SPEC["blend_books"]]
    P = P[P.notna().all(axis=1).cumsum() > 0]
    bl = blend(P, rf_daily.reindex(P.index).fillna(0.0), S6.SPEC["blend"])
    return pd.DataFrame(out).reindex(bk.index).assign(blend_v6=bl["ret"].reindex(bk.index)), bl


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
    if name in ("blend_flow_long", "blend_v6") and float((eq / eq.cummax() - 1).min()) < KILL["blend_max_dd"]:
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
        from etf_books_batch import SECTORS
        px = bars(cl, ah, ["SPY", "TLT"] + SECTORS, SIZE_FROM)
    month_end = cal[cal.to_period("M") <= (today + pd.offsets.MonthEnd(1)).to_period("M")]
    close = px.reindex(month_end)                          # future sessions NaN, so month positions are right
    rf = (tbill(data / "research" / "dtb3.csv").reindex(close.index).ffill().fillna(0.0) / 252)
    bk, bl, W = books(close[["SPY", "TLT"]], rf)
    names = ["tlt_month_end", "rebal_flow_ls", "blend_flow_long"]
    bl6 = None
    if "--light" not in sys.argv:
        cache = data / "research" / "paper"
        cache.mkdir(parents=True, exist_ok=True)
        C, V = stock_bars(s, cache, today)
        extra, bl6 = v6_books(bk, px, C, V, rf)
        bk = bk.join(extra)
        names += ["resid_rev_weekly_x", "resid_mom_monthly_x", "blend_v6"]
    track = bk[bk.index >= pd.Timestamp(TRACK_FROM)]
    folder = data / "research" / "paper"
    folder.mkdir(parents=True, exist_ok=True)
    win = windows(close, W, today)
    summary = {}
    for name in names:
        rec = {"book": name, "paper_only": True, "track_from": TRACK_FROM, "as_of": str(today.date()),
               "last_bar": str(px.index[-1].date()) if len(px) else None, **score(track[name], rf, name),
               "windows": win if name in ("tlt_month_end", "rebal_flow_ls") else None}
        if name == "blend_flow_long":
            rec["parts"] = ["SPY", "tlt_month_end", "rebal_flow_ls"]
            rec["gross_now"] = round(float(bl["gross"].iloc[-1]), 3) if len(bl) else None
        if name in ("resid_rev_weekly_x", "resid_mom_monthly_x", "blend_v6"):
            rec["backtest_note"] = V6_NOTE
        if name == "blend_v6":
            rec["parts"] = ["SPY", "tlt_month_end", "rebal_flow_ls", "resid_rev_weekly_x", "resid_mom_monthly_x"]
            rec["gross_now"] = round(float(bl6["gross"].iloc[-1]), 3) if bl6 is not None and len(bl6) else None
        (folder / f"{name}.json").write_text(json.dumps(rec, indent=1, default=str))
        track[name].dropna().rename("ret").to_csv(folder / f"{name}.csv", header=True)
        summary[name] = {k: rec.get(k) for k in ("sessions", "total_return", "sharpe_so_far", "max_drawdown", "status")}
    print(json.dumps({"as_of": str(today.date()), "last_bar": str(px.index[-1].date()) if len(px) else None,
                      "books": summary, "next_windows": [w for w in win if w["status"] != "done"][:2]}, default=str))


if __name__ == "__main__":
    main()
