"""Batch 250 (docs/29, "Batch 250: three NQ rules written from a signal group's stated method"), server runner,
protocol v3.3. Registered first. Asset futures, holding style intraday.

Toluwani's ask (Dec 26 2026): find a concrete strategy from a futures signal group's calls, or make one that copies
its method. The calls and the private study stay in project files; no call, name or message is in this repo. What the
group says it does: mark the prior session's highs and lows, wait for price to get there, enter small against the move
with a tight stop, re-enter if stopped, and let the winner run. Batches 46 and 49 tested the entry with early exits
(breakeven stop, exit at VWAP) and failed. On the group's own entries (Sep 1 to Oct 23 2026, 238 calls), moving the
stop to breakeven removed the whole profit and holding the runner to the end of the session kept it, so this batch
tests the part not tested before: the same kinds of entry with a fixed stop that is never moved and no target.

Three counted trials, NQ front month, 1-minute bars, 2020-01-02 to 2026-03-31. Shared: signals read at a minute's
close from 02:00 to 11:30 ET, entry at the next minute's open, one position at a time, at most three entries a
session, out at the 15:59 close if the stop is not hit. A minute that touches the stop is a stop (a gap through it
fills at that minute's open). 2x notional; cost 1 point a side, stress 2x/3x.
  fut_level_stab      a minute trades to within 0.02% of a prior-session high (short) or low (long), closes inside
                      it, and the minute before also closed inside. Levels: 18:00-02:00 range (used 02:00-09:30),
                      18:00-09:30 range (used from 09:30), prior 09:30-16:00 range (same contract only). Stop 0.10%.
  fut_trap_reversal   price traded 0.03% or more beyond one of those levels within the last 15 minutes and this
                      minute closes back inside it when the minute before had not. Trade back into the range; stop
                      one tick beyond the 15-minute extreme.
  fut_calls_model     a logistic score fitted to WHERE the group entered (131 calls 02:00-11:30 ET, Sep 1 to Oct 23
                      2026, against other minutes of the same sessions; nine price features in units of the prior
                      session's range). Coefficients are fixed in SPEC. Enter the side whose score is at or above
                      the cut. Stop 0.10%. It copies their timing, not their results: it was not fitted to profit.
Free report: random-entry control for each book (same sessions, same number of entries, random minute and side in
the window, 0.10% stop, same exits; 200 runs), the share of runs each book beats.

  cd ~/abg-next && .venv/bin/python scripts/fut_calls_batch250.py fetch | fingerprint | run
  python scripts/fut_calls_batch250.py selftest        # synthetic minutes, no data, no ledger
Writes research/books/batch250.json ("asset": "futures") and batch250_<name>.csv. Research, not advice.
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
import fut_es_mix_batch89 as B89  # noqa: E402  (stats_plus, synthetic minutes: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
_BOOK = {"mkt": "NQ", "notional": 2.0, "hold_style": "intraday"}
SPEC = {
    "batch": "batch250", "protocol": "v3.3", "asset": "futures", "markets": ["NQ"],
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-03-02",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29); no clean exam window is left, forward paper is the exam", "tick": 0.25,
    "window": ["02:00", "11:30"], "flat": "15:59", "tries": 3, "stop_pct": 0.0010,
    "levels": {"asia": ["18:00-02:00", "02:00", "09:30"], "overnight": ["18:00-09:30", "09:30", "16:00"],
               "prior_rth": ["09:30-16:00 the session before, same contract", "02:00", "16:00"]},
    "books": {"fut_level_stab": {**_BOOK, "near_pct": 0.0002},
              "fut_trap_reversal": {**_BOOK, "beyond_pct": 0.0003, "lookback_min": 15, "stop": "one tick beyond the 15-minute extreme"},
              "fut_calls_model": {**_BOOK, "fit": "131 entries 02:00-11:30 ET, Sep 1 to Oct 23 2026, vs every 5th other minute of the same sessions; L2 1.0, classes balanced",
                                  "cut": "99th percentile of the score on the non-entry minutes"}},
    "model": {"features": ["r1", "r5", "r15", "r60", "vs_vwap", "from_faded_extreme", "from_other_extreme", "range_so_far", "to_nearest_level"],
              "unit": "the session before's high minus low over this session's first close",
              "mean": [0.000122, 0.000148, 0.001637, 0.003746, 0.006092, 0.360416, 0.348056, 0.708472, 0.311053],
              "sd": [0.026097, 0.051161, 0.088175, 0.183512, 0.25419, 0.338517, 0.329573, 0.392405, 0.310755],
              "b": [-0.446422, -0.023734, -0.009594, -0.480992, -0.084611, -0.554406, -0.185193, 0.111813, -0.065851, 0.306543], "cut": 2.4673},
    "control": {"runs": 200, "seed": 250, "stop_pct": 0.0010},
    "monthly_goals": {"goal_10pct_month": 0.10, "stretch_1_2x_month": 0.20, "size": "2x notional, intraday"},
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 640, "this_batch": 3, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
MIN = H.MIN
stats_plus = B89.stats_plus
W0, W1, FLAT = MIN(SPEC["window"][0]), MIN(SPEC["window"][1]), MIN(SPEC["flat"])


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 250 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- the rules

def levels(a: dict, prev: dict | None) -> list[tuple]:
    """(from minute, to minute, high, low) of each prior-session range, usable only once that session is over."""
    mm, h, lo = a["mm"], a["h"], a["l"]
    out = []
    m = mm < MIN("02:00")
    if m.any():
        out.append((MIN("02:00"), MIN("09:30"), h[m].max(), lo[m].min()))
    m = mm < MIN("09:30")
    if m.any():
        out.append((MIN("09:30"), MIN("16:00"), h[m].max(), lo[m].min()))
    if prev is not None and prev["sym"] == a["sym"]:
        m = (prev["mm"] >= MIN("09:30")) & (prev["mm"] < MIN("16:00"))
        if m.any():
            out.append((MIN("02:00"), MIN("16:00"), prev["h"][m].max(), prev["l"][m].min()))
    return out


def sig_level(a: dict, prev: dict | None) -> tuple[np.ndarray, None]:
    near = SPEC["books"]["fut_level_stab"]["near_pct"]
    mm, h, lo, c = a["mm"], a["h"], a["l"], a["c"]
    pc = np.r_[c[0], c[:-1]]
    s = np.zeros(len(c), int)
    for t0, t1, hi_, lo_ in levels(a, prev):
        w = (mm >= t0) & (mm < t1)
        s[w & (h >= hi_ * (1 - near)) & (c < hi_) & (pc < hi_)] = -1
        s[w & (lo <= lo_ * (1 + near)) & (c > lo_) & (pc > lo_)] = 1
    return s, None


def sig_trap(a: dict, prev: dict | None) -> tuple[np.ndarray, np.ndarray]:
    p = SPEC["books"]["fut_trap_reversal"]
    k, mn = p["lookback_min"], p["beyond_pct"]
    mm, h, lo, c = a["mm"], a["h"], a["l"], a["c"]
    pc = np.r_[c[0], c[:-1]]
    s, st = np.zeros(len(c), int), np.full(len(c), np.nan)
    rh, rl = pd.Series(h).rolling(k, min_periods=1).max().values, pd.Series(lo).rolling(k, min_periods=1).min().values
    for t0, t1, hi_, lo_ in levels(a, prev):
        w = (mm >= t0 + k) & (mm < t1)
        x = w & (rh >= hi_ * (1 + mn)) & (c < hi_) & (pc >= hi_)
        s[x], st[x] = -1, rh[x] + SPEC["tick"]
        x = w & (rl <= lo_ * (1 - mn)) & (c > lo_) & (pc <= lo_)
        s[x], st[x] = 1, rl[x] - SPEC["tick"]
    return s, st


def features(a: dict, prev: dict, side: int) -> np.ndarray:
    """The nine model inputs at every minute's close, signed by side, in units of the session before's range."""
    c, h, lo, v, mm = a["c"], a["h"], a["l"], a["v"], a["mm"]
    u = max((prev["h"].max() - prev["l"].min()) / c[0], 1e-3)
    vw = np.cumsum((h + lo + c) / 3 * v) / np.maximum(np.cumsum(v), 1)
    hod, lod = np.maximum.accumulate(h), np.minimum.accumulate(lo)
    back = lambda k: c / c[np.searchsorted(mm, mm - k)] - 1  # noqa: E731  (first minute at or after t-k)
    ext = np.where(side > 0, (c - lod) / c, (hod - c) / c) / u
    opp = np.where(side > 0, (hod - c) / c, (c - lod) / c) / u
    lv = np.full(len(c), 2.0)
    for t0, t1, hi_, lo_ in levels(a, prev):
        w = (mm >= t0) & (mm < t1)
        lv[w] = np.minimum(lv[w], np.abs((lo_ if side > 0 else hi_) - c[w]) / c[w] / u)
    return np.c_[side * back(1) / u, side * back(5) / u, side * back(15) / u, side * back(60) / u, side * (c / vw - 1) / u, ext, opp,
                 (hod - lod) / c / u, lv]


def sig_model(a: dict, prev: dict | None) -> tuple[np.ndarray, None]:
    m = SPEC["model"]
    s = np.zeros(len(a["c"]), int)
    if prev is None:
        return s, None
    sc = [m["b"][0] + ((features(a, prev, side) - np.array(m["mean"])) / np.array(m["sd"])) @ np.array(m["b"][1:]) for side in (1, -1)]
    s[(sc[0] >= m["cut"]) & (sc[0] > sc[1])] = 1
    s[(sc[1] >= m["cut"]) & (sc[1] > sc[0])] = -1
    return s, None


SIGNALS = {"fut_level_stab": sig_level, "fut_trap_reversal": sig_trap, "fut_calls_model": sig_model}


def run_day(a: dict, s: np.ndarray, stops: np.ndarray | None, day, name: str, stop_pct: float | None = None) -> list[dict]:
    """Signals at a minute's close in the window; next minute's open in; stop or the 15:59 close out; one at a time."""
    o, h, lo, c, mm = a["o"], a["h"], a["l"], a["c"], a["mm"]
    end = int(np.searchsorted(mm, FLAT, side="right")) - 1
    out, free = [], 0
    for i in np.flatnonzero((s != 0) & (mm >= W0) & (mm <= W1)):
        if i < free or len(out) >= SPEC["tries"] or i + 1 >= end:
            continue
        side, j0 = int(s[i]), int(i) + 1
        e = float(o[j0])
        st = e * (1 - side * (stop_pct or SPEC["stop_pct"])) if stops is None else float(stops[i])
        if side * (e - st) <= 0:                                           # opened beyond the stop: no trade
            continue
        hit = np.flatnonzero((lo[j0:end + 1] <= st) if side > 0 else (h[j0:end + 1] >= st))
        if len(hit):
            j = j0 + int(hit[0])
            x, kind = (st if j == j0 else (min(o[j], st) if side > 0 else max(o[j], st))), "stop"
        else:
            j, x, kind = end, float(c[end]), "time"
        t = F._trade(day, "NQ", side, e, float(x), _BOOK["notional"], name)
        t.update({"exit_kind": kind, "minute": int(mm[i]), "hold_min": int(mm[j] - mm[j0]) + 1})
        out.append(t)
        free = j + 1
    return out


def book(nq: dict, name: str) -> list[dict]:
    out, prev = [], None
    for day in sorted(nq):
        a = nq[day]
        if prev is not None:
            s, st = SIGNALS[name](a, prev)
            out += run_day(a, s, st, day, name)
        prev = a
    return out


def book_series(days: dict, name: str, idx: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series, list[dict]]:
    tr = book(days["NQ"], name)
    g, c = F.daily_series(tr, idx)
    return g, c, tr


def control(nq: dict, kept: dict, idx: pd.DatetimeIndex) -> dict:
    """Random minute and side in the window, as many per session as the book took, fixed stop, same exits."""
    cs, out = SPEC["control"], {}
    for name, (trades, g, c) in kept.items():
        counts = pd.Series([t["day"] for t in trades]).value_counts().to_dict() if trades else {}
        real = F._sharpe(g - c) or 0.0
        rng, sh = np.random.default_rng(cs["seed"]), []
        for _ in range(cs["runs"] if counts else 0):
            tr = []
            for day, n in counts.items():
                a = nq[day]
                s = np.zeros(len(a["c"]), int)
                pick = rng.choice(np.flatnonzero((a["mm"] >= W0) & (a["mm"] <= W1)), size=n, replace=False)
                s[pick] = rng.choice([-1, 1], size=n)
                tr += run_day(a, s, None, day, "control", cs["stop_pct"])
            gg, cc = F.daily_series(tr, idx)
            sh.append(F._sharpe(gg - cc) or 0.0)
        out[name] = {"runs": len(sh), "book_net_sharpe": real, "control_median": round(float(np.median(sh)), 3) if sh else None,
                     "beats_share": round(float(np.mean(np.array(sh) < real)), 3) if sh else None}
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_calls_batch250.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 250 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch250", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch250.json"
    if res_file.exists():
        sys.exit("batch 250 already ran; a rerun would be a new trial. Register a new batch instead")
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
    kept = {}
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
        kept[name] = (trades, g, c)
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        res["monthly"][name] = {str(k): round(float(v), 5) for k, v in ((1 + r).groupby(r.index.to_period("M")).prod() - 1).items()}
        book.dropna().rename("ret").to_csv(folder / f"batch250_{name}.csv", header=True)
    res["reports"] = {"random_entry_control": control(nq, kept, idx)}
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch250", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 250: three NQ rules written from a signal group's stated method, tight stop and a runner to the close (asset futures)")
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
    nq = B89._fake(250, 300, False)
    d = sorted(nq)
    n = {}
    for name in NAMES:
        tr = book(nq, name)
        n[name] = len(tr)
        per = pd.Series([t["day"] for t in tr]).value_counts()
        assert len(tr) and per.max() <= SPEC["tries"] and all(W0 <= t["minute"] <= W1 for t in tr), name
        for t in tr:                                                      # fills: next open in; stop price or the 15:59 close out
            a = nq[t["day"]]
            i = int(np.searchsorted(a["mm"], t["minute"]))
            assert t["entry"] == a["o"][i + 1] and (t["exit_kind"] == "stop" or t["exit"] == a["c"][np.searchsorted(a["mm"], FLAT)])
            assert t["exit_kind"] == "time" or t["pts"] < 0, "a stop is always a loss here (it is never moved)"
        # no look-ahead: changing every bar after 12:00 leaves each signal up to then unchanged
        k = d[40]
        late = nq[k]["mm"] > MIN("12:00")
        a2 = {**nq[k], **{f: np.where(late, nq[k][f] * 1.03, nq[k][f]) for f in ("o", "h", "l", "c")}}
        s1, s2 = SIGNALS[name](nq[k], nq[d[39]])[0], SIGNALS[name](a2, nq[d[39]])[0]
        assert (s1[~late] == s2[~late]).all(), name
    a = nq[d[5]]                                                          # a hand-made long: stopped 0.10% under the fill
    s = np.zeros(len(a["c"]), int)
    i = int(np.searchsorted(a["mm"], MIN("09:45")))
    s[i] = 1
    b = {**a, "l": a["l"].copy()}
    b["l"][i + 3] = a["o"][i + 1] * 0.99
    t = run_day(b, s, None, d[5], "x")[0]
    assert t["exit_kind"] == "stop" and abs(t["exit"] - a["o"][i + 1] * (1 - SPEC["stop_pct"])) < 1e-9 and t["hold_min"] <= 3
    idx = pd.DatetimeIndex(d)
    g, c, tr = book_series({"NQ": nq}, "fut_level_stab", idx)
    ctl = control(nq, {"fut_level_stab": (tr[:60], g, c)}, idx)
    # The synthetic bars have no wicks (high and low are just open and close), so a stop is touched less often than
    # on a real path and every book, random entries included, shows a small gain here. Real bars carry true highs and lows.
    assert abs(F._sharpe(g) or 0) < 3.0, "a random walk should show no large edge before costs"
    print(json.dumps({"trades": n, "gross_sharpe_random_walk": F._sharpe(g), "control": ctl}))
    print("selftest ok")


if __name__ == "__main__":
    main()
