"""Batch 44 (docs/29, "Batch 44: level-rejection day trade on QQQ"), server runner, protocol v3.3. Registered first.

Toluwani's written reading (Dec 6 2026) of how one futures day trader trades Nasdaq futures, moved to QQQ. The rules are
his, fixed here before any return is read; one counted trial. QQQ regular session, 1-minute bars from the minute
archive (<minute root>/bars/QQQ.parquet, session 1 = regular hours), 2011-04-01 to 2025-06-30 (the ticker was QQQQ
before March 2011; data from 2025-07-01 stays sealed).

  levels       fixed before each open: yesterday's high and low; last calendar week's high and low; last week's VWAP
               (typical price x volume over every regular-hours minute); last week's point of control (the 0.02%-wide
               price bin with the most volume, minute volume put at the minute's close).
  entry        09:45 to 11:59 (bar start, ET). Price coming up to a level from below (previous minute closed below it)
               sells short at the level; coming down from above buys. Limit at the level, filled only when the minute
               trades at least 1 cent through it. At most two entries per level per day; a level the open gapped
               through (between yesterday's close and today's open) is skipped for the day. One position at a time;
               when two levels are hit in one minute, the one nearer the previous close is taken.
  stop         0.07% of the level beyond the level; a minute that opens beyond it fills at its open.
  target       0.25% from the entry; if today's session VWAP at entry lies between the entry and the target, half is
               closed there (a limit, 1 cent through) and the rest at the target. A minute that touches the stop and
               a target counts as the stop; the entry minute itself is checked for the stop only.
  time exits   not in profit at the close of the 5th minute after entry -> out at that close; out at 12:59's close.
  size         4x notional per trade (intraday buying power); the book holds T-bills otherwise.
  costs 1x     per side, of notional: limit fills (entry, half, target) 0.5 bps; stop and time exits 1.0 bps (market
               orders); commission 0.1 bps. 2x and 3x reported.

Report only (not trials): his control, the same rules on levels shifted by a random 0.25-1.0% up or down (200 runs,
seed 44); per-trade statistics (trades, win rate, average win and loss, per-trade profit factor, average hold);
results by level type; years. Scoring v3.3. Trials 1 (302 -> 303).

  cd ~/abg-next && .venv/bin/python scripts/level_reject_batch44.py fetch | fingerprint | run
  python scripts/level_reject_batch44.py selftest            # synthetic minutes, no data, no ledger
Writes research/books/batch44.json ("desk": "day") and batch44_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch44", "protocol": "v3.3", "desk": "day", "symbol": "QQQ", "source": "minute archive bars/QQQ.parquet, session 1",
    "since": "2011-04-01", "holdout_from": "2025-07-01", "score_from": "2011-07-01",
    "levels": ["prev_high", "prev_low", "week_high", "week_low", "week_vwap", "week_poc"], "poc_bin_pct": 0.0002,
    "entry_window": ["09:45", "11:59"], "flat_at": "12:59", "tick": 0.01, "max_entries_per_level": 2,
    "stop_pct": 0.0007, "target_pct": 0.0025, "half_at_vwap": True, "time_exit_min": 5, "notional": 4.0,
    "bps_side": {"limit": 0.5, "market": 1.0, "commission": 0.1},
    "control": {"runs": 200, "shift_pct": [0.0025, 0.01], "seed": 44},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 302, "this_batch": 1, "alpha": 0.05},
}
MIN = lambda hhmm: int(hhmm[:2]) * 60 + int(hhmm[3:])  # noqa: E731


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 44 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def minute_root() -> Path:
    return Path(os.environ.get("ABG_MINUTE_ROOT", "~/minute-data/store")).expanduser()


# ---------------------------------------------------------------- data

def _read_via_minute_venv(path: Path, cols: list) -> pd.DataFrame:
    import subprocess
    import tempfile
    py = Path(os.environ.get("ABG_MINUTE_PY", "~/abg-minute/.venv/bin/python")).expanduser()
    if not py.exists():
        sys.exit(f"no parquet reader: pip install pyarrow in this venv, or set ABG_MINUTE_PY (tried {py})")
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "m.csv"
        code = ("import sys, pandas as pd; pd.read_parquet(sys.argv[1], columns=sys.argv[3].split(','))"
                ".to_csv(sys.argv[2], index=False)")
        r = subprocess.run([str(py), "-I", "-c", code, str(path), str(out), ",".join(cols)], capture_output=True, text=True, timeout=1800)
        if r.returncode != 0:
            sys.exit(f"parquet conversion via {py} failed: {r.stderr[-400:]}")
        print(json.dumps({"parquet_reader": str(py)}))
        return pd.read_csv(out)


def load_minutes(path: Path, start: str, end: str) -> pd.DataFrame:
    cols = ["ts", "open", "high", "low", "close", "volume", "session"]
    try:
        import pyarrow  # noqa: F401
        df = pd.read_parquet(path, columns=cols)
    except ImportError:                       # this venv has no parquet reader: let the minute archive's own venv convert it
        df = _read_via_minute_venv(path, cols)
    df = df[df["session"] == 1]
    ts = pd.to_datetime(df["ts"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    df = df.drop(columns=["ts", "session"]).set_index(pd.DatetimeIndex(ts, name="ts")).sort_index()
    return df[(df.index >= pd.Timestamp(start)) & (df.index < pd.Timestamp(end))]


MIN_BARS = 200          # a full session has 390 one-minute bars, a half day 210


def day_frames(df: pd.DataFrame) -> dict:
    """Sessions with at least MIN_BARS bars; incomplete sessions are dropped (counted by bar_check)."""
    return {d: g for d, g in df.groupby(df.index.normalize()) if len(g) >= MIN_BARS}


def bar_check(df: pd.DataFrame) -> dict:
    n = df.groupby(df.index.normalize()).size()
    out = {"sessions": int(len(n)), "full_390": int((n == 390).sum()), "half_210": int((n == 210).sum()),
           "under_200": int((n < MIN_BARS).sum()), "under_380_not_half": int(((n < 380) & (n != 210)).sum())}
    out["share_under_200"] = round(out["under_200"] / max(out["sessions"], 1), 4)
    return out


def levels_for(days: list, frames: dict) -> dict:
    """Levels for each day from earlier days only: {day: {name: price}} plus prev_close."""
    daily = pd.DataFrame({d: {"high": g["high"].max(), "low": g["low"].min(), "close": g["close"].iloc[-1]} for d, g in frames.items()}).T.sort_index()
    wk = pd.Series({d: (d - pd.Timedelta(days=d.weekday())) for d in days})
    week_stats = {}
    for w, ds in wk.groupby(wk).groups.items():
        g = pd.concat([frames[d] for d in ds])
        tp = (g["high"] + g["low"] + g["close"]) / 3
        v = g["volume"].clip(lower=0)
        vwap = float((tp * v).sum() / v.sum()) if v.sum() > 0 else float("nan")
        width = vwap * SPEC["poc_bin_pct"] if np.isfinite(vwap) else float("nan")
        if np.isfinite(width) and width > 0:
            b = np.floor(g["close"] / width)
            poc = float((v.groupby(b).sum().idxmax() + 0.5) * width)
        else:
            poc = float("nan")
        week_stats[w] = {"week_high": float(g["high"].max()), "week_low": float(g["low"].min()), "week_vwap": vwap, "week_poc": poc}
    out = {}
    for i, d in enumerate(days):
        if i == 0:
            continue
        prev = days[i - 1]
        w_prev = wk[d] - pd.Timedelta(days=7)
        if w_prev not in week_stats:
            continue
        out[d] = {"prev_high": float(daily.at[prev, "high"]), "prev_low": float(daily.at[prev, "low"]), **week_stats[w_prev],
                  "_prev_close": float(daily.at[prev, "close"])}
    return out


# ---------------------------------------------------------------- one day's trades

def trade_day(g: pd.DataFrame, lv: dict, shift: dict | None = None) -> list[dict]:
    """All trades of one day. shift: {level name: multiplier} for the control (levels moved by a fraction)."""
    tick, sp, tp_ = SPEC["tick"], SPEC["stop_pct"], SPEC["target_pct"]
    t0, t1, tf = MIN(SPEC["entry_window"][0]), MIN(SPEC["entry_window"][1]), MIN(SPEC["flat_at"])
    mins = (g.index.hour * 60 + g.index.minute).to_numpy()
    O, H, L, C, V = (g[c].to_numpy(float) for c in ("open", "high", "low", "close", "volume"))
    tpv = (H + L + C) / 3 * np.clip(V, 0, None)
    cv = np.cumsum(np.clip(V, 0, None))
    svwap = np.where(cv > 0, np.cumsum(tpv) / np.where(cv > 0, cv, 1), np.nan)
    pc, o0 = lv["_prev_close"], O[0]
    levels = {}
    for k in SPEC["levels"]:
        x = lv.get(k)
        if x is None or not np.isfinite(x):
            continue
        if shift:
            x = x * (1 + shift[k])
        if min(pc, o0) < x < max(pc, o0):                       # gapped through: skip today
            continue
        levels[k] = x
    used = {k: 0 for k in levels}
    trades, i, n = [], 1, len(C)
    while i < n:
        if mins[i] < t0:
            i += 1
            continue
        if mins[i] > t1:
            break
        hit = []
        for k, x in levels.items():
            if used[k] >= SPEC["max_entries_per_level"]:
                continue
            if C[i - 1] < x and H[i] >= x + tick:
                hit.append((abs(x - pc), k, x, -1))
            elif C[i - 1] > x and L[i] <= x - tick:
                hit.append((abs(x - pc), k, x, 1))
        if not hit:
            i += 1
            continue
        _, k, x, side = min(hit)
        used[k] += 1
        entry = x
        stop = x * (1 - side * sp)
        target = entry * (1 + side * tp_)
        vw = svwap[i - 1] if i > 0 else np.nan
        half = vw if SPEC["half_at_vwap"] and np.isfinite(vw) and (side * (vw - entry) > 0) and (side * (target - vw) > 0) else None
        pieces, left, j, exit_kind = [], 1.0, i, None
        while j < n:
            first = j == i
            # stop (checked on the entry minute too); a minute opening beyond it fills at the open
            hit_stop = (L[j] <= stop) if side > 0 else (H[j] >= stop)
            if hit_stop:
                px = stop if first or (side * (O[j] - stop) > 0) else O[j]
                pieces.append((left, px, "market"))
                left, exit_kind = 0.0, "stop"
                break
            if not first:
                if half is not None and left == 1.0 and ((H[j] >= half + tick) if side > 0 else (L[j] <= half - tick)):
                    pieces.append((0.5, half, "limit"))
                    left = 0.5
                if (H[j] >= target + tick) if side > 0 else (L[j] <= target - tick):
                    pieces.append((left, target, "limit"))
                    left, exit_kind = 0.0, "target"
                    break
            if mins[j] - mins[i] >= SPEC["time_exit_min"] and exit_kind is None and side * (C[j] - entry) <= 0 and not first:
                if mins[j] - mins[i] == SPEC["time_exit_min"] or j == i + SPEC["time_exit_min"]:
                    pieces.append((left, C[j], "market"))
                    left, exit_kind = 0.0, "no_profit_5m"
                    break
            if mins[j] >= tf:
                pieces.append((left, C[j], "market"))
                left, exit_kind = 0.0, "flat_1pm"
                break
            j += 1
        if left > 0:                                            # data ended inside the trade
            pieces.append((left, C[min(j, n - 1)], "market"))
            exit_kind = exit_kind or "end_of_data"
        bps = SPEC["bps_side"]
        gross = sum(w * side * (px / entry - 1) for w, px, _ in pieces)
        cost = (bps["limit"] + bps["commission"]) / 1e4 + sum(w * (bps[kind] + bps["commission"]) / 1e4 for w, _, kind in pieces)
        trades.append({"day": g.index[0].normalize(), "level": k, "side": side, "entry_min": int(mins[i]), "exit": exit_kind,
                       "hold_min": int(mins[min(j, n - 1)] - mins[i]), "gross": gross, "cost": cost})
        i = max(j + 1, i + 1)
    return trades


def run_book(frames: dict, lvls: dict, shift_fn=None) -> list[dict]:
    out = []
    for d, lv in lvls.items():
        g = frames.get(d)
        if g is None or len(g) < 200:
            continue
        out += trade_day(g, lv, shift_fn() if shift_fn else None)
    return out


def daily_series(trades: list[dict], idx: pd.DatetimeIndex, mult: float = 1.0) -> tuple[pd.Series, pd.Series]:
    """Daily gross and cost (fraction of equity) at the book's notional."""
    g, c = pd.Series(0.0, idx), pd.Series(0.0, idx)
    if trades:
        t = pd.DataFrame(trades)
        gg = t.groupby("day")["gross"].sum() * SPEC["notional"]
        cc = t.groupby("day")["cost"].sum() * SPEC["notional"] * mult
        g = g.add(gg.reindex(idx).fillna(0.0), fill_value=0.0)
        c = c.add(cc.reindex(idx).fillna(0.0), fill_value=0.0)
    return g, c


