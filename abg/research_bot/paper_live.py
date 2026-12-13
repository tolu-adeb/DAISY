"""The paper accounts through the day, and one page of detail per kept paper book.

Display only. The paper accounts (scripts/paper_orders.py) trade on the close, as the back-tests do; this module marks
the shares they already hold to live prices so the account can be watched during the session. Nothing is decided,
ordered or stored here, and no order is ever sent anywhere. Market data is read-only (Alpaca's free IEX feed).
Research, not a signal. Research, not advice.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"
LIVE_NOTE = ("Live view for display. The paper accounts trade only at the close, by the tested rules; these numbers mark the "
             "shares already held to the latest price. Today's T-bill interest on cash is left out until the close.")
_CACHE: dict = {}                      # "feed" -> (monotonic time, quotes, bars, error): one market-data call a half minute


def _load(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


START_EQUITY = 100_000.0
FOLLOW_NOTE = ("A $100,000 paper account that follows this book's tracked daily return after costs (scripts/paper_track.py). Its holdings are "
               "not listed share by share, so there are no single orders to show. Nothing is sent to a broker.")
MIN_PRICED = 0.90                      # a live mark needs live prices for at least this share of the book's gross holdings


def follow_account(paper: Path, book: str) -> dict | None:
    """A $100,000 account for a tracked book that has no order book of its own: its value is the tracker's own daily
    returns compounded from the tracking start. With a holdings file beside it (holdings_<book>.json: the weights held
    in the next session), it can also be marked to live prices. None when the tracker stores no returns for it."""
    rec, csv = _load(paper / f"{book}.json"), paper / f"{book}.csv"
    if not isinstance(rec, dict) or not csv.exists() or rec.get("status") == "data fetch failed":
        return None
    eq, curve = START_EQUITY, []
    try:
        for line in csv.read_text().splitlines()[1:]:
            day, r = line.split(",")[:2]
            eq *= 1 + float(r)
            curve.append([day[:10], round(eq, 2)])
    except ValueError:
        return None
    if not curve:
        return None
    h = _load(paper / f"holdings_{book}.json")
    w = h.get("weights") if isinstance(h, dict) and isinstance(h.get("weights"), dict) else None
    fresh = bool(w is not None and h.get("as_of") == curve[-1][0])       # the weights must be the ones entered at the last tracked close
    return {"book": book, "kind": "follows the tracked return", "paper_only": True, "sent_to_broker": False, "track_from": rec.get("track_from"),
            "as_of": curve[-1][0], "start_equity": START_EQUITY, "equity": round(eq, 2), "pnl": round(eq - START_EQUITY, 2),
            "total_return": round(eq / START_EQUITY - 1, 5), "positions": None, "cash": None, "orders": [], "curve": curve,
            "weights": {str(k): float(v) for k, v in w.items()} if fresh else None,
            "weights_note": None if fresh else ("holdings for the next session are not stored for this book" if w is None else
                                                f"stored holdings are from {h.get('as_of')}, not the last tracked close"),
            "flags": list(rec.get("flags") or []), "tier": rec.get("tier"), "note": FOLLOW_NOTE,
            "parts": rec["parts"] if isinstance(rec.get("parts"), dict) else None, "parts_note": rec.get("parts_note"),
            "spy_overlay": rec.get("spy_overlay_weight_now") if fresh else None,
            "mood_applied": (rec.get("mood_now") or {}).get("applied") if isinstance(rec.get("mood_now"), dict) else None}


def accounts(data_dir: Path) -> dict[str, dict]:
    """Every paper account: the order books scripts/paper_orders.py writes, then a return-following account for every
    other book the tracker follows."""
    paper, out = Path(data_dir) / "research" / "paper", {}
    for f in sorted(paper.glob("orders_*.json")):
        o = _load(f)
        if isinstance(o, dict) and o.get("sent_to_broker") is False and isinstance(o.get("positions"), list):
            out[f.stem[len("orders_"):]] = o
    for f in sorted(paper.glob("*.json")):
        if f.stem.startswith(("orders_", "holdings_")) or f.stem in out:
            continue
        a = follow_account(paper, f.stem)
        if a is not None:
            out[f.stem] = a
    return out


def mark_weights(acct: dict, quotes: dict) -> dict:
    """A return-following account marked to live prices from its stored weights: today's move is the weighted move of
    each holding from its last close. Holdings with no live trade count as flat; below MIN_PRICED of gross it is not shown."""
    eq, w = acct.get("equity"), acct.get("weights")
    base = {"as_of": acct.get("as_of"), "close_value": eq, "holding": None, "line": [], "in_cash": False}
    if not w:
        return {**base, "available": False, "why": acct.get("weights_note") or "holdings are not stored for this book"}
    w = dict(w)
    if acct.get("spy_overlay"):                                     # the beta overlay sits outside the logged holdings
        w["SPY"] = w.get("SPY", 0.0) + float(acct["spy_overlay"])
    gross = sum(abs(x) for x in w.values())
    if gross < 1e-9:
        return {**base, "available": True, "value": eq, "today": 0.0, "today_pct": 0.0, "in_cash": True, "priced": 1.0}
    move, priced, delayed = 0.0, 0.0, 0.0
    for sym, x in w.items():
        q = quotes.get(sym) or {}
        if q.get("price") and q.get("prev_close"):
            move += x * (q["price"] / q["prev_close"] - 1)
            priced += abs(x)
            delayed += abs(x) if q.get("delayed") else 0.0
    share = priced / gross
    if share < MIN_PRICED:
        return {**base, "available": False, "why": f"live prices cover only {share:.0%} of its holdings today"}
    return {**base, "available": True, "value": round(eq * (1 + move), 2), "today": round(eq * move, 2), "today_pct": round(move, 5),
            "since_start": round(eq * (1 + move) - acct["start_equity"], 2), "priced": round(share, 3), "names": len(w),
            "delayed": round(delayed / gross, 3) if delayed else 0.0,
            "why_partial": (f"{share:.0%} of holdings priced live; the rest counted flat" if share < 0.999 else None)}


FUTURES_WHY = "futures book: no live NQ/ES price feed yet (Alpaca has no futures), so no live mark"


def _from_today(acct: dict, move: float, base_extra: dict | None = None) -> dict:
    eq = acct.get("equity")
    return {"as_of": acct.get("as_of"), "close_value": eq, "holding": None, "line": [], "in_cash": False, "available": True,
            "value": round(eq * (1 + move), 2), "today": round(eq * move, 2), "today_pct": round(move, 5),
            "since_start": round(eq * (1 + move) - acct["start_equity"], 2), **(base_extra or {})}


DAY_BOOKS = {"noise_lev_long": "noise", "noise_lev_both_short3x": "noise_ls", "noise_day4_both": "noise_4e"}      # day book -> its watcher's state file prefix
DAY_SIZED = {"noise_lev_both_short3x_x2": ("noise_lev_both_short3x", 2), "noise_lev_both_short3x_x3": ("noise_lev_both_short3x", 3),
             "noise_day4_both_x2": ("noise_day4_both", 2), "noise_day4_both_x3": ("noise_day4_both", 3)}


def mark_day_leg(acct: dict, data_dir: Path, quotes: dict, day: str, book: str = "noise_lev_long") -> dict:
    """A day book from its live watcher: closed trades' leg result today plus open trades (long or short) marked to the
    ETF's latest trade; each sleeve is an equal share of the book (as paper_track scores it)."""
    from . import live_signals as LS
    st = _load(LS.folder(data_dir) / f"{DAY_BOOKS[book]}-{day}.json")
    if not isinstance(st, dict):
        return {"as_of": acct.get("as_of"), "close_value": acct.get("equity"), "available": False, "why": "the day watcher has not run today"}
    move, open_ = 0.0, []
    share = 1 / max(len(st.get("syms") or {}), 2)                 # 2 sleeves (SPY, QQQ) or 4 (+ XLK, SOXX)
    for r in LS.trades(data_dir):
        if r.get("strategy") == book and r.get("day") == day and r.get("leg_pnl") is not None:
            move += share * float(r["leg_pnl"])
    for ss in (st.get("syms") or {}).values():
        t = ss.get("trade")
        if t:
            sym = t.get("ex") or ("UPRO" if "-SPY-" in t["id"] else "TQQQ")
            px = (quotes.get(sym) or {}).get("price")
            if not px:
                return {"as_of": acct.get("as_of"), "close_value": acct.get("equity"), "available": False, "why": f"no live trade today for {sym}"}
            move += share * t["w"] * t.get("side", 1) * (px / t["entry_x"] - 1)
            open_.append(sym)
    return _from_today(acct, move, {"holding": open_ or None, "in_cash": not open_, "why_partial": "from the live day watcher's paper trades (before costs on open trades)"})


