"""Phase 3 strategy audit (docs/25-strategy-audit.md). Run once, on the TEST copy, outside the live pass:

    cd ~/abg-next && nohup .venv/bin/python scripts/strategy_audit.py > ~/phase3_audit.log 2>&1 &

It builds the same back-test panel as the weekly study (the S&P core, the last 10 years plus a year of
warm-up) and, with the study's own machinery (Lab, ablations, walk-forward), measures for each rule book:
look-ahead and survivorship facts, costs, trades by regime, sample size and confidence intervals, how stops
fill, overlap between books, and decay. It then measures the market filter since 2016 and tests each
candidate fix with and without it (full run, in-sample 2016-2020 vs out-of-sample 2021 on, and the anchored
walk-forward). It writes ~/phase3_audit.json and prints a compact summary. Nothing is posted or saved to the
desk. It refuses the live data directory. Every number is computed here.
"""
from __future__ import annotations

import copy
import json
import math
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

SWING = ("trend_pullback", "mean_reversion")
MONTHLY = ("xs_momentum", "dual_momentum")
STOCK_BOOKS = ("trend_pullback", "mean_reversion", "xs_momentum")
SPLIT_YEAR = 2021          # in-sample before, out-of-sample from here (the walk-forward's first test year)

FIXES = {
    "F1_riskoff_half": ("risk-off at half size for trend pullback, mean reversion and 12-1 momentum",
                        {f"books.{b}.regimes.risk_off": 0.5 for b in STOCK_BOOKS}),
    "F2_riskoff_crisis_half": ("risk-off and crisis at half size for the same three books",
                               {**{f"books.{b}.regimes.risk_off": 0.5 for b in STOCK_BOOKS},
                                **{f"books.{b}.regimes.crisis": 0.5 for b in STOCK_BOOKS}}),
    "F3_no_vol_leg": ("regime: drop the volatility test (risk-off only below the 200-day)",
                      {"regime.vol_high_pct": 1.01}),
}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def _f(x, d=4):
    try:
        x = float(x)
        return None if x != x or math.isinf(x) else round(x, d)
    except (TypeError, ValueError):
        return None


def wilson(k: int, n: int, z: float = 1.645) -> tuple:
    if n == 0:
        return (None, None)
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (_f(c - h), _f(c + h))


def r_block(r: pd.Series) -> dict:
    from abg.tradebook.common.metrics import r_stats
    r = pd.Series(r).dropna()
    s = r_stats(r)
    if not s.get("trades"):
        return {"trades": 0}
    w = int((r > 0).sum())
    lo, hi = wilson(w, len(r))
    return {"trades": int(len(r)), "win_rate": _f(w / len(r)), "win_ci90": [lo, hi], "avg_R": _f(s["avg_R"]),
            "avg_R_ci90": [_f(s.get("ci90_low")), _f(s.get("ci90_high"))], "t": _f(s.get("t_stat"), 2),
            "pf": _f(s.get("profit_factor"), 2), "net_R": _f(s.get("net_R"), 1)}


def eq_block(eq: pd.Series, a=None, b=None) -> dict:
    from abg.tradebook.common.metrics import equity_stats
    e = eq
    if a:
        e = e[e.index >= pd.Timestamp(a)]
    if b:
        e = e[e.index <= pd.Timestamp(b)]
    s = equity_stats(e) if len(e) > 2 else {}
    return {"cagr": _f(s.get("cagr")), "sharpe": _f(s.get("sharpe"), 2), "max_dd": _f(s.get("max_drawdown")),
            "total": _f(s.get("total_return"))}


def years_of(eq: pd.Series) -> dict:
    y = eq.resample("YE").last()
    y = pd.concat([eq.iloc[[0]], y]).pct_change().dropna()
    return {int(k.year): _f(v) for k, v in y.items()}


def trade_frame(res: dict, panel) -> pd.DataFrame:
    tr = res["trades"]
    if not len(tr):
        return tr
    tr = tr.copy()
    eq = res["equity"]
    dates = panel.dates
    pos = {d: i for i, d in enumerate(dates)}
    sig = []
    for d in pd.to_datetime(tr["entry_date"]):
        i = pos.get(d)
        sig.append(dates[i - 1] if i else d)
    tr["signal"] = sig
    tr["regime"] = [eq["regime"].get(s, None) for s in sig]
    tr["year"] = pd.to_datetime(tr["entry_date"]).dt.year
    return tr


