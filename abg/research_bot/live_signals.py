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
FOOTER = "DAISY · Paper only: no real money · Research, not financial advice"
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
FUTURES_ON_PAPER: dict[str, dict] = {}

# The strategies that post, by tag. Each gets its own channel (signal_bot.py) while its paper book is not stopped on
# the paper tracker. A new strategy is added here (with its watcher) after it passes and Toluwani approves it for paper.
STRATEGIES: dict[str, dict] = {
    "DAY-NB": {"desk": "stocks", "name": "noise_lev_long", "book": "blend_v29 (day leg)", "paper_book": "blend_v29", "color": 0xF0B232,
               "label": "PAPER · hindsight variant, cost-sensitive",
               "about": "Noise-band day trade: QQQ/SPY signal, traded through TQQQ/UPRO, in and out the same day. Orders only: "
                        "BUY at entry, CLOSE at exit (no resting stop: the band is checked every half hour). Paper only. Not financial advice."},
    "DAY-LS": {"desk": "stocks", "name": "noise_lev_both_short3x", "book": "batch 180 long and short day rule", "paper_book": "noise_lev_both_short3x",
               "color": 0xE8705A, "label": "PAPER · DRY RUN · passes back-test (hindsight variant)",
               "about": "Noise-band day trade, both sides: QQQ/SPY signal, BUY TQQQ/UPRO above the band, SELL SHORT TQQQ/UPRO below it, "
                        "CLOSE / COVER at exit, flat by the close. Dry run: no paper orders until its own paper account and Toluwani's yes. Not financial advice."},
    "DAY-4E": {"desk": "stocks", "name": "noise_day4_both", "book": "batch 190 four-ETF long and short day rule (paper 1x, 2x, 3x)",
               "paper_book": "noise_day4_both", "color": 0xD98CE0, "label": "PAPER · DRY RUN · passes back-test (hindsight variant)",
               "about": "Noise-band day trade, both sides, four sleeves: SPY/QQQ/XLK/SOXX signals traded through UPRO/TQQQ/TECL/SOXL, "
                        "BUY above the band, SELL SHORT below it, CLOSE / COVER at exit, flat by the close. Sizes on the account are 1x; "
                        "the paper tracker also scores 2x and 3x. Dry run: no paper orders. Not financial advice."},
    "SWING-V25A": {"desk": "stocks", "name": "blend_v25a", "book": "blend_v25a", "paper_book": "blend_v25a", "color": 0x7CC4FF,
                   "label": "PAPER · passes back-test (hindsight)",
                   "about": "blend_v25a stock book (SEC late-filer and unregistered-sale shorts, SPY hedge, TLT). Nightly changes "
                            "for the next close, sized as % of the account. Paper only. Not financial advice."},
    "ETF-BOOKS": {"desk": "stocks", "name": "tlt_month_end, rebal_flow_ls, blend_flow_long", "book": "SPY/TLT daily books",
                  "paper_book": None, "color": 0xC9B3FF, "label": "PAPER · candidates being watched",
                  "about": "SPY/TLT daily paper books. Orders at the close, posted after the nightly paper run. Paper only. Not financial advice."},
}


def strategies(data) -> dict[str, dict]:
    """The posting strategies that are live on paper: registry plus futures on paper, minus books stopped on the tracker."""
    try:
        from .paper_desk import stopped
        off = set(stopped(Path(data).expanduser()))
    except Exception:
        off = set()
    allst = {**STRATEGIES, **FUTURES_ON_PAPER}
    return {t: v for t, v in allst.items() if not (v.get("paper_book") and v["paper_book"] in off)}


def key_body(desk: str, mine: dict, ids: dict) -> dict:
    """The pinned strategy key for a desk's summary channel."""
    lines = [f"**[{t}]** <#{ids[t]}> · {v['book']} · {v['label']}\n{v['about']}" for t, v in mine.items() if t in ids]
    text = "\n\n".join(lines) or "No strategy posts here yet: one appears once it passes and goes on paper."
    return {"content": f"📌 **DAISY strategy key · {CHANNELS[desk][2]}**", "allowed_mentions": {"parse": []},
            "embeds": [{"title": "Which channel is which", "description": text[:4000], "color": 0x8A9BB0,
                        "footer": {"text": "Strategy channels carry orders only; heads-ups, holds and the nightly log post here · " + FOOTER}}]}


def bot_ready(s) -> bool:
    return bool(getattr(s, "live_signals_bot_token", None) and getattr(s, "live_signals_guild_id", None))


