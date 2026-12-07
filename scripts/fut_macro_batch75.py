"""Batch 75 (docs/29, "Batch 75: rates and the dollar as NQ inputs"), server runner, protocol v3.3.
Registered first. Asset futures (shown apart from the stock books).

Second "new inputs" round (Toluwani's card choice Dec 7 2026). Inputs: the 10-year Treasury yield (FRED DGS10) and the
broad trade-weighted dollar (FRED DTWEXBGS). Both publish late, so the rule is written first: a session's decision at the
previous 15:59 close uses only observations dated at least 4 calendar days (DGS10, published the next business day) or
10 calendar days (DTWEXBGS, published weekly on Mondays for the week before) before that close. The mean is computed on
the series itself, then read with the same lag. Fills, marks, rolls and costs are batch 68's trend book (NQ 1 point a
side; 2x/3x stress); window 2020-01-02 to 2026-03-31 (exam from 2026-04-01 sealed).

Two counted trials (long-only timing of NQ, flat otherwise, changes at the next 09:30 open):
  fut_rates_calm_long    long while the known 10-year yield is below the mean of its last 50 observations.
  fut_dollar_calm_long   long while the known broad dollar index is below the mean of its last 50 observations.
HINDSIGHT NOTE written first: 2022 (rates and the dollar up, NQ -32%) is known, so both rules are expected to look good
in 2022 by construction. The report adds Sharpe without 2022 against NQ hold without 2022, and the correlation with the
50-day price trend filter (batch 68); a rule that only repeats the trend filter or only wins in 2022 is not a new input.

  cd ~/abg-next && .venv/bin/python scripts/fut_macro_batch75.py fetch | fingerprint | run
  python scripts/fut_macro_batch75.py selftest           # synthetic minutes, no data, no ledger
Writes research/books/batch75.json ("asset": "futures") and batch75_<name>.csv. Research, not advice.
"""


from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fut_search_batch48 as F  # noqa: E402  (loader, trade record, statistics: unchanged)
import fut_hours_batch50 as H  # noqa: E402  (minute arrays with high/low/volume, roll-aware buy and hold: unchanged)
import fut_bigmove_batch66 as B66  # noqa: E402  (walk, rth_hl, stats_plus: unchanged)
import fut_dir_batch67 as B67  # noqa: E402  (stats helpers: unchanged)
import fut_trend_batch68 as B68  # noqa: E402  (trend book, reference for correlation only)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch75", "protocol": "v3.3", "asset": "futures", "markets": ["NQ", "ES"],
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped; FRED DGS10, DTWEXBGS",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29)", "tick": 0.25,
    "books": {
        "fut_rates_calm_long": {"series": "dgs10", "fred_id": "DGS10", "lag_days": 4, "n_obs": 50, "notional": 1.0, "hold_style": "swing"},
        "fut_dollar_calm_long": {"series": "dtwexbgs", "fred_id": "DTWEXBGS", "lag_days": 10, "n_obs": 50, "notional": 1.0, "hold_style": "swing"},
    },
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "es_buy_hold": {"close": "15:59", "check": "SPY"},
                   "trend_50d": "batch68 fut_trend_50d rebuilt for correlation only", "noise_ref": "batch48_noise_ref.csv"},
    "hindsight": "2022 known when designed; report Sharpe without 2022",
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 409, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["tick"]
MIN = H.MIN
RTH0, RTHX = MIN("09:30"), MIN("15:59")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 75 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- books

DAYS: dict = {}                                                       # {"NQ": days, "ES": days}, set by main()
MACRO: dict = {}                                                      # {"dgs10": Series, "dtwexbgs": Series}, set by main()


def load_fred(path: Path) -> pd.Series:
    v = pd.read_csv(path)
    v.columns = ["date", "value"]
    v["value"] = pd.to_numeric(v["value"], errors="coerce")
    return v.dropna().assign(date=lambda x: pd.to_datetime(x["date"])).set_index("date")["value"].sort_index()


def known_at(series: pd.Series, days: list, lag_days: int) -> np.ndarray:
    """Value of the series known at each session's close: the last observation dated at least lag_days calendar days before."""
    s = series.sort_index()
    out = np.full(len(days), np.nan)
    pos = np.searchsorted(s.index.values, np.array([np.datetime64(d.normalize() - pd.Timedelta(days=lag_days)) for d in days]), side="right") - 1
    ok = pos >= 0
    out[ok] = s.values[pos[ok]]
    return out


