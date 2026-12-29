"""Signals log: entry, exit and cut signals on the names we tag and on the watchlist, kept as a log and fed to the
paper tracker so every signal can be judged later.

Where the signals come from (each one is a rule written down here, checked on the daily close):

  tag        a name a member tagged to watch, with optional levels and the list it lives on (watchlist, plan or
             portfolio):
               waiting, close crosses the trigger          -> Buy (with the options alternative where one fits)
               waiting, close at or under the stop         -> Cut from the watchlist / plan (the idea broke first)
               waiting, past its end date                  -> Cut from the watchlist / plan (it never triggered)
               entered (or on the portfolio list), close at or under the stop -> Sell (stop)
               entered, close at or over the target        -> Sell (target)
               entered, the horizon has run                -> Sell (time)
               entered, close falls under the 200-day average -> Review (once)
  rule       today's rule pitches: BUY/ADD -> Buy; SELL/TRIM -> Sell (the rule's exit)
  watchlist  a watchlist name that becomes a rule pitch -> Buy; one that leaves the list -> Cut from the watchlist

Portfolio mode (on unless switched off on the Signals page): every open holding in the recorded portfolio gets a
portfolio tag by itself, so it gives Sell and Review signals without anyone tagging it. A holding linked to a pitch
takes that pitch's stop and first target; one with no link is watch-only (Review under the 200-day average). When
the holding closes or is deleted its tag goes too. Holdings and their tags live only in the data directory.

Every Buy goes into the research bot's paper tracker (strategy ``signals_log``) and is filled on daily bars at the
next open with the cost model, so the log keeps its own honest record. Untested: this is a log of rules we wrote,
not a back-tested strategy. Research, not advice. Discord posting starts off (ABG_STOCKS_POST_SIGNALS).
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

log = logging.getLogger(__name__)
NY = ZoneInfo("America/New_York")
NA = "not in data"
LABEL = "Signals from rules we wrote, untested as a strategy. Research, not advice."
LISTS = ("watchlist", "plan", "portfolio")
ACTIONS = {"buy": "Buy", "sell": "Sell", "cut_watchlist": "Cut from watchlist", "cut_plan": "Cut from plan",
           "cut_portfolio": "Cut from portfolio", "review": "Review", "result": "Pitch result"}
LIVE_ACTIONS = {"live_stop": "Live: at the stop", "live_target": "Live: at the target",
                "live_trigger": "Live: through the trigger"}
ACTIONS.update(LIVE_ACTIONS)              # added keys: the live look (below). The close rules above are unchanged
LIVE_SOURCE = "live"
LIVE_LABEL = ("A live look at the same levels during the session. It changes no tag and makes no trade: the rule still "
              "acts on the close. Untested as a rule; the table here counts how often the close agreed.")
KV_LIVE, KV_LIVE_STATE = "signals_live_check", "signals_live_state"
KV_BOTS_POSTED = "signals_bots_posted"    # keys of bot signals already posted to Discord, so none is posted twice
KV_ROLLUP = "signals_live_rollup"     # the live look's waiting crossings and when the last roll-up posted
BOTS_LABEL = ("Paper signals from research books. A book marked untested has not passed its tests. No order is placed. "
              "Research, not advice.")
SNAP_URL = "https://data.alpaca.markets/v2/stocks/snapshots"
PAPER_ID = "signals_log"
AUTO = "portfolio (auto)"                 # the ``by`` of a tag the portfolio mode made
KV_AUTO = "signals_auto_portfolio"
PAPER_RULES = ("Every Buy in the signals log, entered at the next open after the signal's close, exiting at the tag's "
               "stop or target or after its horizon (21 sessions when none is set), with the desk's cost model.")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tag (
  id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, list TEXT NOT NULL DEFAULT 'watchlist',
  trigger REAL, trigger_kind TEXT NOT NULL DEFAULT 'above', stop REAL, target REAL, horizon_days INTEGER,
  expires TEXT, note TEXT, by TEXT, state TEXT NOT NULL DEFAULT 'waiting', entered_day TEXT, entered_px REAL,
  reviewed INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS signal_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, at TEXT NOT NULL, symbol TEXT NOT NULL, action TEXT NOT NULL,
  source TEXT NOT NULL, source_id TEXT NOT NULL DEFAULT '', price REAL, text TEXT NOT NULL, data TEXT,
  paper_id INTEGER, posted TEXT, UNIQUE (day, symbol, action, source, source_id)
);
CREATE INDEX IF NOT EXISTS signal_log_day ON signal_log(day);
"""


def now_iso() -> str:
    return datetime.now(NY).isoformat(timespec="seconds")


def _num(x, name):
    if x in (None, ""):
        return None
    try:
        v = float(str(x).replace("$", "").replace(",", ""))
    except ValueError:
        raise ValueError(f"{name} must be a number")
    if v != v or v <= 0:
        raise ValueError(f"{name} must be above zero")
    return v


def clean_tag(body: dict, partial: bool = False) -> dict:
    out = {}
    if "symbol" in body or not partial:
        import re
        sym = str(body.get("symbol") or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9.^-]{1,12}", sym):
            raise ValueError("ticker is missing or not a valid symbol")
        out["symbol"] = sym
    if "list" in body or not partial:
        lst = str(body.get("list") or "watchlist").lower()
        if lst not in LISTS:
            raise ValueError("list must be watchlist, plan or portfolio")
        out["list"] = lst
    if "trigger_kind" in body or not partial:
        k = str(body.get("trigger_kind") or "above").lower()
        if k not in ("above", "below"):
            raise ValueError("trigger kind must be above or below")
        out["trigger_kind"] = k
    for k, name in (("trigger", "trigger"), ("stop", "stop"), ("target", "target")):
        if k in body or not partial:
            out[k] = _num(body.get(k), name)
    if "horizon_days" in body or not partial:
        h = body.get("horizon_days")
        try:
            h = int(h) if h not in (None, "") else None
        except (TypeError, ValueError):
            raise ValueError("the horizon must be a number of trading days")
        if h is not None and not 1 <= h <= 260:
            raise ValueError("the horizon must be between 1 and 260 trading days")
        out["horizon_days"] = h
    if "expires" in body or not partial:
        e = body.get("expires") or None
        if e:
            try:
                e = date.fromisoformat(str(e)[:10]).isoformat()
            except ValueError:
                raise ValueError("the end date must look like 2026-12-31")
        out["expires"] = e
    for k, n in (("note", 300), ("by", 40)):
        if k in body or not partial:
            out[k] = " ".join(str(body.get(k) or "").split())[:n] or None
    if "state" in body:
        s = str(body["state"]).lower()
        if s not in ("waiting", "entered", "closed", "cut"):
            raise ValueError("state must be waiting, entered, closed or cut")
        out["state"] = s
    t, st, tg = out.get("trigger"), out.get("stop"), out.get("target")
    if st and tg and st >= tg:
        raise ValueError("the stop must be under the target (signals are long only)")
    if t and st and st >= t and out.get("trigger_kind", "above") == "above":
        raise ValueError("the stop must be under the trigger")
    return out


