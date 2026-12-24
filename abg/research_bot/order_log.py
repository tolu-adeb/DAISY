"""One log of every paper order, for every strategy on paper (Toluwani's ask, Dec 7 2026). Read only.

Sources, as the nightly and intraday scripts already wrote them:
  - research/paper/orders_<book>.json (scripts/paper_orders.py): the orders a desk would have placed to follow each book,
    filled at that day's close inside DAISY;
  - research/paper/alpaca_plan.json and alpaca_sent.jsonl (scripts/paper_alpaca.py): what went, or would go, to Alpaca's
    PAPER account for the three mirrored books (sent, refused, settled, or dry run);
  - research/live_signals/signals.jsonl (the Day desk watcher): intraday paper entries and exits with the rule's reason.
The reason column is worked out here from each book's own order sequence (open, add, trim, close), never from a guess.
Nothing here sends or changes an order. Research, not a signal. Research, not advice."""
from __future__ import annotations

import json
from pathlib import Path

from .paper_desk import ALPACA_BOOKS, PLAIN, _jsonl, _load


def _reason(before: float, after: float) -> str:
    if abs(before) < 1e-9:
        return "opens a short position" if after < 0 else "opens a position"
    if abs(after) < 1e-9:
        return "closes the short" if before < 0 else "closes the position"
    if (before > 0) != (after > 0):
        return "flips from short to long" if after > 0 else "flips from long to short"
    return ("adds to the short" if after < before else "trims the short") if before < 0 else ("adds to the position" if after > before else "trims the position")


def _alpaca(paper: Path) -> dict[tuple, dict]:
    """(trade close, symbol) -> what happened at Alpaca for the mirrored books: the latest event wins."""
    out: dict[tuple, dict] = {}
    plan = _load(paper / "alpaca_plan.json")
    if isinstance(plan, dict) and plan.get("trade_close"):
        for o in plan.get("orders") or []:
            if isinstance(o, dict) and o.get("symbol"):
                out[(plan["trade_close"], o["symbol"])] = {"status": "dry run: planned, not sent", "qty": o.get("qty"), "side": o.get("side")}
    days = {}
    for r in _jsonl(paper / "alpaca_sent.jsonl"):
        cid = str(r.get("client_order_id") or "")
        day = r.get("trade_close") or (r.get("plan") or {}).get("trade_close") or days.get(cid)
        if not day:
            day = next((p for p in cid.split("-") if len(p) == 8 and p.isdigit()), None)
            day = f"{day[:4]}-{day[4:6]}-{day[6:]}" if day else None
        if not day or not r.get("symbol"):
            continue
        days[cid] = day
        ev = r.get("event") or "sent"
        words = {"sent": "sent to Alpaca paper", "already sent": "sent to Alpaca paper", "refused": f"refused by Alpaca ({r.get('http') or 'no code'})",
                 "settled": f"Alpaca: {r.get('status') or 'settled'}, filled {r.get('filled') if r.get('filled') is not None else 'not in data'} of {r.get('asked') if r.get('asked') is not None else 'not in data'}"}.get(ev, ev)
        out[(day, r["symbol"])] = {"status": words, "qty": r.get("qty") or r.get("asked"), "side": r.get("side")}
    return out


ACCOUNT = 100_000.0          # every paper book starts at $100,000; trade size = change in weight x this


def _closes(data: Path, syms: set, start: str) -> dict[tuple, float]:
    """(symbol, day) -> close from the local bar store, read-only, then from paper_track's pool_closes.json for names the
    store lacks; {} when neither has them."""
    import sqlite3
    db, out = data / "stocks.sqlite3", {}
    if not syms:
        return out
    try:
        if not db.exists():
            raise sqlite3.Error("no bar store")
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
        try:
            q = ",".join("?" * len(syms))
            for sym, day, c in con.execute(f"SELECT symbol, day, close FROM bars WHERE symbol IN ({q}) AND day >= ? AND close IS NOT NULL", (*sorted(syms), start)):
                out[(sym, str(day)[:10])] = float(c)
        finally:
            con.close()
    except sqlite3.Error:
        out = {}
    pool = _load(data / "research" / "paper" / "pool_closes.json")      # paper_track's pool closes: small caps the store lacks
    for sym in syms if isinstance(pool, dict) else ():
        for day, c in (pool.get(sym) or {}).items():
            if day >= start and (sym, day) not in out:
                out[(sym, day)] = float(c)
    return out


