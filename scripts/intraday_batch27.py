"""Batch 27 (docs/29, "Batch 27: intraday index-ETF day books"), server, protocol v3.2. Registered first.

Day-desk rules taken as published, fixed before any return is read, every book counted. Bars: Alpaca SIP 5-minute
bars (abg/research_bot/intraday.py, minute.sqlite3), SPY, QQQ and IWM, full sessions only (78 bars; half days are
skipped), data before 2025-07-01, scored from 2016-07-01. A bar's timestamp is its start, so "the price at 15:30"
is the close of the 15:25 bar, and a signal read at a bar's close fills at the next bar's open (latency rule,
docs/28). The day's exit is the close of the 15:55 bar (last trade before 16:00, not the closing auction print).

  lasthalf_rod      Baltussen, Da, Lammers & Martens (JFE 2021): the return from the prior close to 15:30 predicts
                    the last half hour (short-gamma and leveraged-ETF hedging trade with the move). At 15:30 take its
                    sign in each ETF, hold 15:30 to the close, 1x notional per ETF.
  lasthalf_fh       Gao, Han, Li & Zhou (JFE 2018): the same trade signed by the prior close to 10:00 return.
  lasthalf_rod_big  lasthalf_rod only on days with |prior close to 15:30| >= 1% (hedging need grows with the move).
  noise_long        Zarattini, Aziz & Barbon (2024) "Beat the Market", final rules: noise band = 14-day average of
                    |close at time of day / day's open - 1|, around max/min(open, prior close); checks at :00 and :30
                    from 10:00 to 15:30; long above the upper band; stop at max(upper band, VWAP); out at the close;
                    size min(4, 2% / 14-day daily vol). Long side only.
  noise_both        the same, both sides (short below the lower band, stop at min(lower band, VWAP), reversals).
  gap_fade          opening gap |open / prior close - 1| >= 0.5%: fade it from the 09:35 open, exit at the prior
                    close (gap filled) or at the close, 1x notional.
  blend_v27         blend_v24's parts (SPY, tlt_month_end, rebal_flow_ls, late_filer20_short, dilution20_short) +
                    lasthalf_rod + noise_long, the house monthly inverse-vol blend; the two day books are picked now
                    (best published after-cost evidence), before any of them is seen.

Costs per side, 1x: SPY 1.5 bps, QQQ 1.5 bps, IWM 2.0 bps (half spread + slippage + fees); every entry, exit and
reversal pays one side. Stressed at 2x and 3x (scripts/cost_stress.py). Report only (not trials): a random-direction
twin for the sign-based books (same days, same costs, 200 runs), years, the every-regime test, and the return a
year if the book ran at SPY's volatility (an illustration, not a tradeable book). Trials 7 (216 -> 223).

  cd ~/abg-next && .venv/bin/python scripts/intraday_batch27.py fetch          # top up SPY/QQQ/IWM 5-minute bars, coverage
  cd ~/abg-next && .venv/bin/python scripts/intraday_batch27.py fingerprint | run
  python scripts/intraday_batch27.py selftest                                 # synthetic bars, no data, no ledger
Writes research/books/batch27.json ("desk": "day") and batch27_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

DOC = ROOT / "docs" / "29-edge-search.md"
NBARS = 78                                   # 09:30 .. 15:55 starts
SLOT_10 = 5                                  # close of the 09:55 bar = price at 10:00
SLOT_1530 = 71                               # close of the 15:25 bar = price at 15:30
CHECKS = list(range(5, 72, 6))               # closes at 10:00, 10:30, ..., 15:30
SPEC = {
    "batch": "batch27", "protocol": "v3.2", "desk": "day", "symbols": ["SPY", "QQQ", "IWM"],
    "bars": "Alpaca SIP 5Min, adjustment all, full 78-bar sessions only", "since": "2016-01-04",
    "holdout_from": "2025-07-01", "score_from": "2016-07-01",
    "bps_side": {"SPY": 1.5, "QQQ": 1.5, "IWM": 2.0},
    "books": {
        "lasthalf_rod": {"rule": "sign(prior close -> 15:30), hold 15:30 open -> close", "min_abs": 0.0, "signal": "rod"},
        "lasthalf_fh": {"rule": "sign(prior close -> 10:00), hold 15:30 open -> close", "min_abs": 0.0, "signal": "fh"},
        "lasthalf_rod_big": {"rule": "as lasthalf_rod when |rod| >= 1%", "min_abs": 0.01, "signal": "rod"},
        "noise_long": {"lookback": 14, "vol_target_day": 0.02, "max_lev": 4.0, "sides": "long"},
        "noise_both": {"lookback": 14, "vol_target_day": 0.02, "max_lev": 4.0, "sides": "both"},
        "gap_fade": {"min_gap": 0.005, "entry": "09:35 open", "exit": "prior close touched, else close"},
    },
    "blends": {"blend_v27": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "dilution20_short",
                             "lasthalf_rod", "noise_long"]},
    "prior_files": {"tlt_month_end": "etf3_book_tlt_month_end.csv", "rebal_flow_ls": "flow5_book_rebal_flow_ls.csv",
                    "late_filer20_short": "batch22_late_filer20_short.csv", "dilution20_short": "batch24_dilution20_short.csv"},
    "random_twin_runs": 200, "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 216, "this_batch": 7, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 27 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- bars -> day matrices

def day_matrices(bars: pd.DataFrame) -> dict:
    """5-minute bars (index = bar start, NY time) -> days x 78 arrays for o/h/l/c/v; full sessions only, plus the
    prior session's last close (from any session, half days included)."""
    b = bars.sort_index()
    day = b.index.normalize()
    slot = ((b.index.hour * 60 + b.index.minute) - 570) // 5
    last_close = b["close"].groupby(day).last()
    keep = b.groupby(day)["close"].transform("size") == NBARS
    b, day, slot = b[keep.to_numpy()], day[keep.to_numpy()], slot[keep.to_numpy()]
    out = {}
    for f in ("open", "high", "low", "close", "volume"):
        out[f] = pd.DataFrame({"d": day, "s": slot, "x": b[f].to_numpy()}).pivot(index="d", columns="s", values="x").reindex(columns=range(NBARS))
    days = out["close"].index
    out["prev_close"] = last_close.shift(1).reindex(days)
    out["days"] = days
    return out