def want_below_mean(series: pd.Series, days: list, lag_days: int, n_obs: int) -> np.ndarray:
    """1 where the known value is below the mean of its last n_obs known observations (computed on the series itself)."""
    s = series.sort_index()
    m = s.rolling(n_obs, min_periods=n_obs).mean()
    v, mv = known_at(s, days, lag_days), known_at(m, days, lag_days)
    return np.where(np.isnan(v) | np.isnan(mv), 0, (v < mv).astype(int))


def book_filter(nq: dict, want_close: np.ndarray, name: str) -> tuple[list[dict], list[dict]]:
    """Long 1x NQ while want_close[k-1] (decided at the previous close) is 1; flat otherwise; changes at the 09:30 open.
    Fills, marks, rolls and costs are batch 68's trend book, with the moving-average test replaced by want_close."""
    days = sorted(nq)
    marks = [F.close_at(nq[d], RTHX, lo=RTHX - 10) for d in days]
    cs, N = SPEC["cost_pts_side"]["NQ"], SPEC["books"][name]["notional"]
    legs, trades = [], []
    pos, ref, ent, ent_day, sym = 0, None, None, None, None

    def close_trade(px, kind):
        t = F._trade(ent_day, "NQ", 1, ent, px, N, name)
        t.update({"exit_kind": kind})
        trades.append(t)

    for k in range(1, len(days)):
        want = 1 if (marks[k - 1] is not None and want_close[k - 1] == 1) else 0
        a, day = nq[days[k]], days[k]
        o, _ = F.open_at(a, RTH0, hi=RTH0 + 5)
        m = marks[k]
        if pos and a["sym"] != sym:                                       # roll: the old position ended at its last mark
            legs[-1]["cost"] += N * cs / ent
            close_trade(ref, "roll")
            pos = 0
        if pos and not want:
            if o is None:
                continue
            leg = F._trade(day, "NQ", 1, ref, o, N, name)
            leg["cost"] = N * cs / ent
            legs.append(leg)
            close_trade(o, "signal")
            pos = 0
            continue
        if not pos and want and o is not None and m is not None:
            pos, ref, ent, ent_day, sym = 1, o, o, day, a["sym"]
            leg = F._trade(day, "NQ", 1, o, m, N, name)
            leg["cost"] = N * cs / o
            legs.append(leg)
            ref = m
            continue
        if pos and m is not None:
            legs.append({**F._trade(day, "NQ", 1, ref, m, N, name), "cost": 0.0})
            ref = m
    if pos:
        legs[-1]["cost"] += N * cs / ent
        close_trade(ref, "end")
    return legs, trades


def run_book(nq: dict, name: str) -> tuple[list[dict], list[dict]]:
    p = SPEC["books"][name]
    nq = DAYS["NQ"]
    days = sorted(nq)
    return book_filter(nq, want_below_mean(MACRO[p["series"]], days, p["lag_days"], p["n_obs"]), name)


def stats_plus(trades: list[dict], legs: list[dict]) -> dict:
    return B67.stats_plus(trades, legs)


