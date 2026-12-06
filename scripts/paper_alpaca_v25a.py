"""Mirror blend_v25a's nightly targets to its OWN Alpaca PAPER account (docs/28, "Alpaca paper mirror").

PAPER ONLY. Orders go to https://paper-api.alpaca.markets and nowhere else (the host is fixed in paper_alpaca.Paper); it
never reads ABG_BROKER or ABG_ALPACA_LIVE and refuses a key that is not a paper key. It is a DRY RUN unless both the
--send flag and ABG_PAPER_SEND_V25A=yes are given: a dry run writes the plan and sends nothing.

Why its own account: blend_v25a holds dozens of single-stock shorts beside SPY and TLT. The ETF mirror
(scripts/paper_alpaca.py) refuses an account holding other symbols, and Alpaca's own statements then show this book alone.
Keys: ABG_ALPACA_V25A_KEY_ID and ABG_ALPACA_V25A_SECRET_KEY (a second paper account; the key id must differ from the
ETF mirror's). A dry run without them reads asset facts with the ETF mirror's paper key and sizes a $100,000 account.

What it trades: decided_blend_v25a_<session>.json, the instrument weights scripts/paper_track.py writes each night for
the session after next (stock shorts, their SPY hedge, SPY and TLT). Each weight becomes whole shares of the account's
equity times --scale (default 1.0) at the decided close, and the gap to Alpaca's own position goes in as one
market-on-close order per symbol ("cls") at the next close, the close the back-test and the tracker trade on.

Shorting: every new or larger short needs Alpaca to call the name tradable, shortable and easy to borrow; otherwise that
name's target is left at zero (or at the short already held) and the flag says how much weight was left out.
Partial fills: orders are always planned against Alpaca's actual positions, so a part left unfilled is planned again at the
next close; every sent order is looked up the next night and its fill recorded in alpaca_v25a_fills.jsonl.

Safety, in the order checked before a send:
  kill switch     ALPACA_STOP or ALPACA_V25A_STOP in <data>/research/paper stops every send
  stopped book    blend_v25a stopped from the site (paper_stops.jsonl): targets go to zero
  paper key       key id starts with PK and differs from the ETF mirror's key; account ACTIVE, not blocked, shorting on
  open orders     no send while the account still has open orders
  day loss        no send when the account is down more than 3% on the day
  book loss       down more than 8% since its first send: targets go to zero (reduce only)
  order size      no single order above the whole account; no single stock above 5% of it
  crossing zero   a long that turns short (or back) only closes to flat at this close
  buying power    the buys plus new shorts must fit
  freshness       the decided file must be for a close that has not happened yet

  cd ~/abg-next && .venv/bin/python scripts/paper_alpaca_v25a.py run                                 # dry run
  ABG_PAPER_SEND_V25A=yes .venv/bin/python scripts/paper_alpaca_v25a.py run --send                   # send to its paper account
  .venv/bin/python scripts/paper_alpaca_v25a.py status                                               # read-only
Writes <data>/research/paper/alpaca_v25a_plan.json, alpaca_v25a_sent.jsonl, alpaca_v25a_fills.jsonl,
alpaca_v25a_state.json (first-send equity) and alpaca_v25a_dry_positions.json (a dry run's stand-in for fills).
Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import paper_alpaca as PA  # noqa: E402

BOOK = "blend_v25a"
PFX = "alpaca_v25a"
LIMITS = {"book_loss": -0.08, "day_loss": -0.03, "max_order": 1.0, "max_stock_weight": 0.05, "min_order": 0.002, "start_equity": 100_000.0}
STOP_FILES = ("ALPACA_STOP", "ALPACA_V25A_STOP")
BARS_URL = "https://data.alpaca.markets/v2/stocks/bars"


def latest_decision(folder: Path) -> dict | None:
    """The newest decided_blend_v25a_<session>.json, or None."""
    best = None
    for f in folder.glob(f"decided_{BOOK}_*.json"):
        d = PA._json(f, None)
        if isinstance(d, dict) and isinstance(d.get("weights"), dict) and (best is None or str(d["for_session"]) > str(best["for_session"])):
            best = d
    return best


def plan(dec: dict, closes: dict, equity: float, positions: dict, assets: dict, scale: float = 1.0,
         reduce_only: bool = False, why_reduce: str | None = None) -> dict:
    """Orders for dec["trade_close"]: whole-share targets from the weights against Alpaca's positions.
    ``assets``: symbol -> Alpaca asset facts (tradable, shortable, easy_to_borrow); a missing entry counts as unknown."""
    eq = float(equity) * scale
    flags, rows, orders, left_out = ([why_reduce] if reduce_only and why_reduce else []), [], [], 0.0
    weights = {str(k): float(v) for k, v in dec["weights"].items()}
    for sym in sorted(set(weights) | {k for k, v in positions.items() if v}):
        w = 0.0 if reduce_only else weights.get(sym, 0.0)
        have = int(positions.get(sym, 0))
        px = closes.get(sym)
        a = assets.get(sym) or {}
        if not px:
            if have or w:
                flags.append(f"{sym}: no close price, left as it is")
            rows.append({"symbol": sym, "weight": round(w, 6), "target_shares": have, "held": have, "order_shares": 0, "note": "no price"})
            continue
        note = None
        if sym not in ("SPY", "TLT") and abs(w) > LIMITS["max_stock_weight"]:
            flags.append(f"{sym}: a weight of {w:.1%} is above the {LIMITS['max_stock_weight']:.0%} single-stock limit; capped")
            w = LIMITS["max_stock_weight"] * (1 if w > 0 else -1)
        want = int(w * eq / px)                                           # whole shares, toward zero
        if want != have and not a.get("tradable", False):
            note, want = "not tradable on Alpaca", have
        elif want < 0 and want < have and not (a.get("shortable") and a.get("easy_to_borrow")):
            keep = have if have < 0 else 0                                # never open or add to a short Alpaca cannot borrow
            left_out += abs(w) * (want - keep) / want                     # the share of this short not opened
            note, want = "not shortable or not easy to borrow: short not opened", keep
        gap = want - have
        if gap and want != 0 and abs(gap * px) <= LIMITS["min_order"] * eq:
            note, gap = note or "drift left alone", 0
        if abs(gap * px) > LIMITS["max_order"] * eq:
            flags.append(f"{sym}: an order of {abs(gap)} shares (${abs(gap * px):,.0f}) is above {LIMITS['max_order']:.0%} of the account and is held back")
            note, gap = "order too big, held back", 0
        q = gap
        if q and have * (have + q) < 0:                                   # long to short or back: close to flat first
            q = -have
            flags.append(f"{sym}: the position crosses zero; only the closing {abs(q)} shares go at this close, the rest at the next")
        rows.append({"symbol": sym, "weight": round(w, 6), "target_shares": want, "held": have, "order_shares": q, "note": note})
        if q:
            orders.append({"symbol": sym, "side": "buy" if q > 0 else "sell", "qty": abs(q), "type": "market", "time_in_force": "cls",
                           "client_order_id": f"v25a-{dec['trade_close']}-{sym}", "est_notional": round(abs(q) * px, 2),
                           "opens_short": bool(have + q < 0 and q < 0)})
    if left_out > 0:
        flags.append(f"shorts Alpaca cannot borrow were left out: about {left_out:.1%} of the account's weight")
    return {"paper_only": True, "book": BOOK, "host": PA.PAPER, "decided_on_close": dec["decided_on_close"], "trade_close": dec["trade_close"],
            "for_session": dec["for_session"], "scale": scale, "equity": round(eq, 2), "reduce_only": reduce_only, "rows": rows,
            "orders": orders, "flags": flags, "weight_left_out": round(left_out, 4), "names": len(weights),
            "gross_weight": round(sum(abs(v) for v in weights.values()), 4), "limits": LIMITS}


def assets_for(api: PA.Paper, symbols) -> dict:
    out = {}
    for sym in symbols:
        code, a = api.get(f"/v2/assets/{sym}")
        out[sym] = {k: bool(a.get(k)) for k in ("tradable", "shortable", "easy_to_borrow")} if code == 200 and isinstance(a, dict) else {}
    return out


def closes_on(http, headers: dict, symbols, day: str) -> dict:
    """Daily closes on ``day`` from Alpaca's market data (IEX feed). Read-only."""
    out, syms = {}, sorted(symbols)
    for i in range(0, len(syms), 100):
        token = None
        while True:
            params = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day", "start": day, "end": day, "feed": "iex", "adjustment": "raw", "limit": 10000}
            if token:
                params["page_token"] = token
            r = http.get(BARS_URL, headers=headers, params=params)
            j = r.json() if r.status_code == 200 else {}
            for sym, bars in (j.get("bars") or {}).items():
                if bars:
                    out[sym] = float(bars[-1]["c"])
            token = j.get("next_page_token")
            if not token:
                break
    return out