def _from_decisions(data: Path, paper: Path, skip: set) -> dict[str, list[dict]]:
    """Trades for the books whose nightly run writes target weights (decided_<book>_<session>.json) but no orders file: each
    change in a name's weight between one decision and the next is a trade at that decision's trade close, sized on a
    $100,000 account, priced at that close where the bar store has the name, with the realised P&L of any part closed
    (average cost). A name the store lacks reads "not in data" for price, shares and P&L."""
    import re
    files: dict[str, list] = {}
    for f in paper.glob("decided_*_*.json"):
        m = re.fullmatch(r"decided_(.+)_(\d{4}-\d{2}-\d{2})\.json", f.name)
        if m and m.group(1) not in skip:
            d = _load(f)
            if isinstance(d, dict) and isinstance(d.get("weights"), dict):
                files.setdefault(m.group(1), []).append((m.group(2), d))
    if not files:
        return {}
    syms = {k for fs in files.values() for _, d in fs for k in d["weights"]}
    px = _closes(data, syms, min(d.get("trade_close") or day for fs in files.values() for day, d in fs))
    from datetime import datetime
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo("America/New_York"))
    done_by = now.date().isoformat() if now.hour >= 16 else None          # a close counts as traded once it has happened (ET)
    out = {}
    for bid, fs in files.items():
        held: dict[str, float] = {}
        cost: dict[str, tuple[float, float]] = {}          # symbol -> (shares, average price), signed shares
        rows = []
        for day, d in sorted(fs, key=lambda x: x[0]):
            w = {k: float(v) for k, v in d["weights"].items()}
            tday = d.get("trade_close") or day
            for sym in sorted(set(w) | set(held)):
                before, after = held.get(sym, 0.0), w.get(sym, 0.0)
                dw = after - before
                if abs(dw) < 0.0005:
                    continue
                planned = tday > now.date().isoformat() or (tday == now.date().isoformat() and done_by is None)
                price = None if planned else px.get((sym, tday))
                sh = None if price is None else dw * ACCOUNT / price
                pnl = None
                if sh is not None:
                    n0, a0 = cost.get(sym, (0.0, 0.0))
                    if n0 and (n0 > 0) != (sh > 0):                  # reduces or closes: realise on the part closed
                        closed = min(abs(sh), abs(n0)) * (1 if n0 > 0 else -1)
                        pnl = round(closed * (price - a0), 2)
                        n1 = n0 + sh
                        cost[sym] = (n1, a0 if (n1 > 0) == (n0 > 0) else price) if abs(n1) > 1e-9 else (0.0, 0.0)
                    else:
                        n1 = n0 + sh
                        cost[sym] = (n1, (n0 * a0 + sh * price) / n1)
                side = ("buy to cover" if before < 0 and after > before else "buy") if dw > 0 else ("sell" if before > 0 and after >= 0 else "sell short")
                rows.append({"day": tday, "for_session": d.get("for_session") or day, "symbol": sym, "side": side,
                             "shares": None if sh is None else round(abs(sh), 2), "weight": round(dw, 4), "price": price,
                             "notional": round(abs(dw) * ACCOUNT, 2),
                             "reason": f"{_reason(before, after)}: the rule's target ({before:+.1%} to {after:+.1%} of the account)",
                             "fill": "at that day's close, as the back-test trades",
                             "status": f"planned: trades at the {tday} close" if planned else
                                       ("filled (paper)" if pnl is None else f"filled (paper), realised {pnl:+,.2f} USD") if price is not None
                                       else "price not in data (name not in the local bar store)", "pnl": pnl, "planned": planned})
                held[sym] = after
            held = {k: v for k, v in held.items() if abs(v) > 1e-9}
        out[bid] = rows
    return out


