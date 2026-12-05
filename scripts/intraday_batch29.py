"""Batch 29 (docs/29, "Batch 29: cheaper day books"), server runner, protocol v3.3. Registered first.

Batch 27 found the noise-band day rule has its published edge before costs (about 1.2 Sharpe) and that 1.5-2 bps a
side on SPY/QQQ/IWM takes all of it. This batch attacks the cost, two ways, rules fixed before any return is read:

  cheaper exposure   trade the same signal (read on SPY and QQQ 5-minute bars) through the 3x index ETFs, long UPRO /
                     TQQQ for a long, long SPXU / SQQQ for a short (no borrow). One spread buys three units of index
                     exposure, positions are flat by the close so there is no overnight leveraged-ETF decay, and the
                     returns come from the leveraged ETFs' own bars (their tracking noise included).
  fewer trades       a slower version: band 1.5x the average move (the paper's own note), one entry a day, no re-entry.

  noise_lev_long       batch 27's noise_long rules; weight in UPRO/TQQQ = min(1, (2% / 14-day daily vol) / 3).
  noise_lev_both       the same with the short side through SPXU/SQQQ.
  noise_lev_slow_long  slow version, long only, through UPRO/TQQQ.
  noise_slow_long      slow version on plain SPY/QQQ (weight min(4, 2% / vol)): the turnover effect without the
                       cheaper instrument.
  lasthalf_lev_highvol batch 27's last-half-hour rule (sign of prior close to 15:30, held 15:30 to the close) through
                       the 3x ETFs at weight 1, only on days when the 14-day daily vol is above its 252-day median
                       (Gao et al. and Baltussen et al. report the effect in volatile, short-gamma markets). Partly
                       hindsight: batch 27's regime table showed it positive in stress windows only.
  blend_v29            blend_v25a's parts (SPY, tlt_month_end, rebal_flow_ls, late_filer20_short, unreg_sale20_short)
                       + noise_lev_long, the house monthly inverse-vol blend, picked now.

Signals on SPY and QQQ only (IWM's 3x ETF is too wide). Bars, timing, sessions, window and data cut are batch 27's
(scripts/intraday_batch27.py); a day counts only when the signal ETF and both of its 3x ETFs have a full session.
Costs per side 1x: SPY 1.5, QQQ 1.5, TQQQ 2.0, UPRO 2.5, SQQQ 3.0, SPXU 3.0 bps of the traded ETF's notional; 2x and
3x reported. Scoring v3.3 (Sharpe 1.2 rule and the profit-factor rule). Report only: Sharpe before costs, trade
counts, traded days a year, regimes. All of these are variants of a family batch 27 already looked at, so every one
is a counted trial and a pass would be labelled "hindsight variant". Trials 6 (233 -> 239).

  cd ~/abg-next && .venv/bin/python scripts/intraday_batch29.py fetch | fingerprint | run
  python scripts/intraday_batch29.py selftest                                 # synthetic bars, no data, no ledger
Writes research/books/batch29.json ("desk": "day") and batch29_<name>.csv. Research, not advice.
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
import intraday_batch27 as B27  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NB, CHECKS, S1530 = B27.NBARS, B27.CHECKS, B27.SLOT_1530
LEV = {"SPY": {"long": "UPRO", "short": "SPXU"}, "QQQ": {"long": "TQQQ", "short": "SQQQ"}}
SPEC = {
    "batch": "batch29", "protocol": "v3.3", "desk": "day", "base": "batch27 (958007a51e6c5efa)", "signals": ["SPY", "QQQ"], "lev_map": LEV,
    "lev_factor": 3.0, "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01",
    "bps_side": {"SPY": 1.5, "QQQ": 1.5, "TQQQ": 2.0, "UPRO": 2.5, "SQQQ": 3.0, "SPXU": 3.0},
    "noise": {"lookback": 14, "vol_target_day": 0.02},
    "books": {
        "noise_lev_long": {"kind": "noise", "exec": "lev", "sides": "long", "band_mult": 1.0, "one_entry": False, "max_w": 1.0},
        "noise_lev_both": {"kind": "noise", "exec": "lev", "sides": "both", "band_mult": 1.0, "one_entry": False, "max_w": 1.0},
        "noise_lev_slow_long": {"kind": "noise", "exec": "lev", "sides": "long", "band_mult": 1.5, "one_entry": True, "max_w": 1.0},
        "noise_slow_long": {"kind": "noise", "exec": "plain", "sides": "long", "band_mult": 1.5, "one_entry": True, "max_w": 4.0},
        "lasthalf_lev_highvol": {"kind": "lasthalf", "exec": "lev", "weight": 1.0, "vol_days": 14, "median_days": 252},
    },
    "blends": {"blend_v29": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "noise_lev_long"]},
    "prior_files": {"tlt_month_end": "etf3_book_tlt_month_end.csv", "rebal_flow_ls": "flow5_book_rebal_flow_ls.csv",
                    "late_filer20_short": "batch22_late_filer20_short.csv", "unreg_sale20_short": "batch24_unreg_sale20_short.csv"},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 233, "this_batch": 6, "alpha": 0.05},
}
SYMBOLS = sorted(set(SPEC["signals"]) | {v for m in LEV.values() for v in m.values()})


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 29 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- books

def _daily_vol(m: dict, n: int) -> pd.Series:
    return (m["close"][NB - 1] / m["prev_close"] - 1).rolling(n, min_periods=n).std().shift(1)


def noise_book(sig: dict, ex_long: dict, ex_short: dict | None, factor: float, b: dict, bps_long: float, bps_short: float):
    """Signal on `sig`; fills on the execution ETFs' bars. Returns daily gross, cost, trades (round trips)."""
    n = SPEC["noise"]
    O, C, H, L, V, pc = sig["open"], sig["close"], sig["high"], sig["low"], sig["volume"], sig["prev_close"]
    o0 = O[0]
    sigma = C.div(o0, axis=0).sub(1).abs().rolling(n["lookback"], min_periods=n["lookback"]).mean().shift(1) * b["band_mult"]
    w_all = (n["vol_target_day"] / _daily_vol(sig, n["lookback"]) / factor).clip(upper=b["max_w"])
    vwap = (((H + L + C) / 3) * V).cumsum(axis=1) / V.cumsum(axis=1).replace(0, np.nan)
    hi_ref, lo_ref = pd.concat([o0, pc], axis=1).max(axis=1), pd.concat([o0, pc], axis=1).min(axis=1)
    both = b["sides"] == "both"
    days = sig["days"].intersection(ex_long["days"])
    if both:
        days = days.intersection(ex_short["days"])
    g, c, tr = pd.Series(0.0, sig["days"]), pd.Series(0.0, sig["days"]), pd.Series(0.0, sig["days"])
    for d in days:
        w = w_all.get(d)
        if not (w and np.isfinite(w)) or not np.isfinite(pc.get(d, np.nan)) or sigma.loc[d].isna().any():
            continue
        pos, entry, pnl, cost, trips, entered = 0, 0.0, 0.0, 0.0, 0, False
        for k in CHECKS:
            p = C.at[d, k]
            ub, lb = hi_ref[d] * (1 + sigma.at[d, k]), lo_ref[d] * (1 - sigma.at[d, k])
            want = pos
            if pos > 0 and p < max(ub, vwap.at[d, k]):
                want = 0
            elif pos < 0 and p > min(lb, vwap.at[d, k]):
                want = 0
            if want == 0 and not (b["one_entry"] and entered):
                if p > ub:
                    want = 1
                elif both and p < lb:
                    want = -1
            if want != pos:
                if pos != 0:
                    X, bp = (ex_long, bps_long) if pos > 0 else (ex_short, bps_short)
                    pnl += X["open"].at[d, k + 1] / entry - 1
                    cost += bp / 1e4
                    trips += 1
                if want != 0:
                    X, bp = (ex_long, bps_long) if want > 0 else (ex_short, bps_short)
                    entry = X["open"].at[d, k + 1]
                    cost += bp / 1e4
                    entered = True
                pos = want
        if pos != 0:
            X, bp = (ex_long, bps_long) if pos > 0 else (ex_short, bps_short)
            pnl += X["close"].at[d, NB - 1] / entry - 1
            cost += bp / 1e4
            trips += 1
        g[d], c[d], tr[d] = w * pnl, w * cost, trips
    return g, c, tr