def summary(res: dict, panel, a_is=None) -> dict:
    eq = res["equity"]
    tr = trade_frame(res, panel)
    sw = tr[tr["book"].isin(SWING)] if len(tr) else tr
    out = {"all": eq_block(eq["equity"]), "is": eq_block(eq["equity"], None, f"{SPLIT_YEAR - 1}-12-31"),
           "oos": eq_block(eq["equity"], f"{SPLIT_YEAR}-01-01"), "years": years_of(eq["equity"]),
           "swing": r_block(sw["R"]) if len(sw) else {"trades": 0},
           "swing_is": r_block(sw[sw["year"] < SPLIT_YEAR]["R"]) if len(sw) else {"trades": 0},
           "swing_oos": r_block(sw[sw["year"] >= SPLIT_YEAR]["R"]) if len(sw) else {"trades": 0},
           "bench": eq_block(eq["benchmark"])}
    if len(sw):
        out["swing_by_regime"] = {str(k): r_block(g["R"]) for k, g in sw.groupby("regime")}
    return out


def holdings_by_day(res: dict, panel) -> dict:
    """book -> DataFrame(date x ticker) of shares held, rebuilt from fills and trades."""
    dates = panel.dates
    out = {}
    f = res["fills"]
    if len(f):
        f = f.copy()
        f["date"] = pd.to_datetime(f["date"])
        for b, g in f.groupby("book"):
            pv = g.pivot_table(index="date", columns="ticker", values="delta", aggfunc="sum").reindex(dates).fillna(0)
            out[b] = pv.cumsum()
    tr = res["trades"]
    if len(tr):
        for b, g in tr.groupby("book"):
            m = pd.DataFrame(0.0, index=dates, columns=sorted(g["ticker"].unique()))
            for t in g.itertuples():
                m.loc[(m.index >= pd.Timestamp(t.entry_date)) & (m.index < pd.Timestamp(t.exit_date)), t.ticker] = t.shares
            out[b] = m if b not in out else out[b].add(m, fill_value=0)
    return out


