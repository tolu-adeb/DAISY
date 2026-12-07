"""Batch 70 (docs/29, "Batch 70: is the NQ trend filter broad or lucky?"), server runner, protocol v3.3.
Registered first. Asset futures (shown apart from the stock books).

Batch 68's fut_trend_50d (long NQ while above its 50-session average) was the best NQ rule so far: Sharpe 0.79 against
buy and hold's 0.66, worst drop -22% against -35%, +102 points a trade; below the alpha bar. One parameter on one market
is one sample. This batch tests whether the effect is broad: the same rule on ES, and the 50 changed to 20 and 100 on
NQ. All three are LABELLED VARIANTS of fut_trend_50d (designed after its result) and each counts as a trial. Rules,
fills, costs (NQ 1 point a side, ES 0.5 point a side; 2x/3x stress), window (2020-01-02 to 2026-03-31; the exam from
2026-04-01 stays sealed) and report lines are batch 68's (book logic imported and parameterised by market and length).

Three counted trials:
  fut_trend_50d_es   ES, 50-session average, otherwise identical to fut_trend_50d. Compared with ES buy and hold
                     (roll-aware, built like NQ's).
  fut_trend_20d      NQ, 20-session average.
  fut_trend_100d     NQ, 100-session average.
Reading written first: if all three are within 0.2 Sharpe of 0.79 and keep the smaller worst drop against their buy and
hold, the trend effect is broad (still one family, still below the bar unless it passes); if only 50 on NQ works, its
result was a lucky parameter.
Points line: NQ books report NQ points (goal 30); the ES book reports ES points and the dollar value per contract (ES
$50 a point; 30 NQ points = $600 = 12 ES points), with goal_30pts read in NQ-equivalent dollars.

  cd ~/abg-next && .venv/bin/python scripts/fut_trend2_batch70.py fetch | fingerprint | run
  python scripts/fut_trend2_batch70.py selftest           # synthetic minutes, no data, no ledger
Writes research/books/batch70.json ("asset": "futures") and batch70_<name>.csv. Research, not advice.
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
import fut_trend_batch68 as B68  # noqa: E402  (trend book logic: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch70", "protocol": "v3.3", "asset": "futures", "markets": ["NQ", "ES"],
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29)", "tick": 0.25,
    "books": {
        "fut_trend_50d_es": {"mkt": "ES", "ma": 50, "notional": 1.0, "hold_style": "swing", "variant_of": "batch70 fut_trend_50d"},
        "fut_trend_20d": {"mkt": "NQ", "ma": 20, "notional": 1.0, "hold_style": "swing", "variant_of": "batch70 fut_trend_50d"},
        "fut_trend_100d": {"mkt": "NQ", "ma": 100, "notional": 1.0, "hold_style": "swing", "variant_of": "batch70 fut_trend_50d"},
    },
    "broad_if_within": 0.2,
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "es_buy_hold": {"close": "15:59", "check": "SPY"},
                   "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 393, "this_batch": 3, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["tick"]
MIN = H.MIN
RTH0, RTHX = MIN("09:30"), MIN("15:59")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 70 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- books (batch 70's trend logic, by market and length)

DAYS: dict = {}                                                       # {"NQ": days, "ES": days}, set by main()


def stats_plus(trades: list[dict], legs: list[dict]) -> dict:
    st = B67.stats_plus(trades, legs)
    if trades and trades[0]["mkt"] == "ES":
        t = pd.DataFrame(trades)
        cs = SPEC["cost_pts_side"]["ES"]
        net = float(t["pts"].mean() - 2 * cs)
        usd = net * SPEC["multiplier_usd"]["ES"]
        st.update({"es_pts_per_contract_gross": round(float(t["pts"].mean()), 2), "es_pts_per_contract_net": round(net, 2),
                   "usd_per_contract_net": round(usd, 2), "nq_equiv_pts_net": round(usd / SPEC["multiplier_usd"]["NQ"], 2),
                   "goal_30pts": bool(usd / SPEC["multiplier_usd"]["NQ"] >= SPEC["pts_goal"]), "nq_abs_pts_mean": None})
    return st


def book_trend(days_map: dict, name: str) -> tuple[list[dict], list[dict]]:
    p = SPEC["books"][name]
    mkt = p["mkt"]
    old_spec, old_cost = B68.SPEC["books"].get("fut_trend_50d"), B68.SPEC["cost_pts_side"]
    B68.SPEC["books"]["fut_trend_50d"] = {"ma": p["ma"], "notional": p["notional"], "hold_style": p["hold_style"]}
    B68.SPEC["cost_pts_side"] = {"NQ": SPEC["cost_pts_side"][mkt]}            # the imported book prices one market
    try:
        legs, trades = B68.book_trend(days_map[mkt])
    finally:
        B68.SPEC["books"]["fut_trend_50d"], B68.SPEC["cost_pts_side"] = old_spec, old_cost
    for x in legs + trades:
        x["mkt"], x["book"] = mkt, name
    return legs, trades


def run_book(nq: dict, name: str) -> tuple[list[dict], list[dict]]:
    return book_trend(DAYS, name)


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
        sys.exit("usage: python scripts/fut_trend2_batch70.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 70 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch70", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch70.json"
    if res_file.exists():
        sys.exit("batch 70 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted(root.glob("NQ_*.csv.gz")) + sorted(root.glob("ES_*.csv.gz"))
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
        mkt = SPEC["books"][name]["mkt"]
        pts = ts_.get("nq_pts_per_contract_net") if mkt == "NQ" else ts_.get("es_pts_per_contract_net")
        mult = SPEC["multiplier_usd"][mkt]
        bname, bst, _ = bench[mkt]
        sc["asset"] = "futures"
        sc["futures"] = {"instrument": "NQ (E-mini Nasdaq-100), front month" if mkt == "NQ" else "ES (E-mini S&P 500), front month",
                         "contract_multiplier_usd": mult, "points_per_trade": pts,
                         "usd_per_contract_per_trade": None if pts is None else round(pts * mult, 2),
                         "cost_per_contract_usd": 2 * SPEC["cost_pts_side"][mkt] * mult, "trades": ts_.get("trades"), "sessions": len(DAYS[mkt]),
                         "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"), "benchmark": bname,
                         "benchmark_sharpe": bst["sharpe"], "benchmark_cagr": bst["cagr"],
                         "hold_style": SPEC["books"][name]["hold_style"], "pts_goal": SPEC["pts_goal"], "goal_30pts": ts_.get("goal_30pts"),
                         "points_per_trade_gross": ts_.get("nq_pts_per_contract_gross") if mkt == "NQ" else ts_.get("es_pts_per_contract_gross")}
        res["results"][name], res["trade_stats"][name] = sc, ts_
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        res["monthly"][name] = {str(k): round(float(v), 5) for k, v in ((1 + r).groupby(r.index.to_period("M")).prod() - 1).items()}
        book.dropna().rename("ret").to_csv(folder / f"batch70_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res["control"] = {}
    for name in NAMES:                                                    # broad or lucky: each against 0.79 and its own buy and hold
        mkt = SPEC["books"][name]["mkt"]
        _, bst, bkey = bench[mkt]
        rr = res["results"][name]
        res["control"][name] = {"sharpe": rr.get("recent_wf_sharpe"), "parent_sharpe_nq_50d": 0.79,
                                "within": bool(rr.get("recent_wf_sharpe") is not None and abs(rr["recent_wf_sharpe"] - 0.79) <= SPEC["broad_if_within"]),
                                "vs_buy_hold": {"sharpe": [rr.get("recent_wf_sharpe"), bst.get("sharpe")], "cagr": [rr.get("recent_cagr"), bst.get("cagr")],
                                                "worst_drop": [rr.get("recent_max_dd"), bst.get("max_dd")],
                                                "y2022_pct": [res["yearly"][name].get(2022, {}).get("ret_pct"), res["yearly"][bkey].get(2022, {}).get("ret_pct")]},
                                "smaller_drop": bool((rr.get("recent_max_dd") or -9) > (bst.get("max_dd") or -9))}
    res["control"]["broad"] = all(v["within"] and v["smaller_drop"] for v in res["control"].values() if isinstance(v, dict))
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch70", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 70: is the NQ trend filter broad or lucky (ES 50d, NQ 20d/100d; asset futures)")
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

def _fake(seed: int, ndays: int, plant: bool, px0: float = 15000.0) -> dict:
    """Random-walk minutes; plant=True: the drift switches sign in long regimes (a trend filter helps)."""
    rng = np.random.default_rng(seed)
    out, px, regime = {}, px0, 1
    for n, gday in enumerate(pd.bdate_range("2020-01-02", periods=ndays)):
        if plant and n % 150 == 0:
            regime = 1 if (n // 150) % 2 == 0 else -1
        mm = np.arange(-6 * 60, 17 * 60)
        r = rng.normal(0, 2e-4, len(mm)) + (regime * 4e-6 if plant else 0.0)
        c = px * np.exp(np.cumsum(r))
        o = np.r_[px, c[:-1]]
        out[gday] = {"mm": mm, "o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": np.ones(len(mm)), "sym": f"X{(n // 63) % 4}{n // 252}"}
        px = c[-1]
    return out


def selftest() -> None:
    res = {}
    for plant in (False, True):
        DAYS.update({"NQ": _fake(70, 900, plant), "ES": _fake(71, 900, plant, 4000.0)})
        idx = pd.DatetimeIndex(sorted(DAYS["NQ"]))
        row = {}
        for name in NAMES:
            legs, tr = run_book(None, name)
            mkt = SPEC["books"][name]["mkt"]
            assert tr and all(x["mkt"] == mkt and x["book"] == name for x in legs + tr)
            g, c = F.daily_series(legs, idx)
            want = sum(2 * SPEC["cost_pts_side"][mkt] / t["entry"] for t in tr)
            assert abs(c.sum() - want) / want < 1e-9, (name, c.sum(), want)       # the market's own cost per side
            st = stats_plus(tr, legs)
            row[name] = {"trades": len(tr), "gross_sharpe": F._sharpe(g), "pts": st.get("nq_pts_per_contract_net", st.get("es_pts_per_contract_net"))}
        res[f"plant_{plant}"] = row
    print(json.dumps(res, indent=1))
    for k in NAMES:
        assert (res["plant_True"][k]["gross_sharpe"] or 0) > (res["plant_False"][k]["gross_sharpe"] or 0) + 0.8, f"{k}: planted effect not found"
    # the imported batch 68 book is left unchanged after use
    assert B68.SPEC["books"]["fut_trend_50d"]["ma"] == 50 and B68.SPEC["cost_pts_side"]["NQ"] == 1.0
    print("selftest ok")


if __name__ == "__main__":
    main()
