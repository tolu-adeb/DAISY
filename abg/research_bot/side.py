"""Paper against live, side by side, for one strategy or mix version.

Inputs are the tracker's rows: signals joined to their paper fills, and the live trades.
  sent / taken / missed: signals sent, signals a member traded, closed signals nobody traded
  own ideas: live trades the bot did not signal
  entry and exit gaps: live price against the ideal paper price, in dollars, percent and R (R uses the signal's
  risk, price minus stop); positive gap = live did worse
  curves: cumulative R for ideal paper, realistic paper and live (signal-linked trades)
"""
from __future__ import annotations

import statistics as st


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return round(st.fmean(xs), 4) if xs else None


def side_by_side(signals: list[dict], live: list[dict]) -> dict:
    by_sig = {}
    for t in live:
        if t.get("signal_id"):
            by_sig.setdefault(t["signal_id"], []).append(t)
    own = [t for t in live if not t.get("signal_id")]
    gaps, curves = [], {"ideal": [], "realistic": [], "live": []}
    tot = {"ideal": 0.0, "realistic": 0.0, "live": 0.0}
    missed = 0
    for s in signals:
        sgn = 1 if s["side"] == "long" else -1
        risk = abs(s["price"] - s["stop"]) if s.get("stop") is not None else None
        if s.get("fill_status") == "closed":
            for k, col in (("ideal", "ideal_r"), ("realistic", "real_r")):
                if s.get(col) is not None:
                    tot[k] += s[col]
                    curves[k].append({"t": s.get("real_exit_ts") or s["ts"], "r": round(tot[k], 3)})
        taken = by_sig.get(s["id"], [])
        if not taken and s.get("fill_status") == "closed":
            missed += 1
        for t in taken:
            g = {"signal_id": s["id"], "symbol": s["symbol"], "trade_id": t["id"]}
            ie, ix = s.get("ideal_entry") or s["price"], s.get("ideal_exit")
            g["entry_gap_usd"] = round(sgn * (t["entry_price"] - ie), 4)
            g["entry_gap_pct"] = round(sgn * (t["entry_price"] / ie - 1), 6)
            g["entry_gap_r"] = round(g["entry_gap_usd"] / risk, 4) if risk else None
            if t.get("exit_price") is not None and ix is not None:
                g["exit_gap_usd"] = round(sgn * (ix - t["exit_price"]), 4)
                g["exit_gap_pct"] = round(sgn * (ix / t["exit_price"] - 1), 6)
                g["exit_gap_r"] = round(g["exit_gap_usd"] / risk, 4) if risk else None
                if risk:
                    tot["live"] += sgn * (t["exit_price"] - t["entry_price"]) / risk
                    curves["live"].append({"t": t.get("exit_ts") or t["entry_ts"], "r": round(tot["live"], 3)})
            gaps.append(g)
    taken_n = sum(1 for s in signals if by_sig.get(s["id"]))
    return {
        "sent": len(signals), "taken": taken_n, "missed": missed, "own_ideas": len(own),
        "take_rate": round(taken_n / len(signals), 3) if signals else None,
        "avg_entry_gap": {"usd": _avg([g["entry_gap_usd"] for g in gaps]), "pct": _avg([g["entry_gap_pct"] for g in gaps]),
                          "r": _avg([g.get("entry_gap_r") for g in gaps])},
        "avg_exit_gap": {"usd": _avg([g.get("exit_gap_usd") for g in gaps]), "pct": _avg([g.get("exit_gap_pct") for g in gaps]),
                         "r": _avg([g.get("exit_gap_r") for g in gaps])},
        "total_r": {k: round(v, 3) for k, v in tot.items()},
        "gaps": gaps, "curves": curves,
        "note": "positive gap = the live trade did worse than the ideal paper price",
    }
