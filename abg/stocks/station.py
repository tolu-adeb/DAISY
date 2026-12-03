"""The Thesis Station (Phase 5): short, near-presentable thesis briefs on trade ideas.

One brief per idea, in a fixed order: headline, the call, the play, the time period, the levels, why now, the case
(bull and bear), the technical read, the fundamental read, risks and what would prove it wrong, and the source line.

Every number in a brief is read from a computed pack, a watchlist card or the whole-market screen; the sentences
are templates around those numbers. Nothing here creates, removes or sizes a rule signal. Sources, each labelled:

    rule          today's rule triggers and open rule pitches (tested)
    near_trigger  names one step from a rule (Rank 3): "what would make this a buy" (untested as a call)
    analyst       members' ideas from Explore (the analyst's levels, checked by DAISY)
    research      names from the market scan outside the rule universe (untested)

Pure functions; the desk does the I/O. Research, not advice.
"""
from __future__ import annotations

from datetime import date

from .live import BOOK_LABEL

NA = "not in data"
SOURCES = {
    "rule": {"label": "Rule pitch", "tested": True,
             "note": "A written rule triggered on the daily close; the entry is the next open, as back-tested."},
    "near_trigger": {"label": "Near-trigger idea", "tested": False,
                     "note": "One step from a rule. Not a call yet: it says what would make this a buy."},
    "analyst": {"label": "Analyst pitch", "tested": False,
                "note": "A fund member's idea. The thesis and levels are the analyst's; DAISY checked them."},
    "research": {"label": "Research idea", "tested": False,
                 "note": "From the whole-market scan, outside what the rules can pitch. Never back-tested."},
}
SOURCE_ORDER = {"rule": 0, "analyst": 1, "near_trigger": 2, "research": 3}
CALL = {"BUY": "Buy", "ADD": "Buy", "SELL": "Sell", "TRIM": "Sell", "HOLD": "Hold", "REBALANCE": "Hold",
        "WATCH": "Hold", "AVOID": "Avoid"}
OPTIONS_LABEL = "untested: options are not back-tested; a plain description, not a trade"


# --------------------------------------------------------------------------- small formatters
def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _px(x) -> str:
    v = _f(x)
    return NA if v is None else f"${v:,.2f}"


def _pc(x, d=1, sign=True) -> str:
    v = _f(x)
    return NA if v is None else (f"{v:+.{d}%}" if sign else f"{v:.{d}%}")


def _usd_m(x) -> str:
    v = _f(x)
    if v is None:
        return NA
    return f"${v / 1e9:,.1f}B" if v >= 1e9 else f"${v / 1e6:,.0f}M"


def _pt(text: str, num=None, unit: str | None = None) -> dict:
    return {"text": text, "num": num, "unit": unit}


def _sessions_until(a: str | None, b: str | None) -> int | None:
    """Weekdays from ``a`` to ``b`` (a trading-day estimate; exchange holidays not removed)."""
    try:
        da, db = date.fromisoformat(str(a)[:10]), date.fromisoformat(str(b)[:10])
    except (TypeError, ValueError):
        return None
    if db <= da:
        return 0
    import numpy as np
    return int(np.busday_count(da, db))