def mark_parts(name: str, acct: dict, marks: dict, quotes: dict | None = None) -> dict:
    """A mix of tracked books: today's move = sum of weight x each part's live move. Futures parts have no live feed
    and count flat (said on the mark); any other unpriced part leaves the mix unpriced."""
    move, flat = 0.0, []
    q = (quotes or {}).get("SPY") or {}
    if q.get("price") and q.get("prev_close"):                       # a blend's SPY part is SPY itself
        marks = {**marks, "SPY": {"available": True, "today_pct": q["price"] / q["prev_close"] - 1}}
    for part, w in acct["parts"].items():
        m = marks.get(part) or {}
        if m.get("available") and m.get("today_pct") is not None:
            move += float(w) * m["today_pct"]
        elif part.startswith("fut_"):
            flat.append(f"{w} x {part}")
        else:
            return {"as_of": acct.get("as_of"), "close_value": acct.get("equity"), "available": False,
                    "why": f"part {part} has no live mark ({m.get('why') or 'not tracked'})"}
    note = "; ".join(x for x in (acct.get("parts_note"), ("futures parts counted flat (no live futures feed): " + ", ".join(flat)) if flat else None) if x)
    return _from_today(acct, move, {"why_partial": note or None})


def mark(acct: dict, quotes: dict, bars: dict) -> dict:
    """One account marked to live prices. ``quotes``: symbol -> {price, prev_close}. ``bars``: symbol -> [[hh:mm, close]].
    A held symbol with no live trade makes the live value "not in data" rather than a guess."""
    if acct.get("positions") is None:
        return mark_weights(acct, quotes)
    pos = [p for p in acct.get("positions") or [] if p.get("shares")]
    eq, cash = acct.get("equity"), acct.get("cash")
    base = {"as_of": acct.get("as_of"), "close_value": eq, "holding": [{"symbol": p["symbol"], "shares": p["shares"]} for p in pos]}
    if eq is None or cash is None:
        return {**base, "available": False, "why": "the account file stores no value"}
    missing = [p["symbol"] for p in pos if not (quotes.get(p["symbol"]) or {}).get("price")]
    if missing:
        return {**base, "available": False, "why": f"no live trade today for {', '.join(missing)}"}
    value = cash + sum(p["shares"] * quotes[p["symbol"]]["price"] for p in pos)
    line = []
    if pos:
        times = sorted(set.intersection(*[{t for t, _ in bars.get(p["symbol"]) or []} for p in pos]))
        look = {p["symbol"]: dict(bars.get(p["symbol"]) or []) for p in pos}
        line = [[t, round(cash + sum(p["shares"] * look[p["symbol"]][t] for p in pos), 2)] for t in times]
    return {**base, "available": True, "value": round(value, 2), "today": round(value - eq, 2), "today_pct": round(value / eq - 1, 5) if eq else None,
            "since_start": round(value - acct["start_equity"], 2) if acct.get("start_equity") else None, "line": line,
            "prices": {p["symbol"]: round(quotes[p["symbol"]]["price"], 2) for p in pos}, "in_cash": not pos}


