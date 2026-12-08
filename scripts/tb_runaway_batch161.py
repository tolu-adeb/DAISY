"""Batch 161 (docs/29, "Batch 161: TB-ICT runaway momentum, stop-entry"), server runner, protocol v3.3.
Registered first. HINDSIGHT, 1 counted trial (Toluwani, card "All three", Dec 8 2026 12:29 PM ET; an exception to the
futures-batch pause, stated on the card). Idea: the bot's runaway ideas (price already past the entry, "don't chase")
look like its best moves; test chasing them on our own signals.

Signals: batch 79's tb_fit_all model exactly (scripts/tb_fit_batch79.py: 18 features, L2 logistic fitted May 4 - Jul 31
2026, same cutoff, same day rules: max trades, losers, day loss, cooldown).
  tb_runaway_stop  after a model signal minute (side s): a stop order 1 tick beyond that minute's extreme (high for a
                   long, low for a short), live 30 minutes from the minute's close. Cancelled if price first trades back
                   to that minute's open (the move's start, our stand-in for the zone). Fill at the trigger, or the
                   sub-bar open when it gaps past, plus 1 tick stop slippage. Stop = batch 79's swing stop from the fill
                   (20-60 pts); all out at 1R (batch 161's exit, the paper books' T1); flat 15:58. 1 NQ point a side.
Fills: 1-second bars where stored, else 1-minute. Test 2020-01-06 to 2026-03-31; tiers carry "(hindsight)". Report only:
Aug 1 - Oct 22 2026 check months (already used), NQ buy and hold. Trials 1 (533 -> 534).

  cd ~/abg-next && .venv/bin/python scripts/tb_runaway_batch161.py fetch | fingerprint | run
  python scripts/tb_runaway_batch161.py selftest           # synthetic minutes, no data, no ledger
Writes research/books/batch161.json ("asset": "futures") and batch161_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import copy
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
import tb_fit_batch79 as B

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch161", "protocol": "v3.3", "asset": "futures", "market": "NQ", "lab": "c4ddb74b2d", "hindsight": True,
    "base": {"script": "scripts/tb_fit_batch79.py", "fingerprint": B.fingerprint(), "model": "tb_fit_all"},
    "books": {"tb_runaway_stop": {"t1_share": 1.0, "t2_r": 1.0, "trigger_ticks": 1, "live_min": 30, "cancel": "signal_minute_open",
                                  "entry_slip_ticks": 1}},
    "check": B.SPEC["check"], "test": B.SPEC["test"], "min_days": 200, "pts_goal": 30.0, "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 533, "this_batch": 1, "alpha": 0.05},
}
NAMES = list(SPEC["books"])


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 161 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def runaway_day(a: dict, day: pd.Timestamp, sb: dict, sigs: list[tuple], p: dict) -> list[dict]:
    """batch 79's trade_day with a stop-entry in place of the market entry (see the docstring)."""
    q = B.SPEC["trade"]
    mm, tick = a["mm"], B.TICK
    out, busy_until, losers, day_pts, last_entry = [], -1, 0, 0.0, {1: -99, -1: -99}
    for m, s in sigs:
        if len(out) >= q["max_trades"] or losers >= q["max_losers"] or day_pts <= -q["max_day_loss_pts"]:
            break
        t_close = (m + 1) * 60
        if t_close <= busy_until or m - last_entry[s] < q["cooldown_min"]:
            continue
        i = int(np.searchsorted(mm, m))
        if i >= len(mm) or mm[i] != m:
            continue
        trig = (a["h"][i] + p["trigger_ticks"] * tick) if s > 0 else (a["l"][i] - p["trigger_ticks"] * tick)
        back = a["o"][i]
        k = int(np.searchsorted(sb["t"], t_close))
        k_fill, entry = None, None
        while k < len(sb["t"]) and sb["t"][k] < t_close + p["live_min"] * 60:
            hi, lo, op = sb["h"][k], sb["l"][k], sb["o"][k]
            if (lo <= back) if s > 0 else (hi >= back):          # back to the start of the move first (same sub-bar: cancel wins)
                break
            if (hi >= trig) if s > 0 else (lo <= trig):
                base = max(trig, op) if s > 0 else min(trig, op)
                k_fill, entry = k, float(base + s * p["entry_slip_ticks"] * tick)
                break
            k += 1
        if k_fill is None:
            continue
        stop = B.swing_stop(a, i, s, entry)
        if stop is None or abs(entry - stop) > q["stop_max_pts"]:
            continue
        R = abs(entry - stop)
        g_r, kind, k_end = B.manage(sb, k_fill, s, entry, stop)
        cost_r = 2 * B.SPEC["cost_pts_side"] / R
        pts = g_r * R
        out.append({"day": day, "m": int(m), "side": s, "entry": entry, "stop_pts": R, "gross_r": g_r, "cost_r": cost_r,
                    "pts_gross": pts, "pts_cost": 2 * B.SPEC["cost_pts_side"], "gross": q["risk"] * g_r, "cost": q["risk"] * cost_r,
                    "exit": kind, "hold_min": round((sb["t"][k_end] - sb["t"][k_fill]) / 60, 1), "notional": q["risk"] * entry / R,
                    "wait_min": round((sb["t"][k_fill] - t_close) / 60, 1)})
        busy_until = int(sb["t"][k_end])
        last_entry[s] = m
        losers += (g_r - cost_r) < 0
        day_pts += pts - 2 * B.SPEC["cost_pts_side"]
    return out


