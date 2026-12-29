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


def best_headline(news: list | None) -> str | None:
    """The stored headline most worth quoting: one that names the company (relevance 0.6 or more), the strongest
    tone first. A list article that merely tags the ticker is not a reason for the trade, so it is left out."""
    arts = [a for a in news or [] if a.get("title") and a.get("kind") != "filing" and (_f(a.get("rel")) or 0) >= 0.6]
    if not arts:
        return None
    return max(arts, key=lambda a: (abs(_f(a.get("sent")) or 0), _f(a.get("rel")) or 0, str(a.get("at") or "")))["title"]


def profile_age(prof_day, as_of) -> int | None:
    """Calendar days between a cached profile and the brief's date, or None when either date is missing."""
    try:
        return (date.fromisoformat(str(as_of)[:10]) - date.fromisoformat(str(prof_day)[:10])).days
    except (TypeError, ValueError):
        return None


STALE_PROFILE_DAYS = 14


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
        trend = {"word": word, "text": f"{word}: " + ", ".join(bits) + ".", "dist_200": round(c / s200 - 1, 4),
                 "plain": ("The 200-day average is the stock's average price over about the last ten months, and the 50-day "
                           "over about the last ten weeks. " + (
                               f"{symbol} trades above both, so the long and the short trend both point up." if up else
                               f"{symbol} trades below both, so the long and the short trend both point down." if down else
                               f"{symbol} is above one and below the other, so the long and short trends disagree: "
                               f"the trend is turning or choppy."))}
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
    mplain = []
    if m12 is not None:
        mplain.append(f"Over the past year, leaving out the latest month, {symbol} moved {_pc(m12)}.")
    if mp is not None:
        mplain.append(f"Allowing for how much each stock usually swings, that beats {mp:.0%} of the stocks we screen. "
                      "Past-year winners have tended to keep beating the market for a few more months (the momentum effect).")
    if mh is not None and mhp is not None:
        mplain.append(f"MACD compares a fast and a slow average of the price; its histogram {'rising' if mh > mhp else 'falling'} "
                      f"means the short-term push is {'strengthening' if mh > mhp else 'fading'}.")
    momentum = {"text": ("Momentum: " + ", ".join(mom_bits) + ".") if mom_bits else f"Momentum: {NA}.",
                "mom_12_1": m12, "pct": mp, "macd_rising": None if mh is None or mhp is None else mh > mhp,
                "plain": " ".join(mplain) or None}
    r14, r2 = _f(r.get("rsi14")), _f(r.get("rsi2"))
    if r14 is not None:
        zone = "overbought (above 70)" if r14 > 70 else "oversold (below 30)" if r14 < 30 else "neutral"
        words = ("bought hard recently, which can mean it is stretched" if r14 > 70 else
                 "sold hard recently, which can mean it is stretched to the downside" if r14 < 30 else "neither stretched up nor down")
        r2w = ("" if r2 is None else
               f" RSI(2) is the same idea over two days, which the short-term rules use: {r2:.0f} is "
               + ("a sharp two-day drop." if r2 < 10 else "a sharp two-day rise." if r2 > 90 else "unremarkable."))
        rsi = {"text": f"RSI(14) {r14:.0f}, {zone}" + (f"; RSI(2) {r2:.0f}." if r2 is not None else "."), "rsi14": round(r14, 1), "rsi2": None if r2 is None else round(r2, 1),
               "plain": f"RSI scores recent gains against losses from 0 to 100: under 30 is oversold, over 70 overbought. "
                        f"At {r14:.0f}, {symbol} is {words}.{r2w}"}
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
    near_dn, near_up = (support[0]["dist"] if support else None), (resistance[0]["dist"] if resistance else None)
    levels_plain = ("Support is a price below where buyers have stepped in before, such as a moving average or the year's low; "
                    "resistance is a price above where sellers have. "
                    + (f"The nearest support is {_pc(near_dn)} away and the nearest resistance {_pc(near_up)} away, "
                       "which frames the room on each side." if near_dn is not None and near_up is not None else
                       f"The nearest support is {_pc(near_dn)} away, and it is at a 52-week high, so there is no old ceiling above."
                       if near_dn is not None else
                       f"There is no support below on these measures; the nearest resistance is {_pc(near_up)} away."
                       if near_up is not None else ""))
    adv = _f(r.get("adv20_usd"))
    volume = {"text": (f"Volume: {_usd_m(adv)} a day (20-day average). Volume trend: {NA}." if adv else f"Volume: {NA}."),
              "adv20_usd": adv,
              "plain": None if not adv else (
                  f"About {_usd_m(adv)} of the stock changes hands each day. " +
                  ("That is deep: a fund-sized order is a sliver of one day's trading." if adv >= 1e8 else
                   "That is active enough to trade without moving the price much." if adv >= 1e7 else
                   "That is thin: a sizeable order can move the price."))}
    atr = _f(r.get("atr14"))
    return {**out, "available": True, "close": c, "trend": trend, "momentum": momentum, "rsi": rsi,
            "support": support, "resistance": resistance, "levels_text": sr, "levels_plain": levels_plain, "volume": volume,
            "atr14": atr, "atr_pct": round(atr / c, 4) if atr and c else None,
            "moves": {"1d": _f(r.get("chg_1d")), "5d": _f(r.get("chg_5d")), "21d": _f(r.get("chg_21d"))}}


def merge_company(full: dict | None, comp: dict | None) -> dict | None:
    """The Explore profile, with gaps filled from the second source (scripts/company_data.py). The profile wins
    wherever it has a value."""
    if not comp:
        return full
    out = dict(full or {})
    fu = dict(out.get("fundamentals") or {})
    for k in ("name", "sector", "industry", "description", "market_cap", "employees", "city", "state", "country"):
        if not fu.get(k) and comp.get(k):
            fu[k] = comp[k]
    m = comp.get("metrics") or {}
    for k in ("pe", "forward_pe"):
        if _f(fu.get(k)) is None and _f(m.get(k)) is not None:
            fu[k] = m[k]
    if _f(fu.get("profit_margin")) is None and _f(m.get("net_margin_pct")) is not None:
        fu["profit_margin"] = m["net_margin_pct"] / 100
    ex = fu.get("extra") or {}
    fu["eps_growth_pct"] = next((v for v in (fu.get("eps_growth_pct"), ex.get("eps_growth_ttm_yoy_pct"), m.get("eps_growth_pct"))
                                 if _f(v) is not None), None)
    fu["revenue_growth_pct"] = fu.get("revenue_growth_pct") if _f(fu.get("revenue_growth_pct")) is not None else m.get("revenue_growth_pct")
    if not any(_f(x.get("forward_pe")) or _f(x.get("pe")) for x in (out.get("peers") or []) if isinstance(x, dict)):
        out["peers"] = comp.get("peers") or []
    out["fundamentals"] = fu
    out["company_source"] = f"{' and '.join(comp.get('sources') or ['a second source'])} ({comp.get('at') or 'date not in data'})"
    out.setdefault("day", comp.get("at"))
    return out