def intraday_bars(key_id: str, secret: str, symbols: list[str], day: str, client=None) -> tuple[dict, str | None]:
    """Today's 5-minute closes for each symbol ([[hh:mm ET, close], ...]) during regular hours. Returns (bars, error);
    the error names a type or a status code, never a key."""
    import httpx
    own = client is None
    client = client or httpx.Client(timeout=15.0)
    out, err = {}, None
    start = datetime.fromisoformat(f"{day}T09:30:00").replace(tzinfo=NY).isoformat()
    try:
        r = client.get(BARS_URL, params={"symbols": ",".join(symbols), "timeframe": "5Min", "start": start, "feed": "iex", "limit": 1000},
                       headers={"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret})
        if r.status_code != 200:
            err = f"http {r.status_code}"
        else:
            for sym, rows in ((r.json() or {}).get("bars") or {}).items():
                pts = []
                for b in rows:
                    t = datetime.fromisoformat(str(b["t"])[:19] + "+00:00").astimezone(NY)
                    if t.date().isoformat() == day and "09:30" <= t.strftime("%H:%M") < "16:00":
                        pts.append([t.strftime("%H:%M"), float(b["c"])])
                out[sym] = pts
    except Exception as e:
        err = type(e).__name__
    finally:
        if own:
            client.close()
    return out, err


def live(data_dir: Path, settings, now: datetime | None = None, fetch=None) -> dict:
    """Every paper account marked to live prices. ``fetch(symbols, day) -> (quotes, bars, error)`` is for tests."""
    now = now or datetime.now(NY)
    accts = accounts(data_dir)
    base = {"label": "Research, not a signal. Research, not advice.", "note": LIVE_NOTE, "source": "Alpaca IEX", "as_of": now.strftime("%H:%M"),
            "day": now.date().isoformat(), "paper_only": True, "sent_to_broker": False}
    if not accts:
        return {**base, "available": False, "why": "no paper account on this server yet: they fill in after the next paper run", "books": {}}
    held = sorted({p["symbol"] for a in accts.values() for p in a.get("positions") or [] if p.get("shares")})    # share-level accounts: also drawn as a line
    syms = sorted(set(held) | {s_ for a in accts.values() for s_ in (a.get("weights") or {})} | {"SPY", "UPRO", "TQQQ", "TECL", "SOXL"})
    quotes, bars, err = {}, {}, None
    if syms:
        if fetch is None:
            kid, sec = getattr(settings, "alpaca_key_id", None), getattr(settings, "alpaca_secret_key", None)
            if not kid or not sec:
                return {**base, "available": False, "why": "no market-data key on this server", "books": {}}
            hit = _CACHE.get("feed")
            if hit and time.monotonic() - hit[0] < 30 and hit[4] == (tuple(syms), base["day"]):
                quotes, bars, err = hit[1], hit[2], hit[3]
            else:
                from abg.stocks.signals import alpaca_snapshots
                quotes, err = alpaca_snapshots(kid, sec, syms, base["day"], "iex")
                miss = [x for x in syms if x not in quotes]
                if miss and not err:                                # thin names IEX did not trade today: SIP, 16 minutes delayed
                    extra, err3 = sip_delayed(kid, sec, miss, now)
                    quotes = {**quotes, **extra}
                    err = err or err3
                bars, err2 = intraday_bars(kid, sec, held, base["day"]) if held else ({}, None)
                err = err or err2
                _CACHE["feed"] = (time.monotonic(), quotes, bars, err, (tuple(syms), base["day"]))
        else:
            quotes, bars, err = fetch(syms, base["day"])
    marks = {b: mark(a, quotes, bars) for b, a in accts.items()}
    for b, a in accts.items():
        if b.startswith("fut_"):
            marks[b] = {**marks[b], "available": False, "why": FUTURES_WHY}
        elif b in DAY_BOOKS and not a.get("weights"):
            marks[b] = mark_day_leg(a, Path(data_dir), quotes, base["day"], b)
    for b, (src, k) in DAY_SIZED.items():                          # batch 192 sizes: k x the 1x book's live move
        if b in accts and (marks.get(src) or {}).get("available"):
            marks[b] = _from_today(accts[b], k * marks[src]["today_pct"], {"why_partial": f"{k}x {src}'s live move"})
    for b, a in accts.items():
        if b == "mood_overlay" and not marks[b].get("available") and a.get("mood_applied") is not None and (marks.get("blend_v25a") or {}).get("available"):
            marks[b] = _from_today(a, float(a["mood_applied"]) * marks["blend_v25a"]["today_pct"], {"why_partial": f"blend_v25a's live move x mood weight {a['mood_applied']}"})
    for b, a in accts.items():                                      # mixes last: they read their parts' marks
        if a.get("parts") and not marks[b].get("available"):
            marks[b] = mark_parts(b, a, marks, quotes)
    return {**base, "available": True, "error": err, "books": marks}


def sip_delayed(key_id: str, secret: str, symbols: list[str], now: datetime, client=None) -> tuple[dict, str | None]:
    """Latest SIP 5-minute close at least 16 minutes old today, and the prior session's SIP close, for names the free
    IEX feed did not trade today (the free plan serves SIP only past 15 minutes). Quotes carry delayed=True."""
    import httpx
    own = client is None
    client = client or httpx.Client(timeout=20.0)
    h = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret}
    day, end = now.date().isoformat(), (now - timedelta(minutes=16)).astimezone(NY)
    open_ = datetime.fromisoformat(f"{day}T09:30:00").replace(tzinfo=NY)
    if end <= open_:
        return {}, None
    last, prev, err = {}, {}, None

    def pull(params, keep):
        nonlocal err
        p = dict(params)
        for _ in range(30):
            r = client.get(BARS_URL, params=p, headers=h)
            if r.status_code != 200:
                err = f"sip http {r.status_code}"
                return
            j = r.json() or {}
            for sym, rows in (j.get("bars") or {}).items():
                for b in rows:
                    keep(sym, b)
            if not j.get("next_page_token"):
                return
            p["page_token"] = j["next_page_token"]
    try:
        for i in range(0, len(symbols), 200):
            chunk = ",".join(symbols[i:i + 200])
            pull({"symbols": chunk, "timeframe": "5Min", "feed": "sip", "limit": 10000, "start": open_.isoformat(), "end": end.isoformat()},
                 lambda sym, b: last.__setitem__(sym, float(b["c"])))
            pull({"symbols": chunk, "timeframe": "1Day", "feed": "sip", "limit": 10000, "start": (now - timedelta(days=10)).date().isoformat(), "end": open_.isoformat()},
                 lambda sym, b: prev.__setitem__(sym, float(b["c"])) if str(b["t"])[:10] < day else None)
    except Exception as e:
        err = type(e).__name__
    finally:
        if own:
            client.close()
    return {x: {"price": last[x], "prev_close": prev[x], "delayed": True, "source": "Alpaca SIP, 16 min delayed"} for x in last if x in prev}, err


def windows(data_dir: Path, bid: str) -> dict | None:
    """The book's Sharpe by window beside SPY's, as scripts/kept_windows.py stored it. None when it is not stored."""
    w = _load(Path(data_dir) / "research" / "books" / f"{bid}_windows.json")
    if not isinstance(w, dict) or not isinstance(w.get("windows"), dict):
        return None
    return {k: w.get(k) for k in ("windows", "spy_windows", "holdout_from", "note")}


def edge(data_dir: Path, bid: str) -> dict | None:
    """The book's edge breakdown as its reporting script stored it (scripts/v6_edge.py): what each part added to
    return and risk, each year against SPY, and the stress windows. None when it is not stored. Reporting only."""
    books, key = Path(data_dir) / "research" / "books", bid
    e = _load(books / f"{bid}_edge.json")
    if e is None and bid.endswith("_clean"):                    # the clean-pool version shares its base book's breakdown file
        key = bid[:-len("_clean")]
        e = _load(books / f"{key}_edge.json")
    if not isinstance(e, dict) or not isinstance(e.get("parts"), dict):
        return None
    return {**{k: e.get(k) for k in ("book", "window", "tier", "blend", "parts", "years", "years_blend_beats_spy", "stress", "holdout_note")}, "key": key}


def clean_record(data_dir: Path, bid: str) -> dict | None:
    """The forward paper record of the book's clean-pool version (scripts/paper_track.py), when one is kept."""
    r = _load(Path(data_dir) / "research" / "paper" / f"{bid}_clean.json")
    if not isinstance(r, dict):
        return None
    return {k: r.get(k) for k in ("track_from", "as_of", "sessions", "total_return", "sharpe_so_far", "max_drawdown", "status", "flags", "tier")}


def book(data_dir: Path, bid: str, tracker) -> dict | None:
    """One kept paper book in full: its desk row, the whole paper account (every order, the daily value line, the
    decision log check and the loss test) and its Lab rating with the plain-English why. None if it is not a kept book."""
    from . import desks as DK
    from . import lab as LB
    row = next((k for k in DK.kept_books(Path(data_dir)) if k["id"] == bid), None)
    if row is None:
        return None
    acct = accounts(data_dir).get(bid)
    lab = None
    v = LB.view(Path(data_dir))
    t = next((x for x in v["tests"] if x["name"] == bid), None)
    if t is not None:
        d = LB.view(Path(data_dir), detail=t["id"])
        t = next((x for x in d["tests"] if x["id"] == t["id"]), t)
        lab = {"test": t, "why": (d.get("detail") or {}).get("why"), "goals": d["goals"]}
    return {"label": "Research, not a signal. Research, not advice.", "book": row, "account": acct, "lab": lab,
            "sharpe_windows": windows(data_dir, bid), "edge": edge(data_dir, bid), "paper_clean": clean_record(data_dir, bid),
            "note": "Paper only. Nothing is sent to a broker. A paper record of a few weeks says almost nothing about the rule."}