def main() -> None:
    from abg.config import Settings
    from abg.stocks.research import DEFAULT_GRID, Lab, ablations, walk_forward
    from abg.tradebook.common.config import with_overrides
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe
    from abg.stocks.config import build_config

    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    out_path = Path.home() / "phase3_audit.json"
    t0 = time.time()
    store = BarStore.from_settings(s)
    u = Universe.load(store)
    cfg = build_config(s, u)
    c = copy.deepcopy(cfg)
    c["non_stock_tickers"] = sorted(set(c.get("non_stock_tickers", [])) | set(u.non_stock()))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        caught = []
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            panel = store.panel(u.core(), benchmark=c["benchmark"], start=c.get("panel_start"),
                                min_bars=int(c.get("min_bars", 250)), warn=True)
            caught = [str(x.message)[:160] for x in w]
    last = panel.dates[-1]
    c["start"] = str(max(last - pd.DateOffset(years=10), pd.Timestamp(c.get("start") or panel.dates[0]),
                         panel.dates[0] + pd.DateOffset(years=1)).date())
    st = store.stats()
    cov = store.coverage()
    stale = sorted(t for t in panel.tickers if (getattr(cov.get(t), "last_day", None) or "9") < str((last - pd.Timedelta(days=30)).date()))
    R: dict = {"window": [c["start"], str(last.date())], "panel_names": len(panel.tickers),
               "live_daily_names": len(u.daily()), "core_names": len(u.core()),
               "membership_rows": st.get("membership_rows"), "panel_warnings": caught,
               "names_without_recent_bars": len(stale), "universe": u.describe(),
               "costs": c.get("costs"), "ml": {b: (p.get("ml") or {}).get("enabled") for b, p in c["books"].items()}}
    log("panel", len(panel.tickers), "names", R["window"], "membership rows", R["membership_rows"])

    lab = Lab(c, panel)
    base = lab.run()
    log(f"baseline run {lab.seconds:.0f}s")
    R["baseline"] = summary(base, panel)
    eq = base["equity"]

    # market filter since 2016
    reg = eq[eq.index >= "2016-01-01"]
    lab_share = reg["regime"].value_counts(normalize=True).round(4).to_dict()
    ro = (reg["regime"].isin(["risk_off", "crisis"])).astype(int)
    spells = (ro.diff().fillna(ro.iloc[0]) == 1).sum()
    lens = ro.groupby((ro != ro.shift()).cumsum()).sum()
    lens = lens[lens > 0]
    R["regime_since_2016"] = {"share": {k: _f(v) for k, v in lab_share.items()}, "crisis_share": _f(reg["crisis"].mean()),
                              "riskoff_or_crisis_spells": int(spells), "median_spell": _f(lens.median(), 1),
                              "longest_spell": int(lens.max()) if len(lens) else 0,
                              "by_year": {int(y): _f(g["regime"].isin(["risk_off", "crisis"]).mean())
                                          for y, g in reg.groupby(reg.index.year)}}
    # what SPY did on risk-off days (next-day return), so "missing" those days is priced
    spy = panel.close[c["benchmark"]]
    nxt = spy.pct_change().shift(-1).reindex(reg.index)
    R["regime_since_2016"]["spy_next_day_by_regime"] = {k: {"mean_bp": _f(g.mean() * 1e4, 2), "sd_bp": _f(g.std() * 1e4, 1)}
                                                       for k, g in nxt.groupby(reg["regime"])}

    # per book: alone, by year, decay, sample
    books = {}
    for b in [x for x, p in c["books"].items() if p.get("enabled", True) and x != "crisis_alpha"]:
        ov = {f"books.{o}.enabled": (o in (b, "crisis_alpha")) for o in c["books"]}
        res = lab.run(with_overrides(c, ov))
        e = res["equity"]["equity"]
        tr = trade_frame(res, panel)
        f = res["fills"]
        one = {"alone": eq_block(e), "is": eq_block(e, None, f"{SPLIT_YEAR - 1}-12-31"), "oos": eq_block(e, f"{SPLIT_YEAR}-01-01"),
               "first8": eq_block(e, None, str((last - pd.DateOffset(years=2)).date())),
               "last2": eq_block(e, str((last - pd.DateOffset(years=2)).date())), "years": years_of(e),
               "fills": int((f["book"] == b).sum()) if len(f) else 0}
        if len(f):
            fb = f[f["book"] == b]
            one["fills_per_year"] = {int(k): int(v) for k, v in pd.to_datetime(fb["date"]).dt.year.value_counts().sort_index().items()}
        if b in SWING and len(tr):
            t = tr[tr["book"] == b]
            cut = (last - pd.DateOffset(years=2)).year
            one.update({"R": r_block(t["R"]), "R_first8": r_block(t[t["year"] < cut]["R"]),
                        "R_last2": r_block(t[t["year"] >= cut]["R"]),
                        "trades_per_year": {int(k): int(v) for k, v in t["year"].value_counts().sort_index().items()},
                        "by_regime": {str(k): r_block(g["R"]) for k, g in t.groupby("regime")},
                        "exit_reasons": t["reason"].value_counts().to_dict()})
            # stops: filled at the stop or at a gapped open below it
            st_ = t[t["reason"] == "stop"]
            slip = float(c.get("costs", {}).get("slippage_bps", 5.0)) / 1e4
            gaps = 0
            for x in st_.itertuples():
                op = panel.open[x.ticker].get(pd.Timestamp(x.exit_date))
                if op is not None and op == op and abs(x.exit - op * (1 - slip)) < 1e-6 * max(1, op):
                    gaps += 1
            one["stops"] = {"stop_exits": int(len(st_)), "filled_at_gapped_open": gaps}
        books[b] = one
        log("book", b, f"{lab.seconds:.0f}s")
    R["books"] = books

    # overlap between books in the baseline
    H = holdings_by_day(base, panel)
    held = {b: (h.abs() > 0) for b, h in H.items()}
    allt = sorted(set().union(*[set(h.columns) for h in held.values()])) if held else []
    cnt = None
    for h in held.values():
        x = h.reindex(columns=allt, fill_value=False).astype(int)
        cnt = x if cnt is None else cnt.add(x, fill_value=0)
    if cnt is not None and len(cnt):
        cnt = cnt[cnt.index >= pd.Timestamp(c["start"])]
        R["overlap"] = {"days_with_a_name_in_2plus_books": int((cnt >= 2).any(axis=1).sum()), "days": int(len(cnt)),
                        "name_days_in_2plus_books": int((cnt >= 2).sum().sum()),
                        "name_days_held": int((cnt >= 1).sum().sum())}
        tr = trade_frame(base, panel)
        if len(tr) and "xs_momentum" in held:
            x = held["xs_momentum"]
            hit = sum(1 for t in tr[tr["book"].isin(SWING)].itertuples()
                      if t.ticker in x.columns and bool(x[t.ticker].get(pd.Timestamp(t.signal), False)))
            R["overlap"]["swing_entries_already_held_by_12_1"] = [hit, int(tr["book"].isin(SWING).sum())]

    # crisis alpha on the last days (what the live SPY "BUY" is)
    f = base["fills"]
    if len(f):
        ca = f[(f["book"] == "crisis_alpha")].copy()
        ca["date"] = pd.to_datetime(ca["date"])
        R["crisis_alpha_recent_fills"] = [[str(r.date.date()), r.ticker, _f(r.delta, 1), r.reason]
                                          for r in ca[ca["date"] >= last - pd.Timedelta(days=30)].itertuples()]
        R["crisis_alpha_fills_total"] = int(len(ca))

    # ablations (the weekly study's experiments) incl. a harsher cost case
    abl = ablations(lab)
    x4 = lab.run(with_overrides(c, {"costs.slippage_bps": 4 * float(c.get("costs", {}).get("slippage_bps", 5.0))}))
    R["ablations"] = abl
    R["costs_x4"] = summary(x4, panel)
    log("ablations", f"{lab.seconds:.0f}s")

    # each fix: full run and walk-forward, with and without
    R["fixes"] = {}
    for key, (what, ov) in FIXES.items():
        res = lab.run(with_overrides(c, ov))
        sm = summary(res, panel)
        tr = trade_frame(res, panel)
        if len(tr):
            t = tr[tr["book"].isin(SWING) & tr["regime"].isin(["risk_off", "crisis"])]
            sm["swing_entered_riskoff_or_crisis"] = r_block(t["R"]) if len(t) else {"trades": 0}
        R["fixes"][key] = {"what": what, "overrides": ov, "full": sm}
        log("fix", key, f"{lab.seconds:.0f}s")
    reg_path = str(Path.home() / "phase3_wf_trials.csv")
    R["walk_forward"] = {"baseline": walk_forward(Lab(c, panel), DEFAULT_GRID, first_test_year=SPLIT_YEAR, registry=reg_path)}
    log("wf baseline", f"{time.time() - t0:.0f}s")
    for key, (what, ov) in FIXES.items():
        R["walk_forward"][key] = walk_forward(Lab(with_overrides(c, ov), panel), DEFAULT_GRID,
                                              first_test_year=SPLIT_YEAR, registry=reg_path)
        log("wf", key, f"{time.time() - t0:.0f}s")
    for k, v in R["walk_forward"].items():
        for drop in ("grid", "registry"):
            v.pop(drop, None)
    R["seconds"] = round(time.time() - t0)
    out_path.write_text(json.dumps(R, default=str, indent=1))
    log("wrote", out_path, "in", R["seconds"], "s")
    print_summary(R)


