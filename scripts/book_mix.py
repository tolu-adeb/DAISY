#!/usr/bin/env python
"""A mix of the books we have, measured together (docs/29, "Mix of books"). A diagnostic, registered before it ran.

Toluwani asked whether a mix of books has been tested, and for a Monte Carlo beside it. None of the parts has passed
its own test, so this is not a strategy and nothing here is traded. It answers one question: do these return streams
help each other enough to matter against the 1.2 Sharpe goal?

Streams (monthly, after each stream's own costs, cash in T-bills where a stream holds cash):
  spy        SPY, for comparison
  core       SPY with the volatility-managed overlay v1 at the 1.5x cap, exactly as tested (scripts/overlay_test.py)
  momentum   the 12-1 momentum book alone with the crisis book on, live rules (as audited in docs/25)
  trend_ls   the ETF trend book, long and short, as it ran (scripts/trend_book_test.py)
  orb        the best opening-range variant of batch 1 (orb_quality_retest): each month's total R at 0.5% of equity
             risked a trade, cash in T-bills
  system     everything the live desk runs today, for comparison only (it already holds the momentum book)

Blends: "three" = core + momentum + trend_ls; "four" adds orb (a shorter window, from orb's first month). Each with
equal weights and with equal-risk weights (1 / trailing 24-month volatility, known a month ahead). Rebalanced monthly
at 5 bps of the weight moved. 4 trials, all counted. The holdout (2025-07-01 on) is not read: every part failed its
own test, and reading the holdout for a diagnostic would spend the one honest exam.

Monte Carlo: 5,000 one-year paths drawn from the blend's own months in blocks of 6, the same months for every book,
so the links between books are kept. Three cases for the edge of the books other than the core: as measured, half
(base case: a searched edge is usually overstated), none (stress). An estimate, not a forecast.

    cd ~/abg-next && .venv/bin/python scripts/book_mix.py run        # once; a rerun would be a new trial
Research, not advice. Nothing here places an order.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SPEC = {
    "mix": "book_mix_v1", "kind": "diagnostic", "to": "2025-06-30", "goal_sharpe": 1.2,
    "streams": {"core": {"overlay": "v1", "cap": 1.5}, "momentum": {"book": "xs_momentum", "with": ["crisis_alpha"]},
                "system": {"books": "all"}, "trend_ls": {"book": "etf_trend_v1", "arm": "long_short"},
                "orb": {"variant": "orb_quality_retest", "batch": 1, "risk_per_trade": 0.005}},
    "live_rules": {"regime.vol_high_pct": 0.80},
    "blends": {"three": ["core", "momentum", "trend_ls"], "four": ["core", "momentum", "trend_ls", "orb"]},
    "weights": ["equal", "equal_risk"], "risk_lookback": 24, "risk_min": 12, "rebalance_bps": 5.0,
    "mc": {"paths": 5000, "months": 12, "block": 6, "seed": 11, "cases": {"as_measured": 1.0, "base": 0.5, "stress": 0.0},
           "edge_cut_applies_to": ["momentum", "trend_ls", "orb"]},
    "trials": 4,
}
LABEL = "Book mix fingerprint"


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered(doc: Path | None = None) -> str | None:
    doc = doc or ROOT / "docs" / "29-edge-search.md"
    if not doc.exists():
        return None
    for line in doc.read_text().splitlines():
        if line.strip().startswith(LABEL) and "`" in line:
            return line.split("`")[1]
    return None


# ------------------------------------------------------------------------------------------- pure parts
def to_monthly(daily: pd.Series) -> pd.Series:
    d = daily.dropna()
    m = (1 + d).groupby(d.index.to_period("M")).prod() - 1
    return m


def stats(r: pd.Series, rf: pd.Series) -> dict:
    """Monthly returns to yearly figures. Sharpe is over T-bills. The drawdown is at month ends, so a drop inside a
    month is not seen."""
    r = r.dropna()
    if len(r) < 12:
        return {"months": int(len(r))}
    ex = r - rf.reindex(r.index).fillna(0.0)
    eq = (1 + r).cumprod()
    sd = float(ex.std())
    half = len(r) // 2

    def sh(x):
        return None if len(x) < 6 or x.std() == 0 else round(float(x.mean() / x.std() * math.sqrt(12)), 3)
    return {"from": str(r.index[0]), "to": str(r.index[-1]), "months": int(len(r)),
            "cagr": round(float(eq.iloc[-1] ** (12 / len(r)) - 1), 4), "vol": round(float(r.std() * math.sqrt(12)), 4),
            "sharpe": None if sd == 0 else round(float(ex.mean() / sd * math.sqrt(12)), 3),
            "max_dd": round(float(min(0.0, (eq / np.maximum(1.0, eq.cummax()) - 1).min())), 4),
            "halves_sharpe": [sh(ex.iloc[:half]), sh(ex.iloc[half:])]}


def blend_weights(R: pd.DataFrame, scheme: str, lookback: int = 24, min_months: int = 12) -> pd.DataFrame:
    """The weight of each book for each month, decided from months before it. `equal_risk` is 1 / trailing
    volatility; with fewer than `min_months` of history it is equal weights."""
    n = R.shape[1]
    eq = pd.DataFrame(1.0 / n, index=R.index, columns=R.columns)
    if scheme == "equal":
        return eq
    vol = R.rolling(lookback, min_periods=min_months).std().shift(1)
    inv = 1.0 / vol.where(vol > 0)
    w = inv.div(inv.sum(axis=1), axis=0)
    ok = inv.notna().all(axis=1).to_numpy()
    return pd.DataFrame(np.where(ok[:, None], w.to_numpy(), eq.to_numpy()), index=R.index, columns=R.columns)


def blend_returns(R: pd.DataFrame, W: pd.DataFrame, rebalance_bps: float = 5.0) -> pd.Series:
    """Monthly return of the mix: start-of-month weights times each book's month, less the cost of moving back to
    the next month's weights from where the month's returns left them."""
    gross = (W * R).sum(axis=1)
    drift = (W * (1 + R)).div(1 + gross, axis=0)
    turn = (W.shift(-1) - drift).abs().sum(axis=1).fillna(0.0)
    return gross - turn * rebalance_bps / 1e4


def block_index(n: int, months: int, block: int, paths: int, rng) -> np.ndarray:
    """Month numbers for each path: whole blocks of consecutive months, wrapping at the end of the history."""
    k = math.ceil(months / block)
    starts = rng.integers(0, n, size=(paths, k))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]) % n
    return idx.reshape(paths, k * block)[:, :months]


def path_stats(r: np.ndarray, rf: np.ndarray) -> dict:
    """Per path (rows): the year's return, Sharpe over T-bills and worst month-end drawdown."""
    ex = r - rf
    sd = ex.std(axis=1, ddof=1)
    eq = np.cumprod(1 + r, axis=1)
    peak = np.maximum(1.0, np.maximum.accumulate(eq, axis=1))
    return {"ret": eq[:, -1] - 1, "sharpe": np.where(sd > 0, ex.mean(axis=1) / np.where(sd > 0, sd, 1) * math.sqrt(12), 0.0),
            "dd": (eq / peak - 1).min(axis=1)}


