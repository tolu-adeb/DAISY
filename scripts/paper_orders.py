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

Decision log (docs/30 change 2; Toluwani's yes, Dec 4 2026). Each run also appends, to <data>/research/paper/decisions.jsonl,
what every book will hold in the session AFTER next, which each rule already fixes from data up to the last finished
close: the trade for it happens at the next close, so the line is written before that trade. Lines are never rewritten;
each carries the time it was written, the code commit and a hash chained to the line before. On later runs the
rebuilt record is checked against the lines written at the time, and a disagreement or a broken chain is a flag. A line
written after its trade close is kept but marked late and not counted. Sessions before the log began stay "rebuilt".

Running loss test. Each book also carries a one-sided CUSUM on its daily return over T-bills, in units of its own
daily volatility before tracking began. It expects half the back-test Sharpe (the haircut) and trips when the
shortfall adds up past a limit set, by simulation, so that a book truly earning the haircut Sharpe trips about once in
ten over three years. Untested as a rule; its odds of catching a dead book are printed beside it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import SPEC as B3, month_pos, period_end  # noqa: E402
from flow_batch5 import SPEC as B5  # noqa: E402
from paper_track import BACKTEST_10Y, SIZE_FROM, TRACK_FROM, bars, books, calendar  # noqa: E402

START_EQUITY = 100_000.0
MIN_ORDER = 0.005                 # of the account: smaller gaps are drift, not orders
BOOKS = ("tlt_month_end", "rebal_flow_ls", "blend_flow_long")
LOG_NAME = "decisions.jsonl"
HAIRCUT = 0.5                     # the share of the back-test Sharpe the loss test expects going forward
BAND = {"years": 3, "false_alarm": 0.10, "paths": 4000, "seed": 11}


def mix_target(ex: pd.DataFrame, i: int, b: dict, cols: list) -> np.ndarray | None:
    """The mix's book targets decided on the close of row ``i`` from the trailing window, or None when it cannot size."""
    win = b["vol_window"]
    x = ex.iloc[max(0, i - win + 1):i + 1]
    x = x.loc[:, x.notna().sum() >= win * 0.95].dropna()
    x = x.loc[:, x.std() > 0]
    if x.shape[1] < b["min_books"] or len(x) < win * 0.9:
        return None
    v = x.std() * math.sqrt(252)
    w = (1 / v) / (1 / v).sum()
    e = math.sqrt(float(w @ (x.cov() * 252) @ w))
    w = w * b["target_vol"] / e
    w = w * min(1.0, b["gross_cap"] / w.abs().sum())
    return w.reindex(cols).fillna(0.0).to_numpy()


def mix_weights(bk: pd.DataFrame, rf: pd.Series, b: dict) -> tuple[pd.DataFrame, pd.Series, pd.Series, pd.DataFrame]:
    """The mix's book weights held DURING each session, and its return rebuilt from them: the same arithmetic as
    etf_books_batch.blend + drift_book (targets at month ends from trailing data, traded one session later, drifting
    in between). Returned so the caller can check the rebuilt return against paper_track's. The third value is the
    weights carried into the session after the last one (what the next order is sized on)."""
    cols = list(bk.columns)
    ex = bk.sub(rf.reindex(bk.index).fillna(0.0), axis=0)
    pe = period_end(bk.index, "month")
    tgt = pd.DataFrame(np.nan, index=bk.index, columns=cols)
    for i in np.flatnonzero(pe):
        row = mix_target(ex, i, b, cols)
        if row is not None:
            tgt.iloc[i] = row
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
    return pd.DataFrame(held, index=bk.index, columns=cols), pd.Series(out, index=bk.index), pd.Series(w, index=cols), tgt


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


def chain(prev: str, body: dict) -> str:
    return hashlib.sha256((prev + json.dumps(body, sort_keys=True, separators=(",", ":"))).encode()).hexdigest()


def read_log(path: Path) -> tuple[list[dict], bool]:
    """Every line of the decision log and whether its hash chain is whole."""
    rows, prev, ok = [], "", True
    if not path.exists():
        return rows, ok
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            ok = False
            continue
        if r.get("prev") != prev or r.get("hash") != chain(prev, {k: v for k, v in r.items() if k != "hash"}):
            ok = False
        prev = str(r.get("hash", ""))
        rows.append(r)
    return rows, ok


def effective(rows: list[dict]) -> list[dict]:
    """The decisions that stand: void markers and the lines they void are left out. Nothing is ever deleted from the
    file; a wrong line is cancelled by a later chained line that names its hash."""
    gone = {r.get("voids_hash") for r in rows if r.get("void")}
    return [r for r in rows if not r.get("void") and r.get("hash") not in gone]


def void(path: Path, decided_on_close: str, reason: str, now: dt.datetime, commit: str | None, before: dt.datetime | None = None) -> int:
    """Append one chained void line for every standing decision made on ``decided_on_close`` (and written before
    ``before``, when given). The voided lines stay in the file. Returns how many were voided."""
    rows, _ = read_log(path)
    prev = str(rows[-1].get("hash", "")) if rows else ""
    n = 0
    with path.open("a") as f:
        for r in effective(rows):
            if r.get("decided_on_close") != decided_on_close:
                continue
            if before is not None and dt.datetime.fromisoformat(r["ts"]) >= before:
                continue
            body = {"ts": now.astimezone(dt.timezone.utc).isoformat(timespec="seconds"), "book": r.get("book"),
                    "for_session": r.get("for_session"), "void": True, "reason": reason, "voids_hash": r.get("hash"),
                    "commit": commit, "prev": prev}
            prev = chain(prev, body)
            f.write(json.dumps({**body, "hash": prev}, sort_keys=True) + "\n")
            n += 1
    return n


def horizon(cal: pd.DatetimeIndex, today: pd.Timestamp) -> pd.DatetimeIndex:
    """The sessions to plan over: whole months (month positions need them), always past the session after next. Ending at
    this month's end left the evening before its last session without a plan (found Dec 31 2026)."""
    return cal[cal.to_period("M") <= (today + pd.Timedelta(days=7)).to_period("M")]


def decide(close: pd.DataFrame, rf: pd.Series, ctx: dict) -> dict | None:
    """What each book will hold in the session after next, fixed by data up to the last finished close ``d``: the trade
    for it happens at the next close. None when the calendar does not reach that far."""
    d = close.dropna(how="any").index[-1]
    nxt = close.index[close.index > d]
    if len(nxt) < 2:
        return None
    s1, s2 = nxt[0], nxt[1]
    _, e_pos = month_pos(close.index)
    on = pd.Series((e_pos < B3["books"]["tlt_month_end"]["last_days"]).astype(float), index=close.index)
    W, parts = ctx["W"], ctx["parts"]
    mix = {"rebalance": False}
    if e_pos[close.index.get_loc(d)] == 0:                 # a month end: the mix's new book targets trade at the next close
        ex = parts.sub(rf.reindex(parts.index).fillna(0.0), axis=0)
        row = mix_target(ex, len(parts) - 1, B3["blend"], list(parts.columns)) if parts.index[-1] == d else None
        if row is not None:
            mix = {"rebalance": True, "book_targets": {c: round(float(x), 6) for c, x in zip(parts.columns, row)}}
    return {"decided_on_close": str(d.date()), "trade_close": str(s1.date()), "for_session": str(s2.date()),
            "closes": {c: round(float(close.at[d, c]), 4) for c in ("SPY", "TLT")},
            "books": {"tlt_month_end": {"TLT": float(on[s2])},
                      "rebal_flow_ls": {"SPY": float(W.at[s2, "SPY"]), "TLT": float(W.at[s2, "TLT"])},
                      "blend_flow_long": mix}}


def append_log(path: Path, dec: dict | None, now: dt.datetime, commit: str | None) -> int:
    """Append one line per book for the decision, unless that book already has a line for the session. Nothing is
    rewritten. One revision is allowed: before the trade's close, a stock-list decision whose number of names or gross
    changed (the overnight pass saw the day's SEC filings) gets a chained void line and then the new line."""
    if dec is None:
        return 0
    rows, _ = read_log(path)
    have = {(r.get("book"), r.get("for_session")): r for r in effective(rows)}
    prev = str(rows[-1].get("hash", "")) if rows else ""
    close_et = dt.datetime.combine(dt.date.fromisoformat(dec["trade_close"]), dt.time(16, 0), tzinfo=now.tzinfo)
    n = 0
    with path.open("a") as f:
        for book, what in dec["books"].items():
            old = have.get((book, dec["for_session"]))
            if old is not None:
                was = old.get("decision") or {}
                if now >= close_et or "holdings_sha256" not in what or (was.get("names"), was.get("gross")) == (what.get("names"), what.get("gross")):
                    continue
                v = {"ts": now.astimezone(dt.timezone.utc).isoformat(timespec="seconds"), "void": True, "voids_hash": old.get("hash"),
                     "book": book, "for_session": dec["for_session"], "reason": "revised before the close: the day's SEC list arrived",
                     "commit": commit, "prev": prev}
                prev = chain(prev, v)
                f.write(json.dumps({**v, "hash": prev}, sort_keys=True) + "\n")
            body = {"ts": now.astimezone(dt.timezone.utc).isoformat(timespec="seconds"), "book": book,
                    "decided_on_close": dec["decided_on_close"], "trade_close": dec["trade_close"], "for_session": dec["for_session"],
                    "decision": what, "closes": dec["closes"], "commit": commit, "late": bool(now >= close_et), "prev": prev}
            prev = chain(prev, body)
            f.write(json.dumps({**body, "hash": prev}, sort_keys=True) + "\n")
            n += 1
    return n


def check_log(rows: list[dict], chain_ok: bool, close: pd.DataFrame, ctx: dict, track_from: str = TRACK_FROM) -> dict[str, dict]:
    """Per book: how many finished sessions were logged ahead of their trade, and whether the rebuilt record agrees with
    what was written at the time."""
    done = close.dropna(how="any").index
    last = done[-1]
    _, e_pos = month_pos(close.index)
    on = pd.Series((e_pos < B3["books"]["tlt_month_end"]["last_days"]).astype(float), index=close.index)
    W, tgt = ctx["W"], ctx["tgt"]
    tracked = int((done >= pd.Timestamp(track_from)).sum())
    voided = sum(1 for r in rows if r.get("void"))
    head = str(rows[-1].get("hash", ""))[:16] if rows else None
    rows = effective(rows)
    out = {}
    for book in BOOKS:
        mine = [r for r in rows if r.get("book") == book]
        ahead, bad = 0, []
        for r in mine:
            s = pd.Timestamp(r["for_session"])
            if r.get("late") or s > last or s not in close.index:
                continue
            ahead += 1
            dec = r.get("decision") or {}
            if book == "tlt_month_end":
                ok = abs(float(dec.get("TLT", 0.0)) - float(on[s])) < 1e-6
            elif book == "rebal_flow_ls":
                ok = all(abs(float(dec.get(c, 0.0)) - float(W.at[s, c])) < 1e-6 for c in ("SPY", "TLT"))
            else:
                dd = pd.Timestamp(r["decided_on_close"])
                now_row = tgt.loc[dd] if dd in tgt.index else None
                rebal_now = now_row is not None and bool(now_row.notna().any())
                ok = bool(dec.get("rebalance")) == rebal_now and (not rebal_now or all(
                    abs(float(dec["book_targets"].get(c, 0.0)) - float(now_row[c])) < 1e-4 for c in tgt.columns))   # restated bars move sizes a little
            if not ok:
                bad.append(r["for_session"])
        flags = (["the decision log's hash chain is broken"] if not chain_ok else []) + (
            [f"the rebuilt record disagrees with the decision logged at the time for {len(bad)} session(s)"] if bad else [])
        out[book] = {"entries": len(mine), "late_entries": sum(1 for r in mine if r.get("late")), "sessions_logged_ahead": ahead,
                     "sessions_tracked": tracked, "sessions_rebuilt_only": max(tracked - ahead, 0), "mismatches": bad, "chain_ok": chain_ok,
                     "first_logged_session": min((r["for_session"] for r in mine if not r.get("late")), default=None),
                     "head": head, "voided_lines": voided, "flags": flags}
    return out


def loss_test(ret: pd.Series, rf: pd.Series, backtest_sharpe: float, track_from: str = TRACK_FROM) -> dict:
    """One-sided CUSUM of the book's shortfall against the haircut Sharpe, in units of its own daily volatility before
    tracking began. The limit and the odds come from a seeded simulation. Untested as a rule."""
    ex = (ret - rf.reindex(ret.index).fillna(0.0)).dropna()
    before, since = ex[ex.index < pd.Timestamp(track_from)], ex[ex.index >= pd.Timestamp(track_from)]
    sd = float(before.std()) if len(before) >= 120 else float("nan")
    if not sd or math.isnan(sd):
        return {"status": "not in data", "why": "under 120 sessions of history before tracking to set the volatility", "untested": True}
    mu = HAIRCUT * backtest_sharpe / math.sqrt(252)        # expected daily return over T-bills, in volatility units
    k = mu / 2
    n = BAND["years"] * 252
    rng = np.random.default_rng(BAND["seed"])
    noise = rng.standard_normal((BAND["paths"], n))

    def peaks(mean: float) -> np.ndarray:
        c, top = np.zeros(BAND["paths"]), np.zeros((BAND["paths"], n))
        for i in range(n):
            c = np.maximum(0.0, c + k - (noise[:, i] + mean))
            top[:, i] = c
        return np.maximum.accumulate(top, axis=1)
    limit = float(np.quantile(peaks(mu)[:, -1], 1 - BAND["false_alarm"]))
    dead, losing = peaks(0.0), peaks(-0.5 / math.sqrt(252))
    c, worst = 0.0, 0.0
    for z in (since / sd).to_numpy():
        c = max(0.0, c + k - float(z))
        worst = max(worst, c)
    return {"status": "tripped" if worst > limit else "ok", "stat": round(c, 3), "peak": round(worst, 3), "limit": round(limit, 3),
            "share_of_limit": round(worst / limit, 3), "sessions": int(len(since)), "haircut": HAIRCUT, "backtest_sharpe": backtest_sharpe,
            "expects_sharpe": round(HAIRCUT * backtest_sharpe, 3), "daily_vol_before_tracking": round(sd, 6),
            "false_alarm_3y": BAND["false_alarm"],
            "catches_if_true_sharpe_0": {"1y": round(float((dead[:, 251] > limit).mean()), 3), "3y": round(float((dead[:, -1] > limit).mean()), 3)},
            "catches_if_true_sharpe_minus_half": {"1y": round(float((losing[:, 251] > limit).mean()), 3), "3y": round(float((losing[:, -1] > limit).mean()), 3)},
            "untested": True,
            "words": ("Adds up each day's shortfall against half the back-test Sharpe and trips past the limit. A healthy book trips about "
                      "1 time in 10 over three years. Untested as a rule.")}


def context(close: pd.DataFrame, rf: pd.Series) -> dict:
    """The pieces the order books, the decision log and the loss test all read."""
    bk, bl, W = books(close[["SPY", "TLT"]], rf)
    parts = bk[["SPY", "tlt_month_end", "rebal_flow_ls"]]
    held, rebuilt, carry, tgt = mix_weights(parts, rf.reindex(parts.index), B3["blend"])
    return {"bk": bk, "bl": bl, "W": W, "parts": parts, "held": held, "rebuilt": rebuilt, "carry": carry, "tgt": tgt}


def build(close: pd.DataFrame, rf: pd.Series, ctx: dict | None = None) -> dict[str, dict]:
    ctx = ctx or context(close, rf)
    bk, bl, W, held, rebuilt, carry = ctx["bk"], ctx["bl"], ctx["W"], ctx["held"], ctx["rebuilt"], ctx["carry"]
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
        out[name]["loss_test"] = loss_test(bk[name], rf, BACKTEST_10Y[name])
    return out


def commit_now() -> str | None:
    import subprocess
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=10).stdout.strip() or None
    except Exception:
        return None


