"""Batch 199 (docs/29, "Batch 199: do the market scanner's flags predict?"), server runner, protocol v3.3. Registered first.

Toluwani asked (Dec 12 2026) for a bot that flags trends forming across the market during the session, and for it to be
tested. The scanner is abg/research_bot/market_scan.py (display and alerts only; no book trades on it). This batch scores
its four flags with THE SAME functions on the 1-minute archive (S&P names, research only, never redistributed), fixed
before any outcome is read:

  breakout   first 5-minute close today past yesterday's regular-hours high / low, relative volume >= 2   (stock)
  volume     first bar with relative volume >= 3 and a move >= 1% since the open, direction = the move   (stock)
  sector     sector ETF's move since the open minus SPY's, |z| >= 2 vs the same bar's prior 60 sessions  (sector ETF)
  breadth    share of the pool above today's VWAP moves >= 25 points within 30 minutes                    (SPY)

Each flag is followed in its own direction from the close of the NEXT 5-minute bar (5 minutes for a person to act) to
(a) 60 minutes later ("hour") and (b) the 15:55-16:00 bar's close ("day"). Flags only from the 10:00 to 15:00 bar closes,
first trigger per name per day (breadth: once each way). Outcome for stock and sector flags = the name's return minus
SPY's over the same minutes (what a SPY-hedged trade would get); breadth = SPY's own return. Costs per side: stocks 3.2
bps (measured median half-spread 2.97 + 0.2 fees), sector ETFs 1.2 bps (ASSUMED, not measured), SPY 0.4 (0.18 measured
+ 0.2); a hedged trade pays both legs. 2x costs reported. Baseline = the same name's average signed outcome at the same
bar on all days (time-of-day drift), reported as "vs baseline".

Trials 8 (4 flags x 2 horizons). t = mean of daily-average net outcomes / its standard error (clustered by day).
Verdict per flag and horizon, written first:
  "predicts"            net mean > 0, t >= the ledger bar, vs-baseline mean > 0, and net mean > 0 in both halves
  "hint, not proven"    net mean > 0, t >= 2.0, net mean > 0 in both halves
  "no edge after costs" anything else
Window 2016-01-04 to 2025-06-30 (later sealed), scored from 2016-04-01; halves split 2021-01-01; sessions where SPY lacks
the 15:55 bar (half days, gaps) are dropped. Pool = <minute store>/clean_tickers.txt minus ETFs (S&P names past and
present that pass QA; survivors lean in). Sector ETFs in the archive: XLB XLE XLF XLI XLK XLP XLU XLV XLY SMH (live also
shows XLC and XLRE, which the archive lacks). Archive volume is consolidated; live uses the IEX slice against its own
history (same ratio idea, different feed: noted on the site). Expectation, written first: breakouts and volume flags
near zero or negative after costs (single-stock intraday rules failed in batches 51 and 182); breadth and sector a
small hourly drift at most.

  cd ~/abg-next && . ~/minute-data/research.env && .venv/bin/python scripts/market_scan_batch199.py fingerprint | run
  python scripts/market_scan_batch199.py selftest
Writes research/books/batch199.json (read by the scanner for its label) and research/market_scan/batch199_events.csv.gz.
Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from multiprocessing import Pool
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from abg.research_bot import market_scan as M  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch199", "protocol": "v3.3", "desk": "day", "kind": "flag test (display tool, no book)",
    "scanner": dict(M.SPEC), "flags": ["breakout", "volume", "sector", "breadth"], "horizons": {"hour": 12, "day": "close"},
    "entry_delay_bars": 1, "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-04-01", "half_split": "2021-01-01",
    "sectors": ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY", "SMH"],
    "etf_excluded": ["SPY", "QQQ", "IWM", "DIA", "MDY", "XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY", "GLD", "TLT",
                     "IEF", "HYG", "EEM", "EFA", "VTI", "SMH", "XBI", "KRE", "IYR", "UPRO", "SPXU", "TQQQ", "SQQQ"],
    "bps_side": {"stock": 3.2, "sector": 1.2, "SPY": 0.4}, "cost_stress": 2.0, "min_rth_minutes": 300,
    "verdict": {"t_hint": 2.0, "both_halves": True},
    "ledger": {"before": 588, "this_batch": 8, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 199 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def store() -> Path:
    return Path(os.environ.get("ABG_MINUTE_ROOT", "~/minute-data/store")).expanduser()


# --------------------------------------------------------------------------- data
def five_min(df: pd.DataFrame, days: pd.DatetimeIndex) -> dict:
    """1-minute rows (ts NY naive index, regular hours) -> days x 78 five-minute arrays on the global day index."""
    shp = (len(days), M.NB)
    out = {x: np.full(shp, np.nan) for x in ("o", "h", "l", "c", "v", "pv")}
    if df.empty:
        return out
    d = days.get_indexer(df.index.normalize())
    k = ((df.index.hour * 60 + df.index.minute).values - 570) // 5
    ok = (d >= 0) & (k >= 0) & (k < M.NB)
    g = pd.DataFrame({"d": d[ok], "k": k[ok], "o": df["open"].values[ok], "h": df["high"].values[ok], "l": df["low"].values[ok],
                      "c": df["close"].values[ok], "v": df["volume"].values[ok]})
    g["pv"] = g["c"] * g["v"]
    a = g.groupby(["d", "k"], sort=True).agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), v=("v", "sum"), pv=("pv", "sum"))
    di, ki = a.index.get_level_values(0).values, a.index.get_level_values(1).values
    for x in out:
        out[x][di, ki] = a[x].values
    n = np.bincount(d[ok], minlength=len(days))
    for x in out:
        out[x][n < SPEC["min_rth_minutes"]] = np.nan                   # thin or broken sessions: not used
    return out


def load(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path, columns=["ts", "open", "high", "low", "close", "volume", "session"])
    df = df[df["session"] == 1]
    ts = pd.to_datetime(df["ts"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    df = df.drop(columns=["ts", "session"]).set_index(pd.DatetimeIndex(ts, name="ts")).sort_index()
    return df[(df.index >= pd.Timestamp(SPEC["since"])) & (df.index < pd.Timestamp(SPEC["holdout_from"]))]


def context(m: dict) -> dict:
    """Per-day context from PRIOR days only: yesterday's high/low, median cumulative volume by bar (20 sessions)."""
    ph = np.r_[np.nan, np.nanmax(np.where(np.isnan(m["h"]), -np.inf, m["h"]), axis=1)[:-1]]
    pl = np.r_[np.nan, np.nanmin(np.where(np.isnan(m["l"]), np.inf, m["l"]), axis=1)[:-1]]
    ph[~np.isfinite(ph)], pl[~np.isfinite(pl)] = np.nan, np.nan
    cv = M.cum_volume(m["v"])
    cv[np.isnan(m["c"]).all(axis=1)] = np.nan
    med = M.trailing(cv, M.SPEC["rv_days"], np.nanmedian)
    return {"prev_h": ph, "prev_l": pl, "med_cum": med}