# --------------------------------------------------------------------------- the reads
def technical(r: dict | None, symbol: str) -> dict:
    """Trend, momentum, RSI, support and resistance, and volume, from the screen row (the last close)."""
    r = r or {}
    c = _f(r.get("close"))
    out = {"as_of": r.get("day"), "chart": {"symbol": symbol, "sessions": 130}}
    if c is None:
        return {**out, "available": False, "why": f"{NA}: {symbol} is not in the whole-market screen"}
    s50, s200, e50, e200 = (_f(r.get(k)) for k in ("sma50", "sma200", "ema50", "ema200"))
    if s200:
        up = c > s200 and (s50 is None or c > s50)
        down = c < s200 and (s50 is None or c < s50)
        word = "Uptrend" if up else "Downtrend" if down else "Mixed trend"
        bits = [f"close {_px(c)} is {_pc(c / s200 - 1)} from its 200-day average"]
        if s50:
            bits.append(f"{_pc(c / s50 - 1)} from its 50-day")
        if e50 and e200:
            bits.append(f"50-day EMA {'above' if e50 > e200 else 'below'} the 200-day")
        trend = {"word": word, "text": f"{word}: " + ", ".join(bits) + ".", "dist_200": round(c / s200 - 1, 4)}
    else:
        trend = {"word": NA, "text": f"Trend: {NA} (under 200 sessions of history).", "dist_200": None}
    m12, mp, mh, mhp = _f(r.get("mom_12_1")), _f(r.get("mom_pct")), _f(r.get("macd_hist")), _f(r.get("macd_hist_prev"))
    mom_bits = []
    if m12 is not None:
        mom_bits.append(f"12-1 month return {_pc(m12)}")
    if mp is not None:
        mom_bits.append(f"stronger than {mp:.0%} of eligible stocks after adjusting for volatility")
    if mh is not None and mhp is not None:
        mom_bits.append(f"MACD histogram {'rising' if mh > mhp else 'falling'} ({mh:+.2f})")
    momentum = {"text": ("Momentum: " + ", ".join(mom_bits) + ".") if mom_bits else f"Momentum: {NA}.",
                "mom_12_1": m12, "pct": mp}
    r14, r2 = _f(r.get("rsi14")), _f(r.get("rsi2"))
    if r14 is not None:
        zone = "overbought (above 70)" if r14 > 70 else "oversold (below 30)" if r14 < 30 else "neutral"
        rsi = {"text": f"RSI(14) {r14:.0f}, {zone}" + (f"; RSI(2) {r2:.0f}." if r2 is not None else "."), "rsi14": round(r14, 1)}
    else:
        rsi = {"text": f"RSI: {NA}.", "rsi14": None}
    lv_dn = sorted([(v, k) for k, v in (("50-day average", s50), ("200-day average", s200),
                                         ("52-week low", _f(r.get("lo252")))) if v and v < c], reverse=True)
    lv_up = sorted([(v, k) for k, v in (("yesterday's high", _f(r.get("prev_high"))), ("52-week high", _f(r.get("hi252"))))
                    if v and v > c])
    support = [{"level": round(v, 2), "what": k, "dist": round(v / c - 1, 4)} for v, k in lv_dn[:2]]
    resistance = [{"level": round(v, 2), "what": k, "dist": round(v / c - 1, 4)} for v, k in lv_up[:2]]
    sr = "Support: " + ("; ".join(f"{_px(x['level'])} ({x['what']}, {_pc(x['dist'])})" for x in support) or "none below on these measures")
    sr += ". Resistance: " + ("; ".join(f"{_px(x['level'])} ({x['what']}, {_pc(x['dist'])})" for x in resistance)
                              or "none above: it is at a 52-week high") + "."
    adv = _f(r.get("adv20_usd"))
    volume = {"text": (f"Volume: {_usd_m(adv)} a day (20-day average). Volume trend: {NA}." if adv else f"Volume: {NA}."),
              "adv20_usd": adv}
    atr = _f(r.get("atr14"))
    return {**out, "available": True, "close": c, "trend": trend, "momentum": momentum, "rsi": rsi,
            "support": support, "resistance": resistance, "levels_text": sr, "volume": volume,
            "atr14": atr, "atr_pct": round(atr / c, 4) if atr and c else None,
            "moves": {"1d": _f(r.get("chg_1d")), "5d": _f(r.get("chg_5d")), "21d": _f(r.get("chg_21d"))}}


