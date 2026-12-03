"""Long-history check (docs/26-alpha-study.md, next round). Run once, on the TEST copy, outside the live pass:

    cd ~/abg-next && nohup .venv/bin/python scripts/long_history.py > ~/long_history.log 2>&1 &

The Phase 3 audit and the alpha study used Dec 2016 to Dec 2026. The store holds bars back to 1993, so the years
2007 to Nov 2016 were never looked at: they are a fresh holdout for every decision taken on the later window.
This runs the system, its variants (alpha_study VARIANTS plus F3), the "idle cash in SPY" blend and the
pre-registered candidates from 2007, and reports each over: the holdout (2007-01 to 2016-11), the audit window
(2016-12 on), 2008, 2020, 2022, and the whole run. Same costs and the same next-open fills as before.

Survivorship is worse here than in the audit: the panel holds today's S&P members, so names that failed or left
the index before today are missing, and early years look better than they were. Research, not advice.
"""
from __future__ import annotations

import copy
import json
import sys
import time
import warnings
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha_study import F3_OV, VARIANTS, _pct, blends, candidate_returns, engine_curve, stats_block  # noqa: E402
from strategy_audit import _f, log  # noqa: E402

OUT = Path.home() / "long_history.json"
START = "2007-01-03"
SEGMENTS = {"holdout_2007_2016": ("2007-01-01", "2016-11-30"), "audit_window_2016_on": ("2016-12-01", None),
            "y2008": ("2008-01-01", "2008-12-31"), "y2020": ("2020-01-01", "2020-12-31"),
            "y2022": ("2022-01-01", "2022-12-31"), "all": (None, None)}


def seg_stats(ret: pd.Series, spy: pd.Series, cash: pd.Series) -> dict:
    out = {}
    for k, (a, b) in SEGMENTS.items():
        r = ret.dropna()
        if a:
            r = r[r.index >= pd.Timestamp(a)]
        if b:
            r = r[r.index <= pd.Timestamp(b)]
        out[k] = stats_block(r, spy, cash)["all"] if len(r) >= 60 else None
    return out


def main() -> None:
    from abg.config import Settings
    from abg.stocks.config import build_config
    from abg.stocks.research import Lab
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe
    from abg.tradebook.common.config import with_overrides

    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    t0 = time.time()
    store = BarStore.from_settings(s)
    u = Universe.load(store)
    c = copy.deepcopy(build_config(s, u))
    c["non_stock_tickers"] = sorted(set(c.get("non_stock_tickers", [])) | set(u.non_stock()))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        panel = store.panel(u.core(), benchmark=c["benchmark"], start=c.get("panel_start"),
                            min_bars=int(c.get("min_bars", 250)), warn=False)
    start = max(pd.Timestamp(START), panel.dates[0] + pd.DateOffset(years=1))
    c["start"] = str(start.date())
    close = panel.close
    rets = close.pct_change()
    spy = rets[c["benchmark"]]
    cash_sym = next((x for x in ("BIL", "SHY") if x in close.columns and close[x].notna().sum() > 500), None)
    cash = rets[cash_sym].fillna(0) if cash_sym else pd.Series(0.0, index=close.index)
    if cash_sym:                                   # BIL starts in 2007; before its first bar, cash earns 0
        cash = cash.where(close[cash_sym].ffill().notna(), 0.0)
    co = c.get("costs") or {}
    cost = (float(co.get("slippage_bps", 5.0)) + float(co.get("commission_bps", 1.0))) / 1e4
    elig = panel.eligible
    non = set(c["non_stock_tickers"]) | {c["benchmark"]}
    stocks = [t for t in close.columns if t not in non]
    names_by_year = {}
    for y in (2007, 2009, 2012, 2016, 2021, 2026):
        d = close.index[close.index.year == y]
        if len(d):
            d = d[0]
            names_by_year[y] = {"with_bars": int(close.loc[d, stocks].notna().sum()),
                                "eligible": int(elig.loc[d].reindex(stocks).fillna(False).astype(bool).sum())}
    R = {"panel_first_day": str(panel.dates[0].date()), "start": c["start"], "last_day": str(panel.dates[-1].date()),
         "panel_names": len(panel.tickers), "cash_proxy": cash_sym or "not in data (0%)", "names_by_year": names_by_year,
         "segments": SEGMENTS}
    log("panel", R)
    sp = spy[spy.index >= start]
    R["spy"] = seg_stats(sp, spy, cash)

    lab = Lab(c, panel)
    runs = {"baseline": ("the system as configured", {}), "F3_no_vol_leg": ("F3: drop the volatility test", F3_OV),
            **VARIANTS}
    R["engine"] = {}
    for key, (what, ov) in runs.items():
        res = lab.run(with_overrides(c, ov))
        cur = engine_curve(res)
        cur = cur[cur.index >= start]
        e = {"what": what, "system": seg_stats(cur["ret"].fillna(0), spy, cash),
             "avg_gross": _f(cur["gross"].mean(), 3),
             "crisis_share": _f(res["equity"]["crisis"].reindex(cur.index).mean(), 3)}
        e["idle_cash_in_spy"] = seg_stats(blends(cur, spy, cash, cost)["idle_cash_in_spy"], spy, cash)
        R["engine"][key] = e
        log("engine", key, f"{time.time() - t0:.0f}s")

    cands, turnover = candidate_returns(panel, c, start, cash, cost, t0)
    R["candidates"] = {k: {"stats": seg_stats(v, spy, cash), "turnover_per_year": turnover[k]} for k, v in cands.items()}
    R["seconds"] = round(time.time() - t0)
    OUT.write_text(json.dumps(R, default=str, indent=1))
    log("wrote", OUT, "in", R["seconds"], "s")
    print_summary(R)


def print_summary(R: dict) -> None:
    def row(x):
        if not x:
            return "n/a"
        return f"{_pct(x.get('cagr'))} sh {x.get('sharpe')} dd {_pct(x.get('max_dd'))} a {_pct(x.get('alpha_ann'))} t {x.get('alpha_t')}"

    segs = ("holdout_2007_2016", "audit_window_2016_on", "y2008", "y2020", "y2022")
    print("== data", json.dumps({k: R[k] for k in ("panel_first_day", "start", "last_day", "panel_names", "cash_proxy")}))
    print("   names by year", json.dumps(R["names_by_year"], separators=(",", ":")))
    print("== columns: holdout 2007-2016 | 2016-12 on | 2008 | 2020 | 2022")
    print("SPY | " + " | ".join(row(R["spy"].get(k)) for k in segs))
    for k, v in R["engine"].items():
        print(f"{k} g {v['avg_gross']} crisis {v['crisis_share']} | " + " | ".join(row(v["system"].get(x)) for x in segs))
        print(f"{k}+idle_spy | " + " | ".join(row(v["idle_cash_in_spy"].get(x)) for x in segs))
    for k, v in R["candidates"].items():
        print(f"{k} turn {v['turnover_per_year']} | " + " | ".join(row(v["stats"].get(x)) for x in segs))


if __name__ == "__main__":
    if "--print" in sys.argv[1:]:
        print_summary(json.loads(OUT.read_text()))
    else:
        main()
