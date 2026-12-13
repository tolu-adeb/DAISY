"""Batch 204 (docs/29, "Batch 204: rule P as a mix part, its release-day split, and volatility-managed NQ"), server
runner, protocol v3.3. Registered first. Asset futures, holding style intraday / swing.

Toluwani (Dec 13 2026, after picking "Gap checks plus forward paper" for the six-indicator handoff): "also do checks on
things people have found to work and combinations with new things as that might produce something new". Batch 202
measured the handoff's rule P (fut_bandbreak_cpr 0.75 on NQ, correlation 0.50 with the 10:30 rule, nothing made on
high-impact release days). Most published intraday findings are already closed here (last half hour, opening range,
overnight, turn of month, VIX; the noise band is Cervo's). One published method has not been tried on our futures:
volatility-managed sizing (Moreira and Muir 2017: hold less when recent volatility is high).

Five counted trials, every one HINDSIGHT (built from results already seen), NQ, 2020-01-02 to 2026-03-31:
  fut_bandbreak_cpr_quiet   batch 202's fut_bandbreak_cpr unchanged, skipping high-impact release days (batch 74's
                            definition: any high-impact 08:30 release, or the 14:00 FOMC statement). Found by batch
                            202's split (chi-squared p 0.06, uncorrected); lessons item 5 says filters have hurt.
  fut_band_first60_mix      0.5 x fut_bandbreak_cpr + 0.5 x batch 84 fut_first60_follow, daily, fixed weights.
  fut_band_first60_trend_mix  1/3 each of fut_bandbreak_cpr, fut_first60_follow and batch 68 fut_trend_50d.
  fut_volman_hold           long NQ every day at weight min(2, 20% / v), v = annualised sd of the previous 20
                            close-to-close returns (15:59 marks, same contract), set at the prior close. Cost 1 point
                            a side on each change in weight.
  fut_volman_trend          the same weight, held only while the prior close is above its 50-session average (batch
                            68's trend test), else flat.
Free report: fut_bandbreak_cpr and fut_bandbreak re-run unchanged to print wins by side (batch 202 gave the
chi-squared but not the direction). No trial; nothing is selected from it.
Shortcut: the volatility books count a roll day as 0 (as batch 68's adjusted series does); upgrade if one is kept.

  cd ~/abg-next && .venv/bin/python scripts/fut_combo_batch204.py fetch | fingerprint | run
  python scripts/fut_combo_batch204.py selftest            # synthetic minutes, no data, no ledger
Writes research/books/batch204.json ("asset": "futures") and batch204_<name>.csv. Research, not advice.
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
import fut_hours_batch50 as H  # noqa: E402  (minute arrays, roll-aware buy and hold: unchanged)
import fut_trend_batch68 as B68  # noqa: E402  (fut_trend_50d, marks and same-contract chain: unchanged)
import fut_inputs_batch74 as B74  # noqa: E402  (release_days: unchanged)
import fut_first30v_batch84 as B84  # noqa: E402  (fut_first60_follow: unchanged)
import fut_es_mix_batch89 as B89  # noqa: E402  (stats_plus: unchanged)
import fut_bandbreak_batch202 as B202  # noqa: E402  (fut_bandbreak_cpr: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch204", "protocol": "v3.3", "asset": "futures", "markets": ["NQ"],
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped; news_calendar.csv in the futures root",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-03-16",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29); no clean exam window is left, forward paper is the exam", "tick": 0.25,
    "books": {
        "fut_bandbreak_cpr_quiet": {"mkt": "NQ", "base": "batch202 fut_bandbreak_cpr", "skip": "batch74 release_days", "hold_style": "intraday",
                                    "label": "hindsight (found by batch 202's split)"},
        "fut_band_first60_mix": {"mkt": "NQ", "parts": {"batch202 fut_bandbreak_cpr": 0.5, "batch84 fut_first60_follow": 0.5}, "hold_style": "intraday",
                                 "label": "hindsight mix"},
        "fut_band_first60_trend_mix": {"mkt": "NQ", "parts": {"batch202 fut_bandbreak_cpr": 0.3333, "batch84 fut_first60_follow": 0.3333,
                                                              "batch68 fut_trend_50d": 0.3334}, "hold_style": "swing", "label": "hindsight mix"},
        "fut_volman_hold": {"mkt": "NQ", "vol_lookback": 20, "target_vol": 0.20, "cap": 2.0, "hold_style": "swing",
                            "label": "hindsight (published method, Moreira and Muir 2017)"},
        "fut_volman_trend": {"mkt": "NQ", "vol_lookback": 20, "target_vol": 0.20, "cap": 2.0, "ma": 50, "hold_style": "swing",
                             "label": "hindsight (published method on batch 68's trend test)"},
    },
    "reports": {"side_split": ["fut_bandbreak_cpr", "fut_bandbreak"]},
    "monthly_goals": {"goal_10pct_month": 0.10, "stretch_1_2x_month": 0.20, "size": "as each part was tested; volatility books at most 2x"},
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 594, "this_batch": 5, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
stats_plus = B89.stats_plus
REL: set | None = None                                                  # release days, set by main()


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 204 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- books

def book_volman(nq: dict, name: str) -> list[dict]:
    """One leg a day: weight set at the prior close from the 20 returns before it; cost on the change in weight."""
    p, cs = SPEC["books"][name], SPEC["cost_pts_side"]["NQ"]
    days = sorted(nq)
    marks = B68.marks_of(nq, days)
    adj = B68.adjusted(nq, days, marks)
    ret = np.r_[0.0, adj[1:] / adj[:-1] - 1]
    n = p["vol_lookback"]
    ma = pd.Series(adj).rolling(p["ma"], min_periods=p["ma"]).mean().values if "ma" in p else None
    out, w_prev = [], 0.0
    for k in range(max(n + 1, p.get("ma", 0)), len(days)):
        v = float(np.std(ret[k - n:k], ddof=1)) * np.sqrt(252)           # returns of days k-n .. k-1: known at the prior close
        w = min(p["cap"], p["target_vol"] / v) if v > 0 else 0.0
        if ma is not None and not adj[k - 1] > ma[k - 1]:
            w = 0.0
        if marks[k - 1] is None:
            continue
        if w or w_prev:
            t = F._trade(days[k], "NQ", 1, marks[k - 1], marks[k - 1] * (1 + ret[k]), w, name)
            t.update({"gross": w * ret[k], "cost": abs(w - w_prev) * cs / marks[k - 1], "exit_kind": "time"})
            out.append(t)
        w_prev = w
    return out


def book_series(days: dict, name: str, idx: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series, list[dict]]:
    """(gross, cost, trades) per session. Mixes add their parts' daily series at fixed weights."""
    nq, p = days["NQ"], SPEC["books"][name]
    if name.startswith("fut_volman"):
        tr = book_volman(nq, name)
    elif name == "fut_bandbreak_cpr_quiet":
        tr = [{**t, "book": name} for t in B202.book_band(nq, "fut_bandbreak_cpr") if t["day"] not in REL]
    else:
        parts = [B202.book_band(nq, "fut_bandbreak_cpr"), B84.book_first30(nq, "fut_first60_follow")]
        legs = list(parts)
        if len(p["parts"]) == 3:
            lg, tr3 = B68.book_trend(nq)
            legs.append(lg)
            parts.append(tr3)
        g, c = pd.Series(0.0, idx), pd.Series(0.0, idx)
        for w, x in zip(p["parts"].values(), legs):
            gx, cx = F.daily_series(x, idx)
            g, c = g + w * gx, c + w * cx
        return g, c, [t for x in parts for t in x]
    g, c = F.daily_series(tr, idx)
    return g, c, tr


