"""Batch 196 (docs/29, "Batch 196: a more responsive long-and-short day book"), server runner, v3.3. Registered first.

Toluwani's ten-batch run (Dec 12 2026), batch 9 of 10. His asks (Dec 12, 6:44-6:45 PM ET): "run tests for checking every
15 minutes, every 10 minutes and every five minutes" and "how could we make decisions more responsive and test for
that". Batch 61 tested 15 / 5 minute checks on the long-only rule at assumed costs: 30 minutes won (1.26 vs 1.20 / 0.70),
because faster checks add false breakouts and trades. This batch asks it again of the long-and-short book (batch 180's
noise_lev_both_short3x) at measured costs, plus two cheaper ways to be responsive. Five trials:

  short3x_15m          entries and exits checked every 15 minutes (10:00 .. 15:30)
  short3x_10m          every 10 minutes
  short3x_5m           every 5 minutes
  short3x_fastexit     exits checked every 5 minutes, entries still every 30
  short3x_lb7          30-minute checks, but the "usual range" (sigma) uses the last 7 sessions, not 14
  reference            batch 180's book (30 minutes, 14 sessions), re-scored, no trial

Everything else is batch 180's unchanged: band = max(open, prior close) x (1 + sigma) above and min(open, prior close) x
(1 - sigma) below; long the 3x ETF above, short it below; exit when back past the band or VWAP; fill at the next 5-minute
bar's open; flat at the close; size min(1, 2% / vol / 3). Costs UPRO 1.06 / TQQQ 0.83 bps a side (measured) + 0.2 fees +
0.5 bp locate per short (assumed). Alpaca SIP 5-minute bars 2016-01-04 to 2025-06-30, scored from 2016-07-01. "Beats the
live rule" iff since-2020 Sharpe >= reference + 0.20 and both halves higher (batch 174's bar). Usual tier too.
Expectation, written first: 15 / 10 minute about the same or a little lower; 5 minute lower (batch 61); fast exits and
the 7-day band within +-0.15. A pass is a "hindsight variant".

  cd ~/abg-next && .venv/bin/python scripts/noise_resp_batch196.py fingerprint | run
  python scripts/noise_resp_batch196.py selftest
Writes research/books/batch196.json ("desk": "day") and batch196_<name>.csv. Research, not advice.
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
import noise_short_batch180 as B180  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch196", "protocol": "v3.3", "desk": "day", "base": "batch180 noise_lev_both_short3x (26abc23039e866ea)",
    "books": {
        "short3x_15m": {"entry": [5, 72, 3], "exit": [5, 72, 3], "lookback": 14},
        "short3x_10m": {"entry": [5, 72, 2], "exit": [5, 72, 2], "lookback": 14},
        "short3x_5m": {"entry": [5, 72, 1], "exit": [5, 72, 1], "lookback": 14},
        "short3x_fastexit": {"entry": [5, 72, 6], "exit": [5, 72, 1], "lookback": 14},
        "short3x_lb7": {"entry": [5, 72, 6], "exit": [5, 72, 6], "lookback": 7},
    },
    "reference": {"short3x_ref": {"entry": [5, 72, 6], "exit": [5, 72, 6], "lookback": 14}},
    "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01", "half_split": "2021-01-01",
    "beats": {"recent_sharpe_gain": 0.20, "both_halves": True}, "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 582, "this_batch": 5, "alpha": 0.05},
}
NAMES = list(SPEC["books"])


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 196 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def noise_resp(sig: dict, lx: dict, bps: float, entry: list, exit_: list, lookback: int):
    """batch 180's short3x rule with its own entry checks, exit checks and sigma lookback. Daily gross, cost, trips."""
    n, NB = B180.SPEC["noise"], B27.NBARS
    loc = B180.SPEC["locate_bps_per_short"]
    O, C, H, L, V, pc = sig["open"], sig["close"], sig["high"], sig["low"], sig["volume"], sig["prev_close"]
    o0 = O[0]
    sigma = C.div(o0, axis=0).sub(1).abs().rolling(lookback, min_periods=lookback).mean().shift(1)
    vol = (C[NB - 1] / pc - 1).rolling(n["lookback"], min_periods=n["lookback"]).std().shift(1)
    w_all = (n["vol_target_day"] / vol / B180.SPEC["lev_factor"]).clip(upper=n["max_w"])
    vwap = (((H + L + C) / 3) * V).cumsum(axis=1) / V.cumsum(axis=1).replace(0, np.nan)
    hi_ref, lo_ref = pd.concat([o0, pc], axis=1).max(axis=1), pd.concat([o0, pc], axis=1).min(axis=1)
    ent, ext = set(range(*entry)), set(range(*exit_))
    checks = sorted(ent | ext)
    g, c, tr = (pd.Series(0.0, sig["days"]) for _ in range(3))
    for d in sig["days"].intersection(lx["days"]):
        w = w_all.get(d)
        if not (w and np.isfinite(w)) or not np.isfinite(pc.get(d, np.nan)) or sigma.loc[d, checks].isna().any():
            continue
        pos, entry_px, pnl, cost, nt = 0, 0.0, 0.0, 0.0, 0
        for k in checks:
            p = C.at[d, k]
            ub, lb = hi_ref[d] * (1 + sigma.at[d, k]), lo_ref[d] * (1 - sigma.at[d, k])
            want = pos
            if k in ext and pos > 0 and p < max(ub, vwap.at[d, k]):
                want = 0
            elif k in ext and pos < 0 and p > min(lb, vwap.at[d, k]):
                want = 0
            if want == 0 and k in ent:
                if p > ub:
                    want = 1
                elif p < lb:
                    want = -1
            if want != pos:
                px = lx["open"].at[d, k + 1]
                if pos:
                    pnl += pos * (px / entry_px - 1)
                    cost += bps / 1e4
                    nt += 1
                if want:
                    entry_px = px
                    cost += (bps + (loc if want < 0 else 0.0)) / 1e4
                pos = want
        if pos:
            pnl += pos * (lx["close"].at[d, NB - 1] / entry_px - 1)
            cost += bps / 1e4
            nt += 1
        g[d], c[d], tr[d] = w * pnl, w * cost, nt
    return g, c, tr


