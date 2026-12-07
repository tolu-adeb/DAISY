"""Batch 46 (docs/29, "Batch 46: fading the move at the day's extreme on NQ futures"), server runner, protocol v3.3.
Registered first.

Rules shaped by a descriptive replay (no trial) of an outside trade log: the logged entries cluster on fading a 15-minute
move, stretched away from session VWAP, near the day's high or low; textbook prior-day/week levels did not matter. The
replay used only Jul-Oct 2026; this batch tests the rules on 2020-01-02 to 2025-06-30, which that replay never touched.
Four counted trials. NQ front-month 1-minute bars (Databento OHLCV-1m files kept under the futures root, research only).

  base (fade_ny)      entries 09:45-11:30 ET (bar start). Long signal at a minute's close: the close is at least 0.10%
                      below the close 15 minutes earlier, within 0.04% of the session low so far (session = 18:00 ET
                      the evening before), and below session VWAP. Short: the mirror. Entry at the next minute's open.
                      Stop 0.06% from entry (15 NQ points at 25,000). After price trades +1R, the stop moves to the
                      entry. Half closes at session VWAP at entry (at least +1R; a limit, filled when price trades one
                      tick through); the rest at the session high (longs) or low (shorts) as it stood at entry (at
                      least 1R past the half target). Not +0.5R in favour by the close of the 5th minute and nothing
                      closed yet: out at that close. Out at 12:59's close. One position at a time, at most 3 entries a
                      day. A minute touching the stop and a target counts as the stop; the entry minute is checked
                      for the stop only.
  fade_ny_filtered    base, only on days with no high-impact US release (news calendar file), prior VIX close 18-22
                      (FRED VIXCLS), and ES on the same side of its own session VWAP at the signal minute.
  fade_ny_stop10      base with a 0.04% stop (10 points at 25,000).
  fade_ny_stop20      base with a 0.08% stop (20 points at 25,000).
  size / costs        4x notional per trade (intraday margin), T-bills otherwise. Cost 1 NQ point a side per contract
                      (Cervo's 2 points round trip, ~0.4 bps a side at 25,000), stress 2x/3x.

Report only (not trials): control = base exits on random entries (same days, same count, random minute in the window,
random side; 200 runs, seed 46) and the share of those the base beats; per-trade statistics, exits, years.

  cd ~/abg-next && .venv/bin/python scripts/fut_fade_batch46.py fetch | fingerprint | run
  python scripts/fut_fade_batch46.py selftest            # synthetic minutes, no data, no ledger
Writes research/books/batch46.json ("desk": "day") and batch46_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

DOC = ROOT / "docs" / "29-edge-search.md"
BASE = {"m15_pct": 0.0010, "ext_pct": 0.0004, "stop_pct": 0.0006, "be_at_r": 1.0, "noreact_min": 5, "noreact_r": 0.5,
        "max_entries": 3, "filters": False}
SPEC = {
    "batch": "batch46", "protocol": "v3.3", "desk": "day", "market": "NQ", "agree_market": "ES",
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2025-07-01", "score_from": "2020-01-06",
    "window": ["09:45", "11:30"], "flat_at": "12:59", "session_start": "18:00", "tick": 0.25,
    "books": {"fade_ny": BASE, "fade_ny_filtered": {**BASE, "filters": True},
              "fade_ny_stop10": {**BASE, "stop_pct": 0.0004}, "fade_ny_stop20": {**BASE, "stop_pct": 0.0008}},
    "filters": {"vix": [18.0, 22.0], "vix_series": "FRED VIXCLS, last close before the trade date", "news_impact": "high",
                "es_vwap_side": True},
    "notional": 4.0, "cost_pts_side": 1.0,
    "control": {"runs": 200, "seed": 46},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 309, "this_batch": 4, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
MIN = lambda hhmm: int(hhmm[:2]) * 60 + int(hhmm[3:])  # noqa: E731


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 46 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def fut_root() -> Path:
    return Path(os.environ.get("ABG_FUTURES_ROOT", "~/minute-data/futures")).expanduser()


# ---------------------------------------------------------------- data

def load_fut(root: Path, mkt: str, start: str, end: str) -> pd.DataFrame:
    fs = sorted(root.glob(f"{mkt}_*.csv.gz"))
    if not fs:
        sys.exit(f"no {mkt}_*.csv.gz under {root}: set ABG_FUTURES_ROOT")
    d = pd.concat([pd.read_csv(f, usecols=["ts_event", "open", "high", "low", "close", "volume", "symbol"]) for f in fs])
    d = d[~d["symbol"].astype(str).str.contains("-")]
    ts = pd.to_datetime(d["ts_event"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    d = d.drop(columns="ts_event").assign(ts=ts.values)
    d = d[(d.ts >= pd.Timestamp(start) - pd.Timedelta(days=3)) & (d.ts < pd.Timestamp(end))]
    return front_month(d)


def front_month(d: pd.DataFrame) -> pd.DataFrame:
    d = d.copy()
    d["gday"] = (d.ts + pd.Timedelta(hours=6)).dt.normalize()           # 18:00 ET opens the next globex day
    vol = d.groupby(["gday", "symbol"])["volume"].sum().reset_index()
    front = vol.loc[vol.groupby("gday")["volume"].idxmax()].set_index("gday")["symbol"]
    d = d[d["symbol"].values == front.reindex(d["gday"]).values]
    return d.drop_duplicates("ts").sort_values("ts").set_index("ts")


def day_arrays(d: pd.DataFrame, start: str) -> dict:
    """Per globex day (weekday, on/after start): minute arrays from 18:00 the evening before up to 13:00."""
    out = {}
    for gday, g in d.groupby("gday"):
        if gday < pd.Timestamp(start) or gday.weekday() >= 5:
            continue
        m = (g.index.hour * 60 + g.index.minute).values
        mm = np.where(m >= 18 * 60, m - 24 * 60, m)                     # minutes from midnight of gday, evening negative
        keep = mm <= MIN(SPEC["flat_at"])
        g, mm = g[keep], mm[keep]
        if len(g) < 200 or not ((mm >= MIN(SPEC["window"][0])) & (mm <= MIN(SPEC["window"][1]))).any():
            continue
        tp = (g["high"] + g["low"] + g["close"]).values / 3
        v = g["volume"].clip(lower=0).values.astype(float)
        vwap = np.cumsum(tp * v) / np.maximum(np.cumsum(v), 1)
        out[gday] = {"mm": mm, "o": g["open"].values, "h": g["high"].values, "l": g["low"].values, "c": g["close"].values,
                     "vwap": vwap, "hod": np.maximum.accumulate(g["high"].values), "lod": np.minimum.accumulate(g["low"].values)}
    return out


def signals(a: dict, p: dict) -> np.ndarray:
    """+1 long / -1 short / 0 at each minute's close (window only)."""
    c, mm = a["c"], a["mm"]
    s = np.zeros(len(c), int)
    win = (mm >= MIN(SPEC["window"][0])) & (mm <= MIN(SPEC["window"][1]))
    idx15 = np.searchsorted(mm, mm - 15)                                # first minute at or after t-15
    ok = win & (mm - mm[np.minimum(idx15, len(mm) - 1)] >= 13)          # a 15-minute look-back really exists
    prev = c[np.minimum(idx15, len(c) - 1)]
    move = (c - prev) / prev
    lng = ok & (move <= -p["m15_pct"]) & ((c - a["lod"]) <= p["ext_pct"] * c) & (c < a["vwap"])
    sht = ok & (move >= p["m15_pct"]) & ((a["hod"] - c) <= p["ext_pct"] * c) & (c > a["vwap"])
    s[lng], s[sht] = 1, -1
    return s


