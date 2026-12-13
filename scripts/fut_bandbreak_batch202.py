"""Batch 202 (docs/29, "Batch 202: the six-indicator handoff's morning band break on NQ and ES"), server runner,
protocol v3.3. Registered first. Asset futures, holding style intraday.

Toluwani (Dec 13 2026) handed over a separate study of six TradingView indicators on NQ (about 6,300 rule
configurations, 2011 to 2026). One rule survived there, "rule P": a 15-minute close beyond the 09:30 open +/- 1 sigma
band, taken only on the CPR side. Its own sealed window (2023 to mid-2026) is spent, and this sample (2020-01-02 to
2026-03-31) overlaps the years it was tuned and tested on, so every book here is labelled HINDSIGHT (found in the
handoff). His card pick: "Gap checks plus forward paper" (lifts the futures pause for this work only).

Four counted trials (front month, 1-minute bars; rule frozen in the handoff on 2026-12-12 and copied, not re-tuned):
  fut_bandbreak_cpr      NQ. Band = 09:30 open +/- sigma, sigma = population sd of the last 20 sessions' morning moves
                         (09:30 open to the last close before 13:00, points). Signal = a 15-minute bar opening 09:30 to
                         12:45 closes beyond the band and the bar before it in the block did not. Long only if that
                         close is above the CPR top, short only below its bottom (floor pivots on the prior globex
                         session: PP=(H+L+C)/3, mid=(H+L)/2, top/bottom = max/min(mid, 2PP-mid), C = last close before
                         16:00). Enter at the next minute's open, one trade a day. Stop 0.25 x ADR20 from the fill
                         (ADR20 = mean high-low of the prior 20 globex sessions), one tick slip or the bar's open if it
                         opened through; otherwise out at the 15:59 close. 2x notional, as the other morning books.
  fut_bandbreak          NQ. The same without the CPR filter (the handoff saw it do better on its sealed window; that
                         observation is why it is a separate counted trial here and not a swap).
  fut_bandbreak_cpr_es   ES. fut_bandbreak_cpr unchanged; ES 0.5 point a side.
  fut_bandbreak_es       ES. fut_bandbreak unchanged.
Free reports in the same result file (no trials, nothing selected from them):
  news_split   each book's trades on high-impact release days (batch 74's definition) against other days.
  corr         daily correlation with batch 84's 10:30 rule and batch 109's scale-in (0.7 or more = the same edge).
  fills_1s     NQ entries before 11:30: the 1-second price 2 and 5 seconds after the fill minute opens, against the
               1-minute open the back-test fills at (points, signed so that positive = a worse fill).
Shortcuts: half days are skipped (no 15:59 bar; the handoff exited at the early halt); on a roll day the CPR books skip
the day (prior-session levels are on the old contract; the handoff used back-adjusted prices). Upgrade both only if a
book is kept. Costs NQ 1 point / ES 0.5 point a side, stress 2x/3x.

  cd ~/abg-next && .venv/bin/python scripts/fut_bandbreak_batch202.py fetch | fingerprint | run
  python scripts/fut_bandbreak_batch202.py selftest        # synthetic minutes, no data, no ledger
Writes research/books/batch202.json ("asset": "futures") and batch202_<name>.csv. Research, not advice.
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
import fut_first30_batch82 as B82  # noqa: E402  (walk: stop on every bar, time exit; unchanged)
import fut_es_mix_batch89 as B89  # noqa: E402  (stats_plus with the ES lines: unchanged)
import fut_inputs_batch74 as B74  # noqa: E402  (release_days: unchanged)
import fut_scalp_batch52 as S  # noqa: E402  (1-second window loader: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch202", "protocol": "v3.3", "asset": "futures", "markets": ["NQ", "ES"],
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-03-02",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29); no clean exam window is left, forward paper is the exam", "tick": 0.25,
    "rule": {"block": ["09:30", "13:00"], "signal_bars_open": ["09:30", "12:45"], "bar_min": 15, "sigma_lookback": 20, "band_k": 1.0,
             "adr_lookback": 20, "stop_adr": 0.25, "exit": "15:59", "settle_before": "16:00", "one_trade_a_day": True,
             "frozen": "six-indicator handoff final.py, 2026-12-12"},
    "books": {
        "fut_bandbreak_cpr": {"mkt": "NQ", "cpr": True, "notional": 2.0, "hold_style": "intraday", "label": "hindsight (found in the handoff)"},
        "fut_bandbreak": {"mkt": "NQ", "cpr": False, "notional": 2.0, "hold_style": "intraday", "label": "hindsight (found in the handoff)"},
        "fut_bandbreak_cpr_es": {"mkt": "ES", "cpr": True, "notional": 2.0, "hold_style": "intraday", "label": "hindsight (found in the handoff)"},
        "fut_bandbreak_es": {"mkt": "ES", "cpr": False, "notional": 2.0, "hold_style": "intraday", "label": "hindsight (found in the handoff)"},
    },
    "reports": {"news_split": "batch74 release_days", "corr": ["batch84_fut_first60_follow.csv", "batch109_fut_morning_scale_in.csv"],
                "same_edge_corr": 0.7, "fills_1s": {"window": "am", "seconds_after": [2, 5]}},
    "monthly_goals": {"goal_10pct_month": 0.10, "stretch_1_2x_month": 0.20, "size": "2x notional, as tested"},
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 590, "this_batch": 4, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["tick"]
MIN = H.MIN
RTH0, RTHX = MIN("09:30"), MIN("15:59")
stats_plus = B89.stats_plus


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 202 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- the rule

def day_facts(a: dict) -> dict | None:
    """One globex session's own numbers: range, settle, morning move. None when the morning block is missing."""
    R = SPEC["rule"]
    mm = a["mm"]
    blk = (mm >= MIN(R["block"][0])) & (mm < MIN(R["block"][1]))
    if blk.sum() < 150:
        return None
    pre = mm < MIN(R["settle_before"])
    return {"hi": float(a["h"].max()), "lo": float(a["l"].min()), "settle": float(a["c"][pre][-1] if pre.any() else a["c"][-1]),
            "open": float(a["o"][blk][0]), "move": float(a["c"][blk][-1] - a["o"][blk][0]), "sym": a.get("sym")}