def trade_stats(trades: list[dict]) -> dict:
    if not trades:
        return {"trades": 0}
    t = pd.DataFrame(trades)
    net = t["gross"] - t["cost"]
    w, l_ = net[net > 0], net[net <= 0]
    return {"trades": int(len(t)), "trades_a_year": round(len(t) / max(t["day"].nunique() / 252, 1e-9), 1), "win_rate": round(float((net > 0).mean()), 3),
            "avg_win_pct": round(float(w.mean() * 100), 4) if len(w) else None, "avg_loss_pct": round(float(l_.mean() * 100), 4) if len(l_) else None,
            "pf_per_trade": round(float(w.sum() / -l_.sum()), 3) if len(l_) and l_.sum() < 0 else None,
            "avg_hold_min": round(float(t["hold_min"].mean()), 1), "long_share": round(float((t["side"] > 0).mean()), 3),
            "exits": {k: int(v) for k, v in t["exit"].value_counts().items()},
            "by_level": {k: {"trades": int(len(x)), "mean_net_bps": round(float((x["gross"] - x["cost"]).mean() * 1e4), 2)} for k, x in t.groupby("level")},
            "by_year_net_bps": {int(y): round(float((x["gross"] - x["cost"]).sum() * 1e4), 1) for y, x in t.groupby(t["day"].dt.year)}}


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def control(frames: dict, lvls: dict, idx: pd.DatetimeIndex, rf: pd.Series) -> dict:
    c = SPEC["control"]
    rng = np.random.default_rng(c["seed"])
    lo, hi = c["shift_pct"]

    def shift():
        return {k: float(rng.choice([-1, 1]) * rng.uniform(lo, hi)) for k in SPEC["levels"]}
    sh = []
    for _ in range(c["runs"]):
        g, cc = daily_series(run_book(frames, lvls, shift), idx)
        sh.append(_sharpe(g - cc) or 0.0)
    return {"runs": c["runs"], "median_sharpe": float(np.median(sh)), "p95_sharpe": float(np.percentile(sh, 95)), "sharpes": [round(x, 3) for x in sh]}