# ---------------------------------------------------------------- books (per symbol, daily gross return and sides traded)

def lasthalf(m: dict, signal: str, min_abs: float) -> tuple[pd.Series, pd.Series, pd.Series]:
    pc = m["prev_close"]
    ref = m["close"][SLOT_1530] if signal == "rod" else m["close"][SLOT_10]
    move = ref / pc - 1
    sig = np.sign(move).where(move.abs() >= max(min_abs, 1e-12), 0.0).fillna(0.0)
    leg = m["close"][NBARS - 1] / m["open"][SLOT_1530 + 1] - 1
    gross = (sig * leg).fillna(0.0)
    sides = (sig != 0).astype(float) * 2.0
    return gross, sides, sig


def gap_fade(m: dict, min_gap: float) -> tuple[pd.Series, pd.Series, pd.Series]:
    pc, O, H, L, C = m["prev_close"], m["open"], m["high"], m["low"], m["close"]
    g, sides, sg = [], [], []
    for d in m["days"]:
        p, o0 = pc.get(d), O.at[d, 0]
        gap = o0 / p - 1 if p and p > 0 else np.nan
        if not np.isfinite(gap) or abs(gap) < min_gap:
            g.append(0.0); sides.append(0.0); sg.append(0.0)
            continue
        side = -np.sign(gap)
        entry = O.at[d, 1]
        if side * (p - entry) <= 0:                      # already filled before we could enter
            g.append(0.0); sides.append(0.0); sg.append(0.0)
            continue
        exit_px = C.at[d, NBARS - 1]
        for j in range(1, NBARS):
            if (side > 0 and H.at[d, j] >= p) or (side < 0 and L.at[d, j] <= p):
                exit_px = p
                break
        g.append(side * (exit_px / entry - 1)); sides.append(2.0); sg.append(side)
    idx = m["days"]
    return pd.Series(g, idx), pd.Series(sides, idx), pd.Series(sg, idx)