def monte_carlo(R: pd.DataFrame, rf: pd.Series, spy: pd.Series, w_last: pd.Series, mc: dict, goal: float) -> dict:
    """One-year paths for the mix (fixed at its latest weights), each book and SPY, drawn from the same months."""
    R = R.dropna()
    rf_a, spy_a = rf.reindex(R.index).fillna(0.0).to_numpy(), spy.reindex(R.index).to_numpy()
    X = R.to_numpy()
    w = w_last.reindex(R.columns).to_numpy()
    best = max(R.columns, key=lambda c: (stats(R[c], rf).get("sharpe") or -9))
    out = {"best_single_book": best, "months_drawn_from": int(len(R)), "cases": {}}

    def q(x, p):
        return round(float(np.percentile(x, p)), 4)
    for case, mult in mc["cases"].items():
        rng = np.random.default_rng(mc["seed"])                      # the same months for every case
        idx = block_index(len(R), mc["months"], mc["block"], mc["paths"], rng)
        Xc = X.copy()
        for j, c in enumerate(R.columns):
            if c in mc["edge_cut_applies_to"]:
                edge = float((X[:, j] - rf_a).mean())
                Xc[:, j] = X[:, j] - edge * (1 - mult)
        rfp = rf_a[idx]
        mix = path_stats((Xc[idx] * w).sum(axis=2), rfp)
        sp = path_stats(spy_a[idx], rfp)
        one = path_stats(Xc[idx][:, :, list(R.columns).index(best)], rfp)
        row = {"edge_kept": mult,
               "mix": {"sharpe_p5": q(mix["sharpe"], 5), "sharpe_p50": q(mix["sharpe"], 50), "sharpe_p95": q(mix["sharpe"], 95),
                       "ret_p50": q(mix["ret"], 50), "dd_p50": q(mix["dd"], 50), "dd_worst_1_in_20": q(mix["dd"], 5)},
               "spy": {"sharpe_p50": q(sp["sharpe"], 50), "ret_p50": q(sp["ret"], 50), "dd_p50": q(sp["dd"], 50),
                       "dd_worst_1_in_20": q(sp["dd"], 5)},
               "best_book": {"sharpe_p50": q(one["sharpe"], 50), "ret_p50": q(one["ret"], 50), "dd_p50": q(one["dd"], 50)},
               "odds": {"return_beats_spy": round(float((mix["ret"] > sp["ret"]).mean()), 3),
                        "sharpe_beats_spy": round(float((mix["sharpe"] > sp["sharpe"]).mean()), 3),
                        "sharpe_beats_best_book": round(float((mix["sharpe"] > one["sharpe"]).mean()), 3),
                        "smaller_drawdown_than_spy": round(float((mix["dd"] > sp["dd"]).mean()), 3),
                        "sharpe_at_goal": round(float((mix["sharpe"] >= goal).mean()), 3),
                        "losing_year": round(float((mix["ret"] < 0).mean()), 3)}}
        out["cases"][case] = row
    return out