def post_summary(s, res: dict, as_of: str) -> str:
    """One Discord message with tonight's paper accounts and orders, when ABG_STOCKS_POST_BOTS is on and a channel is
    set. Prints only a status word: the address carries a token."""
    from abg.stocks import discord_style as DS
    url = DS.channel(s, "paper")
    if not getattr(s, "stocks_post_bots", False) or not url:
        return "off"
    import httpx
    lines = []
    for name, r in res.items():
        todays = [o for o in r["orders"] if o.get("day") == r["as_of"]]
        orders = "; ".join(f"{o['side']} {o['shares']} {o['symbol']}" for o in todays[:6]) or "no order"
        flags = f" Flags: {'; '.join(r['flags'])}." if r.get("flags") else ""
        lines.append(f"**{name}**: ${r['equity']:,.0f} ({r['total_return']:+.2%} since {r['track_from']}). Close of {r['as_of']}: {orders}.{flags}")
    tag = (getattr(s, "stocks_tag", "") or "").strip()
    ahead = sum(1 for r in res.values() if (r.get("total_return") or 0) > 0)
    body = {"username": "Research bots", "allowed_mentions": {"parse": []},
            "content": DS.header("paper", f"Paper accounts at the close of {as_of} · {ahead} of {len(res)} up", tag=tag),
            "embeds": DS.style("paper", [{"title": ((f"[{tag}] " if tag else "") + f"Paper accounts, {as_of}")[:256],
                        "description": ("\n".join(lines) + "\n\nInternal paper accounts. Nothing is sent to a broker. Candidates being "
                                        "watched, not strategies shown to work. Research, not advice.")[:4000]}], getattr(s, "stocks_dashboard_url", None))}
    try:
        r = httpx.post(url, json=body, timeout=20.0)
        return "posted" if r.status_code < 300 else f"post failed (http {r.status_code})"
    except Exception as e:
        return f"post failed ({type(e).__name__})"


