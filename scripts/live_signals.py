"""Live signal posts to the two Discord signal channels (stocks, NQ). See abg/research_bot/live_signals.py and docs/28.

  .venv/bin/python scripts/live_signals.py tick              one pass of the live watchers (cron: every minute, 9:30-16:30 ET weekdays)
  .venv/bin/python scripts/live_signals.py status            switches, webhook set (yes/no only), kill switch, today's state, scorecard
  .venv/bin/python scripts/live_signals.py test-post stocks  one message marked TEST to check a channel's webhook (also: nq)
  .venv/bin/python scripts/live_signals.py channels          the bot makes/archives one channel per strategy now (also every 10 min in tick)
  .venv/bin/python scripts/live_signals.py stop "why"        kill switch on: both channels go quiet
  .venv/bin/python scripts/live_signals.py start             kill switch off

Test site only for now: it refuses the live data folder (~/abg-data) until Toluwani says yes to posting from live.
Never prints a webhook address or a key. Paper only: the day leg can send Alpaca PAPER orders (abg/research_bot/day_paper.py, dry run unless ABG_DAY_PAPER_SEND=yes). Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from abg.config import Settings  # noqa: E402
from abg.research_bot import live_signals as LS  # noqa: E402
from abg.research_bot import noise_live as NL  # noqa: E402
from abg.research_bot import signal_bot as SB  # noqa: E402
from abg.research_bot.day_paper import DayPaper  # noqa: E402


EXTRA_DAY_BOOKS = (("DAY-LS", "both", "dayls", "ls"), ("DAY-4E", "four", "day4e", "4e"))   # tag, watcher book, order book, result key


def day_orders(s, data, book="daynb"):
    """Alpaca paper orders for a day book (dry run unless its send switch is yes). No paper key -> held, logged."""
    import httpx
    sys.path.insert(0, str(ROOT / "scripts"))
    from paper_alpaca import Paper
    try:
        api = Paper(s.alpaca_key_id, s.alpaca_secret_key, httpx.Client(timeout=20.0))
    except SystemExit:
        api = None
    return DayPaper(data, api, book=book)


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "status"
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data" and cmd in ("tick", "test-post"):
        sys.exit("refusing to post from the live site's data folder; run from ~/abg-next (posting from live needs a separate yes)")
    now = dt.datetime.now(LS.NY)
    if cmd == "tick":
        res = {"channels": LS.sync_channels(s, data)}
        if LS.channel_state(s, "stocks")["ready"]:
            if not (s.alpaca_key_id and s.alpaca_secret_key):
                res["stocks"] = {"error": "no Alpaca market-data key on this server"}
            else:
                try:
                    orders = day_orders(s, data)
                except Exception as e:                          # the signals keep running without the order side
                    orders, res["day_paper"] = None, f"off: {type(e).__name__}"
                res["stocks"] = NL.Watcher(s, data, NL.AlpacaFeed(s.alpaca_key_id, s.alpaca_secret_key), orders=orders).tick(now)
                if orders:
                    res["day_paper"] = {"mode": "send" if orders.send else "dry run", "settled": orders.settle()}
                live = LS.strategies(data)
                for tag, book, ob, key in EXTRA_DAY_BOOKS:            # batch 180 / 190 day books (his cards Dec 12: dry run first)
                    if tag not in live:
                        continue
                    try:
                        ols = day_orders(s, data, ob)
                    except Exception as e:
                        ols, res[f"day_paper_{key}"] = None, f"off: {type(e).__name__}"
                    try:
                        res[f"stocks_{key}"] = NL.Watcher(s, data, NL.AlpacaFeed(s.alpaca_key_id, s.alpaca_secret_key), orders=ols, book=book).tick(now)
                    except Exception as e:                      # noqa: BLE001  never blocks the first day book
                        res[f"stocks_{key}"] = f"error: {type(e).__name__}: {str(e)[:160]}"
                    if ols:
                        res[f"day_paper_{key}"] = {"mode": "send" if ols.send else "dry run", "settled": ols.settle()}
        else:
            res["stocks"] = "off"
        if s.market_scan and s.alpaca_key_id and s.alpaca_secret_key:   # display-only trend scanner; never blocks the day books
            try:
                from abg.research_bot.market_scan import Scanner
                from abg.stocks.store import BarStore
                from abg.stocks.universe import Universe
                names = Universe.load(BarStore.from_settings(s)).stocks
                res["market_scan"] = Scanner(data, NL.AlpacaFeed(s.alpaca_key_id, s.alpaca_secret_key), names).tick(now)
            except Exception as e:                          # noqa: BLE001
                res["market_scan"] = f"error: {type(e).__name__}: {str(e)[:160]}"
        res["nq"] = "no futures strategy on paper yet" if not LS.FUTURES_ON_PAPER else "off"
        print(json.dumps(res, default=str))
    elif cmd == "channels":
        if data.name == "abg-data":
            sys.exit("refusing on the live data folder")
        print(json.dumps(LS.sync_channels(s, data, force=True)))
    elif cmd == "status":
        st = {"bot": {"set": LS.bot_ready(s), "channels": {k: sorted(v) if isinstance(v, dict) else v for k, v in
                                                            SB.load_map(data).items() if k in ("strategies", "archived")}},
              "strategies_live": sorted(LS.strategies(data)), "channels": {c: LS.channel_state(s, c) for c in LS.CHANNELS}, "kill": LS.kill_state(data),
              "market_data_key": bool(s.alpaca_key_id and s.alpaca_secret_key),
              "nq_strategies_on_paper": sorted(LS.FUTURES_ON_PAPER) or "none yet (waits for a futures pass)"}
        for key, pre in (("today", "noise"), ("today_ls", "noise_ls"), ("today_4e", "noise_4e")):
            p = LS.folder(data) / f"{pre}-{now.date().isoformat()}.json"
            if p.exists():
                j = json.loads(p.read_text())
                st[key] = {k: {"pos": v.get("pos"), "checks_done": len(v.get("done", [])), "headsups": v.get("headsup"), "why": v.get("why")}
                           for k, v in j.get("syms", {}).items()}
        st["scorecard"] = LS.scorecard(LS.trades(data), now.date().isoformat())
        dp = DayPaper(data, None)
        st["day_paper"] = {"mode": "send" if dp.send else "dry run", "today": [r for r in dp.rows() if str(r.get("id", "")).startswith(now.date().isoformat())]}
        for _, _, ob, key in EXTRA_DAY_BOOKS:
            dl = DayPaper(data, None, book=ob)
            st[f"day_paper_{key}"] = {"mode": "send" if dl.send else "dry run", "today": [r for r in dl.rows() if str(r.get("id", "")).startswith(now.date().isoformat())]}
        print(json.dumps(st, indent=1, default=str))
    elif cmd == "test-post":
        ch = argv[1] if len(argv) > 1 else "stocks"
        if ch not in LS.CHANNELS:
            sys.exit(f"channel must be one of {sorted(LS.CHANNELS)}")
        desk = LS.CHANNELS[ch][2]
        body = LS.message("test", f"Test post: the {desk} signal channel is connected", [
            ("What posts here", "🟡 heads-up → 🟢/🔴 signal → 🔵 update → 📒 signal log" if ch == "stocks" else
             "Nothing yet: NQ signals start once a futures strategy passes and goes on paper"),
            ("Mode", "Paper only, test site")], desk=desk, now=now, note="TEST", tag=getattr(s, "stocks_tag", ""))
        print(json.dumps({"test_post": ch, "status": LS.send(s, data, ch, body)}))     # the desk's summary channel
    elif cmd == "stop":
        print(json.dumps(LS.set_kill(data, True, by="terminal", why=" ".join(argv[1:]))))
    elif cmd == "start":
        print(json.dumps(LS.set_kill(data, False, by="terminal")))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
