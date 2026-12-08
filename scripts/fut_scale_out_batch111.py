"""Batch 111 (docs/29, "Batch 111: scale out of the morning move, and scale in plus out, on NQ"), server runner,
protocol v3.3. Registered first. Asset futures, holding style intraday.

Toluwani (Dec 8 2026): "also start thinking of a scale out rule and a mix of both". Two counted trials, both labelled
"found by scan" (built on the morning follow-through the walk-forward scan confirmed; batches 82-109 saw this data):
  fut_morning_scale_out   batch 84's 10:30 rule (2x) cut into thirds that share its stop: one third takes profit at
                          +0.5% from entry, one third at +1.0%, the last third rides to 15:59 (limit fills one tick
                          through, batch 85's walk2).
  fut_morning_scale_both  batch 111's scale-in (2/3x slices at 10:30, and at 11:30 / 12:00 only if the move since
                          09:30 still points the 10:30 way), each slice split in half: one half takes profit at +0.5%
                          from that slice's entry, the other rides to 15:59; each slice keeps its own stop.
NQ 1 point a side per piece (2x/3x). Report lines as batch 97. Window 2020-01-02 to 2026-03-31.

  cd ~/abg-next && .venv/bin/python scripts/fut_scale_out_batch111.py fetch | fingerprint | run
  python scripts/fut_scale_out_batch111.py selftest        # synthetic minutes, no data, no ledger
Writes research/books/batch111.json ("asset": "futures") and batch111_<name>.csv. Research, not advice.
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
import fut_first30x_batch85 as B85  # noqa: E402  (book_first30 with walk2 targets, unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch111", "protocol": "v3.3", "asset": "futures", "markets": ["NQ"],
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29)", "tick": 0.25,
    "books": {
        "fut_morning_scale_out": {"mkt": "NQ", "first": "10:30", "targets": [0.005, 0.010, None], "notional": 2.0, "hold_style": "intraday",
                                  "variant_of": "batch84 fut_first60_follow with a three-step exit (found by scan)"},
        "fut_morning_scale_both": {"mkt": "NQ", "first": "10:30", "adds": ["11:30", "12:00"], "slice_notional": 2.0 / 3, "targets": [0.005, None],
                                   "hold_style": "intraday", "variant_of": "batch111 fut_morning_scale_in with half of each slice out at +0.5% (found by scan)"},
    },
    "monthly_goals": {"goal_10pct_month": 0.10, "stretch_1_2x_month": 0.20, "size": "up to 2x notional = 0.5 NQ contract per $100k"},
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 482, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["tick"]
MIN = H.MIN
RTH0, RTHX = MIN("09:30"), MIN("15:59")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 111 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- books (imported rules, unchanged)

def one_time(nq: dict, t: str) -> list[dict]:
    """batch 84's book_first30 with only the decision time changed (its SPEC entry copied, then restored)."""
    key = f"_spread_{t}"
    B84.SPEC["books"][key] = {**B84.SPEC["books"]["fut_first60_follow"], "decide": t}
    try:
        return B84.book_first30(nq, key)
    finally:
        del B84.SPEC["books"][key]


def piece(nq: dict, t: str, target: float | None) -> list[dict]:
    """batch 85's book_first30 (= batch 84's rule plus an optional target) at decision time t, 2x notional."""
    key = f"_piece_{t}_{target}"
    p = {k: v for k, v in B84.SPEC["books"]["fut_first60_follow"].items() if k in ("stop_min", "stop_max", "exit", "notional", "hold_style")}
    B85.SPEC["books"][key] = {**p, "decide": t, **({"target": target} if target is not None else {})}
    try:
        return B85.book_first30(nq, key)
    finally:
        del B85.SPEC["books"][key]


def book_series(days: dict, name: str, idx: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series, list[dict]]:
    """Each piece is a 2x trade scaled to its share; gross and cost scale together."""
    p, nq = SPEC["books"][name], days["NQ"]
    g, c, tr = pd.Series(0.0, idx), pd.Series(0.0, idx), []
    if name == "fut_morning_scale_out":
        parts = [(p["first"], tg, 1 / len(p["targets"])) for tg in p["targets"]]
        side = None
    else:
        k = p["slice_notional"] / 2.0 / len(p["targets"])
        parts = [(t, tg, k) for t in [p["first"]] + p["adds"] for tg in p["targets"]]
        side = {x["day"]: x["side"] for x in piece(nq, p["first"], None)}
    for t, tg, k in parts:
        x = [{**y, "book": name, "decide": t, "target": tg, "share": k} for y in piece(nq, t, tg)
             if side is None or t == p["first"] or side.get(y["day"]) == y["side"]]
        gx, cx = F.daily_series(x, idx)
        g, c, tr = g + gx * k, c + cx * k, tr + x
    return g, c, tr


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
        sys.exit("usage: python scripts/fut_scale_out_batch111.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 111 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch111", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch111.json"
    if res_file.exists():
        sys.exit("batch 111 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted(root.glob("NQ_*.csv.gz"))
    prov = RG.provenance(Path(__file__), files + [data / "research" / "dtb3.csv"], base=root.parent)
    cut, st, sf = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["score_from"])
    nq = {k: v for k, v in H.day_arrays(F.load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"])).items() if st <= k < cut}
    if len(nq) < 1500 or max(nq) < pd.Timestamp("2026-03-25"):
        sys.exit(f"only {len(nq)} NQ days: not run, nothing recorded")
    days = {"NQ": nq}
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
        book.dropna().rename("ret").to_csv(folder / f"batch111_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch111", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 111: scale out of the morning move, and scale in plus out (found by scan; asset futures)")
    print(json.dumps({k: res[k] for k in ("asset", "trials_after", "ledger_t_bar", "last_bar", "nq_days")}))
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
    import fut_scale_in_batch109 as B109
    res = {}
    for plant in (False, True):
        nq = _fake(111, 400, plant)
        idx = pd.DatetimeIndex(sorted(nq))
        g84, c84 = F.daily_series(one_time(nq, "10:30"), idx)
        g0, c0 = F.daily_series(piece(nq, "10:30", None), idx)
        assert np.allclose(g84, g0) and np.allclose(c84, c0)                         # no target = batch 84's rule exactly
        assert not any(k.startswith("_piece_") for k in B85.SPEC["books"])
        go, co, to = book_series({"NQ": nq}, "fut_morning_scale_out", idx)
        gb, cb, tb = book_series({"NQ": nq}, "fut_morning_scale_both", idx)
        gi, ci, _ = B109.book_series({"NQ": nq}, "fut_morning_scale_in", idx)
        assert np.allclose(co, c84) and np.allclose(cb, ci)                          # same size in the market, same cost
        hit = [x for x in to if x["exit_kind"] == "target"]
        assert all(abs(x["pts"] / x["entry"] - x["target"]) < 1e-9 for x in hit)
        res[f"plant_{plant}"] = {"out_trades": len(to), "out_targets": len(hit), "out_sharpe": F._sharpe(go), "both_sharpe": F._sharpe(gb),
                                 "rule_sharpe": F._sharpe(g84)}
    print(json.dumps(res, indent=1))
    for k in ("out_sharpe", "both_sharpe"):
        assert (res["plant_True"][k] or 0) > (res["plant_False"][k] or 0) + 0.8, f"{k}: planted effect not found"
    print("selftest ok")


if __name__ == "__main__":
    main()
