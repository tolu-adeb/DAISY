"""Batch 89 (docs/29, "Batch 89: the 10:30 rule on ES, and the 10:30 rule mixed with the NQ trend filter"), server runner,
protocol v3.3. Registered first. Asset futures, holding style intraday / swing.

Two counted trials, both labelled variants of books chosen after their results (HINDSIGHT):
  fut_first60_follow_es   batch 84's fut_first60_follow unchanged, on ES (E-mini S&P 500) instead of NQ: does the
                          first-hour lean hold on a second market? ES 0.5 point a side (2x/3x), tick 0.25, 2x notional.
  fut_first60_trend_mix   0.5 x batch 84 fut_first60_follow (NQ, 2x) + 0.5 x batch 68 fut_trend_50d (NQ long above its
                          50-session average, 1x), daily, fixed weights, no rebalancing cost beyond each book's own.
                          The two were near-uncorrelated in their own runs; this asks whether together they reach 1.2.
Each book is its batch function imported unchanged (batch 84 book_first30, batch 68 book_trend). Report lines as batch 87
(points per trade, 30-point goal, average month, goal_10pct_month, stretch_1_2x_month). Window 2020-01-02 to 2026-03-31.

  cd ~/abg-next && .venv/bin/python scripts/fut_es_mix_batch89.py fetch | fingerprint | run
  python scripts/fut_es_mix_batch89.py selftest            # synthetic minutes, no data, no ledger
Writes research/books/batch89.json ("asset": "futures") and batch89_<name>.csv. Research, not advice.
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
import fut_first30v_batch84 as B84  # noqa: E402  (fut_first60_follow, unchanged)
import fut_trend_batch68 as B68  # noqa: E402  (fut_trend_50d, unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch89", "protocol": "v3.3", "asset": "futures", "markets": ["NQ", "ES"],
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29)", "tick": 0.25,
    "books": {
        "fut_first60_follow_es": {"mkt": "ES", "rule": "batch84 fut_first60_follow", "notional": 2.0, "hold_style": "intraday",
                                  "variant_of": "batch84 fut_first60_follow (other market)"},
        "fut_first60_trend_mix": {"mkt": "NQ", "parts": {"batch84 fut_first60_follow": 0.5, "batch68 fut_trend_50d": 0.5}, "hold_style": "swing",
                                  "variant_of": "batch84 fut_first60_follow + batch68 fut_trend_50d"},
    },
    "monthly_goals": {"goal_10pct_month": 0.10, "stretch_1_2x_month": 0.20, "size": "as each part was tested (first-hour 2x, trend 1x notional)"},
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 445, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["tick"]
MIN = H.MIN
RTH0, RTHX = MIN("09:30"), MIN("15:59")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 89 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- books (imported rules, unchanged)

def first60_es(es: dict) -> list[dict]:
    """batch 84's book_first30 on ES minutes; the only change is the market's cost (0.5 point a side) and label."""
    out = []
    for t in B84.book_first30(es, "fut_first60_follow"):
        t.update({"mkt": "ES", "book": "fut_first60_follow_es", "cost": t["notional"] * 2 * SPEC["cost_pts_side"]["ES"] / t["entry"]})
        out.append(t)
    return out


def book_series(days: dict, name: str, idx: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series, list[dict]]:
    """(gross, cost, trades) per session for one book. The mix adds the two parts' daily series at fixed weights."""
    if name == "fut_first60_follow_es":
        tr = first60_es(days["ES"])
        g, c = F.daily_series(tr, idx)
        return g, c, tr
    w = list(SPEC["books"][name]["parts"].values())
    a = B84.book_first30(days["NQ"], "fut_first60_follow")
    legs, b = B68.book_trend(days["NQ"])
    (ga, ca), (gb, cb) = F.daily_series(a, idx), F.daily_series(legs, idx)
    return w[0] * ga + w[1] * gb, w[0] * ca + w[1] * cb, a + b


