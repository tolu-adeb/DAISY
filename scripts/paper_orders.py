"""Internal paper order book for the kept ETF books (docs/28, "Paper order book"; Toluwani, Dec 4 2026).

Paper only and internal: NO order is sent to Alpaca or anywhere else. This script turns the forward paper record
that scripts/paper_track.py keeps into the orders a desk would have had to place to follow it:

  tlt_month_end    TLT for the last five trading days of each month, cash otherwise
  rebal_flow_ls    long one of SPY / TLT and short the other over the last five days
  blend_flow_long  SPY + the two books above at the mix's own month-end weights (the kept mix)

For each book it starts a $100,000 paper account at the close before TRACK_FROM and, at every close, compares the
shares the rule wants for the next session with the shares held. A gap of more than 0.5% of the account is an order,
filled at that close (the back-tests trade on the close) with the tested cost per side shown beside it. Smaller gaps
are drift and are left alone. The account's value follows paper_track's own daily return for the book, so the two
records cannot disagree: before writing, the mix's return is rebuilt here from its book weights and must match
paper_track's to 1e-9, or nothing is written.

The stock-pool books (blend_v6 and its two stock books) are not included: they did not hold up on the holdout.

  cd ~/abg-next && .venv/bin/python scripts/paper_orders.py
Run it after scripts/paper_track.py, once the session has closed (16:20 ET or later); earlier in the day it stops at the
day before.
Writes <data>/research/paper/orders_<book>.json. Research, not advice.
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
from etf_books_batch import SPEC as B3, month_pos, period_end  # noqa: E402
from flow_batch5 import SPEC as B5  # noqa: E402
from paper_track import SIZE_FROM, TRACK_FROM, bars, books, calendar  # noqa: E402

START_EQUITY = 100_000.0
MIN_ORDER = 0.005                 # of the account: smaller gaps are drift, not orders
BOOKS = ("tlt_month_end", "rebal_flow_ls", "blend_flow_long")


def mix_weights(bk: pd.DataFrame, rf: pd.Series, b: dict) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    """The mix's book weights held DURING each session, and its return rebuilt from them: the same arithmetic as
    etf_books_batch.blend + drift_book (targets at month ends from trailing data, traded one session later, drifting
    in between). Returned so the caller can check the rebuilt return against paper_track's. The third value is the
    weights carried into the session after the last one (what the next order is sized on)."""
    cols = list(bk.columns)
    ex = bk.sub(rf.reindex(bk.index).fillna(0.0), axis=0)
    pe = period_end(bk.index, "month")
    tgt = pd.DataFrame(np.nan, index=bk.index, columns=cols)
    win = b["vol_window"]
    for i in np.flatnonzero(pe):
        x = ex.iloc[max(0, i - win + 1):i + 1]
        x = x.loc[:, x.notna().sum() >= win * 0.95].dropna()
        x = x.loc[:, x.std() > 0]
        if x.shape[1] < b["min_books"] or len(x) < win * 0.9:
            continue
        v = x.std() * math.sqrt(252)
        w = (1 / v) / (1 / v).sum()
        e = math.sqrt(float(w @ (x.cov() * 252) @ w))
        w = w * b["target_vol"] / e
        w = w * min(1.0, b["gross_cap"] / w.abs().sum())
        tgt.iloc[i] = w.reindex(cols).fillna(0.0).to_numpy()
    r, rfa, t = bk.fillna(0.0).to_numpy(), rf.reindex(bk.index).fillna(0.0).to_numpy(), tgt.shift(1).to_numpy()
    cost = b["rebalance_bps"] / 1e4
    n, k = r.shape
    w, started = np.zeros(k), False
    held, out = np.zeros((n, k)), np.full(n, np.nan)
    for i in range(n):
        held[i] = w
        if started:
            out[i] = rfa[i] + float(w @ (r[i] - rfa[i]))
            gr = 1 + rfa[i] + float(w @ (r[i] - rfa[i]))
            w = w * (1 + r[i]) / gr if gr > 0 else w
        if not np.isnan(t[i]).all():
            new = np.nan_to_num(t[i])
            tc = float(np.abs(new - w).sum() * cost)
            out[i] = (out[i] - tc) if started else (rfa[i] - tc)
            w, started = new, True
    return pd.DataFrame(held, index=bk.index, columns=cols), pd.Series(out, index=bk.index), pd.Series(w, index=cols)


def instrument_weights(close: pd.DataFrame, bk: pd.DataFrame, W: pd.DataFrame, held_mix: pd.DataFrame, carry: pd.Series) -> dict[str, pd.DataFrame]:
    """SPY and TLT weights held during each session, per book."""
    _, e_pos = month_pos(close.index)
    tlt_on = pd.Series((e_pos < B3["books"]["tlt_month_end"]["last_days"]).astype(float), index=close.index)
    zero = pd.Series(0.0, index=close.index)
    tme = pd.DataFrame({"SPY": zero, "TLT": tlt_on})
    flow = W[["SPY", "TLT"]].astype(float)
    m = held_mix.reindex(close.index)
    m.loc[m.index > held_mix.index[-1]] = carry.to_numpy()   # sessions not yet traded: the weights carried forward
    m = m.fillna(0.0)
    mix = pd.DataFrame({"SPY": m["SPY"] + m["rebal_flow_ls"] * flow["SPY"],
                        "TLT": m["tlt_month_end"] * tlt_on + m["rebal_flow_ls"] * flow["TLT"]})
    return {"tlt_month_end": tme, "rebal_flow_ls": flow, "blend_flow_long": mix}


def order_book(name: str, close: pd.DataFrame, ret: pd.Series, w: pd.DataFrame, bps: dict, track_from: str = TRACK_FROM,
               start_equity: float = START_EQUITY) -> dict:
    """Orders, positions and the account value for one book. ``w`` rows are the weights held during that session, so
    the trade for session i happens at the close of session i-1. ``ret`` is the book's own daily return (after costs)."""
    done = close.dropna(how="any").index
    days = done[done >= pd.Timestamp(track_from)]
    before = done[done < pd.Timestamp(track_from)]
    if not len(before):
        raise ValueError("no session before the tracking start to open the account on")
    trade_days = [before[-1]] + list(days)                 # each is a close an order can fill on
    all_days = close.index
    eq, shares, orders, curve = start_equity, {c: 0.0 for c in w.columns}, [], []
    for d in trade_days:
        if d >= pd.Timestamp(track_from):
            eq *= 1 + float(ret.get(d, 0.0) if not pd.isna(ret.get(d, np.nan)) else 0.0)
            curve.append([str(d.date()), round(eq, 2)])
        nxt = all_days[all_days > d]
        if not len(nxt):
            continue
        want_w = w.loc[nxt[0]]
        for c in w.columns:
            px = float(close.at[d, c])
            want = float(want_w[c]) * eq / px
            gap = want - shares[c]
            if abs(gap * px) <= MIN_ORDER * eq:
                continue
            side = ("buy" if shares[c] >= 0 else "buy to cover") if gap > 0 else ("sell" if want >= 0 and shares[c] > 0 else "sell short")
            notional = abs(gap * px)
            orders.append({"day": str(d.date()), "for_session": str(nxt[0].date()), "symbol": c, "side": side, "shares": round(abs(gap), 2),
                           "price": round(px, 2), "notional": round(notional, 2), "cost_est": round(notional * bps.get(c, 5.0) / 1e4, 2),
                           "fill": "at that day's close, as the back-test trades", "status": "filled (paper)"})
            shares[c] = want
    last = trade_days[-1]
    pos = [{"symbol": c, "shares": round(s, 2), "price": round(float(close.at[last, c]), 2), "value": round(s * float(close.at[last, c]), 2),
            "weight": round(s * float(close.at[last, c]) / eq, 4)} for c, s in shares.items() if abs(s) > 1e-9]
    invested = sum(p["value"] for p in pos)
    return {"book": name, "paper_only": True, "sent_to_broker": False, "track_from": track_from, "as_of": str(last.date()),
            "start_equity": start_equity, "equity": round(eq, 2), "pnl": round(eq - start_equity, 2), "total_return": round(eq / start_equity - 1, 5),
            "positions": pos, "cash": round(eq - invested, 2), "orders": orders, "curve": curve,
            "min_order_pct": MIN_ORDER,
            "note": ("Internal paper orders derived from the paper track. Nothing is sent to a broker. The account value follows the "
                     "book's own tracked return after costs; each order's cost is the tested cost per side, shown for reference.")}