def levels(days: dict) -> dict:
    """{day: band sigma, ADR20 and CPR top/bottom}, each from EARLIER sessions only."""
    R = SPEC["rule"]
    out, hist = {}, []
    for day in sorted(days):
        f = day_facts(days[day])
        if f is None:
            continue
        n = max(R["sigma_lookback"], R["adr_lookback"])
        if len(hist) >= n:
            p = hist[-1]
            pp, mid = (p["hi"] + p["lo"] + p["settle"]) / 3, (p["hi"] + p["lo"]) / 2
            out[day] = {"open": f["open"], "sigma": float(np.std([h["move"] for h in hist[-R["sigma_lookback"]:]])),   # population sd
                        "adr": float(np.mean([h["hi"] - h["lo"] for h in hist[-R["adr_lookback"]:]])),
                        "tc": max(mid, 2 * pp - mid), "bc": min(mid, 2 * pp - mid), "rolled": p["sym"] != f["sym"]}
        hist.append(f)                                                    # today joins the history after its own levels
    return out


def signal(a: dict, lv: dict, cpr: bool) -> tuple[int, int] | None:
    """(side, entry minute) of the day's first qualifying 15-minute close, or None."""
    R = SPEC["rule"]
    up, dn = lv["open"] + R["band_k"] * lv["sigma"], lv["open"] - R["band_k"] * lv["sigma"]
    prev = None
    for t0 in range(MIN(R["signal_bars_open"][0]), MIN(R["signal_bars_open"][1]) + 1, R["bar_min"]):
        m = (a["mm"] >= t0) & (a["mm"] < t0 + R["bar_min"])
        if not m.any():
            prev = None
            continue
        c = float(a["c"][m][-1])
        e = 1 if c > up and (prev is None or prev <= up) else -1 if c < dn and (prev is None or prev >= dn) else 0
        prev = c
        if e and (not cpr or (e > 0 and c > lv["tc"]) or (e < 0 and c < lv["bc"])):
            return e, t0 + R["bar_min"]
    return None