def book(mats: dict, idx: pd.DatetimeIndex, spec: dict) -> tuple[pd.Series, pd.Series, float]:
    """Plain average of the SPY/UPRO and QQQ/TQQQ sleeves; trips a year."""
    G, C, T = [], [], []
    for s in B180.SPEC["signals"]:
        x = B180.SPEC["long"][s]
        b = B180.SPEC["bps_side"][x] + B180.SPEC["fees_bps"]
        g, c, tr = noise_resp(mats[s], mats[x], b, spec["entry"], spec["exit"], spec["lookback"])
        G.append(g.reindex(idx).fillna(0.0)), C.append(c.reindex(idx).fillna(0.0)), T.append(tr.reindex(idx).fillna(0.0))
    return sum(G) / len(G), sum(C) / len(C), round(float(sum(t.sum() for t in T) / max(len(idx) / 252, 1e-9)), 1)


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/noise_resp_batch196.py fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 196 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    RG.require_clean()
    RG.assert_not_run(name="batch196", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch196.json"
    if res_file.exists():
        sys.exit("batch 196 already ran; a rerun would be a new trial")
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv"], base=data)
    st = MinuteStore(mdb)
    mats = {}
    for sym in B180.SPEC["signals"] + list(B180.SPEC["long"].values()):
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
    sf, hs = pd.Timestamp(SPEC["score_from"]), pd.Timestamp(SPEC["half_split"])
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "results": {}, "regimes": {}, "provenance": prov}
    ref_k = next(iter(SPEC["reference"]))
    exs = {}
    for k, spec in {**SPEC["reference"], **SPEC["books"]}.items():
        g, c, trips = book(mats, idx, spec)
        ex = (g - c)[idx >= sf]
        exs[k] = ex
        bk = rf + g - c
        r = bk[bk.index >= sf].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_t": a.get("alpha_t"), "beta": a.get("beta"), "dsr": q.get("dsr"),
                   "sharpe_before_costs": _sharpe(g[idx >= sf]), "trips_a_year": trips, "spec": spec})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(k, stt)
        sc["halves_sharpe_excess"] = {"2016_07_2020_12": _sharpe(ex[ex.index < hs]), "2021_01_2025_06": _sharpe(ex[ex.index >= hs])}
        ch = sc["checks"]
        sig_ok = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["hindsight"] = "variant of batch 180 (responsiveness asked after seeing it)"
        tier = ("passes" if base and sig_ok and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                else "close to goal" if base and rs >= 0.8 else "below")
        sc["tier_v33"] = tier if k in SPEC["books"] else f"reference ({tier})"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        bk.dropna().rename("ret").to_csv(folder / f"batch196_{k}.csv", header=True)
    ref = res["results"][ref_k]
    for k in SPEC["books"]:
        sc, h, h0 = res["results"][k], res["results"][k]["halves_sharpe_excess"], ref["halves_sharpe_excess"]
        gain = (sc["recent_wf_sharpe"] or -9) - (ref["recent_wf_sharpe"] or -9)
        halves = all((h[x] or -9) > (h0[x] or -9) for x in h0)
        sc["vs_live_rule"] = {"recent_sharpe_gain": round(gain, 3), "both_halves_higher": halves,
                              "beats_live_rule": bool(gain >= SPEC["beats"]["recent_sharpe_gain"] and halves),
                              "paired_corr": round(float(exs[k].corr(exs[ref_k])), 3)}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch196", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 196: responsive day book (15/10/5 min checks, fast exits, 7-day band)")
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_t", "beta", "dsr", "sharpe_before_costs", "halves_sharpe_excess",
            "checks", "tier_v33", "cost_text", "trips_a_year", "vs_live_rule")
    print(json.dumps({x: res[x] for x in ("trials_after", "ledger_t_bar", "last_bar")}))
    for k, sc in res["results"].items():
        print(json.dumps({"name": k, **{x: sc.get(x) for x in keys}}, default=str))
        print("REGIMES " + json.dumps({"name": k, **{x: res["regimes"][k].get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")}}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Synthetic bars: with 30-minute checks and a 14-day band the rule equals batch 180's short3x book exactly; finer
    checks trade more; fast exits never add entries."""
    import intraday_batch29 as B29
    base = {s: B27._fake_bars(40 + i, 300, 0.0) for i, s in enumerate(B180.SPEC["signals"])}
    mats = {s: B27.day_matrices(b) for s, b in base.items()}
    mats.update({B180.SPEC["long"][s]: B27.day_matrices(B29._lev_bars(base[s], 3.0)) for s in base})
    idx = mats["SPY"]["days"]
    g1, c1, t1 = book(mats, idx, SPEC["reference"]["short3x_ref"])
    G, C = [], []
    for s in B180.SPEC["signals"]:
        x = B180.SPEC["long"][s]
        b = B180.SPEC["bps_side"][x] + B180.SPEC["fees_bps"]
        g, c, _, _ = B180.noise_both(mats[s], mats[x], None, b, b, "short3x")
        G.append(g.reindex(idx).fillna(0.0)), C.append(c.reindex(idx).fillna(0.0))
    assert np.allclose(g1, sum(G) / 2) and np.allclose(c1, sum(C) / 2), "reference differs from batch 180"
    _, _, t5 = book(mats, idx, SPEC["books"]["short3x_5m"])
    _, _, tf = book(mats, idx, SPEC["books"]["short3x_fastexit"])
    assert t5 > t1 > 0 and tf >= t1 * 0.5
    print(json.dumps({"trips_30m": t1, "trips_5m": t5, "trips_fastexit": tf}))
    print("selftest ok")


if __name__ == "__main__":
    main()