def noise(m: dict, look: int, vol_target: float, max_lev: float, both: bool) -> tuple[pd.Series, pd.Series, pd.Series]:
    O, H, L, C, V, pc = m["open"], m["high"], m["low"], m["close"], m["volume"], m["prev_close"]
    o0 = O[0]
    move = C.div(o0, axis=0).sub(1).abs()
    sigma = move.rolling(look, min_periods=look).mean().shift(1)            # past days only
    dret = C[NBARS - 1] / pc - 1
    vol = dret.rolling(look, min_periods=look).std().shift(1)
    lev = (vol_target / vol).clip(upper=max_lev)
    tp = (H + L + C) / 3
    vwap = (tp * V).cumsum(axis=1) / V.cumsum(axis=1).replace(0, np.nan)
    hi_ref = pd.concat([o0, pc], axis=1).max(axis=1)
    lo_ref = pd.concat([o0, pc], axis=1).min(axis=1)
    g, sides, expo = [], [], []
    for d in m["days"]:
        lv = lev.get(d)
        if not (lv and np.isfinite(lv)) or not np.isfinite(pc.get(d, np.nan)) or sigma.loc[d].isna().any():
            g.append(0.0); sides.append(0.0); expo.append(0.0)
            continue
        pos, entry, pnl, n = 0, 0.0, 0.0, 0
        for k in CHECKS:
            p = C.at[d, k]
            ub, lb = hi_ref[d] * (1 + sigma.at[d, k]), lo_ref[d] * (1 - sigma.at[d, k])
            fill = O.at[d, k + 1]
            want = pos
            if pos > 0 and p < max(ub, vwap.at[d, k]):
                want = 0
            elif pos < 0 and p > min(lb, vwap.at[d, k]):
                want = 0
            if want == 0:
                if p > ub:
                    want = 1
                elif both and p < lb:
                    want = -1
            if want != pos:
                if pos != 0:
                    pnl += pos * (fill / entry - 1); n += 1
                if want != 0:
                    entry = fill; n += 1
                pos = want
        if pos != 0:
            pnl += pos * (C.at[d, NBARS - 1] / entry - 1); n += 1
        g.append(lv * pnl); sides.append(lv * n); expo.append(lv if n else 0.0)
    idx = m["days"]
    return pd.Series(g, idx), pd.Series(sides, idx), pd.Series(expo, idx)


def build_books(mats: dict[str, dict]) -> tuple[dict, dict, dict, dict]:
    """Per book: daily gross (before costs, before T-bills), daily cost drag, per-symbol signs (twin), trade counts."""
    gross, cost, signs, info = {}, {}, {}, {}
    for name, b in SPEC["books"].items():
        G, Cst, S, n = {}, {}, {}, 0
        for sym, m in mats.items():
            if name.startswith("lasthalf"):
                g, sd, sg = lasthalf(m, b["signal"], b["min_abs"])
            elif name == "gap_fade":
                g, sd, sg = gap_fade(m, b["min_gap"])
            else:
                g, sd, sg = noise(m, b["lookback"], b["vol_target_day"], b["max_lev"], b["sides"] == "both")
            G[sym], Cst[sym], S[sym] = g, sd * SPEC["bps_side"][sym] / 1e4, sg
            n += int((sd > 0).sum())
        k = len(mats)
        gross[name] = pd.DataFrame(G).fillna(0.0).sum(axis=1) / k
        cost[name] = pd.DataFrame(Cst).fillna(0.0).sum(axis=1) / k
        signs[name] = S
        info[name] = {"trades_symbol_days": n}
    return gross, cost, signs, info