CARD_STOP_ATR, CARD_CHASE_ATR = 2.0, 0.5    # a suggested stop two average daily ranges under the entry; do not chase past half a range
CARD_LABEL = ("A plan built from the tag's own levels. A level marked suggested was filled in from the stock's average "
              "daily range because the tag had none. Untested as a strategy. Research for the fund, not advice.")


def pitch_card(row: dict, tag: dict | None, atr: float | None, min_rr: float = 2.0) -> dict | None:
    """One log line as a small pitch: what to do, where to enter, the stop, the target, reward to risk, the time
    limit and why. Levels come from the tag; a missing stop or target is suggested from the average daily range and
    marked so. A live-look line gets no card (it reports, the close decides). Pure."""
    act, d, t = row.get("action"), row.get("data") or {}, tag or {}
    px = row.get("price")
    if act in LIVE_ACTIONS or px is None:
        return None
    px = float(px)
    if act == "buy":
        stop, tgt = d.get("stop") or t.get("stop"), d.get("target") or t.get("target")
        sug = []
        if not stop and atr:
            stop = round(px - CARD_STOP_ATR * float(atr), 2)
            sug.append("stop")
        if not tgt and stop and px > stop:
            tgt = round(px + float(min_rr) * (px - stop), 2)
            sug.append("target")
        rr = round((tgt - px) / (px - stop), 2) if stop and tgt and px > stop else None
        top = round(px + CARD_CHASE_ATR * float(atr), 2) if atr else None
        return {"kind": "entry", "do": "Buy at the next open", "entry": px, "entry_max": top, "stop": stop, "target": tgt,
                "rr": rr, "horizon_days": t.get("horizon_days"), "suggested": sug,
                "why": f"closed through the ${t['trigger']:,.2f} trigger" if t.get("trigger") else "the tag's trigger was met",
                "note": (f"Skip it if it opens above ${top:,.2f}: half an average day's range past the close." if top else
                         "No average range in data, so there is no do-not-chase level.")}
    why = {"stop": "the close was at or under the stop", "target": "the close reached the target", "time": "the time limit has run",
           "expired": "the tag reached its end date without triggering", "broke": "it broke its line before triggering"}.get(d.get("why"))
    if act == "sell":
        return {"kind": "exit", "do": "Sell at the next open", "exit_ref": px, "level": d.get("stop") or d.get("target"),
                "why": why or "an exit rule on the tag was met", "suggested": []}
    if act == "review":
        return {"kind": "review", "do": "Decide: keep or cut", "exit_ref": px, "level": None, "suggested": [],
                "why": "the close is under the 200-day average, so the long trend has turned"}
    if str(act).startswith("cut_"):
        return {"kind": "cut", "do": "Remove from the list; no trade", "exit_ref": px, "level": t.get("stop") if d.get("why") == "broke" else None,
                "why": why or "the idea did not trigger", "suggested": []}
    return None


# ------------------------------------------------------------------ the rules (pure; tests/test_signals.py)
def _sig(day, sym, action, source, source_id, price, text, **data) -> dict:
    return {"day": day, "symbol": sym, "action": action, "source": source, "source_id": str(source_id or ""),
            "price": price, "text": text, "data": data}


def _sessions(a: str, b: str) -> int:
    try:
        return int(np.busday_count(a, b))
    except ValueError:
        return 0


def check_tag(t: dict, close: float | None, sma200: float | None, day: str) -> tuple[list[dict], dict]:
    """The signals one tag gives on one close, and the fields to change on the tag."""
    sym, lst, tid = t["symbol"], t.get("list") or "watchlist", t["id"]
    if close is None:
        return [], {}
    px = f"${close:,.2f}"
    st, stop, tgt, trig = t.get("state") or "waiting", t.get("stop"), t.get("target"), t.get("trigger")
    holding = st == "entered" or (lst == "portfolio" and st == "waiting")
    if st in ("closed", "cut"):
        return [], {}
    if holding:
        h = t.get("horizon_days")
        since = t.get("entered_day")
        if stop and close <= stop:
            return [_sig(day, sym, "sell", "tag", tid, close, f"Sell {sym}: closed at {px}, at or under the ${stop:,.2f} stop"
                         + (f". Cut it from the {lst}." if lst != "watchlist" else "."), stop=stop, why="stop", list=lst)], {"state": "closed"}
        if tgt and close >= tgt:
            return [_sig(day, sym, "sell", "tag", tid, close, f"Sell {sym}: closed at {px}, at or over the ${tgt:,.2f} target.",
                         target=tgt, why="target", list=lst)], {"state": "closed"}
        if h and since and _sessions(since, day) >= h:
            return [_sig(day, sym, "sell", "tag", tid, close, f"Sell {sym}: the {h}-session horizon from {since} has run "
                         f"(close {px}).", why="time", list=lst)], {"state": "closed"}
        if sma200 and close < sma200 and not t.get("reviewed"):
            return [_sig(day, sym, "review", "tag", tid, close, f"Review {sym}: closed at {px}, under its 200-day average "
                         f"(${sma200:,.2f}). The long trend has turned; decide whether it stays on the {lst}.", list=lst)], {"reviewed": 1}
        return [], {}
    cut = f"cut_{lst}" if lst in ("watchlist", "plan") else "cut_watchlist"
    if t.get("expires") and day > t["expires"]:
        return [_sig(day, sym, cut, "tag", tid, close, f"{ACTIONS[cut]}: {sym} reached its end date ({t['expires']}) "
                     f"without triggering.", why="expired", list=lst)], {"state": "cut"}
    if stop and close <= stop:
        return [_sig(day, sym, cut, "tag", tid, close, f"{ACTIONS[cut]}: {sym} closed at {px}, at or under the ${stop:,.2f} "
                     "line before it triggered, so the idea broke first.", why="broke", list=lst)], {"state": "cut"}
    if trig:
        hit = close >= trig if (t.get("trigger_kind") or "above") == "above" else close <= trig
        if hit:
            word = "over" if (t.get("trigger_kind") or "above") == "above" else "under"
            plan = ", ".join(x for x in ((f"stop ${stop:,.2f}" if stop else None), (f"target ${tgt:,.2f}" if tgt else None),
                                         (f"{t['horizon_days']} sessions" if t.get("horizon_days") else None)) if x)
            return [_sig(day, sym, "buy", "tag", tid, close, f"Buy {sym} at the next open: closed at {px}, {word} the "
                         f"${trig:,.2f} trigger" + (f" ({plan})." if plan else "."), stop=stop, target=tgt,
                         horizon=t.get("horizon_days"), list=lst)], {"state": "entered", "entered_day": day, "entered_px": close}
    return [], {}