def trade_from(a: dict, i: int, side: int, p: dict, day) -> tuple[dict | None, int]:
    """Enter at minute i+1's open; manage to exit. Returns (trade, index of exit minute)."""
    o, h, lo, c, mm = a["o"], a["h"], a["l"], a["c"], a["mm"]
    n, tick = len(o), SPEC["tick"]
    j0 = i + 1
    if j0 >= n or mm[j0] > MIN(SPEC["flat_at"]):
        return None, n
    e = float(o[j0])
    r = p["stop_pct"] * e
    stop = e - side * r
    half_t = e + side * max(side * (a["vwap"][i] - e), r)
    ext = a["hod"][i] if side > 0 else a["lod"][i]
    run_t = e + side * max(side * (ext - e), side * (half_t - e) + r)
    pieces, left, be, mfe = [], 1.0, False, 0.0
    j = j0
    while j < n:
        hit_stop = (lo[j] <= stop) if side > 0 else (h[j] >= stop)
        if hit_stop:                                                    # stop first; a gap beyond it fills at the open
            px = stop if j == j0 else (min(o[j], stop) if side > 0 else max(o[j], stop))
            pieces.append((left, px, "breakeven" if be else "stop"))
            left = 0.0
            break
        if j > j0:                                                      # the entry minute is checked for the stop only
            if left == 1.0 and ((h[j] >= half_t + tick) if side > 0 else (lo[j] <= half_t - tick)):
                pieces.append((0.5, half_t, "half_vwap"))
                left = 0.5
            if left > 0 and ((h[j] >= run_t + tick) if side > 0 else (lo[j] <= run_t - tick)):
                pieces.append((left, run_t, "runner_extreme"))
                left = 0.0
                break
        mfe = max(mfe, (h[j] - e) if side > 0 else (e - lo[j]))
        if not be and mfe >= p["be_at_r"] * r:
            be, stop = True, e
        if left == 1.0 and mm[j] - mm[j0] >= p["noreact_min"] - 1 and mfe < p["noreact_r"] * r:
            pieces.append((left, c[j], "no_reaction"))
            left = 0.0
            break
        if mm[j] >= MIN(SPEC["flat_at"]):
            pieces.append((left, c[j], "flat_1pm"))
            left = 0.0
            break
        j += 1
    if left > 0:
        pieces.append((left, c[min(j, n - 1)], "flat_1pm"))
        j = n - 1
    gross = sum(w * side * (px - e) / e for w, px, _ in pieces)
    cost = SPEC["cost_pts_side"] / e * (1 + sum(w for w, _, _ in pieces))
    return {"day": day, "side": side, "entry": e, "gross": gross, "cost": cost, "hold_min": int(mm[min(j, n - 1)] - mm[j0]) + 1,
            "exit": pieces[-1][2], "pieces": len(pieces)}, j