def load_all_es(root: Path, start: str, end: str) -> pd.DataFrame:
    """Every outright ES contract, for the roll-aware ES buy and hold (batch 50's NQ loader, for ES)."""
    fs = sorted(root.glob("ES_*.csv.gz"))
    end = min(pd.Timestamp(end), pd.Timestamp(SPEC["never_from"]))
    d = pd.concat([pd.read_csv(f, usecols=["ts_event", "close", "volume", "symbol"]) for f in fs])
    d = d[d["symbol"].astype(str).str.fullmatch(r"ES[FGHJKMNQUVXZ]\d")]
    ts = pd.to_datetime(d["ts_event"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    d = d.drop(columns="ts_event").assign(ts=ts.values)
    d = d[(d.ts >= pd.Timestamp(start) - pd.Timedelta(days=5)) & (d.ts < end - pd.Timedelta(hours=6))]
    d["gday"] = (d.ts + pd.Timedelta(hours=6)).dt.normalize()
    return d


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_macro_batch75.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    root = F.fut_root()
    if argv[0] == "fetch":                                       # nothing to download: check the copied files only
        d = F.load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"])
        d = d[d.index < pd.Timestamp(SPEC["holdout_from"])]
        n = d.groupby("gday").size()
        out = {"NQ": {"first": str(d.index[0]), "last": str(d.index[-1]), "globex_days": int(len(n)), "contracts": int(d["symbol"].nunique())}}
        e = F.load_fut(root, "ES", SPEC["since"], SPEC["holdout_from"])
        e = e[e.index < pd.Timestamp(SPEC["holdout_from"])]
        out["ES"] = {"first": str(e.index[0]), "last": str(e.index[-1]), "globex_days": int(e.groupby("gday").ngroups), "contracts": int(e["symbol"].nunique())}
        sys.path.insert(0, str(ROOT))
        from abg.config import Settings
        rd = Path(Settings().data_dir).expanduser().resolve() / "research"
        import subprocess
        for p in SPEC["books"].values():
            f = rd / f"{p['series']}.csv"
            if not f.exists() or load_fred(f).index[-1] < pd.Timestamp("2026-03-20"):
                r = subprocess.run(["curl", "-sSfL", "-m", "60", "-o", str(f), f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={p['fred_id']}"], capture_output=True)
                if r.returncode != 0:
                    sys.exit(f"{p['fred_id']} download failed: nothing run")
            v = load_fred(f)
            out[p["fred_id"]] = {"rows": int(len(v)), "first": str(v.index[0].date()), "last": str(v.index[-1].date())}
            if v.index[-1] < pd.Timestamp("2026-03-20"):
                print(json.dumps(out))
                sys.exit(f"{p['fred_id']} ends before the sample end: nothing run")
        print(json.dumps(out))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 75 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch75", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch75.json"
    if res_file.exists():
        sys.exit("batch 75 already ran; a rerun would be a new trial. Register a new batch instead")
    for p in SPEC["books"].values():
        f = data / "research" / f"{p['series']}.csv"
        if not f.exists():
            sys.exit(f"{f.name} missing: run the fetch step first; nothing recorded")
        MACRO[p["series"]] = load_fred(f)
    files = sorted(root.glob("NQ_*.csv.gz")) + sorted(root.glob("ES_*.csv.gz")) + [data / "research" / f"{p['series']}.csv" for p in SPEC["books"].values()]
    prov = RG.provenance(Path(__file__), files + [data / "research" / "dtb3.csv"], base=root.parent)
    cut, st, sf = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["score_from"])
    nq = {k: v for k, v in H.day_arrays(F.load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"])).items() if st <= k < cut}
    if len(nq) < 1500 or max(nq) < pd.Timestamp("2026-03-25"):
        sys.exit(f"only {len(nq)} NQ days: not run, nothing recorded")
    es = {k: v for k, v in H.day_arrays(F.load_fut(root, "ES", SPEC["since"], SPEC["holdout_from"])).items() if st <= k < cut}
    if len(es) < 1500 or max(es) < pd.Timestamp("2026-03-25"):
        sys.exit(f"only {len(es)} ES days: not run, nothing recorded")
    DAYS.update({"NQ": nq, "ES": es})
    store = BarStore.from_settings(s)
    spy = store.frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= st]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "asset": "futures", "desk": "futures", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "nq_days": len(nq), "results": {}, "trade_stats": {}, "regimes": {}, "yearly": {}, "corr": {},
           "monthly": {}, "provenance": prov}
    bh_raw = H.buy_hold(H.load_all(root, SPEC["since"], SPEC["holdout_from"]), idx)
    bh = (rf + bh_raw.fillna(0.0))[idx >= sf]
    bhs = F.simple_stats(bh, rf)
    ref = {"missing_days": int(bh_raw[idx >= sf].isna().sum())}
    try:
        qqq = store.frame("QQQ")["close"].sort_index().pct_change(fill_method=None).reindex(bh.index)
        ref.update({"qqq_corr": round(float(bh.corr(qqq)), 3), "qqq": F.simple_stats(qqq.fillna(0.0), rf),
                    "yearly_gap_pct": {int(y): round(float((((1 + x).prod() - (1 + qqq[x.index].fillna(0.0)).prod())) * 100), 2) for y, x in bh.groupby(bh.index.year)}})
    except Exception as e:  # noqa: BLE001
        ref["qqq"] = f"not in data ({type(e).__name__})"
    res["results"]["nq_buy_hold"] = {**bhs, "reference": True, "check": ref}
    res["yearly"]["nq_buy_hold"] = F.yearly(bh)
    ebh_raw = H.buy_hold(load_all_es(root, SPEC["since"], SPEC["holdout_from"]), idx)
    ebh = (rf + ebh_raw.fillna(0.0))[idx >= sf]
    ebhs = F.simple_stats(ebh, rf)
    res["results"]["es_buy_hold"] = {**ebhs, "reference": True, "check": {"missing_days": int(ebh_raw[idx >= sf].isna().sum()),
                                                                           "spy_corr": round(float(ebh.corr(spy_ret.reindex(ebh.index))), 3)}}
    res["yearly"]["es_buy_hold"] = F.yearly(ebh)
    bench = {"NQ": ("NQ buy and hold", bhs, "nq_buy_hold"), "ES": ("ES buy and hold", ebhs, "es_buy_hold")}
    others = {"spy": spy_ret[spy_ret.index >= sf], "nq": bh}
    tl, _tt = B68.book_trend(nq)
    tg, tc = F.daily_series(tl, idx)
    others["trend_50d"] = (rf + tg - tc)[idx >= sf]
    nf = folder / SPEC["references"]["noise_ref"]
    if nf.exists():
        others["noise_ref"] = pd.read_csv(nf, index_col=0, parse_dates=True).iloc[:, 0]
    for name in NAMES:
        legs, trades = run_book(nq, name)
        g, c = F.daily_series(legs, idx)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ts_ = stats_plus(trades, legs)
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe_before_costs": F._sharpe(g[g.index >= sf])})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(name, stt)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        sc["stretch_2_0"], sc["near_stretch"] = rs >= 2.0, rs >= 1.8
        sc["min_events_ok"] = ts_.get("days_traded", 0) >= SPEC["min_days"]
        if not sc["min_events_ok"]:
            sc["tier_v33"] = "not in data"
        res["corr"][name] = {k: round(float(r.corr(v.reindex(r.index))), 3) for k, v in others.items()}
        mkt = "NQ"
        pts = ts_.get("nq_pts_per_contract_net")
        mult = SPEC["multiplier_usd"][mkt]
        bname, bst, _ = bench[mkt]
        sc["asset"] = "futures"
        sc["futures"] = {"instrument": "NQ (E-mini Nasdaq-100), front month",
                         "contract_multiplier_usd": mult, "points_per_trade": pts,
                         "usd_per_contract_per_trade": None if pts is None else round(pts * mult, 2),
                         "cost_per_contract_usd": 2 * SPEC["cost_pts_side"][mkt] * mult, "trades": ts_.get("trades"), "sessions": len(DAYS[mkt]),
                         "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"), "benchmark": bname,
                         "benchmark_sharpe": bst["sharpe"], "benchmark_cagr": bst["cagr"],
                         "hold_style": SPEC["books"][name]["hold_style"], "pts_goal": SPEC["pts_goal"], "goal_30pts": ts_.get("goal_30pts"),
                         "points_per_trade_gross": ts_.get("nq_pts_per_contract_gross")}
        res["results"][name], res["trade_stats"][name] = sc, ts_
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        res["monthly"][name] = {str(k): round(float(v), 5) for k, v in ((1 + r).groupby(r.index.to_period("M")).prod() - 1).items()}
        book.dropna().rename("ret").to_csv(folder / f"batch75_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res["control"] = {}
    bh_x = bh[bh.index.year != 2022]
    for name in NAMES:                                                    # hindsight check: without 2022, and time in market
        r = pd.read_csv(folder / f"batch75_{name}.csv", index_col=0, parse_dates=True)["ret"]
        r = r[r.index >= sf]
        rx = r[r.index.year != 2022]
        days_in = res["trade_stats"][name].get("days_in_market", 0)
        res["control"][name] = {"sharpe_ex_2022": F.simple_stats(rx, rf)["sharpe"], "nq_hold_sharpe_ex_2022": F.simple_stats(bh_x, rf)["sharpe"],
                                "y2022_pct": [res["yearly"][name].get(2022, {}).get("ret_pct"), res["yearly"]["nq_buy_hold"].get(2022, {}).get("ret_pct")],
                                "time_in_market": round(days_in / max(len(nq), 1), 3), "corr_trend_50d": res["corr"][name].get("trend_50d")}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch75", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 75: rates and dollar as NQ inputs (DGS10 / DTWEXBGS below their 50-obs mean, lagged; asset futures)")
    print(json.dumps({k: res[k] for k in ("asset", "trials_after", "ledger_t_bar", "last_bar", "nq_days")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "near_stretch", "min_events_ok", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
        print("CORR " + name + " " + json.dumps(res["corr"][name]))
    print("CONTROL " + json.dumps(res["control"], default=str))
    for name in ("nq_buy_hold", "es_buy_hold", "spy_same_days"):
        print("REFERENCE " + name + " " + json.dumps(res["results"][name], default=str))
    for name, y in res["yearly"].items():
        print("YEARLY " + name + " " + json.dumps(y))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))




# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake(seed: int, ndays: int, macro: np.ndarray | None, px0: float = 15000.0) -> dict:
    """Random-walk minutes; with macro given, NQ drifts down on days the macro series is above its mean (planted)."""
    rng = np.random.default_rng(seed)
    out, px = {}, px0
    for n, gday in enumerate(pd.bdate_range("2020-01-02", periods=ndays)):
        mm = np.arange(-6 * 60, 17 * 60)
        r = rng.normal(0, 2e-4, len(mm)) + (-6e-6 if macro is not None and macro[n] else 3e-6 if macro is not None else 0.0)
        c = px * np.exp(np.cumsum(r))
        o = np.r_[px, c[:-1]]
        out[gday] = {"mm": mm, "o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": np.ones(len(mm)), "sym": f"X{(n // 63) % 4}{n // 252}"}
        px = c[-1]
    return out


def selftest() -> None:
    days = list(pd.bdate_range("2020-01-02", periods=900))
    # lag rule: a value dated on the session itself (or within the lag) is never used
    s = pd.Series(np.arange(len(days), dtype=float), index=pd.DatetimeIndex(days))
    k = known_at(s, days, 4)
    assert all(np.isnan(k[i]) or days[int(k[i])] <= days[i] - pd.Timedelta(days=4) for i in range(len(days)))
    assert days[int(k[100])] > days[100] - pd.Timedelta(days=7)               # and it is the latest allowed one
    rng = np.random.default_rng(5)
    level = np.repeat(rng.choice([0.0, 2.0], size=len(days) // 60 + 1), 60)[:len(days)] + rng.normal(0, 0.05, len(days))
    macro = pd.Series(level, index=pd.DatetimeIndex(days))
    above = (macro >= macro.rolling(50, min_periods=50).mean()).values
    res = {}
    for plant in (False, True):
        DAYS["NQ"] = _fake(75, 900, above if plant else None)
        DAYS["ES"] = DAYS["NQ"]
        MACRO.update({"dgs10": macro, "dtwexbgs": macro})
        idx = pd.DatetimeIndex(sorted(DAYS["NQ"]))
        row = {}
        for name in NAMES:
            legs, tr = run_book(None, name)
            assert tr and all(x["mkt"] == "NQ" for x in legs)
            g, c = F.daily_series(legs, idx)
            want = sum(2 * SPEC["cost_pts_side"]["NQ"] / t["entry"] for t in tr)
            assert abs(c.sum() - want) / want < 1e-9, (name, c.sum(), want)
            assert abs(sum(x["pts"] for x in legs) - sum(t["pts"] for t in tr)) < 1e-6        # legs add up to the trades
            row[name] = {"trades": len(tr), "gross_sharpe": F._sharpe(g)}
        res[f"plant_{plant}"] = row
    print(json.dumps(res, indent=1))
    for n_ in NAMES:
        assert (res["plant_True"][n_]["gross_sharpe"] or 0) > (res["plant_False"][n_]["gross_sharpe"] or 0) + 0.8, f"{n_}: planted effect not found"
    print("selftest ok")


if __name__ == "__main__":
    main()