def random_twin(mats: dict, name: str, signs: dict, rf: pd.Series, runs: int, seed: int = 27) -> dict:
    """Same trade days and costs, random direction. Reports where the real book's Sharpe falls among the twins."""
    b = SPEC["books"][name]
    rng = np.random.default_rng(seed)
    legs, costs = {}, {}
    for sym, m in mats.items():
        if name.startswith("lasthalf"):
            legs[sym] = (m["close"][NBARS - 1] / m["open"][SLOT_1530 + 1] - 1).fillna(0.0)
        else:                                             # gap fade: twin of the realised leg, direction randomised
            g, _, sg = gap_fade(m, b["min_gap"])
            legs[sym] = (g * sg).fillna(0.0)              # side * pnl = the unsigned leg
        costs[sym] = (signs[name][sym] != 0).astype(float) * 2 * SPEC["bps_side"][sym] / 1e4
    shp = []
    for _ in range(runs):
        tot = 0.0
        for sym in mats:
            act = (signs[name][sym] != 0).astype(float)
            r = pd.Series(rng.choice([-1.0, 1.0], len(act)), index=act.index) * act
            tot = tot + r * legs[sym] - costs[sym]
        x = tot / len(mats)
        shp.append(float(x.mean() / x.std() * math.sqrt(252)) if x.std() > 0 else 0.0)
    return {"runs": runs, "median_sharpe": float(np.median(shp)), "p95_sharpe": float(np.percentile(shp, 95))}


# ---------------------------------------------------------------- fetch / run

def fetch(s, data: Path) -> dict:
    from abg.research_bot.intraday import MinuteStore, backfill
    st = MinuteStore.for_data_dir(data)
    out = backfill(st, s.alpaca_key_id, s.alpaca_secret_key, tuple(SPEC["symbols"]), SPEC["since"])
    cov = coverage(st)
    st.close()
    return {"errors": {k: v for k, v in out["by_symbol"].items() if v.get("error")} or None, "coverage": cov}


def coverage(st) -> dict:
    rep = {}
    for sym in SPEC["symbols"]:
        df = st.frame(sym)
        if df.empty:
            rep[sym] = "not in data"
            continue
        n = df.groupby(df.index.normalize()).size()
        rep[sym] = {"first": str(df.index[0]), "last": str(df.index[-1]), "sessions": int(len(n)), "full_sessions": int((n == NBARS).sum()),
                    "full_by_year": {int(y): int(v) for y, v in (n == NBARS).groupby(n.index.year).sum().items()}}
    return rep