def run_book(days: dict, p: dict, allow=None) -> list[dict]:
    trades = []
    for day, a in days.items():
        if allow is not None and not allow(day, a):
            continue
        s = signals(a, p)
        if allow is not None and getattr(allow, "per_minute", None):
            s = s * allow.per_minute(day, a, s)
        k, i, n = 0, 0, len(s)
        while i < n and k < p["max_entries"]:
            if s[i] != 0:
                t, j = trade_from(a, i, int(s[i]), p, day)
                if t is None:
                    break
                trades.append(t)
                k += 1
                i = j + 1
                continue
            i += 1
    return trades


def random_book(days: dict, p: dict, counts: dict, rng) -> list[dict]:
    trades = []
    for day, nk in counts.items():
        a = days[day]
        win = np.flatnonzero((a["mm"] >= MIN(SPEC["window"][0])) & (a["mm"] <= MIN(SPEC["window"][1])))
        i = int(win[0]) - 1
        for _ in range(nk):
            cand = win[win > i]
            if len(cand) == 0:
                break
            ii = int(rng.choice(cand))
            t, j = trade_from(a, ii, int(rng.choice([-1, 1])), p, day)
            if t is None:
                break
            trades.append(t)
            i = j
    return trades


def daily_series(trades: list[dict], idx: pd.DatetimeIndex, mult: float = 1.0) -> tuple[pd.Series, pd.Series]:
    g, c = pd.Series(0.0, idx), pd.Series(0.0, idx)
    if trades:
        t = pd.DataFrame(trades)
        g = g.add((t.groupby("day")["gross"].sum() * SPEC["notional"]).reindex(idx).fillna(0.0), fill_value=0.0)
        c = c.add((t.groupby("day")["cost"].sum() * SPEC["notional"] * mult).reindex(idx).fillna(0.0), fill_value=0.0)
    return g, c


def trade_stats(trades: list[dict]) -> dict:
    if not trades:
        return {"trades": 0}
    t = pd.DataFrame(trades)
    net = t["gross"] - t["cost"]
    w, l_ = net[net > 0], net[net <= 0]
    return {"trades": int(len(t)), "trades_a_year": round(len(t) / max(t["day"].nunique() / 252, 1e-9), 1),
            "days_traded": int(t["day"].nunique()), "win_rate": round(float((net > 0).mean()), 3),
            "avg_win_pct": round(float(w.mean() * 100), 4) if len(w) else None, "avg_loss_pct": round(float(l_.mean() * 100), 4) if len(l_) else None,
            "pf_per_trade": round(float(w.sum() / -l_.sum()), 3) if len(l_) and l_.sum() < 0 else None,
            "top10_share_of_net": round(float(net.nlargest(10).sum() / net.sum()), 3) if net.sum() > 0 else None,
            "avg_hold_min": round(float(t["hold_min"].mean()), 1), "long_share": round(float((t["side"] > 0).mean()), 3),
            "exits": {k: int(v) for k, v in t["exit"].value_counts().items()},
            "by_year_net_bps": {int(y): round(float((x["gross"] - x["cost"]).sum() * 1e4), 1) for y, x in t.groupby(t["day"].dt.year)}}


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