def check_tag_live(t: dict, q: dict | None, day: str, clock: str) -> list[dict]:
    """What one tag's levels say on a live price. It returns log lines only and never changes the tag: the close
    still decides (check_tag). A level counts as reached when today's range has touched it, so a touch between two
    looks is not missed."""
    price = (q or {}).get("price")
    if not price or price <= 0:
        return []
    st = t.get("state") or "waiting"
    if st in ("closed", "cut"):
        return []
    sym, lst, tid = t["symbol"], t.get("list") or "watchlist", t["id"]
    lo = min(price, q.get("day_low") or price)
    hi = max(price, q.get("day_high") or price)
    stop, tgt, trig = t.get("stop"), t.get("target"), t.get("trigger")
    holding = st == "entered" or (lst == "portfolio" and st == "waiting")
    tail = " The rule acts on the close; this is a live look, untested as a rule."
    base = {"list": lst, "live": True, "at": clock, "last": price, "day_low": lo, "day_high": hi, "feed": q.get("source")}
    out = []
    if stop and lo <= stop:
        what = "its stop" if holding else "the line that breaks the idea"
        out.append(_sig(day, sym, "live_stop", LIVE_SOURCE, tid, price, f"{sym} traded down to ${lo:,.2f} today (last ${price:,.2f} "
                        f"at {clock} ET), at or under {what} at ${stop:,.2f}." + tail, level=stop, why="stop" if holding else "broke", **base))
    if holding and tgt and hi >= tgt:
        out.append(_sig(day, sym, "live_target", LIVE_SOURCE, tid, price, f"{sym} traded up to ${hi:,.2f} today (last ${price:,.2f} "
                        f"at {clock} ET), at or over its ${tgt:,.2f} target." + tail, level=tgt, why="target", **base))
    if not holding and trig:
        above = (t.get("trigger_kind") or "above") == "above"
        if (hi >= trig) if above else (lo <= trig):
            out.append(_sig(day, sym, "live_trigger", LIVE_SOURCE, tid, price, f"{sym} traded {'up' if above else 'down'} to "
                            f"${hi if above else lo:,.2f} today (last ${price:,.2f} at {clock} ET), {'over' if above else 'under'} its "
                            f"${trig:,.2f} trigger. It is a Buy only if the close is still {'over' if above else 'under'} it." + tail,
                            level=trig, why="trigger", **base))
    return out


_CLOSE_MATCH = {"live_target": lambda r: r["action"] == "sell" and (r.get("data") or {}).get("why") == "target",
                "live_trigger": lambda r: r["action"] == "buy",
                "live_stop": lambda r: (r.get("data") or {}).get("why") in ("stop", "broke")}


def live_vs_close(rows: list[dict], checked_through: str | None) -> dict:
    """Did the close agree with each live look? Pairs a live line with the close rule's line for the same tag and
    day. A day the close check has not covered yet is 'pending'. Counts only; nothing here is a back-test."""
    close = {}
    for r in rows:
        if r.get("source") == "tag":
            close.setdefault((r["day"], r["symbol"], str(r.get("source_id") or "")), []).append(r)
    out = []
    for r in rows:
        if r.get("source") != LIVE_SOURCE or r["action"] not in _CLOSE_MATCH:
            continue
        hit = next((c for c in close.get((r["day"], r["symbol"], str(r.get("source_id") or "")), []) if _CLOSE_MATCH[r["action"]](c)), None)
        level = (r.get("data") or {}).get("level")
        row = {"day": r["day"], "symbol": r["symbol"], "action": r["action"], "level": level, "live_px": r.get("price"),
               "close_px": hit.get("price") if hit else None,
               "agreed": True if hit else (None if not checked_through or r["day"] > checked_through else False)}
        row["close_vs_level"] = (hit["price"] / level - 1) if hit and level and hit.get("price") else None
        out.append(row)
    done = [x for x in out if x["agreed"] is not None]
    return {"rows": out, "looks": len(out), "agreed": sum(x["agreed"] is True for x in out),
            "not_agreed": sum(x["agreed"] is False for x in out), "pending": len(out) - len(done),
            "words": "Agreed means the close rule gave the same call that day. Not agreed means the price came back before "
                     "the close, so acting on the live look would have been early. A count, not a back-test."}


def alpaca_snapshots(key_id: str, secret: str, symbols: list[str], today: str, feed: str = "iex", client=None) -> tuple[dict, str | None]:
    """Latest trade and today's range for each symbol from Alpaca's snapshot endpoint (read-only market data; no
    order is ever placed). Only a trade from `today` counts. Returns (quotes, error); the error names a type or a
    status code, never a key."""
    import httpx
    own = client is None
    client = client or httpx.Client(timeout=15.0)
    h = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret}
    out, err = {}, None

    def day_of(ts):
        try:
            return datetime.fromisoformat(str(ts)[:19] + "+00:00").astimezone(NY).date().isoformat()
        except ValueError:
            return None
    try:
        for i in range(0, len(symbols), 100):
            try:
                r = client.get(SNAP_URL, params={"symbols": ",".join(symbols[i:i + 100]), "feed": feed}, headers=h)
            except Exception as e:
                err = type(e).__name__
                break
            if r.status_code != 200:
                err = f"http {r.status_code}"
                break
            j = r.json() or {}
            for sym, sn in (j.get("snapshots") if isinstance(j.get("snapshots"), dict) else j).items():
                if not isinstance(sn, dict):
                    continue
                lt, db, pb = sn.get("latestTrade") or {}, sn.get("dailyBar") or {}, sn.get("prevDailyBar") or {}
                if not lt.get("p") or day_of(lt.get("t")) != today:
                    continue                                   # no trade today on this feed: nothing to compare
                fresh = day_of(db.get("t")) == today
                out[sym] = {"price": float(lt["p"]), "day_high": float(db["h"]) if fresh and db.get("h") else None,
                            "day_low": float(db["l"]) if fresh and db.get("l") else None,
                            "prev_close": float((pb if fresh else db).get("c")) if (pb if fresh else db).get("c") else None,
                            "source": f"Alpaca {feed}"}
    finally:
        if own:
            client.close()
    return out, err


