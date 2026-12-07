"""Batch 51 (docs/29, "Batch 51: the noise-band day rule on single S&P stocks"), server runner, protocol v3.3.
Registered first. Toluwani's yes (Dec 7) to "Batch C" of the intraday plan: does the noise-band breakout that works on
SPY/QQQ (batches 27/29, noise_lev_long) also work stock by stock? Family variant: the rule was chosen after its index
results, so results carry that label.

Data: 1-minute regular-hours bars from the minute archive (<minute store>/bars/<T>.parquet), names on
<minute store>/clean_tickers.txt (<=10% days missing, no unexplained price jump; S&P members past and present, so some
survivorship tilt: names with bad or missing histories are left out), 2007-01-02 to 2025-06-30 (2025-07-01 on sealed).

Rule (per stock, as on SPY in batch 27): the band at each half-hour check is the day's open (or yesterday's close, the
side further away) times 1 +/- the stock's average absolute move from the open at that time of day over the past 14
days. Checks at 10:00, 10:30, ..., 15:30 (close of the minute before). Above the upper band: buy at the next minute's
open. Held while the check price stays above both the band and the day's VWAP; otherwise sold at the next minute's
open; anything open is sold at the 15:59 close. Re-entry allowed at a later check. Short side the mirror.
Eligible on a day: >= 380 minute bars that day, open >= $5, average daily dollar volume over the past 20 days >= $20M.

Portfolio: 20 slots of 10% each (gross <= 2x, intraday only, T-bills otherwise). Entries at the same check are taken
strongest breakout first (check price / band - 1); a slot frees when its position is sold.
  noise_stk_long          long breakouts only
  noise_stk_long_hedged   long breakouts, each with an equal SPY short over the same minutes
  noise_stk_both          long and short breakouts sharing the 20 slots
Costs per side, from measured quotes: half the ticker's median regular-hours spread in quotes_qa.csv (sampled days
2016 on, open and close windows) with a 1 bp floor, or 3 bps with no quotes; times 3 before 2010 and 1.5 for 2010-2015
(spreads were wider: an assumption, labelled); plus 0.5 bps fees and impact. SPY hedge 0.5 bps a side. Stress 2x/3x.

Report only: random-stock control (each long trade moved to a random eligible stock, same day and minutes; 100 runs,
seed 51); per-trade statistics; years; regimes; cost sources used.

  cd ~/abg-next && .venv/bin/python scripts/stock_noise_batch51.py fetch | fingerprint | run
  python scripts/stock_noise_batch51.py selftest
Writes research/books/batch51.json ("desk": "day") and batch51_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
from multiprocessing import Pool
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch51", "protocol": "v3.3", "desk": "day", "asset": "stocks", "label": "family variant (rule chosen after its SPY/QQQ results)",
    "source": "minute archive bars/<T>.parquet session 1; universe clean_tickers.txt", "etf_excluded": ["SPY", "QQQ", "IWM", "UPRO", "SPXU", "TQQQ", "SQQQ"],
    "since": "2007-01-02", "holdout_from": "2025-07-01", "score_from": "2007-03-01",
    "look": 14, "checks_min": list(range(30, 361, 30)), "close_min": 389, "min_bars": 380, "min_price": 5.0, "min_adv_usd": 2.0e7, "adv_days": 20,
    "slots": 20, "weight": 0.10,
    "books": {"noise_stk_long": {"sides": [1], "hedge": False}, "noise_stk_long_hedged": {"sides": [1], "hedge": True},
              "noise_stk_both": {"sides": [1, -1], "hedge": False}},
    "cost": {"floor_bps": 1.0, "no_quotes_bps": 3.0, "era_mult": {"2007": 3.0, "2010": 1.5, "2016": 1.0}, "fees_bps": 0.5, "spy_bps": 0.5},
    "control": {"runs": 100, "seed": 51},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 320, "this_batch": 3, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
CHK = np.array(SPEC["checks_min"]) - 1                      # minute index whose close is the check price
NCHK = len(CHK)


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 51 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def store() -> Path:
    return Path(os.environ.get("ABG_MINUTE_ROOT", "~/minute-data/store")).expanduser()


# ---------------------------------------------------------------- per ticker

def load_minutes(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path, columns=["ts", "open", "high", "low", "close", "volume", "session"])
    df = df[df["session"] == 1]
    ts = pd.to_datetime(df["ts"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    df = df.drop(columns=["ts", "session"]).set_index(pd.DatetimeIndex(ts, name="ts")).sort_index()
    return df[(df.index >= pd.Timestamp(SPEC["since"]) - pd.Timedelta(days=45)) & (df.index < pd.Timestamp(SPEC["holdout_from"]))]


def day_mats(df: pd.DataFrame) -> dict | None:
    """Day x 390 minute matrices (09:30 = 0), forward-filled within the day."""
    if df.empty:
        return None
    day = df.index.normalize()
    mi = (df.index.hour * 60 + df.index.minute - 570).values
    ok = (mi >= 0) & (mi < 390)
    df, day, mi = df[ok], day[ok], mi[ok]
    days = pd.DatetimeIndex(sorted(set(day)))
    r = days.get_indexer(day)
    shape = (len(days), 390)
    out = {"days": days, "nbars": np.bincount(r, minlength=len(days))}
    for col in ("open", "high", "low", "close", "volume"):
        m = np.full(shape, np.nan)
        m[r, mi] = df[col].values
        out[col] = m
    c = pd.DataFrame(out["close"]).ffill(axis=1).values
    o = np.where(np.isnan(out["open"]), c, out["open"])
    v = np.nan_to_num(out["volume"])
    tp = np.nan_to_num((out["high"] + out["low"] + out["close"]) / 3)
    cv = np.cumsum(v, axis=1)
    out["vwap"] = np.where(cv > 0, np.cumsum(tp * v, axis=1) / np.where(cv > 0, cv, 1), c)
    out["close"], out["open"], out["dollar"] = c, o, np.nansum(out["close"] * v, axis=1)
    return out


def prepare(m: dict) -> dict:
    """Check prices, bands, fills and eligibility per day; no portfolio logic."""
    c, o, vw, days = m["close"], m["open"], m["vwap"], m["days"]
    n = len(days)
    o0 = o[:, 0]
    pc = np.r_[np.nan, c[:-1, -1]]
    gap = np.r_[99, np.diff(days.values).astype("timedelta64[D]").astype(int)]
    pc = np.where(gap <= 5, pc, np.nan)
    chk = c[:, CHK]
    move = np.abs(chk / o0[:, None] - 1)
    sig = pd.DataFrame(move).rolling(SPEC["look"], min_periods=SPEC["look"]).mean().shift(1).values
    hi = np.fmax(o0, pc)
    lo = np.fmin(o0, pc)
    ub, lb = hi[:, None] * (1 + sig), lo[:, None] * (1 - sig)
    fills = np.c_[o[:, CHK + 1], c[:, SPEC["close_min"]]]          # 12 check fills + the close
    adv = pd.Series(m["dollar"]).rolling(SPEC["adv_days"], min_periods=SPEC["adv_days"]).mean().shift(1).values
    elig = (m["nbars"] >= SPEC["min_bars"]) & (o0 >= SPEC["min_price"]) & (adv >= SPEC["min_adv_usd"]) & np.isfinite(pc) \
        & np.isfinite(sig).all(axis=1) & (days >= pd.Timestamp(SPEC["since"]))
    return {"days": days, "chk": chk, "ub": ub, "lb": lb, "vwap": vw[:, CHK], "fills": fills, "elig": elig}


def trades_for(p: dict, side: int) -> list[tuple]:
    """(day, k_in, k_out, side, gross return, strength); k_out = NCHK means the close."""
    out = []
    chk, ub, lb, vw, f = p["chk"], p["ub"], p["lb"], p["vwap"], p["fills"]
    cand = p["elig"] & ((chk > ub).any(axis=1) if side > 0 else (chk < lb).any(axis=1))
    for i in np.flatnonzero(cand):
        pos, kin, st = 0, 0, 0.0
        for k in range(NCHK):
            px = chk[i, k]
            if pos:
                stay = px > max(ub[i, k], vw[i, k]) if side > 0 else px < min(lb[i, k], vw[i, k])
                if not stay:
                    out.append((p["days"][i], kin, k, side, side * (f[i, k] / f[i, kin] - 1), st))
                    pos = 0
                    continue                                        # re-entry from the next check on
            if not pos and ((px > ub[i, k]) if side > 0 else (px < lb[i, k])):
                pos, kin, st = 1, k, (px / ub[i, k] - 1) if side > 0 else (lb[i, k] / px - 1)
        if pos:
            out.append((p["days"][i], kin, NCHK, side, side * (f[i, NCHK] / f[i, kin] - 1), st))
    return out


def work(args) -> dict | None:
    t, path = args
    try:
        m = day_mats(load_minutes(Path(path)))
    except Exception as e:                                          # noqa: BLE001
        return {"ticker": t, "error": type(e).__name__}
    if m is None:
        return None
    p = prepare(m)
    tr = trades_for(p, 1) + trades_for(p, -1)
    keep = p["elig"]
    return {"ticker": t, "trades": tr, "days": p["days"][keep], "fills": p["fills"][keep].astype(np.float32)}


# ---------------------------------------------------------------- portfolio

def cost_bps(year: int, med: float | None) -> float:
    c = SPEC["cost"]
    base = max(c["floor_bps"], med / 2) if med is not None and np.isfinite(med) else c["no_quotes_bps"]
    era = c["era_mult"]["2016"] if year >= 2016 else c["era_mult"]["2010"] if year >= 2010 else c["era_mult"]["2007"]
    return base * era + c["fees_bps"]


def assemble(trades: pd.DataFrame, book: dict, spy_f: dict, idx: pd.DatetimeIndex, medians: dict, mult: float = 1.0):
    """Daily gross and cost (fraction of equity) plus the admitted trades."""
    t = trades[trades["side"].isin(book["sides"])].sort_values(["day", "k_in", "strength"], ascending=[True, True, False])
    keep = []
    for _, g in t.groupby("day", sort=False):
        open_out = []
        for row in g.itertuples(index=False):
            open_out = [x for x in open_out if x > row.k_in]
            if len(open_out) < SPEC["slots"]:
                keep.append(row)
                open_out.append(row.k_out)
    a = pd.DataFrame(keep, columns=t.columns) if keep else t.iloc[0:0].copy()
    w = SPEC["weight"]
    a["cost"] = [2 * cost_bps(d.year, medians.get(tk)) / 1e4 for d, tk in zip(a["day"], a["ticker"])]
    a["net_gross"] = a["ret"]
    if book["hedge"] and len(a):
        h = []
        for d, ki, ko in zip(a["day"], a["k_in"], a["k_out"]):
            sf = spy_f.get(d)
            h.append(sf[ko] / sf[ki] - 1 if sf is not None else np.nan)
        a["hedge"] = h
        a = a[a["hedge"].notna()]
        a["net_gross"] = a["ret"] - a["hedge"]
        a["cost"] = a["cost"] + 2 * SPEC["cost"]["spy_bps"] / 1e4
    g = (a.groupby("day")["net_gross"].sum() * w).reindex(idx).fillna(0.0)
    c = (a.groupby("day")["cost"].sum() * w * mult).reindex(idx).fillna(0.0)
    return g, c, a


def stats(a: pd.DataFrame) -> dict:
    if not len(a):
        return {"trades": 0}
    net = a["net_gross"] - a["cost"]
    w, l_ = net[net > 0], net[net <= 0]
    hold = (np.where(a["k_out"] == NCHK, 360 + 30, (a["k_out"] + 1) * 30) - (a["k_in"] + 1) * 30)
    return {"trades": int(len(a)), "trades_a_year": round(len(a) / max(a["day"].nunique() / 252, 1e-9), 1), "names": int(a["ticker"].nunique()),
            "avg_slots_used": round(float(a.groupby("day").size().mean()), 2), "win_rate": round(float((net > 0).mean()), 3),
            "avg_win_bps": round(float(w.mean() * 1e4), 1) if len(w) else None, "avg_loss_bps": round(float(l_.mean() * 1e4), 1) if len(l_) else None,
            "pf_per_trade": round(float(w.sum() / -l_.sum()), 3) if len(l_) and l_.sum() < 0 else None,
            "avg_cost_bps_round_trip": round(float(a["cost"].mean() * 1e4), 2), "avg_hold_min": round(float(np.mean(hold)), 1),
            "held_to_close_share": round(float((a["k_out"] == NCHK).mean()), 3), "long_share": round(float((a["side"] > 0).mean()), 3),
            "by_year_net_bps_per_trade": {int(y): round(float(((x["net_gross"] - x["cost"]).mean()) * 1e4), 2) for y, x in a.groupby(a["day"].dt.year)}}


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def control(adm: pd.DataFrame, fills: dict, idx, runs: int, seed: int) -> list[float]:
    """Each admitted long trade moved to a random eligible stock that day, same minutes; gross Sharpe (costs as booked)."""
    rng = np.random.default_rng(seed)
    by_day = {}
    for tk, (days, f) in fills.items():
        for d, row in zip(days, f):
            by_day.setdefault(d, []).append(row)
    by_day = {d: np.vstack(v) for d, v in by_day.items()}
    a = adm[adm["side"] > 0]
    out = []
    for _ in range(runs):
        r = []
        for d, ki, ko in zip(a["day"], a["k_in"], a["k_out"]):
            m = by_day.get(d)
            row = m[rng.integers(len(m))]
            r.append(row[ko] / row[ki] - 1 if row[ki] > 0 else 0.0)
        g = (pd.Series(r, index=a.index).groupby(a["day"]).sum() * SPEC["weight"]).reindex(idx).fillna(0.0)
        c = (a.groupby("day")["cost"].sum() * SPEC["weight"]).reindex(idx).fillna(0.0)
        out.append(_sharpe(g - c) or 0.0)
    return out


# ---------------------------------------------------------------- fetch / run

def universe() -> list[str]:
    f = store() / "clean_tickers.txt"
    if not f.exists():
        sys.exit(f"{f} missing: nothing run")
    return [t for t in f.read_text().split() if t and t not in SPEC["etf_excluded"]]


def load_all(tickers: list[str], procs: int = 3) -> tuple[pd.DataFrame, dict, list]:
    jobs = [(t, str(store() / "bars" / f"{t}.parquet")) for t in tickers if (store() / "bars" / f"{t}.parquet").exists()]
    rows, fills, errs = [], {}, []
    with Pool(procs) as pool:
        for r in pool.imap_unordered(work, jobs, chunksize=4):
            if r is None:
                continue
            if "error" in r:
                errs.append(r)
                continue
            rows += [(r["ticker"], *x) for x in r["trades"]]
            fills[r["ticker"]] = (r["days"], r["fills"])
    t = pd.DataFrame(rows, columns=["ticker", "day", "k_in", "k_out", "side", "ret", "strength"])
    return t, fills, errs


def spy_fills(path: Path) -> dict:
    m = day_mats(load_minutes(path))
    p = prepare(m)
    ok = m["nbars"] >= SPEC["min_bars"]
    return {d: f for d, f, k in zip(p["days"], p["fills"], ok) if k}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/stock_noise_batch51.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    import pyarrow  # noqa: F401  (fails here, before anything is recorded, if the venv cannot read parquet)
    tick = universe()
    qa = store() / "quotes_qa.csv"
    if argv[0] == "fetch":                                       # no network: checks the archive and the cost file
        have = [t for t in tick if (store() / "bars" / f"{t}.parquet").exists()]
        med = pd.read_csv(qa) if qa.exists() else pd.DataFrame()
        nq = int(med[med["ticker"].isin(have)]["rth_spread_bps_median"].notna().sum()) if len(med) else 0
        print(json.dumps({"clean_names": len(tick), "with_bars": len(have), "spy_bars": (store() / "bars" / "SPY.parquet").exists(),
                          "quotes_qa": qa.exists(), "names_with_measured_spread": nq,
                          "median_half_spread_bps": round(float(med[med["ticker"].isin(have)]["rth_spread_bps_median"].median() / 2), 3) if nq else None}))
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
        sys.exit(f"not registered: write 'Batch 51 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch51", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch51.json"
    if res_file.exists():
        sys.exit("batch 51 already ran; a rerun would be a new trial")
    med = pd.read_csv(qa) if qa.exists() else pd.DataFrame(columns=["ticker", "rth_spread_bps_median"])
    medians = dict(zip(med["ticker"].astype(str), med["rth_spread_bps_median"].astype(float)))
    prov = RG.provenance(Path(__file__), [store() / "clean_tickers.txt", store() / "bars" / "SPY.parquet", data / "research" / "dtb3.csv"]
                         + ([qa] if qa.exists() else []), base=store().parent)
    trades, fills, errs = load_all(tick)
    if len(fills) < 300:
        sys.exit(f"only {len(fills)} names loaded ({len(errs)} errors): not run, nothing recorded")
    sf = spy_fills(store() / "bars" / "SPY.parquet")
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "desk": "day", "asset": "stocks", "label": SPEC["label"], "fingerprint": fingerprint(), "trials_after": n_tr,
           "ledger_t_bar": bar, "last_bar": str(idx[-1].date()), "names_loaded": len(fills), "load_errors": len(errs),
           "cost_sources": {"names_with_measured_spread": int(sum(1 for t in fills if t in medians and np.isfinite(medians[t]))), "names": len(fills)},
           "results": {}, "trade_stats": {}, "regimes": {}, "provenance": prov}
    adm_long = None
    for name, bk in SPEC["books"].items():
        g, c, a = assemble(trades, bk, sf, idx, medians)
        if name == "noise_stk_long":
            adm_long = a
        book = rf + g - c
        r = book[book.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        al, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": al.get("alpha_pa"), "beta": al.get("beta"), "alpha_t": al.get("alpha_t"),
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
        sc["label"] = SPEC["label"]
        res["results"][name], res["trade_stats"][name] = sc, stats(a)
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        book.dropna().rename("ret").to_csv(folder / f"batch51_{name}.csv", header=True)
    g, c, _ = assemble(trades, SPEC["books"]["noise_stk_long"], sf, idx, medians)
    real = _sharpe(g - c) or 0.0
    sh = control(adm_long, fills, idx, SPEC["control"]["runs"], SPEC["control"]["seed"])
    res["control_random_stock"] = {"runs": len(sh), "median_sharpe": float(np.median(sh)), "p95_sharpe": float(np.percentile(sh, 95)),
                                   "long_book_sharpe_excess_of_rf": real, "long_book_beats_share": round(float(np.mean([real > x for x in sh])), 3)}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch51", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 51: noise-band day rule on single stocks")
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "near_stretch", "cost_text")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "names_loaded", "load_errors", "cost_sources")}))
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
    print("CONTROL " + json.dumps(res["control_random_stock"]))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake(seed: int, ndays: int, trend: bool) -> pd.DataFrame:
    """Random-walk regular-hours minutes; with trend=True a move past +/-0.6% from the open keeps drifting (planted)."""
    rng = np.random.default_rng(seed)
    days = pd.bdate_range("2007-01-02", periods=ndays)
    px, rows = 50.0 * (1 + rng.random()), []
    for d in days:
        o = px * (1 + rng.normal(0, 0.003))
        p = o
        ts = d + pd.Timedelta(hours=9, minutes=30) + pd.to_timedelta(np.arange(390), unit="min")
        steps = rng.normal(0, 0.0007, 390)
        cl = np.empty(390)
        for i in range(390):
            drift = 0.0
            if trend:
                mv = p / o - 1
                drift = 0.00035 * np.sign(mv) if abs(mv) > 0.006 else 0.0
            p *= 1 + steps[i] + drift
            cl[i] = p
        op = np.r_[o, cl[:-1]]
        rows.append(pd.DataFrame({"ts": ts, "open": op, "high": np.maximum(op, cl) * 1.0002, "low": np.minimum(op, cl) * 0.9998,
                                  "close": cl, "volume": rng.integers(2e5, 6e5, 390)}))
        px = cl[-1]
    return pd.concat(rows).set_index("ts")


def selftest() -> None:
    out = {}
    N = 500
    idx = pd.bdate_range("2007-01-02", periods=N)
    for trend in (False, True):
        rows, fills = [], {}
        for j in range(25):
            p = prepare(day_mats(_fake(100 * trend + j, N, trend)))
            rows += [(f"T{j}", *x) for x in trades_for(p, 1) + trades_for(p, -1)]
            fills[f"T{j}"] = (p["days"][p["elig"]], p["fills"][p["elig"]])
        t = pd.DataFrame(rows, columns=["ticker", "day", "k_in", "k_out", "side", "ret", "strength"])
        sp = prepare(day_mats(_fake(999, N, False)))
        sf = {d: f for d, f in zip(sp["days"], sp["fills"])}
        res = {}
        for name, bk in SPEC["books"].items():
            g, c, a = assemble(t, bk, sf, pd.DatetimeIndex(idx), {})
            res[name] = {"gross_sharpe": _sharpe(g), "net_sharpe": _sharpe(g - c), "trades": int(len(a)), "max_slots": int(a.groupby(["day", "k_in"]).size().max()) if len(a) else 0}
        res["control_median"] = float(np.median(control(assemble(t, SPEC["books"]["noise_stk_long"], sf, pd.DatetimeIndex(idx), {})[2], fills, pd.DatetimeIndex(idx), 10, 1)))
        out[f"trend_{trend}"] = res
    print(json.dumps(out, indent=1))
    a, b = out["trend_False"], out["trend_True"]
    assert a["noise_stk_long"]["trades"] > 100 and b["noise_stk_long"]["trades"] > 100, "too few trades"
    assert abs(a["noise_stk_long"]["gross_sharpe"] or 0) < 1.5, "random walk shows an edge"
    assert (b["noise_stk_long"]["gross_sharpe"] or 0) > (a["noise_stk_long"]["gross_sharpe"] or 0) + 1.0, "planted breakout drift not found"
    assert (b["noise_stk_long"]["net_sharpe"] or 0) > b["control_median"] + 1.0, "control does not separate"
    assert all(r["max_slots"] <= SPEC["slots"] for r in list(a.values())[:3] + list(b.values())[:3]), "slot cap broken"
    print("selftest ok")


if __name__ == "__main__":
    main()
