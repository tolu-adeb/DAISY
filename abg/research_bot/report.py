"""The layered strategy card, from simple to technical (docs/28, section 6.3).

  1 verdict       one sentence: what the edge is and whether it is worth trading
  2 why           why it might work and who is on the other side
  3 how           instrument, direction, entry, exit, stop, size, time of day, holding time, how often
  4 projections   10/50/90 per trade, week and month; worst drawdown; win rate; trades per day or week
  5 pros / cons   computed from the test, not written by hand
  6 style         day or swing, long or short, holding time, capital, attention
  7 full stats    every bar on the gate rail, the walk-forward folds, splits, costs, the equity curve
Every number comes from tester.test(). The label stays "research, not a signal" until the promotion gates pass.
"""
from __future__ import annotations

from .tester import BARS, Family

LABEL = "Research, not a signal. Research, not advice."
PAST = "Past results do not predict the next trade."


def _r(x, d=2):
    return "not in data" if x is None else f"{x:+.{d}f}R"


def _hold_words(res: dict, style: str) -> str:
    ex = res.get("fills") or []
    bars = [f["realistic"]["bars"] for f in ex if f.get("status") == "closed" and f.get("realistic")]
    if not bars:
        return "not in data"
    bars.sort()
    med = bars[len(bars) // 2]
    return f"median {med} bars" + (" (5-minute bars, inside one session)" if style == "day" else " (trading days)")


def card(fam: Family, res: dict, sample: str = "") -> dict:
    st, pj = res["realistic"], res.get("projections") or {}
    ok = res["passed"] == res["of"]
    one = (f"{fam.name}: {'passes every bar and is worth paper trading' if ok else 'not good enough yet'} "
           f"({res['passed']} of {res['of']} bars; out-of-sample mean {_r(st['mean_r'])} per trade over "
           f"{st['n']} trades after costs).")
    if sample:
        one = "Synthetic sample, not market data. " + one
    freq = (f"about {pj.get('trades_per_day')} trades a day" if fam.style == "day"
            else f"about {pj.get('trades_per_week')} trades a week") if pj.get("available") else "not in data"
    params = (res.get("walk_forward") or [{}])[-1].get("params", {})
    how = {
        "instrument": "US stocks (long only until the long side passes)",
        "direction": "long",
        "entry": fam.rule_words,
        "parameters_now": params,
        "size": "equal risk: the same dollar risk (entry minus stop) on every trade; the paper tracker uses "
                f"${res['costs']['order_usd']:,.0f} per trade",
        "time_of_day": "first two hours for entries; out by the close" if fam.style == "day" else "enter at the next open",
        "holding_time": _hold_words(res, fam.style),
        "how_often": freq,
    }
    pros, cons = [], []
    for g in res["gate_rail"]:
        (pros if g["pass"] else cons).append(f"{'Passes' if g['pass'] else 'Fails'}: {g['words']} "
                                             f"(value {g['value']}, needs {g['needs']}).")
    gaps = res.get("gaps") or {}
    if gaps.get("gapped_stops"):
        cons.append(f"{gaps['gapped_stops']} stops filled beyond the stop, costing {gaps['avg_extra_loss_r']}R more "
                    "on average.")
    if st.get("win_rate") is not None:
        (pros if st["win_rate"] >= 0.5 else cons).append(f"Win rate {st['win_rate']:.0%} out of sample.")
    style = {"style": fam.style, "side": "long", "holding": how["holding_time"],
             "capital": f"capacity about ${res.get('capacity_usd', 0):,} per trade before impact eats a tenth of the edge",
             "attention": "watch the first two hours; exits are automatic" if fam.style == "day"
             else "check once a day after the close"}
    return {
        "label": LABEL, "past_results": PAST, "sample": sample or None,
        "1_verdict": one,
        "2_why": {"hypothesis": fam.hypothesis, "other_side": fam.other_side},
        "3_how": how,
        "4_projections": pj if pj.get("available") else {"available": False, "why": "not enough closed trades"},
        "4b_monte_carlo": res.get("monte_carlo") or {"available": False, "why": "not in data"},
        "5_pros_cons": {"pros": pros, "cons": cons},
        "6_style": style,
        "7_full": {"gate_rail": res["gate_rail"], "bars_fixed_before_test": BARS, "walk_forward": res["walk_forward"],
                   "trials": res["trials"], "realistic": res["realistic"], "ideal": res["ideal"],
                   "random_baseline": res["random_baseline"], "shuffled": res["shuffled"],
                   "deflated_sharpe": res["deflated_sharpe"], "splits": res["splits"], "exits": res["exits"],
                   "costs": res["costs"], "overlap": res["overlap"], "funnel": res["funnel"], "curve": res["curve"],
                   "data_used": fam.data_used},
        "funnel": res["funnel"], "passed": res["passed"], "of": res["of"],
    }


def text(c: dict) -> str:
    """The card as plain text, for the CLI and the handoff note."""
    L = [c["1_verdict"], "", "Why it might work: " + c["2_why"]["hypothesis"],
         "Who is on the other side: " + c["2_why"]["other_side"], "", "How to trade it:"]
    L += [f"  {k.replace('_', ' ')}: {v}" for k, v in c["3_how"].items()]
    pj = c["4_projections"]
    if pj.get("available"):
        L += ["", "Projections (10th / 50th / 90th percentile, in R):"]
        for k in ("per_trade", "per_week", "per_month"):
            L.append(f"  {k.replace('_', ' ')}: {pj[k]['p10']} / {pj[k]['p50']} / {pj[k]['p90']}")
        L.append(f"  worst drawdown in a year: {pj['worst_dd_year_r']['p50']}R typical, {pj['worst_dd_year_r']['p10']}R bad case")
    mc = c.get("4b_monte_carlo") or {}
    if mc.get("available"):
        L += ["", f"Monte Carlo, one year ({mc['trades_per_year']} trades, {mc['sims']} runs):"]
        for case in ("upside", "base", "stress"):
            v = mc.get(case) or {}
            if v.get("p_positive_year") is not None:
                L.append(f"  {'best months only' if case == 'upside' else case}: positive year {v['p_positive_year']:.0%}; year {v['year_r']['p10']} / {v['year_r']['p50']} / "
                         f"{v['year_r']['p90']}R; worst drawdown {v['worst_dd_r']['p50']}R typical")
    L += ["", "Gate rail:"] + [f"  [{'x' if g['pass'] else ' '}] {g['words']} -> {g['value']}" for g in c["7_full"]["gate_rail"]]
    f = c["funnel"]
    L += ["", f"Funnel: {f['signals']} signals -> {f['filled']} filled -> {f['closed']} closed", c["past_results"], c["label"]]
    return "\n".join(L)
