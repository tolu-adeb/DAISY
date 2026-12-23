"""Mirror the internal paper accounts' close orders to the Alpaca PAPER account (docs/28, "Alpaca paper mirror").

PAPER ONLY. This script talks to https://paper-api.alpaca.markets and nowhere else for orders; the host is fixed in
the code, it never reads ABG_BROKER or ABG_ALPACA_LIVE, and it refuses a key that is not a paper key. It is a DRY RUN
unless both the --send flag and ABG_PAPER_SEND=yes are given: a dry run writes the orders it would send and sends none.

What it mirrors: the three kept ETF books of scripts/paper_orders.py (tlt_month_end, rebal_flow_ls, blend_flow_long).
Each rule fixes what it holds in the session after next from data up to the last finished close, so the order for the
next close is known the evening before and goes in as a market-on-close order ("cls"), the same close the back-tests
and the internal accounts trade on.

One Alpaca paper account holds every book, so each book has a slice: SLICES (alpaca_slices.json) records how many
shares of each symbol belong to each book, and Alpaca's own position must equal the sum of the slices before anything
is sent. A slice is the book's internal $100,000 account times --scale (default 0.25, which fits a $100,000 paper
account; scale 1 needs about $400,000 of paper balance). Whole shares only (close orders cannot be fractional).

Safety, in the order they are checked before a send:
  kill switch     a file named ALPACA_STOP in <data>/research/paper stops every send
  one book        a book stopped from the site (<data>/research/paper/paper_stops.jsonl) gets zero targets
  paper key       the key id must start with "PK"; the account must be ACTIVE and not blocked
  day loss        no send when the Alpaca account is down more than 3% on the day
  book loss       a book down more than 8% since its start only reduces: its targets go to zero
  order size      no single order above 1.25 times the most its book may hold (the mix may hold 2x its slice)
  reconcile       Alpaca's positions must equal the slices, or nothing is sent
  buying power    the buys must fit

  cd ~/abg-next && .venv/bin/python scripts/paper_alpaca.py run            # dry run: plan only
  ABG_PAPER_SEND=yes .venv/bin/python scripts/paper_alpaca.py run --send   # send to Alpaca paper
  .venv/bin/python scripts/paper_alpaca.py status                          # read-only: account, positions, slices
Writes <data>/research/paper/alpaca_plan.json, alpaca_slices.json (alpaca_slices_dry.json in a dry run),
alpaca_sent.jsonl and alpaca_reconcile.json. Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import paper_orders as PO  # noqa: E402
from etf_books_batch import SPEC as B3, month_pos  # noqa: E402

PAPER = "https://paper-api.alpaca.markets"        # the only host orders ever go to
LIMITS = {"book_loss": -0.08, "day_loss": -0.03, "max_order_share": {"tlt_month_end": 1.25, "rebal_flow_ls": 1.25, "blend_flow_long": 1.25 * B3["blend"]["gross_cap"]}, "min_order": PO.MIN_ORDER}
SYMS = ("SPY", "TLT")
STOP_FILE = "ALPACA_STOP"


def ahead_weights(close: pd.DataFrame, rf: pd.Series, ctx: dict) -> dict | None:
    """SPY and TLT weights each book will hold in the session after next (s2), fixed by data up to the last finished
    close d; the trade for them happens at the next close (s1). None when the calendar does not reach that far."""
    d = close.dropna(how="any").index[-1]
    nxt = close.index[close.index > d]
    if len(nxt) < 2:
        return None
    s1, s2 = nxt[0], nxt[1]
    dec = PO.decide(close, rf, ctx)
    _, e_pos = month_pos(close.index)
    on = float(e_pos[close.index.get_loc(s2)] < B3["books"]["tlt_month_end"]["last_days"])
    W = ctx["W"]
    flow = {c: float(W.at[s2, c]) for c in SYMS}
    mixd = dec["books"]["blend_flow_long"]
    m = mixd["book_targets"] if mixd.get("rebalance") else {c: float(x) for c, x in ctx["carry"].items()}   # no rebalance: the weights carried forward
    mix = {"SPY": m.get("SPY", 0.0) + m.get("rebal_flow_ls", 0.0) * flow["SPY"], "TLT": m.get("tlt_month_end", 0.0) * on + m.get("rebal_flow_ls", 0.0) * flow["TLT"]}
    return {"decided_on_close": str(d.date()), "trade_close": str(s1.date()), "for_session": str(s2.date()),
            "closes": {c: float(close.at[d, c]) for c in SYMS},
            "weights": {"tlt_month_end": {"SPY": 0.0, "TLT": on}, "rebal_flow_ls": flow, "blend_flow_long": mix}}


def plan(ahead: dict, accounts: dict, slices: dict, scale: float, stopped: frozenset | set = frozenset()) -> dict:
    """The orders for the next close: per book, target whole shares against the book's slice; then one net order per
    symbol for the Alpaca account. ``accounts``: book -> the internal account (paper_orders); ``slices``: book -> {symbol: shares}."""
    books, net, flags = {}, {c: 0 for c in SYMS}, []
    for book in PO.BOOKS:
        a = accounts[book]
        eq = float(a["equity"]) * scale
        down = float(a["equity"]) / float(a["start_equity"]) - 1
        reduce_only = down < LIMITS["book_loss"] or book in stopped
        if book in stopped:
            flags.append(f"{book}'s paper trading was stopped from the site: its targets are set to zero")
        elif reduce_only:
            flags.append(f"{book} is down {down:.1%} since its start: its targets are set to zero (loss limit {LIMITS['book_loss']:.0%})")
        rows = []
        for c in SYMS:
            px = ahead["closes"][c]
            want_w = 0.0 if reduce_only else float(ahead["weights"][book][c])
            want = int(want_w * eq / px)                                  # whole shares, toward zero
            have = int((slices.get(book) or {}).get(c, 0))
            gap = want - have
            small = abs(gap * px) <= LIMITS["min_order"] * eq and want != 0     # drift is left alone; a full exit always goes
            too_big = abs(gap * px) > LIMITS["max_order_share"][book] * eq
            if too_big:
                flags.append(f"{book} {c}: an order of {abs(gap)} shares is above {LIMITS['max_order_share'][book]} times its slice and is held back")
            send = 0 if (small or too_big) else gap
            net[c] += send
            rows.append({"symbol": c, "weight": round(want_w, 6), "target_shares": want, "slice_shares": have, "order_shares": send,
                         "est_notional": round(abs(send) * px, 2), "left_as_drift": bool(small and gap != 0)})
        books[book] = {"slice_equity": round(eq, 2), "reduce_only": reduce_only, "rows": rows}
    held = {c: sum(int((slices.get(b) or {}).get(c, 0)) for b in PO.BOOKS) for c in SYMS}
    orders = []
    for c in SYMS:
        q = net[c]
        if q == 0:
            continue
        after = held[c] + q
        if held[c] * after < 0:                                           # crossing from long to short (or back): close to flat first
            q = -held[c]
            flags.append(f"{c}: the net position crosses zero; only the closing {abs(q)} shares go at this close, the rest at the next")
        orders.append({"symbol": c, "side": "buy" if q > 0 else "sell", "qty": abs(q), "type": "market", "time_in_force": "cls",
                       "client_order_id": f"daisy-{ahead['trade_close']}-{c}", "est_notional": round(abs(q) * ahead["closes"][c], 2),
                       "opens_short": bool(after < 0)})
    return {"paper_only": True, "host": PAPER, "decided_on_close": ahead["decided_on_close"], "trade_close": ahead["trade_close"],
            "for_session": ahead["for_session"], "scale": scale, "closes": ahead["closes"], "books": books, "held_now": held,
            "orders": orders, "flags": flags, "limits": LIMITS}


def apply_fill(slices: dict, p: dict, symbol: str, filled: int, side: str) -> dict:
    """Share a filled net order out to the books that asked for it, in proportion to what each asked for."""
    asks = {b: next(r["order_shares"] for r in p["books"][b]["rows"] if r["symbol"] == symbol) for b in PO.BOOKS}
    signed = filled if side == "buy" else -filled
    total = sum(asks.values())
    out = {b: dict(slices.get(b) or {}) for b in PO.BOOKS}
    if total == signed:                                                  # the usual case: the whole net order filled
        for b, q in asks.items():
            out[b][symbol] = int(out[b].get(symbol, 0)) + q
        return out
    left = signed                                                        # a partial or capped fill: in the same direction only, largest ask first
    for b, q in sorted(asks.items(), key=lambda kv: -abs(kv[1])):
        if q == 0 or (q > 0) != (signed > 0) or left == 0:
            continue
        take = max(min(q, left), 0) if signed > 0 else min(max(q, left), 0)
        out[b][symbol] = int(out[b].get(symbol, 0)) + take
        left -= take
    return out


class Paper:
    """The few Alpaca paper-trading calls this script makes. ``http`` is an httpx.Client (or a test double)."""

    def __init__(self, key_id: str, secret: str, http):
        if not str(key_id or "").startswith("PK"):
            raise SystemExit("refusing: the Alpaca key id is not a paper key (paper key ids start with PK)")
        self.h, self.http = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret}, http

    def get(self, path: str, **params):
        r = self.http.get(PAPER + path, headers=self.h, params=params or None)
        return r.status_code, (r.json() if r.content else None)

    def post(self, path: str, body: dict):
        r = self.http.post(PAPER + path, headers=self.h, json=body)
        return r.status_code, (r.json() if r.content else None)

    def positions(self) -> dict:
        code, rows = self.get("/v2/positions")
        if code != 200:
            raise RuntimeError(f"positions: http {code}")
        return {str(r["symbol"]): int(float(r["qty"])) for r in rows}


def reconcile(api: Paper, folder: Path, slices: dict, accounts: dict) -> tuple[dict, list[dict]]:
    """Look up every order sent and not yet settled; a filled one updates the slices and is compared with the internal
    fill at that close. Returns the new slices and the comparison rows."""
    sent_path, rows, out = folder / "alpaca_sent.jsonl", [], []
    if not sent_path.exists():
        return slices, out
    for line in sent_path.read_text().splitlines():
        if line.strip():
            rows.append(json.loads(line))
    done = {r["client_order_id"] for r in rows if r.get("event") == "settled"}
    for r in [x for x in rows if x.get("event") == "sent" and x["client_order_id"] not in done]:
        code, o = api.get("/v2/orders:by_client_order_id", client_order_id=r["client_order_id"])
        if code != 200 or not isinstance(o, dict):
            out.append({"client_order_id": r["client_order_id"], "status": f"lookup failed (http {code})"})
            continue
        st = str(o.get("status"))
        if st not in ("filled", "canceled", "expired", "rejected", "done_for_day"):
            out.append({"client_order_id": r["client_order_id"], "status": st})
            continue
        filled = int(float(o.get("filled_qty") or 0))
        if filled:
            slices = apply_fill(slices, r["plan"], r["symbol"], filled, r["side"])
        px = float(o["filled_avg_price"]) if o.get("filled_avg_price") else None
        inside = [x["price"] for b in PO.BOOKS for x in (accounts.get(b) or {}).get("orders", []) if x["day"] == r["plan"]["trade_close"] and x["symbol"] == r["symbol"]]
        row = {"client_order_id": r["client_order_id"], "symbol": r["symbol"], "side": r["side"], "asked": r["qty"], "filled": filled, "status": st,
               "alpaca_price": px, "internal_price": inside[0] if inside else None,
               "gap_bps": round((px / inside[0] - 1) * 1e4, 1) if px and inside else None}
        out.append(row)
        with sent_path.open("a") as f:
            f.write(json.dumps({"event": "settled", **row, "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}) + "\n")
    return slices, out


def checks(api: Paper, folder: Path, p: dict, slices: dict) -> list[str]:
    """Every reason not to send. An empty list means the plan may go."""
    why = []
    if (folder / STOP_FILE).exists():
        why.append(f"kill switch: {STOP_FILE} is present")
    code, acct = api.get("/v2/account")
    if code != 200 or not isinstance(acct, dict):
        return why + [f"account: http {code}"]
    if acct.get("status") != "ACTIVE" or acct.get("trading_blocked") or acct.get("account_blocked"):
        why.append("the Alpaca paper account is not active or is blocked")
    eq, last = float(acct.get("equity") or 0), float(acct.get("last_equity") or 0)
    if last > 0 and eq / last - 1 < LIMITS["day_loss"]:
        why.append(f"day loss limit: the account is down {eq / last - 1:.1%} today")
    pos = api.positions()
    for c in SYMS:
        if int(pos.get(c, 0)) != p["held_now"][c]:
            why.append(f"reconcile: Alpaca holds {pos.get(c, 0)} {c}, the slices say {p['held_now'][c]}")
    other = sorted(set(pos) - set(SYMS))
    if other:
        why.append(f"the paper account holds other symbols ({', '.join(other[:5])}): use an account kept for these books")
    buys = sum(o["est_notional"] for o in p["orders"] if o["side"] == "buy")
    if buys > float(acct.get("buying_power") or 0):
        why.append(f"buying power {float(acct.get('buying_power') or 0):,.0f} is under the buys of {buys:,.0f}")
    if any(o["opens_short"] for o in p["orders"]) and not acct.get("shorting_enabled", True):
        why.append("the plan opens a short and shorting is not enabled on the paper account")
    return why


def send(api: Paper, folder: Path, p: dict) -> list[dict]:
    out = []
    for o in p["orders"]:
        body = {k: o[k] for k in ("symbol", "side", "type", "time_in_force", "client_order_id")} | {"qty": str(o["qty"])}
        code, j = api.post("/v2/orders", body)
        dup = code == 422 and "client_order_id" in json.dumps(j or {})
        row = {"event": "sent" if code in (200, 201) else "already sent" if dup else "refused", "http": code, **{k: o[k] for k in ("symbol", "side", "qty", "client_order_id")},
               "alpaca_id": (j or {}).get("id") if isinstance(j, dict) else None, "message": None if code in (200, 201) else str((j or {}).get("message") if isinstance(j, dict) else j)[:200],
               "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "plan": {"trade_close": p["trade_close"], "books": p["books"]}}
        out.append(row)
        if row["event"] == "sent":
            with (folder / "alpaca_sent.jsonl").open("a") as f:
                f.write(json.dumps(row) + "\n")
    return out


def dry_fill(slices: dict, p: dict) -> dict:
    """A dry run's stand-in for fills: as if every planned net order filled in full at that close."""
    for o in p["orders"]:
        slices = apply_fill(slices, p, o["symbol"], o["qty"], o["side"])
    return slices