def _from_profile(prof: dict) -> dict:
    """The Explore profile's cached numbers, in the shape the pitch pack uses."""
    fu = prof.get("fundamentals") or {}
    pm = _f(fu.get("profit_margin"))
    return {"overview": {"pe_ntm": fu.get("forward_pe"), "pe_ltm": fu.get("pe"), "market_cap": fu.get("market_cap"),
                         "sector": fu.get("sector"), "industry": fu.get("industry"), "description": fu.get("description"),
                         "metrics": {**({"Net margin": pm} if pm is not None else {}),
                                     **({"EPS growth (TTM, YoY)": _f(fu.get("eps_growth_pct"))} if _f(fu.get("eps_growth_pct")) is not None else {}),
                                     **({"Revenue growth (TTM, YoY)": _f(fu.get("revenue_growth_pct"))} if _f(fu.get("revenue_growth_pct")) is not None else {})},
                         "source": f"the cached Explore profile ({prof.get('day') or 'date not in data'})"
                                   + (f"; {prof['company_source']}" if prof.get("company_source") else ""),
                         "as_of": prof.get("day")},
            "peers": prof.get("peers") or [], "extra": {k: fu.get(k) for k in ("beta", "dividend_yield", "week52_high", "week52_low")}}


def fundamental(pack: dict | None, prof: dict | None = None) -> dict:
    """Valuation against peers, growth and margins, from the pitch pack, or else from the name's cached Explore
    profile (labelled as such)."""
    p = pack or {}
    if prof and prof.get("fundamentals"):              # fill the pack's gaps from the profile; the pack wins
        pp, ov0 = _from_profile(prof), dict(p.get("overview") or {})
        has_pack = any(ov0.get(k) is not None for k in ("pe_ntm", "pe_ltm")) or bool(ov0.get("metrics"))
        ov = {**pp["overview"], **{k: v for k, v in ov0.items() if v not in (None, {}, [], "")}}
        ov["metrics"] = {**pp["overview"]["metrics"], **(ov0.get("metrics") or {})}
        ov["source"] = (f"{ov0.get('source')}; gaps from {pp['overview']['source']}" if has_pack and ov0.get("source")
                        else pp["overview"]["source"])
        p = {**p, "overview": ov, "peers": p.get("peers") or pp["peers"], "extra": {**pp["extra"], **(p.get("extra") or {})}}
    ov, inv = p.get("overview") or {}, ((p.get("plan") or {}).get("investment") or {})
    met = ov.get("metrics") or {}
    lines, missing = [], []
    fpe, pe = _f(ov.get("pe_ntm")), _f(ov.get("pe_ltm"))
    def peer_med(key):
        v = sorted(_f(x.get(key)) for x in (p.get("peers") or []) if isinstance(x, dict) and (_f(x.get(key)) or 0) > 0)
        return (v[len(v) // 2], len(v)) if v else (None, 0)
    names = ", ".join(x["symbol"] for x in (p.get("peers") or []) if isinstance(x, dict) and x.get("symbol"))[:80]
    done = False
    for own, key, word in ((fpe, "forward_pe", "Forward"), (pe, "pe", "Trailing")):
        med, n = peer_med(key)
        if own is not None and own > 0 and med:
            lines.append(_pt(f"{word} P/E {own:.1f} against a peer median of {med:.1f} ({n} peers: {names}): "
                             f"{'cheaper' if own < med else 'dearer'} than its peers.", own))
            done = True
            break
    if not done:
        if fpe is not None:
            lines.append(_pt(f"Forward P/E {fpe:.1f}; peer comparison {NA}.", fpe))
        elif pe is not None:
            lines.append(_pt(f"Trailing P/E {pe:.1f}; peer comparison {NA}.", pe))
        else:
            missing.append("valuation multiples")
    g, rg = _f(met.get("EPS growth (TTM, YoY)")), _f(met.get("Revenue growth (TTM, YoY)"))
    if g is not None or rg is not None:
        lines.append(_pt("Growth over the last twelve months against the year before: "
                         + ", ".join(x for x in (f"revenue {rg:+.1f}%" if rg is not None else None,
                                                 f"earnings per share {g:+.1f}%" if g is not None else None) if x) + ".",
                         g if g is not None else rg, "%"))
    else:
        missing.append("growth")
    marg = [(k, _f(met.get(k))) for k in ("Gross margin", "Operating margin", "Net margin") if _f(met.get(k)) is not None]
    if marg:
        lines.append(_pt("Margins: " + ", ".join(f"{k.lower()} {v:.1%}" if abs(v) <= 1.5 else f"{k.lower()} {v:.1f}%"
                                                 for k, v in marg) + ".", marg[0][1]))
    else:
        missing.append("margins")
    up = _f(inv.get("upside"))
    if inv.get("available") and up is not None and inv.get("reliable", True):
        lines.append(_pt(f"Fair value {_px(inv.get('fair_value'))}, {_pc(up)} from the price "
                         f"({inv.get('methods') or 0} valuation methods).", up))
    if _f(inv.get("street_upside")) is not None:
        lines.append(_pt(f"Street target {_px(inv.get('street_target'))}, {_pc(inv['street_upside'])} away.", inv["street_upside"]))
    ex = p.get("extra") or {}
    if _f(ex.get("beta")) is not None:
        b_ = _f(ex["beta"])
        lines.append(_pt(f"Beta {b_:.2f}: it has tended to move {'more' if b_ > 1 else 'less'} than the market "
                         f"(1.0 moves with it).", b_))
    if _f(ex.get("dividend_yield")):
        dy = _f(ex["dividend_yield"])
        lines.append(_pt(f"Dividend yield {dy:.2%}." if dy < 1 else f"Dividend yield {dy:.2f}%.", dy))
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



# --------------------------------------------------------------------------- options alternative (untested)
OPT_MAX_SPREAD = 0.10        # bid-ask spread at most 10% of the mid
OPT_SINGLE_RR = 2.0          # a single option needs a 2:1 payoff at the favourable case of the tested range
OPT_SPREAD_RR = 1.5          # a spread needs 1.5:1 (max gain over debit)
OPT_MAX_AGE_DAYS = 3         # a chain older than this is not used
OPT_RULES = ("Options sit beside the stock call, never instead of it. Buys get calls, sells get puts. Expiry: the first "
             "one at least the hold plus a week away. Strike: the one nearest the price. A single option is shown only "
             "if it would return 2x its cost at the favourable case of the tested range; otherwise a spread to that case "
             "if it returns 1.5x; otherwise none. Quotes must be live and the bid-ask spread under 10%.")


def _mid(c: dict) -> float | None:
    b, a = _f(c.get("bid")), _f(c.get("ask"))
    if not b or not a or b <= 0 or a < b:
        return None
    m = (a + b) / 2
    return m if (a - b) / m <= OPT_MAX_SPREAD else None


def options_play(call: str, scen: dict | None, chain: dict | None, today: str | None = None) -> dict:
    """A specific options alternative beside the stock call, or why there is none. Untested: there is no options
    history to back-test against (docs/27 R7). Payoffs are at expiry, at the tested range's prices."""
    from datetime import date
    base = {"label": OPTIONS_LABEL, "rules": OPT_RULES, "available": False}
    if call not in ("Buy", "Sell"):
        return {**base, "text": "Stock only: options are offered only beside a buy or a sell."}
    if not scen or not scen.get("available"):
        return {**base, "text": "Stock only: no tested range to size an option against."}
    if not chain or not chain.get("contracts"):
        return {**base, "text": f"Stock only: the option chain is {NA}."}
    t = date.fromisoformat(str(today or scen.get("start_day"))[:10])
    try:
        age = (t - date.fromisoformat(str(chain.get("day"))[:10])).days
    except ValueError:
        age = 99
    if age > OPT_MAX_AGE_DAYS:
        return {**base, "text": f"Stock only: the option chain is {age} days old, too stale to quote."}
    if age < 0:                                   # the chain is newer than the brief: price expiries from the chain's day
        t = date.fromisoformat(str(chain.get("day"))[:10])
    kind = "call" if call == "Buy" else "put"
    sgn = 1 if kind == "call" else -1
    last, h = float(scen["start"]), int(scen.get("horizon") or 21)
    fav = float(scen["bull"]["price"] if kind == "call" else scen["bear"]["price"])
    min_days = int(round(h * 7 / 5)) + 7
    rows = [c for c in chain["contracts"] if c.get("type") == kind and _f(c.get("strike"))]
    exps = sorted({c["expiry"] for c in rows if (date.fromisoformat(c["expiry"]) - t).days >= min_days})
    if not exps:
        return {**base, "text": f"Stock only: no {kind} expiry at least {min_days} days out in the chain."}
    exp = exps[0]
    leg = sorted([c for c in rows if c["expiry"] == exp], key=lambda c: c["strike"])
    k1 = min(leg, key=lambda c: abs(c["strike"] - last))
    m1 = _mid(k1)
    if m1 is None:
        return {**base, "text": f"Stock only: the at-the-money {kind} is not quoted tightly enough (spread over 10%)."}
    cases = {k: float(scen[k]["price"]) for k in ("bear", "base", "bull")}
    pay1 = lambda p, K: max(0.0, sgn * (p - K))  # noqa: E731
    exp_words = date.fromisoformat(exp).strftime("%b %-d %Y")
    out = {**base, "kind": kind, "expiry": exp, "days": (date.fromisoformat(exp) - t).days, "chain_day": chain.get("day"),
           "source": chain.get("source")}
    gain1 = pay1(fav, k1["strike"]) - m1
    if gain1 >= OPT_SINGLE_RR * m1:
        be = k1["strike"] + sgn * m1
        out.update({"available": True, "structure": f"long {kind}", "legs": [{"side": "buy", **{k: k1.get(k) for k in
                    ("occ", "strike", "iv", "delta")}, "mid": round(m1, 2)}], "cost": round(m1, 2),
                    "breakeven": round(be, 2), "max_loss": round(m1 * 100, 0),
                    "at_cases": {k: round(pay1(p, k1["strike"]) - m1, 2) for k, p in cases.items()}})
        out["text"] = (f"Options alternative: buy the {exp_words} ${k1['strike']:g} {kind} at about ${m1:.2f} a share "
                       f"(${m1 * 100:,.0f} a contract). Breakeven ${be:,.2f}. At the {'bull' if sgn > 0 else 'bear'} case "
                       f"(${fav:,.2f}) it would be worth about ${pay1(fav, k1['strike']):.2f}; the most it can lose is what it costs.")
        return out
    far = [c for c in leg if sgn * (c["strike"] - k1["strike"]) > 0]
    if far:
        k2 = min(far, key=lambda c: abs(c["strike"] - fav))
        m2 = _mid(k2)
        if m2 is not None and m1 - m2 > 0:
            debit, width = m1 - m2, abs(k2["strike"] - k1["strike"])
            if width - debit >= OPT_SPREAD_RR * debit:
                be = k1["strike"] + sgn * debit
                spread = lambda p: pay1(p, k1["strike"]) - pay1(p, k2["strike"]) - debit  # noqa: E731
                out.update({"available": True, "structure": f"{kind} spread",
                            "legs": [{"side": "buy", **{k: k1.get(k) for k in ("occ", "strike", "iv", "delta")}, "mid": round(m1, 2)},
                                     {"side": "sell", **{k: k2.get(k) for k in ("occ", "strike", "iv", "delta")}, "mid": round(m2, 2)}],
                            "cost": round(debit, 2), "breakeven": round(be, 2), "max_loss": round(debit * 100, 0),
                            "max_gain": round((width - debit) * 100, 0),
                            "at_cases": {k: round(spread(p), 2) for k, p in cases.items()}})
                out["text"] = (f"Options alternative: the {exp_words} ${k1['strike']:g}/${k2['strike']:g} {kind} spread for "
                               f"about ${debit:.2f} a share (${debit * 100:,.0f} a contract). Breakeven ${be:,.2f}; it makes at "
                               f"most ${(width - debit) * 100:,.0f} a contract if the price reaches ${k2['strike']:g}, and "
                               f"can lose at most what it costs.")
                return out
    return {**out, "available": False,
            "text": f"Stock only: the {exp_words} options are too expensive for the move the tested range expects."}


# --------------------------------------------------------------------------- plain-English layer (for the strategy team)
BOOK_IDEA = {
    "trend_pullback": "Stocks in a steady uptrend often dip for a few days and then carry on. Buying as the dip ends, not "
                      "during it, aims to rejoin the trend at a better price, with a stop close enough to keep a wrong call small.",
    "mean_reversion": "Healthy stocks that are sold hard for a day or two often bounce within a week, because short bursts of "
                      "selling overshoot. The rule only buys names still above their long-term average, so it bets on a bounce, "
                      "not a rescue.",
    "xs_momentum": "Stocks that rose most over the past year have tended to keep beating the market for several months; it is "
                   "one of the most studied patterns in markets. The latest month is skipped because very recent moves tend to "
                   "reverse, and returns are divided by volatility so steady climbers rank above lucky jumps.",
    "dual_momentum": "Owning what is strongest while the market itself is rising, and stepping into defensive assets when it is "
                     "not, aims to catch long trends and sidestep long bear markets.",
    "crisis_alpha": "In a crisis, falling markets tend to keep falling for a while and money crowds into safe assets. This book "
                    "holds the safe assets that are still rising and leans against the index while it trends down, to cushion "
                    "the fund.",
}
CAVEAT = ("A back-test is history, not a promise. In the Dec 2026 alpha study (docs/26) no rule beat SPY after costs at our "
          "strict significance bar, so read this as a disciplined, tested idea rather than a proven edge.")


def _cap_words(mc) -> str | None:
    v = _f(mc)
    if v is None:
        return None
    word = ("a mega-cap" if v >= 2e11 else "a large-cap" if v >= 1e10 else "a mid-cap" if v >= 2e9 else
            "a small-cap" if v >= 3e8 else "a micro-cap")
    return f"{word} company, worth about {_usd_m(v)} on the market"


def _sentences(text: str | None, n: int = 2, cap: int = 420) -> str | None:
    t = " ".join(str(text or "").split())
    if not t:
        return None
    out, rest = [], t
    while rest and len(out) < n:
        i = rest.find(". ")
        out.append(rest if i < 0 else rest[:i + 1])
        rest = "" if i < 0 else rest[i + 2:]
    s = " ".join(out)
    return s if len(s) <= cap else s[:cap].rsplit(" ", 1)[0] + "…"


def company(symbol: str, name: str | None, sector: str | None, pack: dict | None = None, prof: dict | None = None) -> dict:
    """Who the company is, from the pitch pack's overview or the name's cached profile. Never fetched here."""
    ov, pf = (pack or {}).get("overview") or {}, prof or {}
    about = _sentences(ov.get("description") or pf.get("description"))
    industry = ov.get("industry") or pf.get("industry")
    sector = sector or pf.get("sector")
    mc = _f(ov.get("market_cap") or pf.get("market_cap"))
    size = _cap_words(mc)
    missing = [k for k, v in (("business description", about), ("industry", industry), ("sector", sector),
                              ("market value", mc)) if not v]
    nm = (name if name and name != symbol else None) or pf.get("name") or symbol
    where = f" in {industry.lower() if industry.isupper() else industry}" if industry else f" in the {sector} sector" if sector else ""
    if size:
        word, worth = size.split(" company, ", 1)
        line = f"{nm} ({symbol}) is {word} company{where}, {worth}."
    else:
        line = f"{nm} ({symbol})" + (f" works{where}." if where else ".")
    where_hq = ", ".join(x for x in (pf.get("city"), pf.get("state") or (pf.get("country") if pf.get("country") not in ("US", "USA") else None)) if x)
    emp = _f(pf.get("employees"))
    facts = " ".join(x for x in ((f"Based in {where_hq}." if where_hq else None),
                                 (f"About {emp:,.0f} employees." if emp else None)) if x) or None
    return {"name": nm, "sector": sector, "industry": industry, "market_cap": mc, "facts": facts,
            "size": size, "about": about, "missing": missing, "available": bool(about or industry or size),
            "line": line,
            "why": None if (about or industry or size) else
            f"{NA}: no company profile is cached for {symbol} yet (opening it in Explore fetches one)"}


def stock_fit(sym: str, book: str | None, call: str, tech: dict, prof: dict | None = None, peers: list | None = None,
              earn_days: int | None = None, source: str = "rule") -> list[str]:
    """Why the signal should (or might not) play out for THIS stock: its own numbers against what the rule
    relies on, then whether the business and the valuation back the price, then what is specific to it now."""
    t, fu = tech or {}, prof or {}
    d200 = (t.get("trend") or {}).get("dist_200")
    mo = t.get("momentum") or {}
    m12, mp, macd = mo.get("mom_12_1"), mo.get("pct"), mo.get("macd_rising")
    r14, r2 = (t.get("rsi") or {}).get("rsi14"), (t.get("rsi") or {}).get("rsi2")
    atrp = t.get("atr_pct")
    out = []
    if call == "Sell":
        if d200 is not None:
            out.append(f"{sym} sits {_pc(d200)} from its 200-day average" + (", so the trend the rule bought is fading."
                                                                              if d200 < 0.05 else ", so the trend is intact: "
                                                                              "this is the rule's schedule, not a broken stock."))
        return out
    # 1. the stock against the rule's own idea
    if book == "xs_momentum" and m12 is not None:
        s1 = f"{sym} is up {_pc(m12)} over the past year (skipping the last month)"
        s1 += f", ahead of {mp:.0%} of the stocks we screen" if mp is not None else ""
        if d200 is not None and d200 < 0:
            s1 += (f", but it has slipped {abs(d200):.1%} below its 200-day average since, so the leadership that put it on the "
                   f"list is being tested.")
        elif d200 is not None:
            s1 += f", and it still trades {_pc(d200)} above its 200-day average, so the leadership is intact."
        else:
            s1 += "."
        out.append(s1)
    elif book == "trend_pullback" and d200 is not None:
        out.append(f"{sym} trades {_pc(d200)} from its 200-day average"
                   + (f" with RSI(14) at {r14:.0f}" if r14 is not None else "")
                   + (": the uptrend this rule needs is in place." if d200 > 0 else ": below it, the uptrend this rule needs is "
                                                                                      "not in place."))
    elif book == "mean_reversion" and r2 is not None:
        out.append(f"{sym}'s two-day RSI is {r2:.0f}" + (" (sold hard)" if r2 < 10 else "")
                   + (f" while it stays {_pc(d200)} above its 200-day average: a sharp dip in a stock that is still healthy, "
                      f"which is what this rule buys." if d200 is not None and d200 > 0 else
                      ", but it is below its 200-day average, so this is not the healthy-stock dip the rule wants."))
    elif book == "crisis_alpha" and d200 is not None:
        out.append(f"{sym} is {_pc(d200)} from its 200-day average in crisis mode.")
    if macd is not None and book in ("xs_momentum", "trend_pullback"):
        out.append(f"Short-term push: the MACD histogram is {'rising, so the recent move is regaining strength' if macd else 'falling, so the recent move is losing strength'}.")
    # 2. does the business back the price?
    g, rg = _f(fu.get("eps_growth_pct")), _f(fu.get("revenue_growth_pct"))
    if g is None:
        g = _f((fu.get("extra") or {}).get("eps_growth_ttm_yoy_pct"))
    if g is not None or rg is not None:
        parts = ", ".join(x for x in ((f"revenue {rg:+.1f}%" if rg is not None else None),
                                      (f"earnings per share {g:+.1f}%" if g is not None else None)) if x)
        good = (g if g is not None else rg) > 0
        out.append(f"The business: over the last twelve months {parts}. " +
                   ("Results are growing, so the price move has earnings behind it." if good else
                    "Results are shrinking, so the price is running ahead of the business; that makes the move more fragile."))
    pe, fpe = _f(fu.get("pe")), _f(fu.get("forward_pe"))
    for own, key, word in ((fpe, "forward_pe", "forward"), (pe, "pe", "trailing")):
        vals = sorted(_f(x.get(key)) for x in (peers or []) if isinstance(x, dict) and (_f(x.get(key)) or 0) > 0)
        if own and own > 0 and vals:
            med = vals[len(vals) // 2]
            out.append(f"Valuation: {own:.1f}x {word} earnings against a peer median of {med:.1f}x. "
                       + ("It is cheaper than its peers, which leaves room if the story holds." if own < med * 0.9 else
                          "It is priced above its peers, so it needs the good news to keep coming." if own > med * 1.1 else
                          "It is priced in line with its peers."))
            break
    # 3. what is specific to it right now
    if atrp is not None:
        out.append(f"It moves about {atrp:.1%} on a typical day"
                   + (", which is a lot: size it smaller and expect noise." if atrp > 0.04 else
                      ", which is calm for a stock." if atrp < 0.015 else "."))
    b_ = _f(fu.get("beta"))
    if b_ is not None:
        out.append(f"Beta {b_:.2f}: in a sell-off it has tended to fall {'more' if b_ > 1.1 else 'less' if b_ < 0.9 else 'about as much'} "
                   f"than the market.")
    if earn_days is not None and earn_days <= 25:
        out.append(f"Earnings are due in {earn_days} trading days, a known jump risk inside the hold.")
    return out


def rationale(source: str, book: str | None, base: dict | None, story: dict | None, down: bool = False,
              down_note: str | None = None, analyst: dict | None = None, fit: list | None = None) -> dict:
    """Why this kind of signal should play out: the rule's idea, its steps, when it works, and its back-tested record."""
    if source == "analyst":
        a = analyst or {}
        return {"idea": f"Not a rule: the case is {a.get('name') or 'the analyst'}'s own. DAISY checks it "
                        f"({a.get('passed', 0)} of {a.get('of', 0)} checks passed) and scores it apart from the rules.",
                "steps": [], "works": None, "struggles": None, "record": None, "today": None, "caveat": None,
                "fit": fit or []}
    if source == "research":
        return {"idea": "No rule backs it. It came from the market scan as something worth a closer look, and has never been "
                        "back-tested.", "steps": [], "works": None, "struggles": None, "record": None, "today": None,
                "caveat": None, "fit": fit or []}
    st, b = story or {}, base or {}
    if b.get("n"):
        per = b.get("period") or [None, None]
        rec = (f"In the replay ({per[0]} to {per[1]}) this rule made {b['n']} trades and won {b['win_rate']:.0%} of them. "
               if b.get("win_rate") is not None else f"In the replay this rule made {b['n']} trades. ")
        if b.get("avg_win_R") is not None and b.get("avg_loss_R") is not None:
            rec += (f"The average win was {b['avg_win_R']:.2f}R and the average loss {b['avg_loss_R']:.2f}R, where R is the "
                    f"amount risked to the stop")
            rec += (f", so it made {b['expectancy_R']:+.2f}R per trade on average. " if b.get("expectancy_R") is not None else ". ")
        if b.get("median_hold_days") is not None:
            rec += ("The median trade lasted under a day. " if b["median_hold_days"] < 1 else
                    f"The median trade lasted {b['median_hold_days']:g} days. ")
        rec += ("Small sample. " if b.get("small_sample") else "") + "In-sample: these years were not held out."
    elif book in ("xs_momentum", "dual_momentum", "crisis_alpha"):
        rec = ("This book rebalances on a schedule without per-trade stops, so it has no per-trade record. Its whole-book "
               "back-test is on the Strategy page.")
    else:
        rec = f"Back-tested record: {NA}."
    today = (down_note.rstrip(".") + "." if down_note else "The rule stands down in today's regime.") if down else None
    return {"idea": BOOK_IDEA.get(book or "", f"The {BOOK_LABEL.get(book, book)} rule."), "steps": st.get("steps") or [],
            "works": st.get("works"), "struggles": st.get("struggles"), "record": rec, "today": today, "caveat": CAVEAT,
            "fit": fit or []}


def _plain_rule(sym: str, book: str | None, call: str, tech: dict) -> str:
    mp = (tech.get("momentum") or {}).get("pct")
    if call == "Sell":
        return (f"The {BOOK_LABEL.get(book, book).lower()} rule's exit fired on {sym}, so the rule sells. That ends the trade "
                f"on the rule's own terms; it is not a new view on the company.")
    return {
        "trend_pullback": f"{sym} has been in an uptrend, dipped for a few days, and has just turned back up. That is the "
                          f"moment this rule buys.",
        "mean_reversion": f"{sym} is still in a long-term uptrend but was sold hard in the last day or two. The rule buys "
                          f"for a quick bounce and sells within about a week.",
        "xs_momentum": f"{sym} is one of the market's strongest stocks over the past year"
                       + (f" (stronger than {mp:.0%} of them)" if mp is not None else "")
                       + ". The momentum rule owns the strongest names and re-checks the list at each month-end.",
        "dual_momentum": f"The market is in an uptrend and {sym} is among the strongest sectors or markets, so the rule "
                         f"holds it until the month-end check.",
        "crisis_alpha": f"Early-warning flags have switched crisis mode on. This book exists to cushion the fund in that "
                        f"state, and {sym} is part of how it does that.",
    }.get(book or "", f"The {BOOK_LABEL.get(book, book)} rule fired on {sym}.")


def _plain_watch(sym: str, book: str | None, stale: bool, down: bool) -> str:
    s = {
        "trend_pullback": f"{sym} is in an uptrend and has pulled back. "
                          + ("When a new pullback ends (a close above the previous day's high), the rule would buy."
                             if stale else "If it closes above the scan day's high, the rule would buy."),
        "mean_reversion": f"{sym} is in a long-term uptrend and close to oversold. One more sharp drop could make it a buy "
                          f"for a quick bounce.",
        "xs_momentum": f"{sym} ranks among the strongest stocks right now. If it is still there at the month-end re-rank, "
                       f"the momentum rule would buy it.",
    }.get(book or "", f"{sym} is one step from the {BOOK_LABEL.get(book, book)} rule.")
    return s + (" The rule is standing down in today's regime, so it cannot buy yet." if down else "")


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
        from .thesis import is_index_leg
        if is_index_leg(pack.get("facts"), pack.get("price")):
            return f"{call} {sym}: the crisis book's index leg while crisis mode is on"
        return f"{call} {sym} as part of the crisis sleeve while crisis mode is on"
    return f"{call} {sym}{tail}"


def from_pack(pack: dict, row: dict | None = None, scr: dict | None = None, today: str | None = None,
              ctx: dict | None = None) -> dict:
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
                           (f"In the news: {best_headline(pack.get('news'))}." if best_headline(pack.get("news")) else None)) if x][:3]
    if call == "Sell" and source == "rule" and "exit" not in str(pack.get("what_happened") or "").lower():
        # a rebalance sale's stored write-up can still describe why the name was bought; say what the rule did instead
        why_now = [f"The {book_lab.lower()} rule called for a sale at the {pack.get('as_of')} close "
                   f"({str(pack.get('reason') or 'rule exit').replace('_', ' ')})."] + why_now[1:]
    if not why_now and source == "rule":
        why_now = [f"The {book_lab.lower()} rule fired on the {pack.get('as_of')} close."]
    index_leg = None
    if source == "rule" and pack.get("book") == "crisis_alpha" and call != "Sell":
        from .thesis import crisis_index_leg
        index_leg = crisis_index_leg(sym, pack.get("facts"), pack.get("price"))
        if index_leg:                 # a pitch stored before the wording fix can still call this a defensive holding
            why_now = [index_leg] + why_now[1:]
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
                 "drank": rec.get("daisy_rank"),
                 "one_liner": (str(rec.get("one_liner") or "").replace("this is the defensive sleeve", "this is the book's index leg, not a defensive holding")
                               if index_leg else rec.get("one_liner")), "conflict": rec.get("conflict")},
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
        "plain": ((f"Early-warning flags have switched crisis mode on. {sym} is the crisis book's index leg: the book shorts "
                   f"the index while it is below its 50-day average and adds a long for up to 10 days after a capitulation "
                   f"rebound. It is not one of the book's defensive holdings.") if index_leg else
                  _plain_rule(sym, pack.get("book"), call, tech) if source == "rule" else
                  f"{(analyst or {}).get('name') or 'An analyst'} pitched {sym}"
                  + (f": {rec['one_liner']}" if rec.get("one_liner") else ".")),
        "company": company(sym, pack.get("name"), pack.get("sector") or (scr or {}).get("sector"), pack, (ctx or {}).get("profile")),
        "rationale": rationale(source, pack.get("book"), base, (ctx or {}).get("story"), analyst=analyst,
                               fit=stock_fit(sym, pack.get("book"), call, tech, (ctx or {}).get("profile"),
                                             ((ctx or {}).get("profile_full") or {}).get("peers"), e_days, source)),
        "case": _case_rule(pack, tech, base, conv, risk, call) if source == "rule" else _case_analyst(pack, tech, risk),
        "technical": tech,
        "fundamental": fundamental(pack, (ctx or {}).get("profile_full")),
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
    tags = (row or {}).get("tags") or pack.get("context_tags")
    if tags:                              # the zero-weight context block (docs/22.14), shown where the company facts are
        from .news import tag_lines
        b["fundamental"]["lines"] = b["fundamental"]["lines"] + [_pt(x) for x in tag_lines(tags)]
        b["fundamental"]["available"] = True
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


