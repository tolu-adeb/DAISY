"""The tester bot: decides whether an edge is real, and says how sure it is.

Input: a family (a callable that turns bars into signals, plus a small parameter grid) and the bars.
Steps, all computed here:
  1. walk-forward: the bars are cut into time folds; each fold's parameters are picked on the folds before it
     only, and the fold is then traded untouched. The stitched test folds are the out-of-sample record.
  2. costs and latency: every trade is the realistic paper fill (paper.fill), not the ideal one.
  3. random-entry baseline: the same number of entries at random bars, with the same stop, target and time rules.
  4. shuffled-label check: bars shuffled within each session (day) or across the series (swing), keeping each
     bar's shape but destroying the order; the family is run again and should find nothing.
  5. multiple testing: the deflated Sharpe ratio (Bailey and Lopez de Prado, 2014) over every variation tried.
  6. projections: bootstrapped 10th / 50th / 90th percentiles per trade, per week and per month, and the
     expected worst drawdown over a year.
  7. splits by month, by regime (when a regime series is given) and by time of day (day strategies).
  8. capacity for a small fund and overlap with other strategies.
Pass bars are fixed in BARS before any run and printed on every report.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import NormalDist
from typing import Callable

import numpy as np
import pandas as pd

from .costs import CostModel, capacity_usd
from .paper import Signal, fill_all, gap_through_stops, trades_frame

ND = NormalDist()
EULER = 0.5772156649

# Fixed before any run. Changing a bar is a rule change: before-and-after, out-of-sample, and Toluwani's yes.
BARS = {
    "enough_trades": {"day": 100, "swing": 30},          # out-of-sample closed trades
    "t_stat": 2.0,                                       # out-of-sample mean R after costs
    "deflated_sharpe": 0.95,                             # probability the Sharpe beats the best of the noise
    "beats_random": 0.95,                                # share of random-entry draws it beats
    "beats_shuffled": 0.95,                              # share of shuffled-bar runs it beats
    "keeps_edge": 0.5,                                   # realistic mean R at least half the ideal mean R
    "months_positive": 0.5,                              # share of out-of-sample months with a positive sum of R
    "capacity_usd": 10_000.0,                            # a trade this size moves the price less than a tenth of the edge
}
BAR_WORDS = {
    "enough_trades": "enough out-of-sample trades",
    "t_stat": "out-of-sample mean R after costs, t of 2 or more",
    "deflated_sharpe": "deflated Sharpe of 0.95 or more (corrects for every variation tried)",
    "beats_random": "beats 95% of random-entry baselines",
    "beats_shuffled": "beats 95% of shuffled-bar runs",
    "keeps_edge": "realistic fills keep at least half the ideal edge",
    "months_positive": "positive in at least half the out-of-sample months",
    "capacity_usd": "a $10,000 trade costs under a tenth of the edge",
}


@dataclass
class Family:
    name: str
    style: str                                            # "day" | "swing"
    hypothesis: str
    rule_words: str
    run: Callable[[dict, dict], list[Signal]]             # run(bars_by_symbol, params) -> signals
    grid: list[dict] = field(default_factory=lambda: [{}])
    data_used: str = ""
    other_side: str = ""


# ----------------------------------------------------------------------------------------- statistics
def basic(r: pd.Series) -> dict:
    r = pd.Series(r, dtype=float).dropna()
    n = len(r)
    if not n:
        return {"n": 0, "mean_r": None, "median_r": None, "win_rate": None, "t": None, "sharpe": None,
                "profit_factor": None, "max_dd_r": None, "total_r": 0.0}
    sd = float(r.std(ddof=1)) if n > 1 else 0.0
    gains, losses = r[r > 0].sum(), -r[r < 0].sum()
    eq = r.cumsum()
    dd = float((eq - eq.cummax().clip(lower=0)).min())
    return {"n": n, "mean_r": round(float(r.mean()), 4), "median_r": round(float(r.median()), 4),
            "win_rate": round(float((r > 0).mean()), 4),
            "t": round(float(r.mean()) / (sd / math.sqrt(n)), 3) if sd > 0 and n > 1 else None,
            "sharpe": round(float(r.mean()) / sd, 4) if sd > 0 else None,
            "profit_factor": round(float(gains / losses), 3) if losses > 0 else None,
            "max_dd_r": round(dd, 3), "total_r": round(float(r.sum()), 3)}


def deflated_sharpe(r: pd.Series, trial_sharpes: list[float]) -> float | None:
    """Probability that the observed per-trade Sharpe beats the maximum Sharpe expected from `len(trial_sharpes)`
    tries of pure noise (Bailey and Lopez de Prado 2014)."""
    r = pd.Series(r, dtype=float).dropna()
    n = len(r)
    if n < 10 or r.std(ddof=1) == 0:
        return None
    sr = float(r.mean() / r.std(ddof=1))
    trials = [s for s in trial_sharpes if s is not None and math.isfinite(s)]
    k = max(len(trials), 1)
    v = float(np.var(trials, ddof=1)) if len(trials) > 1 else 0.0
    if k > 1:
        sr0 = math.sqrt(max(v, 1e-12)) * ((1 - EULER) * ND.inv_cdf(1 - 1 / k) + EULER * ND.inv_cdf(1 - 1 / (k * math.e)))
    else:
        sr0 = 0.0
    skew = float(r.skew()) if n > 2 else 0.0
    kurt = float(r.kurt()) + 3 if n > 3 else 3.0
    den = 1 - skew * sr + (kurt - 1) / 4 * sr ** 2
    if den <= 0:
        return None
    return round(ND.cdf((sr - sr0) * math.sqrt(n - 1) / math.sqrt(den)), 4)


def projections(trades: pd.DataFrame, n_boot: int = 2000, seed: int = 0) -> dict:
    """Bootstrapped 10/50/90 percentiles of R per trade, per week and per month, and the worst drawdown in a year.
    Weeks and months draw a Poisson number of trades at the observed rate."""
    r = trades["r"].dropna().to_numpy(dtype=float)
    if len(r) < 5:
        return {"available": False, "why": "fewer than 5 closed trades"}
    span_days = max((trades["ts"].max() - trades["ts"].min()).days, 1)
    per_week = len(r) / (span_days / 7)
    rng = np.random.default_rng(seed)

    def period(rate):
        k = rng.poisson(rate, n_boot)
        return np.array([rng.choice(r, kk).sum() if kk else 0.0 for kk in k])

    def pct(x):
        return {"p10": round(float(np.percentile(x, 10)), 3), "p50": round(float(np.percentile(x, 50)), 3),
                "p90": round(float(np.percentile(x, 90)), 3)}
    year_n = max(int(round(per_week * 52)), 1)
    dds = []
    for _ in range(min(n_boot, 500)):
        eq = np.cumsum(rng.choice(r, year_n))
        dds.append(float((eq - np.maximum.accumulate(np.maximum(eq, 0))).min()))
    return {"available": True, "per_trade": pct(r), "per_week": pct(period(per_week)),
            "per_month": pct(period(per_week * 52 / 12)), "trades_per_week": round(per_week, 2),
            "trades_per_day": round(per_week / 5, 2), "worst_dd_year_r": {"p50": round(float(np.median(dds)), 2),
                                                                          "p10": round(float(np.percentile(dds, 10)), 2)},
            "win_rate": round(float((r > 0).mean()), 3), "method": f"{n_boot} bootstrap draws of the closed trades"}


MC_RISK_PCT = 0.005          # the account risk per trade used to turn R into percent (0.5%, a written assumption)


def monte_carlo(trades: pd.DataFrame, n_sims: int = 5000, risk_pct: float = MC_RISK_PCT, seed: int = 3) -> dict:
    """Goal odds over one year, from the out-of-sample trades, in three cases:
      base    draw from every closed trade
      upside  draw from the trades of the best third of months
      stress  draw from the trades of the worst third of months
    Each simulated year has as many trades as the strategy averaged per year. Reports the odds of a positive year
    and of +10R, the 10/50/90 percentiles of the year's total, the worst drawdown and the longest losing streak.
    An estimate from past trades, not a forecast."""
    if len(trades) < 20:
        return {"available": False, "why": "fewer than 20 closed trades"}
    t = trades.dropna(subset=["r"]).copy()
    span_days = max((t["ts"].max() - t["ts"].min()).days, 1)
    per_year = max(int(round(len(t) / span_days * 365.25)), 1)
    t["month"] = t["ts"].dt.strftime("%Y-%m")
    m = t.groupby("month")["r"].sum().sort_values()
    third = max(len(m) // 3, 1)
    pools = {"base": t["r"].to_numpy(float),
             "upside": t.loc[t["month"].isin(m.index[-third:]), "r"].to_numpy(float),
             "stress": t.loc[t["month"].isin(m.index[:third]), "r"].to_numpy(float)}
    rng = np.random.default_rng(seed)
    sims = int(max(200, min(n_sims, 20_000_000 // per_year)))
    out = {"available": True, "trades_per_year": per_year, "sims": sims, "risk_per_trade_pct": risk_pct * 100,
           "months": int(len(m)), "method": "trades redrawn at random with replacement; one simulated year each",
           "note": "An estimate from past trades, not a forecast. Past results do not predict the next trade."}
    for case, pool in pools.items():
        if len(pool) < 5:
            out[case] = {"available": False, "why": "too few trades in this case"}
            continue
        draw = pool[rng.integers(0, len(pool), size=(sims, per_year))]
        eq = draw.cumsum(axis=1)
        total = eq[:, -1]
        dd = (eq - np.maximum.accumulate(np.maximum(eq, 0), axis=1)).min(axis=1)
        streak = np.zeros(sims, dtype=int)
        cur = np.zeros(sims, dtype=int)
        for j in range(per_year):
            cur = np.where(draw[:, j] < 0, cur + 1, 0)
            streak = np.maximum(streak, cur)
        pct = lambda x, q: round(float(np.percentile(x, q)), 2)  # noqa: E731
        out[case] = {"pool_trades": int(len(pool)), "mean_r": round(float(pool.mean()), 4),
                     "p_positive_year": round(float((total > 0).mean()), 3),
                     "p_plus_10r": round(float((total >= 10).mean()), 3),
                     "year_r": {"p10": pct(total, 10), "p50": pct(total, 50), "p90": pct(total, 90)},
                     "year_pct_at_risk": {"p10": pct(total * risk_pct * 100, 10), "p50": pct(total * risk_pct * 100, 50),
                                          "p90": pct(total * risk_pct * 100, 90)},
                     "worst_dd_r": {"p50": pct(dd, 50), "p10": pct(dd, 10)},
                     "p_dd_worse_than_10r": round(float((dd <= -10).mean()), 3),
                     "longest_losing_streak": {"p50": int(np.percentile(streak, 50)), "p90": int(np.percentile(streak, 90))}}
    return out


def splits(trades: pd.DataFrame, style: str, regime: pd.Series | None = None) -> dict:
    out = {}
    if not len(trades):
        return out
    t = trades.copy()
    t["month"] = t["ts"].dt.strftime("%Y-%m")
    out["by_month"] = {m: {"n": int(len(g)), "sum_r": round(float(g["r"].sum()), 3)} for m, g in t.groupby("month")}
    if style == "day":
        t["hour"] = t["ts"].dt.strftime("%H:00")
        out["by_time_of_day"] = {hh: {"n": int(len(g)), "mean_r": round(float(g["r"].mean()), 3)}
                                 for hh, g in t.groupby("hour")}
    if regime is not None and len(regime):
        rg = regime.reindex(t["ts"].dt.normalize(), method="ffill").to_numpy()
        t["regime"] = [x if isinstance(x, str) else "not in data" for x in rg]
        out["by_regime"] = {k: {"n": int(len(g)), "mean_r": round(float(g["r"].mean()), 3)}
                            for k, g in t.groupby("regime")}
    else:
        out["by_regime"] = "not in data"
    return out


# ----------------------------------------------------------------------------------------- baselines
def random_entries(signals: list[Signal], bars: dict, draws: int, seed: int = 1) -> list[list[Signal]]:
    """`draws` sets of random entries: same count per symbol, random bars, the same stop/target distances
    (as fractions of price), time limit and session rule as the real signals."""
    rng = np.random.default_rng(seed)
    by_sym: dict[str, list[Signal]] = {}
    for s in signals:
        by_sym.setdefault(s.symbol, []).append(s)
    out = []
    for _ in range(draws):
        batch = []
        for sym, ss in by_sym.items():
            b = bars.get(sym)
            if b is None or len(b) < 3:
                continue
            for s in ss:
                i = int(rng.integers(0, len(b) - 2))
                px = float(b["close"].iloc[i])
                f_stop = None if s.stop is None else s.stop / s.price
                f_tgt = None if s.target is None else s.target / s.price
                f_lim = None if s.limit is None else s.limit / s.price
                batch.append(Signal(b.index[i], sym, s.side, px, None if f_stop is None else px * f_stop,
                                    None if f_tgt is None else px * f_tgt, s.max_bars, s.session_exit, "random",
                                    s.adv_usd, limit=None if f_lim is None else px * f_lim, limit_bars=s.limit_bars))
        out.append(batch)
    return out


def shuffle_bars(b: pd.DataFrame, style: str, rng) -> pd.DataFrame:
    """Keep each bar's shape (open gap, high, low, close relative to its open) but shuffle their order: within each
    session for day data, across the series for swing data. Any real sequence edge disappears."""
    if b is None or len(b) < 3:
        return b
    prev = b["close"].shift(1).fillna(b["open"].iloc[0])
    shape = pd.DataFrame({"g": b["open"] / prev, "h": b["high"] / b["open"], "l": b["low"] / b["open"],
                          "c": b["close"] / b["open"]}, index=b.index)
    if style == "day":
        codes = pd.factorize(b.index.normalize())[0]
        order = np.lexsort((rng.random(len(b)), codes))            # shuffle inside each session, sessions kept in order
    else:
        order = rng.permutation(len(b))
    sh = shape.iloc[order].to_numpy()
    c = float(b["open"].iloc[0]) * np.cumprod(sh[:, 0] * sh[:, 3])        # each close = last close x gap x body
    prev_c = np.concatenate([[float(b["open"].iloc[0])], c[:-1]])
    o = prev_c * sh[:, 0]
    h, lo = o * sh[:, 1], o * sh[:, 2]
    out = pd.DataFrame({"open": o, "high": h, "low": lo, "close": c}, index=b.index)
    if "volume" in b:
        out["volume"] = b["volume"].to_numpy()
    return out


# ----------------------------------------------------------------------------------------- walk-forward
def _cut(bars: dict, a, z) -> dict:
    return {s: b[(b.index >= a) & (b.index < z)] for s, b in bars.items()}


def walk_forward(fam: Family, bars: dict, cost: CostModel, folds: int = 4) -> dict:
    """Expanding walk-forward. Fold 0 is training only; each later fold uses the parameters with the best
    realistic mean R on everything before it, chosen without looking at the fold."""
    days = pd.DatetimeIndex(np.unique(np.concatenate([b.index.normalize().unique().to_numpy()
                                                      for b in bars.values() if b is not None and len(b)])))
    edges = [days[int(len(days) * k / (folds + 1))] for k in range(folds + 1)] + [days[-1] + pd.Timedelta(days=1)]
    trial_sh, test_sigs, chosen = [], [], []
    for k in range(1, folds + 1):
        train = _cut(bars, edges[0], edges[k])
        scores = []
        for p in fam.grid:
            tr = trades_frame(fill_all(fam.run(train, p), train, cost))
            st = basic(tr["r"]) if len(tr) else basic(pd.Series(dtype=float))
            scores.append((st["mean_r"] if st["mean_r"] is not None else -9, p, st["sharpe"]))
            if k == folds:
                trial_sh.append(st["sharpe"])
        best = max(scores, key=lambda x: x[0])[1]
        chosen.append({"fold": k, "from": str(edges[k].date()), "to": str((edges[k + 1] - pd.Timedelta(days=1)).date()),
                       "params": best})
        test = _cut(bars, edges[k], edges[k + 1])
        test_sigs += fam.run(test, best)
    return {"signals": test_sigs, "chosen": chosen, "trial_sharpes": trial_sh, "trials": len(fam.grid),
            "oos_from": str(edges[1].date())}


# ----------------------------------------------------------------------------------------- the whole test
def test(fam: Family, bars: dict, cost: CostModel | None = None, folds: int = 4, draws: int = 100,
         shuffles: int = 20, regime: pd.Series | None = None, others: dict | None = None, seed: int = 0,
         prior_trials: list | None = None) -> dict:
    """``prior_trials``: the Sharpes of every variant already tried in the same search (search.py), so the
    deflated Sharpe corrects for all of them, not only this family's own grid."""
    cost = cost or CostModel()
    wf = walk_forward(fam, bars, cost, folds)
    sigs = wf["signals"]
    fills = fill_all(sigs, bars, cost)
    real, ideal = trades_frame(fills, "realistic"), trades_frame(fills, "ideal")
    st_real = basic(real["r"]) if len(real) else basic(pd.Series(dtype=float))
    st_ideal = basic(ideal["r"]) if len(ideal) else basic(pd.Series(dtype=float))
    oos_bars = _cut(bars, pd.Timestamp(wf["oos_from"]), pd.Timestamp.max)

    rand_means = []
    for batch in random_entries(sigs, oos_bars, draws, seed + 1):
        tr = trades_frame(fill_all(batch, oos_bars, cost))
        rand_means.append(float(tr["r"].mean()) if len(tr) else 0.0)
    rng = np.random.default_rng(seed + 2)
    shuf_means = []
    last_params = wf["chosen"][-1]["params"] if wf["chosen"] else {}
    for _ in range(shuffles):
        sb = {s: shuffle_bars(b, fam.style, rng) for s, b in oos_bars.items()}
        tr = trades_frame(fill_all(fam.run(sb, last_params), sb, cost))
        shuf_means.append(float(tr["r"].mean()) if len(tr) else 0.0)

    m = st_real["mean_r"]
    beat_rand = float(np.mean([m > x for x in rand_means])) if m is not None and rand_means else None
    beat_shuf = float(np.mean([m > x for x in shuf_means])) if m is not None and shuf_means else None
    all_trials = list(prior_trials or []) + list(wf["trial_sharpes"])
    dsr = deflated_sharpe(real["r"], all_trials) if len(real) else None
    sp = splits(real, fam.style, regime)
    months = sp.get("by_month") or {}
    pos_months = (sum(1 for v in months.values() if v["sum_r"] > 0) / len(months)) if months else None

    # capacity: the order whose impact is a tenth of the average edge per trade, at the median traded ADV
    advs = [s.adv_usd for s in sigs if s.adv_usd]
    edge_bps = float(real["ret"].mean() * 1e4) if len(real) else 0.0
    cap = capacity_usd(float(np.median(advs)), edge_bps / 10) if advs and edge_bps > 0 else 0.0
    overlap = {}
    for name, other in (others or {}).items():
        a = real.groupby(real["ts"].dt.normalize())["r"].sum()
        b = other.groupby(other["ts"].dt.normalize())["r"].sum()
        j = pd.concat([a, b], axis=1, join="inner")
        overlap[name] = {"shared_days": int(len(j)),
                         "corr": round(float(j.corr().iloc[0, 1]), 3) if len(j) > 2 else None}

    need = BARS["enough_trades"][fam.style]
    checks = {
        "enough_trades": (st_real["n"] >= need, st_real["n"], need),
        "t_stat": ((st_real["t"] or 0) >= BARS["t_stat"], st_real["t"], BARS["t_stat"]),
        "deflated_sharpe": ((dsr or 0) >= BARS["deflated_sharpe"], dsr, BARS["deflated_sharpe"]),
        "beats_random": ((beat_rand or 0) >= BARS["beats_random"], beat_rand, BARS["beats_random"]),
        "beats_shuffled": ((beat_shuf or 0) >= BARS["beats_shuffled"], beat_shuf, BARS["beats_shuffled"]),
        "keeps_edge": (bool(m is not None and st_ideal["mean_r"] and st_ideal["mean_r"] > 0
                            and m >= BARS["keeps_edge"] * st_ideal["mean_r"]),
                       None if m is None or not st_ideal["mean_r"] else round(m / st_ideal["mean_r"], 3),
                       BARS["keeps_edge"]),
        "months_positive": ((pos_months or 0) >= BARS["months_positive"],
                            None if pos_months is None else round(pos_months, 3), BARS["months_positive"]),
        "capacity_usd": (cap >= BARS["capacity_usd"], round(cap), BARS["capacity_usd"]),
    }
    rail = [{"bar": k, "words": BAR_WORDS[k], "pass": bool(v[0]), "value": v[1], "needs": v[2]} for k, v in checks.items()]
    passed = sum(1 for x in rail if x["pass"])
    exits = real["exit_reason"].value_counts().to_dict() if len(real) else {}
    return {
        "family": fam.name, "style": fam.style, "trials": wf["trials"] + len(prior_trials or []),
        "trial_sharpes": wf["trial_sharpes"], "walk_forward": wf["chosen"],
        "oos_from": wf["oos_from"], "realistic": st_real, "ideal": st_ideal,
        "random_baseline": {"draws": len(rand_means), "mean_r_p50": _q(rand_means, 50), "mean_r_p95": _q(rand_means, 95),
                            "beaten_share": None if beat_rand is None else round(beat_rand, 3)},
        "shuffled": {"runs": len(shuf_means), "mean_r_p50": _q(shuf_means, 50), "mean_r_p95": _q(shuf_means, 95),
                     "beaten_share": None if beat_shuf is None else round(beat_shuf, 3)},
        "deflated_sharpe": dsr, "projections": projections(real) if len(real) else {"available": False},
        "monte_carlo": monte_carlo(real) if len(real) else {"available": False, "why": "no closed trades"},
        "splits": sp, "gaps": gap_through_stops(fills), "exits": exits,
        "capacity_usd": round(cap), "overlap": overlap or "no other strategies given",
        "funnel": {"signals": len(sigs), "filled": sum(1 for f in fills if f["status"] in ("closed", "open") and f.get("realistic")),
                   "closed": int(len(real))},
        "costs": cost.describe(), "gate_rail": rail, "passed": passed, "of": len(rail),
        "verdict": "worth paper trading" if passed == len(rail) else f"not good enough yet: passed {passed} of {len(rail)} bars",
        "curve": [{"t": t.isoformat(), "r": round(float(v), 3)} for t, v in zip(real["exit_ts"], real["r"].cumsum())]
        if len(real) else [],
        "fills": fills, "walk_forward_signals": sigs,
    }


def _q(x, p):
    return round(float(np.percentile(x, p)), 4) if len(x) else None