# ---------------------------------------------------------------- fetch / run

def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/level_reject_batch44.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    src = minute_root() / "bars" / f"{SPEC['symbol']}.parquet"
    if argv[0] == "fetch":                                       # no network: checks the archive file and prints coverage
        if not src.exists():
            sys.exit(f"{src} not found: set ABG_MINUTE_ROOT")
        df = load_minutes(src, SPEC["since"], SPEC["holdout_from"])
        n = df.groupby(df.index.normalize()).size()
        print(json.dumps({"file": str(src), "first": str(df.index[0]), "last": str(df.index[-1]), **bar_check(df),
                          "by_year": {int(y): int(v) for y, v in n.groupby(n.index.year).size().items()}}))
        return
    sys.path.insert(0, str(ROOT))
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.config import Settings
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 44 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch44", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch44.json"
    if res_file.exists():
        sys.exit("batch 44 already ran; a rerun would be a new trial. Register a new batch instead")
    if not src.exists():
        sys.exit(f"{src} not found: set ABG_MINUTE_ROOT")
    prov = RG.provenance(Path(__file__), [src, data / "research" / "dtb3.csv"], base=src.parent.parent)
    df = load_minutes(src, SPEC["since"], SPEC["holdout_from"])
    bc = bar_check(df)
    print("BARS " + json.dumps(bc))
    if bc["share_under_200"] > 0.02:
        sys.exit(f"QQQ minute file has {bc['under_200']} sessions under {MIN_BARS} bars ({bc['share_under_200']:.1%}): not run, no trial counted")
    frames = day_frames(df)
    days = sorted(frames)
    lvls = levels_for(days, frames)
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    trades = run_book(frames, lvls)
    g, c = daily_series(trades, idx)
    book = rf + g - c
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    r = book[book.index >= pd.Timestamp(SPEC["score_from"])].dropna()
    sc = B19.score(r, rf, spy_ret, None, bar)
    a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
    sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
               "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe_before_costs": _sharpe(g[g.index >= pd.Timestamp(SPEC["score_from"])])})
    stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
    sc["cost_stress"], sc["cost_text"] = stt, CS.as_text("level_reject_qqq", stt)
    ch = sc["checks"]
    sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
    base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
    rs = sc["recent_wf_sharpe"] or -9
    sc["v32_significant"] = sig
    sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                      else "close to goal" if base and rs >= 0.8 else "below")
    ctl = control(frames, lvls, idx, rf)
    full_net = _sharpe((g - c)[g.index >= pd.Timestamp(SPEC["score_from"])])
    ctl["book_full_sharpe_excess_of_rf"] = full_net
    ctl["book_beats_share_of_shifted"] = round(float(np.mean([full_net is not None and full_net > x for x in ctl["sharpes"]])), 3)
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "levels_days": len(lvls), "bar_check": bc, "results": {"level_reject_qqq": sc}, "trade_stats": trade_stats(trades),
           "control_shifted_levels": {k: v for k, v in ctl.items() if k != "sharpes"}, "regimes": {"level_reject_qqq": regime_score(r, rf, spy_ret)},
           "provenance": prov}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    book.dropna().rename("ret").to_csv(folder / "batch44_level_reject_qqq.csv", header=True)
    row = RG.record(name="batch44", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 44: level-rejection day trade on QQQ")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "levels_days")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "cost_text")
    print(json.dumps({"name": "level_reject_qqq", **{x: sc.get(x) for x in keys}}, default=str))
    print("TRADES " + json.dumps(res["trade_stats"], default=str))
    print("CONTROL " + json.dumps(res["control_shifted_levels"], default=str))
    print("YEARS " + json.dumps(sc.get("years_ret"), default=str))
    print("REGIMES " + json.dumps(res["regimes"], default=str))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake_minutes(seed: int, days: int, bounce: bool) -> pd.DataFrame:
    """Random-walk minutes; with bounce=True price is pushed back off yesterday's high/low (a planted rejection)."""
    rng = np.random.default_rng(seed)
    rows, px, prev_hi, prev_lo = [], 300.0, None, None
    for d in pd.bdate_range("2011-04-04", periods=days):
        hi, lo = -1e9, 1e9
        for m in range(390):
            o = px
            drift = 0.0
            if bounce and prev_hi is not None and 15 <= m <= 150:
                if abs(px / prev_hi - 1) < 0.0006:
                    drift = -0.0004
                elif abs(px / prev_lo - 1) < 0.0006:
                    drift = 0.0004
            px = o * (1 + rng.normal(drift, 0.0006))
            h, l_ = max(o, px) * (1 + abs(rng.normal(0, 1e-4))), min(o, px) * (1 - abs(rng.normal(0, 1e-4)))
            hi, lo = max(hi, h), min(lo, l_)
            rows.append((d + pd.Timedelta(minutes=570 + m), o, h, l_, px, 1e4 * (1 + rng.random())))
        prev_hi, prev_lo = hi, lo
    return pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).set_index("ts")


def selftest() -> None:
    out = {}
    for bounce in (False, True):
        df = _fake_minutes(3, 260, bounce)
        frames = day_frames(df)
        days = sorted(frames)
        lv = levels_for(days, frames)
        idx = pd.DatetimeIndex(days)
        tr = run_book(frames, lv)
        g, c = daily_series(tr, idx)
        out[f"bounce_{bounce}"] = {"gross_sharpe": _sharpe(g), "net_sharpe": _sharpe(g - c), **{k: v for k, v in trade_stats(tr).items() if k in ("trades", "win_rate", "pf_per_trade", "avg_hold_min", "exits")}}
    print(json.dumps(out, indent=1))
    a, b = out["bounce_False"], out["bounce_True"]
    assert a["trades"] > 100 and b["trades"] > 100, "too few trades"
    # a random walk must not show an edge; it may be negative (tight stop + 1-tick-through limit fills are conservative)
    assert (a["gross_sharpe"] or 0) < 1.0, "random walk shows an edge"
    assert (b["gross_sharpe"] or 0) > (a["gross_sharpe"] or 0) + 1.0, "planted rejection not found"
    print("selftest ok")


if __name__ == "__main__":
    main()