def print_summary(R: dict) -> None:
    j = lambda x: json.dumps(x, default=str, separators=(",", ":"))  # noqa: E731
    print("== data", j({k: R[k] for k in ("window", "panel_names", "core_names", "live_daily_names", "membership_rows",
                                          "names_without_recent_bars", "costs")}))
    print("   panel warnings:", R.get("panel_warnings"))
    print("== baseline", j({k: R["baseline"][k] for k in ("all", "is", "oos", "bench", "swing", "swing_is", "swing_oos")}))
    print("   years", j(R["baseline"]["years"]))
    print("== regime since 2016", j(R["regime_since_2016"]))
    for b, v in R["books"].items():
        print("== book", b, j({k: v.get(k) for k in ("alone", "is", "oos", "first8", "last2", "R", "R_first8", "R_last2",
                                                   "stops", "exit_reasons", "fills")}))
        if v.get("by_regime"):
            print("   by regime", j(v["by_regime"]))
        if v.get("trades_per_year"):
            print("   trades/yr", j(v["trades_per_year"]))
    print("== overlap", j(R.get("overlap")))
    print("== crisis alpha recent", j(R.get("crisis_alpha_recent_fills")))
    print("== ablations", j([{k: a.get(k) for k in ("variant", "cagr", "sharpe", "max_dd", "swing_trades", "swing_avg_R")}
                            for a in R["ablations"]]))
    print("== costs x4", j({k: R["costs_x4"][k] for k in ("all", "swing")}))
    for k, v in R["fixes"].items():
        fu = v["full"]
        print("== fix", k, j({x: fu.get(x) for x in ("all", "is", "oos", "swing", "swing_is", "swing_oos",
                                                     "swing_entered_riskoff_or_crisis")}))
    for k, v in R["walk_forward"].items():
        print("== wf", k, j({x: v.get(x) for x in ("oos", "swing", "positive_years", "skipped")}),
              j([[p.get("year"), p.get("return"), p.get("sharpe"), p.get("trades")] for p in v.get("per_year", [])]))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--print":
        print_summary(json.loads((Path.home() / "phase3_audit.json").read_text()))
    else:
        main()