# --------------------------------------------------------------------------- outcomes
def fwd(c: np.ndarray, k: int, hz: str) -> tuple[np.ndarray, np.ndarray]:
    """Entry close (bar k + delay) and exit close (12 bars later, or the last bar) for every day, from ffilled closes."""
    e = min(k + SPEC["entry_delay_bars"], M.NB - 1)
    x = min(e + SPEC["horizons"]["hour"], M.NB - 1) if hz == "hour" else M.NB - 1
    return c[:, e], c[:, x]


def signed_outcomes(ev: np.ndarray, c: np.ndarray, spy_c: np.ndarray | None) -> list[tuple]:
    """(day, bar, dir, hz, gross, base) per event; gross = dir x (name - SPY) or dir x SPY return; base = same-bar all-day mean."""
    rows = []
    cf = M.ffill(c)
    for k in range(M.SPEC["first_bar"], M.SPEC["last_bar"] + 1):
        days = np.flatnonzero(ev[:, k])
        if not len(days):
            continue
        for hz in SPEC["horizons"]:
            a, b = fwd(cf, k, hz)
            r = b / a - 1
            if spy_c is not None:
                sa, sb = fwd(spy_c, k, hz)
                r = r - (sb / sa - 1)
            base = float(np.nanmean(r))
            for d in days:
                if np.isfinite(r[d]):
                    rows.append((int(d), k, int(ev[d, k]), hz, float(r[d]), base))
    return rows