def main() -> None:
    import fcntl
    _lock = (ROOT / ".git" / "abg-paper.lock").open("w")   # no pull of this checkout mid-run (see paper_track.hold_paper_lock)
    fcntl.flock(_lock, fcntl.LOCK_EX)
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
    if len(sys.argv) > 2 and sys.argv[1] == "void-partial":      # void-partial YYYY-MM-DD: cancel decisions made on that day's unfinished bar
        day = dt.date.fromisoformat(sys.argv[2])
        cut = dt.datetime.combine(day, dt.time(16, 20), tzinfo=now.tzinfo)
        log_ = data / "research" / "paper" / LOG_NAME
        n = void(log_, day.isoformat(), "decided on an unfinished bar (written before the 16:20 ET cut)", now, commit_now(), before=cut)
        rows, ok = read_log(log_)
        print(json.dumps({"voided": n, "lines": len(rows), "standing": len(effective(rows)), "chain_ok": ok,
                          "head": str(rows[-1].get("hash", ""))[:16] if rows else None}))
        return
    with httpx.Client(timeout=60.0) as cl:                 # market data only: the calendar and daily bars
        cal = calendar(cl, ah, SIZE_FROM, (today + pd.Timedelta(days=62)).date().isoformat())
        px = bars(cl, ah, ["SPY", "TLT"], SIZE_FROM)
    if now.time() < dt.time(16, 20):                       # before the close today's bar is unfinished: leave it out
        px = px[px.index < today]
    close = px.reindex(horizon(cal, today))
    rf = (tbill(data / "research" / "dtb3.csv").reindex(close.index).ffill().fillna(0.0) / 252)
    ctx = context(close, rf)
    res = build(close, rf, ctx)
    folder = data / "research" / "paper"
    folder.mkdir(parents=True, exist_ok=True)
    added = append_log(folder / LOG_NAME, decide(close, rf, ctx), now, commit_now())
    rows, chain_ok = read_log(folder / LOG_NAME)
    for name, lg in check_log(rows, chain_ok, close, ctx).items():
        res[name]["log"] = lg
        res[name]["flags"] = lg["flags"] + (["the running loss test tripped"] if res[name]["loss_test"].get("status") == "tripped" else [])
    print(json.dumps({"decision_log": {"lines_added": added, "lines": len(rows), "chain_ok": chain_ok, "head": str(rows[-1]["hash"])[:16] if rows else None}}))
    for name, rec in res.items():
        (folder / f"orders_{name}.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps({n: {"as_of": r["as_of"], "equity": r["equity"], "orders": len(r["orders"]), "positions": r["positions"],
                          "last_orders": r["orders"][-3:], "flags": r.get("flags"), "loss_test": {k: r["loss_test"].get(k) for k in
                          ("status", "peak", "limit", "catches_if_true_sharpe_0", "catches_if_true_sharpe_minus_half")}} for n, r in res.items()}))
    if os.environ.get("ABG_PAPER_SEND") != "yes":           # nightly Alpaca plan and its match against these books: a dry run, it cannot send
        try:
            import paper_alpaca
            paper_alpaca.main(["run"])
        except (Exception, SystemExit) as e:              # noqa: BLE001  never blocks the books or their post
            print(json.dumps({"alpaca_dry_plan": f"not made ({type(e).__name__}: {str(e)[:160]})"}))
    if "--no-post" not in sys.argv and now.time() >= dt.time(16, 20):     # only a finished session is announced
        print(json.dumps({"discord": post_summary(s, res, str(close.dropna(how="any").index[-1].date()))}))
        from abg.research_bot import live_signals as LS     # the stocks signal channel (its own switch, off by default)
        if LS.channel_state(s, "stocks")["ready"]:
            print(json.dumps({"live_signals": LS.post_daily_books(s, data, res, str(close.dropna(how="any").index[-1].date()))}))


if __name__ == "__main__":
    main()