def rule_signals(cands: list[dict], watch_syms: set, day: str) -> list[dict]:
    """Today's rule calls as log lines: buys, and exits from the plan."""
    out = []
    for c in cands or []:
        rating = str((c.get("rec") or {}).get("rating") or "").upper()
        sym, book = c.get("symbol"), str(c.get("book") or "").replace("_", " ")
        price = c.get("price")
        if c.get("book") == "analyst":
            continue
        if rating in ("BUY", "ADD"):
            src = "watchlist" if sym in watch_syms else "rule"
            tg = ((c.get("plan") or {}).get("targets") or {})
            out.append(_sig(day, sym, "buy", src, c.get("id"), price,
                            f"Buy {sym} at the next open: the {book} rule triggered on the {day} close"
                            + (", and it was on the watchlist." if src == "watchlist" else "."),
                            stop=tg.get("stop") or c.get("stop"), target=tg.get("t1"), horizon=c.get("max_hold") or (c.get("plan") or {}).get("max_hold"),
                            book=c.get("book")))
        elif rating in ("SELL", "TRIM"):
            out.append(_sig(day, sym, "sell", "rule", c.get("id"), price,
                            f"{'Sell' if rating == 'SELL' else 'Trim'} {sym} at the next open: the {book} rule's exit "
                            f"({str(c.get('reason') or 'rule exit').replace('_', ' ')}). Cut it from the plan.", book=c.get("book")))
    return out


def repeat_sell(s: dict, last_action: str | None) -> bool:
    """A rule sell on a name whose newest buy-or-sell line is already a sell: the same call again, not a new one."""
    return s.get("action") == "sell" and s.get("source") == "rule" and last_action == "sell"


CLOSE_WORDS = {"target": "it reached its target", "stop": "it touched its stop", "time": "its time limit ran out",
               "rule exit": "the rule's exit fired"}


def pitch_results(rows: list[dict], since: str) -> list[dict]:
    """Buy pitches that closed on or after ``since``, as log lines: how the call ended and what it made against SPY
    over the same days. Logged on the day the pitch closed."""
    out = []
    for r in rows or []:
        t, day = r.get("track") or {}, str(r.get("closed_at") or "")
        if r.get("status") != "closed" or day < since or str(r.get("rating") or "").upper() in ("SELL", "TRIM") or t.get("ret") is None:
            continue
        vs = f" against SPY {t['spy']:+.1%} over the same days" if t.get("spy") is not None else ""
        out.append(_sig(day, r["symbol"], "result", "pitch", r["id"], r.get("close_price"),
                        f"Pitch closed: {r['symbol']} ({str(r.get('book') or '').replace('_', ' ')}), "
                        f"{CLOSE_WORDS.get(r.get('close_reason'), str(r.get('close_reason') or 'closed'))}. "
                        f"{t['ret']:+.1%} from the entry{vs}.", why=r.get("close_reason"), ret=t["ret"], spy=t.get("spy")))
    return out


def record_words(by_book: dict, book: str | None) -> str | None:
    """One sentence on how a rule's own pitches have done so far, for its next buy line."""
    a = (by_book or {}).get(book or "") or {}
    if not a.get("marked") or a.get("avg_excess_spy") is None:
        return None
    return (f"This rule's pitches so far: {a['marked']} scored, {a['avg_excess_spy']:+.1%} against SPY on average "
            "(a small sample, not a test).")


def fold_cuts(rows: list[dict]) -> list[dict]:
    """A day's "cut from watchlist" lines as one line: names that left the list with nothing happening are not
    signals, and one a row buried the buys and sells. Other lines pass through in order."""
    out, at = [], {}
    for r in rows:
        if r.get("action") != "cut_watchlist":
            out.append(r)
            continue
        g = at.get(r.get("day"))
        if g is None:
            g = at[r["day"]] = {**r, "symbols": [], "card": None, "paper_id": None, "price": None}
            out.append(g)
        g["symbols"].append(r["symbol"])
    for g in at.values():
        n = len(g["symbols"])
        if n > 1:
            g["symbol"] = f"{n} names"
            g["text"] = f"Cut from watchlist: {', '.join(sorted(g['symbols']))} left the list. No trade."
    return out


BOARD_KEY = "signals_board_msg"          # the open-pitches board's Discord message id, so it is edited and not re-sent
BOARD_MAX = 25
BOARD_WORDS = ("One message, rewritten after each close. A pitch listed here is still open under its plan: nothing new "
               "to do. New buys, sells and results are posted as their own messages. Research, not advice.")
LATE_WORDS = "Logged by an earlier run that did not post"


def open_board(rows: list[dict], day: str) -> dict:
    """Every open buy pitch as one embed: what it is, where it entered, its levels and how it stands against SPY.
    This is the "still a buy" message: it is edited in place, so a pitch that stays open is never sent again."""
    live = [r for r in rows or [] if r.get("status") in ("new", "active") and str(r.get("rating") or "").upper() not in ("SELL", "TRIM")]
    live.sort(key=lambda r: (str(r.get("as_of")), str(r.get("symbol"))), reverse=True)
    lines = []
    for r in live[:BOARD_MAX]:
        pl, t = r.get("plan") or {}, r.get("track") or {}
        bits = [f"**{r['symbol']}** {str(r.get('book') or '').replace('_', ' ')}, pitched {r.get('as_of')}"]
        if r.get("entry_open"):
            bits.append(f"in at ${r['entry_open']:,.2f}")
        else:
            bits.append("enters at the next open")
        if pl.get("stop"):
            bits.append(f"stop ${float(pl['stop']):,.2f}")
        if pl.get("t1"):
            bits.append(f"target ${float(pl['t1']):,.2f}")
        if pl.get("max_hold") and r.get("days_open") is not None:
            bits.append(f"day {r['days_open']} of {pl['max_hold']}")
        if t.get("ret") is not None:
            bits.append(f"{t['ret']:+.1%}" + (f" (SPY {t['spy']:+.1%})" if t.get("spy") is not None else ""))
        lines.append(", ".join(bits))
    if len(live) > BOARD_MAX:
        lines.append(f"and {len(live) - BOARD_MAX} more on the Pitches tab")
    body = "\n".join(lines) if lines else "No open buy pitches."
    return {"title": f"Open pitches after the {day} close ({len(live)})", "description": (body + "\n\n" + BOARD_WORDS)[:4000]}


WATCH_WHY = {"dropped": "nothing happened before its leave date", "exited": "its pitch closed"}


def watch_cuts(rows: list[dict], live: tuple, since: str) -> list[dict]:
    """Watchlist names that left the list on or after ``since`` (logged on the day they left)."""
    out = []
    for w in rows or []:
        left = str(w.get("updated") or "")[:10]
        if w.get("status") in live or not left or left < since:
            continue
        why = WATCH_WHY.get(w.get("status"), str(w.get("status") or "dropped").replace("_", " "))
        out.append(_sig(left, w["symbol"], "cut_watchlist", "watchlist", w["symbol"], (w.get("card") or {}).get("price"),
                        f"Cut from watchlist: {w['symbol']} left the list ({why}).", why=w.get("status")))
    return out