def work(args) -> dict:
    t, path, days, spy_c = args
    try:
        m = five_min(load(Path(path)), pd.DatetimeIndex(days))
    except Exception as e:  # noqa: BLE001
        return {"ticker": t, "error": f"{type(e).__name__}: {str(e)[:120]}"}
    if np.isnan(m["c"]).all():
        return {"ticker": t, "error": "no sessions in window"}
    cx = context(m)
    o = M.day_open(m)
    rv = M.rel_volume(m["v"], cx["med_cum"])
    ev = {"breakout": M.breakout_events(m["c"], cx["prev_h"], cx["prev_l"], rv), "volume": M.volume_events(m["c"], o, rv)}
    rows = [(t, f, *r) for f, e in ev.items() for r in signed_outcomes(e, m["c"], spy_c)]
    av = M.above_vwap(m["c"], m["v"], m["pv"])
    return {"ticker": t, "rows": rows, "above": np.where(np.isnan(av), -1, av).astype(np.int8)}


# --------------------------------------------------------------------------- stats
def stats(a: pd.DataFrame, days: pd.DatetimeIndex, bar: float) -> dict:
    if a.empty:
        return {"events": 0, "verdict": "no edge after costs", "note": "no events"}
    dd = days[a["day"].values]
    half = dd >= pd.Timestamp(SPEC["half_split"])

    def tstat(x: pd.Series, d) -> tuple[float, float, int]:
        g = x.groupby(d).mean()
        n = len(g)
        return float(g.mean()), (float(g.mean() / g.std(ddof=1) * np.sqrt(n)) if n > 2 and g.std(ddof=1) > 0 else 0.0), n

    mean, t, nd = tstat(a["net"], dd)
    h1, t1, _ = tstat(a["net"][~half], dd[~half]) if (~half).any() else (0.0, 0.0, 0)
    h2, t2, _ = tstat(a["net"][half], dd[half]) if half.any() else (0.0, 0.0, 0)
    vb = float((a["gross"] - a["dir"] * a["base"]).mean())
    out = {"events": int(len(a)), "days": nd, "net_bps": round(mean * 1e4, 2), "gross_bps": round(float(a["gross"].mean()) * 1e4, 2),
           "net_bps_2x_costs": round(float((a["gross"] - SPEC["cost_stress"] * a["cost"]).groupby(dd).mean().mean()) * 1e4, 2),
           "hit_rate": round(float((a["net"] > 0).mean()), 3), "t_day": round(t, 2), "vs_baseline_bps": round(vb * 1e4, 2),
           "halves_net_bps": {"2016_04_2020_12": round(h1 * 1e4, 2), "2021_01_2025_06": round(h2 * 1e4, 2)},
           "halves_t": {"2016_04_2020_12": round(t1, 2), "2021_01_2025_06": round(t2, 2)},
           "by_direction_net_bps": {("up" if k > 0 else "down"): round(float(v) * 1e4, 2) for k, v in a.groupby("dir")["net"].mean().items()}}
    halves = h1 > 0 and h2 > 0
    out["verdict"] = ("predicts" if mean > 0 and t >= bar and vb > 0 and halves else
                      "hint, not proven" if mean > 0 and t >= SPEC["verdict"]["t_hint"] and halves else "no edge after costs")
    return out


def score(ev: pd.DataFrame, days: pd.DatetimeIndex) -> dict:
    bar = ledger_bar()
    keep = days[ev["day"].values] >= pd.Timestamp(SPEC["score_from"])
    ev = ev[keep]
    return {f"{f}_{hz}": stats(ev[(ev["flag"] == f) & (ev["hz"] == hz)], days, bar) for f in SPEC["flags"] for hz in SPEC["horizons"]}


