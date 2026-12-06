"""The guardrail layer for every Alpaca PAPER sender (scripts/paper_alpaca.py, scripts/paper_alpaca_v25a.py).

It sits outside the strategy code: a sender asks it before it sends, and nothing a strategy computes can switch it off.
  kill switch   ALPACA_STOP in <data>/research/paper (set from the site's paper tracker, or by hand) stops every sender;
                a sender's own file (ALPACA_V25A_STOP) stops that one only
  one at a time a file lock, so two senders (or a sender started twice) can never send at once and overrun the limits
  pre-order     order size, position count, gross exposure, a price collar against the latest trade, and the day loss
  reconcile     Alpaca's paper positions against what DAISY's books say they should hold (scripts/paper_reconcile.py)
Paper only: this module sends nothing and talks to no broker. Research, not advice.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
from pathlib import Path

KILL_ALL = "ALPACA_STOP"
LIMITS = {
    "etf": {"max_order": 1.25, "max_positions": 2, "max_gross": 2.5, "collar": 0.05, "day_loss": -0.03},
    "blend_v25a": {"max_order": 1.0, "max_positions": 150, "max_gross": 3.0, "collar": 0.10, "day_loss": -0.03},
}
TRADES_URL = "https://data.alpaca.markets/v2/stocks/trades/latest"


def paper_dir(data: Path) -> Path:
    return Path(data).expanduser() / "research" / "paper"


def kill_state(folder: Path) -> dict:
    f = Path(folder) / KILL_ALL
    if not f.exists():
        return {"on": False}
    try:
        meta = json.loads(f.read_text() or "{}")
    except ValueError:
        meta = {}
    return {"on": True, "at": meta.get("at"), "by": meta.get("by"), "why": meta.get("why") or "kill switch file present"}


def set_kill(data: Path, on: bool, by: str = "", why: str = "") -> dict:
    """Turn the Alpaca paper kill switch on or off (the site's admin button). Logged in kill_log.jsonl; never sends."""
    folder = paper_dir(data)
    folder.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    by, why = " ".join(str(by or "").split())[:40] or "admin", " ".join(str(why or "").split())[:200]
    if on:
        (folder / KILL_ALL).write_text(json.dumps({"at": now, "by": by, "why": why or "stopped from the site"}))
    else:
        (folder / KILL_ALL).unlink(missing_ok=True)
    with (folder / "kill_log.jsonl").open("a") as fh:
        fh.write(json.dumps({"at": now, "on": bool(on), "by": by, "why": why}) + "\n")
    return kill_state(folder)


@contextlib.contextmanager
def send_lock(folder: Path):
    """One sender at a time. Raises RuntimeError at once (it never waits) when another sender holds the lock."""
    import fcntl
    Path(folder).mkdir(parents=True, exist_ok=True)
    fh = (Path(folder) / "alpaca_send.lock").open("w")
    try:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("another Alpaca paper sender is running: nothing sent")
        yield
    finally:
        fh.close()


def latest_prices(http, headers: dict, symbols) -> dict:
    """The latest trade price per symbol from Alpaca's market data (IEX). Read-only; a missing symbol is left out."""
    out, syms = {}, sorted(set(symbols))
    for i in range(0, len(syms), 100):
        try:
            r = http.get(TRADES_URL, headers=headers, params={"symbols": ",".join(syms[i:i + 100]), "feed": "iex"})
            for s, t in ((r.json() if r.status_code == 200 else {}).get("trades") or {}).items():
                if t and t.get("p"):
                    out[s] = float(t["p"])
        except Exception:
            continue
    return out


def pre_order(orders: list[dict], *, equity: float, positions: dict, prices: dict, latest: dict, limits: dict,
              day_change: float | None = None, kill: dict | None = None) -> dict:
    """One check before any send. ``orders``: [{symbol, side, qty}]; ``prices``: the price each order was sized at;
    ``latest``: the latest trade price. Returns the orders that may go, the ones held and why; a global reason holds all."""
    why, held, ok = [], [], []
    if kill and kill.get("on"):
        why.append(f"kill switch on ({kill.get('why')})")
    if day_change is not None and day_change < limits["day_loss"]:
        why.append(f"day loss limit: the account is {day_change:.1%} today (limit {limits['day_loss']:.0%})")
    if equity <= 0:
        why.append("the account shows no equity")
    after = {k: int(v) for k, v in positions.items() if v}
    for o in orders:
        s, q = o["symbol"], int(o["qty"]) * (1 if o["side"] == "buy" else -1)
        px, now = prices.get(s), latest.get(s)
        if not px:
            held.append({**o, "why": "no sizing price"})
            continue
        if equity > 0 and abs(q) * px > limits["max_order"] * equity:
            held.append({**o, "why": f"order ${abs(q) * px:,.0f} is above {limits['max_order']:.0%} of the account"})
            continue
        if now is None:
            held.append({**o, "why": "no latest trade price to check the collar"})
            continue
        if abs(now / px - 1) > limits["collar"]:
            held.append({**o, "why": f"price collar: sized at {px:.2f}, latest {now:.2f} ({now / px - 1:+.1%}, limit {limits['collar']:.0%})"})
            continue
        ok.append(o)
        after[s] = after.get(s, 0) + q
    after = {k: v for k, v in after.items() if v}
    if len(after) > limits["max_positions"]:
        why.append(f"{len(after)} positions after these orders; the limit is {limits['max_positions']}")
    gross = sum(abs(v) * (latest.get(k) or prices.get(k) or 0) for k, v in after.items())
    if equity > 0 and gross > limits["max_gross"] * equity:
        why.append(f"gross exposure ${gross:,.0f} would be {gross / equity:.2f} times the account (limit {limits['max_gross']})")
    return {"may_send": [] if why else ok, "held": held + ([{**o, "why": "held with the rest"} for o in ok] if why else []), "why": why,
            "positions_after": len(after), "gross_after": round(gross, 2), "limits": limits}


def reconcile_positions(alpaca: dict, expected: dict) -> list[dict]:
    """Rows of symbol, Alpaca's shares, the books' shares and whether they match."""
    rows = []
    for s in sorted(set(alpaca) | set(expected)):
        a, e = int(alpaca.get(s, 0)), int(expected.get(s, 0))
        if a or e:
            rows.append({"symbol": s, "alpaca": a, "books": e, "ok": a == e})
    return rows
