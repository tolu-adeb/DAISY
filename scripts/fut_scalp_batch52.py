"""Batch 52 (docs/29, "Batch 52: scalps on NQ futures, second-level bars"), server runner, protocol v3.3.
Registered first. Asset futures, holding style scalp (trades last 5 minutes or less).

Data: NQ 1-second bars (Databento GLBX.MDP3 ohlcv-1s, continuous front contract NQ.v.0, bought with the account's free
sign-up credit; research only, never in this repo), two windows a session: 09:30-11:30 and 15:00-16:00 New York, every
business day 2020-01-02 to 2026-03-31 (futures re-split, his yes Dec 7 2026: 2026-04-01 to 2026-10-22 is DAISY's
sealed futures exam, kept in a separate folder this script never reads; files from 2026-04-01 on are ignored even if
present; Cervo's holdout from 2026-10-26 is never read). A window is one array of seconds; a second with no trade
repeats the last price with zero volume. All sizes are fractions of price so 2020 and 2025 are treated alike.

Fill rules, the same for every book:
  1. A signal is read at a second's close; the entry is a market order filled at the next second's open.
  2. A stop triggers when a second's range touches it and fills one tick (0.25) worse than the stop, or at that
     second's open if price opened beyond it. The entry second is checked for the stop only.
  3. A target is a resting limit and fills only when price trades one tick through it. A touch is not a fill.
  4. Stop and target both reachable in the same second: the stop is counted.
  5. Time exit: at the open of the second after the hold limit, or the window's last close.
  6. One position at a time; a cooldown after each exit; entries stop 5 minutes before the window ends.
  costs: 1 NQ point a side per contract (Cervo's 2 points round trip), stress 2x/3x. 4x notional per trade (intraday
  margin, as batch 46), T-bills otherwise.

Four counted trials ("w" = seconds since the window opened; levels are within the window):
  scalp_open_drive     Morning window only. At 09:31:00, r = last close / 09:30:00 open - 1. If |r| >= 0.10%: enter in
                       r's direction. Stop 0.08%, target 0.12%, hold limit 300 s. One trade a day.
  scalp_vol_burst      From w=300. Volume of the last 5 s >= 8x the average 5-second volume of the 300 s before, and
                       the 5-second return |r5| >= 0.04%: enter in r5's direction. Stop 0.05%, target 0.08%, hold
                       limit 180 s. Cooldown 60 s, at most 5 a window.
  scalp_trend_pullback From w=1200. Uptrend: close above the window's VWAP and up >= 0.15% over the last 900 s. In the
                       last 120 s the low was >= 0.05% under the 900-second high, and this second closes above the
                       high of the previous 10 s: long. Short is the mirror. Stop 0.06%, target 0.10%, hold limit
                       300 s. Cooldown 120 s, at most 3 a window.
  scalp_failed_break   From w=600. Level = the window's high as it stood 60 s ago. In the last 30 s price traded at
                       least one tick above the level, and this second is the first to close at least one tick back
                       under it: short. Stop two ticks above the 30-second high (trade skipped unless the stop is
                       0.03% to 0.10% away); target 1.5x the stop distance; hold limit 300 s. Long is the mirror at
                       the window's low. Cooldown 120 s, at most 3 a window.

Extra for scalps, only stricter than v3.3: a "passes" or "kept" tier also needs 300 trades and the book's Sharpe
before T-bills to beat 95% of 200 random-entry runs (same days, same number of entries per window, random second and
side, same stop/target/hold; seed 52). Report only: trades-sample check of the spread (opposite-aggressor prints
within one second), per-trade statistics, exits, average hold, years, correlation with SPY and batch 48's noise_ref.

  cd ~/abg-next && .venv/bin/python scripts/fut_scalp_batch52.py fetch | fingerprint | run
  python scripts/fut_scalp_batch52.py selftest           # synthetic seconds, no data, no ledger
Writes research/books/batch52.json ("asset": "futures") and batch52_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fut_search_batch48 as F  # noqa: E402  (daily series, statistics: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch52", "protocol": "v3.3", "asset": "futures", "hold_style": "scalp", "market": "NQ",
    "source": "Databento GLBX.MDP3 ohlcv-1s, NQ.v.0 continuous, per-day csv.gz under the 1-second futures root",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "score_from": "2020-01-06", "split": "futures re-split, his yes Dec 7 2026 (docs/29)",
    "min_sessions": 1500, "last_day_at_least": "2026-03-25",
    "windows": {"am": ["09:30", 7200], "pm": ["15:00", 3600]}, "no_entry_last_s": 300, "tick": 0.25,
    "fills": {"entry": "next second open", "stop_slip_ticks": 1, "target_through_ticks": 1, "same_second": "stop"},
    "books": {
        "scalp_open_drive": {"windows": ["am"], "at_w": 60, "min_move": 0.0010, "stop": 0.0008, "target": 0.0012, "hold_s": 300,
                             "max_trades": 1, "cooldown_s": 0},
        "scalp_vol_burst": {"windows": ["am", "pm"], "from_w": 300, "burst_s": 5, "base_s": 300, "vol_mult": 8.0, "min_r5": 0.0004,
                            "stop": 0.0005, "target": 0.0008, "hold_s": 180, "max_trades": 5, "cooldown_s": 60},
        "scalp_trend_pullback": {"windows": ["am", "pm"], "from_w": 1200, "trend_s": 900, "trend_min": 0.0015, "pull_s": 120,
                                 "pull_min": 0.0005, "resume_s": 10, "stop": 0.0006, "target": 0.0010, "hold_s": 300,
                                 "max_trades": 3, "cooldown_s": 120},
        "scalp_failed_break": {"windows": ["am", "pm"], "from_w": 600, "level_lag_s": 60, "poke_s": 30, "stop_ticks_beyond": 2,
                               "stop_min": 0.0003, "stop_max": 0.0010, "target_r": 1.5, "hold_s": 300, "max_trades": 3,
                               "cooldown_s": 120},
    },
    "notional": 4.0, "cost_pts_side": 1.0, "multiplier_usd": 20.0,
    "scalp_extra": {"min_trades": 300, "random_runs": 200, "seed": 52, "beat_share": 0.95, "random_failed_break_stop": 0.0005},
    "min_days": 200, "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 327, "this_batch": 4, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["tick"]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 52 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def root_1s() -> Path:
    return Path(os.environ.get("ABG_FUTURES_1S_ROOT", "~/minute-data/futures_1s")).expanduser()


# ---------------------------------------------------------------- data

def dense(df: pd.DataFrame, day: pd.Timestamp, start: str, n: int) -> dict | None:
    """One window as n seconds: o/h/l/c/v arrays; seconds with no trade repeat the last close, volume 0."""
    ts = pd.to_datetime(df["ts_event"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    w0 = pd.Timestamp(f"{day.date()} {start}")
    k = ((ts - w0).dt.total_seconds()).astype(int).values
    ok = (k >= 0) & (k < n)
    if ok.sum() < n // 20:
        return None
    k = k[ok]
    c = np.full(n, np.nan)
    o, h, lo, v = c.copy(), c.copy(), c.copy(), np.zeros(n)
    o[k], h[k], lo[k], c[k], v[k] = (df[x].values[ok].astype(float) for x in ("open", "high", "low", "close", "volume"))
    first = int(k.min())
    if first > 30:
        return None
    c = pd.Series(c).ffill().to_numpy(copy=True)
    prev = np.r_[np.nan, c[:-1]]
    gap = np.isnan(o)
    o[gap], h[gap], lo[gap] = prev[gap], prev[gap], prev[gap]
    c[:first], o[:first], h[:first], lo[:first] = o[first], o[first], o[first], o[first]
    return {"o": o, "h": h, "l": lo, "c": c, "v": v, "n": n}


def load_windows(root: Path) -> dict:
    """{(day, tag): arrays} for every stored 1-second file inside the sample."""
    out = {}
    cut, st = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["since"])
    for f in sorted((root / "ohlcv-1s").glob("*/*.csv.gz")):
        day, tag = pd.Timestamp(f.name[:8]), f.name[9:11]
        if not (st <= day < cut) or tag not in SPEC["windows"]:
            continue
        a = dense(pd.read_csv(f, usecols=["ts_event", "open", "high", "low", "close", "volume"]), day, *SPEC["windows"][tag])
        if a is not None:
            out[(day, tag)] = a
    return out


def roll_max(x: np.ndarray, w: int) -> np.ndarray:
    return pd.Series(x).rolling(w, min_periods=w).max().values


def roll_min(x: np.ndarray, w: int) -> np.ndarray:
    return pd.Series(x).rolling(w, min_periods=w).min().values


def roll_sum(x: np.ndarray, w: int) -> np.ndarray:
    return pd.Series(x).rolling(w, min_periods=w).sum().values


# ---------------------------------------------------------------- one trade

def simulate(a: dict, i: int, side: int, stop_px: float, target_px: float, hold_s: int) -> dict | None:
    """Signal at second i's close; entry at i+1's open. Returns the trade, or None if no second is left."""
    e_i, n = i + 1, a["n"]
    if e_i >= n - 1:
        return None
    e = float(a["o"][e_i])
    end = min(e_i + hold_s, n - 1)
    o, h, lo = a["o"][e_i:end + 1], a["h"][e_i:end + 1], a["l"][e_i:end + 1]
    if side > 0:
        s_hit = lo <= stop_px
        t_hit = h >= target_px + TICK
    else:
        s_hit = h >= stop_px
        t_hit = lo <= target_px - TICK
    t_hit[0] = False                                                    # the entry second is checked for the stop only
    js = int(np.argmax(s_hit)) if s_hit.any() else None
    jt = int(np.argmax(t_hit)) if t_hit.any() else None
    if js is not None and (jt is None or js <= jt):
        gapped = (o[js] < stop_px) if side > 0 else (o[js] > stop_px)
        px = float(o[js]) if (gapped and js > 0) else stop_px - side * TICK
        kind, j = "stop", js
    elif jt is not None:
        px, kind, j = target_px, "target", jt
    else:
        j = len(o) - 1
        nxt = e_i + j + 1
        px = float(a["o"][nxt]) if nxt < n else float(a["c"][n - 1])
        kind = "time"
    return {"side": side, "entry": e, "exit": px, "pts": side * (px - e), "gross": SPEC["notional"] * side * (px - e) / e,
            "cost": SPEC["notional"] * 2 * SPEC["cost_pts_side"] / e, "notional": SPEC["notional"], "hold_s": j + (1 if kind == "time" else 0),
            "exit_kind": kind, "exit_i": e_i + j, "mkt": "NQ"}


def run_candidates(a: dict, cand: list[tuple], p: dict) -> list[dict]:
    """cand: (second, side, stop price or None, target price or None), in time order. Applies cooldown and the cap."""
    out, free = [], 0
    last_entry = a["n"] - SPEC["no_entry_last_s"]
    for i, side, sp, tp in cand:
        if len(out) >= p["max_trades"]:
            break
        if i < free or i >= last_entry:
            continue
        e = float(a["o"][min(i + 1, a["n"] - 1)])
        sp = e * (1 - side * p["stop"]) if sp is None else sp
        tp = e * (1 + side * p["target"]) if tp is None else tp
        t = simulate(a, i, side, sp, tp, p["hold_s"])
        if t is None:
            continue
        out.append(t)
        free = t["exit_i"] + 1 + p["cooldown_s"]
    return out


# ---------------------------------------------------------------- signals

def sig_open_drive(a: dict, p: dict) -> list[tuple]:
    i = p["at_w"] - 1
    r = a["c"][i] / a["o"][0] - 1
    return [(i, 1 if r > 0 else -1, None, None)] if abs(r) >= p["min_move"] else []


def sig_vol_burst(a: dict, p: dict) -> list[tuple]:
    b, base_s = p["burst_s"], p["base_s"]
    v5 = roll_sum(a["v"], b)
    base = np.r_[np.full(b, np.nan), roll_sum(a["v"], base_s)[:-b]] / (base_s / b)
    r5 = np.r_[np.full(b, np.nan), a["c"][b:] / a["c"][:-b] - 1]
    ok = (v5 >= p["vol_mult"] * base) & (base > 0) & (np.abs(r5) >= p["min_r5"])
    ok[:p["from_w"]] = False
    return [(int(i), 1 if r5[i] > 0 else -1, None, None) for i in np.flatnonzero(ok)]


def sig_trend_pullback(a: dict, p: dict) -> list[tuple]:
    c, h, lo, v = a["c"], a["h"], a["l"], a["v"]
    tp_ = (h + lo + c) / 3
    vwap = np.cumsum(tp_ * v) / np.maximum(np.cumsum(v), 1)
    T = p["trend_s"]
    ret = np.r_[np.full(T, np.nan), c[T:] / c[:-T] - 1]
    hiT, loT = roll_max(h, T), roll_min(lo, T)
    pull_lo, pull_hi = roll_min(lo, p["pull_s"]), roll_max(h, p["pull_s"])
    prev_hi = np.r_[np.nan, roll_max(h, p["resume_s"])[:-1]]
    prev_lo = np.r_[np.nan, roll_min(lo, p["resume_s"])[:-1]]
    up = (c > vwap) & (ret >= p["trend_min"]) & (pull_lo <= hiT * (1 - p["pull_min"])) & (c > prev_hi)
    dn = (c < vwap) & (ret <= -p["trend_min"]) & (pull_hi >= loT * (1 + p["pull_min"])) & (c < prev_lo)
    up[:p["from_w"]] = dn[:p["from_w"]] = False
    return sorted([(int(i), 1, None, None) for i in np.flatnonzero(up)] + [(int(i), -1, None, None) for i in np.flatnonzero(dn)])


def sig_failed_break(a: dict, p: dict) -> list[tuple]:
    c, h, lo, n = a["c"], a["h"], a["l"], a["n"]
    lag, pk = p["level_lag_s"], p["poke_s"]
    lvl_hi = np.r_[np.full(lag, np.nan), np.maximum.accumulate(h)[:-lag]]
    lvl_lo = np.r_[np.full(lag, np.nan), np.minimum.accumulate(lo)[:-lag]]
    poke_hi, poke_lo = roll_max(h, pk), roll_min(lo, pk)
    pc = np.r_[np.nan, c[:-1]]
    sh = (poke_hi >= lvl_hi + TICK) & (c <= lvl_hi - TICK) & (pc > lvl_hi - TICK)
    lg = (poke_lo <= lvl_lo - TICK) & (c >= lvl_lo + TICK) & (pc < lvl_lo + TICK)
    sh[:p["from_w"]] = lg[:p["from_w"]] = False
    out = []
    for i in np.flatnonzero(sh | lg):
        i = int(i)
        if i + 1 >= n:
            continue
        side = -1 if sh[i] else 1
        e = float(a["o"][i + 1])
        stop = (poke_hi[i] + p["stop_ticks_beyond"] * TICK) if side < 0 else (poke_lo[i] - p["stop_ticks_beyond"] * TICK)
        dist = abs(stop - e)
        if not (p["stop_min"] * e <= dist <= p["stop_max"] * e) or (side < 0 and stop <= e) or (side > 0 and stop >= e):
            continue
        out.append((i, side, float(stop), float(e + side * p["target_r"] * dist)))
    return out


SIGNALS = {"scalp_open_drive": sig_open_drive, "scalp_vol_burst": sig_vol_burst, "scalp_trend_pullback": sig_trend_pullback,
           "scalp_failed_break": sig_failed_break}


def run_book(wins: dict, name: str) -> list[dict]:
    p = SPEC["books"][name]
    out = []
    for (day, tag), a in wins.items():
        if tag not in p["windows"]:
            continue
        for t in run_candidates(a, SIGNALS[name](a, p), p):
            out.append({**t, "day": day, "window": tag, "book": name})
    return out


def random_book(wins: dict, name: str, counts: dict, rng) -> list[dict]:
    """Same windows and entry counts, random second and side, the book's own stop/target/hold."""
    p = dict(SPEC["books"][name])
    if name == "scalp_failed_break":
        p["stop"], p["target"] = SPEC["scalp_extra"]["random_failed_break_stop"], SPEC["scalp_extra"]["random_failed_break_stop"] * p["target_r"]
    lo = p.get("from_w", p.get("at_w", 60))
    out = []
    for key, k in counts.items():
        a = wins[key]
        pick = np.sort(rng.integers(lo, a["n"] - SPEC["no_entry_last_s"], size=k))
        cand = [(int(i), int(rng.choice([-1, 1])), None, None) for i in pick]
        for t in run_candidates(a, cand, {**p, "cooldown_s": 0}):
            out.append({**t, "day": key[0], "window": key[1], "book": name})
    return out