def add_costs(ev: pd.DataFrame) -> pd.DataFrame:
    b = SPEC["bps_side"]
    side = np.where(ev["flag"].isin(["breakout", "volume"]), b["stock"] + b["SPY"],
                    np.where(ev["flag"] == "sector", b["sector"] + b["SPY"], b["SPY"]))
    ev = ev.copy()
    ev["cost"] = 2 * side / 1e4
    ev["net"] = ev["gross"] - ev["cost"]
    return ev


COLS = ["ticker", "flag", "day", "bar", "dir", "hz", "gross", "base"]


def market_rows(spy: dict, sec: dict, above: np.ndarray) -> list[tuple]:
    rows = []
    spy_c, spy_o = M.ffill(spy["c"]), M.day_open(spy)
    for s_, m in sec.items():
        rel = M.sector_rel(m["c"], M.day_open(m), spy_c, spy_o)
        sd = M.trailing(rel, M.SPEC["sector_days"], lambda x, axis: np.nanstd(x, axis=axis, ddof=1))
        rows += [(s_, "sector", *r) for r in signed_outcomes(M.sector_events(rel, sd), m["c"], spy_c)]
    with np.errstate(invalid="ignore"):
        b = np.where(above >= 0, above, np.nan)
        cnt = np.sum(~np.isnan(b), axis=0)
        br = np.where(cnt >= 50, np.nansum(b, axis=0) / np.maximum(cnt, 1), np.nan)
    rows += [("SPY", "breadth", *r) for r in signed_outcomes(M.breadth_events(br), spy["c"], None)]
    return rows


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/market_scan_batch199.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 199 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch199", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    res_file = data / "research" / "books" / "batch199.json"
    if res_file.exists():
        sys.exit("batch 199 already ran; a rerun would be a new trial")
    st = store()
    clean = st / "clean_tickers.txt"
    if not clean.exists() or not (st / "bars" / "SPY.parquet").exists():
        sys.exit(f"{clean} or SPY.parquet not found: set ABG_MINUTE_ROOT (. ~/minute-data/research.env); no trial counted")
    prov = RG.provenance(Path(__file__), [clean, st / "bars" / "SPY.parquet"], base=st)
    spy_df = load(st / "bars" / "SPY.parquet")
    cand = pd.DatetimeIndex(sorted(set(spy_df.index.normalize())))
    spy = five_min(spy_df, cand)
    full = ~np.isnan(spy["c"][:, M.NB - 1]) & ~np.isnan(spy["c"][:, 0])
    days = cand[full]
    spy = {x: v[full] for x, v in spy.items()}
    spy_c = M.ffill(spy["c"])
    sec = {}
    for x in SPEC["sectors"]:
        p = st / "bars" / f"{x}.parquet"
        if p.exists():
            sec[x] = five_min(load(p), days)
    tick = [t for t in clean.read_text().split() if t and t not in SPEC["etf_excluded"] and (st / "bars" / f"{t}.parquet").exists()]
    rows, errs, above = [], [], []
    with Pool(3) as pool:
        for r in pool.imap_unordered(work, [(t, str(st / "bars" / f"{t}.parquet"), days, spy_c) for t in tick], chunksize=4):
            if "error" in r:
                errs.append(r)
                continue
            rows += r["rows"]
            above.append(r["above"])
    print(json.dumps({"names": len(tick), "loaded": len(above), "errors": len(errs), "sessions": len(days),
                      "sectors": sorted(sec), "first": str(days[0].date()), "last": str(days[-1].date())}))
    if len(above) < 200:
        sys.exit(f"only {len(above)} names loaded: not run, no trial counted ({errs[:3]})")
    rows += market_rows(spy, sec, np.stack(above))
    ev = add_costs(pd.DataFrame(rows, columns=COLS))
    verdicts = score(ev, days)
    bar = ledger_bar()
    res = {"batch": SPEC["batch"], "desk": "day", "kind": SPEC["kind"], "fingerprint": fingerprint(),
           "trials_after": SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"], "ledger_t_bar": round(bar, 3),
           "names": len(above), "sessions": len(days), "last_bar": str(days[-1].date()), "load_errors": errs[:20],
           "results": verdicts, "verdicts": {k: v["verdict"] for k, v in verdicts.items()}, "provenance": prov}
    out_dir = data / "research" / "market_scan"
    out_dir.mkdir(parents=True, exist_ok=True)
    ev.assign(date=days[ev["day"].values].strftime("%Y-%m-%d")).drop(columns=["day"]).to_csv(out_dir / "batch199_events.csv.gz", index=False)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch199", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 199: market scanner flags (display tool) vs next hour / rest of day")
    for k, v in verdicts.items():
        print("FLAG " + json.dumps({"name": k, **v}))
    print(json.dumps({"ledger_row": row}))


