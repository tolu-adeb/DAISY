"""Live watcher for noise_lev_long, the day leg of blend_v29 (batch 29, docs/29), posting to the stocks signal channel.

The rules are batch 29's code (scripts/intraday_batch29.py, noise_book), read live:
  * signal on SPY and QQQ 5-minute closes at the checks 10:00, 10:30, ..., 15:30 ET;
  * noise band: sigma(t) = mean over the past 14 sessions of |close at t / that day's open - 1|;
    upper band = max(today's open, prior close) x (1 + sigma(t));
  * long when a check closes above the upper band, through UPRO (SPY) / TQQQ (QQQ), filled at the next bar's open;
  * weight = min(1, (2% / 14-day daily vol) / 3) of the day leg;
  * at each later check, out when the close is at or below the upper band (the tested code's want-logic: with long
    only, the VWAP part of the stop never closes a trade that is still above the band), else out at the close.
  * re-entry later the same day is allowed (one_entry False).
Costs as tested: UPRO 2.5, TQQQ 2.0 bps a side. 1R = entry to the upper band at entry, on the signal ETF; the band is
only checked every half hour, so a loss can be bigger than 1R. R after costs = leveraged-ETF return net of costs / (3 x risk).

Data: Alpaca IEX bars and latest trades (free, real time). The back-test used SIP bars, so live bands and VWAP can
differ a little: posts say so. The heads-up (within a quarter of the band width of the upper band before a check) is
a display rule only; it never trades. Tier: "passes back-test (hindsight, cost-sensitive, unverified)". Paper only.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from statistics import fmean, stdev

from . import day_context as DC
from . import live_signals as LS

NY = LS.NY
STRATEGY = "noise_lev_long"
TAG = "DAY-NB"
LABEL = "PAPER · hindsight variant, cost-sensitive"
DESK = "Day desk"
SPEC = {"lookback": 14, "vol_target_day": 0.02, "lev_factor": 3.0, "max_w": 1.0, "headsup_frac": 0.25,
        "exec": {"SPY": "UPRO", "QQQ": "TQQQ"}, "bps_side": {"UPRO": 2.5, "TQQQ": 2.0},
        "checks": [f"{h:02d}:{m:02d}" for h in range(10, 16) for m in (0, 30)]}
DATA_NOTE = "Alpaca IEX feed (the back-test used SIP bars)"
# The day books this watcher runs. "long" is the live rule above; "both" is batch 180's noise_lev_both_short3x (docs/29):
# the same bands plus the mirror short side, short when a check closes below the lower band
# (min(today's open, prior close) x (1 - sigma)), covered when a check closes above min(lower band, VWAP) or at the
# close, by selling UPRO / TQQQ short (flat by the close, so no overnight borrow). Toluwani's card, Dec 12 2026:
# paper, dry run first. Costs as tested: measured half-spreads + 0.2 fees, + 0.5 bp locate on shorts (assumed).
BOOKS = {
    "long": {"strategy": STRATEGY, "tag": TAG, "label": LABEL, "both": False, "state": "noise", "about": "blend_v29 day leg",
             "bps_side": SPEC["bps_side"], "locate_bps": 0.0},
    "both": {"strategy": "noise_lev_both_short3x", "tag": "DAY-LS", "label": "PAPER · DRY RUN · passes back-test (hindsight variant)",
             "both": True, "state": "noise_ls", "about": "batch 180, long and short", "bps_side": {"UPRO": 1.26, "TQQQ": 1.03}, "locate_bps": 0.5},
    # batch 190's noise_day4_both: the "both" rule on four sleeves, each a quarter of the book (his card, Dec 12 2026:
    # 1x / 2x / 3x on paper, dry run). TECL / SOXL costs = batch 188's measured medians + 0.2 fees.
    "four": {"strategy": "noise_day4_both", "tag": "DAY-4E", "label": "PAPER · DRY RUN · passes back-test (hindsight variant)",
             "both": True, "state": "noise_4e", "about": "batch 190, long and short on four 3x ETFs",
             "exec": {"SPY": "UPRO", "QQQ": "TQQQ", "XLK": "TECL", "SOXX": "SOXL"},
             "bps_side": {"UPRO": 1.26, "TQQQ": 1.03, "TECL": 2.33, "SOXL": 2.49}, "locate_bps": 0.5},
}


def _bar_key(check: str) -> str:
    """The 5-minute bar whose close is the check: 10:00 -> the bar that starts 09:55."""
    t = dt.datetime.strptime(check, "%H:%M") - dt.timedelta(minutes=5)
    return t.strftime("%H:%M")


def by_day(rows: list[tuple]) -> dict[str, dict[str, tuple]]:
    """rows (ts 'YYYY-MM-DD HH:MM' NY bar start, o, h, l, c, v) -> {day: {hh:mm: (o, h, l, c, v)}}, regular hours only."""
    out: dict[str, dict[str, tuple]] = {}
    for ts, o, h, l, c, v in rows:
        d, hm = ts[:10], ts[11:16]
        if "09:30" <= hm < "16:00":
            out.setdefault(d, {})[hm] = (float(o), float(h), float(l), float(c), float(v or 0))
    return out


def _close_at(bars: dict[str, tuple], key: str) -> float | None:
    ks = [k for k in bars if k <= key]
    return bars[max(ks)][3] if ks else None


def stats(day: str, days: dict[str, dict[str, tuple]]) -> dict | None:
    """sigma at each check, 14-day daily vol and the prior close for ``day``, from earlier sessions only."""
    n = SPEC["lookback"]
    prior = sorted(d for d in days if d < day and "09:30" in days[d] and len(days[d]) >= 60)
    if len(prior) < n + 1:
        return None
    last = prior[-n:]
    sigma = {}
    for ck in SPEC["checks"]:
        moves = [abs(_close_at(days[d], _bar_key(ck)) / days[d]["09:30"][0] - 1) for d in last]
        sigma[ck] = fmean(moves)
    every = sorted(d for d in days if d < day and days[d])     # half days too: the tested rule reads their close as a prior close
    cl = {d: days[d][max(days[d])][3] for d in every}
    rets = [cl[d] / cl[every[every.index(d) - 1]] - 1 for d in last]
    closes = [cl[every[-1]]]
    vol = stdev(rets)
    w = min(SPEC["max_w"], SPEC["vol_target_day"] / vol / SPEC["lev_factor"]) if vol > 0 else None
    y = days[prior[-1]].values()                               # yesterday's range: display context only (day_context)
    return {"sigma": sigma, "daily_vol": vol, "weight": w, "prev_close": closes[-1], "from": last[0], "to": last[-1],
            "prev_high": max(r[1] for r in y), "prev_low": min(r[2] for r in y)}


def _vwap(bars: dict[str, tuple], key: str) -> float | None:
    num = den = 0.0
    for k in sorted(bars):
        if k > key:
            break
        o, h, l, c, v = bars[k]
        num += (h + l + c) / 3 * v
        den += v
    return num / den if den > 0 else None


def _short(tid: str) -> str:
    """2026-12-07-noise_lev_long-QQQ-1 -> 1207-QQQ-1."""
    p = tid.split("-")
    return f"{p[1]}{p[2]}-{p[-2]}-{p[-1]}" if len(p) >= 6 else tid


def _pct(x: float) -> str:
    return f"{x:+.2%}"


def _r_after_cost(entry_x: float, exit_x: float, bps: float, risk_frac: float, side: int = 1, locate_bps: float = 0.0) -> tuple[float, float]:
    net = side * (exit_x / entry_x - 1) - 2 * bps / 1e4 - (locate_bps / 1e4 if side < 0 else 0.0)
    return net, net / (SPEC["lev_factor"] * risk_frac)


class Watcher:
    """One trading day of a day book (BOOKS). State lives in <data>/research/live_signals/<state>-YYYY-MM-DD.json."""

    def __init__(self, s, data, feed, post=None, orders=None, book: str = "long"):
        self.s, self.data, self.feed, self.post, self.orders = s, Path(data).expanduser(), feed, post, orders   # orders: day_paper.DayPaper
        self.tag = getattr(s, "stocks_tag", "") or ""
        self.b = BOOKS[book]
        self.ex = self.b.get("exec", SPEC["exec"])                  # signal ETF -> traded 3x ETF; each sleeve is 1/len of the book

    def _state_path(self, day: str) -> Path:
        return LS.folder(self.data) / f"{self.b['state']}-{day}.json"

    def _load(self, day: str) -> dict:
        p = self._state_path(day)
        return json.loads(p.read_text()) if p.exists() else {"day": day, "syms": {}, "log_posted": False, "closed_day": False}

    def _save(self, st: dict) -> None:
        self._state_path(st["day"]).write_text(json.dumps(st, indent=1))

    def _send(self, body: dict, age: float | None, order: bool = False) -> str:
        return LS.send(self.s, self.data, "stocks", body, bar_age_s=age, post=self.post, strategy=self.b["tag"], order=order)

    def tick(self, now: dt.datetime | None = None) -> dict:
        now = (now or dt.datetime.now(NY)).astimezone(NY)
        day, hm = now.date().isoformat(), now.strftime("%H:%M")
        if now.weekday() >= 5 or hm < "09:31" or hm > "16:30":
            return {"skipped": "outside the session"}
        st = self._load(day)
        out = {"day": day, "at": hm, "events": []}
        if "stats" not in st:
            hist, err = self.feed.bars5(list(self.ex), (now - dt.timedelta(days=40)).date().isoformat(), day)
            if err:
                return {**out, "error": f"history: {err}"}
            days = {s_: by_day(rows) for s_, rows in hist.items()}
            st["stats"] = {s_: stats(day, days.get(s_, {})) for s_ in self.ex}
            self._save(st)
        today, err = self.feed.bars5(list(self.ex), day, day)
        if err:
            return {**out, "error": f"today: {err}"}
        latest, err = self.feed.latest(list(self.ex) + list(self.ex.values()))
        if err:
            return {**out, "error": f"latest: {err}"}
        for sym, ex in self.ex.items():
            sstat = st["stats"].get(sym)
            bars = by_day(today.get(sym, [])).get(day, {})
            ss = st["syms"].setdefault(sym, {"pos": 0, "done": [], "headsup": [], "trade": None, "n": 0})
            if not sstat or not sstat.get("weight") or "09:30" not in bars:
                ss["why"] = "not in data (needs 15 earlier sessions and today's open)"
                continue
            if st["closed_day"]:                                # a half day's later checks have no market behind them
                continue
            out["events"] += self._symbol(now, day, sym, ex, sstat, bars, latest, ss)
        if self.orders and "15:40" <= hm < "15:50":                 # the rule exits at the close: market-on-close sell
            for sym, ex in self.ex.items():
                t = (st["syms"].get(sym) or {}).get("trade")
                if t:
                    r = self.orders.moc(t["id"], ex, (latest.get(ex) or (t["entry_x"], None))[0])
                    if r:
                        out["events"].append({"moc": t["id"], "paper": r})
        if not st["closed_day"] and (hm >= "16:00" or self._ended_early(now, today)):
            for sym, ex in self.ex.items():
                ss = st["syms"].get(sym) or {}
                if ss.get("pos"):
                    bars = by_day(today.get(sym, [])).get(day, {})
                    out["events"].append(self._close(now, day, sym, ex, ss, bars[max(bars)][3], latest, "at the close", age=None))
            st["closed_day"] = True
        if st["closed_day"] and not st["log_posted"] and hm >= "16:05":
            card = LS.scorecard([r for r in LS.trades(self.data) if r.get("strategy") == self.b["strategy"]], day)
            body = LS.message("log", f"Scorecard: {self.b['strategy']} (paper, since start)", LS.scorecard_fields(card), desk=DESK, now=now,
                              note="Graded from the paper signal log", tag=self.tag, strategy=self.b["tag"])
            out["events"].append({"log": self._send(body, None)})
            st["log_posted"] = True
        self._save(st)
        return out

    def _ended_early(self, now, today) -> bool:
        """A half day: no new bar for 20 minutes after 12:55 ET."""
        last = max((r[0] for rows in today.values() for r in rows), default=None)
        if not last or now.strftime("%H:%M") < "13:15":
            return False
        t = dt.datetime.fromisoformat(last).replace(tzinfo=NY) + dt.timedelta(minutes=5)
        return (now - t).total_seconds() > 20 * 60

    def _symbol(self, now, day, sym, ex, sstat, bars, latest, ss) -> list[dict]:
        ev = []
        o0 = bars["09:30"][0]
        ref, lo_ref = max(o0, sstat["prev_close"]), min(o0, sstat["prev_close"])
        for ck in SPEC["checks"]:
            if ck in ss["done"] or ck > now.strftime("%H:%M"):
                continue
            key = _bar_key(ck)
            if key not in bars:
                if (now - dt.datetime.fromisoformat(f"{day}T{ck}").replace(tzinfo=NY)).total_seconds() < 180:
                    break                                       # the check's bar has not arrived yet: wait for it
                if not [k for k in bars if k <= key]:
                    ss["done"].append(ck)
                    continue
            p = _close_at(bars, key)
            ub, lb = ref * (1 + sstat["sigma"][ck]), lo_ref * (1 - sstat["sigma"][ck])
            age = (now - dt.datetime.fromisoformat(f"{day}T{ck}").replace(tzinfo=NY)).total_seconds()
            ss["done"].append(ck)
            pos = ss["pos"]
            want = pos
            vw = _vwap(bars, key)
            ss["ctx"] = DC.context(bars, key, sstat, vw)["text"]   # display only: no rule below reads it
            if pos > 0 and p < max(ub, vw or ub):
                want = 0
            elif pos < 0 and p > min(lb, vw or lb):
                want = 0
            if want == 0 and p > ub:                           # the tested want-logic (re-entry allowed)
                want = 1
            elif want == 0 and self.b["both"] and p < lb:
                want = -1
            if want == pos:
                if pos:
                    ss["trade"]["level"] = ub if pos > 0 else lb
                    ev.append(self._update(now, sym, ex, ss, p, ss["trade"]["level"], vw, ck, age))
                continue
            if pos:
                ev.append(self._close(now, day, sym, ex, ss, p, latest, f"{ck} check closed back {'at or below' if pos > 0 else 'above'} the band", age))
            if want:
                ev.append(self._open(now, day, sym, ex, sstat, ss, p, ub if want > 0 else lb, vw, ck, latest, age, side=want))
        if ss["pos"] == 0 and now.strftime("%H:%M") < "15:30":       # heads-up for the next check
            nxt = next((c for c in SPEC["checks"] if c > now.strftime("%H:%M")), None)
            lp = (latest.get(sym) or (None, None))[0]
            if nxt and lp and nxt not in ss["headsup"]:
                ubn = ref * (1 + sstat["sigma"][nxt])
                if lp >= ubn - SPEC["headsup_frac"] * ref * sstat["sigma"][nxt]:
                    ss["headsup"].append(nxt)
                    body = LS.message("headsup", f"Setup forming: {sym} near its upper noise band", [
                        ("Strategy", f"{self.b['strategy']} ({self.b['about']})"), ("Would trade", f"{ex} (3x {sym})"),
                        ("Trigger", f"{sym} {nxt} 5-min close above {ubn:.2f}"),
                        ("Now", f"{sym} {lp:.2f} ({(ubn - lp) / lp:+.2%} to the band)"), ("Valid until", f"{nxt} ET check"),
                        ("Data", DATA_NOTE)], desk=DESK, now=now, label=self.b["label"], note="No trade yet. A heads-up is not a signal", tag=self.tag, strategy=self.b["tag"])
                    lt = (latest.get(sym) or (None, None))[1]
                    ev.append({"headsup": sym, "check": nxt, "post": self._send(body, (now - lt).total_seconds() if lt else None)})
        return ev

    def _open(self, now, day, sym, ex, sstat, ss, p, level, vw, ck, latest, age, side: int = 1) -> dict:
        px_u = (latest.get(sym) or (p, None))[0] or p
        px_x = (latest.get(ex) or (None, None))[0]
        if not px_x:
            ss["done"].remove(ck)                               # no price for the ETF yet: try the check again next tick
            return {"open": sym, "held": f"no latest {ex} trade"}
        risk = max(side * (px_u - level) / px_u, 0.0005)
        ss["n"] += 1
        strat, tag = self.b["strategy"], self.b["tag"]
        tid = f"{day}-{strat}-{sym}-{ss['n']}"
        w = sstat["weight"]
        word, stage = ("long", "long") if side > 0 else ("short", "short")
        ss.update(pos=side, trade={"id": tid, "entry_u": px_u, "entry_x": px_x, "risk": risk, "level": level, "check": ck, "w": w, "side": side, "ex": ex, "share": round(1 / len(self.ex), 6)})
        LS.record(self.data, {"event": "open", "id": tid, "day": day, "strategy": strat, "symbol": ex, "signal_on": sym, "side": word,
                              "entry": px_x, "entry_signal": px_u, "exit_level": level, "risk_frac": risk, "weight": w, "check": ck,
                              "time": now.strftime("%H:%M:%S"), "late": age > LS._stale_s(self.s)})
        one_r = w * SPEC["lev_factor"] * risk
        paper = self.orders.open(tid, ex, px_x, w * 2 / len(self.ex), fresh=age <= LS._stale_s(self.s), side="buy" if side > 0 else "sell") if self.orders else None
        cost = f"{self.b['bps_side'][ex]} bps a side (as tested)" + (f" + {self.b['locate_bps']} bp locate (assumed)" if side < 0 and self.b["locate_bps"] else "")
        if side > 0:
            title, exit_txt = f"Long {ex} ({sym} closed above its band at {ck})", f"{sym} check close at or below {level:.2f} ({-risk:.2%})"
            copier = f"BUY {ex} @ {px_x:.2f} | {tag} {_short(tid)}"
        else:
            title, exit_txt = f"Short {ex} ({sym} closed below its band at {ck})", f"{sym} check close above {level:.2f} or VWAP ({risk:+.2%})"
            copier = f"SELL SHORT {ex} @ {px_x:.2f} | {tag} {_short(tid)}"
        body = LS.message(stage, title, [
            ("Entry (paper)", f"{ex} {px_x:.2f} ({sym} {px_u:.2f})"), ("Exit level (1R)", exit_txt),
            ("Target", "No fixed target: out at the band or at the close"),
            ("Size", f"{w:.0%} of the day leg in {ex}; 1R ≈ {one_r:.2%} of the leg"),
            ("VWAP", f"{vw:.2f}" if vw else "not in data"),
            ("Cost assumed", cost)] + ([("Alpaca paper", paper)] if paper else [])
            + ([(f"Context on {sym} ({DC.LABEL})", ss["ctx"])] if ss.get("ctx") else []),
            desk=DESK, now=now, label=self.b["label"], note=f"No resting stop: exit comes as a CLOSE order. Band checked every half hour, so a loss can pass 1R · {DATA_NOTE}",
            tag=self.tag, strategy=tag, copier=copier, trade=_short(tid))
        return {"open": tid, "post": self._send(body, age, order=True)}

    def _update(self, now, sym, ex, ss, p, level, vw, ck, age) -> dict:
        t = ss["trade"]
        side = t.get("side", 1)
        open_r = side * (p - t["entry_u"]) / (t["entry_u"] * t["risk"])
        word, where = ("long", "above") if side > 0 else ("short", "below")
        body = LS.message("update", f"{ex} {word}: still {where} the band at {ck} ({open_r:+.1f}R on {sym})", [
            ("Price", f"{sym} {p:.2f}"), ("Exit level now", f"{sym} {level:.2f}"), ("VWAP", f"{vw:.2f}" if vw else "not in data"),
            ("Rule", f"Hold while each half-hour check closes {where} the band")]
            + ([(f"Context on {sym} ({DC.LABEL})", ss["ctx"])] if ss.get("ctx") else []), desk=DESK, now=now, label=self.b["label"],
            note="Only what the written rules do. No order", tag=self.tag, strategy=self.b["tag"], trade=_short(t["id"]))
        return {"update": t["id"], "post": self._send(body, age)}

    def _close(self, now, day, sym, ex, ss, p, latest, why, age) -> dict:
        t = ss["trade"]
        side = t.get("side", 1)
        px_x = (latest.get(ex) or (None, None))[0] or t["entry_x"] * (1 + SPEC["lev_factor"] * (p / t["entry_u"] - 1))
        net, r = _r_after_cost(t["entry_x"], px_x, self.b["bps_side"][ex], t["risk"], side, self.b["locate_bps"])
        word = "long" if side > 0 else "short"
        LS.record(self.data, {"event": "closed", "id": t["id"], "day": day, "strategy": self.b["strategy"], "symbol": ex, "signal_on": sym,
                              "side": word, "entry": t["entry_x"], "exit": px_x, "exit_signal": p, "net": round(net, 6), "r": round(r, 3),
                              "leg_pnl": round(net * t["w"], 6), "why": why, "exit_time": now.strftime("%H:%M:%S")})
        ss.update(pos=0, trade=None)
        paper = self.orders.close(t["id"], ex, px_x) if self.orders else None
        mark = "✅" if r >= 0.1 else ("❌" if r <= -0.1 else "⚪")
        verb = "CLOSE" if side > 0 else "COVER"
        body = LS.message("closed", f"{mark} {ex} {word} closed {why}: {r:+.2f}R after costs", [
            ("Exit (paper)", f"{ex} {px_x:.2f} ({sym} {p:.2f})"), ("Entry", f"{ex} {t['entry_x']:.2f}"),
            ("Result", f"{_pct(net)} on {ex} after costs · {_pct(net * t['w'])} of the day leg")] + ([("Alpaca paper", paper)] if paper else []),
            desk=DESK, now=now, label=self.b["label"], note="Scored in the signal log", tag=self.tag, strategy=self.b["tag"],
            copier=f"{verb} {ex} @ {px_x:.2f} | {self.b['tag']} {_short(t['id'])}", trade=_short(t["id"]))
        return {"closed": t["id"], "r": round(r, 3), "post": self._send(body, age, order=True)}


class AlpacaFeed:
    """Read-only Alpaca market data (IEX feed). Errors name a type or status code, never a key."""
    BARS = "https://data.alpaca.markets/v2/stocks/bars"
    SNAP = "https://data.alpaca.markets/v2/stocks/snapshots"

    def __init__(self, key_id: str, secret: str, client=None):
        import httpx
        self.h = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret}
        self.c = client or httpx.Client(timeout=20.0)

    def bars5(self, symbols: list[str], start: str, end: str) -> tuple[dict, str | None]:
        out: dict[str, list] = {s_: [] for s_ in symbols}
        params = {"symbols": ",".join(symbols), "timeframe": "5Min", "feed": "iex", "limit": 10000, "adjustment": "raw",
                  "start": dt.datetime.fromisoformat(f"{start}T09:30:00").replace(tzinfo=NY).isoformat(),
                  "end": dt.datetime.fromisoformat(f"{end}T16:00:00").replace(tzinfo=NY).isoformat()}
        try:
            for _ in range(20):
                r = self.c.get(self.BARS, params=params, headers=self.h)
                if r.status_code != 200:
                    return out, f"http {r.status_code}"
                j = r.json() or {}
                for sym, rows in (j.get("bars") or {}).items():
                    for b in rows:
                        t = dt.datetime.fromisoformat(str(b["t"]).replace("Z", "+00:00")).astimezone(NY)
                        out.setdefault(sym, []).append((t.strftime("%Y-%m-%d %H:%M"), b["o"], b["h"], b["l"], b["c"], b.get("v", 0)))
                if not j.get("next_page_token"):
                    break
                params["page_token"] = j["next_page_token"]
        except Exception as e:
            return out, type(e).__name__
        return out, None

    def latest(self, symbols: list[str]) -> tuple[dict, str | None]:
        try:
            r = self.c.get(self.SNAP, params={"symbols": ",".join(symbols), "feed": "iex"}, headers=self.h)
            if r.status_code != 200:
                return {}, f"http {r.status_code}"
            j = r.json() or {}
            snaps = j.get("snapshots") if isinstance(j.get("snapshots"), dict) else j
            out = {}
            for sym, sn in snaps.items():
                lt = (sn or {}).get("latestTrade") or {}
                if lt.get("p"):
                    out[sym] = (float(lt["p"]), dt.datetime.fromisoformat(str(lt["t"])[:19] + "+00:00").astimezone(NY))
            return out, None
        except Exception as e:
            return {}, type(e).__name__