def stats_plus(trades: list[dict]) -> dict:
    st = F.trade_stats(trades)
    if trades:
        t = pd.DataFrame(trades)
        st["exits"] = {k: int(v) for k, v in t["exit_kind"].value_counts().items()} if "exit_kind" in t else {}
        st["nq_abs_pts_mean"] = round(float(t["pts"].abs().mean()), 1)
        es = t[t["mkt"] == "ES"]
        if len(es):                                                       # 30 NQ points = $600 = 12 ES points
            st["es_pts_per_contract_gross"] = round(float(es["pts"].mean()), 2)
            st["es_pts_per_contract_net"] = round(float(es["pts"].mean() - 2 * SPEC["cost_pts_side"]["ES"]), 2)
        usd = (st["es_pts_per_contract_net"] * SPEC["multiplier_usd"]["ES"] if len(es) else
               st["nq_pts_per_contract_net"] * SPEC["multiplier_usd"]["NQ"] if st.get("nq_pts_per_contract_net") is not None else None)
        st["usd_per_contract_net"] = None if usd is None else round(usd, 2)
        st["goal_30pts"] = bool(usd is not None and usd >= SPEC["pts_goal"] * SPEC["multiplier_usd"]["NQ"])
    return st


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_es_mix_batch89.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    root = F.fut_root()
    if argv[0] == "fetch":                                       # nothing to download: check the copied files only
        out = {}
        for mkt in SPEC["markets"]:
            d = F.load_fut(root, mkt, SPEC["since"], SPEC["holdout_from"])
            d = d[d.index < pd.Timestamp(SPEC["holdout_from"])]
            out[mkt] = {"first": str(d.index[0]), "last": str(d.index[-1]), "globex_days": int(d.groupby("gday").ngroups), "contracts": int(d["symbol"].nunique())}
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
        sys.exit(f"not registered: write 'Batch 89 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch89", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch89.json"
    if res_file.exists():
        sys.exit("batch 89 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted(root.glob("NQ_*.csv.gz")) + sorted(root.glob("ES_*.csv.gz"))
    prov = RG.provenance(Path(__file__), files + [data / "research" / "dtb3.csv"], base=root.parent)
    cut, st, sf = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["score_from"])
    nq = {k: v for k, v in H.day_arrays(F.load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"])).items() if st <= k < cut}
    if len(nq) < 1500 or max(nq) < pd.Timestamp("2026-03-25"):
        sys.exit(f"only {len(nq)} NQ days: not run, nothing recorded")
    es = {k: v for k, v in H.day_arrays(F.load_fut(root, "ES", SPEC["since"], SPEC["holdout_from"])).items() if st <= k < cut}
    if len(es) < 1500 or max(es) < pd.Timestamp("2026-03-25"):
        sys.exit(f"only {len(es)} ES days: not run, nothing recorded")
    days = {"NQ": nq, "ES": es}
    store = BarStore.from_settings(s)
    spy = store.frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= st]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "asset": "futures", "desk": "futures", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "nq_days": len(nq), "es_days": len(es), "results": {}, "trade_stats": {}, "regimes": {}, "yearly": {}, "corr": {},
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
    others = {"spy": spy_ret[spy_ret.index >= sf], "nq": bh}
    nf = folder / SPEC["references"]["noise_ref"]
    if nf.exists():
        others["noise_ref"] = pd.read_csv(nf, index_col=0, parse_dates=True).iloc[:, 0]
    for name in NAMES:
        g, c, trades = book_series(days, name, idx)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ts_ = stats_plus(trades)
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
        pts = ts_.get("nq_pts_per_contract_net")
        mkt = SPEC["books"][name]["mkt"]
        mult = SPEC["multiplier_usd"][mkt]
        if mkt == "ES":
            pts = ts_.get("es_pts_per_contract_net")
        sc["asset"] = "futures"
        sc["futures"] = {"instrument": "ES (E-mini S&P 500), front month" if mkt == "ES" else "NQ (E-mini Nasdaq-100), front month",
                         "contract_multiplier_usd": mult, "points_per_trade": pts,
                         "usd_per_contract_per_trade": ts_.get("usd_per_contract_net"),
                         "cost_per_contract_usd": 2 * SPEC["cost_pts_side"][mkt] * mult, "trades": ts_.get("trades"), "sessions": len(nq),
                         "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"), "benchmark": "NQ buy and hold",
                         "benchmark_sharpe": bhs["sharpe"], "benchmark_cagr": bhs["cagr"],
                         "hold_style": SPEC["books"][name]["hold_style"], "pts_goal": SPEC["pts_goal"], "goal_30pts": ts_.get("goal_30pts"),
                         "points_per_trade_gross": ts_.get("es_pts_per_contract_gross" if mkt == "ES" else "nq_pts_per_contract_gross")}
        mon = (1 + r).groupby(r.index.to_period("M")).prod() - 1
        gm = float((1 + mon).prod() ** (1 / max(len(mon), 1)) - 1)
        G = SPEC["monthly_goals"]
        sc["futures"].update({"avg_month_pct": round(gm * 100, 2), "size": G["size"], "goal_10pct_month": gm >= G["goal_10pct_month"],
                              "stretch_1_2x_month": gm >= G["stretch_1_2x_month"]})
        res["results"][name], res["trade_stats"][name] = sc, ts_
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        res["monthly"][name] = {str(k): round(float(v), 5) for k, v in ((1 + r).groupby(r.index.to_period("M")).prod() - 1).items()}
        book.dropna().rename("ret").to_csv(folder / f"batch89_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch89", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 89: 10:30 rule on ES + 10:30 rule mixed with the NQ trend filter (hindsight; asset futures)")
    print(json.dumps({k: res[k] for k in ("asset", "trials_after", "ledger_t_bar", "last_bar", "nq_days", "es_days")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "near_stretch", "min_events_ok", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
        print("CORR " + name + " " + json.dumps(res["corr"][name]))
    for name in ("nq_buy_hold", "spy_same_days"):
        print("REFERENCE " + name + " " + json.dumps(res["results"][name], default=str))
    for name, y in res["yearly"].items():
        print("YEARLY " + name + " " + json.dumps(y))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))




# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake(seed: int, ndays: int, plant: bool) -> dict:
    """Random-walk minutes 18:00-16:59. plant=True: the first half hour's direction carries on to the close."""
    rng = np.random.default_rng(seed)
    out, px = {}, 20000.0
    for gday in pd.bdate_range("2020-01-02", periods=ndays):
        mm = np.arange(-6 * 60, 17 * 60)
        vol = rng.choice([1.5e-4, 4e-4])
        r = rng.normal(0, vol, len(mm))
        if plant:
            f = r[(mm >= RTH0) & (mm < MIN("10:00"))].sum()
            r[(mm >= MIN("10:00")) & (mm <= RTHX)] += np.sign(f) * vol * 0.15
        c = px * np.exp(np.cumsum(r))
        o = np.r_[px, c[:-1]]
        out[gday] = {"mm": mm, "o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": np.ones(len(mm)), "sym": "NQH1"}
        px = c[-1]
    return out


def selftest() -> None:
    res = {}
    for plant in (False, True):
        nq, es = _fake(89, 500, plant), _fake(189, 500, plant)
        idx = pd.DatetimeIndex(sorted(nq))
        days = {"NQ": nq, "ES": es}
        g, c, tr = book_series(days, "fut_first60_follow_es", idx)
        assert all(t["mkt"] == "ES" and abs(t["cost"] - t["notional"] * 2 * 0.5 / t["entry"]) < 1e-15 for t in tr)
        res[f"es_plant_{plant}"] = {"trades": len(tr), "gross_sharpe": F._sharpe(g)}
        gm, cm, _ = book_series(days, "fut_first60_trend_mix", idx)      # the mix is exactly half of each part
        ga, ca = F.daily_series(B84.book_first30(nq, "fut_first60_follow"), idx)
        gb, cb = F.daily_series(B68.book_trend(nq)[0], idx)
        assert np.allclose(gm, 0.5 * ga + 0.5 * gb) and np.allclose(cm, 0.5 * ca + 0.5 * cb)
    st = stats_plus(tr)
    assert "es_pts_per_contract_net" in st and st["goal_30pts"] == (st["usd_per_contract_net"] >= 600)
    print(json.dumps(res, indent=1))
    assert (res["es_plant_True"]["gross_sharpe"] or 0) > (res["es_plant_False"]["gross_sharpe"] or 0) + 0.8, "planted effect not found"
    print("selftest ok")


if __name__ == "__main__":
    main()