def tracking(slices: dict, accounts: dict, scale: float) -> dict:
    """How far each slice sits from the internal account's own shares times the scale, as a share of the slice."""
    out = {}
    for b in PO.BOOKS:
        a, worst = accounts[b], 0.0
        inside = {p["symbol"]: p for p in a.get("positions") or []}
        for c in SYMS:
            px = (inside.get(c) or {}).get("price")
            want = (inside.get(c) or {}).get("shares", 0.0) * scale
            if px:
                worst = max(worst, abs(int((slices.get(b) or {}).get(c, 0)) - want) * px / (float(a["equity"]) * scale))
        out[b] = round(worst, 4)
    return out


def match(slices: dict, accounts: dict, scale: float, last_plan: dict) -> dict:
    """Do the slices (after the last planned close, before tonight's plan) hold what the internal books hold? Whole shares
    sized on the close before allow one share plus 3% of the slice. Only a plan for the books' own last close compares."""
    as_of = accounts["blend_flow_long"]["as_of"]
    if last_plan.get("trade_close") != as_of:
        return {"close": as_of, "ok": None, "note": f"not compared: the last plan was for {last_plan.get('trade_close') or 'no close'}"}
    rows = []
    for b in PO.BOOKS:
        inside = {p["symbol"]: p for p in accounts[b].get("positions") or []}
        for c in SYMS:
            px = (inside.get(c) or {}).get("price") or last_plan["closes"][c]
            want, have = (inside.get(c) or {}).get("shares", 0.0) * scale, int((slices.get(b) or {}).get(c, 0))
            rows.append({"book": b, "symbol": c, "book_shares": round(want, 2), "slice_shares": have,
                         "ok": abs(have - want) * px <= px + 0.03 * float(accounts[b]["equity"]) * scale})
    return {"close": as_of, "ok": all(r["ok"] for r in rows), "rows": rows}


