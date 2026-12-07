"""Batch 68 (docs/29, "Batch 68: NQ position trades, trend filter and VIX spikes, with a drift control"), server runner, protocol v3.3.
Registered first. Asset futures (shown apart from the stock books).

Toluwani's goal (Dec 7 2026): at least 30 NQ points a trade. Batch 67's dip buy made +35.6 points a trade, but mostly
from NQ's own upward drift. This batch adds the missing check, a random-entry control on points per trade, and tests
two position trades that try to own NQ better than buy and hold rather than trade around it. Data, window (2020-01-02
to 2026-03-31; 2026-04-01 on is the sealed exam), fills, costs (1 point a side, 2x/3x stress), tiers and the
`goal_30pts` report line are batch 66/67's (helpers imported).

Two counted trials:
  fut_trend_50d     Position. Back-adjusted daily marks (15:59 closes chained by same-contract returns; a roll day's
                    return counts as 0 in the signal only). After each close: long NQ if the mark is above its 50-session
                    average, flat otherwise; changes happen at the next 09:30 open. 1x notional. A contract roll while
                    long closes at the old contract's last mark and re-enters at the new contract's next 09:30 open (a
                    round trip charged; the roll night's move is not earned). Daily legs mark-to-market.
  fut_vix_spike_5d  Swing. VIX close (FRED VIXCLS) on a session's date >= 1.25x its previous 20 closes' average: long NQ
                    at the next 09:30 open for 5 sessions, stop 6%, one position at a time, out on a contract roll.
                    1x notional. Daily legs.
Controls (report only, 0 trials): for fut_vix_spike_5d and for batch 67's fut_dip_buy_3d (rebuilt with its registered
rules from scripts/fut_dir_batch67.py), 200 runs of random entry days (same number of entries, same hold and stop, long,
seed 68): the share of runs whose average points per trade the rule beats ("drift control"). fut_trend_50d is compared
with NQ buy and hold directly (Sharpe, return, worst drop, 2022).
Minimum: 200 days in the market, else "not in data".

  cd ~/abg-next && .venv/bin/python scripts/fut_trend_batch68.py fetch | fingerprint | run
  python scripts/fut_trend_batch68.py selftest           # synthetic minutes, no data, no ledger
Writes research/books/batch68.json ("asset": "futures") and batch68_<name>.csv. Research, not advice.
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
import fut_dir_batch67 as B67  # noqa: E402  (dip buy rules for the drift control: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch68", "protocol": "v3.3", "asset": "futures", "market": "NQ",
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped; FRED VIXCLS",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29)", "tick": 0.25,
    "books": {
        "fut_trend_50d": {"ma": 50, "notional": 1.0, "hold_style": "swing"},
        "fut_vix_spike_5d": {"vix_mult": 1.25, "vix_lookback": 20, "hold": 5, "stop": 0.06, "notional": 1.0, "hold_style": "swing"},
    },
    "controls": {"runs": 200, "seed": 68, "books": ["fut_vix_spike_5d", "fut_dip_buy_3d (batch 68 rules)"]},
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0}, "multiplier_usd": {"NQ": 20.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 380, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["tick"]
MIN = H.MIN
RTH0, RTHX = MIN("09:30"), MIN("15:59")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 68 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- helpers (batches 66/67)

walk, rth_hl = B66.walk, B66.rth_hl
VIX: pd.Series | None = None                                          # set by main() from research/vixcls.csv


def stats_plus(trades: list[dict], legs: list[dict]) -> dict:
    return B67.stats_plus(trades, legs)


def load_vix(path: Path) -> pd.Series:
    v = pd.read_csv(path)
    v.columns = ["date", "vix"]
    v["vix"] = pd.to_numeric(v["vix"], errors="coerce")
    return v.dropna().assign(date=lambda x: pd.to_datetime(x["date"])).set_index("date")["vix"].sort_index()


def hold_long(nq: dict, days: list, k: int, hold: int, stop_frac: float, notional: float, name: str):
    """Long from the 09:30 open after signal day k for `hold` sessions (stop, roll). Returns (legs, trade, last index)."""
    cs = SPEC["cost_pts_side"]["NQ"]
    if k + 1 >= len(days):
        return [], None, k
    d0 = days[k + 1]
    a = nq[d0]
    o, _ = F.open_at(a, RTH0, hi=RTH0 + 5)
    if o is None or a["sym"] != nq[days[k]]["sym"]:
        return [], None, k
    stop, ref, kind, last, j, sym, legs = o * (1 - stop_frac), o, "time", None, k + 1, a["sym"], []
    while j < len(days) and j <= k + hold:
        b = nq[days[j]]
        if b["sym"] != sym:
            kind = "roll"
            break
        i0 = int(np.searchsorted(b["mm"], RTH0, side="left")) if j == k + 1 else 0
        w = walk(b, i0, 1, stop, RTHX)
        if w is None:
            break
        x, kd = w
        leg = F._trade(days[j], "NQ", 1, ref, x, notional, name)
        leg["cost"] = notional * cs / o if j == k + 1 else 0.0
        legs.append(leg)
        ref, last = x, days[j]
        if kd == "stop":
            kind = "stop"
            break
        j += 1
    if last is None:
        return [], None, k
    legs[-1]["cost"] += notional * cs / o
    t = F._trade(d0, "NQ", 1, o, ref, notional, name)
    t.update({"exit_kind": kind, "hold_days": days.index(last) - k})
    return legs, t, days.index(last)


def run_signals(nq: dict, days: list, sig: list[int], hold: int, stop: float, notional: float, name: str, overlap: bool = False):
    legs, trades, free = [], [], -1
    for k in sig:
        if k <= free and not overlap:
            continue
        lg, t, last = hold_long(nq, days, k, hold, stop, notional, name)
        if t is None:
            continue
        legs += lg
        trades.append(t)
        free = last
    return legs, trades


# ---------------------------------------------------------------- books

def marks_of(nq: dict, days: list) -> list:
    return [F.close_at(nq[d], RTHX, lo=RTHX - 10) for d in days]


def adjusted(nq: dict, days: list, marks: list) -> np.ndarray:
    """Chained same-contract close-to-close returns (a roll day or a missing mark counts as 0)."""
    r = [0.0]
    for k in range(1, len(days)):
        ok = marks[k] is not None and marks[k - 1] is not None and nq[days[k]]["sym"] == nq[days[k - 1]]["sym"]
        r.append(marks[k] / marks[k - 1] - 1 if ok else 0.0)
    return np.cumprod(1 + np.array(r))


def book_trend(nq: dict) -> tuple[list[dict], list[dict]]:
    p, name = SPEC["books"]["fut_trend_50d"], "fut_trend_50d"
    days = sorted(nq)
    marks = marks_of(nq, days)
    adj = adjusted(nq, days, marks)
    ma = pd.Series(adj).rolling(p["ma"], min_periods=p["ma"]).mean().values
    cs, N = SPEC["cost_pts_side"]["NQ"], p["notional"]
    legs, trades = [], []
    pos, ref, ent, ent_day, sym = 0, None, None, None, None

    def close_trade(day, px, kind):
        t = F._trade(ent_day, "NQ", 1, ent, px, N, name)
        t.update({"exit_kind": kind})
        trades.append(t)

    for k in range(p["ma"], len(days)):
        want = 1 if (marks[k - 1] is not None and adj[k - 1] > ma[k - 1]) else 0      # decided at the previous close
        a, day = nq[days[k]], days[k]
        o, _ = F.open_at(a, RTH0, hi=RTH0 + 5)
        m = marks[k]
        if pos and a["sym"] != sym:                                       # roll: the old position ended at its last mark
            legs[-1]["cost"] += N * cs / ent
            close_trade(day, ref, "roll")
            pos = 0
        if pos and not want:
            if o is None:
                continue
            leg = F._trade(day, "NQ", 1, ref, o, N, name)
            leg["cost"] = N * cs / ent
            legs.append(leg)
            close_trade(day, o, "signal")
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
        close_trade(days[-1], ref, "end")
    return legs, trades


def vix_signals(days: list) -> list[int]:
    p = SPEC["books"]["fut_vix_spike_5d"]
    if VIX is None:
        return []
    v = VIX[VIX.index < pd.Timestamp(SPEC["holdout_from"])]
    base = v.shift(1).rolling(p["vix_lookback"], min_periods=p["vix_lookback"]).mean()
    spike = set(v.index[(v >= p["vix_mult"] * base).values])
    return [k for k, d in enumerate(days) if d.normalize() in spike]


def book_vix(nq: dict) -> tuple[list[dict], list[dict]]:
    p = SPEC["books"]["fut_vix_spike_5d"]
    days = sorted(nq)
    return run_signals(nq, days, vix_signals(days), p["hold"], p["stop"], p["notional"], "fut_vix_spike_5d")


def run_book(nq: dict, name: str) -> tuple[list[dict], list[dict]]:
    return {"fut_trend_50d": book_trend, "fut_vix_spike_5d": book_vix}[name](nq)


def drift_control(nq: dict, real_trades: list[dict], hold: int, stop: float, notional: float, rng) -> dict:
    """Random entry days, same count, same hold/stop, long; share of runs whose mean points per trade the rule beats."""
    days = sorted(nq)
    if not real_trades:
        return {"runs": 0}
    real = float(np.mean([t["pts"] for t in real_trades]))
    n, means = len(real_trades), []
    for _ in range(SPEC["controls"]["runs"]):
        ks = sorted(rng.integers(1, len(days) - hold - 1, size=n))            # uniform over the whole sample
        _, tr = run_signals(nq, days, ks, hold, stop, notional, "control", overlap=True)
        if tr:
            means.append(float(np.mean([t["pts"] for t in tr])))
    return {"runs": len(means), "rule_pts_gross": round(real, 2), "random_median_pts": round(float(np.median(means)), 2),
            "random_p95_pts": round(float(np.percentile(means, 95)), 2), "beats_share": round(float(np.mean([real > x for x in means])), 3),
            "edge_pts_vs_median": round(real - float(np.median(means)), 2)}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_trend_batch68.py fetch | fingerprint | run | selftest")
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
        sys.path.insert(0, str(ROOT))
        from abg.config import Settings
        vf = Path(Settings().data_dir).expanduser().resolve() / "research" / "vixcls.csv"
        if not vf.exists() or load_vix(vf).index[-1] < pd.Timestamp("2026-03-31"):
            import subprocess
            r = subprocess.run(["curl", "-sSfL", "-m", "60", "-o", str(vf), "https://fred.stlouisfed.org/graph/fredgraph.csv?id=VIXCLS"], capture_output=True)
            if r.returncode != 0:
                sys.exit("VIXCLS download failed: nothing run")
        v = load_vix(vf)
        out["VIX"] = {"rows": int(len(v)), "first": str(v.index[0].date()), "last": str(v.index[-1].date())}
        print(json.dumps(out))
        if v.index[-1] < pd.Timestamp("2026-03-31"):
            sys.exit("VIXCLS ends before the sample end: nothing run")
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
        sys.exit(f"not registered: write 'Batch 68 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch68", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch68.json"
    if res_file.exists():
        sys.exit("batch 68 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted(root.glob("NQ_*.csv.gz"))
    vf = data / "research" / "vixcls.csv"
    if not vf.exists():
        sys.exit(f"{vf} missing: run fetch first (nothing recorded)")
    global VIX
    VIX = load_vix(vf)
    prov = RG.provenance(Path(__file__), files + [vf, data / "research" / "dtb3.csv"], base=root.parent)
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
        book.dropna().rename("ret").to_csv(folder / f"batch68_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    rng = np.random.default_rng(SPEC["controls"]["seed"])
    pv = SPEC["books"]["fut_vix_spike_5d"]
    _, vtr = book_vix(nq)
    pd67 = B67.SPEC["books"]["fut_dip_buy_3d"]
    _, dtr = B67.book_dip(nq)
    res["control"] = {"fut_vix_spike_5d": drift_control(nq, vtr, pv["hold"], pv["stop"], pv["notional"], rng),
                      "fut_dip_buy_3d (batch 67)": drift_control(nq, dtr, pd67["hold"], pd67["stop"], pd67["notional"], rng)}
    tr50 = res["results"]["fut_trend_50d"]
    res["control"]["fut_trend_50d vs NQ buy and hold"] = {"sharpe": [tr50.get("recent_wf_sharpe"), bhs.get("sharpe")],
                                                           "cagr": [tr50.get("recent_cagr"), bhs.get("cagr")],
                                                           "worst_drop": [tr50.get("recent_max_dd"), bhs.get("max_dd")],
                                                           "y2022_pct": [res["yearly"]["fut_trend_50d"].get(2022, {}).get("ret_pct"),
                                                                         res["yearly"]["nq_buy_hold"].get(2022, {}).get("ret_pct")]}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch68", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 68: NQ position trades (trend filter, VIX spikes) with a drift control (asset futures)")
    print(json.dumps({k: res[k] for k in ("asset", "trials_after", "ledger_t_bar", "last_bar", "nq_days")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "near_stretch", "min_events_ok", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
        print("CORR " + name + " " + json.dumps(res["corr"][name]))
    print("CONTROL " + json.dumps(res["control"], default=str))
    for name in ("nq_buy_hold", "spy_same_days"):
        print("REFERENCE " + name + " " + json.dumps(res["results"][name], default=str))
    for name, y in res["yearly"].items():
        print("YEARLY " + name + " " + json.dumps(y))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))




# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake(seed: int, ndays: int, plant: bool) -> tuple[dict, pd.Series]:
    """Random-walk minutes with an upward drift. plant=True: the drift switches sign in long regimes (so a 50-day filter
    helps), and VIX spikes are followed by a 5-day rebound. Returns (nq days, VIX closes)."""
    rng = np.random.default_rng(seed)
    out, px, vix, regime, reb = {}, 15000.0, [], 1, 0
    gdays = pd.bdate_range("2020-01-02", periods=ndays)
    for n, gday in enumerate(gdays):
        if plant and n % 120 == 0:
            regime = 1 if (n // 120) % 2 == 0 else -1
        mm = np.arange(-6 * 60, 17 * 60)
        r = rng.normal(0, 2e-4, len(mm)) + (regime * 4e-6 if plant else 1e-6)
        spike = rng.random() < 0.06
        if plant and reb > 0:
            r += 8e-6
            reb -= 1
        c = px * np.exp(np.cumsum(r))
        o = np.r_[px, c[:-1]]
        sym = f"NQ{'HMUZ'[(n // 63) % 4]}{n // 252}"                     # a roll every 63 sessions
        out[gday] = {"mm": mm, "o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": np.ones(len(mm)), "sym": sym}
        px = c[-1]
        vix.append(30.0 if spike else 18.0 + rng.normal(0, 1))
        if spike:
            reb = 5
    return out, pd.Series(vix, index=gdays)


def selftest() -> None:
    global VIX
    res = {}
    for plant in (False, True):
        nq, VIX = _fake(68, 900, plant)
        idx = pd.DatetimeIndex(sorted(nq))
        row = {}
        for name in NAMES:
            legs, tr = run_book(nq, name)
            g, c = F.daily_series(legs, idx)
            row[name] = {"trades": len(tr), "gross_sharpe": F._sharpe(g), "days": stats_plus(tr, legs).get("days_traded")}
            tot = sum(x["cost"] for x in legs)
            want = sum(x["notional"] * 2 * SPEC["cost_pts_side"]["NQ"] / x["entry"] for x in tr)
            assert tr and abs(tot - want) / want < 1e-9, (name, tot, want)
            pl, pt = sum(x["pts"] for x in legs), sum(x["pts"] for x in tr)            # points add up exactly (returns compound)
            assert abs(pl - pt) < 1e-6 * max(1.0, sum(abs(x["pts"]) for x in tr)), (name, pl, pt)
            assert all(t["side"] == 1 for t in tr)
        rng = np.random.default_rng(1)
        pv = SPEC["books"]["fut_vix_spike_5d"]
        row["control_vix"] = drift_control(nq, run_book(nq, "fut_vix_spike_5d")[1], pv["hold"], pv["stop"], pv["notional"], rng)
        res[f"plant_{plant}"] = row
    print(json.dumps(res, indent=1, default=str))
    a_, b_ = res["plant_False"], res["plant_True"]
    for k in NAMES:
        assert (b_[k]["gross_sharpe"] or 0) > (a_[k]["gross_sharpe"] or 0) + 0.8, f"{k}: planted effect not found"
    assert b_["control_vix"]["beats_share"] >= 0.95 and a_["control_vix"]["beats_share"] < 0.95, "drift control does not separate"
    # trend book on a pure uptrend is long almost all the time
    nq, VIX = _fake(5, 400, False)
    legs, tr = book_trend(nq)
    assert len({x["day"] for x in legs}) > 0.5 * (400 - 50)
    print("selftest ok")


if __name__ == "__main__":
    main()