def lasthalf_book(sig: dict, ex_long: dict, ex_short: dict, b: dict, bps_long: float, bps_short: float):
    vol = _daily_vol(sig, b["vol_days"])
    med = vol.rolling(b["median_days"], min_periods=b["median_days"]).median().shift(1)
    move = sig["close"][S1530] / sig["prev_close"] - 1
    days = sig["days"].intersection(ex_long["days"]).intersection(ex_short["days"])
    g, c, tr = pd.Series(0.0, sig["days"]), pd.Series(0.0, sig["days"]), pd.Series(0.0, sig["days"])
    for d in days:
        if not (np.isfinite(vol.get(d, np.nan)) and np.isfinite(med.get(d, np.nan)) and vol[d] > med[d]) or not np.isfinite(move.get(d, np.nan)) or move[d] == 0:
            continue
        X, bp = (ex_long, bps_long) if move[d] > 0 else (ex_short, bps_short)
        g[d] = b["weight"] * (X["close"].at[d, NB - 1] / X["open"].at[d, S1530 + 1] - 1)
        c[d], tr[d] = b["weight"] * 2 * bp / 1e4, 1
    return g, c, tr


def build_books(mats: dict[str, dict]) -> tuple[dict, dict, dict]:
    gross, cost, info = {}, {}, {}
    bps = SPEC["bps_side"]
    for name, b in SPEC["books"].items():
        G, Cst, T = [], [], []
        for s in SPEC["signals"]:
            if b["exec"] == "lev":
                lo, sh = LEV[s]["long"], LEV[s]["short"]
                args = (mats[s], mats[lo], mats[sh])
                if b["kind"] == "noise":
                    g, c, t = noise_book(*args, SPEC["lev_factor"], b, bps[lo], bps[sh])
                else:
                    g, c, t = lasthalf_book(*args, b, bps[lo], bps[sh])
            else:
                g, c, t = noise_book(mats[s], mats[s], None, 1.0, b, bps[s], bps[s])
            G.append(g), Cst.append(c), T.append(t)
        k = len(G)
        gross[name] = pd.concat(G, axis=1).fillna(0.0).sum(axis=1) / k
        cost[name] = pd.concat(Cst, axis=1).fillna(0.0).sum(axis=1) / k
        t = pd.concat(T, axis=1).fillna(0.0)
        yrs = max(len(t) / 252, 1e-9)
        info[name] = {"round_trips": int(t.sum().sum()), "round_trips_a_year": round(float(t.sum().sum() / yrs), 1),
                      "traded_days_share": round(float((t.sum(axis=1) > 0).mean()), 3)}
    return gross, cost, info


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


