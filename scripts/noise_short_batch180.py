"""Batch 180 (docs/29, "Batch 180: the day rule's short side, priced right"), server runner, protocol v3.3. Registered first.

Toluwani (Dec 12 2026): "keep looking for something that works". Batch 178 showed the day rule's edge lives in SPY and
QQQ only, so this batch works on how the SPY/QQQ rule is traded. Batch 29's noise_lev_both (the live rule plus the
mirror short side: short when the price closes a check below the lower band, cover when it closes above the lower
band or VWAP, whichever is lower; flat at the close) had 1.60 Sharpe before costs, more than the long-only rule's,
but its short side bought inverse ETFs (SPXU, SQQQ) whose measured half-spreads are about three times the long ETFs'
(SPXU 3.18, SQQQ 2.66 vs UPRO 1.06, TQQQ 0.83 bps). Every position is closed by the close, so a short in UPRO / TQQQ
pays no overnight borrow. Two trials, fixed before any return is read:

  noise_lev_both_short3x   short side = sell short UPRO / TQQQ (the same ETF the long side buys), cost = its measured
                           half-spread + 0.2 fees + 0.5 bp a short entry for the locate (an ASSUMPTION; no borrow fee,
                           nothing is held overnight)
  noise_lev_both_inverse   short side = buy SPXU / SQQQ at their measured half-spreads + 0.2 fees (batch 29's design
                           at measured costs)
  noise_lev_long_ref       the live rule at measured spreads: report only, not a trial

Signals, bands, weights (min(2% / 14-day vol / 3, 1) of the 3x ETF), 30-minute checks and fills at the next bar's open
are the live rule's (batch 61 / 174 code). Data: Alpaca SIP 5-minute bars 2016-01-04 to 2025-06-30 (later sealed),
scored from 2016-07-01. A variant "beats the live rule" only if its since-2020 Sharpe is at least 0.20 above the
reference's AND its Sharpe after costs is above the reference's in both halves (2016-07..2020-12, 2021-01..2025-06);
the usual tier applies too, and return a year is reported beside it. Expectation, written first: the short side adds
return but less Sharpe than it costs at inverse-ETF spreads; shorting UPRO / TQQQ keeps most of batch 29's before-cost
gain. Short-sale rules (uptick rule after a 10% drop) are not modelled. Variants of batch 27/29's family: a pass is a
"hindsight variant". Trials 2.

  cd ~/abg-next && .venv/bin/python scripts/noise_short_batch180.py fingerprint | fetch | run
  python scripts/noise_short_batch180.py selftest
Writes research/books/batch180.json ("desk": "day") and batch180_<name>.csv. Research, not advice.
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
import noise_filters_batch174 as B174  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NB, CHECKS = B27.NBARS, B27.CHECKS
SPEC = {
    "batch": "batch180", "protocol": "v3.3", "desk": "day", "base": "batch29 noise_lev_both / noise_lev_long (58ef1a8473e453a6)",
    "signals": ["SPY", "QQQ"], "long": {"SPY": "UPRO", "QQQ": "TQQQ"}, "inverse": {"SPY": "SPXU", "QQQ": "SQQQ"}, "lev_factor": 3.0,
    "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01", "half_split": "2021-01-01",
    "noise": {"lookback": 14, "vol_target_day": 0.02, "max_w": 1.0},
    "bps_side": {"UPRO": 1.06, "TQQQ": 0.83, "SPXU": 3.18, "SQQQ": 2.66}, "fees_bps": 0.2, "locate_bps_per_short": 0.5,
    "books": {"noise_lev_long_ref": "long", "noise_lev_both_short3x": "short3x", "noise_lev_both_inverse": "inverse"},
    "reference": "noise_lev_long_ref", "beats": {"recent_sharpe_gain": 0.20, "both_halves": True},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 573, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["books"])


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 180 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def noise_both(sig: dict, lx: dict, sx: dict | None, bps_l: float, bps_s: float, mode: str):
    """The live rule's long side plus (mode != "long") the mirror short side. mode "short3x": short lx (the 3x long
    ETF); "inverse": buy sx (the 3x inverse ETF). Daily gross, cost, long trips, short trips."""
    n = SPEC["noise"]
    O, C, H, L, V, pc = sig["open"], sig["close"], sig["high"], sig["low"], sig["volume"], sig["prev_close"]
    o0 = O[0]
    sigma = C.div(o0, axis=0).sub(1).abs().rolling(n["lookback"], min_periods=n["lookback"]).mean().shift(1)
    vol = (C[NB - 1] / pc - 1).rolling(n["lookback"], min_periods=n["lookback"]).std().shift(1)
    w_all = (n["vol_target_day"] / vol / SPEC["lev_factor"]).clip(upper=n["max_w"])
    vwap = (((H + L + C) / 3) * V).cumsum(axis=1) / V.cumsum(axis=1).replace(0, np.nan)
    hi_ref, lo_ref = pd.concat([o0, pc], axis=1).max(axis=1), pd.concat([o0, pc], axis=1).min(axis=1)
    days = sig["days"].intersection(lx["days"])
    if mode == "inverse":
        days = days.intersection(sx["days"])
    g, c, tl, ts = (pd.Series(0.0, sig["days"]) for _ in range(4))
    loc = SPEC["locate_bps_per_short"] if mode == "short3x" else 0.0
    for d in days:
        w = w_all.get(d)
        if not (w and np.isfinite(w)) or not np.isfinite(pc.get(d, np.nan)) or sigma.loc[d, CHECKS].isna().any():
            continue
        pos, entry, pnl, cost, nl, ns = 0, 0.0, 0.0, 0.0, 0, 0

        def px(k, side, at_close=False):
            ex = sx if (side < 0 and mode == "inverse") else lx
            return ex["close"].at[d, NB - 1] if at_close else ex["open"].at[d, k + 1]

        def leg(side, entry_px, exit_px):
            if side > 0 or mode == "inverse":
                return exit_px / entry_px - 1
            return -(exit_px / entry_px - 1)                                          # short the 3x long ETF

        def side_bps(side):
            return bps_l if side > 0 or mode == "short3x" else bps_s

        for k in CHECKS:
            p = C.at[d, k]
            ub, lb = hi_ref[d] * (1 + sigma.at[d, k]), lo_ref[d] * (1 - sigma.at[d, k])
            want = pos
            if pos > 0 and p < max(ub, vwap.at[d, k]):
                want = 0
            elif pos < 0 and p > min(lb, vwap.at[d, k]):
                want = 0
            if want == 0:
                if p > ub:
                    want = 1
                elif mode != "long" and p < lb:
                    want = -1
            if want != pos:
                if pos:
                    pnl += leg(pos, entry, px(k, pos))
                    cost += side_bps(pos) / 1e4
                    nl, ns = nl + (pos > 0), ns + (pos < 0)
                if want:
                    entry = px(k, want)
                    cost += (side_bps(want) + (loc if want < 0 else 0.0)) / 1e4
                pos = want
        if pos:
            pnl += leg(pos, entry, px(0, pos, at_close=True))
            cost += side_bps(pos) / 1e4
            nl, ns = nl + (pos > 0), ns + (pos < 0)
        g[d], c[d], tl[d], ts[d] = w * pnl, w * cost, nl, ns
    return g, c, tl, ts


def build(mats: dict) -> tuple[dict, dict, dict]:
    fee = SPEC["fees_bps"]
    gross, cost, info = {}, {}, {}
    for name, mode in SPEC["books"].items():
        G, Cs, TL, TS = [], [], [], []
        for s in SPEC["signals"]:
            lx, ix = SPEC["long"][s], SPEC["inverse"][s]
            g, c, tl, ts = noise_both(mats[s], mats[lx], mats.get(ix), SPEC["bps_side"][lx] + fee, SPEC["bps_side"][ix] + fee, mode)
            G.append(g), Cs.append(c), TL.append(tl), TS.append(ts)
        gross[name] = pd.concat(G, axis=1).fillna(0.0).sum(axis=1) / len(G)
        cost[name] = pd.concat(Cs, axis=1).fillna(0.0).sum(axis=1) / len(G)
        tl, ts = pd.concat(TL, axis=1).fillna(0.0), pd.concat(TS, axis=1).fillna(0.0)
        yrs = max(len(tl) / 252, 1e-9)
        info[name] = {"long_trips_a_year": round(float(tl.sum().sum() / yrs), 1), "short_trips_a_year": round(float(ts.sum().sum() / yrs), 1)}
    return gross, cost, info


def fetch(s, data: Path) -> dict:
    from abg.research_bot.intraday import MinuteStore, backfill
    st = MinuteStore.for_data_dir(data)
    syms = tuple(SPEC["signals"] + list(SPEC["long"].values()) + list(SPEC["inverse"].values()))
    out = backfill(st, s.alpaca_key_id, s.alpaca_secret_key, syms, SPEC["since"])
    cov = {}
    for sym in syms:
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        n = df.groupby(df.index.normalize()).size() if len(df) else pd.Series(dtype=int)
        cov[sym] = {"sessions": int(len(n)), "full_sessions": int((n == NB).sum())} if len(n) else "not in data"
    st.close()
    return {"errors": {k: v for k, v in out["by_symbol"].items() if v.get("error")} or None, "coverage": cov}


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/noise_short_batch180.py fetch | fingerprint | run | selftest")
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
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 180 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    if argv[0] == "fetch":
        print("FETCH " + json.dumps(fetch(s, data), default=str))
        return
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    RG.require_clean()
    RG.assert_not_run(name="batch180", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch180.json"
    if res_file.exists():
        sys.exit("batch 180 already ran; a rerun would be a new trial")
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv"], base=data)
    st = MinuteStore(mdb)
    mats = {}
    for sym in SPEC["signals"] + list(SPEC["long"].values()) + list(SPEC["inverse"].values()):
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        if df.empty:
            sys.exit(f"{sym}: not in data (run fetch first)")
        mats[sym] = B27.day_matrices(df)
    st.close()
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    gross, cost, info = build(mats)
    bar, n_tr = ledger_bar(), SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    sf, hs = pd.Timestamp(SPEC["score_from"]), pd.Timestamp(SPEC["half_split"])
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "info": info, "results": {}, "regimes": {}, "provenance": prov}
    for k in NAMES:
        g, c = gross[k].reindex(idx).fillna(0.0), cost[k].reindex(idx).fillna(0.0)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_t": a.get("alpha_t"), "beta": a.get("beta"), "dsr": q.get("dsr"),
                   "sharpe_before_costs": _sharpe(g[g.index >= sf])})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(k, stt)
        ex = (g - c)[g.index >= sf]
        sc["halves_sharpe_excess"] = {"2016_07_2020_12": _sharpe(ex[ex.index < hs]), "2021_01_2025_06": _sharpe(ex[ex.index >= hs])}
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["hindsight"] = "variant of batch 27/29's family"
        sc["role"] = "reference (live rule), not a trial" if k == SPEC["reference"] else "trial"
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        book.dropna().rename("ret").to_csv(folder / f"batch180_{k}.csv", header=True)
    ref = res["results"][SPEC["reference"]]
    for k in NAMES:
        sc, hv, rh = res["results"][k], res["results"][k]["halves_sharpe_excess"], ref["halves_sharpe_excess"]
        sc["beats_live_rule"] = bool(k != SPEC["reference"] and (sc["recent_wf_sharpe"] or -9) >= (ref["recent_wf_sharpe"] or 9) + SPEC["beats"]["recent_sharpe_gain"]
                                     and all((hv[h] or -9) > (rh[h] or 9) for h in hv))
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch180", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 180: the day rule's short side, priced right (short UPRO/TQQQ vs buy SPXU/SQQQ)")
    keys = ("role", "from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_t", "beta", "dsr", "sharpe_before_costs", "halves_sharpe_excess",
            "checks", "tier_v33", "beats_live_rule", "cost_text")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("INFO " + json.dumps(info))
    for k in NAMES:
        print(json.dumps({"name": k, **{x: res["results"][k].get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Synthetic bars: "long" mode equals the live rule (batch 174, no filter) exactly; both short designs trade the same
    days and sides; on an exact inverse ETF the two short designs have nearly the same gross; costs differ as priced."""
    import intraday_batch29 as B29
    base = B27._fake_bars(4, 400, 0.0)
    m, up, inv = B27.day_matrices(base), B27.day_matrices(B29._lev_bars(base, 3.0)), B27.day_matrices(B29._lev_bars(base, -3.0))
    g0, c0, tl0, ts0 = noise_both(m, up, inv, 1.26, 2.86, "long")
    gr, cr, _, _ = B174.noise_filtered(m, up, 1.26, "none")
    assert np.allclose(g0, gr) and np.allclose(c0, cr) and ts0.sum() == 0, "long mode is not the live rule"
    g1, c1, tl1, ts1 = noise_both(m, up, inv, 1.26, 2.86, "short3x")
    g2, c2, tl2, ts2 = noise_both(m, up, inv, 1.26, 2.86, "inverse")
    assert ts1.sum() > 0 and (ts1 == ts2).all() and (tl1 == tl2).all()
    gap = float((g1 - g2).abs().sum() / max((g1 - g0).abs().sum(), 1e-12))
    assert gap < 0.25, f"short-the-3x and buy-the-inverse differ too much on an exact inverse ({gap:.3f})"
    assert c2.sum() > c1.sum(), "inverse ETF spreads should cost more"
    print(json.dumps({"long_trips": int(tl0.sum()), "short_trips": int(ts1.sum()), "gross_gap_share": round(gap, 4),
                      "cost_short3x": round(float(c1.sum()), 5), "cost_inverse": round(float(c2.sum()), 5)}))
    print("selftest ok")


if __name__ == "__main__":
    main()