# --------------------------------------------------------------------------- selftest
def _fake_minutes(seed: int, ndays: int, jump_day: int | None = None) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2024-01-02", periods=ndays)
    idx, px, vol = [], [], []
    p = 100.0
    for i, d in enumerate(days):
        for mnt in range(390):
            p *= 1 + rng.normal(0, 0.0004)
            v = 1000.0
            if jump_day is not None and i == jump_day and 60 <= mnt < 75:
                p *= 1.002
                v = 20000.0
            idx.append(d + pd.Timedelta(minutes=570 + mnt))
            px.append(p)
            vol.append(v)
    px = np.array(px)
    return pd.DataFrame({"open": px, "high": px * 1.0001, "low": px * 0.9999, "close": px, "volume": vol}, index=pd.DatetimeIndex(idx))


def selftest() -> None:
    """Parity: the batch's events for a stock on a given day equal what the live scan() reports for that day, given the
    same prior-day context; a planted move-with-volume makes both a breakout and a volume flag; cost and verdict logic."""
    nd, jd = 30, 25
    df = _fake_minutes(1, nd, jump_day=jd)
    days = pd.DatetimeIndex(sorted(set(df.index.normalize())))
    m = five_min(df, days)
    spy = five_min(_fake_minutes(2, nd), days)
    cx = context(m)
    rv = M.rel_volume(m["v"], cx["med_cum"])
    bo = M.breakout_events(m["c"], cx["prev_h"], cx["prev_l"], rv)
    vo = M.volume_events(m["c"], M.day_open(m), rv)
    assert vo[jd].any(), "planted volume move not flagged"
    k = 20
    today = {"AAA": {x: m[x][jd:jd + 1] for x in ("o", "h", "l", "c", "v")}, "SPY": {x: spy[x][jd:jd + 1] for x in ("o", "h", "l", "c", "v")}}
    ctx = {"stocks": {"AAA": {"prev_h": float(cx["prev_h"][jd]), "prev_l": float(cx["prev_l"][jd]), "med_cum": cx["med_cum"][jd].tolist()}}, "sectors": {}}
    live = {(f["kind"], f["bar"], f["dir"]) for f in M.scan(today, ctx, k)["flags"] if f["sym"] == "AAA"}
    batch = {("breakout", int(j), int(bo[jd, j])) for j in np.flatnonzero(bo[jd, :k + 1])} | \
            {("volume", int(j), int(vo[jd, j])) for j in np.flatnonzero(vo[jd, :k + 1])}
    assert live == batch and batch, (live, batch)
    rows = signed_outcomes(vo, m["c"], M.ffill(spy["c"]))
    assert rows and all(r[3] in SPEC["horizons"] for r in rows)
    ev = add_costs(pd.DataFrame([("AAA", "volume", *r) for r in rows], columns=COLS))
    assert np.allclose(ev["gross"] - ev["net"], 2 * (3.2 + 0.4) / 1e4)
    fake = pd.DataFrame({"day": np.arange(200) % nd, "dir": 1, "gross": 0.002, "base": 0.0, "cost": 0.0007, "net": 0.0013})
    fake["net"] += np.random.default_rng(3).normal(0, 0.0005, 200)
    assert stats(fake, pd.DatetimeIndex(pd.bdate_range("2019-01-01", periods=nd).tolist()[:15] + pd.bdate_range("2022-01-03", periods=nd - 15).tolist()), 4.0)["verdict"] == "predicts"
    print(json.dumps({"live_flags": sorted(live), "events": len(rows), "fingerprint": fingerprint()}))
    print("selftest ok")


if __name__ == "__main__":
    main()
