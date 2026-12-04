"""Risk checklist on the thesis and test-pitch cards (untested; Toluwani, Dec 4 2026).

The items come from study notes on one trader's risk habits ("Learning from Johnny"): write both outcomes down
before entry, start small after a run, never be one-sided, buy options only when they are cheap, check the spread, keep earnings out of the option's life, size
in dollars per leg and in tranches, roll or close 30 days before expiry, re-hedge after a big run, pre-set partial
sales and a close-regardless date. None of it is back-tested and none of it changes a rule or a pitch: it is a
checklist a member reads before acting. The stock-testable parts are registered as trials in docs/29
("Risk rules batch"). Every number is computed here from the brief, the stored chain and the bar store; anything
missing reads "not in data".
"""
from __future__ import annotations

import math
from datetime import date, timedelta

NA = "not in data"
LABEL = ("Untested: a risk checklist from a trader's study notes. It changes no rule and no pitch; options rules "
         "cannot be back-tested here because there is no options history.")
ROLL_DAYS = 30            # roll or close this many calendar days before expiry
IV_RV_CHEAP = 1.0         # implied vol at or under realised vol reads as cheap when no IV history exists yet
IV_PCT_CHEAP = 0.30       # with enough history: at or under the 30th percentile reads as cheap
IV_MIN_HISTORY = 60       # archived chain days needed before an IV percentile is shown
RUN_HEDGE_R = 2.0         # re-hedge / lock gains after a run of this many times the initial risk
TRANCHES = (0.5, 0.5)     # starter piece, then the add on confirmation


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _day(x) -> date | None:
    try:
        return date.fromisoformat(str(x)[:10])
    except (TypeError, ValueError):
        return None


def realised_vol(closes: list[float], n: int = 21) -> float | None:
    """Annualised close-to-close volatility over the last ``n`` sessions."""
    xs = [c for c in closes if c and c > 0][-(n + 1):]
    if len(xs) < n + 1:
        return None
    r = [math.log(b / a) for a, b in zip(xs, xs[1:])]
    m = sum(r) / len(r)
    sd = math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1))
    return sd * math.sqrt(252)


def iv_percentile(now: float | None, history: list[float]) -> float | None:
    h = [x for x in history if x is not None]
    if now is None or len(h) < IV_MIN_HISTORY:
        return None
    return sum(1 for x in h if x <= now) / len(h)


def atm_iv(chain: dict, kind: str = "call") -> float | None:
    """The implied volatility of the contract nearest the money with at least 30 days left, from one stored chain."""
    ref, d0 = _f(chain.get("price_ref")), _day(chain.get("day"))
    rows = [c for c in chain.get("contracts") or [] if c.get("type") == kind and _f(c.get("iv")) and _f(c.get("strike"))]
    if not ref or not d0 or not rows:
        return None
    rows = [c for c in rows if _day(c.get("expiry")) and (_day(c["expiry"]) - d0).days >= 30] or rows
    exp = min(c["expiry"] for c in rows)
    leg = min((c for c in rows if c["expiry"] == exp), key=lambda c: abs(float(c["strike"]) - ref))
    return _f(leg.get("iv"))


def _item(key: str, rule: str, status: str, text: str) -> dict:
    return {"key": key, "rule": rule, "status": status, "text": text}