# ---------------------------------------------------------------- filters (fade_ny_filtered)

class Filters:
    def __init__(self, vix: pd.Series, news_days: set, es_days: dict):
        self.vix, self.news, self.es = vix.sort_index(), news_days, es_days
        lo, hi = SPEC["filters"]["vix"]
        self.lo, self.hi = lo, hi

    def __call__(self, day, a) -> bool:
        if day.normalize() in self.news:
            return False
        v = self.vix[self.vix.index < day.normalize()]
        return bool(len(v) and self.lo <= float(v.iloc[-1]) <= self.hi and day in self.es)

    def per_minute(self, day, a, s):
        """1 where ES sits on the signal's side of its own session VWAP at that minute, else 0."""
        es = self.es[day]
        pos = np.searchsorted(es["mm"], a["mm"], side="right") - 1
        ok = pos >= 0
        pos = np.clip(pos, 0, len(es["mm"]) - 1)
        below = es["c"][pos] < es["vwap"][pos]
        return np.where(ok & (((s > 0) & below) | ((s < 0) & ~below)), 1, 0)


def load_vix(path: Path) -> pd.Series:
    v = pd.read_csv(path)
    v.columns = ["date", "vix"]
    v["vix"] = pd.to_numeric(v["vix"], errors="coerce")
    return v.dropna().assign(date=lambda x: pd.to_datetime(x["date"])).set_index("date")["vix"]


def load_news(path: Path) -> set:
    n = pd.read_csv(path)
    n = n[n["impact"].astype(str).str.lower() == SPEC["filters"]["news_impact"]]
    return set(pd.to_datetime(n["date"]).dt.normalize())


# ---------------------------------------------------------------- fetch / run

