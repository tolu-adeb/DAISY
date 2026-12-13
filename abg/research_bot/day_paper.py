"""Alpaca PAPER orders for the Day desk watcher (noise_lev_long, abg/research_bot/noise_live.py).

DRY RUN unless ABG_DAY_PAPER_SEND=yes is in the environment: a dry run writes the order it would send to
<data>/research/live_signals/day_orders.jsonl and sends nothing. Orders go only to the Alpaca paper host through
scripts/paper_alpaca.Paper (refuses a key that is not a paper key); ABG_BROKER / ABG_ALPACA_LIVE are never read.

Sizing: each signal symbol (SPY -> UPRO, QQQ -> TQQQ) gets half of a fixed paper slice (ABG_DAY_PAPER_USD, default
$25,000) times the rule's weight; whole shares, market orders at the check (the back-test fills at the next bar's open).
The rule exits at the close: a market-on-close sell goes in between 15:40 and 15:49 ET for a trade still open
(no check comes after 15:30). Every send is held by: the kill switches (SIGNALS_STOP, ALPACA_STOP), an inactive or
blocked account, the day-trade rule (equity under $25,000 with 3 day trades), a stale bar (opens only), and
guard.pre_order (size, positions, gross, price collar, account day loss). Research, not advice.

Two books: "daynb" (noise_lev_long, buys then sells) and "dayls" (noise_lev_both_short3x, Dec 12 2026: also sells short,
then buys to cover). Each has its own log and its own send switch (ABG_DAY_PAPER_SEND / ABG_DAY_LS_PAPER_SEND). Both
use the one Alpaca paper key, so dayls must stay in dry run until it has its own paper account: sharing one account
would net its UPRO / TQQQ shorts against daynb's longs.
"""
from __future__ import annotations

import datetime as dt
import json
import os

from . import guard as GD
from . import live_signals as LS

LIMITS = {"max_order": 0.5, "max_positions": 6, "max_gross": 3.0, "collar": 0.02, "day_loss": -0.03}
PDT_EQUITY = 25_000