def checks(api: PA.Paper, folder: Path, p: dict, positions: dict, main_key: str | None, key: str) -> list[str]:
    """Every reason not to send. An empty list means the plan may go."""
    why = [f"kill switch: {f} is present" for f in STOP_FILES if (folder / f).exists()]
    if main_key and key == main_key:
        why.append("the blend_v25a key is the ETF mirror's key: use a separate paper account")
    code, acct = api.get("/v2/account")
    if code != 200 or not isinstance(acct, dict):
        return why + [f"account: http {code}"]
    if acct.get("status") != "ACTIVE" or acct.get("trading_blocked") or acct.get("account_blocked"):
        why.append("the paper account is not active or is blocked")
    if not acct.get("shorting_enabled", False) and any(o["opens_short"] for o in p["orders"]):
        why.append("the plan opens shorts and shorting is not enabled on the paper account")
    eq, last = float(acct.get("equity") or 0), float(acct.get("last_equity") or 0)
    if last > 0 and eq / last - 1 < LIMITS["day_loss"]:
        why.append(f"day loss limit: the account is down {eq / last - 1:.1%} today")
    code, open_ = api.get("/v2/orders", status="open")
    if code != 200 or (isinstance(open_, list) and open_):
        why.append(f"the account has {len(open_) if isinstance(open_, list) else 'unknown'} open orders: nothing new until they finish")
    if api.positions() != {k: v for k, v in positions.items() if v}:
        why.append("Alpaca's positions changed since the plan was made: run again")
    need = sum(o["est_notional"] for o in p["orders"] if o["side"] == "buy" or o["opens_short"])
    if need > float(acct.get("buying_power") or 0):
        why.append(f"buying power {float(acct.get('buying_power') or 0):,.0f} is under the buys and new shorts of {need:,.0f}")
    return why