def orb_monthly(card: dict, rf: pd.Series, risk: float, to: str) -> pd.Series:
    """The ORB variant's months from its saved card: total R in the month times the risk a trade, plus T-bills on the
    cash. A month inside its span with no trade earns T-bills only."""
    by = (((card.get("7_full") or card).get("splits") or {}).get("by_month")) or {}
    if not by:
        return pd.Series(dtype=float)
    idx = pd.period_range(min(by), min(max(by), str(pd.Period(to, "M"))), freq="M")
    r = pd.Series([float((by.get(str(p)) or {}).get("sum_r", 0.0)) * risk for p in idx], index=idx)
    return r + rf.reindex(idx).fillna(0.0)


def study(M: dict[str, pd.Series], rf: pd.Series, sp: dict | None = None) -> dict:
    """Everything from the monthly streams: each stream, the correlation matrix, the four blends, the Monte Carlo."""
    sp = sp or SPEC
    to = pd.Period(sp["to"], "M")
    M = {k: v[v.index <= to].dropna() for k, v in M.items() if v is not None and len(v)}
    out = {"spec": sp, "fingerprint": fingerprint(), "kind": "diagnostic: the parts have not passed on their own",
           "missing": [k for k in ("spy", *sp["streams"]) if k not in M], "blends": {}, "streams": {}}
    for name, members in sp["blends"].items():
        if any(m not in M for m in members) or "spy" not in M:
            out["blends"][name] = {"available": False, "why": "not in data: " + ", ".join(m for m in members if m not in M)}
            continue
        R = pd.DataFrame({m: M[m] for m in members}).dropna()
        spy = M["spy"].reindex(R.index)
        b = {"members": members, "window": [str(R.index[0]), str(R.index[-1])], "months": int(len(R)),
             "corr": pd.DataFrame({**{m: R[m] for m in members}, "spy": spy,
                                   **({"system": M["system"].reindex(R.index)} if "system" in M else {})}).corr().round(3).to_dict(),
             "alone": {m: stats(R[m], rf) for m in members}, "spy": stats(spy, rf),
             "system": stats(M["system"].reindex(R.index), rf) if "system" in M else None, "schemes": {}}
        best = max(members, key=lambda m: b["alone"][m].get("sharpe") or -9)
        for scheme in sp["weights"]:
            W = blend_weights(R, scheme, sp["risk_lookback"], sp["risk_min"])
            r = blend_returns(R, W, sp["rebalance_bps"])
            st = stats(r, rf)
            wavg_vol = float((W.mean() * R.std()).sum() * math.sqrt(12))
            b["schemes"][scheme] = {
                **st, "avg_weights": W.mean().round(3).to_dict(), "last_weights": W.iloc[-1].round(3).to_dict(),
                "diversification": round(wavg_vol / st["vol"], 2) if st.get("vol") else None,
                "vs_best_book": {"book": best, "sharpe_gain": round((st.get("sharpe") or 0) - (b["alone"][best].get("sharpe") or 0), 3)},
                "vs_spy": {"sharpe_gain": round((st.get("sharpe") or 0) - (b["spy"].get("sharpe") or 0), 3),
                           "cagr_gap": round((st.get("cagr") or 0) - (b["spy"].get("cagr") or 0), 4),
                           "max_dd_gap": round((st.get("max_dd") or 0) - (b["spy"].get("max_dd") or 0), 4)},
                "goal_gap": round((st.get("sharpe") or 0) - sp["goal_sharpe"], 3),
                "monte_carlo": monte_carlo(R, rf, spy, W.iloc[-1], sp["mc"], sp["goal_sharpe"]),
                "series": r}
        out["blends"][name] = b
    for k, v in M.items():
        out["streams"][k] = stats(v, rf)
    return out


