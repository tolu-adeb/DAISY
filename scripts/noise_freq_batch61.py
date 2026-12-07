"""Batch 61 (docs/29, "Batch 61: how often should the day bot check?"), server runner, protocol v3.3. Registered first.

Toluwani asked (Dec 7) whether the live day-trade rule should check more often than every 30 minutes. The live rule is
batch 29's noise_lev_long: noise band read on SPY and QQQ 5-minute bars, traded through UPRO / TQQQ, checks at the
close of the 09:55, 10:25, ..., 15:25 bars (prices at 10:00, 10:30, ..., 15:30), fills at the next bar's open, flat
at the close. This batch changes only how often it checks, everything else as batch 29 (scripts/intraday_batch29.py):

  noise_lev_long_15m   checks every 15 minutes, 10:00 to 15:30 (23 checks a day)
  noise_lev_long_5m    checks every 5 minutes, 10:00 to 15:30 (67 checks a day)
  reference            the live 30-minute rule (12 checks), re-scored on the same data and costs: report only, not a trial

Costs per side, measured (3x ETF quotes at fill times from the minute archive's quote sample, median half-spread) plus
0.2 bps fees: see SPEC["bps_side"]; 2x and 3x reported, and every book also at batch 29's assumed costs (report only).
Data: the server's 5-minute SIP bars (research_bot/minute.sqlite3), 2016-01-04 to 2025-06-30 (2025-07-01 on sealed),
scored from 2016-07-01. Report only: trades a year, average hold, both halves (2016-07..2020-12, 2021-01..2025-06),
years, regimes. Labelled a variant of batch 27/29's family. Trials 2.

  cd ~/abg-next && .venv/bin/python scripts/noise_freq_batch61.py fingerprint | run
  python scripts/noise_freq_batch61.py selftest
Writes research/books/batch61.json ("desk": "day") and batch61_<name>.csv. Research, not advice.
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
import intraday_batch29 as B29  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NB = B27.NBARS
SPEC = {
    "batch": "batch61", "protocol": "v3.3", "desk": "day", "base": "batch29 noise_lev_long (58ef1a8473e453a6)", "signals": ["SPY", "QQQ"],
    "exec": {"SPY": "UPRO", "QQQ": "TQQQ"}, "lev_factor": 3.0,
    "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01", "half_split": "2021-01-01",
    "noise": {"lookback": 14, "vol_target_day": 0.02, "max_w": 1.0},
    "checks": {"noise_lev_long_30m": list(range(5, 72, 6)), "noise_lev_long_15m": list(range(5, 72, 3)), "noise_lev_long_5m": list(range(5, 72, 1))},
    "trials": ["noise_lev_long_15m", "noise_lev_long_5m"], "reference": "noise_lev_long_30m",
    "bps_side": {"UPRO": 2.5, "TQQQ": 1.5}, "bps_source": "provisional: TQQQ measured 0.95 median 2020-23 but 1.5-1.8 in 2022-23, so 1.5; UPRO not yet measured, batch 29 assumption 2.5", "fees_bps": 0.2,
    "bps_side_batch29": {"UPRO": 2.5, "TQQQ": 2.0},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 361, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["checks"])


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 61 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def noise_long(sig: dict, ex: dict, checks: list, bps: float):
    """batch 29's noise_book, long side only, with the check list as a parameter. Daily gross, cost, round trips, minutes held."""
    n = SPEC["noise"]
    O, C, H, L, V, pc = sig["open"], sig["close"], sig["high"], sig["low"], sig["volume"], sig["prev_close"]
    o0 = O[0]
    sigma = C.div(o0, axis=0).sub(1).abs().rolling(n["lookback"], min_periods=n["lookback"]).mean().shift(1)
    vol = (C[NB - 1] / pc - 1).rolling(n["lookback"], min_periods=n["lookback"]).std().shift(1)
    w_all = (n["vol_target_day"] / vol / SPEC["lev_factor"]).clip(upper=n["max_w"])
    vwap = (((H + L + C) / 3) * V).cumsum(axis=1) / V.cumsum(axis=1).replace(0, np.nan)
    hi_ref = pd.concat([o0, pc], axis=1).max(axis=1)
    days = sig["days"].intersection(ex["days"])
    g, c, tr, held = (pd.Series(0.0, sig["days"]) for _ in range(4))
    for d in days:
        w = w_all.get(d)
        if not (w and np.isfinite(w)) or not np.isfinite(pc.get(d, np.nan)) or sigma.loc[d, checks].isna().any():
            continue
        pos, entry, kin, pnl, cost, trips, mins = 0, 0.0, 0, 0.0, 0.0, 0, 0
        for k in checks:
            p = C.at[d, k]
            ub = hi_ref[d] * (1 + sigma.at[d, k])
            want = pos
            if pos and p < max(ub, vwap.at[d, k]):
                want = 0
            if not want and p > ub:
                want = 1
            if want != pos:
                if pos:
                    pnl += ex["open"].at[d, k + 1] / entry - 1
                    cost += bps / 1e4
                    trips += 1
                    mins += 5 * (k - kin)
                else:
                    entry, kin = ex["open"].at[d, k + 1], k
                    cost += bps / 1e4
                pos = want
        if pos:
            pnl += ex["close"].at[d, NB - 1] / entry - 1
            cost += bps / 1e4
            trips += 1
            mins += 5 * (NB - 1 - kin)
        g[d], c[d], tr[d], held[d] = w * pnl, w * cost, trips, mins
    return g, c, tr, held


