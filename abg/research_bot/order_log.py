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
                     "alpaca": None})
        books[bid]["orders"] += 1
    rows.sort(key=lambda r: (str(r.get("day") or ""), str(r.get("time") or "")), reverse=True)
    return {"label": "Research, not a signal. Research, not advice.", "rows": rows, "books": sorted(books.values(), key=lambda b: b["name"]),
            "count": len(rows), "why": None if rows else "not in data yet: the order files fill in after the nightly paper run (10:40 PM ET on weekdays)",
            "note": ("Every paper order of every strategy on paper. Swing books fill at that day's close inside DAISY, as their back-tests trade; "
                     "the three mirrored books also show what went to Alpaca's paper account. Day-desk rows come from the intraday watcher. "
                     "No real money; nothing here places an order.")}