def send(api: PA.Paper, folder: Path, p: dict) -> list[dict]:
    out = []
    for o in p["orders"]:
        body = {k: o[k] for k in ("symbol", "side", "type", "time_in_force", "client_order_id")} | {"qty": str(o["qty"])}
        code, j = api.post("/v2/orders", body)
        dup = code == 422 and "client_order_id" in json.dumps(j or {})
        row = {"event": "sent" if code in (200, 201) else "already sent" if dup else "refused", "http": code,
               **{k: o[k] for k in ("symbol", "side", "qty", "client_order_id")}, "trade_close": p["trade_close"],
               "message": None if code in (200, 201) else str((j or {}).get("message") if isinstance(j, dict) else j)[:200],
               "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
        out.append(row)
        if row["event"] == "sent":
            with (folder / f"{PFX}_sent.jsonl").open("a") as f:
                f.write(json.dumps(row) + "\n")
    return out


def record_fills(api: PA.Paper, folder: Path) -> list[dict]:
    """Look up each sent order not yet recorded; a finished one (filled, part filled, canceled, expired, rejected) gets
    one line in the fills file. A part fill needs nothing else: the next plan starts from Alpaca's real positions."""
    sent, fills = folder / f"{PFX}_sent.jsonl", folder / f"{PFX}_fills.jsonl"
    rows = [json.loads(x) for x in sent.read_text().splitlines() if x.strip()] if sent.exists() else []
    done = {json.loads(x)["client_order_id"] for x in fills.read_text().splitlines() if x.strip()} if fills.exists() else set()
    out = []
    for r in rows:
        if r["client_order_id"] in done:
            continue
        code, o = api.get("/v2/orders:by_client_order_id", client_order_id=r["client_order_id"])
        st = str((o or {}).get("status")) if code == 200 and isinstance(o, dict) else f"lookup failed (http {code})"
        if st not in ("filled", "canceled", "expired", "rejected", "done_for_day"):
            out.append({"client_order_id": r["client_order_id"], "status": st})
            continue
        filled = int(float(o.get("filled_qty") or 0))
        row = {"client_order_id": r["client_order_id"], "symbol": r["symbol"], "side": r["side"], "asked": r["qty"], "filled": filled,
               "status": st, "part_fill": 0 < filled < int(r["qty"]), "price": float(o["filled_avg_price"]) if o.get("filled_avg_price") else None,
               "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
        out.append(row)
        with fills.open("a") as f:
            f.write(json.dumps(row) + "\n")
    return out


def dry_positions(positions: dict, p: dict) -> dict:
    """A dry run's stand-in for fills: every planned order filled in full."""
    out = dict(positions)
    for o in p["orders"]:
        out[o["symbol"]] = int(out.get(o["symbol"], 0)) + (o["qty"] if o["side"] == "buy" else -o["qty"])
    return {k: v for k, v in out.items() if v}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "run"
    scale = float(argv[argv.index("--scale") + 1]) if "--scale" in argv else 1.0
    want_send = "--send" in argv and os.environ.get("ABG_PAPER_SEND_V25A") == "yes"
    sys.path.insert(0, str(ROOT))
    import httpx
    from zoneinfo import ZoneInfo
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "paper"
    key, secret = s.alpaca_v25a_key_id, s.alpaca_v25a_secret_key
    now = dt.datetime.now(ZoneInfo("America/New_York"))
    with httpx.Client(timeout=30.0) as cl:
        own = PA.Paper(key, secret, cl) if key else None
        if cmd == "status":
            if own is None:
                sys.exit("no ABG_ALPACA_V25A_KEY_ID set: create the second paper account and add its key to .env")
            code, acct = own.get("/v2/account")
            print(json.dumps({"account_http": code, "status": (acct or {}).get("status"), "equity": (acct or {}).get("equity"),
                              "shorting_enabled": (acct or {}).get("shorting_enabled"), "positions": len(own.positions()) if code == 200 else None,
                              "kill_switch": [f for f in STOP_FILES if (folder / f).exists()], "state": PA._json(folder / f"{PFX}_state.json", {})}))
            return
        if want_send and own is None:
            sys.exit("--send needs ABG_ALPACA_V25A_KEY_ID and ABG_ALPACA_V25A_SECRET_KEY (a separate paper account)")
        if want_send and key == s.alpaca_key_id:
            sys.exit("refusing: the blend_v25a key is the ETF mirror's key; use a separate paper account")
        dec = latest_decision(folder)
        if dec is None:
            sys.exit(f"no decided_{BOOK}_*.json in {folder}: scripts/paper_track.py writes it each night")
        if dec["trade_close"] < now.date().isoformat() or (dec["trade_close"] == now.date().isoformat() and now.time() >= dt.time(15, 45)):
            sys.exit(f"the newest decision trades the {dec['trade_close']} close, which has passed or is too near: wait for tonight's paper_track")
        reader = own or PA.Paper(s.alpaca_key_id, s.alpaca_secret_key, cl)       # asset facts only in a dry run without its own key
        fills = record_fills(own, folder) if want_send else []
        state = PA._json(folder / f"{PFX}_state.json", {})
        if want_send:
            positions = own.positions()
            code, acct = own.get("/v2/account")
            equity = float((acct or {}).get("equity") or 0)
            if equity <= 0:
                sys.exit(f"account: http {code}, no equity")
        else:
            positions = PA._json(folder / f"{PFX}_dry_positions.json", {})
            equity = float(state.get("dry_equity") or LIMITS["start_equity"])
        start = float(state.get("start_equity") or equity)
        from abg.research_bot.paper_desk import stopped as _stopped
        down = equity / start - 1
        is_stopped = BOOK in set(_stopped(data))
        reduce_only = is_stopped or down < LIMITS["book_loss"]
        why_reduce = ("blend_v25a's paper trading was stopped from the site: targets are zero" if is_stopped else
                      f"the account is down {down:.1%} since its first send: targets are zero (loss limit {LIMITS['book_loss']:.0%})" if reduce_only else None)
        syms = set(dec["weights"]) | set(positions)
        closes = closes_on(cl, {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}, syms, dec["decided_on_close"])
        assets = assets_for(reader, syms)
        p = plan(dec, closes, equity, positions, assets, scale, reduce_only, why_reduce)
        why, sent = [], []
        if want_send:
            why = checks(own, folder, p, positions, s.alpaca_key_id, key) if p["orders"] else []
            if p["orders"] and not why:                       # the guardrail layer outside the strategy code (abg/research_bot/guard.py)
                from abg.research_bot import guard as GD
                acct = own.get("/v2/account")[1] or {}
                last = float(acct.get("last_equity") or 0)
                g = GD.pre_order(p["orders"], equity=equity, positions=positions, prices=closes,
                                 latest=GD.latest_prices(cl, {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}, [o["symbol"] for o in p["orders"]]),
                                 limits=GD.LIMITS[BOOK], day_change=(float(acct.get("equity") or 0) / last - 1) if last > 0 else None, kill=GD.kill_state(folder))
                why = g["why"]
                p["guard_held"] = g["held"]
                p["orders"] = g["may_send"]                   # one held order (collar, size) waits; the rest go
            if not why and p["orders"]:
                from abg.research_bot import guard as GD
                try:
                    with GD.send_lock(folder):
                        sent = send(own, folder, p)
                except RuntimeError as e:
                    why = [str(e)]
            if sent and any(r["event"] == "sent" for r in sent) and "start_equity" not in state:
                (folder / f"{PFX}_state.json").write_text(json.dumps({"start_equity": equity, "first_send": now.isoformat(timespec="seconds")}, indent=1))
        else:
            prev = PA._json(folder / f"{PFX}_plan.json", {})
            if not (prev.get("trade_close") == p["trade_close"] and prev.get("mode") == "dry run"):     # one stand-in fill per close
                (folder / f"{PFX}_dry_positions.json").write_text(json.dumps(dry_positions(positions, p), indent=1))
        p = {**p, "mode": "sent to Alpaca paper" if want_send and not why else "held back" if want_send else "dry run",
             "not_sent_because": why, "sent": sent, "fills_recorded": fills, "priced": len(closes), "symbols": len(syms),
             "written": now.isoformat(timespec="seconds")}
        (folder / f"{PFX}_plan.json").write_text(json.dumps(p, indent=1))
        n_short = sum(1 for o in p["orders"] if o["opens_short"])
        print(json.dumps({k: p[k] for k in ("mode", "trade_close", "for_session", "equity", "names", "gross_weight", "weight_left_out", "flags", "not_sent_because")}
                         | {"orders": len(p["orders"]), "new_shorts": n_short, "priced": f"{len(closes)}/{len(syms)}",
                            "not_borrowable": [r["symbol"] for r in p["rows"] if (r.get("note") or "").startswith("not shortable")][:20],
                            "sent": [{k: r[k] for k in ("event", "symbol", "side", "qty", "message")} for r in sent if r["event"] != "sent"],
                            "sent_ok": sum(1 for r in sent if r["event"] == "sent"), "fills": fills}))


if __name__ == "__main__":
    main()
