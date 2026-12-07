"""Batch 67 (docs/29, "Batch 67: NQ entries with a directional reason, aimed at 30+ points"), server runner, protocol v3.3.
Registered first. Asset futures (shown apart from the stock books).

Toluwani's goal (Dec 7 2026): at least 30 NQ points a trade. Batch 66 showed holds of hours or days make moves of 50-270
points, so the 2-point cost is small, but its entries were close to a coin flip on direction. This round tests four
entries with a stated reason for direction. Same data, window, fills, costs and report lines as batch 66 (its helpers
are imported: walk, rth_hl, stats_plus; points goal line `goal_30pts`, report only).

Data: NQ front-month 1-minute bars, 2020-01-02 to 2026-03-31 (futures search window); 2026-04-01 on is the sealed exam.

Four counted trials:
  fut_dip_buy_3d        Swing. Session return (15:59 close / previous 15:59 close - 1, same contract) <= -2.0%: long at
                        the next 09:30 open, out at the 3rd session's 15:59 close; stop 4% from entry; one position at
                        a time; a contract roll ends it at the old contract's last mark. Daily legs mark-to-market.
                        (Reason: sharp index selloffs have mostly been bought within days in 2020-26.)
  fut_true_gap_go       Intraday. LABELLED VARIANT of batch 66's fut_gap_go (picked after its result): the 09:30 open is
                        >= 0.5% from the previous 15:59 close AND beyond the previous RTH high (up) or low (down), and
                        the 10:00 close confirms (beyond the 09:30 open in the gap's direction): follow from the 10:00
                        open to 15:59; stop at the previous 15:59 close, clipped to 0.4%-1.2% from entry.
  fut_trend_day_pm      Intraday. At 12:00 NQ is >= 0.8% from the 09:30 open AND the 11:00-11:59 hour moved the same way
                        (11:59 close vs 11:00 open): follow from the 12:00 open to 15:59, stop 0.6%. The daily return's
                        correlation with batch 48's noise_ref is reported (>= 0.7 = "same edge as Cervo's").
  fut_selloff_overnight Overnight. RTH return (15:59 close / 09:30 open - 1) <= -1.0%: long from that 15:59 close to the
                        next globex day's 09:29 close, same contract, no stop. (Reason: the overnight rebound after a
                        hard cash-session selloff; batch 50's unconditional overnight hold was 0.37.)
  costs                 NQ 1 point a side per contract (2 points round trip), stress 2x/3x. T-bills on cash. 2x notional
                        intraday and overnight, 1x swing.
Minimum: 200 days in the market (entry days for one-day trades; every held day for the swing book), else "not in data".

  cd ~/abg-next && .venv/bin/python scripts/fut_dir_batch67.py fetch | fingerprint | run
  python scripts/fut_dir_batch67.py selftest           # synthetic minutes, no data, no ledger
Writes research/books/batch67.json ("asset": "futures") and batch67_<name>.csv. Research, not advice.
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

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch67", "protocol": "v3.3", "asset": "futures", "market": "NQ",
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29)", "tick": 0.25,
    "books": {
        "fut_dip_buy_3d": {"drop": -0.02, "hold": 3, "stop": 0.04, "notional": 1.0, "hold_style": "swing"},
        "fut_true_gap_go": {"min_gap": 0.005, "confirm": "10:00", "stop_min": 0.004, "stop_max": 0.012, "exit": "15:59", "notional": 2.0,
                            "hold_style": "intraday", "variant_of": "batch67 fut_gap_go"},
        "fut_trend_day_pm": {"at": "12:00", "min_move": 0.008, "hour": ["11:00", "11:59"], "stop": 0.006, "exit": "15:59", "notional": 2.0,
                             "hold_style": "intraday", "same_edge_corr": 0.7},
        "fut_selloff_overnight": {"rth_drop": -0.010, "exit": "09:29", "notional": 2.0, "hold_style": "overnight"},
    },
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0}, "multiplier_usd": {"NQ": 20.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 373, "this_batch": 4, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["tick"]
MIN = H.MIN
RTH0, RTHX = MIN("09:30"), MIN("15:59")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 67 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- helpers (batch 67's)

walk, rth_hl = B66.walk, B66.rth_hl


def _t(day, side, e, x, p, name, kind):
    t = F._trade(day, "NQ", side, e, x, p["notional"], name)
    t["exit_kind"] = kind
    return t


def stats_plus(trades: list[dict], legs: list[dict] | None = None) -> dict:
    st = B66.stats_plus(trades)
    if legs is not None and trades:
        st["days_in_market"] = int(pd.Series([x["day"] for x in legs]).nunique())
        st["days_traded"] = st["days_in_market"]                      # swing: every held day counts (written in the rules)
    return st


# ---------------------------------------------------------------- books

def book_dip(nq: dict) -> tuple[list[dict], list[dict]]:
    p, name = SPEC["books"]["fut_dip_buy_3d"], "fut_dip_buy_3d"
    days = sorted(nq)
    marks = {d: F.close_at(nq[d], RTHX, lo=RTHX - 10) for d in days}
    cs = SPEC["cost_pts_side"]["NQ"]
    legs, trades, k = [], [], 1
    while k < len(days) - 1:
        a0, a1 = nq[days[k - 1]], nq[days[k]]
        m0, m1 = marks[days[k - 1]], marks[days[k]]
        if m0 is None or m1 is None or a0["sym"] != a1["sym"] or m1 / m0 - 1 > p["drop"]:
            k += 1
            continue
        d0 = days[k + 1]
        a = nq[d0]
        o, _ = F.open_at(a, RTH0, hi=RTH0 + 5)
        if o is None or a["sym"] != a1["sym"]:
            k += 1
            continue
        stop, ref, kind, last, j, sym = o * (1 - p["stop"]), o, "time", None, k + 1, a["sym"]
        while j < len(days) and j <= k + p["hold"]:
            b = nq[days[j]]
            if b["sym"] != sym:
                kind = "roll"
                break
            i0 = int(np.searchsorted(b["mm"], RTH0, side="left")) if j == k + 1 else 0
            w = walk(b, i0, 1, stop, RTHX)
            if w is None:
                break
            x, kd = w
            leg = F._trade(days[j], "NQ", 1, ref, x, p["notional"], name)
            leg["cost"] = p["notional"] * cs / o if j == k + 1 else 0.0
            legs.append(leg)
            ref, last = x, days[j]
            if kd == "stop":
                kind = "stop"
                break
            j += 1
        if last is None:
            k += 1
            continue
        legs[-1]["cost"] += p["notional"] * cs / o
        t = F._trade(d0, "NQ", 1, o, ref, p["notional"], name)
        t.update({"exit_kind": kind, "hold_days": days.index(last) - k})
        trades.append(t)
        k = days.index(last) + 1
    return legs, trades


def book_true_gap(nq: dict) -> list[dict]:
    p, name = SPEC["books"]["fut_true_gap_go"], "fut_true_gap_go"
    out, days = [], sorted(nq)
    tc = MIN(p["confirm"])
    for k, day in enumerate(days[1:], 1):
        a, b = nq[day], nq[days[k - 1]]
        if a["sym"] != b["sym"]:
            continue
        prev, hl = F.close_at(b, RTHX, lo=RTHX - 10), rth_hl(b)
        o, _ = F.open_at(a, RTH0, hi=RTH0 + 5)
        c10 = F.close_at(a, tc - 1, lo=tc - 10)
        if prev is None or hl is None or o is None or c10 is None:
            continue
        gap = o / prev - 1
        side = 1 if gap > 0 else -1
        if abs(gap) < p["min_gap"] or not ((side > 0 and o > hl[0]) or (side < 0 and o < hl[1])) or side * (c10 - o) <= 0:
            continue
        i0 = int(np.searchsorted(a["mm"], tc, side="left"))
        if i0 >= len(a["mm"]) or a["mm"][i0] > tc + 5:
            continue
        e = float(a["o"][i0])
        dist = min(max(abs(e - prev), p["stop_min"] * e), p["stop_max"] * e)
        w = walk(a, i0, side, e - side * dist, MIN(p["exit"]))
        if w:
            out.append(_t(day, side, e, w[0], p, name, w[1]))
    return out


def book_trend_pm(nq: dict) -> list[dict]:
    p, name = SPEC["books"]["fut_trend_day_pm"], "fut_trend_day_pm"
    out, ta, h0, h1 = [], MIN(p["at"]), MIN(p["hour"][0]), MIN(p["hour"][1])
    for day, a in nq.items():
        o, _ = F.open_at(a, RTH0, hi=RTH0 + 5)
        c = F.close_at(a, ta - 1, lo=ta - 10)
        ho, _ = F.open_at(a, h0, hi=h0 + 5)
        hc = F.close_at(a, h1, lo=h1 - 10)
        if None in (o, c, ho, hc):
            continue
        r = c / o - 1
        side = 1 if r > 0 else -1
        if abs(r) < p["min_move"] or side * (hc - ho) <= 0:
            continue
        i0 = int(np.searchsorted(a["mm"], ta, side="left"))
        if i0 >= len(a["mm"]) or a["mm"][i0] > ta + 5:
            continue
        e = float(a["o"][i0])
        w = walk(a, i0, side, e * (1 - side * p["stop"]), MIN(p["exit"]))
        if w:
            out.append(_t(day, side, e, w[0], p, name, w[1]))
    return out


def book_selloff_overnight(nq: dict) -> list[dict]:
    p, name = SPEC["books"]["fut_selloff_overnight"], "fut_selloff_overnight"
    out, days, tx = [], sorted(nq), MIN(p["exit"])
    for k in range(len(days) - 1):
        a, b = nq[days[k]], nq[days[k + 1]]
        if a["sym"] != b["sym"]:
            continue
        o, _ = F.open_at(a, RTH0, hi=RTH0 + 5)
        c = F.close_at(a, RTHX, lo=RTHX - 10)
        x = F.close_at(b, tx, lo=tx - 10)
        if None in (o, c, x) or c / o - 1 > p["rth_drop"]:
            continue
        out.append(_t(days[k + 1], 1, c, x, p, name, "time"))
    return out


BOOKS = {"fut_true_gap_go": book_true_gap, "fut_trend_day_pm": book_trend_pm, "fut_selloff_overnight": book_selloff_overnight}


def run_book(nq: dict, name: str) -> tuple[list[dict], list[dict]]:
    if name == "fut_dip_buy_3d":
        return book_dip(nq)
    t = BOOKS[name](nq)
    return t, t


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_dir_batch67.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 67 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch67", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch67.json"
    if res_file.exists():
        sys.exit("batch 67 already ran; a rerun would be a new trial. Register a new batch instead")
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
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ts_ = stats_plus(trades, legs if name == "fut_dip_buy_3d" else None)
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
        sc["same_edge_as_cervo_momentum"] = bool(name == "fut_trend_day_pm" and abs(res["corr"][name].get("noise_ref", 0.0) or 0.0) >= 0.7)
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
        book.dropna().rename("ret").to_csv(folder / f"batch67_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch67", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 67: NQ entries with a directional reason, aimed at 30+ points (asset futures)")
    print(json.dumps({k: res[k] for k in ("asset", "trials_after", "ledger_t_bar", "last_bar", "nq_days")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "near_stretch", "min_events_ok", "same_edge_as_cervo_momentum", "cost_text")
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
    """Random-walk minutes 18:00-16:59 with occasional big gaps, big down days and midday trends. plant=True: big down
    days rebound over the next days and overnight, gaps beyond the range keep going, and midday trends carry on."""
    rng = np.random.default_rng(seed)
    out, px, rebound = {}, 20000.0, 0
    for gday in pd.bdate_range("2020-01-02", periods=ndays):
        mm = np.arange(-6 * 60, 17 * 60)
        r = rng.normal(0, 2e-4, len(mm))
        rth = (mm > RTH0) & (mm <= RTHX)
        if rng.random() < 0.2:
            r[mm == RTH0 - 1] += rng.choice([-1, 1]) * 1.2e-2                 # an opening gap (in the 09:30 open)
        if rng.random() < 0.15:
            r[(mm >= MIN("12:00")) & (mm <= RTHX)] += rng.choice([-1, 1]) * 1e-4   # a hard afternoon move (~ 2.4% either way)
        if rng.random() < 0.2:
            r[(mm > RTH0) & (mm < MIN("12:00"))] += rng.choice([-1, 1]) * 6e-5
        if plant:
            r[mm < RTH0] += rebound * 1.5e-5
            r[rth] += rebound * 1.0e-5
            g = r[mm == RTH0 - 1][0]
            if abs(g) > 5e-3:
                r[rth] += np.sign(g) * 2e-5
            mid = r[(mm > RTH0) & (mm < MIN("12:00"))].sum()
            if abs(mid) > 0.01:
                r[(mm >= MIN("12:00")) & (mm <= RTHX)] += np.sign(mid) * 2.5e-5
        c = px * np.exp(np.cumsum(r))
        o = np.r_[px, c[:-1]]
        out[gday] = {"mm": mm, "o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": rng.integers(50, 500, len(mm)).astype(float), "sym": "NQH1"}
        day_ret = c[mm <= RTHX][-1] / px - 1
        rebound = 1 if day_ret <= -0.015 else max(rebound - 0.34, 0)
        px = c[-1]
    return out


def selftest() -> None:
    res = {}
    for plant in (False, True):
        nq = _fake(67, 500, plant)
        idx = pd.DatetimeIndex(sorted(nq))
        row = {}
        for name in NAMES:
            legs, tr = run_book(nq, name)
            g, c = F.daily_series(legs, idx)
            st = stats_plus(tr, legs if name == "fut_dip_buy_3d" else None)
            row[name] = {"trades": len(tr), "gross_sharpe": F._sharpe(g), "pts_gross": st.get("nq_pts_per_contract_gross"), "days": st.get("days_traded")}
            for t in tr:
                assert t["exit_kind"] in ("stop", "time", "roll")
            if name == "fut_dip_buy_3d" and tr:
                tot = sum(x["cost"] for x in legs)
                want = sum(x["notional"] * 2 * SPEC["cost_pts_side"]["NQ"] / x["entry"] for x in tr)
                assert abs(tot - want) / want < 1e-9, (tot, want)
                assert all(t["side"] == 1 and t["hold_days"] <= SPEC["books"][name]["hold"] for t in tr)
                assert st["days_traded"] >= len(tr)
            if name == "fut_selloff_overnight":
                assert all(t["side"] == 1 for t in tr)
        res[f"plant_{plant}"] = row
    print(json.dumps(res, indent=1))
    a_, b_ = res["plant_False"], res["plant_True"]
    for k in NAMES:
        assert b_[k]["trades"] >= 20, f"{k}: too few trades"
        assert (b_[k]["gross_sharpe"] or 0) > (a_[k]["gross_sharpe"] or 0) + 0.8, f"{k}: planted effect not found"
    print("selftest ok")


if __name__ == "__main__":
    main()