def book_band(days: dict, name: str) -> list[dict]:
    p, R = SPEC["books"][name], SPEC["rule"]
    out = []
    lvs = levels(days)
    for day, lv in lvs.items():
        a = days[day]
        if lv["sigma"] <= 0 or (p["cpr"] and lv["rolled"]):
            continue
        s = signal(a, lv, p["cpr"])
        if s is None:
            continue
        side, tm = s
        i0 = int(np.searchsorted(a["mm"], tm, side="left"))
        if i0 >= len(a["mm"]) or a["mm"][i0] > tm + 5:
            continue
        e = float(a["o"][i0])
        w = B82.walk(a, i0, side, e - side * R["stop_adr"] * lv["adr"], MIN(R["exit"]))
        if w:
            t = F._trade(day, "NQ", side, e, w[0], p["notional"], name)
            t.update({"mkt": p["mkt"], "cost": p["notional"] * 2 * SPEC["cost_pts_side"][p["mkt"]] / e, "exit_kind": w[1], "t_in": int(a["mm"][i0])})
            out.append(t)
    return out


def book_series(days: dict, name: str, idx: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series, list[dict]]:
    tr = book_band(days[SPEC["books"][name]["mkt"]], name)
    g, c = F.daily_series(tr, idx)
    return g, c, tr


# ---------------------------------------------------------------- free reports (no trials)

def news_split(trades: list[dict], rel: set) -> dict:
    out = {}
    for k, pick in (("release_days", True), ("other_days", False)):
        x = [t["gross"] - t["cost"] for t in trades if (t["day"] in rel) == pick]
        w, l_ = sum(v for v in x if v > 0), -sum(v for v in x if v <= 0)
        out[k] = {"n": len(x), "net_pct_a_trade": round(float(np.mean(x)) * 100, 4) if x else None, "win_rate": round(float(np.mean([v > 0 for v in x])), 3) if x else None,
                  "pf_per_trade": round(w / l_, 3) if l_ > 0 else None}
    return out


def fills_1s(trades: list[dict], wins: dict) -> dict:
    """NQ entries inside the stored morning 1-second window: later 1-second closes against the fill minute's first price."""
    secs = SPEC["reports"]["fills_1s"]["seconds_after"]
    d = {s: [] for s in secs}
    for t in trades:
        a = wins.get((t["day"], SPEC["reports"]["fills_1s"]["window"]))
        k = (t["t_in"] - RTH0) * 60
        if a is None or k < 0 or k + max(secs) >= a["n"]:
            continue
        for s in secs:
            d[s].append(t["side"] * (a["c"][k + s] - a["o"][k]))        # positive = paid more than the back-test fill
    return {f"plus_{s}s": {"n": len(v), "mean_pts": round(float(np.mean(v)), 3) if v else None, "median_pts": round(float(np.median(v)), 3) if v else None,
                           "p90_pts": round(float(np.quantile(v, 0.9)), 3) if v else None} for s, v in d.items()}


def chi2_2x2(a: int, b: int, c: int, d: int) -> dict:
    """Pearson chi-squared for [[a, b], [c, d]] (1 degree of freedom, no continuity correction)."""
    from math import erfc, sqrt
    n = a + b + c + d
    den = (a + b) * (c + d) * (a + c) * (b + d)
    if not den:
        return {"chi2": None, "p": None, "n": n}
    x = n * (a * d - b * c) ** 2 / den
    return {"chi2": round(x, 3), "p": round(erfc(sqrt(x / 2)), 4), "n": n}


def anova_f(groups: list[np.ndarray], shuffles: int = 2000, seed: int = 202) -> dict:
    """One-way ANOVA F across groups; p from shuffling the group labels (no normal assumption)."""
    groups = [np.asarray(g, float) for g in groups if len(g) >= 2]
    if len(groups) < 2:
        return {"f": None, "p": None}
    x, sizes = np.concatenate(groups), [len(g) for g in groups]
    cuts = np.cumsum(sizes)[:-1]

    def f(v):
        gs = np.split(v, cuts)
        between = sum(len(g) * (g.mean() - v.mean()) ** 2 for g in gs) / (len(gs) - 1)
        within = sum(((g - g.mean()) ** 2).sum() for g in gs) / (len(v) - len(gs))
        return between / within if within > 0 else 0.0
    f0, rng = f(x), np.random.default_rng(seed)
    p = (1 + sum(f(rng.permutation(x)) >= f0 for _ in range(shuffles))) / (shuffles + 1)
    return {"f": round(float(f0), 3), "p": round(float(p), 4), "groups": len(groups)}


