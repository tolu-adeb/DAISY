"""Test pitch: build a pitch and see how it would play out before anyone files it.

A member types a ticker, buy or sell, a horizon and (optionally) an entry, stop and targets. DAISY answers from
what it already holds, and writes nothing:

  * the ML shadow reading for the name (research, not a signal)
  * each rule's checks on the last close (would a rule pitch it?)
  * the same level checks a filed analyst pitch gets
  * the factors for and against, from the name's own numbers
  * why it should (or might not) play out for this stock (station.stock_fit)
  * the tested bull / base / bear range, with the stress widening (station.scenarios, docs/27 R8 and R8b)
  * the options alternative where one fits (untested)
  * a replay: the same distances to stop and target, started on every day of the name's own last five years

"Move to pitch book" files it through the normal analyst pitch (admin only). Saved drafts sit in the desk
database under ``test_pitches``. Research, not advice.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import analyst as A

log = logging.getLogger(__name__)
NY = ZoneInfo("America/New_York")
NA = "not in data"
LABEL = "Test pitch, not filed. Research, not advice."
REPLAY_YEARS = 5
REPLAY_LABEL = ("a replay of these distances on the stock's own past, not a back-test of the idea: the windows overlap, "
                "so the days are not independent, and the past does not predict the next trade")
MAX_DRAFTS = 100


# ------------------------------------------------------------------ pure parts (tested in tests/test_sandbox.py)
def atr14(df: pd.DataFrame) -> float | None:
    if df is None or len(df) < 15:
        return None
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    v = float(tr.iloc[-14:].mean())
    return v if v == v else None


def level_replay(df: pd.DataFrame, direction: str, entry: float | None, stop: float | None, target: float | None,
                 horizon: int, years: int = REPLAY_YEARS) -> dict:
    """Start the idea on every session of the last ``years`` years at that day's close, with the stop and target the
    same percentage away as in the pitch, and walk forward ``horizon`` sessions. A day that touches both counts as
    the stop (the cautious reading, as in the paper tracker). Without levels: how often the price moved the pitch's
    way over the horizon. A sell is right when the price falls."""
    out = {"available": False, "label": REPLAY_LABEL}
    h = int(horizon or 20)
    if df is None or len(df) < h + 60:
        return {**out, "why": f"{NA}: not enough daily history for a {h}-session replay"}
    d = df[["high", "low", "close"]].dropna()
    d = d[d.index >= d.index[-1] - pd.DateOffset(years=years)]
    hi, lo, cl = (d[k].to_numpy(dtype=float) for k in ("high", "low", "close"))
    n = len(cl) - h
    if n < 40:
        return {**out, "why": f"{NA}: fewer than 40 start days in the window"}
    sgn = 1 if direction == "buy" else -1
    ref = cl[:n]
    fwd_ret = (cl[h:h + n] / ref - 1) * sgn
    out.update({"available": True, "n": int(n), "horizon": h, "from": str(d.index[0].date()), "to": str(d.index[n - 1].date()),
                "side": "long" if sgn > 0 else "short"})
    base = {"moved_your_way": round(float((fwd_ret > 0).mean()), 4), "median_ret": round(float(np.median(fwd_ret)), 4),
            "avg_ret": round(float(fwd_ret.mean()), 4)}
    e = entry
    ok_levels = bool(e and stop and target and (stop < e < target if sgn > 0 else target < e < stop))
    if not ok_levels:
        why = ("no stop and target given" if not (stop and target) else
               "the stop and target are not on the two sides of the entry for this direction")
        return {**out, **base, "levels": False, "why_no_levels": why,
                "text": (f"Over {n:,} start days since {out['from']}, {base['moved_your_way']:.0%} of {h}-session windows moved "
                         f"the pitch's way; the median move was {base['median_ret'] * 100:+.1f}% (in the pitch's direction). "
                         f"Add a stop and a target to replay the levels ({why}).")}
    sd, td = stop / e - 1, target / e - 1
    win_hi = np.lib.stride_tricks.sliding_window_view(hi[1:], h)[:n]
    win_lo = np.lib.stride_tricks.sliding_window_view(lo[1:], h)[:n]
    sp, tp = (ref * (1 + sd))[:, None], (ref * (1 + td))[:, None]
    s_hit = (win_lo <= sp) if sgn > 0 else (win_hi >= sp)
    t_hit = (win_hi >= tp) if sgn > 0 else (win_lo <= tp)
    big = h + 1
    s_at = np.where(s_hit.any(1), s_hit.argmax(1), big)
    t_at = np.where(t_hit.any(1), t_hit.argmax(1), big)
    stop_first = s_at <= t_at
    stop_first &= s_at < big
    tgt_first = (t_at < s_at)
    neither = ~(stop_first | tgt_first)
    ret = np.where(stop_first, sd * sgn, np.where(tgt_first, td * sgn, fwd_ret))
    days = np.where(stop_first, s_at + 1, np.where(tgt_first, t_at + 1, h))
    risk = abs(sd)
    r_mult = ret / risk
    res = {"levels": True, "stop_pct": round(sd, 4), "target_pct": round(td, 4),
           "target_first": round(float(tgt_first.mean()), 4), "stop_first": round(float(stop_first.mean()), 4),
           "neither": round(float(neither.mean()), 4), "avg_ret": round(float(ret.mean()), 4),
           "avg_r": round(float(r_mult.mean()), 3), "win_rate": round(float((ret > 0).mean()), 4),
           "median_days": int(np.median(days)), "no_levels": base}
    res["text"] = (f"Over {n:,} start days since {out['from']}, a stop {abs(sd):.1%} away and a target {abs(td):.1%} away: "
                   f"the target came first {res['target_first']:.0%} of the time, the stop {res['stop_first']:.0%}, and "
                   f"{res['neither']:.0%} ran out of time. Average {res['avg_r']:+.2f}R a try before costs, "
                   f"median {res['median_days']} sessions held.")
    return {**out, **res}


def _pt(text: str, why: str) -> dict:
    return {"text": text, "from": why}


def factors(sym: str, direction: str, row: dict | None, tech: dict, ml: dict | None, gates: list[dict],
            checks: list[dict], scen: dict | None) -> dict:
    """The things for and against, each from a number DAISY holds. Nothing here is a forecast."""
    r, buy = row or {}, direction != "sell"
    pro, con, notes = [], [], []
    d200 = ((tech or {}).get("trend") or {}).get("dist_200")
    if d200 is not None:
        line = f"{sym} trades {d200:+.1%} from its 200-day average"
        ((pro if (d200 > 0) == buy else con)).append(_pt(line + (": the long trend is with the pitch." if (d200 > 0) == buy
                                                                 else ": the long trend is against the pitch."), "trend"))
    mo = (tech or {}).get("momentum") or {}
    if mo.get("mom_12_1") is not None:
        m = mo["mom_12_1"]
        txt = f"12-month momentum (skipping the last month) is {m:+.1%}" + (f", ahead of {mo['pct']:.0%} of screened stocks" if mo.get("pct") is not None else "")
        ((pro if (m > 0) == buy else con)).append(_pt(txt + ".", "momentum"))
    rsi = ((tech or {}).get("rsi") or {}).get("rsi14")
    if rsi is not None:
        if rsi >= 70:
            (con if buy else pro).append(_pt(f"RSI-14 is {rsi:.0f}, above 70: the stock is stretched after a run.", "rsi"))
        elif rsi <= 30:
            (pro if buy else con).append(_pt(f"RSI-14 is {rsi:.0f}, below 30: the stock is washed out after a fall.", "rsi"))
    if ml and ml.get("scored"):
        p = ml["pct"]
        txt = (f"The ML shadow model ranks it at the {p:.0%} mark of the names it scores (as of {ml.get('as_of')}); "
               "research, not a signal")
        if ml.get("out_of_sample"):                       # never counted for or against: the model never saw this name
            notes.append(_pt(txt + ". Scored live and out of sample (" + "; ".join(ml.get("flags") or []) + "), so it "
                             "is shown for interest and not counted for or against.", "ml"))
        elif p >= 0.8:
            (pro if buy else con).append(_pt(txt + ": near the top.", "ml"))
        elif p <= 0.2:
            (con if buy else pro).append(_pt(txt + ": near the bottom.", "ml"))
        else:
            notes.append(_pt(txt + ": middle of the pack, no lean either way.", "ml"))
    elif ml:
        notes.append(_pt("ML shadow reading: " + (ml.get("why") or NA) + ".", "ml"))
    else:
        notes.append(_pt(f"ML shadow reading: {NA} (the shadow model has not run on this server).", "ml"))
    full = [g for g in gates or [] if g.get("passes")]
    if buy and full:
        pro.append(_pt("Every check of the " + ", ".join(g["book"].replace("_", " ") for g in full)
                       + " rule passes on the last close, so a tested rule backs the idea.", "rules"))
    elif buy and gates:
        best = max(gates, key=lambda g: sum(1 for c in g["checks"] if c["pass"]) / max(1, len(g["checks"])))
        k = sum(1 for c in best["checks"] if c["pass"])
        miss = [c["check"] for c in best["checks"] if c["pass"] is False][:2]
        con.append(_pt(f"No tested rule backs it today. Closest is {best['book'].replace('_', ' ')}, with {k} of "
                       f"{len(best['checks'])} checks" + (f"; missing: {'; '.join(miss)}." if miss else "."), "rules"))
    elif buy:
        con.append(_pt(f"Rule checks: {NA} ({sym} is not in the whole-market screen).", "rules"))
    for c in checks or []:
        if "Earnings" in c["text"] and not c["ok"]:
            con.append(_pt(c["text"] + ".", "earnings"))
        if "Outside the rule universe" in c["text"] or "too new" in c["text"]:
            con.append(_pt(c["text"] + ".", "universe"))
    st = (scen or {}).get("stress") or {}
    if st.get("on"):
        con.append(_pt(f"The market is stressed: the tested range is stretched {st.get('k') or 1:.2f}x, so swings both ways "
                       "are bigger than usual.", "stress"))
    if r.get("sent") in ("negative", "bearish") and buy:
        con.append(_pt("Recent news sentiment on the name is negative.", "news"))
    return {"for": pro[:6], "against": con[:6], "notes": notes}


def verdict(sym: str, direction: str, f: dict, checks: list[dict], replay: dict) -> str:
    word = {"buy": "Buy", "sell": "Sell", "watch": "Watch"}.get(direction, direction)
    bits = [f"Test pitch, {word} {sym}: {len(f['for'])} point(s) for and {len(f['against'])} against"]
    if checks:
        bits.append(f"{sum(1 for c in checks if c['ok'])} of {len(checks)} level checks pass")
    if replay.get("available") and replay.get("levels"):
        bits.append(f"on its own past five years these levels hit the target first {replay['target_first']:.0%} of the time "
                    f"and the stop first {replay['stop_first']:.0%} ({replay['avg_r']:+.2f}R a try before costs)")
    elif replay.get("available"):
        bits.append(f"over {replay['horizon']} sessions the price moved the pitch's way {replay['moved_your_way']:.0%} of the time")
    return "; ".join(bits) + ". Nothing is filed until someone moves it to the pitch book."


def clean_query(q: dict) -> dict:
    """The analyst pitch's own validation, with a placeholder name and thesis: a test needs neither."""
    body = dict(q or {})
    body["analyst"] = body.get("analyst") or "test"
    th = " ".join(str(body.get("thesis") or "").split())
    body["thesis"] = th if len(th) >= 20 else "test pitch, not filed: no thesis yet"
    return A.clean(body)


