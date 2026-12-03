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
           "cut_portfolio": "Cut from portfolio", "review": "Review"}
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

    async def check_signals(self, post: bool | None = None) -> dict:
        """Run every signal rule on the last close, log what is new, feed the paper tracker, and post if switched on."""
        import asyncio
        out = await asyncio.to_thread(self._check_signals_sync)
        want = getattr(self.s, "stocks_post_signals", False) if post is None else post
        out["posted"] = "dashboard"
        if want and out["new"] and self._webhook():
            lines = [f"**{ACTIONS.get(s['action'], s['action'])}** {s['text']}" + (f"\n  Or: {s['options']}" if s.get("options") else "")
                     for s in out["new"]][:15]
            tag = (getattr(self.s, "stocks_tag", "") or "").strip()
            e = {"title": ((f"[{tag}] " if tag else "") + f"Signals log, {out['day']}")[:256],
                 "description": ("\n".join(lines) + f"\n\n{LABEL}")[:4000]}
            out["posted"] = await self._post_to(self._webhook(), [e])
        return out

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
        sigs += watch_cuts(watch, WL.LIVE, (date.fromisoformat(day) - timedelta(days=5)).isoformat())
        from . import ml_shadow as MS
        lat = MS.latest(self.dir)
        new = []
        for s in sigs:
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
        return {"label": LABEL, "actions": ACTIONS, "lists": LISTS, "tags": st.tags(), "log": st.recent(),
                "auto_portfolio": auto, "auto_by": AUTO,
                "auto_words": "Portfolio mode: every open holding is tagged by itself and leaves the list when it is closed.",
                "paper_rules": PAPER_RULES, "paper_link": f"#/bot/strategy/{PAPER_ID}/1",
                "discord": bool(getattr(self.s, "stocks_post_signals", False)),
                "schedule": "checked after the 16:20 ET daily pass, and on demand with Check now"}
