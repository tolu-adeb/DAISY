"""Batch 66 (docs/29, "Batch 66: NQ trades aimed at 30+ points"), server runner, protocol v3.3.
Registered first. Asset futures (shown apart from the stock books).

Toluwani (Dec 7 2026): "i'm looking for at least 30pts per trade". Ten fixed scalp rules (batches 52, 60, 64) caught
at most ~1 point a trade against a 2-point cost. This batch aims at moves of 30+ NQ points by holding for hours or days,
where the 2-point cost is small. Report line added (no tier change): average NQ points per contract per trade after
costs, and whether it is at least 30 ("goal_30pts").

Data: NQ front-month 1-minute bars (Cervo's Databento files under the futures root), search window 2020-01-02 to
2026-03-31 (futures re-split, his yes Dec 7 2026); 2026-04-01 to 2026-10-22 is the sealed futures exam and is not
loaded; nothing from 2026-10-23 on. Times New York. "close at T" = close of the last bar starting at or before T;
"open at T" = open of the first bar starting at or after T (within 5 minutes). RTH = 09:30-15:59.

Stops on 1-minute bars: a stop triggers when a bar's low (long) or high (short) reaches it, filled one tick (0.25)
worse, or at the bar's open if it opened beyond the stop. The entry bar is checked for the stop.

Four counted trials:
  fut_gap_go            Gap = 09:30 open / previous session's 15:59 close - 1 (same contract). If |gap| >= 0.5% and the
                        10:00 close is beyond the 09:30 open in the gap's direction: enter at the 10:00 open in the
                        gap's direction; stop 0.6% from entry; out at the 15:59 close. 2x notional. Intraday.
  fut_inside_break      Previous RTH session's high and low both inside the RTH range of the session before it. Today
                        09:30-14:59, the first minute close above the previous high: long at the next open; below the
                        previous low: short. Stop at the previous session's mid-range (clipped to 0.3%-1.0% from
                        entry); out at the 15:59 close. One a day, 2x notional. Intraday.
  fut_pm_push_hold      LABELLED VARIANT of batch 60's scalp_pm_drive (picked after its result). If the 15:00 minute
                        moved >= 0.06% (15:00 bar close / its open - 1): follow it at the 15:01 open; stop 0.3%; out at
                        the 15:59 close. 2x notional. Intraday.
  fut_20d_breakout      Daily marks = 15:59 closes. A mark above the highest of the previous 20 marks: long at the next
                        session's 09:30 open; below the lowest: short. Hold 5 sessions (out at the 5th session's 15:59
                        close), stop 2.5% from entry checked on minute bars, one position at a time, 1x notional; a roll
                        day closes the position at the old contract's last mark. Daily legs mark-to-market. Swing.
  costs                 NQ 1 point a side per contract (2 points round trip), stress 2x/3x. T-bills on cash.

References (0 trials): roll-aware NQ buy and hold (batch 50's), SPY.

  cd ~/abg-next && .venv/bin/python scripts/fut_bigmove_batch66.py fetch | fingerprint | run
  python scripts/fut_bigmove_batch66.py selftest           # synthetic minutes, no data, no ledger
Writes research/books/batch66.json ("asset": "futures") and batch66_<name>.csv. Research, not advice.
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
    "batch": "batch66", "protocol": "v3.3", "asset": "futures", "market": "NQ",
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29)", "tick": 0.25,
    "books": {
        "fut_gap_go": {"min_gap": 0.005, "confirm": "10:00", "stop": 0.006, "exit": "15:59", "notional": 2.0, "hold_style": "intraday"},
        "fut_inside_break": {"from": "09:30", "to": "14:59", "stop_min": 0.003, "stop_max": 0.010, "exit": "15:59", "notional": 2.0,
                             "hold_style": "intraday"},
        "fut_pm_push_hold": {"bar": "15:00", "min_move": 0.0006, "stop": 0.003, "exit": "15:59", "notional": 2.0, "hold_style": "intraday",
                             "variant_of": "batch60 scalp_pm_drive"},
        "fut_20d_breakout": {"lookback": 20, "hold": 5, "stop": 0.025, "notional": 1.0, "hold_style": "swing"},
    },
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0}, "multiplier_usd": {"NQ": 20.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 369, "this_batch": 4, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["tick"]
MIN = H.MIN
RTH0, RTHX = MIN("09:30"), MIN("15:59")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 66 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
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

def book_gap_go(nq: dict) -> list[dict]:
    p, name = SPEC["books"]["fut_gap_go"], "fut_gap_go"
    out, days = [], sorted(nq)
    tc = MIN(p["confirm"])
    for k, day in enumerate(days[1:], 1):
        a, b = nq[day], nq[days[k - 1]]
        if a["sym"] != b["sym"]:
            continue
        prev = F.close_at(b, RTHX, lo=RTHX - 10)
        o, _ = F.open_at(a, RTH0, hi=RTH0 + 5)
        c10 = F.close_at(a, tc - 1, lo=tc - 10)
        if prev is None or o is None or c10 is None:
            continue
        gap = o / prev - 1
        if abs(gap) < p["min_gap"]:
            continue
        side = 1 if gap > 0 else -1
        if side * (c10 - o) <= 0:
            continue
        i0 = int(np.searchsorted(a["mm"], tc, side="left"))
        if i0 >= len(a["mm"]) or a["mm"][i0] > tc + 5:
            continue
        e = float(a["o"][i0])
        w = walk(a, i0, side, e * (1 - side * p["stop"]), MIN(p["exit"]))
        if w:
            out.append(_t(day, side, e, w[0], p, name, w[1], None))
    return out


def book_inside_break(nq: dict) -> list[dict]:
    p, name = SPEC["books"]["fut_inside_break"], "fut_inside_break"
    out, days = [], sorted(nq)
    t0, t1 = MIN(p["from"]), MIN(p["to"])
    for k in range(2, len(days)):
        a, b, c = nq[days[k]], nq[days[k - 1]], nq[days[k - 2]]
        if not (a["sym"] == b["sym"] == c["sym"]):
            continue
        hb, hc = rth_hl(b), rth_hl(c)
        if hb is None or hc is None or not (hb[0] <= hc[0] and hb[1] >= hc[1]):
            continue
        mm, cl = a["mm"], a["c"]
        win = (mm >= t0) & (mm <= t1)
        hit = np.flatnonzero(win & ((cl > hb[0]) | (cl < hb[1])))
        if not len(hit) or hit[0] + 1 >= len(mm) or mm[hit[0] + 1] > mm[hit[0]] + 5:
            continue
        i = int(hit[0])
        side = 1 if cl[i] > hb[0] else -1
        e = float(a["o"][i + 1])
        mid = (hb[0] + hb[1]) / 2
        dist = min(max(abs(e - mid), p["stop_min"] * e), p["stop_max"] * e)
        w = walk(a, i + 1, side, e - side * dist, MIN(p["exit"]))
        if w:
            out.append(_t(days[k], side, e, w[0], p, name, w[1], None))
    return out


def book_pm_push(nq: dict) -> list[dict]:
    p, name = SPEC["books"]["fut_pm_push_hold"], "fut_pm_push_hold"
    out, tb = [], MIN(p["bar"])
    for day, a in nq.items():
        mm = a["mm"]
        i = int(np.searchsorted(mm, tb, side="left"))
        if i + 1 >= len(mm) or mm[i] != tb or mm[i + 1] > tb + 5:
            continue
        r = a["c"][i] / a["o"][i] - 1
        if abs(r) < p["min_move"]:
            continue
        side = 1 if r > 0 else -1
        e = float(a["o"][i + 1])
        w = walk(a, i + 1, side, e * (1 - side * p["stop"]), MIN(p["exit"]))
        if w:
            out.append(_t(day, side, e, w[0], p, name, w[1], None))
    return out


def book_20d(nq: dict) -> tuple[list[dict], list[dict]]:
    """Returns (daily legs for the return series, one record per position for trade statistics)."""
    p, name = SPEC["books"]["fut_20d_breakout"], "fut_20d_breakout"
    days = sorted(nq)
    marks = {d: F.close_at(nq[d], RTHX, lo=RTHX - 10) for d in days}
    legs, trades = [], []
    k, L = p["lookback"], p["lookback"]
    cs = 1.0 * SPEC["cost_pts_side"]["NQ"]
    while k < len(days) - 1:
        hist = [marks[d] for d in days[k - L:k]]
        m = marks[days[k]]
        same = len({nq[d]["sym"] for d in days[k - L:k + 1]}) == 1
        if m is None or any(x is None for x in hist) or not same or not (m > max(hist) or m < min(hist)):
            k += 1
            continue
        side = 1 if m > max(hist) else -1
        d0 = days[k + 1]
        a = nq[d0]
        if a["sym"] != nq[days[k]]["sym"]:
            k += 1
            continue
        o, _ = F.open_at(a, RTH0, hi=RTH0 + 5)
        if o is None:
            k += 1
            continue
        stop = o * (1 - side * p["stop"])
        ref, kind, j, last = o, "time", k + 1, None
        sym = a["sym"]
        while j < len(days) and j <= k + p["hold"]:
            b = nq[days[j]]
            if b["sym"] != sym:
                kind = "roll"
                break
            i0 = int(np.searchsorted(b["mm"], RTH0, side="left")) if j == k + 1 else 0
            w = walk(b, i0, side, stop, RTHX)
            if w is None:
                break
            x, kd = w
            leg = F._trade(days[j], "NQ", side, ref, x, p["notional"], name)
            leg["cost"] = p["notional"] * cs / o if j == k + 1 else 0.0       # entry side on the first leg
            legs.append(leg)
            ref, last = x, days[j]
            if kd == "stop":
                kind = "stop"
                break
            j += 1
        if last is None:
            k += 1
            continue
        legs[-1]["cost"] += p["notional"] * cs / o                        # exit side on the last leg
        t = F._trade(d0, "NQ", side, o, ref, p["notional"], name)
        t.update({"exit_kind": kind, "hold_days": days.index(last) - k})
        trades.append(t)
        k = days.index(last) + 1
    return legs, trades


BOOKS = {"fut_gap_go": book_gap_go, "fut_inside_break": book_inside_break, "fut_pm_push_hold": book_pm_push}


def run_book(nq: dict, name: str) -> tuple[list[dict], list[dict]]:
    if name == "fut_20d_breakout":
        return book_20d(nq)
    t = BOOKS[name](nq)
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
        sys.exit("usage: python scripts/fut_bigmove_batch66.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 66 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch66", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch66.json"
    if res_file.exists():
        sys.exit("batch 66 already ran; a rerun would be a new trial. Register a new batch instead")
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
        book.dropna().rename("ret").to_csv(folder / f"batch66_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch66", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 66: NQ trades aimed at 30+ points (asset futures)")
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
    """Random-walk minutes 18:00-16:59. plant=True: gaps keep going after a confirming first half hour, the 15:00
    minute's direction carries to the close, and closes above/below a 20-day range drift on for a week."""
    rng = np.random.default_rng(seed)
    out, px, trend = {}, 20000.0, 0
    hist = []
    for gday in pd.bdate_range("2020-01-02", periods=ndays):
        mm = np.arange(-6 * 60, 17 * 60)
        r = rng.normal(0, 2e-4, len(mm))
        r[mm == MIN("15:00")] += rng.normal(0, 8e-4)
        if plant:
            if rng.random() < 0.25:
                r[mm == RTH0] += rng.choice([-1, 1]) * 8e-3
            g = r[mm == RTH0][0]
            if abs(g) > 5e-3:
                r[(mm > RTH0) & (mm <= RTHX)] += np.sign(g) * 2e-5
            r[(mm > MIN("15:00")) & (mm <= RTHX)] += np.sign(r[mm == MIN("15:00")][0]) * 2.5e-5
            r += trend * 3e-6
        c = px * np.exp(np.cumsum(r))
        o = np.r_[px, c[:-1]]
        out[gday] = {"mm": mm, "o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": rng.integers(50, 500, len(mm)).astype(float), "sym": "NQH1"}
        px = c[-1]
        hist.append(c[mm <= RTHX][-1])
        if plant and len(hist) > 21:
            trend = 1 if hist[-1] > max(hist[-21:-1]) else -1 if hist[-1] < min(hist[-21:-1]) else trend
    return out