# ------------------------------------------------------------------------------------------- the run
def lab_streams(s, live_rules: dict) -> dict[str, pd.Series]:
    """Daily returns of the whole system and of 12-1 momentum alone, replayed like the docs/25 audit (10 years)."""
    from abg.stocks.config import build_config
    from abg.stocks.research import Lab
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe
    from abg.tradebook.common.config import with_overrides
    store = BarStore.from_settings(s)
    u = Universe.load(store)
    c = copy.deepcopy(build_config(s, u))
    c["non_stock_tickers"] = sorted(set(c.get("non_stock_tickers", [])) | set(u.non_stock()))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        panel = store.panel(u.core(), benchmark=c["benchmark"], start=c.get("panel_start"), min_bars=int(c.get("min_bars", 250)), warn=False)
        last = panel.dates[-1]
        c["start"] = str(max(last - pd.DateOffset(years=10), pd.Timestamp(c.get("start") or panel.dates[0]),
                             panel.dates[0] + pd.DateOffset(years=1)).date())
        c = with_overrides(c, live_rules)
        lab = Lab(c, panel)
        out = {"system": lab.run()["equity"]["equity"].pct_change().dropna()}
        print(json.dumps({"step": "system replay", "seconds": round(lab.seconds)}), file=sys.stderr, flush=True)
        only = {f"books.{o}.enabled": (o in ("xs_momentum", "crisis_alpha")) for o in c["books"]}
        out["momentum"] = lab.run(with_overrides(c, only))["equity"]["equity"].pct_change().dropna()
        print(json.dumps({"step": "momentum replay", "seconds": round(lab.seconds)}), file=sys.stderr, flush=True)
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/book_mix.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"mix": SPEC["mix"], "fingerprint": fingerprint(), "registered": registered()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write '{LABEL}: `{fingerprint()}`' in docs/29 and commit it first")
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "scripts"))
    import overlay_test as OV
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    folder.mkdir(parents=True, exist_ok=True)
    res_file = folder / f"{SPEC['mix']}.json"
    if res_file.exists():
        sys.exit("this mix already ran; a rerun would be a new trial. Register a new version instead")
    tb = OV.tbill(data / "research" / "dtb3.csv")
    close = BarStore.from_settings(s).frame("SPY")["close"].dropna()
    rf_d = tb.reindex(close.index).ffill().fillna(0.0) / 252
    sp1 = OV.SPECS["v1"]
    daily = {"spy": close.pct_change().dropna(),
             "core": OV.sleeve_returns(close, OV.weights(close, SPEC["streams"]["core"]["cap"], sp1["vol_window"], sp1["trend_days"]),
                                       tb, sp1["lag"], sp1["switch_bps"], sp1["spread_pa"]).iloc[sp1["trend_days"] + 252:]}
    tf = folder / "etf_trend_v1_long_short.csv"
    if tf.exists():
        t = pd.read_csv(tf, index_col=0, parse_dates=True)
        daily["trend_ls"] = t.iloc[:, 0].dropna()
    daily.update(lab_streams(s, SPEC["live_rules"]))
    rf_m = to_monthly(rf_d)
    M = {k: to_monthly(v) for k, v in daily.items()}
    card_f = data / "research_bot" / "search" / f"{SPEC['streams']['orb']['variant']}.json"
    if card_f.exists():
        M["orb"] = orb_monthly(json.loads(card_f.read_text()), rf_m, SPEC["streams"]["orb"]["risk_per_trade"], SPEC["to"])
    res = study(M, rf_m)
    pd.DataFrame(M).to_csv(folder / f"{SPEC['mix']}_monthly.csv")           # the streams, for the correlation matrix later
    for b in res["blends"].values():
        for sc in (b.get("schemes") or {}).values():
            sc["series"] = {str(k): round(float(v), 6) for k, v in sc.pop("series").items()}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    slim = copy.deepcopy(res)
    slim.pop("spec", None)
    for b in slim["blends"].values():
        for sc in (b.get("schemes") or {}).values():
            sc.pop("series", None)
    print(json.dumps(slim, default=str))


if __name__ == "__main__":
    main()