class DayPaper:
    BOOKS = {"daynb": ("ABG_DAY_PAPER_SEND", "day_orders.jsonl"), "dayls": ("ABG_DAY_LS_PAPER_SEND", "day_orders_ls.jsonl"),
         "day4e": ("ABG_DAY_4E_PAPER_SEND", "day_orders_4e.jsonl")}

    def __init__(self, data, api=None, send: bool | None = None, usd: float | None = None, book: str = "daynb"):
        self.data, self.api, self.book = data, api, book
        env, log = self.BOOKS[book]
        self.send = (os.environ.get(env) == "yes") if send is None else send
        self.usd = float(usd if usd is not None else os.environ.get("ABG_DAY_PAPER_USD") or 25_000)
        self.path = LS.folder(data) / log

    def rows(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(x) for x in self.path.read_text().splitlines() if x.strip()]

    def _log(self, row: dict) -> dict:
        row = {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "mode": "send" if self.send else "dry run", **row}
        with self.path.open("a") as f:
            f.write(json.dumps(row) + "\n")
        return row

    def _why(self, order: dict, price: float, opening: bool, fresh: bool) -> list[str]:
        """Reasons to hold this order; checked in dry run too, so the dry run shows what a send would have done."""
        kill = LS.kill_state(self.data)
        if self.api is None:
            return ["no Alpaca paper key on this server"] + ([f"kill switch on ({kill.get('why')})"] if kill.get("on") else [])
        code, acct = self.api.get("/v2/account")
        if code != 200 or not isinstance(acct, dict):
            return [f"account: http {code}"]
        why = []
        if acct.get("status") != "ACTIVE" or acct.get("trading_blocked") or acct.get("account_blocked"):
            why.append("the Alpaca paper account is not active or is blocked")
        eq, last = float(acct.get("equity") or 0), float(acct.get("last_equity") or 0)
        if opening and eq < PDT_EQUITY and int(acct.get("daytrade_count") or 0) >= 3:
            why.append("day-trade rule: equity under $25,000 and 3 day trades already")
        if opening and not fresh:
            why.append("stale bar: the check's bar is older than the stale limit")
        g = GD.pre_order([order], equity=eq, positions=self.api.positions(), prices={order["symbol"]: price},
                         latest={order["symbol"]: price}, limits=LIMITS, day_change=(eq / last - 1) if last > 0 else None, kill=kill)
        return why + g["why"] + [h["why"] for h in g["held"] if h["why"] != "held with the rest"]

    def _go(self, tid: str, side: str, symbol: str, qty: int, price: float, tif: str, opening: bool, fresh: bool) -> str:
        cid = f"{self.book}-{tid}-{'moc' if tif == 'cls' else side}"
        order = {"symbol": symbol, "side": side, "qty": qty}
        base = {"id": tid, "side": side, "symbol": symbol, "qty": qty, "price": price, "tif": tif, "client_order_id": cid}
        try:                                                    # a broker error must never stop the signal watcher
            return self._decide(base, order, price, opening, fresh)
        except Exception as e:
            self._log({"event": "held", **base, "why": [f"error: {type(e).__name__}"]})
            return f"held, not sent: error {type(e).__name__}"

    def _decide(self, base: dict, order: dict, price: float, opening: bool, fresh: bool) -> str:
        side, symbol, qty, tif, cid = base["side"], base["symbol"], base["qty"], base["tif"], base["client_order_id"]
        why = self._why(order, price, opening, fresh)
        if why:
            self._log({"event": "held", **base, "why": why})
            return f"held, not sent: {why[0]}"
        if not self.send:
            self._log({"event": "dry", **base})
            return f"DRY RUN: would {side} {qty} {symbol}{' at the close' if tif == 'cls' else ''} (not sent)"
        code, j = self.api.post("/v2/orders", {"symbol": symbol, "side": side, "type": "market", "time_in_force": tif,
                                               "client_order_id": cid, "qty": str(qty)})
        ok = code in (200, 201)
        self._log({"event": "sent" if ok else "refused", **base, "http": code,
                   "alpaca_id": j.get("id") if ok and isinstance(j, dict) else None,
                   "message": None if ok else str((j or {}).get("message") if isinstance(j, dict) else j)[:200]})
        return f"sent: {side} {qty} {symbol}" if ok else f"refused by Alpaca (http {code})"

    def open(self, tid: str, symbol: str, price: float, weight: float, fresh: bool = True, side: str = "buy") -> str:
        """Opening order: "buy" (long) or "sell" (short; dayls only)."""
        if side not in ("buy", "sell") or (side == "sell" and self.book == "daynb"):
            raise ValueError(f"{self.book} cannot open with {side}")
        qty = int(self.usd * 0.5 * weight // price) if price > 0 else 0
        if qty < 1:
            self._log({"event": "held", "id": tid, "side": side, "symbol": symbol, "qty": 0, "price": price, "why": ["under one share"]})
            return "held, not sent: under one share"
        return self._go(tid, side, symbol, qty, price, "day", True, fresh)

    def _bought(self, tid: str) -> dict | None:
        """The open this close belongs to (the trade's first order): sent in send mode, would-be in a dry run."""
        want = "sent" if self.send else "dry"
        return next((r for r in self.rows() if r.get("id") == tid and r.get("tif") != "cls" and r.get("event") == want), None)

    def _held_now(self, symbol: str, qty: int, opened: str) -> int:
        if not (self.send and self.api):
            return qty
        try:
            have = self.api.positions().get(symbol, 0)
            return min(qty, max(have if opened == "buy" else -have, 0))
        except Exception:
            return qty                                          # the order is still checked (and held on error) in _go

    def close(self, tid: str, symbol: str, price: float) -> str:
        if any(r.get("id") == tid and r.get("tif") == "cls" and r.get("event") in ("sent", "dry") for r in self.rows()):
            return "closed by the market-on-close order"
        b = self._bought(tid)
        if not b:
            return "no paper order: the entry was not sent"
        qty = self._held_now(symbol, int(b["qty"]), b["side"])
        back = "sell" if b["side"] == "buy" else "buy"
        return self._go(tid, back, symbol, qty, price, "day", False, True) if qty > 0 else "no paper position to close"

    def moc(self, tid: str, symbol: str, price: float) -> str | None:
        """Market-on-close order that flattens a trade still open at 15:40-15:49 ET; once per trade."""
        if any(r.get("id") == tid and r.get("tif") == "cls" for r in self.rows()):
            return None
        b = self._bought(tid)
        qty = self._held_now(symbol, int(b["qty"]), b["side"]) if b else 0
        back = "sell" if (b or {}).get("side", "buy") == "buy" else "buy"
        return self._go(tid, back, symbol, qty, price, "cls", False, True) if qty > 0 else None

    def settle(self) -> list[dict]:
        """Look up sent orders not yet settled; a filled one records Alpaca's price against the signal's paper price."""
        if not (self.send and self.api):
            return []
        rows, out = self.rows(), []
        done = {r["client_order_id"] for r in rows if r.get("event") == "settled"}
        for r in [x for x in rows if x.get("event") == "sent" and x["client_order_id"] not in done]:
            try:
                code, o = self.api.get("/v2/orders:by_client_order_id", client_order_id=r["client_order_id"])
            except Exception:
                continue
            st = str((o or {}).get("status")) if isinstance(o, dict) else ""
            if code != 200 or st not in ("filled", "canceled", "expired", "rejected", "done_for_day"):
                continue
            px = float(o["filled_avg_price"]) if o.get("filled_avg_price") else None
            row = {"event": "settled", "id": r["id"], "client_order_id": r["client_order_id"], "symbol": r["symbol"], "side": r["side"],
                   "status": st, "filled": int(float(o.get("filled_qty") or 0)), "alpaca_price": px, "signal_price": r["price"],
                   "gap_bps": round((px / r["price"] - 1) * 1e4, 1) if px and r["price"] else None}
            out.append(self._log(row))
        return out
