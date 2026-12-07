"""Batch 84 (docs/29, "Batch 84: variations of the first-half-hour follow"), server runner, protocol v3.3.
Registered first. Asset futures, holding style intraday.

Toluwani (Dec 7 2026, after batch 82): "queue up other variations of this strat". Batch 82's fut_first30_follow (at 10:00
trade the first half hour's direction to the 15:59 close, stop at the other end of the range clipped 0.3%-1.2%, 2x)
made Sharpe 0.51, +6.1 points a trade gross, zero correlation with NQ. All five books here are LABELLED VARIANTS of it,
chosen after its result, each a counted trial. Fills, costs (NQ 1 point a side; 2x/3x), window (2020-01-02 to
2026-03-31) and report lines are batch 82's.

  fut_first15_follow      decide at 09:45 on the first 15 minutes (more of the day's leg still ahead).
  fut_first60_follow      decide at 10:30 on the first hour (a surer direction, less left).
  fut_first30_wide_stop   stop fixed at 1.2% (batch 82 stopped out half its trades).
  fut_first30_strong      only days whose first half hour moved at least 0.4% from the open.
  fut_first30_mix         half the capital in batch 82's rule (1x instead of 2x), half in NQ held long (roll-aware,
                          batch 50's buy and hold): tests whether the uncorrelated rule improves holding NQ.

  cd ~/abg-next && .venv/bin/python scripts/fut_first30v_batch84.py fetch | fingerprint | run
  python scripts/fut_first30v_batch84.py selftest           # synthetic minutes, no data, no ledger
Writes research/books/batch84.json ("asset": "futures") and batch84_<name>.csv. Research, not advice.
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

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch84", "protocol": "v3.3", "asset": "futures", "market": "NQ",
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29)", "tick": 0.25,
    "books": {
        "fut_first15_follow": {"decide": "09:45", "stop_min": 0.003, "stop_max": 0.012, "exit": "15:59", "notional": 2.0, "hold_style": "intraday",
                               "variant_of": "batch82 fut_first30_follow"},
        "fut_first60_follow": {"decide": "10:30", "stop_min": 0.003, "stop_max": 0.012, "exit": "15:59", "notional": 2.0, "hold_style": "intraday",
                               "variant_of": "batch82 fut_first30_follow"},
        "fut_first30_wide_stop": {"decide": "10:00", "stop_min": 0.012, "stop_max": 0.012, "exit": "15:59", "notional": 2.0, "hold_style": "intraday",
                                  "variant_of": "batch82 fut_first30_follow"},
        "fut_first30_strong": {"decide": "10:00", "stop_min": 0.003, "stop_max": 0.012, "exit": "15:59", "notional": 2.0, "hold_style": "intraday",
                               "min_move": 0.004, "variant_of": "batch82 fut_first30_follow"},
        "fut_first30_mix": {"decide": "10:00", "stop_min": 0.003, "stop_max": 0.012, "exit": "15:59", "notional": 1.0, "hold_style": "intraday",
                            "hold_weight": 0.5, "variant_of": "batch82 fut_first30_follow + NQ buy and hold"},
    },
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0}, "multiplier_usd": {"NQ": 20.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 432, "this_batch": 5, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["tick"]
MIN = H.MIN
RTH0, RTHX = MIN("09:30"), MIN("15:59")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 84 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- helpers

def walk(a: dict, i0: int, side: int, stop: float, t_exit: int) -> tuple[float, str] | None:
    """From bar i0 (entry at its open) to the close of the last bar at or before t_exit; stop checked on every bar."""
    mm = a["mm"]
    i1 = int(np.searchsorted(mm, t_exit, side="right")) - 1
    if i1 < i0 or mm[i1] < t_exit - 10:
        return None
    lo, hi, op = a["l"][i0:i1 + 1], a["h"][i0:i1 + 1], a["o"][i0:i1 + 1]
    hit = (lo <= stop) if side > 0 else (hi >= stop)
    if hit.any():
        j = int(np.argmax(hit))
        gapped = (op[j] < stop) if side > 0 else (op[j] > stop)
        return (float(op[j]) if gapped else stop - side * TICK), "stop"
    return float(a["c"][i1]), "time"


def rth_hl(a: dict) -> tuple[float, float] | None:
    m = (a["mm"] >= RTH0) & (a["mm"] <= RTHX)
    if m.sum() < 300:
        return None
    return float(a["h"][m].max()), float(a["l"][m].min())


def _t(day, side, e, x, p, name, kind, hold_min):
    t = F._trade(day, "NQ", side, e, x, p["notional"], name)
    t.update({"exit_kind": kind, "hold_min": hold_min})
    return t


# ---------------------------------------------------------------- books

def first30(a: dict, t: int) -> tuple[float, float, float, float] | None:
    """Open, last close before t, high and low of 09:30 up to t-1."""
    m = (a["mm"] >= RTH0) & (a["mm"] < t)
    if m.sum() < (t - RTH0) - 5:
        return None
    return float(a["o"][m][0]), float(a["c"][m][-1]), float(a["h"][m].max()), float(a["l"][m].min())


def book_first30(nq: dict, name: str) -> list[dict]:
    p = SPEC["books"][name]
    td = MIN(p["decide"])
    out, ranges = [], []
    for day in sorted(nq):
        a = nq[day]
        f = first30(a, td)
        if f is None:
            continue
        o, c, hi, lo = f
        rng_ = (hi - lo) / o
        wide = len(ranges) >= p.get("wide_lookback", 0) and (
            "wide_pctile" not in p or rng_ >= np.quantile(ranges[-p["wide_lookback"]:], p["wide_pctile"]))
        ranges.append(rng_)                                               # today's range joins the history after the test
        side = 1 if c > o else -1 if c < o else 0
        if abs(c / o - 1) < p.get("min_move", 0.0):
            continue
        if not side or not wide:
            continue
        i0 = int(np.searchsorted(a["mm"], td, side="left"))
        if i0 >= len(a["mm"]) or a["mm"][i0] > td + 5:
            continue
        e = float(a["o"][i0])
        dist = min(max(abs(e - (lo if side > 0 else hi)) / e, p["stop_min"]), p["stop_max"])
        w = walk(a, i0, side, e * (1 - side * dist), MIN(p["exit"]))
        if w:
            out.append(_t(day, side, e, w[0], p, name, w[1], None))
    return out


def run_book(nq: dict, name: str) -> tuple[list[dict], list[dict]]:
    t = book_first30(nq, name)
    return t, t


def stats_plus(trades: list[dict]) -> dict:
    st = F.trade_stats(trades)
    if trades:
        t = pd.DataFrame(trades)
        st["exits"] = {k: int(v) for k, v in t["exit_kind"].value_counts().items()} if "exit_kind" in t else {}
        st["nq_abs_pts_mean"] = round(float(t["pts"].abs().mean()), 1)
        net = st.get("nq_pts_per_contract_net")
        st["goal_30pts"] = bool(net is not None and net >= SPEC["pts_goal"])
    return st


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_first30v_batch84.py fetch | fingerprint | run | selftest")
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
        print(json.dumps({"NQ": {"first": str(d.index[0]), "last": str(d.index[-1]), "globex_days": int(len(n)), "contracts": int(d["symbol"].nunique())}}))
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
        sys.exit(f"not registered: write 'Batch 84 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch84", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch84.json"
    if res_file.exists():
        sys.exit("batch 84 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted(root.glob("NQ_*.csv.gz"))
    prov = RG.provenance(Path(__file__), files + [data / "research" / "dtb3.csv"], base=root.parent)
    cut, st, sf = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["score_from"])
    nq = {k: v for k, v in H.day_arrays(F.load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"])).items() if st <= k < cut}
    if len(nq) < 1500 or max(nq) < pd.Timestamp("2026-03-25"):
        sys.exit(f"only {len(nq)} NQ days: not run, nothing recorded")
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
        legs, trades = run_book(nq, name)
        g, c = F.daily_series(legs, idx)
        g = g + SPEC["books"][name].get("hold_weight", 0.0) * bh_raw.reindex(idx).fillna(0.0)      # the mix's NQ half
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
        mult = SPEC["multiplier_usd"]["NQ"]
        sc["asset"] = "futures"
        sc["futures"] = {"instrument": "NQ (E-mini Nasdaq-100), front month", "contract_multiplier_usd": mult, "points_per_trade": pts,
                         "usd_per_contract_per_trade": None if pts is None else round(pts * mult, 2),
                         "cost_per_contract_usd": 2 * SPEC["cost_pts_side"]["NQ"] * mult, "trades": ts_.get("trades"), "sessions": len(nq),
                         "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"), "benchmark": "NQ buy and hold",
                         "benchmark_sharpe": bhs["sharpe"], "benchmark_cagr": bhs["cagr"],
                         "hold_style": SPEC["books"][name]["hold_style"], "pts_goal": SPEC["pts_goal"], "goal_30pts": ts_.get("goal_30pts"),
                         "points_per_trade_gross": ts_.get("nq_pts_per_contract_gross")}
        res["results"][name], res["trade_stats"][name] = sc, ts_
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        res["monthly"][name] = {str(k): round(float(v), 5) for k, v in ((1 + r).groupby(r.index.to_period("M")).prod() - 1).items()}
        book.dropna().rename("ret").to_csv(folder / f"batch84_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch84", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 84: variations of the first-half-hour follow (09:45, 10:30, wide stop, strong days, mix with NQ hold; asset futures)")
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
    a = {"mm": np.array([570, 571, 572, 573]), "o": np.array([100.0, 100, 100, 98]), "h": np.array([100.0, 100.5, 100, 98]),
         "l": np.array([100.0, 99.4, 100, 98]), "c": np.array([100.0, 100, 100, 98])}
    assert walk(a, 0, 1, 99.5, 573) == (99.25, "stop")
    res = {}
    for plant in (False, True):
        nq = _fake(84, 500, plant)
        idx = pd.DatetimeIndex(sorted(nq))
        row = {}
        for name in NAMES:
            legs, tr = run_book(nq, name)
            g, c = F.daily_series(legs, idx)
            row[name] = {"trades": len(tr), "gross_sharpe": F._sharpe(g)}
        res[f"plant_{plant}"] = row
    print(json.dumps(res, indent=1))
    for k in ("fut_first30_wide_stop", "fut_first30_strong", "fut_first30_mix"):                # the plant is a 10:00 carry-on
        assert (res["plant_True"][k]["gross_sharpe"] or 0) > (res["plant_False"][k]["gross_sharpe"] or 0) + 0.8, f"{k}: planted effect not found"
    nq = _fake(84, 500, False)
    n = {k: len(run_book(nq, k)[1]) for k in NAMES}
    assert n["fut_first30_strong"] < n["fut_first30_wide_stop"] and n["fut_first15_follow"] > 400, n
    for t in run_book(nq, "fut_first30_wide_stop")[1]:                                      # fixed 1.2% stop: no stop exit smaller than that
        assert t["exit_kind"] == "time" or abs(t["exit"] / t["entry"] - 1) >= 0.012 - 1e-9
    for t in run_book(nq, "fut_first60_follow")[1]:
        assert t["notional"] == 2.0
    assert all(t["notional"] == 1.0 for t in run_book(nq, "fut_first30_mix")[1])
    print("selftest ok")


if __name__ == "__main__":
    main()