def from_watch(w: dict, scr: dict | None = None, base: dict | None = None, ctx: dict | None = None) -> dict | None:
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
    as_of = (scr or {}).get("day") or c.get("price_day") or w.get("updated")
    fund = fundamental(None, (ctx or {}).get("profile_full"))
    age = profile_age(((ctx or {}).get("profile_full") or {}).get("day"), as_of)
    if age is not None and age > STALE_PROFILE_DAYS and fund.get("available"):
        fund["missing"] = list(fund.get("missing") or []) + [f"a fresh company profile (these numbers are {age} days old)"]
    hard = ((ctx or {}).get("story") or {}).get("struggles")
    risks = ([f"This rule struggles in {hard}."] if source == "near_trigger" and hard else []) \
        + ([f"Earnings are due {tl['earnings']}: a report inside the hold can swamp the setup."] if tl.get("earnings") else [])
    wrong_if = ([f"It has not triggered by {tl['leaves']}: it leaves the list and the idea is dropped."]
                if source == "near_trigger" and tl.get("leaves") else [])
    b.update({
        "as_of": as_of, "book": book,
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
        "plain": (_plain_watch(sym, book, bool(call.get("stale_level")), bool(down)) if source == "near_trigger" else
                  f"{sym} came up in the market scan" + (f": {(c.get('why') or '').split('.')[0].lower()}." if c.get("why") else ".")
                  + " No rule backs it yet."),
        "company": company(sym, c.get("name"), c.get("sector") or (scr or {}).get("sector"), None, (ctx or {}).get("profile")),
        "rationale": rationale(source, book, base, (ctx or {}).get("story"), bool(down), c.get("standing_down_note"),
                               fit=stock_fit(sym, book, "Buy", tech, (ctx or {}).get("profile"),
                                             ((ctx or {}).get("profile_full") or {}).get("peers"), None, source)),
        "why_now": why_now, "case": {"bull": bull[:3], "bear": bear[:3]}, "technical": tech,
        "fundamental": fund, "risks": risks, "wrong_if": wrong_if, "questions": [],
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


# --------------------------------------------------------------------------- bull / base / bear paths (range calibration tested Dec 3 2026, docs/27 R8)
# Range calibration (docs/27 R8, scripts/range_calibration.py, run on the test site Dec 3 2026). Pass bars set before
# the run: inside 55-65%, each tail 15-25%, out-of-sample inside 55-65%. Passed 4 of 4.
CALIBRATION = {
    "source": "scripts/range_calibration.py, run Dec 3 2026", "names": 503, "cases": 184536, "horizon": 21,
    "span": "1972 to Nov 2026", "inside": 0.587, "above": 0.2041, "below": 0.2089, "oos_inside": 0.5787,
    "h5_inside": 0.5994, "h63_inside": 0.5528,
    "crisis": {"2008": {"inside": 0.3982, "below": 0.3784}, "2020": {"inside": 0.4918, "below": 0.2293},
               "2022": {"inside": 0.4912, "below": 0.3167}},
    "caveat": "today's index members only, so early years flatter the result",
}
SCEN_LABEL = ("tested: across 503 stocks and 184,536 separate 21-session tests (1972 to Nov 2026), the price ended inside "
              "this range 58.7% of the time (target 60%), above the bull case 20.4% and below the bear case 20.9%. "
              "Not a forecast. In crisis years the range was too narrow: in 2008 it held 39.8% of the time, with 37.8% "
              "below the bear case; in 2020 and 2022 about 49%.")


STRESS_RULE = ("when SPY's 21-day volatility is above the 80th percentile of its prior 252 days, the bull and bear "
               "distances from the median are stretched by the stock's 21-day volatility over its 504-day volatility "
               "(1x to 3x); tested in docs/27 R8b (passed 4 of 4) and approved by Toluwani on Dec 3 2026")


def spy_stressed(spy_closes: list) -> bool | None:
    """DAISY's own volatility flag on SPY, as tested in R8b. None when SPY history is not in data."""
    import numpy as np
    import pandas as pd
    c = pd.Series([float(x) for x in spy_closes if x is not None and x == x and x > 0])
    if len(c) < 21 + 252 + 2:
        return None
    vol = np.log(c).diff().rolling(21).std()
    thr = vol.shift(1).rolling(252, min_periods=252).quantile(0.80)
    if thr.isna().iloc[-1]:
        return None
    return bool(vol.iloc[-1] > thr.iloc[-1])


def _stretch(px: list, lookback: int = 504) -> float:
    """clip(21-day vol / lookback-day vol, 1, 3) from the stock's own daily closes."""
    import math
    import statistics as st
    lr = [math.log(px[i] / px[i - 1]) for i in range(max(1, len(px) - lookback), len(px))]
    if len(lr) < 60:
        return 1.0
    s_long, s_short = st.stdev(lr), st.stdev(lr[-21:])
    return 1.0 if not s_long else max(1.0, min(3.0, s_short / s_long))


CONE_MAX = 126                       # sessions: about six months, the longest horizon the slider offers
CONE_TESTED = {5: "h5_inside", 21: "inside", 63: "h63_inside"}      # the horizons the calibration test covered (docs/27 R8)


def cone(px: list, lookback: int = 504, k: float = 1.0, h_min: int = 5, h_max: int = CONE_MAX) -> dict:
    """The same bull, base and bear cases at every horizon from `h_min` to `h_max` sessions: for each horizon H, the
    80th, 50th and 20th percentile of the stock's own overlapping H-session moves over the last `lookback` windows,
    applied to the last close (stretched by `k` in a stressed market, like the main range). Every point the page
    draws is computed here. Only 5, 21 and 63 sessions were calibration-tested; each other horizon says so, and the
    count of separate (non-overlapping) windows shows how thin the evidence gets as the horizon grows."""
    import math
    last = px[-1]
    out = {"horizons": [], "bull": [], "base": [], "bear": [], "bull_ret": [], "base_ret": [], "bear_ret": [],
           "up_share": [], "windows": [], "separate": [], "status": [], "span_words": [], "start": round(last, 2), "k": round(k, 3)}
    for h in range(h_min, h_max + 1):
        win = px[-(lookback + h):]
        if len(win) < h + 60:
            break
        rets = sorted(math.log(win[i + h] / win[i]) for i in range(len(win) - h))
        n = len(rets)

        def q(p_):
            x = (n - 1) * p_
            lo, hi = int(math.floor(x)), int(math.ceil(x))
            return rets[lo] + (rets[hi] - rets[lo]) * (x - lo)
        b = q(0.5)
        r = {key: math.exp(b + (q(p_) - b) * (k if key != "base" else 1.0)) - 1 for key, p_ in (("bear", 0.2), ("base", 0.5), ("bull", 0.8))}
        out["horizons"].append(h)
        for key in ("bull", "base", "bear"):
            out[key].append(round(last * (1 + r[key]), 2))
            out[key + "_ret"].append(round(r[key], 4))
        out["up_share"].append(round(sum(1 for x in rets if x > 0) / n, 3))
        out["windows"].append(n)
        out["separate"].append(n // h)
        out["span_words"].append(f"{h} sessions" if h < 10 else f"{h} sessions, about {round(h / 5)} weeks" if h < 42 else
                                 f"{h} sessions, about {h / 21:.0f} months" if h % 21 == 0 else f"{h} sessions, about {h / 21:.1f} months")
        if h in CONE_TESTED:
            out["status"].append(f"tested: at {h} sessions the price ended inside the range {CALIBRATION[CONE_TESTED[h]]:.1%} of the time (target 60%)")
        elif h < 63:
            out["status"].append(f"untested at exactly {h} sessions: the range was tested at 5, 21 and 63 "
                                 f"({CALIBRATION['h5_inside']:.0%}, {CALIBRATION['inside']:.0%} and {CALIBRATION['h63_inside']:.0%} inside)")
        else:
            out["status"].append(f"untested: longer than the 63 sessions the test covered, and built from only {n // h} separate "
                                 f"{h}-session stretches in two years")
    out["available"] = bool(out["horizons"])
    out["tested_horizons"] = sorted(CONE_TESTED)
    out["note"] = ("Each point is the stock's own history at that horizon, not a forecast. The range was tested at 5, 21 and 63 "
                   "sessions only, and it ran too narrow in crisis years. Beyond 63 sessions it is untested and rests on a "
                   "handful of separate stretches.")
    return out


GOAL_HORIZONS = ((21, "1 month"), (63, "3 months"), (126, "6 months"))


def goals(c: dict) -> list[dict]:
    """Price goals at 1, 3 and 6 months, read straight off the cone (so they are the same bull, base and bear cases the
    slider shows). One and three months were calibration-tested; six months was not and says so. A horizon the
    stock's history cannot cover reads "not in data"."""
    out = []
    hs = (c or {}).get("horizons") or []
    for h, words in GOAL_HORIZONS:
        if h not in hs:
            out.append({"label": words, "sessions": h, "available": False, "tested": False, "status": "not in data"})
            continue
        i = hs.index(h)
        out.append({"label": words, "sessions": h, "available": True, "tested": h in CONE_TESTED,
                    **{k: c[k][i] for k in ("bear", "base", "bull", "bear_ret", "base_ret", "bull_ret")},
                    "up_share": c["up_share"][i], "separate": c["separate"][i], "status": c["status"][i]})
    return out


def scenarios(closes: list, days: list, symbol: str, horizon=None, levels: dict | None = None,
              lookback: int = 504, history: int = 60, stressed: bool | None = None) -> dict:
    """Bull, base and bear paths over the thesis's horizon: the 80th, 50th and 20th percentile of the stock's own
    overlapping H-session returns over the last two years, applied to the last close. The rule's own stop and targets
    are listed beside them when the plan has them."""
    import math
    h = int(round(_f(horizon) or 21))
    h = max(5, min(63, h))
    px = [float(c) for c in closes if c is not None and c == c and c > 0]
    dd = [d for d, c in zip(days, closes) if c is not None and c == c and c > 0]
    if len(px) < h + 60:
        return {"available": False, "label": SCEN_LABEL,
                "why": f"{NA}: under {h + 60} sessions of {symbol} history, too few to build a range"}
    win, wdays = px[-(lookback + h):], dd[-(lookback + h):]
    rets = sorted(math.log(win[i + h] / win[i]) for i in range(len(win) - h))
    n = len(rets)

    def q(p):
        k = (n - 1) * p
        lo, hi = int(math.floor(k)), int(math.ceil(k))
        return rets[lo] + (rets[hi] - rets[lo]) * (k - lo)
    last, base_q = px[-1], q(0.5)
    k = _stretch(px, lookback) if stressed else 1.0
    q_raw = q

    def q(p):                        # noqa: F811 - the stressed range stretches both tails around the median
        return base_q + (q_raw(p) - base_q) * k

    def path(qq):                    # the median drifts in a straight line; the spread opens with the square root of time
        return [round(last * math.exp(base_q * t / h + (qq - base_q) * math.sqrt(t / h)), 2) for t in range(h + 1)]
    cases = {}
    for key, pct_ in (("bear", 0.2), ("base", 0.5), ("bull", 0.8)):
        r = math.exp(q(pct_)) - 1
        cases[key] = {"pct": pct_, "ret": round(r, 4), "price": round(last * (1 + r), 2), "path": path(q(pct_))}
    up = sum(1 for r in rets if r > 0) / n
    span = f"{wdays[0]} to {wdays[-1]}"
    words = {"bull": "80th", "base": "median", "bear": "20th"}
    wide = f", stretched {k:.2f}x for the stressed market" if k > 1 else ""
    lines = [f"{kk.capitalize()} case: {_px(v['price'])} ({_pc(v['ret'])}) in {h} sessions, the {words[kk]}"
             f"{'' if kk == 'base' else '-percentile'} {h}-session move{'' if kk == 'base' else wide}."
             for kk, v in (("bull", cases["bull"]),
                                                                                    ("base", cases["base"]),
                                                                                    ("bear", cases["bear"]))]
    lv = levels or {}
    rule = [{"what": w, "price": _f(lv.get(k))} for k, w in (("t2", "T2"), ("t1", "T1"), ("trigger_level", "Trigger"),
                                                             ("stop", "Stop")) if _f(lv.get(k))]
    stress = {"on": bool(stressed), "known": stressed is not None, "k": round(k, 3), "rule": STRESS_RULE,
              "note": (f"The market is stressed (SPY's volatility flag is on), so this range is {k:.2f} times as wide as "
                       "the calm-market range." if stressed and k > 1 else
                       "The market is stressed, but this stock is no more volatile than usual, so the range is unchanged."
                       if stressed else "SPY's volatility flag is off, so this is the calm-market range." if stressed
                       is not None else f"{NA}: SPY history, so the stress widening could not be checked.")}
    # only 5, 21 and 63 sessions were calibration-tested (docs/27 R8); any other horizon says so instead of borrowing the label
    tested = h in CONE_TESTED
    label = SCEN_LABEL if h == 21 else (
        f"tested: at {h} sessions the price ended inside this range {CALIBRATION[CONE_TESTED[h]]:.1%} of the time (target 60%), "
        f"across 503 stocks, 1972 to Nov 2026. Not a forecast. In crisis years the range was too narrow." if tested else
        f"untested at exactly {h} sessions: the range was tested at 5, 21 and 63 sessions ({CALIBRATION['h5_inside']:.1%}, "
        f"{CALIBRATION['inside']:.1%} and {CALIBRATION['h63_inside']:.1%} inside; target 60%), not at {h}. Not a forecast. "
        f"In crisis years the tested ranges were too narrow.")
    return {"available": True, "label": label, "tested": tested, "calibration": CALIBRATION, "stress": stress,
            "cone": (cn := cone(px, lookback, k)),            # added key: the same cases at every horizon, for the slider
            "goals": goals(cn),                               # added key: 1, 3 and 6 month goals read off the cone
            "horizon": h, "windows": n, "span": span, "start": round(last, 2),
            "start_day": dd[-1], "up_share": round(up, 3), **cases, "lines": lines, "rule_levels": rule,
            "history": [{"t": d, "c": round(c, 2)} for d, c in zip(dd[-history:], px[-history:])],
            "plain": (f"Over {span}, {symbol} rose over {h} sessions {up:.0%} of the time. In plain words: if the next "
                      f"{h} sessions look like a good stretch of the last two years"
                      f"{', allowing for today' + chr(39) + 's higher volatility' if k > 1 else ''}, it ends near "
                      f"{_px(cases['bull']['price'])}; a bad stretch, near {_px(cases['bear']['price'])}. "
                      + ("In testing, about three times in five the price ended between the two." if tested else
                         "At the horizons that were tested (5, 21 and 63 sessions), about three times in five the price ended "
                         "between the two."))}