def view(data_dir: Path) -> dict:
    data = Path(data_dir).expanduser()
    paper = data / "research" / "paper"
    rows, books = [], {}
    al = _alpaca(paper) if paper.exists() else {}
    for f in sorted(paper.glob("orders_*.json")) if paper.exists() else []:
        o = _load(f)
        if not isinstance(o, dict) or not isinstance(o.get("orders"), list):
            continue
        bid = f.stem[len("orders_"):]
        name = PLAIN.get(bid, bid.replace("_", " "))
        books[bid] = {"id": bid, "name": name, "desk": "swing", "on_alpaca": bid in ALPACA_BOOKS, "orders": 0}
        held: dict[str, float] = {}
        for x in o["orders"]:
            if not isinstance(x, dict) or not x.get("symbol"):
                continue
            sym, n = x["symbol"], float(x.get("shares") or 0)
            before = held.get(sym, 0.0)
            after = before + (n if x.get("side") in ("buy", "buy to cover") else -n)
            held[sym] = 0.0 if abs(after) < 1e-6 else after
            a = al.get((x.get("for_session"), sym)) if bid in ALPACA_BOOKS else None
            rows.append({"book": bid, "name": name, "desk": "swing", "day": x.get("day"), "time": x.get("time") or "close", "for_session": x.get("for_session"),
                         "symbol": sym, "side": x.get("side"), "shares": x.get("shares"), "price": x.get("price"), "notional": x.get("notional"),
                         "cost_est": x.get("cost_est"), "reason": x.get("reason") or f"{_reason(before, after)}: rebalance to the book's target weight",
                         "fill": x.get("fill"), "status": x.get("status") or "filled (paper)",
                         "alpaca": a["status"] if a else ("not in data: no Alpaca record for that day" if bid in ALPACA_BOOKS else None)})
            books[bid]["orders"] += 1
    for bid, trs in (_from_decisions(data, paper, set(books)) if paper.exists() else {}).items():     # books with target weights only
        name = PLAIN.get(bid, bid.replace("_", " "))
        books[bid] = {"id": bid, "name": name, "desk": "swing", "on_alpaca": False, "orders": len(trs)}
        rows += [{"book": bid, "name": name, "desk": "swing", "time": "close", "cost_est": None, "alpaca": None, **t} for t in trs]
    sig = data / "research" / "live_signals" / "signals.jsonl"
    for r in _jsonl(sig):
        if r.get("event") not in ("open", "closed") or not r.get("symbol"):
            continue
        bid = str(r.get("strategy") or "day_strategy")
        books.setdefault(bid, {"id": bid, "name": PLAIN.get(bid, bid.replace("_", " ")), "desk": "day", "on_alpaca": False, "orders": 0})
        opening = r["event"] == "open"
        why = (f"{r.get('signal_on') or 'signal'} closed above its band at the {r.get('check') or 'not in data'} check" if opening
               else str(r.get("why") or "the rule's exit"))
        rows.append({"book": bid, "name": books[bid]["name"], "desk": "day", "day": r.get("day"), "time": r.get("time") if opening else r.get("exit_time"),
                     "for_session": r.get("day"), "symbol": r["symbol"], "side": ("buy" if opening else "sell") if r.get("side", "long") == "long" else ("sell short" if opening else "buy to cover"),
                     "shares": None, "weight": r.get("weight") if opening else None, "price": r.get("entry") if opening else r.get("exit"), "notional": None, "cost_est": None,
                     "reason": ("opens: " if opening else "closes: ") + why, "fill": "at the check's price (paper)", "status": "filled (paper)" if opening else f"closed, {r.get('r'):+.2f}R after costs" if isinstance(r.get("r"), (int, float)) else "closed (paper)",
                     "alpaca": None, "r": None if opening else r.get("r")})
        books[bid]["orders"] += 1
    rows.sort(key=lambda r: (str(r.get("day") or ""), str(r.get("time") or "")), reverse=True)
    return {"label": "Research, not a signal. Research, not advice.", "rows": rows, "books": sorted(books.values(), key=lambda b: b["name"]),
            "count": len(rows), "why": None if rows else "not in data yet: the order files fill in after the nightly paper run (5:15 PM ET on weekdays)",
            "note": ("Every paper order of every strategy on paper. Swing books fill at that day's close inside DAISY, as their back-tests trade; "
                     "the three mirrored books also show what went to Alpaca's paper account. Day-desk rows come from the intraday watcher. "
                     "No real money; nothing here places an order.")}
