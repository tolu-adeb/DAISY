"""Batch 206 (docs/29, "Batch 206: long NQ 07:00 to 07:29 after an upside band break the session before"), server
runner, protocol v3.3. Registered first. Asset futures, holding style intraday.

Found by the NQ states scan (report only, Dec 13 2026): of 754 cells, one survived the walk-forward rule. On sessions
that follow a session whose morning closed a 15-minute bar ABOVE the Sequencing band (batch 202's signal, no CPR
filter), the 07:00 to 07:29 ET half hour of NQ was up in every check year (check t 2.58, 3.14, 2.50, 2.98; +2.8 to
+5.8 bps; forward t 5.6; 6 of 7 years). The sign-flip null gave 0.25 survivors on average and at most 1, so one
survivor is more than chance usually gives but within what it can give. LABEL: found by scan (the scan saw the whole
sample, so the full-sample score here is not new evidence; forward paper is).

One counted trial, NQ front month, 1-minute bars, 2020-01-02 to 2026-03-31:
  fut_yday_band_0700   if the previous session had an upside band break (B202.signal, cpr False, on that session's
                       own levels), buy at the open of the first bar at or after 07:00 ET (within 5 minutes) and sell
                       at the close of the last bar at or before 07:29. No stop. 4x notional (a 30-minute hold; the
                       size does not change Sharpe). Cost 1 point a side, stress 2x/3x.
Free report: the mirror (short 07:00 to 07:29 after a downside break), which the scan only put on its watch list; no
trial, nothing selected from it.

  cd ~/abg-next && .venv/bin/python scripts/fut_yday_band_batch206.py fetch | fingerprint | run
  python scripts/fut_yday_band_batch206.py selftest        # synthetic minutes, no data, no ledger
Writes research/books/batch206.json ("asset": "futures") and batch206_<name>.csv. Research, not advice.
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
import fut_es_mix_batch89 as B89  # noqa: E402  (stats_plus: unchanged)
import fut_bandbreak_batch202 as B202  # noqa: E402  (levels and band signal: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch206", "protocol": "v3.3", "asset": "futures", "markets": ["NQ"],
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-03-02",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29); no clean exam window is left, forward paper is the exam", "tick": 0.25,
    "books": {"fut_yday_band_0700": {"mkt": "NQ", "state": "batch202 signal cpr False on the previous session, side +1", "enter": "07:00", "exit": "07:29",
                                     "notional": 4.0, "hold_style": "intraday", "label": "found by scan (nq_states_scan A_band_up_yday 07:00)"}},
    "reports": {"mirror": {"state_side": -1, "trade_side": -1}},
    "monthly_goals": {"goal_10pct_month": 0.10, "stretch_1_2x_month": 0.20, "size": "4x notional for half an hour"},
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 599, "this_batch": 1, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
MIN = H.MIN
stats_plus = B89.stats_plus


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 206 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- the rule

def book_0700(nq: dict, state_side: int = 1, trade_side: int = 1, name: str = "fut_yday_band_0700") -> list[dict]:
    """Trade the 07:00-07:29 half hour on sessions whose PREVIOUS session broke the band on state_side."""
    p = SPEC["books"]["fut_yday_band_0700"]
    t0, t1 = MIN(p["enter"]), MIN(p["exit"])
    lv = B202.levels(nq)
    out, prev = [], None
    for day in sorted(nq):
        a = nq[day]
        if prev == state_side:
            i0 = int(np.searchsorted(a["mm"], t0, side="left"))
            i1 = int(np.searchsorted(a["mm"], t1, side="right")) - 1
            if i0 < len(a["mm"]) and a["mm"][i0] <= t0 + 5 and i1 > i0 and a["mm"][i1] >= t1 - 5:
                t = F._trade(day, "NQ", trade_side, float(a["o"][i0]), float(a["c"][i1]), p["notional"], name)
                t.update({"exit_kind": "time"})
                out.append(t)
        o = lv.get(day)                                                   # today's own break, read only after today's trade
        s = B202.signal(a, o, False) if o and o["sigma"] > 0 else None
        prev = s[0] if s else 0
    return out


def book_series(days: dict, name: str, idx: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series, list[dict]]:
    tr = book_0700(days["NQ"])
    g, c = F.daily_series(tr, idx)
    return g, c, tr


def mirror_report(nq: dict) -> dict:
    r = SPEC["reports"]["mirror"]
    x = np.array([t["gross"] - t["cost"] for t in book_0700(nq, r["state_side"], r["trade_side"], "mirror")])
    if len(x) < 30:
        return {"n": int(len(x))}
    return {"n": int(len(x)), "net_bps_a_trade_at_4x": round(float(x.mean() * 1e4), 2), "t": round(float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))), 2),
            "win_rate": round(float((x > 0).mean()), 3)}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_yday_band_batch206.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 206 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch206", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch206.json"
    if res_file.exists():
        sys.exit("batch 206 already ran; a rerun would be a new trial. Register a new batch instead")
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
        book.dropna().rename("ret").to_csv(folder / f"batch206_{name}.csv", header=True)
    res["reports"] = {"mirror_short_after_down_break": mirror_report(nq)}
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch206", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 206: long NQ 07:00-07:29 after an upside band break the session before (found by the states scan; asset futures)")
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
    print("REPORTS " + json.dumps(res["reports"]))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))




# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def selftest() -> None:
    nq = B202._fake(206, 400, False)
    d = sorted(nq)
    lv = B202.levels(nq)
    brk = {k: (B202.signal(nq[k], lv[k], False) or (0, 0))[0] for k in lv}
    tr = book_0700(nq)
    assert tr and all(brk.get(d[d.index(t["day"]) - 1]) == 1 for t in tr)            # only after an upside break the session before
    assert len(tr) == sum(1 for i, k in enumerate(d[1:], 1) if brk.get(d[i - 1]) == 1)
    a = nq[tr[0]["day"]]
    i0, i1 = int(np.searchsorted(a["mm"], 420)), int(np.searchsorted(a["mm"], 449, side="right")) - 1
    assert a["mm"][i0] == 420 and a["mm"][i1] == 449 and tr[0]["entry"] == a["o"][i0] and tr[0]["exit"] == a["c"][i1] and tr[0]["notional"] == 4.0
    # no look-ahead: changing a session after 07:29 leaves that session's own trade untouched
    k = tr[5]["day"]
    nq2 = dict(nq)
    late = nq[k]["mm"] > 449
    nq2[k] = {**nq[k], "c": np.where(late, nq[k]["c"] * 1.05, nq[k]["c"]), "h": np.where(late, nq[k]["h"] * 1.06, nq[k]["h"])}
    tr2 = {t["day"]: t for t in book_0700(nq2)}
    assert tr2[k]["gross"] == tr[5]["gross"]
    m = book_0700(nq, -1, -1, "mirror")
    assert m and all(t["side"] == -1 for t in m) and not {t["day"] for t in m} & {t["day"] for t in tr}
    print(json.dumps({"trades": len(tr), "mirror_trades": len(m), "mirror": mirror_report(nq)}))
    print("selftest ok")


if __name__ == "__main__":
    main()