def score_all(books: dict, costs0: dict, rf: pd.Series, spy_ret: pd.Series, bar: float, n_tr: int) -> dict:
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    out = {}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in costs0:
            st = CS.stress(r, costs0[k].reindex(r.index).fillna(0.0), rf, spy_ret)
            sc["cost_stress"], sc["cost_text"] = st, CS.as_text(k, st)
        ex = r - rf.reindex(r.index).fillna(0.0)
        sx = spy_ret.reindex(r.index) - rf.reindex(r.index).fillna(0.0)
        if ex.std() > 0:
            sc["at_spy_vol_excess_pa"] = float(ex.mean() * 252 * sx.std() / ex.std())   # illustration only
            sc["spy_excess_pa"] = float(sx.mean() * 252)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["tier_v32"] = ("passes" if base and sig and rs >= 1.2 else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        out[k] = sc
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/intraday_batch27.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore
    from etf_books_batch import blend
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if argv[0] == "fetch":
        if not (s.alpaca_key_id and s.alpaca_secret_key):
            sys.exit("Alpaca keys missing in .env")
        print(json.dumps(fetch(s, data), default=str))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 27 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch27", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch27.json"
    if res_file.exists():
        sys.exit("batch 27 already ran; a rerun would be a new trial. Register a new batch instead")
    missing = [f for f in SPEC["prior_files"].values() if not (folder / f).exists()]
    if missing:
        sys.exit(f"missing prior books: {missing}")
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv"] + [folder / f for f in SPEC["prior_files"].values()], base=data)
    st = MinuteStore(mdb)
    cov = coverage(st)
    cut = pd.Timestamp(SPEC["holdout_from"])
    mats = {}
    for sym in SPEC["symbols"]:
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        if df.empty:
            sys.exit(f"{sym}: not in data; run fetch first")
        mats[sym] = day_matrices(df)
    st.close()
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    gross, cost, signs, info = build_books(mats)
    books, costs0 = {}, {}
    for k in gross:
        g, c = gross[k].reindex(idx).fillna(0.0), cost[k].reindex(idx).fillna(0.0)
        books[k], costs0[k] = rf + g - c, c
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in SPEC["prior_files"].items()}
    pool = pd.DataFrame({"SPY": spy_ret, **{k: v.reindex(idx) for k, v in prior.items()}, **books})
    for name, cols in SPEC["blends"].items():
        P = pool[cols]
        P = P[P.notna().all(axis=1).cumsum() > 0]
        from sec_events_batch22 import SPEC as B22S
        books[name] = blend(P, rf.reindex(P.index).fillna(0.0), B22S["blend"])["ret"]
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "coverage": cov, "info": info, "results": score_all(books, costs0, rf, spy_ret, bar, n_tr),
           "random_twin": {}, "regimes": {}}
    for k in ("lasthalf_rod", "lasthalf_fh", "lasthalf_rod_big", "gap_fade"):
        res["random_twin"][k] = random_twin(mats, k, signs, rf, SPEC["random_twin_runs"])
    from laptop_regimes import regime_score
    for k in ("lasthalf_rod", "noise_long", "blend_v27"):
        r = books[k][books[k].index >= pd.Timestamp(SPEC["score_from"])].dropna()
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch27_{k}.csv", header=True)
    row = RG.record(name="batch27", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 27: intraday index-ETF day books")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("COVERAGE " + json.dumps(cov))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "full_wf_sharpe",
            "full_max_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr", "at_spy_vol_excess_pa", "spy_excess_pa", "checks",
            "v32_significant", "tier_v32", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("TWIN " + json.dumps(res["random_twin"]))
    print("REGIMES " + json.dumps(res["regimes"], default=str))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake_bars(seed: int, days: int, plant: float) -> pd.DataFrame:
    """Random-walk 5-minute bars; with plant > 0 the last half hour follows the sign of the day so far."""
    rng = np.random.default_rng(seed)
    rows, px = [], 100.0
    for d in pd.bdate_range("2016-01-04", periods=days):
        px *= 1 + rng.normal(0, 0.004)
        day_open = px
        for i in range(NBARS):
            o = px
            drift = plant * np.sign(px / day_open - 1) if i > SLOT_1530 else 0.0
            px = o * (1 + rng.normal(drift, 0.0012))
            hi, lo = max(o, px) * (1 + abs(rng.normal(0, 3e-4))), min(o, px) * (1 - abs(rng.normal(0, 3e-4)))
            rows.append((d + pd.Timedelta(minutes=570 + 5 * i), o, hi, lo, px, 1e5))
    return pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).set_index("ts")


def selftest() -> None:
    out = {}
    for plant in (0.0, 0.0008):
        mats = {s: day_matrices(_fake_bars(i + (7 if plant else 0), 600, plant)) for i, s in enumerate(SPEC["symbols"])}
        gross, cost, signs, info = build_books(mats)
        rf = pd.Series(0.0, index=gross["lasthalf_rod"].index)
        row = {}
        for k in gross:
            x = gross[k] - cost[k]
            g = gross[k]
            row[k] = {"sharpe": round(float(x.mean() / x.std() * math.sqrt(252)), 2) if x.std() > 0 else None,
                      "gross_sharpe": round(float(g.mean() / g.std() * math.sqrt(252)), 2) if g.std() > 0 else None, **info[k]}
        row["twin_lasthalf_rod"] = random_twin(mats, "lasthalf_rod", signs, rf, 50)
        out[f"plant_{plant}"] = row
    print(json.dumps(out, indent=1))
    r0, r1 = out["plant_0.0"]["lasthalf_rod"]["gross_sharpe"], out["plant_0.0008"]["lasthalf_rod"]["sharpe"]
    assert r1 > 2 and r1 > out["plant_0.0008"]["twin_lasthalf_rod"]["p95_sharpe"], "planted edge not found"
    assert abs(r0) < 1.5, "random walk shows an edge"
    print("selftest ok")


if __name__ == "__main__":
    main()