def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_fade_batch46.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    root = fut_root()
    vix_f, news_f = data / "research" / "vixcls.csv", root / "news_calendar.csv"
    if argv[0] == "fetch":                                       # VIX from FRED; futures files are copied in by hand
        r = subprocess.run(["curl", "-sSfL", "-m", "60", "-o", str(vix_f), "https://fred.stlouisfed.org/graph/fredgraph.csv?id=VIXCLS"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit(f"VIX download failed: {r.stderr[-300:]}")
        v = load_vix(vix_f)
        out = {"vix_rows": int(len(v)), "vix_first": str(v.index[0].date()), "vix_last": str(v.index[-1].date()),
               "news_file": news_f.exists(), "news_high_days": len(load_news(news_f)) if news_f.exists() else 0}
        for mkt in (SPEC["market"], SPEC["agree_market"]):
            d = load_fut(root, mkt, SPEC["since"], SPEC["holdout_from"])
            n = d.groupby("gday").size()
            out[mkt] = {"first": str(d.index[0]), "last": str(d.index[-1]), "globex_days": int(len(n)), "under_1000_bars": int((n < 1000).sum()),
                        "contracts": int(d["symbol"].nunique())}
        print(json.dumps(out))
        return
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 46 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch46", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch46.json"
    if res_file.exists():
        sys.exit("batch 46 already ran; a rerun would be a new trial. Register a new batch instead")
    for f in (vix_f, news_f):
        if not f.exists():
            sys.exit(f"{f} missing: run fetch / copy the news calendar first (nothing recorded)")
    files = sorted(root.glob("NQ_*.csv.gz")) + sorted(root.glob("ES_*.csv.gz"))
    prov = RG.provenance(Path(__file__), files + [vix_f, news_f, data / "research" / "dtb3.csv"], base=root.parent)
    nq = day_arrays(load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"]), SPEC["since"])
    es = day_arrays(load_fut(root, "ES", SPEC["since"], SPEC["holdout_from"]), SPEC["since"])
    if len(nq) < 1200:
        sys.exit(f"only {len(nq)} NQ days: not run, nothing recorded")
    filt = Filters(load_vix(vix_f), load_news(news_f), es)
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "desk": "day", "asset": "futures", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "nq_days": len(nq), "results": {}, "trade_stats": {}, "regimes": {}, "provenance": prov}
    keep = {}
    for name, p in SPEC["books"].items():
        trades = run_book(nq, p, filt if p["filters"] else None)
        keep[name] = trades
        g, c = daily_series(trades, idx)
        book = rf + g - c
        r = book[book.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe_before_costs": _sharpe(g[g.index >= pd.Timestamp(SPEC["score_from"])])})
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
        res["results"][name], res["trade_stats"][name] = sc, trade_stats(trades)
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        book.dropna().rename("ret").to_csv(folder / f"batch46_{name}.csv", header=True)
    cnt = pd.Series([t["day"] for t in keep["fade_ny"]]).value_counts().to_dict() if keep["fade_ny"] else {}
    rng = np.random.default_rng(SPEC["control"]["seed"])
    real = _sharpe((lambda gc: gc[0] - gc[1])(daily_series(keep["fade_ny"], idx))) or 0.0
    sh = []
    for _ in range(SPEC["control"]["runs"]):
        g, c = daily_series(random_book(nq, SPEC["books"]["fade_ny"], cnt, rng), idx)
        sh.append(_sharpe(g - c) or 0.0)
    res["control_random_entries"] = {"runs": len(sh), "median_sharpe": float(np.median(sh)), "p95_sharpe": float(np.percentile(sh, 95)),
                                     "base_sharpe_excess_of_rf": real, "base_beats_share": round(float(np.mean([real > x for x in sh])), 3)}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch46", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 46: fading the move at the day's extreme on NQ")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "nq_days")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "near_stretch", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
    print("CONTROL " + json.dumps(res["control_random_entries"]))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake(seed: int, ndays: int, revert: bool) -> pd.DataFrame:
    """Random-walk minutes 18:00-13:00; with revert=True, a stretched move during 09:45-11:30 is pulled back (planted)."""
    rng = np.random.default_rng(seed)
    rows, px = [], 20000.0
    for gday in pd.bdate_range("2021-01-04", periods=ndays):
        start = gday - pd.Timedelta(hours=6)
        anchor = px
        for k in range(19 * 60):
            t = start + pd.Timedelta(minutes=k)
            mm = (t.hour * 60 + t.minute) - (24 * 60 if t.hour >= 18 else 0)
            drift = 0.0
            if revert and 9 * 60 + 45 <= mm <= 12 * 60 + 59:
                drift = -0.08 * (px - anchor)
            if mm == 9 * 60 + 30:
                anchor = px
            step = drift + rng.normal(0, 4.0)
            o, cl = px, px + step
            h, lo = max(o, cl) + abs(rng.normal(0, 1.5)), min(o, cl) - abs(rng.normal(0, 1.5))
            rows.append((t, o, h, lo, cl, int(rng.integers(50, 500)), "NQH1"))
            px = cl
    d = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume", "symbol"])
    return front_month(d)


def selftest() -> None:
    out = {}
    p = SPEC["books"]["fade_ny"]
    for rev in (False, True):
        days = day_arrays(_fake(5, 200, rev), "2021-01-04")
        idx = pd.DatetimeIndex(sorted(days))
        tr = run_book(days, p)
        g, c = daily_series(tr, idx)
        out[f"revert_{rev}"] = {"days": len(days), "gross_sharpe": _sharpe(g), "net_sharpe": _sharpe(g - c),
                                **{k: v for k, v in trade_stats(tr).items() if k in ("trades", "win_rate", "pf_per_trade", "avg_hold_min", "exits")}}
    print(json.dumps(out, indent=1))
    a, b = out["revert_False"], out["revert_True"]
    assert a["trades"] > 50 and b["trades"] > 50, "too few trades"
    assert (a["gross_sharpe"] or 0) < 1.0, "random walk shows an edge"
    assert (b["gross_sharpe"] or 0) > (a["gross_sharpe"] or 0) + 1.0, "planted reversion not found"
    for t in tr:
        assert t["exit"] in ("stop", "breakeven", "half_vwap", "runner_extreme", "no_reaction", "flat_1pm")
    print("selftest ok")


if __name__ == "__main__":
    main()