def _json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "run"
    scale = float(argv[argv.index("--scale") + 1]) if "--scale" in argv else 0.25
    want_send = "--send" in argv and os.environ.get("ABG_PAPER_SEND") == "yes"
    sys.path.insert(0, str(ROOT))
    import httpx
    from overlay_test import tbill
    from abg.config import Settings
    from zoneinfo import ZoneInfo
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "paper"
    folder.mkdir(parents=True, exist_ok=True)
    accounts = {b: _json(folder / f"orders_{b}.json", None) for b in PO.BOOKS}
    if any(a is None for a in accounts.values()):
        sys.exit("run scripts/paper_orders.py first: an internal paper account is missing")
    with httpx.Client(timeout=30.0) as cl:
        if cmd == "status":
            api = Paper(s.alpaca_key_id, s.alpaca_secret_key, cl)
            code, acct = api.get("/v2/account")
            print(json.dumps({"account_http": code, "status": (acct or {}).get("status"), "equity": (acct or {}).get("equity"), "buying_power": (acct or {}).get("buying_power"),
                              "positions": api.positions() if code == 200 else None, "slices": _json(folder / "alpaca_slices.json", {}),
                              "kill_switch": (folder / STOP_FILE).exists()}))
            return
        now = dt.datetime.now(ZoneInfo("America/New_York"))
        today = pd.Timestamp(now.date())
        ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
        cal = PO.calendar(cl, ah, PO.SIZE_FROM, (today + pd.Timedelta(days=62)).date().isoformat())       # market data only
        px = PO.bars(cl, ah, list(SYMS), PO.SIZE_FROM)
        if now.time() < dt.time(16, 20):
            px = px[px.index < today]
        close = px.reindex(cal[cal.to_period("M") <= (today + pd.offsets.MonthEnd(1)).to_period("M")])
        rf = (tbill(data / "research" / "dtb3.csv").reindex(close.index).ffill().fillna(0.0) / 252)
        ahead = ahead_weights(close, rf, PO.context(close, rf))
        if ahead is None:
            sys.exit("the calendar does not reach the session after next")
        if accounts["blend_flow_long"]["as_of"] != ahead["decided_on_close"]:
            sys.exit(f"the internal accounts are as of {accounts['blend_flow_long']['as_of']}, the bars end {ahead['decided_on_close']}: run scripts/paper_orders.py first")
        name = "alpaca_slices.json" if want_send else "alpaca_slices_dry.json"
        slices, recon, why, sent = _json(folder / name, {}), [], [], []
        if want_send:
            api = Paper(s.alpaca_key_id, s.alpaca_secret_key, cl)
            slices, recon = reconcile(api, folder, slices, accounts)
            (folder / name).write_text(json.dumps(slices, indent=1))
            (folder / "alpaca_reconcile.json").write_text(json.dumps({"at": now.isoformat(timespec="seconds"), "rows": recon}, indent=1))
        from abg.research_bot.paper_desk import stopped as _stopped
        p = plan(ahead, accounts, slices, scale, set(_stopped(data)))
        already = _json(folder / "alpaca_plan.json", {})
        m = match(slices, accounts, scale, already)
        if not want_send and already.get("trade_close") == p["trade_close"] and already.get("mode") == "dry run":
            p = {**already, "note_rerun": "this close was already planned in an earlier dry run; nothing changed"}
        elif want_send:
            why = checks(api, folder, p, slices) if p["orders"] else []
            if p["orders"] and not why:                       # the guardrail layer outside the strategy code (abg/research_bot/guard.py)
                from abg.research_bot import guard as GD
                code, acct = api.get("/v2/account")
                g = GD.pre_order(p["orders"], equity=float((acct or {}).get("equity") or 0), positions=api.positions(), prices=p["closes"],
                                 latest=GD.latest_prices(cl, ah, [o["symbol"] for o in p["orders"]]), limits=GD.LIMITS["etf"],
                                 kill=GD.kill_state(folder))
                why = g["why"] + [f"{h['symbol']}: {h['why']}" for h in g["held"]]      # the three books share each order: one held holds all
            if not why:
                from abg.research_bot import guard as GD
                try:
                    with GD.send_lock(folder):
                        sent = send(api, folder, p)
                except RuntimeError as e:
                    why = [str(e)]
        else:
            (folder / name).write_text(json.dumps(dry_fill(slices, p), indent=1))
        if already.get("trade_close") != p["trade_close"]:                  # once per close; a rerun keeps the first comparison
            p["match"] = m
            with (folder / "alpaca_match.jsonl").open("a") as f:
                f.write(json.dumps({"at": now.isoformat(timespec="seconds"), "send": want_send, **m}) + "\n")
        elif "match" in already:
            p["match"] = already["match"]
        p = {**p, "mode": "sent to Alpaca paper" if want_send and not why else "held back" if want_send else "dry run", "not_sent_because": why, "sent": sent,
             "tracking_gap": tracking(_json(folder / name, {}), accounts, scale), "written": now.isoformat(timespec="seconds")}
        (folder / "alpaca_plan.json").write_text(json.dumps(p, indent=1))
        print(json.dumps({k: p[k] for k in ("mode", "trade_close", "for_session", "scale", "orders", "flags", "not_sent_because", "tracking_gap")} | {"match": p.get("match")}
                         | {"sent": [{k: r[k] for k in ("event", "http", "symbol", "side", "qty", "message")} for r in sent], "reconciled": recon}))


if __name__ == "__main__":
    main()
