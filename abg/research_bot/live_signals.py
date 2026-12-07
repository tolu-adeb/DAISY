"""Live signal posts to Discord (Toluwani's yes, Dec 7 2026): two channels, one for stocks and one for NQ futures.

Each trade is posted as a lifecycle, in DAISY's own look:

    🟡 HEADS-UP  a setup is forming (never a trade)
    🟢 / 🔴 SIGNAL  entry, exit level (1R), target (or "no fixed target"), size
    🔵 UPDATE / CLOSED  only what the written rules do, then the result in R after costs
    📒 SIGNAL LOG  the nightly scorecard, graded from signals.jsonl (numbers computed here, never typed)

Guardrails, all outside the strategy code:
  * each channel has its own switch and webhook in .env only (ABG_LIVE_SIGNALS_STOCKS / _NQ, *_WEBHOOK_URL); both off
    by default. An address carries a token: it is never printed, logged or stored anywhere else.
  * kill switch: SIGNALS_STOP in <data>/research/live_signals mutes both channels; the Alpaca paper kill switch
    (research/paper/ALPACA_STOP) mutes them too.
  * a post about a bar older than ABG_LIVE_SIGNALS_STALE_SEC (120 s) is never sent (it is still kept in the log).
  * every post says paper only and not financial advice; only strategies on paper post, labelled with their tier.
Nothing here places an order. Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
STOP_FILE = "SIGNALS_STOP"
FOOTER = "DAISY · Paper only: nothing here places an order · Research, not financial advice"
STAGES = {
    "headsup": ("🟡", "HEADS-UP", 0xF0B232),
    "long": ("🟢", "SIGNAL · LONG", 0x23A55A),
    "short": ("🔴", "SIGNAL · SHORT", 0xE5484D),
    "update": ("🔵", "UPDATE", 0x4E9AF1),
    "closed": ("🔵", "CLOSED", 0x4E9AF1),
    "book": ("🟢", "SIGNAL · DAILY BOOK", 0x23A55A),
    "log": ("📒", "SIGNAL LOG", 0x8A9BB0),
    "test": ("🧪", "TEST POST", 0x8A9BB0),
}
CHANNELS = {"stocks": ("live_signals_stocks", "live_signals_stocks_webhook_url", "Stocks desk"),
            "nq": ("live_signals_nq", "live_signals_nq_webhook_url", "NQ futures desk")}
# Futures strategies allowed to post to the NQ channel. Empty until one passes the full protocol and goes on paper
# (Toluwani's card, Dec 7: "NQ waits for a pass"; batches 46 and 48 closed). Adding one needs his yes.
FUTURES_ON_PAPER: dict[str, str] = {}


def folder(data) -> Path:
    f = Path(data).expanduser() / "research" / "live_signals"
    f.mkdir(parents=True, exist_ok=True)
    return f


def kill_state(data) -> dict:
    own = folder(data) / STOP_FILE
    alp = Path(data).expanduser() / "research" / "paper" / "ALPACA_STOP"
    for f, what in ((own, "signals kill switch"), (alp, "Alpaca paper kill switch")):
        if f.exists():
            try:
                meta = json.loads(f.read_text() or "{}")
            except ValueError:
                meta = {}
            return {"on": True, "which": what, "at": meta.get("at"), "why": meta.get("why") or f"{what} file present"}
    return {"on": False}


def set_kill(data, on: bool, by: str = "", why: str = "") -> dict:
    f = folder(data)
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    by, why = " ".join(str(by or "").split())[:40] or "admin", " ".join(str(why or "").split())[:200]
    if on:
        (f / STOP_FILE).write_text(json.dumps({"at": now, "by": by, "why": why or "stopped by hand"}))
    else:
        (f / STOP_FILE).unlink(missing_ok=True)
    with (f / "kill_log.jsonl").open("a") as fh:
        fh.write(json.dumps({"at": now, "on": bool(on), "by": by, "why": why}) + "\n")
    return kill_state(data)


def channel_state(s, ch: str) -> dict:
    flag, url_attr, desk = CHANNELS[ch]
    on, url = bool(getattr(s, flag, False)), getattr(s, url_attr, None)
    why = None if (on and url) else ("switch off" if not on else "no webhook set")
    return {"channel": ch, "desk": desk, "on": on, "webhook_set": bool(url), "ready": bool(on and url), "why": why}


def _when(now: dt.datetime) -> str:
    n = now.astimezone(NY)
    return f"{n:%a %b} {n.day} · {n:%H:%M} ET"


def message(stage: str, title: str, fields: list[tuple[str, str]], *, desk: str, now: dt.datetime, label: str = "",
            note: str = "", tag: str = "") -> dict:
    """One Discord webhook body. ``label`` is the strategy's tier (e.g. "PAPER · hindsight variant"); ``tag`` the site tag."""
    icon, word, color = STAGES[stage]
    tag = (tag or "").strip()
    head = f"{icon} **DAISY · {word}**" + (f" [{tag}]" if tag and tag != "RESEARCH" else "") + f" · {desk} · {_when(now)}"
    emb = {"title": (title + (f"  ·  {label}" if label else ""))[:256], "color": color,
           "fields": [{"name": n[:256], "value": (v or "n/a")[:1024], "inline": True} for n, v in fields][:25],
           "footer": {"text": ((note + " · ") if note else "") + FOOTER}}
    return {"username": "DAISY signals", "allowed_mentions": {"parse": []}, "content": head[:2000], "embeds": [emb]}


