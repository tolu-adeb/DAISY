"""The paper accounts through the day, and one page of detail per kept paper book.

Display only. The paper accounts (scripts/paper_orders.py) trade on the close, as the back-tests do; this module marks
the shares they already hold to live prices so the account can be watched during the session. Nothing is decided,
ordered or stored here, and no order is ever sent anywhere. Market data is read-only (Alpaca's free IEX feed).
Research, not a signal. Research, not advice.
"""
from __future__ import annotations

import json
import time
from datetime import datetime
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


def accounts(data_dir: Path) -> dict[str, dict]:
    """Every paper account file written by scripts/paper_orders.py (and nothing else)."""
    out = {}
    for f in sorted((Path(data_dir) / "research" / "paper").glob("orders_*.json")):
        o = _load(f)
        if isinstance(o, dict) and o.get("sent_to_broker") is False and isinstance(o.get("positions"), list):
            out[f.stem[len("orders_"):]] = o
    return out


def mark(acct: dict, quotes: dict, bars: dict) -> dict:
    """One account marked to live prices. ``quotes``: symbol -> {price, prev_close}. ``bars``: symbol -> [[hh:mm, close]].
    A held symbol with no live trade makes the live value "not in data" rather than a guess."""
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
    syms = sorted({p["symbol"] for a in accts.values() for p in a.get("positions") or [] if p.get("shares")})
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
                bars, err2 = intraday_bars(kid, sec, syms, base["day"])
                err = err or err2
                _CACHE["feed"] = (time.monotonic(), quotes, bars, err, (tuple(syms), base["day"]))
        else:
            quotes, bars, err = fetch(syms, base["day"])
    return {**base, "available": True, "error": err, "books": {b: mark(a, quotes, bars) for b, a in accts.items()}}


def windows(data_dir: Path, bid: str) -> dict | None:
    """The book's Sharpe by window beside SPY's, as scripts/kept_windows.py stored it. None when it is not stored."""
    w = _load(Path(data_dir) / "research" / "books" / f"{bid}_windows.json")
    if not isinstance(w, dict) or not isinstance(w.get("windows"), dict):
        return None
    return {k: w.get(k) for k in ("windows", "spy_windows", "holdout_from", "note")}


def edge(data_dir: Path, bid: str) -> dict | None:
    """The book's edge breakdown as its reporting script stored it (scripts/v6_edge.py): what each part added to
    return and risk, each year against SPY, and the stress windows. None when it is not stored. Reporting only."""
    e = _load(Path(data_dir) / "research" / "books" / f"{bid}_edge.json")
    if not isinstance(e, dict) or not isinstance(e.get("parts"), dict):
        return None
    return {k: e.get(k) for k in ("window", "tier", "blend", "parts", "years", "years_blend_beats_spy", "stress", "holdout_note")}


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