def sync_channels(s, data, force: bool = False, client=None) -> dict:
    """Run the bot's layout sync when channels.json is missing, older than 10 minutes, or the strategy set changed."""
    from . import signal_bot as SB
    if not bot_ready(s):
        return {"bot": "not set up"}
    st = strategies(data)
    m = SB.load_map(data)
    p = SB.map_path(data)
    fresh = p.exists() and (dt.datetime.now().timestamp() - p.stat().st_mtime) < 600
    if not force and fresh and set(m.get("strategies", {})) == set(st):
        return {"bot": "in sync", "strategies": sorted(m["strategies"])}
    try:
        m = SB.Bot(s.live_signals_bot_token, s.live_signals_guild_id, client).sync(data, st)
    except Exception as e:                                       # a status code or type only, never the token
        return {"bot": f"sync failed: {str(e)[:160] if isinstance(e, RuntimeError) else type(e).__name__}"}
    return {"bot": "synced", "strategies": sorted(m["strategies"]), "archived": sorted(m.get("archived", {}))}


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
    on, url, bot = bool(getattr(s, flag, False)), getattr(s, url_attr, None), bot_ready(s)
    why = None if (on and (url or bot)) else ("switch off" if not on else "no webhook or bot set")
    return {"channel": ch, "desk": desk, "on": on, "webhook_set": bool(url), "bot_set": bot, "ready": bool(on and (url or bot)), "why": why}


def _when(now: dt.datetime) -> str:
    n = now.astimezone(NY)
    return f"{n:%a %b} {n.day} · {n:%H:%M} ET"


def message(stage: str, title: str, fields: list[tuple[str, str]], *, desk: str, now: dt.datetime, label: str = "",
            note: str = "", tag: str = "", strategy: str | None = None, copier: str | None = None, trade: str | None = None) -> dict:
    """One Discord message body. ``label`` is the strategy's tier; ``tag`` the site tag; ``strategy`` the strategy tag
    (its colour, a [TAG] in front, strategy and book in the footer). ``copier``: a plain first line for a trade copier
    (orders only); the header then moves into the embed."""
    icon, word, color = STAGES[stage]
    tag = (tag or "").strip()
    st = {**STRATEGIES, **FUTURES_ON_PAPER}.get(strategy or "")
    pre = f"**[{strategy}]** " if strategy else ""
    head = pre + f"{icon} **DAISY · {word}**" + (f" [{tag}]" if tag and tag != "RESEARCH" else "") + f" · {desk} · {_when(now)}"
    foot = ([note] if note else []) + ([f"Strategy {st['name']} · Book {st['book']}"] if st else []) + ([f"Trade {trade}"] if trade else [])
    emb = {"title": (title + (f"  ·  {label}" if label else ""))[:256], "color": st["color"] if st and stage != "log" else color,
           "fields": [{"name": n[:256], "value": (v or "n/a")[:1024], "inline": True} for n, v in fields][:25],
           "footer": {"text": (" · ".join(foot + [FOOTER]))[:2048]}}
    body = {"username": "DAISY signals", "allowed_mentions": {"parse": []}, "content": head[:2000], "embeds": [emb]}
    if copier:
        emb["author"] = {"name": head.replace("**", "")[:256]}
        body["content"] = copier[:2000]
    return body


def _stale_s(s) -> int:
    return int(getattr(s, "live_signals_stale_sec", 120) or 120)


def send(s, data, ch: str, body: dict, *, bar_age_s: float | None = None, post=None, strategy: str | None = None,
         order: bool = False) -> str:
    """Post ``body`` for desk ``ch`` if its switch, a route and the kill switch allow. Returns a status word only.
    With the bot set up, an ``order`` for ``strategy`` goes to that strategy's own channel and everything else to the
    desk's summary channel; without it, everything goes to the desk's webhook. ``post(target, json) -> status_code`` is
    for tests (target is the webhook address or "bot:<channel id>"). Every attempt is logged in posts.jsonl (never an address)."""
    st = channel_state(s, ch)
    k = kill_state(data)
    where = "webhook"
    if not st["ready"]:
        status = f"off ({st['why']})"
    elif k["on"]:
        status = f"muted ({k['which']})"
    elif bar_age_s is not None and bar_age_s > _stale_s(s):
        status = f"stale ({int(bar_age_s)} s old), not posted"
    else:
        try:
            if bot_ready(s):
                from . import signal_bot as SB
                m = SB.load_map(data)
                cid = (m.get("strategies") or {}).get(strategy) if (order and strategy) else None
                where = f"{strategy} channel" if cid else f"{ch} summary"
                cid = cid or (m.get("summary") or {}).get(ch)
                if not cid:
                    code = None
                    status = "no channel yet (run: scripts/live_signals.py channels)"
                elif post is None:
                    code = SB.Bot(s.live_signals_bot_token, s.live_signals_guild_id).post(cid, body)
                else:
                    code = post(f"bot:{cid}", body)
            else:
                url = getattr(s, CHANNELS[ch][1])
                if post is None:
                    import httpx
                    code = httpx.post(url, json=body, timeout=20.0).status_code
                else:
                    code = post(url, body)
            if code is not None:
                status = "posted" if code < 300 else f"post failed (http {code})"
        except Exception as e:                                   # the error's type only: a message could hold an address
            status = f"post failed ({type(e).__name__})"
    with (folder(data) / "posts.jsonl").open("a") as fh:
        fh.write(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "channel": ch, "to": where,
                             "strategy": strategy, "order": order, "head": body.get("content", "")[:200], "status": status}) + "\n")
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
        copier = "\n".join(f"{o['side'].upper()} {o['shares']:g} {o['symbol']} @ close {o['price']:.2f} | ETF-BOOKS {name}" for o in todays[:8])
        body = message("book", f"{name}: {len(todays)} paper order{'s' if len(todays) > 1 else ''} at the close of {as_of}", fields,
                       desk="Swing desk", now=now, label="PAPER · candidate being watched",
                       note="Filled at the close as the back-test trades; posted after the nightly paper run",
                       tag=getattr(s, "stocks_tag", ""), strategy="ETF-BOOKS", copier=copier)
        out[name] = send(s, data, "stocks", body, post=post, strategy="ETF-BOOKS", order=True)
    return out