def _stale_s(s) -> int:
    return int(getattr(s, "live_signals_stale_sec", 120) or 120)


def send(s, data, ch: str, body: dict, *, bar_age_s: float | None = None, post=None) -> str:
    """Post ``body`` to channel ``ch`` if its switch, webhook and the kill switch allow. Returns a status word only.
    ``post(url, json) -> status_code`` is for tests. Every attempt is recorded in posts.jsonl (never the address)."""
    st = channel_state(s, ch)
    k = kill_state(data)
    if not st["ready"]:
        status = f"off ({st['why']})"
    elif k["on"]:
        status = f"muted ({k['which']})"
    elif bar_age_s is not None and bar_age_s > _stale_s(s):
        status = f"stale ({int(bar_age_s)} s old), not posted"
    else:
        url = getattr(s, CHANNELS[ch][1])
        try:
            if post is None:
                import httpx
                code = httpx.post(url, json=body, timeout=20.0).status_code
            else:
                code = post(url, body)
            status = "posted" if code < 300 else f"post failed (http {code})"
        except Exception as e:                                   # the error's type only: a message could hold the address
            status = f"post failed ({type(e).__name__})"
    with (folder(data) / "posts.jsonl").open("a") as fh:
        fh.write(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "channel": ch,
                             "head": body.get("content", "")[:200], "status": status}) + "\n")
    return status


# ------------------------------------------------------------------ the scored log

def log_path(data) -> Path:
    return folder(data) / "signals.jsonl"


def record(data, row: dict) -> None:
    with log_path(data).open("a") as fh:
        fh.write(json.dumps(row) + "\n")


def trades(data) -> list[dict]:
    """Closed trades, one row each (the last 'closed' line per trade id)."""
    p = log_path(data)
    if not p.exists():
        return []
    out = {}
    for line in p.read_text().splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("event") == "closed" and r.get("id"):
            out[r["id"]] = r
    return sorted(out.values(), key=lambda r: (r.get("day", ""), r.get("exit_time", "")))


def scorecard(rows: list[dict], day: str | None = None) -> dict:
    """Win/loss, profit factor on R, total R and the worst run of R, for all rows and for ``day``. BE = |R| < 0.1."""
    def card(rs):
        rr = [float(r["r"]) for r in rs if r.get("r") is not None]
        if not rr:
            return {"n": 0}
        wins, losses = [x for x in rr if x >= 0.1], [x for x in rr if x <= -0.1]
        gain, loss = sum(x for x in rr if x > 0), -sum(x for x in rr if x < 0)
        eq = peak = worst = 0.0
        for x in rr:
            eq += x
            peak = max(peak, eq)
            worst = min(worst, eq - peak)
        return {"n": len(rr), "wins": len(wins), "losses": len(losses), "be": len(rr) - len(wins) - len(losses),
                "total_r": round(sum(rr), 2), "pf": (round(gain / loss, 2) if loss > 0 else None), "worst_run_r": round(worst, 2),
                "avg_r": round(sum(rr) / len(rr), 3)}
    return {"all": card(rows), "today": card([r for r in rows if r.get("day") == day]) if day else {"n": 0}}


def scorecard_fields(c: dict) -> list[tuple[str, str]]:
    def line(x):
        if not x.get("n"):
            return "no closed signal"
        pf = f"PF {x['pf']}" if x.get("pf") is not None else "PF n/a (no loss yet)"
        return f"{x['n']} signals · {x['wins']} W / {x['losses']} L / {x['be']} BE · {x['total_r']:+.2f}R · {pf}"
    a = c["all"]
    return [("Today", line(c["today"])), ("Since start", line(a)),
            ("Worst run", f"{a['worst_run_r']:+.2f}R" if a.get("n") else "n/a"),
            ("vs back-test", "compared once 20 signals are closed" if a.get("n", 0) < 20 else f"avg {a['avg_r']:+.3f}R a signal")]


# ------------------------------------------------------------------ daily books (after the close)

def post_daily_books(s, data, res: dict, as_of: str, now: dt.datetime | None = None, post=None) -> dict:
    """One SIGNAL post per daily paper book with orders at the close of ``as_of`` (scripts/paper_orders.py, 22:40 ET).
    These books trade close to close: no heads-up, no intraday updates. Their scoring is the paper account itself."""
    now = now or dt.datetime.now(NY)
    out = {}
    for name, r in res.items():
        todays = [o for o in r.get("orders", []) if o.get("day") == as_of]
        if not todays:
            out[name] = "no order"
            continue
        lines = [f"{o['side'].upper()} {o['shares']:g} {o['symbol']} at {o['price']:.2f} (close)" for o in todays[:8]]
        fields = [("Orders", "\n".join(lines)), ("For the session of", todays[0].get("for_session", "next open")),
                  ("Paper account", f"${r['equity']:,.0f} ({r['total_return']:+.2%} since {r['track_from']})"),
                  ("Stop / target", "None in the rules: the book holds until its next rebalance")]
        if r.get("flags"):
            fields.append(("Flags", "; ".join(r["flags"])[:1000]))
        body = message("book", f"{name}: {len(todays)} paper order{'s' if len(todays) > 1 else ''} at the close of {as_of}", fields,
                       desk="Swing desk", now=now, label="PAPER · candidate being watched",
                       note="Filled at the close as the back-test trades; posted after the nightly paper run",
                       tag=getattr(s, "stocks_tag", ""))
        out[name] = send(s, data, "stocks", body, post=post)
    return out