def selftest() -> None:
    a = {"mm": np.array([570, 571, 572, 573]), "o": np.array([100.0, 100, 100, 98]), "h": np.array([100.0, 100.5, 100, 98]),
         "l": np.array([100.0, 99.4, 100, 98]), "c": np.array([100.0, 100, 100, 98])}
    assert walk(a, 0, 1, 99.5, 573) == (99.25, "stop")
    assert walk(a, 0, 1, 99.0, 573) == (98.0, "stop")                   # opened through the stop
    assert walk(a, 0, -1, 101.0, 573) == (98.0, "time")
    res = {}
    for plant in (False, True):
        nq = _fake(66, 400, plant)
        idx = pd.DatetimeIndex(sorted(nq))
        row = {}
        for name in NAMES:
            legs, tr = run_book(nq, name)
            g, c = F.daily_series(legs, idx)
            st = stats_plus(tr)
            row[name] = {"trades": len(tr), "gross_sharpe": F._sharpe(g), "pts_gross": st.get("nq_pts_per_contract_gross")}
            if name == "fut_20d_breakout" and tr:
                tot = sum(x["cost"] for x in legs)
                want = sum(x["notional"] * 2 * SPEC["cost_pts_side"]["NQ"] / x["entry"] for x in tr)
                assert abs(tot - want) / want < 0.02, (tot, want)
                assert abs(sum(x["gross"] for x in legs) - sum(x["gross"] for x in tr)) < 0.05 * max(1e-9, sum(abs(x["gross"]) for x in tr)) + 0.01
        res[f"plant_{plant}"] = row
    print(json.dumps(res, indent=1))
    a_, b_ = res["plant_False"], res["plant_True"]
    for k in NAMES:
        assert b_[k]["trades"] >= 20, f"{k}: too few trades"
        if k != "fut_inside_break":                                      # no inside-day effect is planted
            assert (b_[k]["gross_sharpe"] or 0) > (a_[k]["gross_sharpe"] or 0) + 0.8, f"{k}: planted effect not found"
    nq = _fake(66, 400, False)
    days = sorted(nq)
    for t in book_inside_break(nq):
        k = days.index(t["day"])
        hb, hc = rth_hl(nq[days[k - 1]]), rth_hl(nq[days[k - 2]])
        assert hb[0] <= hc[0] and hb[1] >= hc[1], "previous day not inside"
        assert (t["side"] > 0 and t["entry"] > hb[1]) or (t["side"] < 0 and t["entry"] < hb[0])
        assert t["exit_kind"] in ("stop", "time")
    print("selftest ok")


if __name__ == "__main__":
    main()