def group_tests(trades: list[dict], rel: set) -> dict:
    """Do wins depend on news days or on the side (chi-squared)? Do net returns differ across years (ANOVA)?"""
    if not trades:
        return {}
    t = pd.DataFrame(trades)
    net, win = (t["gross"] - t["cost"]).values, ((t["gross"] - t["cost"]) > 0).values
    isrel, long_ = t["day"].isin(rel).values, (t["side"] > 0).values
    tab = lambda g: chi2_2x2(int((win & g).sum()), int((~win & g).sum()), int((win & ~g).sum()), int((~win & ~g).sum()))  # noqa: E731
    yrs = pd.to_datetime(t["day"]).dt.year.values
    return {"win_by_release_day_chi2": tab(isrel), "win_by_side_chi2": tab(long_), "net_by_year_anova": anova_f([net[yrs == y] for y in np.unique(yrs)]),
            "reading": "descriptive only: p values are not corrected for the trial count and decide nothing"}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_bandbreak_batch202.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 202 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch202", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch202.json"
    if res_file.exists():
        sys.exit("batch 202 already ran; a rerun would be a new trial. Register a new batch instead")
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
    for f in SPEC["reports"]["corr"]:
        if (folder / f).exists():
            others[f.split("_", 1)[1][:-4]] = pd.read_csv(folder / f, index_col=0, parse_dates=True).iloc[:, 0]
    news_f = root / "news_calendar.csv"
    rel = B74.release_days(pd.read_csv(news_f)) if news_f.exists() else None
    try:                                                                 # report only: a missing 1-second folder must not stop the counted run
        wins = {k: v for k, v in S.load_windows(S.root_1s()).items() if k[1] == SPEC["reports"]["fills_1s"]["window"]}
    except Exception as e:  # noqa: BLE001
        wins = f"not in data ({type(e).__name__})"
    res["reports"] = {"news_split": {}, "group_tests": {}, "fills_1s": {}, "same_edge": {}}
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
        R_ = res["reports"]
        R_["news_split"][name] = news_split(trades, rel) if rel is not None else "not in data (no news_calendar.csv)"
        R_["group_tests"][name] = group_tests(trades, rel or set())
        R_["same_edge"][name] = {k: bool(v >= SPEC["reports"]["same_edge_corr"]) for k, v in res["corr"][name].items() if k.startswith("fut_")}
        if SPEC["books"][name]["mkt"] == "NQ":
            R_["fills_1s"][name] = fills_1s(trades, wins) if isinstance(wins, dict) else wins
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        res["monthly"][name] = {str(k): round(float(v), 5) for k, v in ((1 + r).groupby(r.index.to_period("M")).prod() - 1).items()}
        book.dropna().rename("ret").to_csv(folder / f"batch202_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch202", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 202: six-indicator handoff morning band break on NQ and ES, with and without CPR (hindsight; asset futures)")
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
    print("REPORTS " + json.dumps(res["reports"], default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))




# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake(seed: int, ndays: int, plant: bool) -> dict:
    """Random-walk minutes 18:00-16:59. plant=True: a morning move beyond 1 sd of the usual morning carries on."""
    rng = np.random.default_rng(seed)
    out, px = {}, 20000.0
    for i, gday in enumerate(pd.bdate_range("2020-01-02", periods=ndays)):
        mm = np.arange(-6 * 60, 17 * 60)
        vol = 3e-4
        r = rng.normal(0, vol, len(mm))
        if plant:
            am = (mm >= RTH0) & (mm < MIN("11:00"))
            r[(mm >= MIN("11:00")) & (mm <= RTHX)] += np.sign(r[am].sum()) * vol * 0.2 * (abs(r[am].sum()) > vol * 9)
        c = px * np.exp(np.cumsum(r))
        o = np.r_[px, c[:-1]]
        out[gday] = {"mm": mm, "o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": np.ones(len(mm)), "sym": "NQH1" if i % 60 else "NQM1"}
        px = c[-1]
    return out


def selftest() -> None:
    res = {}
    for plant in (False, True):
        nq = _fake(202, 500, plant)
        idx = pd.DatetimeIndex(sorted(nq))
        days = {"NQ": nq, "ES": nq}
        row = {}
        for name in NAMES:
            g, c, tr = book_series(days, name, idx)
            row[name] = {"trades": len(tr), "gross_sharpe": F._sharpe(g)}
            assert len({t["day"] for t in tr}) == len(tr), "more than one trade a day"
            mkt = SPEC["books"][name]["mkt"]
            assert all(t["mkt"] == mkt and abs(t["cost"] - 2.0 * 2 * SPEC["cost_pts_side"][mkt] / t["entry"]) < 1e-15 for t in tr)
        res[f"plant_{plant}"] = row
    print(json.dumps(res, indent=1))
    for k in NAMES:
        assert (res["plant_True"][k]["gross_sharpe"] or 0) > (res["plant_False"][k]["gross_sharpe"] or 0) + 0.8, f"{k}: planted effect not found"
    nq = _fake(202, 300, False)
    lv, d = levels(nq), sorted(nq)
    # levels use earlier sessions only: changing the last day changes no earlier day's levels, and no day in the first 20
    nq2 = dict(nq)
    nq2[d[-1]] = {**nq[d[-1]], "h": nq[d[-1]]["h"] * 1.05, "c": nq[d[-1]]["c"] * 1.02}
    lv2 = levels(nq2)
    assert all(lv[k] == lv2[k] for k in lv if k < d[-1]) and min(lv) == d[20]
    k = d[40]
    moves = [day_facts(nq[x])["move"] for x in d[20:40]]
    assert abs(lv[k]["sigma"] - float(np.std(moves))) < 1e-9 and lv[k]["tc"] >= lv[k]["bc"]
    # the CPR book only ever takes a subset of the plain book's days, never on a roll day, and stops sit 0.25 ADR away
    plain, cpr = {t["day"]: t for t in book_band(nq, "fut_bandbreak")}, book_band(nq, "fut_bandbreak_cpr")
    assert cpr and all(not lv[t["day"]]["rolled"] for t in cpr) and len(cpr) < len(plain)
    for t in plain.values():
        if t["exit_kind"] == "stop":
            assert t["pts"] <= -0.25 * lv[t["day"]]["adr"] - TICK + 1e-6
    # a hand-made day: the second 15-minute close crosses the band, entry is the 10:00 bar
    a = {"mm": np.arange(570, 960), "c": np.r_[np.full(15, 100.0), np.full(15, 103.0), np.full(360, 104.0)]}
    assert signal(a, {"open": 100.0, "sigma": 2.0, "tc": 101.0, "bc": 99.0}, True) == (1, 600)
    assert signal(a, {"open": 100.0, "sigma": 2.0, "tc": 105.0, "bc": 99.0}, True) is None      # CPR disagrees; no second cross later
    assert chi2_2x2(10, 10, 10, 10)["chi2"] == 0 and chi2_2x2(30, 10, 10, 30)["p"] < 0.001
    rng = np.random.default_rng(1)
    assert anova_f([rng.normal(0, 1, 80), rng.normal(0, 1, 80)])["p"] > 0.01 and anova_f([rng.normal(0, 1, 80), rng.normal(1, 1, 80)])["p"] < 0.01
    w = {(d[0], "am"): {"o": np.arange(7200.0), "c": np.arange(7200.0) + 0.5, "n": 7200}}
    assert fills_1s([{"day": d[0], "t_in": 571, "side": -1}], w)["plus_2s"]["mean_pts"] == -2.5
    assert news_split([{"day": d[0], "gross": 0.02, "cost": 0.0}, {"day": d[1], "gross": -0.01, "cost": 0.0}], {d[0]})["release_days"]["n"] == 1
    print("selftest ok")


if __name__ == "__main__":
    main()