def checklist(b: dict, opt: dict | None, scen: dict | None, earnings: str | None, closes: list[float] | None = None,
              iv_history: list[float] | None = None, today: str | None = None) -> dict:
    """``b``: a brief (or the test pitch's stand-in) with call, levels, horizon, wrong_if. ``opt``: the options
    alternative (station.options_play). ``scen``: the tested range. ``earnings``: next earnings day (ISO) or None.
    Returns {"label", "items": [{key, rule, status: ok|check|info|na, text}], "ok", "of"}."""
    call = ((b.get("call") or {}).get("call")) or "Watch"
    lv, hz = b.get("levels") or {}, b.get("horizon") or {}
    t = _day(today) or _day((b.get("technical") or {}).get("as_of")) or date.today()
    long_side = call != "Sell"
    entry = _f(lv.get("entry_ref")) or _f(lv.get("last_close")) or _f((scen or {}).get("start"))
    stop, t1, t2 = _f(lv.get("stop")), _f(lv.get("t1")), _f(lv.get("t2"))
    sc_ok = bool(scen and scen.get("available"))
    up = t1 or (_f(scen["bull"]["price"]) if sc_ok else None)
    down = _f(scen["bear"]["price"]) if sc_ok else None
    inval = stop or (b.get("wrong_if") or [None])[0]
    o_ok = bool(opt and opt.get("available"))
    items = []

    # 1. both outcomes and the invalidation level, written before entry
    parts = [f"upside {'$%.2f' % up if up else NA}", f"downside {'$%.2f' % down if down else NA}",
             f"invalidation {('$%.2f' % stop) if stop else (inval if isinstance(inval, str) else NA)}"]
    have = sum(1 for x in (up, down, inval) if x)
    items.append(_item("outcomes", "Write down the upside, the downside and the invalidation level before entry",
                       "ok" if have == 3 else "check", "; ".join(parts) + "."))

    # 1b. a small first piece after a run (KWEB note)
    rv0 = realised_vol(closes or [])
    xs = [c for c in (closes or []) if c and c > 0]
    if len(xs) >= 21 and rv0:
        ret = xs[-1] / xs[-21] - 1
        bar = 2 * rv0 * math.sqrt(20 / 252)
        ran = (ret >= bar) if long_side else (ret <= -bar)
        items.append(_item("after_run", "Take a small first piece after a run", "check" if ran else "ok",
                           f"{ret:+.1%} over the last 20 sessions against a two-sigma move of {bar:.1%}"
                           + (": it has just run, so start small and add the next day if it holds." if ran else ": no outsized run.")))
    else:
        items.append(_item("after_run", "Take a small first piece after a run", "na", f"Recent price history is {NA}."))

    # 1c. never one-sided: a second way out
    st = str((opt or {}).get("structure") or "")
    if o_ok and "spread" in st:
        txt = "The option is a spread: the upside is capped, so the cost is capped too."
    elif o_ok:
        txt = (f"A single {st or 'option'} wins one way only. When direction is unclear the notes pair it with the opposite "
               f"option (a strangle); on shares they hold puts against the position.")
    else:
        txt = "Stock only: a protective put, a spread or a smaller size gives the trade a second way out."
    items.append(_item("structure", "Never one-sided: give the trade a second way to win", "info", txt))

    # 2. options only when cheap
    if not o_ok:
        items.append(_item("iv", "Buy options only when implied volatility is low", "na",
                           "No options play on this card, so nothing to price."))
    else:
        iv = _f(((opt.get("legs") or [{}])[0]).get("iv"))
        rv = realised_vol(closes or [])
        pctl = iv_percentile(iv, iv_history or [])
        if iv is None:
            items.append(_item("iv", "Buy options only when implied volatility is low", "na", f"Implied volatility is {NA}."))
        elif pctl is not None:
            items.append(_item("iv", "Buy options only when implied volatility is low", "ok" if pctl <= IV_PCT_CHEAP else "check",
                               f"Implied volatility {iv:.0%} sits at the {pctl:.0%} mark of the last {len(iv_history or [])} archived days."))
        elif rv:
            ratio = iv / rv
            items.append(_item("iv", "Buy options only when implied volatility is low", "ok" if ratio <= IV_RV_CHEAP else "check",
                               f"Implied volatility {iv:.0%} against {rv:.0%} realised over the last month ({ratio:.2f}x). "
                               f"An IV percentile needs {IV_MIN_HISTORY} archived chain days; {len(iv_history or [])} so far."))
        else:
            items.append(_item("iv", "Buy options only when implied volatility is low", "na",
                               f"Implied volatility {iv:.0%}; realised volatility is {NA}."))

    # 3. tradable chain: bid-ask spread
    if o_ok:
        items.append(_item("spread", "Check the bid-ask spread before trading the chain", "ok",
                           "Every leg shown was quoted with a spread under 10% of its mid (the card refuses wider ones). "
                           "Recheck it live before the order."))
    else:
        txt = (opt or {}).get("text") or "No options play on this card."
        items.append(_item("spread", "Check the bid-ask spread before trading the chain",
                           "check" if "spread over 10%" in txt else "na", txt))

    # 4. earnings inside the holding window (stock) or before expiry (option)
    e = _day(earnings)
    hold = _f(hz.get("hold_days")) or _f(hz.get("median_hold_days"))
    end_stock = t + timedelta(days=int(round(hold * 7 / 5))) if hold else None
    exp = _day((opt or {}).get("expiry")) if o_ok else None
    if e is None:
        items.append(_item("earnings", "Keep earnings out of the holding window", "na",
                           f"Next earnings date is {NA} (the calendar covers about 45 days ahead)."))
    else:
        hits = []
        if end_stock and t < e <= end_stock:
            hits.append(f"inside the stock's hold (to about {end_stock:%b %-d})")
        if exp and t < e <= exp:
            hits.append(f"before the option's {exp:%b %-d} expiry, so implied volatility can drop after the report")
        items.append(_item("earnings", "Keep earnings out of the holding window", "check" if hits else "ok",
                           f"Earnings on {e:%b %-d %Y}: " + (" and ".join(hits) + ". Hedge into it, wait, or size down." if hits
                                                               else "outside the hold" + (" and after expiry." if exp else "."))))

    # 5. size in dollars per leg, in tranches
    pf = _f(lv.get("pct_of_fund"))
    cost = _f((opt or {}).get("max_loss")) if o_ok else None
    if pf:
        txt = (f"Suggested size {pf:.1%} of the fund: {TRANCHES[0]:.0%} now, the rest only after the trade confirms "
               f"(a close above the entry within a few sessions).")
    else:
        txt = f"Suggested size is {NA}; set a dollar amount per leg and split it into a starter piece and an add."
    if cost:
        txt += f" One option contract risks ${cost:,.0f}; budget the options leg in dollars, not contracts."
    items.append(_item("sizing", "Size in dollars per leg, in tranches", "info", txt))

    # 6. roll or close 30 days before expiry
    if o_ok and exp:
        roll = exp - timedelta(days=ROLL_DAYS)
        tight = end_stock is not None and end_stock > roll
        items.append(_item("roll", f"Roll or close {ROLL_DAYS} days before expiry", "check" if tight else "ok",
                           f"Roll or close by {roll:%b %-d %Y} ({exp:%b %-d} expiry less {ROLL_DAYS} days). If the option is down "
                           f"about 19-26% by then, roll to a later month at the same dollar value; if the price is stuck in a range, close."
                           + (" The planned hold runs past that date: pick a later expiry or plan the roll now." if tight else "")))
    else:
        items.append(_item("roll", f"Roll or close {ROLL_DAYS} days before expiry", "na", "No option on this card."))

    # 7. re-hedge after a big run
    if entry and stop and entry != stop:
        r = abs(entry - stop)
        lvl = entry + RUN_HEDGE_R * r if long_side else entry - RUN_HEDGE_R * r
        items.append(_item("rehedge", "Re-hedge after a big run", "info",
                           f"If the price reaches ${lvl:,.2f} ({RUN_HEDGE_R:g}x the risk to the stop), lock gains: raise the stop "
                           f"to ${entry + (r if long_side else -r):,.2f} or buy a protective {'put' if long_side else 'call'}, and move its strike "
                           f"up as the run continues. With calls, roll up and out to bank part of the gain."))
    else:
        items.append(_item("rehedge", "Re-hedge after a big run", "na", f"No stop, so the run level is {NA}."))

    # 8. partial sales at pre-set levels
    if t1:
        items.append(_item("partials", "Pre-set the levels for partial sales", "ok",
                           f"Sell part at T1 ${t1:,.2f}" + (f", more at T2 ${t2:,.2f}" if t2 else "") + ", and let the rest run on the stop."))
    else:
        items.append(_item("partials", "Pre-set the levels for partial sales", "check",
                           f"No T1 on this card: set at least one level for a partial sale before entry."))

    # 9. a close-regardless date
    rv_day = _day(hz.get("review_date"))
    when = [x for x in ((f"stock by {end_stock:%b %-d %Y}" if end_stock else None),
                        (f"review on {rv_day:%b %-d %Y}" if rv_day else None),
                        (f"option by {exp - timedelta(days=ROLL_DAYS):%b %-d %Y}" if o_ok and exp else None)) if x]
    items.append(_item("close_by", "Set a close-regardless date", "ok" if when else "check",
                       ("Close no matter what: " + "; ".join(when) + ".") if when else
                       f"No hold length on this card, so the date is {NA}: set one before entry."))

    judged = [x for x in items if x["status"] in ("ok", "check")]
    return {"label": LABEL, "items": items, "ok": sum(1 for x in judged if x["status"] == "ok"), "of": len(judged),
            "source": "Study notes on one trader's risk method; his results are self-reported."}