def scalp_stats(trades: list[dict]) -> dict:
    if not trades:
        return {"trades": 0}
    t = pd.DataFrame(trades)
    st = F.trade_stats(trades)
    st.update({"avg_hold_min": round(float(t["hold_s"].mean() / 60), 2), "median_hold_s": int(t["hold_s"].median()),
               "exits": {k: int(v) for k, v in t["exit_kind"].value_counts().items()},
               "by_window": {k: {"n": int(len(x)), "net_pct": round(float((x["gross"] - x["cost"]).sum() * 100), 2)} for k, x in t.groupby("window")}})
    return st


def spread_check(root: Path) -> dict:
    """Report only: price gap between opposite-aggressor prints inside one second, from the trades sample."""
    try:
        gaps = []
        for f in sorted((root / "trades").glob("*/*.csv.gz")):
            d = pd.read_csv(f, usecols=["ts_event", "price", "side"])
            d = d[d["side"].isin(["A", "B"])]
            sec = pd.to_datetime(d["ts_event"], utc=True).dt.floor("s")
            flip = (d["side"] != d["side"].shift()) & (sec == sec.shift())
            gaps.append((d["price"] - d["price"].shift()).abs()[flip])
        g = pd.concat(gaps).dropna()
        g = g[g > 0]
        return {"files": len(gaps), "pairs": int(len(g)), "median_pts": float(g.median()), "p90_pts": float(g.quantile(0.9)),
                "share_one_tick": round(float((g <= TICK).mean()), 3)}
    except Exception as e:  # noqa: BLE001
        return {"status": f"not in data ({type(e).__name__})"}


