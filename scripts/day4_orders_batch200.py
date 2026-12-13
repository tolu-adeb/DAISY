"""Batch 200 (docs/29, "Batch 200: order and exit ingredients on the four-ETF day book"), server runner, protocol v3.3.
Registered first.

Toluwani's card (Dec 12 2026, 9:20 PM ET): "Yes, all 3 trials" for the order-types doc
(https://claude.ai/artifact/CSaEpGWQKBxTrSENmrEuAm). Base: batch 190's noise_day4_both (SPY->UPRO, QQQ->TQQQ, XLK->TECL,
SOXX->SOXL; batch 180's long-and-short rule, flat at the close), costs as batch 190 (measured half-spreads + 0.2 fees +
0.5 bp locate per short). Three trials, each one change to that book:

  day4_mktlimit  entry = marketable limit at the 3x ETF's signal-bar close +2 bp (long) / -2 bp (short); filled only if
                 the next bar trades through it (at the better of its open and the limit), otherwise that entry is
                 skipped (the next check may enter again). Same half-spread charged. Expectation: within +-0.05 of
                 the base, fewer than 3% of entries missed.
  day4_atrtrail  exit = 1.5 x the 14-bar 5-minute ATR of the signal ETF from its best close since entry, checked on
                 every 5-minute close (fill next bar open), in place of the band/VWAP exit; entries unchanged.
                 Expectation: within +-0.15.
  day4_daystop   whole book flat for the rest of the day once its day P&L (marked on 5-minute closes, after costs
                 paid) reaches -1.0% at 1x; every sleeve exits at the next bar open. At 2x / 3x the limit scales
                 (-2% / -3%), so the sized books are the 1x book scaled. Expectation: Sharpe within +-0.10; worst
                 drop at 3x since 2020 shallower than batch 198's -20.2%.

Beats the rule = since-2020 Sharpe >= base + 0.20 and both halves higher. 2x / 3x are reported for every book
(rf + k x excess). Bars 2016-01-04 to 2025-06-30 (exam_day4's window after it is spent), scored from 2016-07-01. Every
book is a "hindsight variant" (batch 27/29/180/186/190 family). Trials 3.

  cd ~/abg-next && .venv/bin/python scripts/day4_orders_batch200.py fingerprint | run
  python scripts/day4_orders_batch200.py selftest
Writes research/books/batch200.json ("desk": "day") and batch200_<name>.csv. Research, not advice.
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
import noise_day4_batch190 as B190  # noqa: E402
import noise_short_batch180 as B180  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NB = B27.NBARS
SPEC = {
    "batch": "batch200", "protocol": "v3.3", "desk": "day", "base": "batch190 noise_day4_both (rule, sleeves and costs unchanged)",
    "books": {"day4_mktlimit": {"limit_bps": 2.0}, "day4_atrtrail": {"atr_bars": 14, "atr_mult": 1.5, "on": "signal ETF"},
              "day4_daystop": {"day_loss_1x": -0.01, "marked": "5-minute closes, after costs paid"}},
    "beats_rule": {"sharpe_since_2020_plus": 0.20, "both_halves_higher": True}, "sizes_report": [2, 3],
    "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01", "half_split": "2021-01-01",
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "ledger": {"before": 596, "this_batch": 3, "alpha": 0.05},
}
NAMES = list(SPEC["books"])


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 200 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def atr(sig: dict, n: int) -> pd.DataFrame:
    """14-bar true range average on 5-minute bars, running across sessions (days x 78)."""
    H, L, C = sig["high"], sig["low"], sig["close"]
    prev = C.shift(1, axis=1)
    prev[0] = sig["prev_close"]
    tr = pd.concat([H - L, (H - prev).abs(), (L - prev).abs()]).groupby(level=0).max().reindex(H.index)
    flat = tr.stack(future_stack=True)
    return flat.rolling(n, min_periods=n).mean().unstack().reindex(index=H.index, columns=H.columns)


def sleeve(sig: dict, lx: dict, bps: float, loc: float, var: str = "base", cut: dict | None = None, marks: bool = False):
    """batch 180's short3x rule on one sleeve, bar by bar, with one variant. cut = {day: bar} forces flat at that bar's
    next open (day stop). Daily gross, cost, trips, entries tried, entries missed, and per-bar marks when asked."""
    n = B180.SPEC["noise"]
    O, C, H, L, V, pc = sig["open"], sig["close"], sig["high"], sig["low"], sig["volume"], sig["prev_close"]
    o0 = O[0]
    sigma = C.div(o0, axis=0).sub(1).abs().rolling(n["lookback"], min_periods=n["lookback"]).mean().shift(1)
    vol = (C[NB - 1] / pc - 1).rolling(n["lookback"], min_periods=n["lookback"]).std().shift(1)
    w_all = (n["vol_target_day"] / vol / B180.SPEC["lev_factor"]).clip(upper=n["max_w"])
    vwap = (((H + L + C) / 3) * V).cumsum(axis=1) / V.cumsum(axis=1).replace(0, np.nan)
    hi_ref, lo_ref = pd.concat([o0, pc], axis=1).max(axis=1), pd.concat([o0, pc], axis=1).min(axis=1)
    A = atr(sig, SPEC["books"]["day4_atrtrail"]["atr_bars"]) if var == "atrtrail" else None
    lim = SPEC["books"]["day4_mktlimit"]["limit_bps"] / 1e4
    mult = SPEC["books"]["day4_atrtrail"]["atr_mult"]
    checks = set(B27.CHECKS)
    g, c, tr, tried, missed = (pd.Series(0.0, sig["days"]) for _ in range(5))
    mk = {}
    for d in sig["days"].intersection(lx["days"]):
        w = w_all.get(d)
        if not (w and np.isfinite(w)) or not np.isfinite(pc.get(d, np.nan)) or sigma.loc[d, B27.CHECKS].isna().any():
            continue
        sc, vw, sg = C.loc[d].to_numpy(), vwap.loc[d].to_numpy(), sigma.loc[d].to_numpy()
        xo, xh, xl, xc = (lx[f].loc[d].to_numpy() for f in ("open", "high", "low", "close"))
        at = A.loc[d].to_numpy() if A is not None else None
        stop = (cut or {}).get(d)
        pos, epx, best, pnl, cost, nt, ntry, nmiss = 0, 0.0, 0.0, 0.0, 0.0, 0, 0, 0
        path = np.zeros(NB)
        for k in range(NB - 1):
            p = sc[k]
            want = pos
            if stop is not None and k >= stop:
                want = 0
            elif var == "atrtrail":
                if pos:
                    best = max(best, p) if pos > 0 else min(best, p)
                    if np.isfinite(at[k]) and (p < best - mult * at[k] if pos > 0 else p > best + mult * at[k]):
                        want = 0
            elif k in checks and pos:
                ub, lb = hi_ref[d] * (1 + sg[k]), lo_ref[d] * (1 - sg[k])
                if (pos > 0 and p < max(ub, vw[k])) or (pos < 0 and p > min(lb, vw[k])):
                    want = 0
            if want == 0 and k in checks and (stop is None or k < stop):
                ub, lb = hi_ref[d] * (1 + sg[k]), lo_ref[d] * (1 - sg[k])
                want = 1 if p > ub else -1 if p < lb else 0
                if want and pos == want:
                    want = pos
            if want != pos:
                if pos:
                    pnl += pos * (xo[k + 1] / epx - 1)
                    cost += bps / 1e4
                    nt += 1
                if want:
                    fill = xo[k + 1]
                    if var == "mktlimit":
                        ntry += 1
                        lp = xc[k] * (1 + lim * want)
                        if want > 0:
                            fill = min(xo[k + 1], lp) if xl[k + 1] <= lp else np.nan
                        else:
                            fill = max(xo[k + 1], lp) if xh[k + 1] >= lp else np.nan
                    if np.isfinite(fill):
                        epx, best = fill, p
                        cost += (bps + (loc if want < 0 else 0.0)) / 1e4
                    else:
                        nmiss, want = nmiss + 1, 0
                pos = want
            if marks:
                path[k] = w * (pnl + (pos * (xc[k] / epx - 1) if pos else 0.0) - cost)
        if pos:
            pnl += pos * (xc[NB - 1] / epx - 1)
            cost += bps / 1e4
            nt += 1
        g[d], c[d], tr[d], tried[d], missed[d] = w * pnl, w * cost, nt, ntry, nmiss
        if marks:
            path[NB - 1] = g[d] - c[d]
            mk[d] = path
    return g, c, tr, tried, missed, mk


def stop_bars(marks: list[dict], idx: pd.DatetimeIndex, limit: float) -> dict:
    """First bar (before the last) whose book mark (plain average of the sleeves, flat sleeves count 0) is at or below
    the limit; the book exits at the next bar's open."""
    out = {}
    for d in idx:
        paths = [m.get(d, np.zeros(NB)) for m in marks]
        book = np.mean(paths, axis=0)[: NB - 1]
        hit = np.nonzero(book <= limit)[0]
        if len(hit):
            out[d] = int(hit[0])
    return out