# ------------------------------------------------------------------ the desk side
class SandboxMixin:
    async def test_pitch(self, q: dict) -> dict:
        """Everything a member wants to see before filing a pitch. Reads only; writes nothing."""
        from . import ml_shadow as MS
        from . import screen as SC
        from . import station as S
        v = clean_query(q)
        sym, h = v["symbol"], int(v["horizon_days"])
        df, source = await self._frame_any(sym)
        df = df[df["close"].notna()] if len(df) else df
        if len(df) < 30:
            raise ValueError(f"no price history for {sym}: DAISY cannot test a pitch on it")
        price, day = float(df["close"].iloc[-1]), str(df.index[-1].date())
        row = dict(self.screen_rows().get(sym) or {})
        atr = row.get("atr14") or atr14(df)
        earnings = ((self.db.kv_get("earnings") or {}).get("dates") or {}).get(sym)
        pc = self._pitch_cfg()
        checks = A.check_levels(v, price, atr, float(pc["min_rr"]), row, earnings, date.fromisoformat(day))
        gates = SC.gate_report(row, self.cfg) if row else []
        tech = S.technical(row, sym) if row else {"as_of": day, "available": False,
                                                  "why": f"{NA}: {sym} is not in the whole-market screen"}
        tech["as_of"] = tech.get("as_of") or day
        ctx = self._brief_ctx(sym, None)
        call = {"buy": "Buy", "sell": "Sell"}.get(v["direction"], "Watch")
        e_days = None
        if earnings:
            try:
                e_days = int(np.busday_count(day, earnings))
            except ValueError:
                e_days = None
        fit = S.stock_fit(sym, None, call if call != "Watch" else "Buy", tech, ctx.get("profile"),
                          (ctx.get("profile_full") or {}).get("peers"), e_days, "analyst")
        entry = v.get("entry") or price
        brief = {"symbol": sym, "technical": tech, "horizon": {"hold_days": h}, "call": {"call": call},
                 "levels": {"entry_ref": entry, "stop": v.get("stop"), "t1": v.get("t1"), "t2": v.get("t2")}}
        try:
            scen = self.brief_scenarios(brief)
        except Exception as e:
            log.info("stocks: test pitch range for %s failed (%s)", sym, type(e).__name__)
            scen = {"available": False, "why": f"{NA}: the range could not be built"}
        try:
            opt = self.brief_options(brief, scen)
        except Exception as e:
            log.info("stocks: test pitch options for %s failed (%s)", sym, type(e).__name__)
            opt = {"available": False, "text": "Stock only: the options play could not be built."}
        try:                                             # names outside the S&P core are scored live, out of sample
            ml = MS.for_any(self.dir, self.store.frame, sym, self.cfg.get("benchmark", "SPY"), self.u.non_stock())
        except Exception:
            ml = MS.for_symbol(MS.latest(self.dir), sym)
        replay = level_replay(df, v["direction"], entry, v.get("stop"), v.get("t1"), h)
        try:                                             # the risk checklist from the study notes (untested)
            rc = self.brief_riskcheck({**brief, "levels": {**brief["levels"], "last_close": price}}, scen, opt, earnings)
        except Exception as e:
            log.info("stocks: test pitch risk checklist for %s failed (%s)", sym, type(e).__name__)
            rc = None
        f = factors(sym, v["direction"], row, tech, ml, gates, checks, scen)
        prof = ctx.get("profile_full") or {}
        comp = S.company(sym, row.get("name") or prof.get("name"), row.get("sector") or prof.get("sector"), None, ctx.get("profile"))
        return {"label": LABEL, "as_of": day, "price": price, "price_source": source,
                "input": {k: v.get(k) for k in ("symbol", "direction", "horizon_days", "entry", "stop", "t1", "t2")},
                "verdict": verdict(sym, v["direction"], f, checks, replay),
                "ml": ml, "factors": f, "fit": fit, "checks": checks, "passed": sum(1 for c in checks if c["ok"]),
                "of": len(checks), "gates": gates, "scenarios": scen, "options_play": opt, "replay": replay, "risk_check": rc,
                "company": comp, "atr": atr, "earnings": earnings or NA,
                "promote": "Move to pitch book files it as an analyst pitch (admin): it then needs the analyst's name and "
                           "a thesis of at least a sentence, and it is scored apart from the rule pitches."}

    def _pitch_cfg(self) -> dict:
        from . import pitch_plan as P
        return P.pitch_cfg(self.cfg)

    # -------------------------------------------------------------- saved drafts (desk database, key test_pitches)
    def test_pitches(self, own_only: bool = False) -> list[dict]:
        own = list(self.db.kv_get("test_pitches") or [])
        if own_only:
            return own
        from abg.research_bot.livemirror import ro_rows             # on the test site: live's saved drafts too (read-only)
        r = ro_rows(self.dir.parent, "stocks/desk.sqlite3", "SELECT v FROM kv WHERE k='test_pitches'")
        try:
            live = json.loads(r[0]["v"]) if r else []
        except ValueError:
            live = []
        ids = {x.get("id") for x in own}
        live = [{**x, "from_live": True} for x in (live or []) if isinstance(x, dict) and x.get("id") not in ids]
        return sorted(own + live, key=lambda x: str(x.get("at") or "")) if live else own

    def save_test_pitch(self, body: dict) -> dict:
        v = clean_query(body)
        rows = self.test_pitches(own_only=True)
        rid = str(body.get("id") or "") or f"tp-{datetime.now(NY).strftime('%Y%m%d%H%M%S')}-{v['symbol']}"
        item = {"id": rid, "at": datetime.now(NY).isoformat(timespec="seconds"),
                "input": {**{k: v.get(k) for k in ("symbol", "direction", "horizon_days", "entry", "stop", "t1", "t2")},
                          "analyst": (body.get("analyst") or "").strip()[:40] or None,
                          "thesis": " ".join(str(body.get("thesis") or "").split())[:1500] or None},
                "verdict": str(body.get("verdict") or "")[:400] or None,
                "moved_to": str(body.get("moved_to") or "")[:80] or None}
        rows = [r for r in rows if r["id"] != rid] + [item]
        self.db.kv_set("test_pitches", rows[-MAX_DRAFTS:])
        return item

    def delete_test_pitch(self, rid: str) -> bool:
        rows = self.test_pitches(own_only=True)
        keep = [r for r in rows if r["id"] != rid]
        self.db.kv_set("test_pitches", keep)
        return len(keep) != len(rows)


def dumps(x) -> str:
    return json.dumps(x, default=str)