def build(mats: dict, bps: dict) -> tuple[dict, dict, dict]:
    gross, cost, info = {}, {}, {}
    for name, checks in SPEC["checks"].items():
        G, Cs, T, M = [], [], [], []
        for s in SPEC["signals"]:
            x = SPEC["exec"][s]
            g, c, t, m = noise_long(mats[s], mats[x], checks, bps[x])
            G.append(g), Cs.append(c), T.append(t), M.append(m)
        gross[name] = pd.concat(G, axis=1).fillna(0.0).sum(axis=1) / len(G)
        cost[name] = pd.concat(Cs, axis=1).fillna(0.0).sum(axis=1) / len(G)
        t, m = pd.concat(T, axis=1).fillna(0.0), pd.concat(M, axis=1).fillna(0.0)
        yrs = max(len(t) / 252, 1e-9)
        info[name] = {"checks_a_day": len(checks), "round_trips": int(t.sum().sum()), "round_trips_a_year": round(float(t.sum().sum() / yrs), 1),
                      "traded_days_share": round(float((t.sum(axis=1) > 0).mean()), 3),
                      "avg_hold_min": round(float(m.sum().sum() / max(t.sum().sum(), 1)), 1)}
    return gross, cost, info


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/noise_freq_batch61.py fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 61 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch61", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch61.json"
    if res_file.exists():
        sys.exit("batch 61 already ran; a rerun would be a new trial")
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv"], base=data)
    st = MinuteStore(mdb)
    mats = {}
    for sym in ("SPY", "QQQ", "UPRO", "TQQQ"):
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        if df.empty:
            sys.exit(f"{sym}: not in data (nothing recorded)")
        mats[sym] = B27.day_matrices(df)
    st.close()
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bps = {k: v + SPEC["fees_bps"] for k, v in SPEC["bps_side"].items()}
    gross, cost, info = build(mats, bps)
    _, cost29, _ = build(mats, SPEC["bps_side_batch29"])
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    sf, hs = pd.Timestamp(SPEC["score_from"]), pd.Timestamp(SPEC["half_split"])
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "bps_side_used": bps, "info": info, "results": {}, "regimes": {}, "provenance": prov}
    for k in NAMES:
        g, c = gross[k].reindex(idx).fillna(0.0), cost[k].reindex(idx).fillna(0.0)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe_before_costs": _sharpe(g[g.index >= sf])})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(k, stt)
        c29 = cost29[k].reindex(idx).fillna(0.0)
        sc["sharpe_at_batch29_costs"] = _sharpe((g - c29)[g.index >= sf])
        ex = (g - c)[g.index >= sf]
        sc["halves_sharpe_excess"] = {"2016_07_2020_12": _sharpe(ex[ex.index < hs]), "2021_01_2025_06": _sharpe(ex[ex.index >= hs])}
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["hindsight"] = "variant of batch 27/29's family"
        sc["role"] = "reference (live rule), not a trial" if k == SPEC["reference"] else "trial"
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        sc["stretch_2_0"], sc["near_stretch"] = rs >= 2.0, rs >= 1.8
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        book.dropna().rename("ret").to_csv(folder / f"batch61_{k}.csv", header=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch61", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 61: day bot check frequency (5/15 vs 30 min)")
    keys = ("role", "from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "spy_pf_monthly_recent", "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t",
            "sharpe_diff_t", "dsr", "sharpe_before_costs", "sharpe_at_batch29_costs", "halves_sharpe_excess", "checks", "v32_significant", "tier_v33",
            "near_stretch", "cost_text")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "bps_side_used")}))
    print("INFO " + json.dumps(info))
    for k in NAMES:
        print(json.dumps({"name": k, **{x: res["results"][k].get(x) for x in keys}}, default=str))
    print("YEARS " + json.dumps({k: v.get("years_ret") for k, v in res["results"].items()}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Synthetic 5-minute bars: the 30-minute list reproduces batch 29's noise_book (long side); faster checks trade more."""
    base = B29._fake_bars(3, 400, 0.0) if hasattr(B29, "_fake_bars") else B27._fake_bars(3, 400, 0.0)
    m = B27.day_matrices(base)
    lev = B27.day_matrices(B29._lev_bars(base, 3.0))
    g30, c30, t30, _ = noise_long(m, lev, SPEC["checks"]["noise_lev_long_30m"], 2.0)
    b = {"sides": "long", "band_mult": 1.0, "one_entry": False, "max_w": 1.0}
    gr, cr, tr = B29.noise_book(m, lev, None, 3.0, b, 2.0, 2.0)
    assert np.allclose(g30.values, gr.reindex(g30.index).fillna(0).values), "30-minute list does not match batch 29"
    assert np.allclose(c30.values, cr.reindex(c30.index).fillna(0).values), "30-minute costs do not match batch 29"
    _, _, t5, _ = noise_long(m, lev, SPEC["checks"]["noise_lev_long_5m"], 2.0)
    out = {"trips_30m": int(t30.sum()), "trips_5m": int(t5.sum())}
    print(json.dumps(out))
    assert out["trips_5m"] > out["trips_30m"], "faster checks should trade more"
    print("selftest ok")


if __name__ == "__main__":
    main()