def portfolio_sync(holdings: list[dict], tags: list[dict], levels: dict | None = None) -> tuple[list[dict], list[int]]:
    """What portfolio mode does on one look (pure): the tags to add, one per open holding that has none, and the
    ids of auto tags whose holding is no longer open. A tag that already gave its Sell stays, closed, so the same
    holding is not tagged twice."""
    open_ids = {h["id"] for h in holdings if h.get("status") == "open"}
    have = {t.get("holding_id") for t in tags if t.get("holding_id") is not None}
    add = []
    for h in holdings:
        if h["id"] not in open_ids or h["id"] in have:
            continue
        lv = (levels or {}).get(h["id"]) or {}
        stop, tgt = lv.get("stop"), lv.get("target")
        if stop and tgt and stop >= tgt:
            tgt = None
        note = f"in the portfolio since {h.get('opened') or 'an unknown day'}" + (f"; levels from pitch {lv['pitch']}" if lv.get("pitch") and (stop or tgt) else "; no levels, so it is watched against its 200-day average")
        add.append({"symbol": h["symbol"], "list": "portfolio", "stop": stop, "target": tgt, "note": note, "by": AUTO,
                    "holding_id": h["id"]})
    drop = [t["id"] for t in tags if t.get("by") == AUTO and t.get("holding_id") is not None and t["holding_id"] not in open_ids]
    return add, drop