def side_split(trades: list[dict]) -> dict:
    out = {}
    for k, s in (("long", 1), ("short", -1)):
        x = [t["gross"] - t["cost"] for t in trades if t["side"] == s]
        w, l_ = sum(v for v in x if v > 0), -sum(v for v in x if v <= 0)
        out[k] = {"n": len(x), "win_rate": round(float(np.mean([v > 0 for v in x])), 3) if x else None, "pf_per_trade": round(w / l_, 3) if l_ > 0 else None,
                  "net_pct_a_trade": round(float(np.mean(x)) * 100, 4) if x else None}
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_combo_batch204.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 204 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch204", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch204.json"
    if res_file.exists():
        sys.exit("batch 204 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted(root.glob("NQ_*.csv.gz")) + [root / "news_calendar.csv"]
    prov = RG.provenance(Path(__file__), files + [data / "research" / "dtb3.csv"], base=root.parent)
    cut, st, sf = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["score_from"])
    nq = {k: v for k, v in H.day_arrays(F.load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"])).items() if st <= k < cut}
    if len(nq) < 1500 or max(nq) < pd.Timestamp("2026-03-25"):
        sys.exit(f"only {len(nq)} NQ days: not run, nothing recorded")
    news_f = root / "news_calendar.csv"
    if not news_f.exists():
        sys.exit("news_calendar.csv not in the futures root: not run, nothing recorded")
    global REL
    REL = B74.release_days(pd.read_csv(news_f))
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
           "last_bar": str(idx[-1].date()), "nq_days": len(nq), "release_days": len(REL), "results": {}, "trade_stats": {}, "regimes": {}, "yearly": {}, "corr": {},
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
        book.dropna().rename("ret").to_csv(folder / f"batch204_{name}.csv", header=True)
    res["reports"] = {"side_split": {n: side_split(B202.book_band(nq, n)) for n in SPEC["reports"]["side_split"]}}
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch204", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 204: rule P as a mix part, its release-day split, volatility-managed NQ (hindsight; asset futures)")
    print(json.dumps({k: res[k] for k in ("asset", "trials_after", "ledger_t_bar", "last_bar", "nq_days", "release_days")}))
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
    print("REPORTS " + json.dumps(res["reports"]))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))




# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def selftest() -> None:
    global REL
    nq = B202._fake(204, 400, True)
    d = sorted(nq)
    idx = pd.DatetimeIndex(d)
    days = {"NQ": nq}
    base = B202.book_band(nq, "fut_bandbreak_cpr")
    REL = {t["day"] for t in base[::3]}
    g, c, tr = book_series(days, "fut_bandbreak_cpr_quiet", idx)
    assert tr and len(tr) == len(base) - len(REL) and not {t["day"] for t in tr} & REL and all(t["book"] == "fut_bandbreak_cpr_quiet" for t in tr)
    ga, ca = F.daily_series(base, idx)
    gb, cb = F.daily_series(B84.book_first30(nq, "fut_first60_follow"), idx)
    gt, ct = F.daily_series(B68.book_trend(nq)[0], idx)
    g2, c2, _ = book_series(days, "fut_band_first60_mix", idx)
    g3, c3, _ = book_series(days, "fut_band_first60_trend_mix", idx)
    assert np.allclose(g2, 0.5 * ga + 0.5 * gb) and np.allclose(c2, 0.5 * ca + 0.5 * cb)
    assert np.allclose(g3, 0.3333 * ga + 0.3333 * gb + 0.3334 * gt) and np.allclose(c3, 0.3333 * ca + 0.3333 * cb + 0.3334 * ct)
    # volatility weight: capped at 2, uses only earlier closes, costs only when the weight changes
    v = book_volman(nq, "fut_volman_hold")
    assert v and all(0 < t["notional"] <= 2.0 for t in v) and v[0]["day"] == d[21]
    nq2 = dict(nq)
    nq2[d[-1]] = {**nq[d[-1]], "c": nq[d[-1]]["c"] * 1.03}
    v2 = book_volman(nq2, "fut_volman_hold")
    assert [t["notional"] for t in v] == [t["notional"] for t in v2] and v[-1]["gross"] != v2[-1]["gross"]
    assert abs(v[1]["cost"] - abs(v[1]["notional"] - v[0]["notional"]) * 1.0 / v[1]["entry"]) < 1e-12
    calm = {k: {**a, "c": np.full(len(a["c"]), 20000.0 * (1 + 1e-4 * (i % 2)))} for i, (k, a) in enumerate(sorted(nq.items()))}
    assert all(t["notional"] == 2.0 for t in book_volman(calm, "fut_volman_hold")[5:])            # tiny volatility: the cap binds
    vt = book_volman(nq, "fut_volman_trend")
    assert len(vt) < len(v) and {t["day"] for t in vt if t["notional"] > 0} <= {t["day"] for t in v}
    s = side_split([{"side": 1, "gross": 0.01, "cost": 0.0}, {"side": 1, "gross": -0.01, "cost": 0.0}, {"side": -1, "gross": 0.02, "cost": 0.0}])
    assert s["long"] == {"n": 2, "win_rate": 0.5, "pf_per_trade": 1.0, "net_pct_a_trade": 0.0} and s["short"]["n"] == 1
    print(json.dumps({"quiet_trades": len(tr), "volman_days": len(v), "volman_trend_days": len(vt)}))
    print("selftest ok")


if __name__ == "__main__":
    main()