# ---------------------------------------------------------------- fetch / run

def fetch(s, data: Path) -> dict:
    from abg.research_bot.intraday import MinuteStore, backfill
    st = MinuteStore.for_data_dir(data)
    out = backfill(st, s.alpaca_key_id, s.alpaca_secret_key, tuple(SYMBOLS), SPEC["since"])
    cov = coverage(st)
    st.close()
    return {"errors": {k: v for k, v in out["by_symbol"].items() if v.get("error")} or None, "coverage": cov}


def coverage(st) -> dict:
    rep = {}
    for sym in SYMBOLS:
        df = st.frame(sym)
        if df.empty:
            rep[sym] = "not in data"
            continue
        n = df.groupby(df.index.normalize()).size()
        rep[sym] = {"first": str(df.index[0]), "last": str(df.index[-1]), "sessions": int(len(n)), "full_sessions": int((n == NB).sum())}
    return rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/intraday_batch29.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.config import Settings
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore
    from etf_books_batch import blend
    from laptop_regimes import regime_score
    from overlay_test import tbill
    from sec_events_batch22 import SPEC as B22S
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
        sys.exit(f"not registered: write 'Batch 29 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch29", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch29.json"
    if res_file.exists():
        sys.exit("batch 29 already ran; a rerun would be a new trial. Register a new batch instead")
    missing = [f for f in SPEC["prior_files"].values() if not (folder / f).exists()]
    if missing:
        sys.exit(f"missing prior books: {missing}")
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv"] + [folder / f for f in SPEC["prior_files"].values()], base=data)
    st = MinuteStore(mdb)
    cov = coverage(st)
    mats = {}
    for sym in SYMBOLS:
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        if df.empty:
            sys.exit(f"{sym}: not in data; run fetch first")
        mats[sym] = B27.day_matrices(df)
    st.close()
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    gross, cost, info = build_books(mats)
    books, costs0 = {}, {}
    for k in gross:
        g, c = gross[k].reindex(idx).fillna(0.0), cost[k].reindex(idx).fillna(0.0)
        books[k], costs0[k] = rf + g - c, c
        info[k]["sharpe_before_costs"] = _sharpe(g[g.index >= pd.Timestamp(SPEC["score_from"])])
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in SPEC["prior_files"].items()}
    pool = pd.DataFrame({"SPY": spy_ret, **{k: v.reindex(idx) for k, v in prior.items()}, **books})
    for name, cols in SPEC["blends"].items():
        P = pool[cols]
        P = P[P.notna().all(axis=1).cumsum() > 0]
        books[name] = blend(P, rf.reindex(P.index).fillna(0.0), B22S["blend"])["ret"]
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "coverage": cov, "info": info, "results": {}, "regimes": {}}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in costs0:
            stt = CS.stress(r, costs0[k].reindex(r.index).fillna(0.0), rf, spy_ret)
            sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(k, stt)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["hindsight"] = "variant of batch 27's family"
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch29_{k}.csv", header=True)
    row = RG.record(name="batch29", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 29: cheaper day books (3x ETFs, slower noise band)")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("COVERAGE " + json.dumps(cov))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "checks", "v32_significant", "tier_v33", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("YEARS " + json.dumps({k: v.get("years_ret") for k, v in res["results"].items()}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _lev_bars(base: pd.DataFrame, k: float) -> pd.DataFrame:
    """A k-times ETF built bar by bar from `base` (k negative = inverse); synthetic check only."""
    r = base["close"].pct_change().fillna(0.0)
    px = 50 * (1 + k * r).cumprod()
    o = px.shift(1).fillna(50.0)
    return pd.DataFrame({"open": o, "high": np.maximum(o, px), "low": np.minimum(o, px), "close": px, "volume": 1e5}, index=base.index)


def selftest() -> None:
    out = {}
    for plant in (0.0, 0.0008):
        mats = {}
        for i, s in enumerate(SPEC["signals"]):
            base = B27._fake_bars(i + (11 if plant else 0), 700, plant)
            mats[s] = B27.day_matrices(base)
            mats[LEV[s]["long"]] = B27.day_matrices(_lev_bars(base, 3.0))
            mats[LEV[s]["short"]] = B27.day_matrices(_lev_bars(base, -3.0))
        gross, cost, info = build_books(mats)
        out[f"plant_{plant}"] = {k: {"gross_sharpe": _sharpe(gross[k]), "net_sharpe": _sharpe(gross[k] - cost[k]), **info[k]} for k in gross}
    print(json.dumps(out, indent=1))
    a, b = out["plant_0.0"], out["plant_0.0008"]
    assert b["lasthalf_lev_highvol"]["gross_sharpe"] > 3 and b["noise_lev_long"]["gross_sharpe"] > 1.5, "planted edge not found"
    assert all(abs(v["gross_sharpe"] or 0) < 1.5 for v in a.values()), "random walk shows an edge"
    assert a["noise_lev_slow_long"]["round_trips"] <= a["noise_lev_long"]["round_trips"], "slow book trades more"
    print("selftest ok")


if __name__ == "__main__":
    main()