def _decided(folder_: Path, book: str) -> list[dict]:
    out = []
    for f in Path(folder_).glob(f"decided_{book}_*.json"):
        try:
            d = json.loads(f.read_text())
        except ValueError:
            continue
        if isinstance(d, dict) and isinstance(d.get("weights"), dict) and d.get("for_session"):
            out.append(d)
    return sorted(out, key=lambda d: str(d["for_session"]))


def post_weight_changes(s, data, book: str, paper_folder: Path, now: dt.datetime | None = None, post=None,
                        label: str = "PAPER · passes back-test (hindsight)", min_change: float = 0.005) -> str:
    """A stock book's changes between its two newest decided_<book>_<session>.json files (scripts/paper_track.py, nightly):
    names it opens, closes, or resizes by at least ``min_change`` of the account. They trade at the NEXT close
    (trade_close), so a reader can paper-trade them during that day. Posted once per decision."""
    now = now or dt.datetime.now(NY)
    ds = _decided(paper_folder, book)
    if not ds:
        return "no decision file"
    new = ds[-1]
    old = ds[-2]["weights"] if len(ds) > 1 else {}
    seen = folder(data) / f"posted_{book}.json"
    done = json.loads(seen.read_text()) if seen.exists() else []
    key = f"{new['decided_on_close']}>{new['trade_close']}"
    if key in done:
        return "already posted"
    w = {k: float(v) for k, v in new["weights"].items()}
    o = {k: float(v) for k, v in old.items()}
    rows = []
    for sym in sorted(set(w) | set(o)):
        a, b = o.get(sym, 0.0), w.get(sym, 0.0)
        if abs(b - a) < min_change and not ((a == 0) != (b == 0)):
            continue
        if a == 0:
            what = f"{'SHORT' if b < 0 else 'BUY'} {sym}: new, {b:+.1%}"
        elif b == 0:
            what = f"{'COVER' if a < 0 else 'SELL'} {sym}: close the {a:+.1%} position"
        else:
            what = f"{'ADD' if abs(b) > abs(a) else 'TRIM'} {sym}: {a:+.1%} to {b:+.1%}"
        rows.append((abs(b - a), what))
    rows.sort(reverse=True)
    if not rows:
        status = "no change"
    else:
        lines = [r[1] for r in rows[:20]] + ([f"+{len(rows) - 20} more"] if len(rows) > 20 else [])
        shorts = sum(1 for v in w.values() if v < 0)
        fields = [("Changes (largest first)", "\n".join(lines)[:1024]),
                  ("When", f"At the {new['trade_close']} close (decided on the {new['decided_on_close']} close)"),
                  ("Book after", f"{len(w)} names · {shorts} shorts · gross {sum(abs(v) for v in w.values()):.0%}"),
                  ("Sizes", "% of the account; shorts are hedged inside the book"),
                  ("Stop / target", "None in the rules: held until the book changes it")]
        tag_ = next((t for t, v in STRATEGIES.items() if v.get("paper_book") == book and not t.startswith("DAY-")), None)
        copier = (f"BOOK CHANGES {book} at the {new['trade_close']} close: " + "; ".join(r[1] for r in rows[:40]))[:1900]
        body = message("book", f"{book}: {len(rows)} stock change{'s' if len(rows) > 1 else ''} for the {new['trade_close']} close",
                       fields, desk="Swing desk", now=now, label=label, note="From tonight's paper run; trade at the next close",
                       tag=getattr(s, "stocks_tag", ""), strategy=tag_, copier=copier)
        status = send(s, data, "stocks", body, post=post, strategy=tag_, order=True)
        if status != "posted":
            return status
    seen.write_text(json.dumps((done + [key])[-60:]))
    return status