def build(close: pd.DataFrame, rf: pd.Series) -> dict[str, dict]:
    bk, bl, W = books(close[["SPY", "TLT"]], rf)
    parts = bk[["SPY", "tlt_month_end", "rebal_flow_ls"]]
    held, rebuilt, carry = mix_weights(parts, rf.reindex(parts.index), B3["blend"])
    both = pd.concat([rebuilt, bl["ret"]], axis=1).dropna()
    diff = float((both.iloc[:, 0] - both.iloc[:, 1]).abs().max()) if len(both) else 0.0
    if diff > 1e-9:
        raise RuntimeError(f"the rebuilt mix return differs from paper_track's by {diff:.2e}; no order book written")
    iw = instrument_weights(close[["SPY", "TLT"]], bk, W, held, carry)
    bps = {"tlt_month_end": {"TLT": B3["bps"]["TLT"]}, "rebal_flow_ls": B5["bps"], "blend_flow_long": {**B5["bps"], "TLT": B3["bps"]["TLT"]}}
    out = {}
    for name in BOOKS:
        out[name] = order_book(name, close[["SPY", "TLT"]], bk[name], iw[name], bps[name])
        out[name]["check"] = {"reproduces_paper_track": True, "max_abs_diff": diff}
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
    from zoneinfo import ZoneInfo
    now = dt.datetime.now(ZoneInfo("America/New_York"))
    today = pd.Timestamp(now.date())
    with httpx.Client(timeout=60.0) as cl:                 # market data only: the calendar and daily bars
        cal = calendar(cl, ah, SIZE_FROM, (today + pd.Timedelta(days=62)).date().isoformat())
        px = bars(cl, ah, ["SPY", "TLT"], SIZE_FROM)
    if now.time() < dt.time(16, 20):                       # before the close today's bar is unfinished: leave it out
        px = px[px.index < today]
    month_end = cal[cal.to_period("M") <= (today + pd.offsets.MonthEnd(1)).to_period("M")]
    close = px.reindex(month_end)
    rf = (tbill(data / "research" / "dtb3.csv").reindex(close.index).ffill().fillna(0.0) / 252)
    res = build(close, rf)
    folder = data / "research" / "paper"
    folder.mkdir(parents=True, exist_ok=True)
    for name, rec in res.items():
        (folder / f"orders_{name}.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps({n: {"as_of": r["as_of"], "equity": r["equity"], "orders": len(r["orders"]), "positions": r["positions"],
                          "last_orders": r["orders"][-3:]} for n, r in res.items()}))


if __name__ == "__main__":
    main()
