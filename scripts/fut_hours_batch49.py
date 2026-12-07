"""Batch 49 (docs/29, "Batch 49: futures outside the usual hours, and a VWAP trend"), server runner, protocol v3.3.
Registered first. Asset futures (shown apart from the stock books).

NQ front-month 1-minute bars (same files and windows as batch 48: sample 2020-01-02 to 2025-06-30; 2025-07-01 to
2026-10-22 is DAISY's sealed futures holdout; nothing from 2026-10-23 on is loaded). Three counted trials. Times are
New York. "close at T" is the close of the last bar starting at or before T; "open at T" the open of the first bar
starting at or after T (within 5 minutes). A globex day runs from 18:00 the evening before.

  fut_overnight_long   Long NQ from the open at 18:00 to the close at 09:29, every globex day, 1x notional (the
                       overnight drift: most of the index's long-run return has come outside cash hours).
  fut_vwap_trend       Cash-session VWAP from 09:30 (typical price x volume). At 10:00, 10:30, ... 15:30: long if the
                       last close is above VWAP, short if below (unchanged if equal); enter or flip at that bar's open;
                       out at the 15:59 close. 1x notional. Related to the noise band (Cervo's MOMENTUM), so the daily
                       correlation with batch 48's noise_ref is the headline check beside the score: at 0.7 or more it
                       reads "same edge as Cervo's" whatever it scores.
  fut_asia_breakout    Asia range = highest and lowest minute close from 18:00 to 02:59. From 03:00 to 08:00, the
                       first minute close above the range: long at the next minute's open; below: short. Out at the
                       09:29 close. One entry a day, 2x notional. A range breakout on a different session from the
                       closed opening-range family; labelled "(range-breakout relative)".
  costs                NQ 1 point a side per contract (Cervo's 2 points round trip), stress 2x/3x. T-bills on cash.

References (0 trials): nq_buy_hold rebuilt so roll days keep their return (the front contract's 15:59 close against
the same contract's previous close, from all contracts; batch 48's version dropped roll-day returns, e.g. March 2020),
checked against QQQ from the bar store (correlation, yearly gap); batch 48's stored noise_ref series for the overlap.

  cd ~/abg-next && .venv/bin/python scripts/fut_hours_batch49.py fetch | fingerprint | run
  python scripts/fut_hours_batch49.py selftest           # synthetic minutes, no data, no ledger
Writes research/books/batch49.json ("asset": "futures") and batch49_<name>.csv. Research, not advice.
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

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch49", "protocol": "v3.3", "asset": "futures", "market": "NQ",
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2025-07-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
    "books": {
        "fut_overnight_long": {"enter": "18:00", "exit": "09:29", "notional": 1.0},
        "fut_vwap_trend": {"vwap_from": "09:30", "checks": ["10:00", "10:30", "11:00", "11:30", "12:00", "12:30", "13:00", "13:30",
                                                             "14:00", "14:30", "15:00", "15:30"], "exit": "15:59", "notional": 1.0},
        "fut_asia_breakout": {"range": ["18:00", "02:59"], "window": ["03:00", "08:00"], "exit": "09:29", "notional": 2.0},
    },
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "cost_pts_side": {"NQ": 1.0}, "multiplier_usd": {"NQ": 20.0}, "same_edge_corr": 0.7, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 316, "this_batch": 3, "alpha": 0.05},
}
NAMES = list(SPEC["books"])


def MIN(hhmm: str) -> int:
    m = int(hhmm[:2]) * 60 + int(hhmm[3:])
    return m - 24 * 60 if m >= 18 * 60 else m                           # evening minutes are negative


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 49 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- data

def day_arrays(d: pd.DataFrame) -> dict:
    out = {}
    for gday, g in d.groupby("gday"):
        if gday.weekday() >= 5:
            continue
        m = (g.index.hour * 60 + g.index.minute).values
        mm = np.where(m >= 18 * 60, m - 24 * 60, m)
        out[gday] = {"mm": mm, "o": g["open"].values.astype(float), "h": g["high"].values.astype(float), "l": g["low"].values.astype(float),
                     "c": g["close"].values.astype(float), "v": g["volume"].clip(lower=0).values.astype(float), "sym": str(g["symbol"].iloc[-1])}
    return out


def load_all(root: Path, start: str, end: str) -> pd.DataFrame:
    """Every outright NQ contract (not only the front), 15:49-15:59 bars, for the roll-aware buy-and-hold reference."""
    fs = sorted(root.glob("NQ_*.csv.gz"))
    end = min(pd.Timestamp(end), pd.Timestamp(SPEC["never_from"]))
    d = pd.concat([pd.read_csv(f, usecols=["ts_event", "close", "volume", "symbol"]) for f in fs])
    d = d[d["symbol"].astype(str).str.fullmatch(r"NQ[FGHJKMNQUVXZ]\d")]
    ts = pd.to_datetime(d["ts_event"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    d = d.drop(columns="ts_event").assign(ts=ts.values)
    d = d[(d.ts >= pd.Timestamp(start) - pd.Timedelta(days=5)) & (d.ts < end - pd.Timedelta(hours=6))]
    d["gday"] = (d.ts + pd.Timedelta(hours=6)).dt.normalize()
    return d


def buy_hold(allc: pd.DataFrame, idx: pd.DatetimeIndex) -> pd.Series:
    vol = allc.groupby(["gday", "symbol"])["volume"].sum().reset_index()
    front = vol.loc[vol.groupby("gday")["volume"].idxmax()].set_index("gday")["symbol"]
    m = allc.ts.dt.hour * 60 + allc.ts.dt.minute
    w = allc[(m >= 15 * 60 + 49) & (m <= 15 * 60 + 59)].sort_values("ts")
    last = w.groupby(["gday", "symbol"])["close"].last().unstack()
    last = last[last.index.isin(idx)]                                    # trading days only, so "previous" is a session
    r = last.pct_change(fill_method=None)
    ret = pd.Series({g: r.at[g, front[g]] for g in r.index if g in front.index and front[g] in r.columns})
    return ret.reindex(idx)


# ---------------------------------------------------------------- books

def book_overnight(nq: dict) -> list[dict]:
    p = SPEC["books"]["fut_overnight_long"]
    out = []
    for day, a in nq.items():
        e, _ = F.open_at(a, MIN(p["enter"]), hi=MIN(p["enter"]) + 5)
        x = F.close_at(a, MIN(p["exit"]), lo=MIN(p["exit"]) - 10)
        if e is None or x is None:
            continue
        out.append(F._trade(day, "NQ", 1, e, x, p["notional"], "fut_overnight_long"))
    return out


def book_vwap(nq: dict) -> list[dict]:
    p = SPEC["books"]["fut_vwap_trend"]
    t0, tx = MIN(p["vwap_from"]), MIN(p["exit"])
    out = []
    for day, a in nq.items():
        mm = a["mm"]
        rth = mm >= t0
        if rth.sum() < 300:
            continue
        tp = (a["h"] + a["l"] + a["c"]) / 3
        cv = np.cumsum(np.where(rth, tp * a["v"], 0.0))
        vv = np.cumsum(np.where(rth, a["v"], 0.0))
        x = F.close_at(a, tx, lo=tx - 10)
        if x is None:
            continue
        pos, ent = 0, None
        for hhmm in p["checks"]:
            t = MIN(hhmm)
            i = int(np.searchsorted(mm, t - 1, side="right")) - 1        # last bar before the check
            if i < 0 or mm[i] < t0 or vv[i] <= 0:
                continue
            c, vw = a["c"][i], cv[i] / vv[i]
            want = 1 if c > vw else -1 if c < vw else pos
            if want != pos:
                o, _ = F.open_at(a, t, hi=t + 5)
                if o is None:
                    continue
                if pos != 0:
                    out.append(F._trade(day, "NQ", pos, ent, o, p["notional"], "fut_vwap_trend"))
                pos, ent = want, o
        if pos != 0:
            out.append(F._trade(day, "NQ", pos, ent, x, p["notional"], "fut_vwap_trend"))
    return out


def book_asia(nq: dict) -> list[dict]:
    p = SPEC["books"]["fut_asia_breakout"]
    r0, r1, w0, w1, tx = MIN(p["range"][0]), MIN(p["range"][1]), MIN(p["window"][0]), MIN(p["window"][1]), MIN(p["exit"])
    out = []
    for day, a in nq.items():
        mm, c = a["mm"], a["c"]
        rng = (mm >= r0) & (mm <= r1)
        win = (mm >= w0) & (mm <= w1)
        if rng.sum() < 120 or not win.any():
            continue
        hi, lo = c[rng].max(), c[rng].min()
        hit = np.flatnonzero(win & ((c > hi) | (c < lo)))
        if not len(hit):
            continue
        i = int(hit[0])
        side = 1 if c[i] > hi else -1
        if i + 1 >= len(mm) or mm[i + 1] > mm[i] + 5:
            continue
        e = float(a["o"][i + 1])
        x = F.close_at(a, tx, lo=tx - 10)
        if x is None:
            continue
        out.append(F._trade(day, "NQ", side, e, x, p["notional"], "fut_asia_breakout"))
    return out


BOOKS = {"fut_overnight_long": book_overnight, "fut_vwap_trend": book_vwap, "fut_asia_breakout": book_asia}


# ---------------------------------------------------------------- fetch / run

def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_hours_batch49.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 49 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch49", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch49.json"
    if res_file.exists():
        sys.exit("batch 49 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted(root.glob("NQ_*.csv.gz"))
    prov = RG.provenance(Path(__file__), files + [data / "research" / "dtb3.csv"], base=root.parent)
    cut, st, sf = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["score_from"])
    nq = {k: v for k, v in day_arrays(F.load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"])).items() if st <= k < cut}
    if len(nq) < 1200:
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
    bh_raw = buy_hold(load_all(root, SPEC["since"], SPEC["holdout_from"]), idx)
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
        trades = BOOKS[name](nq)
        g, c = F.daily_series(trades, idx)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ts_ = F.trade_stats(trades)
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
        sc["same_edge_as_cervo_momentum"] = bool(abs(res["corr"][name].get("noise_ref", 0.0)) >= SPEC["same_edge_corr"])
        pts = ts_.get("nq_pts_per_contract_net")
        mult = SPEC["multiplier_usd"]["NQ"]
        sc["asset"] = "futures"
        sc["futures"] = {"instrument": "NQ (E-mini Nasdaq-100), front month", "contract_multiplier_usd": mult, "points_per_trade": pts,
                         "usd_per_contract_per_trade": None if pts is None else round(pts * mult, 2),
                         "cost_per_contract_usd": 2 * SPEC["cost_pts_side"]["NQ"] * mult, "trades": ts_.get("trades"), "sessions": len(nq),
                         "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"), "benchmark": "NQ buy and hold",
                         "benchmark_sharpe": bhs["sharpe"], "benchmark_cagr": bhs["cagr"]}
        res["results"][name], res["trade_stats"][name] = sc, ts_
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        res["monthly"][name] = {str(k): round(float(v), 5) for k, v in ((1 + r).groupby(r.index.to_period("M")).prod() - 1).items()}
        book.dropna().rename("ret").to_csv(folder / f"batch49_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch49", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 49: futures overnight, VWAP trend, Asia-range breakout on NQ (asset futures)")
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
    """Random-walk minutes 18:00-16:59. plant=True adds an overnight up-drift, a cash-session trend that keeps the
    direction of its first half hour, and a 03:00-09:29 drift in the direction of a 02:30 jump out of the Asia range."""
    rng = np.random.default_rng(seed)
    out, px = {}, 20000.0
    for gday in pd.bdate_range("2021-01-04", periods=ndays):
        mm = np.arange(-6 * 60, 17 * 60)
        r = rng.normal(0, 2e-4, len(mm))
        if plant:
            r[mm < 570] += 4e-6
            j = rng.choice([-1, 1])
            r[(mm >= 180) & (mm < 185)] += j * 1.5e-3
            r[(mm >= 185) & (mm < 570)] += j * 6e-6
            d = np.sign(r[(mm >= 570) & (mm < 600)].sum())
            r[(mm >= 600) & (mm <= 959)] += d * 1.2e-5
        c = px * np.exp(np.cumsum(r))
        o = np.r_[px, c[:-1]]
        out[gday] = {"mm": mm, "o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": rng.integers(50, 500, len(mm)).astype(float), "sym": "NQH1"}
        px = c[-1]
    return out


def selftest() -> None:
    res = {}
    for plant in (False, True):
        nq = _fake(49, 300, plant)
        idx = pd.DatetimeIndex(sorted(nq))
        row = {}
        for name, fn in BOOKS.items():
            tr = fn(nq)
            g, c = F.daily_series(tr, idx)
            row[name] = {"trades": len(tr), "gross_sharpe": F._sharpe(g), "net_sharpe": F._sharpe(g - c)}
        res[f"plant_{plant}"] = row
    print(json.dumps(res, indent=1))
    a, b = res["plant_False"], res["plant_True"]
    for k in NAMES:
        assert a[k]["trades"] > 50 and b[k]["trades"] > 50, f"{k}: too few trades"
        assert (b[k]["gross_sharpe"] or 0) > (a[k]["gross_sharpe"] or 0) + 1.0, f"{k}: planted effect not found"
    # roll-aware buy and hold: a contract switch with a price step must not show up as a return
    ts = pd.date_range("2021-01-04 15:50", periods=5, freq="min")
    rows = []
    for k, day in enumerate(pd.bdate_range("2021-01-04", periods=6)):
        for sym, base, vol in (("NQH1", 100.0, 10 if k < 3 else 1), ("NQM1", 110.0, 1 if k < 3 else 10)):
            for t in ts:
                rows.append({"ts": day + pd.Timedelta(hours=t.hour, minutes=t.minute), "close": base * 1.01 ** k, "volume": vol, "symbol": sym, "gday": day})
    bh = buy_hold(pd.DataFrame(rows), pd.bdate_range("2021-01-04", periods=6))
    assert np.allclose(bh.dropna().values, 0.01), f"roll-aware return wrong: {bh.values}"
    print("selftest ok")


if __name__ == "__main__":
    main()