def trades_for(name: str, days: dict, sigs: dict, w1s: dict) -> list[dict]:
    """runaway_day over the signal days, with this book's exits patched into batch 79's settings for the call only."""
    p = SPEC["books"][name]
    keep = B.SPEC["trade"]
    B.SPEC["trade"] = {**copy.deepcopy(keep), "t1_share": p["t1_share"], "t2_r": p["t2_r"]}
    try:
        out = []
        for d, ss in sigs.items():
            if d in days:
                out += runaway_day(days[d], d, B.sub_bars(days[d], d, w1s), ss, p)
        return out
    finally:
        B.SPEC["trade"] = keep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/tb_fit2_batch161.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    if argv[0] == "fetch":
        return B.main(["fetch"])
    sys.path.insert(0, str(ROOT))
    import cost_stress as CS
    import edge_stats as ES
    import fut_hours_batch50 as H
    import fut_search_batch48 as F
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    from overlay_test import tbill

    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 161 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch161", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch161.json"
    if res_file.exists():
        sys.exit("batch 161 already ran; a rerun would be a new trial. Register a new batch instead")
    lp = B.log_path()
    if lp is None or not lp.exists():
        sys.exit("signal log not found: not run, nothing recorded")
    root = F.fut_root()
    log = B.load_log(lp)
    prov = RG.provenance(Path(__file__), sorted(root.glob("NQ_*.csv.gz")) + [lp, data / "research" / "dtb3.csv"], base=Path("~").expanduser())
    fit_lo, fit_hi = pd.Timestamp(B.SPEC["fit"][0]), pd.Timestamp(B.SPEC["fit"][1]) + pd.Timedelta(days=1)
    chk_lo, chk_hi = pd.Timestamp(SPEC["check"][0]), pd.Timestamp(SPEC["check"][1]) + pd.Timedelta(days=1)
    tst = SPEC["test"]
    t_lo, t_hi, sf = pd.Timestamp(tst["since"]), pd.Timestamp(tst["until"]), pd.Timestamp(tst["score_from"])
    days_all = B.load_days(root, "2019-12-01", B.SPEC["never_from"])
    rows_fc = B.build_rows(days_all, fit_lo, chk_hi)
    fit_m, chk_m = (rows_fc["day"] < fit_hi).values, (rows_fc["day"] >= chk_lo).values
    cont = log[log["model"] == B.SPEC["log"]["model"]]
    target = float(len(cont[cont["day"] < fit_hi]) / max(rows_fc.loc[fit_m, "day"].nunique(), 1))
    y, keep = B.label(rows_fc, log, "all")
    mdl = B.fit_logistic(rows_fc[B.FEATURES].values[fit_m & keep], y[fit_m & keep], B.SPEC["model"]["lambda"], B.SPEC["model"]["newton_steps"])
    p_fc = B.score(mdl, rows_fc[B.FEATURES].values)
    cut = B.pick_cutoff(rows_fc[fit_m], p_fc[fit_m], target)
    print("PROGRESS 1/4 model " + json.dumps({"cutoff": round(cut, 5), "auc_fit": B.auc(p_fc[fit_m & keep], y[fit_m & keep])}))
    w1s_ex = B.load_1s(chk_lo, chk_hi)
    sig_chk = B.signals_from(rows_fc[chk_m], p_fc[chk_m], cut)
    res = {"batch": SPEC["batch"], "asset": "futures", "desk": "futures", "lab": SPEC["lab"], "hindsight": True, "fingerprint": fingerprint(),
           "cutoff": cut, "check": {}, "results": {}, "trade_stats": {}, "regimes": {}, "yearly": {}, "provenance": prov}
    for name in NAMES:
        st_ = B.trade_stats(trades_for(name, days_all, sig_chk, w1s_ex))
        res["check"][name] = {k: v for k, v in st_.items() if k not in ("by_year_avg_r_net", "by_year_trades")}
    print("PROGRESS 2/4 check months " + json.dumps(res["check"], default=str))
    del rows_fc, w1s_ex
    rows_t = B.build_rows(days_all, t_lo, t_hi)
    w1s = B.load_1s(t_lo, t_hi)
    sig_t = B.signals_from(rows_t, B.score(mdl, rows_t[B.FEATURES].values), cut)
    print("PROGRESS 3/4 test signals " + json.dumps({"days": len(sig_t), "windows_1s": len(w1s)}))
    store = BarStore.from_settings(s)
    spy = store.frame("SPY")["close"].sort_index()
    spy = spy[spy.index < t_hi]
    idx = spy.index[spy.index >= t_lo]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    bh_raw = H.buy_hold(H.load_all(root, tst["since"], tst["until"]), idx)
    bhs = F.simple_stats((rf + bh_raw.fillna(0.0))[idx >= sf], rf)
    res["results"]["nq_buy_hold"] = {**bhs, "reference": True}
    for name in NAMES:
        trades = trades_for(name, days_all, sig_t, w1s)
        g, c = B.daily_series(trades, idx)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ts_ = B.trade_stats(trades)
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "last": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"),
                   "alpha_t": a.get("alpha_t"), "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe_before_costs": B._sharpe(g[g.index >= sf])})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(name, stt)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        tier = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                else "close to goal" if base and rs >= 0.8 else "below")
        sc["v32_significant"], sc["min_events_ok"], sc["hindsight"] = sig, ts_.get("days_traded", 0) >= SPEC["min_days"], True
        sc["tier_v33"] = "not in data" if not sc["min_events_ok"] else tier + (" (hindsight)" if tier != "below" else "")
        sc["stretch_2_0"], sc["near_stretch"] = rs >= 2.0, rs >= 1.8
        pts = ts_.get("nq_pts_per_contract_net")
        sc["asset"] = "futures"
        sc["futures"] = {"instrument": "NQ (E-mini Nasdaq-100), front month", "contract_multiplier_usd": 20.0, "points_per_trade": pts,
                         "usd_per_contract_per_trade": None if pts is None else round(pts * 20.0, 2), "cost_per_contract_usd": 40.0,
                         "trades": ts_.get("trades"), "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"),
                         "benchmark": "NQ buy and hold", "benchmark_sharpe": bhs["sharpe"], "benchmark_cagr": bhs["cagr"], "hold_style": "intraday",
                         "avg_hold_min": ts_.get("avg_hold_min"), "pts_goal": SPEC["pts_goal"], "goal_30pts": ts_.get("goal_30pts"),
                         "points_per_trade_gross": ts_.get("nq_pts_per_contract_gross")}
        res["results"][name], res["trade_stats"][name] = sc, ts_
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        book.dropna().rename("ret").to_csv(folder / f"batch161_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch161", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 161: TB-ICT runaway momentum, stop-entry (hindsight)")
    print("PROGRESS 4/4 scored")
    keys = ("from", "last", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "recent_max_dd", "alpha_t", "dsr", "sharpe_before_costs", "checks", "tier_v33", "min_events_ok", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
        print("YEARLY " + name + " " + json.dumps(res["yearly"][name]))
    print("REFERENCE nq_buy_hold " + json.dumps(res["results"]["nq_buy_hold"], default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """On batch 79's synthetic days: every fill is at or beyond its trigger, never after a cancel, exits never beyond +1R,
    and batch 79's settings are restored. Plus one hand-made day each for fill, cancel and timeout."""
    days = B._fake(7, 120, True)
    keys = sorted(days)
    rows = B.build_rows(days, keys[20], keys[-1] + pd.Timedelta(days=1))
    y = ((rows["body_ratio"] > 0.6) & (rows["body_rel"] > 2.5) & (rows["open_pos"] > 0)).astype(float).values
    mdl = B.fit_logistic(rows[B.FEATURES].values, y, 1.0, 25)
    p = B.score(mdl, rows[B.FEATURES].values)
    sigs = B.signals_from(rows, p, B.pick_cutoff(rows, p, 2.0))
    before = copy.deepcopy(B.SPEC["trade"])
    a = pd.DataFrame(trades_for("tb_runaway_stop", days, sigs, {}))
    assert B.SPEC["trade"] == before, "batch 79 settings not restored"
    assert len(a) > 5 and (a["gross_r"] <= 1.0 + 1e-9).all(), "a trade beyond +1R"
    assert (a["wait_min"] <= 30).all() and a["stop_pts"].between(20, 60 + 2).all()
    for _, t in a.iterrows():                                         # fill is beyond the signal minute's extreme
        d = days[t["day"]]
        i = int(np.searchsorted(d["mm"], t["m"]))
        assert (t["entry"] > d["h"][i]) if t["side"] > 0 else (t["entry"] < d["l"][i]), "fill inside the signal minute"
    bp = SPEC["books"]["tb_runaway_stop"]
    d0 = keys[50]
    x = {k: np.array(v, copy=True) if isinstance(v, np.ndarray) else v for k, v in days[d0].items()}
    i = int(np.searchsorted(x["mm"], 600))                            # 10:00 signal minute, long
    sb = lambda: {"t": x["mm"][(x["mm"] >= 570) & (x["mm"] < 960)] * 60, **{c: x[c][(x["mm"] >= 570) & (x["mm"] < 960)] for c in "ohlc"}}
    x["o"][i], x["h"][i], x["l"][i], x["c"][i] = 100.0, 110.0, 99.0, 109.0
    x["o"][i + 1:i + 40], x["h"][i + 1:i + 40], x["l"][i + 1:i + 40], x["c"][i + 1:i + 40] = 105.0, 106.0, 104.0, 105.0
    assert runaway_day(x, d0, sb(), [(600, 1)], bp) == [], "filled without reaching the trigger (timeout case)"
    x["l"][i + 3] = 99.5                                              # back to the move's start, then up through the trigger
    x["h"][i + 5] = 120.0
    assert runaway_day(x, d0, sb(), [(600, 1)], bp) == [], "filled after a cancel"
    x["l"][i + 3] = 104.0                                             # no return: fills at trigger + 1 tick slippage
    x["l"][i - 30:i - 5] = np.minimum(x["l"][i - 30:i - 5], 80.0)     # a swing low 30 pts below for the stop
    f = runaway_day(x, d0, sb(), [(600, 1)], bp)
    assert len(f) == 1 and f[0]["entry"] == 110.0 + 2 * B.TICK and f[0]["wait_min"] == 4.0, f
    print(json.dumps({"trades": len(a), "exits": a["exit"].value_counts().to_dict(), "median_wait_min": float(a["wait_min"].median())}))
    print("selftest ok")


if __name__ == "__main__":
    main()