# ------------------------------------------------------------------ the store
class SignalStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False, timeout=10.0)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        if "holding_id" not in {r["name"] for r in self.db.execute("PRAGMA table_info(tag)").fetchall()}:
            self.db.execute("ALTER TABLE tag ADD COLUMN holding_id INTEGER")      # added with portfolio mode
        self.db.commit()

    def q(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def x(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.lastrowid

    def tags(self, active_only: bool = False) -> list[dict]:
        sql = "SELECT * FROM tag" + (" WHERE state IN ('waiting','entered')" if active_only else "") + " ORDER BY id DESC"
        return self.q(sql)

    def add_tag(self, body: dict, holding_id: int | None = None) -> int:
        c = clean_tag(body)
        if holding_id is not None:
            c["holding_id"] = int(holding_id)
        names = [*c, "created", "updated"]
        return self.x(f"INSERT INTO tag ({','.join(names)}) VALUES ({','.join('?' * len(names))})", (*c.values(), now_iso(), now_iso()))

    def edit_tag(self, tid: int, body: dict) -> None:
        c = clean_tag(body, partial=True)
        if c:
            self.x(f"UPDATE tag SET {','.join(k + '=?' for k in c)}, updated=? WHERE id=?", (*c.values(), now_iso(), tid))

    def delete_tag(self, tid: int) -> None:
        self.x("DELETE FROM tag WHERE id=?", (tid,))

    def log(self, s: dict) -> int | None:
        """Idempotent: the same signal on the same day is logged once. Returns the new id, or None if it was there."""
        with self._lock:
            cur = self.db.execute("INSERT OR IGNORE INTO signal_log (day, at, symbol, action, source, source_id, price, text, data)"
                                  " VALUES (?,?,?,?,?,?,?,?,?)", (s["day"], now_iso(), s["symbol"], s["action"], s["source"],
                                                                 s["source_id"], s.get("price"), s["text"],
                                                                 json.dumps(s.get("data") or {}, default=str)))
            self.db.commit()
            return cur.lastrowid if cur.rowcount else None

    def mark(self, ids: list, value: str) -> None:
        """Note on each line what became of its Discord post: a message id, "posted", or "held" (logged by a run that
        does not post, so the next posting run sends it, marked late)."""
        for i in ids:
            if i:
                self.x("UPDATE signal_log SET posted=? WHERE id=?", (value, int(i)))

    def held(self, since: str) -> list[dict]:
        rows = self.q("SELECT * FROM signal_log WHERE posted='held' AND day>=? ORDER BY day, id", (since,))
        for r in rows:
            try:
                r["data"] = json.loads(r.get("data") or "{}")
            except ValueError:
                r["data"] = {}
        return rows

    def recent(self, limit: int = 300) -> list[dict]:
        rows = self.q("SELECT * FROM signal_log ORDER BY day DESC, id DESC LIMIT ?", (int(limit),))
        for r in rows:
            try:
                r["data"] = json.loads(r.get("data") or "{}")
            except ValueError:
                r["data"] = {}
            r["action_words"] = ACTIONS.get(r["action"], r["action"])
        return rows

    def close(self):
        with self._lock:
            self.db.close()


# ------------------------------------------------------------------ the desk side
class SignalsMixin:
    def signal_store(self) -> SignalStore:
        st = getattr(self, "_signal_store", None)
        if st is None:
            st = SignalStore(self.dir / "signals.sqlite3")
            self._signal_store = st
        return st

    # ---- portfolio mode: holdings tag themselves
    def auto_portfolio(self) -> bool:
        v = self.db.kv_get(KV_AUTO)
        if v is None:                                     # never switched on the page: the setting decides, on if unset
            v = getattr(self.s, "stocks_signals_auto_portfolio", None)
        return True if v is None else bool(v)

    def set_auto_portfolio(self, on: bool) -> dict:
        self.db.kv_set(KV_AUTO, bool(on))
        return self.sync_portfolio_tags()

    def _holding_levels(self, holdings: list[dict]) -> dict:
        out = {}
        for h in holdings:
            pid = h.get("pitch_id")
            if not pid or h.get("status") != "open":
                continue
            try:
                plan = (self.book.get(pid) or {}).get("plan") or {}
                out[h["id"]] = {"pitch": pid, "stop": plan.get("stop"), "target": (plan.get("targets") or {}).get("t1")}
            except Exception:
                continue
        return out

    def sync_portfolio_tags(self) -> dict:
        """Bring the portfolio tags in line with the open holdings. With the mode off, the auto tags are removed."""
        st = self.signal_store()
        on = self.auto_portfolio()
        tags = st.tags()
        if not on:
            drop = [t["id"] for t in tags if t.get("by") == AUTO]
            for tid in drop:
                st.delete_tag(tid)
            return {"on": False, "added": 0, "removed": len(drop)}
        holdings = self.portfolio.rows()
        add, drop = portfolio_sync(holdings, tags, self._holding_levels(holdings))
        n = 0
        for a in add:
            hid = a.pop("holding_id")
            try:
                st.add_tag(a, holding_id=hid)
                n += 1
            except ValueError as e:                       # a symbol the tag rules refuse: skip it, keep the rest
                log.info("stocks: portfolio tag skipped (%s)", e)
        for tid in drop:
            st.delete_tag(tid)
        return {"on": True, "added": n, "removed": len(drop)}

    # ---- the live look: the same levels against a live price, between closes
    def live_check_on(self) -> bool:
        v = self.db.kv_get(KV_LIVE)
        if v is None:                                     # never switched on the page: the setting decides, off if unset
            v = getattr(self.s, "stocks_signals_live", False)
        return bool(v)

    def set_live_check(self, on: bool) -> dict:
        self.db.kv_set(KV_LIVE, bool(on))
        return {"live_check": bool(on)}

    def _signals_live_due(self, now: datetime) -> bool:
        if not self.live_check_on():
            return False
        from abg.live.market_hours import is_trading_day
        if not is_trading_day(now.date()) or not (9, 35) <= (now.hour, now.minute) < (16, 0):
            return False
        every = max(5, int(getattr(self.s, "stocks_signals_live_minutes", 15) or 15))
        return time.time() - getattr(self, "_sig_live_at", 0.0) >= every * 60

    async def _signal_quotes(self, syms: list[str], today: str) -> tuple[dict, str, str | None]:
        import asyncio
        kid, sec = getattr(self.s, "alpaca_key_id", None), getattr(self.s, "alpaca_secret_key", None)
        if kid and sec:
            feed = str(getattr(self.s, "stocks_signals_live_feed", "iex") or "iex")
            q, err = await asyncio.to_thread(alpaca_snapshots, kid, sec, syms, today, feed)
            return q, f"Alpaca {feed}", err
        q = await self._quotes(syms)                      # no Alpaca keys: the desk's own quote feed
        return {k: {**v, "source": "desk quote feed"} for k, v in q.items() if v.get("price")}, "desk quote feed", None

    def _signals_webhook(self) -> str | None:
        """Where signals-log and live-look posts go: their own channel when one is set, else the desk's."""
        return getattr(self.s, "stocks_signals_webhook_url", None) or self._webhook()

    def _paper_webhook(self) -> str | None:
        """Where the bots' paper signals go: the paper channel when one is set, else the desk's."""
        from . import discord_style as DS
        return DS.channel(self.s, "paper")

    def _post_title(self, what: str) -> str:
        tag = (getattr(self.s, "stocks_tag", "") or "").strip()
        return ((f"[{tag}] " if tag else "") + what)[:256]

    async def post_bot_signals(self, today: str | None = None) -> dict:
        """Post the bots' paper signals dated today that have not been posted yet (one message, at most 15 lines).
        Off unless ABG_STOCKS_POST_BOTS is on and a channel is set. Never raises."""
        import asyncio
        url = self._paper_webhook()
        if not getattr(self.s, "stocks_post_bots", False) or not url:
            return {"posted": "off"}
        today = today or datetime.now(NY).date().isoformat()
        try:
            from abg.research_bot.desks import book_signals
            from abg.research_bot.tracker import Tracker

            def read():
                tr = Tracker.for_data_dir(Path(self.s.data_dir).expanduser())
                try:
                    return book_signals(tr, today, days=0, skip=(PAPER_ID,))
                finally:
                    tr.close()
            rows = await asyncio.to_thread(read)
            seen = list(self.db.kv_get(KV_BOTS_POSTED) or [])
            key = lambda r: f"{r['book_id']}|{r['ts']}|{r['symbol']}|{r['side']}"     # noqa: E731
            new = [r for r in reversed(rows) if key(r) not in set(seen)]
            if not new:
                return {"posted": "nothing new", "new": 0}
            px = lambda x: "not in data" if x is None else f"${float(x):,.2f}"       # noqa: E731
            lines = [f"**{r['book']}**{' (untested)' if r.get('untested') else ''}: {r['side']} {r['symbol']} at {px(r['price'])}"
                     + (f", stop {px(r['stop'])}" if r.get("stop") is not None else "") + (f". {r['why']}" if r.get("why") else "")
                     for r in new[:15]]
            more = f"\nand {len(new) - 15} more on the Signals page" if len(new) > 15 else ""
            e = {"title": self._post_title(f"Bot paper signals, {today}"), "description": ("\n".join(lines) + more + f"\n\n{BOTS_LABEL}")[:4000]}
            res = await self._post_to(url, [e], username="Research bots", kind="paper", title=f"Bot paper signals · {len(new)}")
            if res == "posted":
                self.db.kv_set(KV_BOTS_POSTED, (seen + [key(r) for r in new])[-2000:])
            return {"posted": res, "new": len(new)}
        except Exception as e:
            log.warning("stocks: bot signal post failed (%s)", type(e).__name__)
            return {"posted": "post failed", "error": type(e).__name__}

    async def check_signals_live(self, now: datetime | None = None, force: bool = False) -> dict:
        """One live look at every tagged name that has a level. Logs what is new (once a day per tag and level),
        changes no tag, posts nowhere but the dashboard."""
        now = now or datetime.now(NY)
        from abg.live.market_hours import is_trading_day
        today, clock = now.date().isoformat(), now.strftime("%H:%M")
        st = self.signal_store()
        open_ = is_trading_day(now.date()) and (9, 30) <= (now.hour, now.minute) < (16, 0)
        if not open_ and not force:
            return {"skipped": "the market is closed", "day": today}
        tags = [t for t in st.tags(active_only=True) if any(t.get(k) for k in ("stop", "target", "trigger"))]
        cap = int(getattr(self.s, "stocks_signals_live_max_names", 100) or 100)
        syms = sorted({t["symbol"] for t in tags})[:cap]
        quotes, source, err = (await self._signal_quotes(syms, today)) if syms else ({}, NA, None)
        new = []
        for t in tags:
            for s in check_tag_live(t, quotes.get(t["symbol"]), today, clock):
                lid = st.log(s)
                if lid:
                    s["log_id"] = lid
                    new.append(s)
        state = {"at": now.isoformat(timespec="seconds"), "day": today, "clock": clock, "tags": len(tags), "names": len(syms),
                 "quotes": len(quotes), "new": len(new), "source": source, "error": err, "market_open": bool(open_)}
        self.db.kv_set(KV_LIVE_STATE, state)
        posted = "dashboard"
        if new:
            try:
                self._broadcast("stocks_signals_live", {"new": new})
            except Exception:
                pass
        posted = await self._live_rollup(new, now)
        return {**state, "list": new, "posted": posted}

    async def _live_rollup(self, new: list[dict], now: datetime) -> str:
        """The live look's Discord post: new crossings wait in a roll-up that posts at most every
        stocks_signals_live_rollup_minutes (30), and once more from 15:45 so the day's last ones are not held overnight."""
        if not (getattr(self.s, "stocks_post_signals", False) and self._signals_webhook()):
            return "dashboard"
        today = now.date().isoformat()
        box = self.db.kv_get(KV_ROLLUP) or {}
        if box.get("day") != today:
            box = {"day": today, "pending": [], "last": None, "since": None}
        for s_ in new:                                    # each line is new once a day per tag and level
            box["pending"].append(f"**{ACTIONS.get(s_['action'], s_['action'])}** {s_['text']}")
            box["since"] = box["since"] or now.strftime("%H:%M")
        every = max(5, int(getattr(self.s, "stocks_signals_live_rollup_minutes", 30) or 30))
        last = datetime.fromisoformat(box["last"]) if box.get("last") else None
        due = box["pending"] and (last is None and (now.hour, now.minute) >= (10, 0) or last is not None and (now - last).total_seconds() >= every * 60
                                  or (now.hour, now.minute) >= (15, 45))
        if not due:
            self.db.kv_set(KV_ROLLUP, box)
            return f"waiting for the roll-up ({len(box['pending'])})" if box["pending"] else "nothing new"
        lines, n = box["pending"][:20], len(box["pending"])
        more = f"\nand {n - 20} more on the Signals page" if n > 20 else ""
        e = {"title": self._post_title(f"Live look, {box['since']} to {now:%H:%M} ET"), "description": ("\n".join(lines) + more + f"\n\n{LIVE_LABEL}")[:4000]}
        res = await self._post_to(self._signals_webhook(), [e], kind="signals", title=f"Live look roll-up · {n} crossing{'s' if n != 1 else ''}")
        box.update(pending=[] if res == "posted" else box["pending"], last=now.isoformat(timespec="seconds"), since=None if res == "posted" else box["since"])
        self.db.kv_set(KV_ROLLUP, box)
        return res

    def _options_for(self, sym: str, call: str, h: int | None, levels: dict, as_of: str) -> dict | None:
        f = self.dir / "options" / f"{sym.replace('^', '_')}.json"
        if not f.exists():
            return None
        b = {"symbol": sym, "technical": {"as_of": as_of}, "horizon": {"hold_days": h or 21}, "call": {"call": call},
             "levels": levels}
        try:
            return self.brief_options(b, self.brief_scenarios(b))
        except Exception as e:
            log.info("stocks: signal options for %s failed (%s)", sym, type(e).__name__)
            return None

    def _paper(self, signals: list[dict]) -> dict:
        """Buys go to the research bot's paper tracker; open paper trades are re-filled on the latest daily bars."""
        import pandas as pd
        from abg.research_bot.costs import CostModel
        from abg.research_bot.paper import Signal, fill
        from abg.research_bot.tracker import Tracker
        data_dir = self.dir.parent
        tr = Tracker.for_data_dir(data_dir)
        try:
            ver = tr.define_strategy(PAPER_ID, "Signals log (paper)", "swing", "long", "signals_log", {}, PAPER_RULES)
            st = self.signal_store()
            for s in signals:
                if s["action"] != "buy" or not s.get("price") or not s.get("log_id"):
                    continue
                d = s.get("data") or {}
                sig = Signal(pd.Timestamp(s["day"]), s["symbol"], "long", float(s["price"]), stop=d.get("stop"),
                             target=d.get("target"), max_bars=int(d.get("horizon") or 21), reason=s["text"][:200],
                             meta={"source": s["source"], "log_id": s["log_id"]})
                sid = tr.add_signal("strategy", PAPER_ID, ver, sig)
                if sid:
                    st.x("UPDATE signal_log SET paper_id=? WHERE id=?", (sid, s["log_id"]))
            n_open = n_closed = 0
            cost = CostModel(latency_bars=1)
            for r in tr.signals("strategy", PAPER_ID, ver):
                if r.get("fill_status") == "closed":
                    n_closed += 1
                    continue
                bars = self.store.frame(r["symbol"])
                if bars is None or len(bars) < 2:
                    continue
                sig = Signal(pd.Timestamp(r["ts"]), r["symbol"], "long", float(r["price"]), stop=r.get("stop"),
                             target=r.get("target"), max_bars=r.get("max_bars"))
                f = fill(sig, bars[bars["close"].notna()], cost)
                if f.get("status") in ("open", "closed"):
                    tr.record_fill(r["id"], f)
                    n_closed += f["status"] == "closed"
                    n_open += f["status"] == "open"
            return {"strategy": PAPER_ID, "version": ver, "open": n_open, "closed": n_closed,
                    "link": f"#/bot/strategy/{PAPER_ID}/{ver}"}
        finally:
            tr.close()

    async def check_signals(self, post: bool | None = None, hold: bool = False) -> dict:
        """Run every signal rule on the last close, log what is new, feed the paper tracker, and post if switched on.
        ``hold`` is for a pass that must not post (the morning catch-up): its new lines are kept back and go out with
        the next posting run, marked late, so a signal found there is no longer logged and never sent."""
        import asyncio
        out = await asyncio.to_thread(self._check_signals_sync)
        st = self.signal_store()
        on = bool(getattr(self.s, "stocks_post_signals", False))
        want = on if post is None else post
        out["posted"] = "dashboard"
        ids = [s.get("log_id") for s in out["new"]]
        if hold and on:
            st.mark(ids, "held")
        late = []
        if want and self._signals_webhook():
            from datetime import timedelta
            late = [r for r in st.held((date.fromisoformat(out["day"]) - timedelta(days=5)).isoformat()) if r["id"] not in ids]
        out["late"] = len(late)
        if want and (out["new"] or late) and self._signals_webhook():
            lines = [f"**{ACTIONS.get(s['action'], s['action'])}** {s['text']}" + (f"\n  Or: {s['options']}" if s.get("options") else "")
                     for s in fold_cuts(out["new"])]
            lines += [f"**{ACTIONS.get(r['action'], r['action'])}** ({LATE_WORDS}, for the {r['day']} close"
                      + ("; the tested entry at the next open may have passed" if r["action"] in ("buy", "sell") else "")
                      + f") {r['text']}" for r in fold_cuts(late)]
            tag = (getattr(self.s, "stocks_tag", "") or "").strip()
            e = {"title": ((f"[{tag}] " if tag else "") + f"Signals log, {out['day']}")[:256],
                 "description": ("\n".join(lines[:15]) + f"\n\n{LABEL}")[:4000]}
            n = len(out["new"]) + len(late)
            out["posted"] = await self._post_to(self._signals_webhook(), [e], kind="signals", title=f"Signals log · {n} new")
            if out["posted"] == "posted":
                st.mark(ids + [r["id"] for r in late], getattr(self, "last_post_id", None) or "posted")
        if want and self._signals_webhook():
            try:
                out["board"] = await self.post_open_board(out["day"])
            except Exception as e:
                log.info("stocks: open-pitches board not updated (%s)", type(e).__name__)
        if post is None or post:
            out["bots"] = await self.post_bot_signals()
        return out

    async def post_open_board(self, day: str) -> str:
        """The open-pitches board: one Discord message, rewritten in place. A new one is sent (without a notification)
        only the first time, or when the old one can no longer be edited (deleted, or the channel changed)."""
        import asyncio
        rows = await asyncio.to_thread(self.mark_pitches)
        e = open_board(rows, day)
        tag = (getattr(self.s, "stocks_tag", "") or "").strip()
        if tag:
            e["title"] = f"[{tag}] {e['title']}"[:256]
        mid = self.db.kv_get(BOARD_KEY)
        if mid and await self._post_to(self._signals_webhook(), [e], kind="signals", title="Open pitches", edit=str(mid)) == "posted":
            return "edited"
        res = await self._post_to(self._signals_webhook(), [e], kind="signals", title="Open pitches", silent=True)
        if res == "posted" and getattr(self, "last_post_id", None):
            self.db.kv_set(BOARD_KEY, self.last_post_id)
        return res

    def _check_signals_sync(self) -> dict:
        from . import watchlist as WL
        st = self.signal_store()
        try:
            self.sync_portfolio_tags()
        except Exception as e:
            log.info("stocks: portfolio tags not synced (%s)", type(e).__name__)
        scr = self.screen_rows()
        day = (self.screen_meta() or {}).get("day") or datetime.now(NY).date().isoformat()
        sigs = []
        for t in st.tags(active_only=True):
            r = scr.get(t["symbol"]) or {}
            close = r.get("close")
            if close is None:
                try:
                    df = self.store.frame(t["symbol"])
                    df = df[df["close"].notna()]
                    close = float(df["close"].iloc[-1]) if len(df) else None
                except Exception:
                    close = None
            new, change = check_tag(t, close, r.get("sma200"), day)
            sigs += new
            if change:
                st.x(f"UPDATE tag SET {','.join(k + '=?' for k in change)}, updated=? WHERE id=?", (*change.values(), now_iso(), t["id"]))
        today = self.today() or {}
        cands = today.get("candidates") or []
        cday = (today.get("state") or {}).get("date")
        watch = self.watch_rows()
        live_syms = {w["symbol"] for w in watch if w.get("status") in WL.LIVE}
        if cday:
            sigs += rule_signals(cands, live_syms, cday)
        from datetime import timedelta
        since = (date.fromisoformat(day) - timedelta(days=5)).isoformat()
        sigs += watch_cuts(watch, WL.LIVE, since)
        try:                                               # how each call ended, and each rule's record so far (added Dec 29 2026)
            from . import pitchbook as PB
            pitched = self.mark_pitches()
            sigs += pitch_results(pitched, since)
            by_book = PB.track_record([r for r in pitched if not PB.is_exit(r)])["by_book"]
        except Exception as e:
            log.info("stocks: pitch results not added (%s)", type(e).__name__)
            by_book = {}
        from . import ml_shadow as MS
        lat = MS.latest(self.dir)
        new = []
        for s in sigs:
            if s["action"] == "sell" and s["source"] == "rule":
                last = st.q("SELECT action FROM signal_log WHERE symbol=? AND action IN ('buy','sell') AND day<? "
                            "ORDER BY day DESC, id DESC LIMIT 1", (s["symbol"], s["day"]))
                if repeat_sell(s, last[0]["action"] if last else None):
                    continue
            if s["action"] == "buy" and s["source"] in ("rule", "watchlist"):
                words = record_words(by_book, s["data"].get("book"))
                if words:
                    s["text"] += " " + words
            if s["action"] in ("buy", "sell"):
                d = s["data"]
                op = self._options_for(s["symbol"], "Buy" if s["action"] == "buy" else "Sell", d.get("horizon"),
                                       {"entry_ref": s.get("price"), "stop": d.get("stop"), "t1": d.get("target")}, s["day"])
                if op and op.get("available"):
                    d["options"] = op.get("text")
                    d["options_label"] = op.get("label")
                try:
                    ml = MS.for_any(self.dir, self.store.frame, s["symbol"], self.cfg.get("benchmark", "SPY"), self.u.non_stock()) if lat else None
                except Exception:
                    ml = None
                if ml and ml.get("scored"):
                    d["ml_pct"] = ml["pct"]
                    d["ml_out_of_sample"] = bool(ml.get("out_of_sample"))
            lid = st.log(s)
            if lid:
                s["log_id"] = lid
                s["options"] = s["data"].get("options")
                new.append(s)
        try:
            paper = self._paper(new)
        except Exception as e:
            log.info("stocks: signals paper tracker failed (%s)", type(e).__name__)
            paper = {"error": type(e).__name__}
        return {"day": day, "checked_tags": len(st.tags(active_only=True)), "found": len(sigs), "new": new, "paper": paper}

    def signals_view(self) -> dict:
        st = self.signal_store()
        try:
            auto = self.auto_portfolio()
        except Exception:
            auto = False
        log_rows = st.recent()
        try:
            live_on, live_state = self.live_check_on(), self.db.kv_get(KV_LIVE_STATE)
            every = max(5, int(getattr(self.s, "stocks_signals_live_minutes", 15) or 15))
            record = live_vs_close(log_rows, (self.screen_meta() or {}).get("day"))
        except Exception:
            live_on, live_state, every, record = False, None, 15, None
        try:                                               # added key: what the bots' books signalled this week (read-only)
            from abg.research_bot.desks import book_signals
            from abg.research_bot.tracker import Tracker
            tr = Tracker.for_data_dir(Path(self.s.data_dir).expanduser())
            books = book_signals(tr, datetime.now(NY).date().isoformat(), skip=(PAPER_ID,))
        except Exception:
            books = []
        try:                                               # added key: the kept paper books' next month-end windows (read-only)
            from abg.research_bot.desks import paper_plan
            plan = paper_plan(Path(self.s.data_dir).expanduser())
        except Exception:
            plan = []
        try:                                               # added key on each log row: the line as a small pitch card
            by_id = {str(t["id"]): t for t in st.tags()}
            screen = self.screen_rows() or {}
            rr_min = float(self._pitch_cfg().get("min_rr", 2.0)) if hasattr(self, "_pitch_cfg") else 2.0
            for r in log_rows:
                tag = by_id.get(str(r.get("source_id"))) if r.get("source") == "tag" else None
                r["card"] = pitch_card(r, tag, (screen.get(r["symbol"]) or {}).get("atr14"), rr_min)
        except Exception as e:
            log.info("stocks: signal cards failed (%s)", type(e).__name__)
        return {"label": LABEL, "actions": ACTIONS, "lists": LISTS, "tags": st.tags(), "log": fold_cuts(log_rows), "book_signals": books, "paper_plan": plan, "card_label": CARD_LABEL,
                "book_words": "Paper signals from the bots' books in the last 7 days. A book marked untested has not passed its tests.",
                "live_check": live_on, "live_state": live_state, "live_minutes": every, "live_label": LIVE_LABEL,
                "live_record": record, "live_source": LIVE_SOURCE,
                "auto_portfolio": auto, "auto_by": AUTO,
                "auto_words": "Portfolio mode: every open holding is tagged by itself and leaves the list when it is closed.",
                "paper_rules": PAPER_RULES, "paper_link": f"#/bot/strategy/{PAPER_ID}/1",
                "discord": bool(getattr(self.s, "stocks_post_signals", False)),
                "discord_bots": bool(getattr(self.s, "stocks_post_bots", False)), "discord_channel": bool(self._signals_webhook()),
                "schedule": "checked after the 16:20 ET daily pass, and on demand with Check now"}