# ---------------------------------------------------------------- fetch / run

def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_scalp_batch52.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    root = root_1s()
    if argv[0] == "fetch":                                       # nothing is downloaded here: the files are bought by hand
        fs = sorted((root / "ohlcv-1s").glob("*/*.csv.gz"))
        log = (root / "fetch.log").read_text().strip().splitlines()[-1] if (root / "fetch.log").exists() else "no log"
        days = sorted({f.name[:8] for f in fs})
        print(json.dumps({"files": len(fs), "days": len(days), "first": days[0] if days else None, "last": days[-1] if days else None,
                          "trades_files": len(list((root / "trades").glob("*/*.csv.gz"))), "download_log_last_line": log[:120]}))
        if not log.startswith("DONE"):
            sys.exit("the 1-second download has not finished (log does not end in DONE): nothing run")
        if not days or days[-1] < SPEC["last_day_at_least"].replace("-", ""):
            sys.exit("the Jul 2025 to Mar 2026 files are not in the search folder yet: nothing run")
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
        sys.exit(f"not registered: write 'Batch 52 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch52", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch52.json"
    if res_file.exists():
        sys.exit("batch 52 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted((root / "ohlcv-1s").glob("*/*.csv.gz"))
    wins = load_windows(root)
    ndays = len({k[0] for k in wins})
    last = max(k[0] for k in wins) if wins else None
    if ndays < SPEC["min_sessions"] or last is None or last < pd.Timestamp(SPEC["last_day_at_least"]):
        sys.exit(f"only {ndays} days of 1-second windows (last {last}): the Jul 2025-Mar 2026 files must be moved in first; not run, nothing recorded")
    man = hashlib.sha256("\n".join(f"{f.name}:{f.stat().st_size}" for f in files).encode()).hexdigest()
    mf = folder / "batch52_input_manifest.txt"
    mf.write_text(f"{len(files)} files sha256(name:size list) {man}\n")
    prov = RG.provenance(Path(__file__), [mf, data / "research" / "dtb3.csv"], base=folder)
    cut, st, sf = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["score_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= st]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    X = SPEC["scalp_extra"]
    res = {"batch": SPEC["batch"], "asset": "futures", "desk": "futures", "hold_style": "scalp", "fingerprint": fingerprint(), "trials_after": n_tr,
           "ledger_t_bar": bar, "last_bar": str(idx[-1].date()), "days": ndays, "windows": len(wins), "results": {}, "trade_stats": {},
           "regimes": {}, "yearly": {}, "corr": {}, "control": {}, "spread_check": spread_check(root), "provenance": prov}
    others = {"spy": spy_ret[spy_ret.index >= sf]}
    nf = folder / "batch48_noise_ref.csv"
    if nf.exists():
        others["noise_ref"] = pd.read_csv(nf, index_col=0, parse_dates=True).iloc[:, 0]
    rng = np.random.default_rng(X["seed"])
    for name in NAMES:
        trades = run_book(wins, name)
        g, c = F.daily_series(trades, idx)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ts_ = scalp_stats(trades)
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe_before_costs": F._sharpe(g[g.index >= sf])})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(name, stt)
        cnt = pd.Series([(t["day"], t["window"]) for t in trades]).value_counts().to_dict() if trades else {}
        real = F._sharpe((g - c)[idx >= sf]) or 0.0
        sh = []
        for _ in range(X["random_runs"]):
            rg, rc = F.daily_series(random_book(wins, name, cnt, rng), idx)
            sh.append(F._sharpe((rg - rc)[idx >= sf]) or 0.0)
        beat = float(np.mean([real > x for x in sh])) if sh else 0.0
        res["control"][name] = {"runs": len(sh), "median_sharpe": float(np.median(sh)) if sh else None, "p95_sharpe": float(np.percentile(sh, 95)) if sh else None,
                                "book_sharpe_excess_of_rf": real, "beats_share": round(beat, 3)}
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        extra = ts_.get("trades", 0) >= X["min_trades"] and beat >= X["beat_share"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"], sc["scalp_extra_ok"] = sig, bool(extra)
        sc["tier_v33"] = ("passes" if base and sig and extra and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and extra and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        sc["stretch_2_0"], sc["near_stretch"] = rs >= 2.0, rs >= 1.8
        sc["min_events_ok"] = ts_.get("days_traded", 0) >= SPEC["min_days"]
        if not sc["min_events_ok"]:
            sc["tier_v33"] = "not in data"
        res["corr"][name] = {k: round(float(r.corr(v.reindex(r.index))), 3) for k, v in others.items()}
        pts, mult = ts_.get("nq_pts_per_contract_net"), SPEC["multiplier_usd"]
        sc["asset"] = "futures"
        sc["futures"] = {"instrument": "NQ (E-mini Nasdaq-100), front month", "contract_multiplier_usd": mult, "points_per_trade": pts,
                         "usd_per_contract_per_trade": None if pts is None else round(pts * mult, 2),
                         "cost_per_contract_usd": 2 * SPEC["cost_pts_side"] * mult, "trades": ts_.get("trades"), "sessions": ndays,
                         "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"), "hold_style": "scalp",
                         "avg_hold_min": ts_.get("avg_hold_min"), "benchmark": "NQ buy and hold", "benchmark_sharpe": None, "benchmark_cagr": None}
        res["results"][name], res["trade_stats"][name] = sc, ts_
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        book.dropna().rename("ret").to_csv(folder / f"batch52_{name}.csv", header=True)
        print(f"PROGRESS {NAMES.index(name) + 1}/{len(NAMES)}", flush=True)
    b50 = folder / "batch50.json"
    if b50.exists():
        bh = json.loads(b50.read_text())["results"].get("nq_buy_hold", {})
        for name in NAMES:
            res["results"][name]["futures"].update({"benchmark_sharpe": bh.get("sharpe"), "benchmark_cagr": bh.get("cagr")})
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch52", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 52: NQ scalps on 1-second bars (asset futures, scalp)")
    print(json.dumps({k: res[k] for k in ("asset", "hold_style", "trials_after", "ledger_t_bar", "last_bar", "days", "windows")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "scalp_extra_ok", "tier_v33", "near_stretch", "min_events_ok", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
        print("CONTROL " + name + " " + json.dumps(res["control"][name]))
        print("CORR " + name + " " + json.dumps(res["corr"][name]))
    print("SPREAD " + json.dumps(res["spread_check"]))
    for name, y in res["yearly"].items():
        print("YEARLY " + name + " " + json.dumps(y))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _arr(prices_ohlc: list[tuple]) -> dict:
    o, h, lo, c = (np.array(x, float) for x in zip(*prices_ohlc))
    return {"o": o, "h": h, "l": lo, "c": c, "v": np.ones(len(o)), "n": len(o)}


def _fake(seed: int, ndays: int, plant: bool) -> dict:
    rng = np.random.default_rng(seed)
    out, px = {}, 20000.0
    for day in pd.bdate_range("2021-01-04", periods=ndays):
        n = 7200
        r = rng.normal(0, 6e-5, n)
        if plant:
            j = rng.choice([-1, 1])
            r[:60] += j * 3e-5                                           # an opening push ...
            r[60:360] += j * 8e-6                                        # ... that carries on for five minutes
        c = px * np.exp(np.cumsum(r))
        c = np.round(c / TICK) * TICK
        o = np.r_[px, c[:-1]]
        out[(day, "am")] = {"o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": rng.integers(1, 40, n).astype(float), "n": n}
        px = float(c[-1])
    return out


def selftest() -> None:
    flat = (100.0, 100.0, 100.0, 100.0)
    # long from 100: stop 99.5 touched at second 3 -> filled one tick worse
    a = _arr([flat, flat, flat, (100, 100, 99.4, 99.6), flat, flat])
    t = simulate(a, 0, 1, 99.5, 101.0, 4)
    assert t["exit_kind"] == "stop" and abs(t["exit"] - 99.25) < 1e-9, t
    # target 101 only touched -> no fill; traded one tick through -> fill at 101
    a = _arr([flat, flat, (100, 101.0, 100, 100.5), (100.5, 101.25, 100.5, 101), flat, flat])
    t = simulate(a, 0, 1, 99.0, 101.0, 4)
    assert t["exit_kind"] == "target" and t["exit"] == 101.0 and t["exit_i"] == 3, t
    # stop and target in the same second -> stop
    a = _arr([flat, flat, (100, 102, 99, 100), flat, flat])
    assert simulate(a, 0, 1, 99.5, 101.0, 3)["exit_kind"] == "stop"
    # gap through the stop -> filled at that second's open
    a = _arr([flat, flat, (98, 98, 98, 98), flat, flat])
    t = simulate(a, 0, 1, 99.5, 101.0, 3)
    assert t["exit_kind"] == "stop" and t["exit"] == 98.0, t
    # nothing hit -> time exit at the open after the hold limit
    a = _arr([flat, flat, flat, flat, (100.5, 100.5, 100.5, 100.5), flat])
    t = simulate(a, 0, 1, 99.0, 102.0, 2)
    assert t["exit_kind"] == "time" and t["exit"] == 100.5, t
    # short mirror: stop above
    a = _arr([flat, flat, (100, 100.6, 100, 100.2), flat, flat])
    t = simulate(a, 0, -1, 100.5, 99.0, 3)
    assert t["exit_kind"] == "stop" and abs(t["exit"] - 100.75) < 1e-9, t
    out = {}
    for plant in (False, True):
        wins = _fake(52, 150, plant)
        idx = pd.DatetimeIndex(sorted({k[0] for k in wins}))
        row = {}
        for name in NAMES:
            tr = run_book(wins, name)
            g, c = F.daily_series(tr, idx)
            row[name] = {"trades": len(tr), "gross_sharpe": F._sharpe(g), "avg_hold_min": scalp_stats(tr).get("avg_hold_min")}
            for t in tr:
                assert t["hold_s"] <= SPEC["books"][name]["hold_s"] + 1 and t["exit_kind"] in ("stop", "target", "time")
        out[f"plant_{plant}"] = row
    print(json.dumps(out, indent=1))
    a_, b_ = out["plant_False"]["scalp_open_drive"], out["plant_True"]["scalp_open_drive"]
    assert b_["trades"] > 50 and (b_["gross_sharpe"] or 0) > (a_["gross_sharpe"] or 0) + 2.0, "planted opening drive not found"
    wins = _fake(7, 30, False)
    cnt = {k: 2 for k in wins}
    rb = random_book(wins, "scalp_failed_break", cnt, np.random.default_rng(1))
    assert 30 <= len(rb) <= 60
    print("selftest ok")


if __name__ == "__main__":
    main()