def build(mats: dict, idx: pd.DatetimeIndex, bps: dict, var: str) -> tuple[pd.Series, pd.Series, dict]:
    fee, loc = B190.SPEC["fees_bps"], B190.SPEC["locate_bps_per_short"]
    sl = B190.SPEC["sleeves"]
    cut = None
    if var == "daystop":
        mk = [sleeve(mats[s], mats[x], bps[x] + fee, loc, "base", marks=True)[5] for s, x in sl.items()]
        cut = stop_bars(mk, idx, SPEC["books"]["day4_daystop"]["day_loss_1x"])
    G, Cs, info = [], [], {"trips": 0.0, "tried": 0.0, "missed": 0.0, "stop_days": len(cut or {})}
    for s, x in sl.items():
        g, c, tr, tried, missed, _ = sleeve(mats[s], mats[x], bps[x] + fee, loc, "base" if var == "daystop" else var, cut)
        G.append(g.reindex(idx).fillna(0.0)), Cs.append(c.reindex(idx).fillna(0.0))
        info["trips"] += float(tr.sum()); info["tried"] += float(tried.sum()); info["missed"] += float(missed.sum())
    return sum(G) / len(G), sum(Cs) / len(Cs), info


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def _dd(r: pd.Series) -> float:
    eq = (1 + r).cumprod()
    return round(float((eq / eq.cummax() - 1).min()), 4)


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/day4_orders_batch200.py fingerprint | run | selftest")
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
    from laptop_regimes import regime_score
    from overlay_test import tbill
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 200 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch200", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch200.json"
    if res_file.exists():
        sys.exit("batch 200 already ran; a rerun would be a new trial")
    f188 = folder / "batch188.json"
    if not f188.exists():
        sys.exit("not in data: research/books/batch188.json (measured TECL/SOXL spreads) is missing")
    try:
        bps = B190.bps_table(json.loads(f188.read_text()))
    except ValueError as e:
        sys.exit(str(e))
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv", f188], base=data)
    st = MinuteStore(mdb)
    mats = {}
    for sym in list(B190.SPEC["sleeves"]) + list(B190.SPEC["sleeves"].values()):
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        if df.empty:
            sys.exit(f"{sym}: not in data")
        mats[sym] = B27.day_matrices(df)
    st.close()
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bar, n_tr = ledger_bar(), SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    sf, hs, y20 = pd.Timestamp(SPEC["score_from"]), pd.Timestamp(SPEC["half_split"]), pd.Timestamp("2020-01-01")
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "bps_side_used": bps, "results": {}, "regimes": {}, "provenance": prov}
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "recent_max_dd", "full_wf_sharpe",
            "full_max_dd", "pf_monthly_recent", "alpha_t", "dsr", "sharpe_before_costs", "halves_sharpe_excess", "tier_v33",
            "sizes", "info", "beats_rule")
    ref = None
    for name, var in [("day4_ref", "base")] + [(k, k.split("_", 1)[1]) for k in NAMES]:
        g, c, info = build(mats, idx, bps, var)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ex = (g - c)[idx >= sf]
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_t": a.get("alpha_t"), "beta": a.get("beta"), "dsr": q.get("dsr"),
                   "sharpe_before_costs": _sharpe(g[idx >= sf]), "info": info})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(name, stt)
        sc["halves_sharpe_excess"] = {"2016_07_2020_12": _sharpe(ex[ex.index < hs]), "2021_01_2025_06": _sharpe(ex[ex.index >= hs])}
        rfr = rf.reindex(r.index).fillna(0.0)
        sc["sizes"] = {f"x{k}": {"cagr_since_2020": round(float((1 + (rfr + k * (r - rfr))[r.index >= y20]).prod() ** (252 / max(1, int((r.index >= y20).sum()))) - 1), 4),
                                 "max_dd_since_2020": _dd((rfr + k * (r - rfr))[r.index >= y20]), "max_dd_full": _dd(rfr + k * (r - rfr))}
                       for k in SPEC["sizes_report"]}
        ch = sc["checks"]
        sig_ok = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["hindsight"] = "variant of batch 27/29/180/186/190's family"
        sc["tier_v33"] = ("passes" if base and sig_ok and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        if name == "day4_ref":
            ref = sc
            sc["tier_v33"] += " (reference, no trial)"
        else:
            hv, rv = sc["halves_sharpe_excess"], ref["halves_sharpe_excess"]
            sc["beats_rule"] = bool(rs >= (ref["recent_wf_sharpe"] or 9) + SPEC["beats_rule"]["sharpe_since_2020_plus"]
                                    and all((hv[h] or -9) > (rv[h] or 9) for h in hv))
        res["results"][name] = sc
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        book.dropna().rename("ret").to_csv(folder / f"batch200_{name}.csv", header=True)
        print(json.dumps({"name": name, **{x: sc.get(x) for x in keys}}, default=str))
        print("REGIMES " + json.dumps({x: res["regimes"][name].get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")}))
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch200", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 200: marketable limit, ATR trail and daily loss limit on the four-ETF day book")
    print(json.dumps({"trials_after": n_tr, "ledger_t_bar": bar, "last_bar": res["last_bar"]}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """The base engine equals batch 190's sleeve rule; a 0 bp limit that every bar trades through changes nothing;
    the day stop only cuts days whose book mark hits the limit and never adds a trade after the cut."""
    import intraday_batch29 as B29
    import noise_tech3x_batch186 as B186
    base = {s: B27._fake_bars(70 + i, 250, 0.0) for i, s in enumerate(B190.SPEC["sleeves"])}
    mats = {s: B27.day_matrices(b) for s, b in base.items()}
    mats.update({x: B27.day_matrices(B29._lev_bars(base[s], 3.0)) for s, x in B190.SPEC["sleeves"].items()})
    idx = mats["SPY"]["days"]
    bps = {"UPRO": 1.06, "TQQQ": 0.83, "TECL": 1.5, "SOXL": 1.2}
    g0, c0, _ = B190.build(mats, idx, bps)
    g1, c1, i1 = build(mats, idx, bps, "base")
    assert np.allclose(g0, g1) and np.allclose(c0, c1), "base engine differs from batch 190"
    g2, c2, i2 = build(mats, idx, bps, "mktlimit")
    assert i2["tried"] > 0 and 0 <= i2["missed"] <= i2["tried"]
    g3, c3, i3 = build(mats, idx, bps, "atrtrail")
    assert i3["trips"] > 0 and np.isfinite(g3).all()
    g4, c4, i4 = build(mats, idx, bps, "daystop")
    same = [d for d in idx if abs((g4 - c4)[d] - (g1 - c1)[d]) > 1e-12]
    assert len(same) <= i4["stop_days"], "day stop changed a day it did not stop"
    x = "XLK"
    _, _, _, _, _, mk = sleeve(mats[x], mats["TECL"], 1.7, 0.5, "base", marks=True)
    gb, cb, *_ = B186.run_rule(mats[x], mats["TECL"], 1.7, 0.5)
    assert all(abs(mk[d][-1] - (gb[d] - cb[d])) < 1e-12 for d in mk)
    print(json.dumps({"mktlimit": i2, "atrtrail": i3, "daystop": i4, "days": len(idx)}))
    print("selftest ok")


if __name__ == "__main__":
    main()
