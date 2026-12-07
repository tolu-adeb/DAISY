"""Batch 74 (docs/29, "Batch 74: new inputs for NQ (release calendar, ES against NQ)"), server runner, protocol v3.3.
Registered first. Asset futures (shown apart from the stock books).

Seven futures rounds (batches 48-70, 31 rules) used NQ/ES prices alone and nothing passed. Toluwani chose "keep searching,
new inputs" (Dec 7 2026). This round adds two inputs that are not the NQ price path: the economic release calendar (the
news calendar file batch 48 used) and the gap between ES and NQ. Costs NQ 1 point a side, ES 0.5 point a side (2x/3x
stress); window 2020-01-02 to 2026-03-31 (the exam from 2026-04-01 stays sealed). Both rules are new (not variants).

Two counted trials:
  fut_release_day_long  Overnight/day. Long 1x NQ from the 15:59 close of the session before a high-impact US release
                        day (any high-impact 08:30 release, or the 14:00 "FOMC Statement") to that day's 15:59 close.
                        Same contract both ends (skips roll days). Tests the "announcement premium" (published for
                        stocks: most of the equity premium arrives on macro announcement days). Drift control: 200 runs
                        of the same number of random close-to-close days; beating 95% means the days matter, not NQ's drift.
  fut_es_nq_revert      Swing pair. At a session close, if NQ's 5-session return minus ES's is >= +3%, short 1x NQ and
                        long 1x ES at the next 09:30 opens (mirror if <= -3%); hold 5 sessions, marked at each 15:59
                        close, legs charged per market; a roll in either market ends the trade early. Dollar-neutral.
                        Points line reported in NQ-point equivalents per 1x NQ notional.
Reading written first: release_day passes only through the protocol; if its gross points beat 95% of random days but the
book is below, the premium exists but is too small for a 1x book. The pair needs no market direction: it either earns
from the gap closing or it does not (batch 48's intraday pair found the gap widens; this is the multi-day version).
Rates and dollar data (FRED) are left for a later round: their daily series publish late and need a lag rule written first.

  cd ~/abg-next && .venv/bin/python scripts/fut_inputs_batch74.py fetch | fingerprint | run
  python scripts/fut_inputs_batch74.py selftest           # synthetic minutes, no data, no ledger
Writes research/books/batch74.json ("asset": "futures") and batch74_<name>.csv. Research, not advice.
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

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch74", "protocol": "v3.3", "asset": "futures", "markets": ["NQ", "ES"],
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped; news_calendar.csv in the futures root",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29)", "tick": 0.25,
    "books": {
        "fut_release_day_long": {"fomc_event": "FOMC Statement", "impact": "high", "times": ["08:30", "14:00"], "notional": 1.0,
                                 "hold_style": "overnight"},
        "fut_es_nq_revert": {"lookback": 5, "gap": 0.03, "hold": 5, "notional_leg": 1.0, "hold_style": "swing"},
    },
    "controls": {"runs": 200, "seed": 74},
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "es_buy_hold": {"close": "15:59", "check": "SPY"},
                   "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 403, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["tick"]
MIN = H.MIN
RTH0, RTHX = MIN("09:30"), MIN("15:59")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 74 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- books

DAYS: dict = {}                                                       # {"NQ": days, "ES": days}, set by main()
NEWS: pd.DataFrame | None = None                                      # news calendar, set by main()


def release_days(news: pd.DataFrame) -> set:
    """High-impact US releases: any 08:30 event, or the 14:00 FOMC statement (batch 48's definition)."""
    n = news[news["impact"].astype(str).str.lower() == "high"].copy()
    n["date"] = pd.to_datetime(n["date"]).dt.normalize()
    keep = (n["time_et"] == "08:30") | ((n["time_et"] == "14:00") & (n["event"].astype(str) == SPEC["books"]["fut_release_day_long"]["fomc_event"]))
    return set(n.loc[keep, "date"])


def close_to_close(nq: dict, days: list, ks: list[int], name: str, notional: float) -> list[dict]:
    """Long from the previous session's 15:59 close to day k's 15:59 close (same contract)."""
    out = []
    for k in ks:
        if k < 1:
            continue
        a, b = nq[days[k]], nq[days[k - 1]]
        if a["sym"] != b["sym"]:
            continue
        e, x = F.close_at(b, RTHX, lo=RTHX - 10), F.close_at(a, RTHX, lo=RTHX - 10)
        if e is None or x is None:
            continue
        t = F._trade(days[k], "NQ", 1, e, x, notional, name)
        t["exit_kind"] = "time"
        out.append(t)
    return out


def book_release(days_map: dict) -> tuple[list[dict], list[dict]]:
    p, name = SPEC["books"]["fut_release_day_long"], "fut_release_day_long"
    nq = days_map["NQ"]
    days = sorted(nq)
    rel = release_days(NEWS) if NEWS is not None else set()
    t = close_to_close(nq, days, [k for k, d in enumerate(days) if d.normalize() in rel], name, p["notional"])
    return t, t


def book_pair(days_map: dict) -> tuple[list[dict], list[dict]]:
    """NQ against ES after a 5-session gap in relative return; dollar-neutral, both legs marked daily."""
    p, name = SPEC["books"]["fut_es_nq_revert"], "fut_es_nq_revert"
    nq, es = days_map["NQ"], days_map["ES"]
    days = sorted(set(nq) & set(es))
    mk = {m: [F.close_at(d[x], RTHX, lo=RTHX - 10) for x in days] for m, d in (("NQ", nq), ("ES", es))}
    cs, N, L, H_ = SPEC["cost_pts_side"], p["notional_leg"], p["lookback"], p["hold"]
    legs, trades, k = [], [], L
    while k < len(days) - 1:
        win = days[k - L:k + 1]
        same = all(len({d_[x]["sym"] for x in win}) == 1 for d_ in (nq, es))
        vals = [mk[m][j] for m in ("NQ", "ES") for j in (k - L, k)]
        if not same or any(v is None for v in vals):
            k += 1
            continue
        rel = (mk["NQ"][k] / mk["NQ"][k - L] - 1) - (mk["ES"][k] / mk["ES"][k - L] - 1)
        if abs(rel) < p["gap"]:
            k += 1
            continue
        s_nq = -1 if rel > 0 else 1
        d0 = days[k + 1]
        if nq[d0]["sym"] != nq[days[k]]["sym"] or es[d0]["sym"] != es[days[k]]["sym"]:
            k += 1
            continue
        o = {"NQ": F.open_at(nq[d0], RTH0, hi=RTH0 + 5)[0], "ES": F.open_at(es[d0], RTH0, hi=RTH0 + 5)[0]}
        if None in o.values():
            k += 1
            continue
        ref, side = dict(o), {"NQ": s_nq, "ES": -s_nq}
        j, last, kind = k + 1, None, "time"
        while j < len(days) and j <= k + H_:
            if nq[days[j]]["sym"] != nq[d0]["sym"] or es[days[j]]["sym"] != es[d0]["sym"]:
                kind = "roll"
                break
            xs = {"NQ": mk["NQ"][j], "ES": mk["ES"][j]}
            if None in xs.values():
                break
            for m in ("NQ", "ES"):
                leg = F._trade(days[j], m, side[m], ref[m], xs[m], N, name)
                leg["cost"] = N * cs[m] / o[m] if j == k + 1 else 0.0
                legs.append(leg)
            ref, last = xs, days[j]
            j += 1
        if last is None:
            k += 1
            continue
        for leg in legs[-2:]:
            leg["cost"] += N * cs[leg["mkt"]] / o[leg["mkt"]]
        g = sum(side[m] * N * (ref[m] - o[m]) / o[m] for m in ("NQ", "ES"))
        c = sum(2 * N * cs[m] / o[m] for m in ("NQ", "ES"))
        trades.append({"day": d0, "mkt": "PAIR", "side": s_nq, "entry": o["NQ"], "exit": ref["NQ"], "notional": 2 * N, "book": name,
                       "gross": g, "cost": c, "pts": g / N * o["NQ"], "exit_kind": kind, "hold_days": days.index(last) - k})
        k = days.index(last) + 1
    return legs, trades


def stats_plus(trades: list[dict], legs: list[dict]) -> dict:
    st = B67.stats_plus(trades, legs)
    if trades and trades[0]["mkt"] == "PAIR":                         # points in NQ terms per 1x NQ notional
        t = pd.DataFrame(trades)
        net = float(((t["gross"] - t["cost"]) / (t["notional"] / 2) * t["entry"]).mean())
        st.update({"nq_pts_per_contract_gross": round(float(t["pts"].mean()), 2), "nq_pts_per_contract_net": round(net, 2),
                   "nq_abs_pts_mean": round(float(t["pts"].abs().mean()), 1), "goal_30pts": bool(net >= SPEC["pts_goal"]),
                   "points_note": "pair P&L per 1x NQ notional, in NQ points"})
    return st


def drift_control(days_map: dict, real: list[dict], rng) -> dict:
    nq = days_map["NQ"]
    days = sorted(nq)
    if not real:
        return {"runs": 0}
    rp, means = float(np.mean([t["pts"] for t in real])), []
    for _ in range(SPEC["controls"]["runs"]):
        tr = close_to_close(nq, days, sorted(rng.integers(1, len(days), size=len(real))), "control", 1.0)
        if tr:
            means.append(float(np.mean([t["pts"] for t in tr])))
    return {"runs": len(means), "rule_pts_gross": round(rp, 2), "random_median_pts": round(float(np.median(means)), 2),
            "random_p95_pts": round(float(np.percentile(means, 95)), 2), "beats_share": round(float(np.mean([rp > x for x in means])), 3)}


def run_book(nq: dict, name: str) -> tuple[list[dict], list[dict]]:
    return {"fut_release_day_long": book_release, "fut_es_nq_revert": book_pair}[name](DAYS)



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
        sys.exit("usage: python scripts/fut_inputs_batch74.py fetch | fingerprint | run | selftest")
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
        nf = root / "news_calendar.csv"
        out["news"] = {"file": nf.exists(), "release_days": len(release_days(pd.read_csv(nf))) if nf.exists() else 0}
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
        sys.exit(f"not registered: write 'Batch 74 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch74", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch74.json"
    if res_file.exists():
        sys.exit("batch 74 already ran; a rerun would be a new trial. Register a new batch instead")
    news_f = root / "news_calendar.csv"
    if not news_f.exists():
        sys.exit("news_calendar.csv not in the futures root: not run, nothing recorded")
    global NEWS
    NEWS = pd.read_csv(news_f)
    files = sorted(root.glob("NQ_*.csv.gz")) + sorted(root.glob("ES_*.csv.gz")) + [news_f]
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
        mkt = "NQ"
        pts = ts_.get("nq_pts_per_contract_net")
        mult = SPEC["multiplier_usd"][mkt]
        bname, bst, _ = bench[mkt]
        sc["asset"] = "futures"
        sc["futures"] = {"instrument": "NQ (E-mini Nasdaq-100), front month" if name != "fut_es_nq_revert" else "NQ against ES (E-mini Nasdaq-100 vs E-mini S&P 500), dollar-neutral, front months",
                         "contract_multiplier_usd": mult, "points_per_trade": pts,
                         "usd_per_contract_per_trade": None if pts is None else round(pts * mult, 2),
                         "cost_per_contract_usd": 2 * SPEC["cost_pts_side"][mkt] * mult + (2 * SPEC["cost_pts_side"]["ES"] * SPEC["multiplier_usd"]["ES"] if name == "fut_es_nq_revert" else 0.0), "trades": ts_.get("trades"), "sessions": len(DAYS[mkt]),
                         "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"), "benchmark": bname,
                         "benchmark_sharpe": bst["sharpe"], "benchmark_cagr": bst["cagr"],
                         "hold_style": SPEC["books"][name]["hold_style"], "pts_goal": SPEC["pts_goal"], "goal_30pts": ts_.get("goal_30pts"),
                         "points_per_trade_gross": ts_.get("nq_pts_per_contract_gross"), "points_note": ts_.get("points_note")}
        res["results"][name], res["trade_stats"][name] = sc, ts_
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        res["monthly"][name] = {str(k): round(float(v), 5) for k, v in ((1 + r).groupby(r.index.to_period("M")).prod() - 1).items()}
        book.dropna().rename("ret").to_csv(folder / f"batch74_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    rel_tr = run_book(nq, "fut_release_day_long")[1]
    res["control"] = {"fut_release_day_long": drift_control(DAYS, rel_tr, np.random.default_rng(SPEC["controls"]["seed"])),
                      "release_days_in_window": len(release_days(NEWS))}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch74", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 74: new inputs for NQ (release-day long, ES/NQ 5-day reversion pair; asset futures)")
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

def _fake(seed: int, ndays: int, plant: str, px0: float = 15000.0, rel: set | None = None, twin: dict | None = None) -> dict:
    """Random-walk minutes. plant "release": +0.6% on release days; plant "revert": NQ's 5-day excess versus ES gives back."""
    rng = np.random.default_rng(seed)
    out, px = {}, px0
    for n, gday in enumerate(pd.bdate_range("2020-01-02", periods=ndays)):
        mm = np.arange(-6 * 60, 17 * 60)
        r = rng.normal(0, 4e-4, len(mm))
        if plant == "release" and rel and gday in rel:
            r[(mm >= 8 * 60 + 30) & (mm < 8 * 60 + 40)] += 6e-4
        if twin is not None:                                          # ES = NQ's path scaled + its own noise
            r = 0.6 * twin["r"][n] + rng.normal(0, 2.5e-4, len(mm))
        c = px * np.exp(np.cumsum(r))
        o = np.r_[px, c[:-1]]
        out[gday] = {"mm": mm, "o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": np.ones(len(mm)),
                     "sym": f"X{(n // 63) % 4}{n // 252}", "r": r}
        px = c[-1]
    return out


def _fake_revert(seed: int, ndays: int) -> tuple[dict, dict]:
    """NQ and ES share a path; NQ adds a slow AR(1) gap that mean-reverts over a few days (plant for the pair)."""
    rng = np.random.default_rng(seed)
    nq, es, pn, pe, gap = {}, {}, 15000.0, 4000.0, 0.0
    for n, gday in enumerate(pd.bdate_range("2020-01-02", periods=ndays)):
        mm = np.arange(-6 * 60, 17 * 60)
        common = rng.normal(0, 3e-4, len(mm))
        new_gap = 0.7 * gap + rng.normal(0, 0.03)
        step = np.full(len(mm), (new_gap - gap) / len(mm))
        gap = new_gap
        for d, px, r, key in ((nq, pn, common + step + rng.normal(0, 1e-4, len(mm)), "n"), (es, pe, common + rng.normal(0, 1e-4, len(mm)), "e")):
            c = px * np.exp(np.cumsum(r))
            o = np.r_[px, c[:-1]]
            d[gday] = {"mm": mm, "o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": np.ones(len(mm)), "sym": f"X{(n // 63) % 4}{n // 252}"}
            if key == "n":
                pn = c[-1]
            else:
                pe = c[-1]
    return nq, es


def selftest() -> None:
    global NEWS
    days = pd.bdate_range("2020-01-02", periods=900)
    rel = set(days[::7])
    NEWS = pd.DataFrame({"date": [d.strftime("%Y-%m-%d") for d in sorted(rel)], "time_et": "08:30", "event": "CPI", "impact": "High"})
    NEWS = pd.concat([NEWS, pd.DataFrame({"date": [days[3].strftime("%Y-%m-%d")], "time_et": "14:00", "event": "FOMC Minutes", "impact": "High"})])
    assert days[3] not in rel and days[3] not in release_days(NEWS) and release_days(NEWS) == rel     # minutes are not the statement
    res = {}
    for plant in ("none", "release"):
        DAYS.update({"NQ": _fake(74, 900, plant, rel=rel)})
        DAYS["ES"] = _fake(75, 900, "none", 4000.0, twin={"r": [DAYS["NQ"][d]["r"] for d in sorted(DAYS["NQ"])]})
        legs, tr = run_book(None, "fut_release_day_long")
        assert tr and all(t["day"] in rel for t in tr)
        ctl = drift_control(DAYS, tr, np.random.default_rng(1))
        res[f"release_{plant}"] = {"trades": len(tr), "pts": float(np.mean([t["pts"] for t in tr])), "beats": ctl["beats_share"]}
    assert res["release_release"]["beats"] >= 0.95 and res["release_none"]["beats"] < 0.95, res
    for plant in ("none", "revert"):
        if plant == "revert":
            nq_, es_ = _fake_revert(76, 900)
        else:
            nq_ = _fake(76, 900, "none")
            es_ = _fake(77, 900, "none", 4000.0)
        DAYS.update({"NQ": nq_, "ES": es_})
        legs, tr = run_book(None, "fut_es_nq_revert")
        assert tr, plant
        assert all(t["mkt"] == "PAIR" for t in tr) and {x["mkt"] for x in legs} == {"NQ", "ES"}
        want = sum(t["cost"] for t in tr)
        assert abs(sum(x["cost"] for x in legs) - want) / want < 1e-9                     # each market charged its own cost, once a side
        st = stats_plus(tr, legs)
        idx = pd.DatetimeIndex(sorted(nq_))
        g, c = F.daily_series(legs, idx)
        res[f"pair_{plant}"] = {"trades": len(tr), "gross_sharpe": F._sharpe(g), "pts_net": st["nq_pts_per_contract_net"], "goal": st["goal_30pts"]}
    print(json.dumps(res, indent=1, default=str))
    assert (res["pair_revert"]["gross_sharpe"] or 0) > (res["pair_none"]["gross_sharpe"] or 0) + 0.8, "planted reversion not found"
    print("selftest ok")


if __name__ == "__main__":
    main()