def fundamental(pack: dict | None) -> dict:
    """Valuation against peers, growth and margins, where the pack has them."""
    p = pack or {}
    ov, inv = p.get("overview") or {}, ((p.get("plan") or {}).get("investment") or {})
    met = ov.get("metrics") or {}
    lines, missing = [], []
    fpe, pe = _f(ov.get("pe_ntm")), _f(ov.get("pe_ltm"))
    peers = [x for x in (p.get("peers") or []) if _f(x.get("forward_pe"))]
    if fpe is not None:
        if peers:
            med = sorted(_f(x["forward_pe"]) for x in peers)[len(peers) // 2]
            lines.append(_pt(f"Forward P/E {fpe:.1f} against a peer median of {med:.1f} ({len(peers)} peers): "
                             f"{'cheaper' if fpe < med else 'dearer'} than its peers.", fpe))
        else:
            lines.append(_pt(f"Forward P/E {fpe:.1f}; peer comparison {NA}.", fpe))
    elif pe is not None:
        lines.append(_pt(f"Trailing P/E {pe:.1f}; forward P/E {NA}.", pe))
    else:
        missing.append("valuation multiples")
    g = _f(met.get("EPS growth (TTM, YoY)"))
    if g is not None:
        lines.append(_pt(f"EPS growth {g:+.1f}% year on year (trailing twelve months).", g, "%"))
    else:
        missing.append("growth")
    marg = [(k, _f(met.get(k))) for k in ("Gross margin", "Operating margin", "Net margin") if _f(met.get(k)) is not None]
    if marg:
        lines.append(_pt("Margins: " + ", ".join(f"{k.lower()} {v:.1%}" if abs(v) <= 1.5 else f"{k.lower()} {v:.1f}%"
                                                 for k, v in marg) + ".", marg[0][1]))
    else:
        missing.append("margins")
    up = _f(inv.get("upside"))
    if inv.get("available") and up is not None:
        lines.append(_pt(f"Fair value {_px(inv.get('fair_value'))}, {_pc(up)} from the price "
                         f"({inv.get('methods') or 0} valuation methods).", up))
    if _f(inv.get("street_upside")) is not None:
        lines.append(_pt(f"Street target {_px(inv.get('street_target'))}, {_pc(inv['street_upside'])} away.", inv["street_upside"]))
    return {"available": bool(lines), "lines": lines, "missing": missing, "source": ov.get("source"),
            "as_of": ov.get("as_of"), "market_cap": ov.get("market_cap"), "sector": ov.get("sector") or p.get("sector"),
            "industry": ov.get("industry"),
            "why": None if lines else f"{NA}: no fundamentals came back for this name, so the case is price behaviour alone"}


def _horizon_bucket(days) -> str:
    d = _f(days)
    if d is None:
        return "unknown"
    return "days" if d <= 10 else "weeks" if d <= 45 else "months"


def _scan_day(text) -> str:
    """Watch cards are written on the scan's own close, so their "today" is the scan day, not the reader's today."""
    return str(text or "").replace("today's", "the scan day's")


def _options(call: str, hold_days) -> dict:
    d = _f(hold_days)
    if call != "Buy":
        return {"text": "No options play: this is not a buy.", "label": OPTIONS_LABEL}
    if d is None:
        return {"text": "No options play: this book has no tested hold length to price an option against.",
                "label": OPTIONS_LABEL}
    if d < 10:
        return {"text": "No options play: the hold is too short for time decay to be worth paying.", "label": OPTIONS_LABEL}
    days = 45 if d <= 30 else 90
    return {"text": f"A call spread about {days} days out, bought near the entry and sold near the first target, "
                    f"caps the cost at the spread's price.", "label": OPTIONS_LABEL, "days": days}


# --------------------------------------------------------------------------- briefs
def _base(source: str, sid: str, symbol: str, name: str | None, sector: str | None) -> dict:
    s = SOURCES[source]
    return {"id": sid, "symbol": symbol, "name": name or symbol, "sector": sector or None, "source": source,
            "source_label": s["label"], "tested": s["tested"], "source_note": s["note"],
            "label": "tested rule" if s["tested"] else "untested", "disclaimer": "Research, not advice."}


def _book_headline(pack: dict, call: str, tech: dict, earnings_days: int | None) -> str:
    sym, book, f = pack["symbol"], pack.get("book"), pack.get("facts") or {}
    tail = f", earnings in {earnings_days} trading days" if earnings_days is not None and earnings_days <= 25 else ""
    if call == "Sell":
        reason = str(pack.get("reason") or "rule exit").replace("_", " ")
        return f"Sell {sym}: the {BOOK_LABEL.get(book, book).lower()} exit fired ({reason})"
    if book == "trend_pullback":
        return f"Buy {sym} on the pullback: uptrend intact{tail}"
    if book == "mean_reversion":
        r2 = _f(f.get("rsi2"))
        return f"Buy {sym} into the sell-off: RSI(2) {r2:.0f}, still above its 200-day{tail}" if r2 is not None else \
            f"Buy {sym} into the sell-off: still above its 200-day{tail}"
    if book == "xs_momentum":
        mp = (tech.get("momentum") or {}).get("pct")
        return f"Buy {sym} for momentum: " + (f"stronger than {mp:.0%} of the market's 12-month trends" if mp is not None
                                              else "one of the market's strongest 12-month trends") + tail
    if book == "dual_momentum":
        return f"Rotate into {sym}: one of the strongest sectors or markets while the switch is risk-on"
    if book == "crisis_alpha":
        return f"{call} {sym} as part of the crisis sleeve while crisis mode is on"
    return f"{call} {sym}{tail}"


def from_pack(pack: dict, row: dict | None = None, scr: dict | None = None, today: str | None = None) -> dict:
    """A rule pitch or an analyst pitch, from its pack (and its pitch-book row when there is one)."""
    rec, pl = pack.get("rec") or {}, pack.get("plan") or {}
    tg, ent, risk, base = pl.get("targets") or {}, pl.get("entry") or {}, pl.get("risk") or {}, pl.get("base_rates") or {}
    conv = rec.get("conviction") or {}
    analyst = pack.get("analyst")
    source = "analyst" if analyst or pack.get("book") == "analyst" else "rule"
    sym = pack["symbol"]
    rating = str(rec.get("rating") or (row or {}).get("rating") or pack.get("action") or "BUY").upper()
    call = CALL.get(rating, "Hold")
    tech = technical(scr, sym)
    earn = (ent.get("earnings") or {}).get("date") if isinstance(ent.get("earnings"), dict) else ent.get("earnings")
    e_days = _sessions_until(pack.get("as_of"), earn) if earn else None
    b = _base(source, pack.get("id") or f"{pack.get('as_of')}-{pack.get('book')}-{sym}", sym, pack.get("name"),
              pack.get("sector") or (scr or {}).get("sector"))
    hold = pl.get("max_hold") or pack.get("max_hold")
    med = base.get("median_hold_days")
    if source == "analyst":
        verb = {"buy": "Buy", "sell": "Sell", "watch": "Watch"}.get((analyst or {}).get("direction"), call)
        headline = f"{verb} {sym}: {(analyst or {}).get('name') or 'an analyst'}'s thesis"
    else:
        headline = _book_headline(pack, call, tech, e_days)
    book_lab = pack.get("book_label") or BOOK_LABEL.get(pack.get("book"), pack.get("book"))
    zone = ent.get("zone") or []
    status = (row or {}).get("status") or "new"
    held = status != "new" and call == "Buy"
    why_now = [x for x in (pack.get("what_happened"),
                           (f"Earnings are due {earn}, {e_days} trading days away, inside the hold." if e_days is not None
                            and hold and e_days <= int(hold) else None),
                           (f"In the news: {(pack.get('news') or [{}])[0].get('title')}." if (pack.get("news") or [{}])[0].get("title")
                            else None)) if x][:3]
    if call == "Sell" and source == "rule" and "exit" not in str(pack.get("what_happened") or "").lower():
        # a rebalance sale's stored write-up can still describe why the name was bought; say what the rule did instead
        why_now = [f"The {book_lab.lower()} rule called for a sale at the {pack.get('as_of')} close "
                   f"({str(pack.get('reason') or 'rule exit').replace('_', ' ')})."] + why_now[1:]
    if not why_now and source == "rule":
        why_now = [f"The {book_lab.lower()} rule fired on the {pack.get('as_of')} close."]
    no_stop = not _f(tg.get("stop") or pack.get("stop"))
    wrong_if = [x for x in (pl.get("wrong_if") or [])][:3]
    if not wrong_if and source == "rule" and call == "Buy" and no_stop:
        wrong_if = ["The rule's exit fires before the name beats SPY"
                    + (", or it drops out at the month-end re-rank." if pack.get("book") in ("xs_momentum", "dual_momentum")
                       else ".")]
    b.update({
        "as_of": pack.get("as_of"), "book": pack.get("book"), "book_label": book_lab,
        "status": status,
        "headline": headline,
        "call": {"call": call, "rating": rating, "conviction": conv.get("score"), "bucket": conv.get("bucket"),
                 "drank": rec.get("daisy_rank"), "one_liner": rec.get("one_liner"), "conflict": rec.get("conflict")},
        "play": {"instrument": ("stock, long" if call == "Buy" else "exit the long" if call == "Sell" else "stock, hold"),
                 "text": (f"Bought at the open after the {pack.get('as_of')} signal; held until the rule's exit." if held else
                          f"Buy the stock {ent.get('tested') or 'at the next open'}." if call == "Buy" else
                          f"Sell the stock {ent.get('tested') or 'at the next open'}: the rule's exit." if call == "Sell" else
                          "Hold the position; no new entry."),
                 "options": _options(call, hold or med)},
        "horizon": {"hold_days": hold, "median_hold_days": med, "review_date": tg.get("review_date"),
                    "bucket": _horizon_bucket(hold or med),
                    "text": (f"Up to {hold} trading days" if hold else "Until the rule's exit or the month-end re-rank")
                            + (f"; the replayed trades' median hold was {med:g} days" if med else "")
                            + (f"; review on {tg['review_date']}" if tg.get("review_date") else "") + "."},
        "levels": {"entry_ref": _f(ent.get("reference") or pack.get("price")), "entry_date": ent.get("date"),
                   "ref_day": pack.get("as_of"), "last_close": _f((scr or {}).get("close")), "last_day": (scr or {}).get("day"),
                   "entry_zone": [_f(x) for x in zone] if zone else None, "stop": _f(tg.get("stop") or pack.get("stop")),
                   "t1": _f(tg.get("t1")), "t2": _f(tg.get("t2")), "t1_basis": tg.get("t1_basis"), "t2_basis": tg.get("t2_basis"),
                   "rr": _f(risk.get("rr")), "rr_flag": risk.get("rr_flag"), "stop_pct": _f(risk.get("stop_pct")),
                   "pct_of_fund": _f(risk.get("pct_of_fund")), "risk_pct_of_fund": _f(risk.get("risk_pct_of_fund")),
                   "note": None if _f(tg.get("stop") or pack.get("stop")) else
                   "No stop: this book exits on its rule (or re-ranks at month-end), so reward-to-risk is not defined."},
        "why_now": why_now,
        "case": _case_rule(pack, tech, base, conv, risk, call) if source == "rule" else _case_analyst(pack, tech, risk),
        "technical": tech,
        "fundamental": fundamental(pack),
        "risks": [x for x in (pack.get("risks") or [])][:3],
        "wrong_if": wrong_if,
        "questions": [x for x in (pl.get("questions") or [])][:3],
        "grades": pack.get("grades"),
        "source_line": (f"Source: {(analyst or {}).get('name') or 'an analyst'}'s pitch, filed for the {pack.get('as_of')} close; "
                        f"{(analyst or {}).get('passed', 0)} of {(analyst or {}).get('of', 0)} DAISY checks passed."
                        if source == "analyst" else
                        f"Source: the {book_lab.lower()} rule (back-tested), signal on the {pack.get('as_of')} close, entry at the next open.")
                       + f" Prices as of the {(scr or {}).get('day') or pack.get('as_of')} close. Research, not advice.",
        "links": {"pitch": f"#/pitch/{pack.get('id')}", "deck": f"/api/stocks/deck/{pack.get('id')}",
                  "memo": f"/api/stocks/memo/{pack.get('id')}"},
        # rank first; at the same rank a tested rule pitch comes before an analyst's idea and a near-trigger name
        "sort": (rec.get("daisy_rank") or 3, SOURCE_ORDER[source], -(conv.get("score") or 0)),
    })
    return b


def _case_rule(pack: dict, tech: dict, base: dict, conv: dict, risk: dict, call: str) -> dict:
    bull, bear = [], []
    gates = pack.get("gates") or {}
    if gates:
        ok = sum(1 for v in gates.values() if v)
        bull.append(_pt(f"{ok} of {len(gates)} rule checks pass on the close.", ok))
    if base.get("n") and base.get("win_rate") is not None:
        bull.append(_pt(f"In the replay this rule won {base['win_rate']:.0%} of {base['n']} trades, worth "
                        f"{base.get('expectancy_R') or 0:+.2f}R each on average.", base["win_rate"]))
    t = tech.get("trend") or {}
    if t.get("dist_200") is not None and t["dist_200"] > 0:
        bull.append(_pt(f"It trades {t['dist_200']:+.1%} above its 200-day average.", t["dist_200"]))
    mp = (tech.get("momentum") or {}).get("pct")
    if mp is not None and mp >= 0.7:
        bull.append(_pt(f"Momentum is stronger than {mp:.0%} of eligible stocks.", mp))
    neg = sorted([x for x in conv.get("breakdown") or [] if (_f(x.get("points")) or 0) < 0], key=lambda x: x["points"])
    for x in neg[:2]:
        bear.append(_pt(f"Conviction loses {abs(x['points']):g} points: {x['input']}.", x["points"]))
    if risk.get("rr") is not None and risk.get("rr_flag"):
        bear.append(_pt(f"Reward-to-risk to the first target is only {risk['rr']:.1f}.", risk["rr"]))
    if base.get("n") and (base.get("expectancy_R") or 0) <= 0:
        bear.append(_pt(f"The replayed trades lost {base.get('expectancy_R') or 0:+.2f}R on average.", base.get("expectancy_R")))
    if (pack.get("context") or {}).get("crisis"):
        bear.append(_pt(f"Crisis mode is on (stress {(pack.get('context') or {}).get('stress') or 0:.2f}).",
                        (pack.get("context") or {}).get("stress")))
    if t.get("dist_200") is not None and t["dist_200"] < 0:
        bear.append(_pt(f"It sits {t['dist_200']:+.1%} below its 200-day average.", t["dist_200"]))
    if not bear and pack.get("risks"):
        bear.append(_pt(pack["risks"][0]))
    if call == "Sell":                                       # for an exit the "bull" case is the case for selling
        bull, bear = bull[:3], bear[:3]
    return {"bull": bull[:3], "bear": bear[:3]}


def _case_analyst(pack: dict, tech: dict, risk: dict) -> dict:
    a = pack.get("analyst") or {}
    checks = a.get("checks") or []
    bull = [_pt(f"{a.get('name') or 'The analyst'}: {(a.get('thesis') or '')[:220]}")]
    bull += [_pt(c.get("text") or c.get("check") or "", None) for c in checks if c.get("ok")][:2]
    bear = [_pt(c.get("text") or c.get("check") or "", None) for c in checks if not c.get("ok")][:2]
    if risk.get("rr") is not None and risk.get("rr_flag"):
        bear.append(_pt(f"Reward-to-risk to the first target is only {risk['rr']:.1f}.", risk["rr"]))
    if not bear:
        bear.append(_pt("No rule backs this idea: it is scored apart from the rule pitches."))
    return {"bull": bull[:3], "bear": bear[:3]}


def from_watch(w: dict, scr: dict | None = None, base: dict | None = None) -> dict | None:
    """A near-trigger idea (a setup one step from a rule) or a research idea (from the market scan)."""
    c = w.get("card") or {}
    src = c.get("source")
    st, tl = c.get("strategy") or {}, c.get("timeline") or {}
    sym = w.get("symbol") or c.get("symbol")
    if src in ("setup", "momentum_new") and st.get("steps") == 1:
        source = "near_trigger"
    elif src == "idea":
        source = "research"
    else:
        return None
    tech = technical(scr, sym)
    book = st.get("book")
    b = _base(source, f"{'near' if source == 'near_trigger' else 'idea'}-{sym}-{book or 'scan'}", sym, c.get("name"),
              c.get("sector") or (scr or {}).get("sector"))
    hold = (base or {}).get("median_hold_days")
    down = c.get("book_standing_down")
    if source == "near_trigger":
        short = {"xs_momentum": "12-1 momentum", "trend_pullback": "trend-pullback", "mean_reversion": "mean-reversion"}.get(book, str(st.get("label") or book).lower())
        lvl, kind = _f(st.get("level")), st.get("level_kind")
        last = _f(w.get("price") or c.get("price") or (scr or {}).get("close"))
        # the level comes from the scan that found the setup; a close already past it means that level is stale
        stale = lvl is not None and last is not None and ((kind == "above" and last > lvl) or (kind == "below" and last < lvl))
        side = "above" if kind == "above" else "below"
        hold_tail = ", on hold while the rule stands down" if down else ""
        headline = (f"{sym} could become a {short} buy at the month-end rebalance" if book == "xs_momentum" else
                    f"{sym} is one step from a {short} buy" + (f": a close {side} {_px(lvl)}" if lvl and not stale else "")
                    + hold_tail)
        stale_note = (f"The {_px(lvl)} level came from the scan before {tl.get('earliest') or 'the earliest trigger'}; "
                      f"the last close, {_px(last)}, is already {side} it, so the next scan sets a new level.") if stale else None
        call = {"call": "Watch", "rating": "WATCH", "drank": w.get("drank") or c.get("drank"), "conviction": None, "bucket": None,
                "one_liner": (f"Not a buy yet. {stale_note}" if stale else
                              f"Not a buy yet. It becomes one on {_scan_day(st.get('trigger'))}."),
                "stale_level": stale}
        play = {"instrument": "none yet", "text": f"If it triggers: buy the stock {st.get('entry') or 'at the next open'}."
                + (f" {st['stop_note'][0].upper() + st['stop_note'][1:]}." if st.get("stop_note") else ""),
                "options": {"text": "No options play until the rule triggers.", "label": OPTIONS_LABEL}}
        why_now = [x for x in (c.get("why"), f"Passing already: {'; '.join(st.get('passing') or [])}." if st.get("passing") else None,
                               f"Earliest trigger {tl.get('earliest')}; it leaves the list on {tl.get('leaves')} if nothing happens."
                               if tl.get("earliest") else None,
                               c.get("standing_down_note") and f"On hold: {c['standing_down_note']}.") if x][:3]
        bull = [_pt(f"Passing: {p}.") for p in (st.get("passing") or [])][:2]
        if (base or {}).get("n") and (base or {}).get("win_rate") is not None:
            bull.append(_pt(f"When this rule did trigger in the replay it won {base['win_rate']:.0%} of {base['n']} trades.", base["win_rate"]))
        tr, mp = (tech.get("trend") or {}).get("dist_200"), (tech.get("momentum") or {}).get("pct")
        if tr is not None and tr > 0:
            bull.append(_pt(f"It trades {tr:+.1%} above its 200-day average.", tr))
        if mp is not None and mp >= 0.7:
            bull.append(_pt(f"Momentum is stronger than {mp:.0%} of eligible stocks.", mp))
        bear = [_pt(f"Still missing: {_scan_day(m)}.") for m in (st.get("missing") or [])][:2] if not stale else [_pt(stale_note)]
        if tr is not None and tr < 0:
            bear.append(_pt(f"It sits {tr:+.1%} below its 200-day average.", tr))
        if down:
            bear.append(_pt((c.get("standing_down_note") or "The rule stands down in this regime").rstrip(".") + "."))
        src_line = (f"Source: the whole-market screen on the {(scr or {}).get('day') or c.get('price_day') or w.get('updated')} close; "
                    f"one step from the {str(st.get('label') or book).lower()} rule. The rule is back-tested; this pre-trigger read is not.")
    else:
        headline = f"Research idea: {sym}, " + ((c.get("why") or "").split(".")[0].lower() or "from the market scan")
        call = {"call": "Watch", "rating": "WATCH", "drank": w.get("drank") or c.get("drank"), "conviction": None, "bucket": None,
                "one_liner": "Not a rule call. A starting point for an analyst pitch."}
        play = {"instrument": "none: research only", "text": "An analyst can pitch it from its Explore page; DAISY will check the levels.",
                "options": {"text": "No options play: not a call.", "label": OPTIONS_LABEL}}
        why_now = [c.get("why")] if c.get("why") else []
        bull = [_pt(f"Up {_pc((tech.get('moves') or {}).get('21d'))} in a month.", (tech.get("moves") or {}).get("21d"))] \
            if (tech.get("moves") or {}).get("21d") is not None else []
        bear = [_pt(f"The rules cannot pitch it: {(scr or {}).get('why_not') or 'outside the rule universe'}.")]
        src_line = f"Source: the whole-market scan on the {(scr or {}).get('day') or w.get('updated')} close. Never back-tested."
    b.update({
        "as_of": (scr or {}).get("day") or c.get("price_day") or w.get("updated"), "book": book,
        "book_label": st.get("label"), "status": w.get("status"), "headline": headline, "call": call, "play": play,
        "horizon": {"hold_days": None, "median_hold_days": hold, "review_date": tl.get("review"),
                    "bucket": _horizon_bucket(hold) if hold else ("months" if book == "xs_momentum" else "unknown"),
                    "text": (tl.get("expected_hold") or "set when it triggers").rstrip(".") + "."},
        "levels": {"entry_ref": None, "last_close": _f(w.get("price") or c.get("price") or (scr or {}).get("close")),
                   "last_day": c.get("price_day") or (scr or {}).get("day"), "trigger_level": _f(st.get("level")),
                   "trigger_stale": bool(source == "near_trigger" and call.get("stale_level")), "level_kind": st.get("level_kind"),
                   "entry_zone": None, "stop": None, "t1": None, "t2": None, "rr": None, "pct_of_fund": None,
                   "note": "Levels are set by the rule on the close that triggers it." if source == "near_trigger" else
                           "No levels: not a rule call."},
        "why_now": why_now, "case": {"bull": bull[:3], "bear": bear[:3]}, "technical": tech,
        "fundamental": fundamental(None), "risks": [], "wrong_if": [], "questions": [],
        "grades": c.get("grades"), "source_line": src_line + " Research, not advice.",
        "links": {"pitch": None, "deck": None, "memo": None, "explore": f"#/explore/{sym}"},
        "standing_down": bool(down),
        "sort": (w.get("drank") or c.get("drank") or 4, SOURCE_ORDER[source], 0),
    })
    return b


def station(briefs: list[dict]) -> dict:
    """The station: briefs sorted by rank then conviction, with the filter values each control offers."""
    out = sorted(briefs, key=lambda b: (tuple(b.get("sort") or (9, 9, 0)), b["symbol"]))
    facet = lambda k: sorted({str(v) for v in (k(b) for b in out) if v})   # noqa: E731
    return {"briefs": out, "n": len(out),
            "filters": {"source": [k for k in SOURCES if any(b["source"] == k for b in out)],
                        "direction": facet(lambda b: b["call"]["call"]),
                        "horizon": facet(lambda b: b["horizon"]["bucket"]),
                        "sector": facet(lambda b: b.get("sector"))},
            "counts": {k: sum(1 for b in out if b["source"] == k) for k in SOURCES},
            "sources": SOURCES, "disclaimer": "Research, not advice."}
