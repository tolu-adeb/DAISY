"""Batch 174 (docs/29, "Batch 174: indicator filters on the day rule"), server runner, protocol v3.3. Registered first.

Toluwani asked (Dec 11 2026) to use indicator lines and levels (Bollinger Bands, squeeze, "struggle" levels) around the
live day rule. As context they are display only (abg/research_bot/day_context.py). This batch tests them as ENTRY
FILTERS on the live rule, batch 29's noise_lev_long (noise band on SPY / QQQ 5-minute bars, long UPRO / TQQQ, checks
every 30 minutes, fill at the next bar's open, flat at the close). Each filter only blocks NEW entries; exits, sizes,
checks and everything else are the live rule's. Fixed before any return is read:

  noise_lev_long_room      no entry while yesterday's high sits above the price by less than half of that check's noise
                           width (0 < yesterday's high / price - 1 < 0.5 x sigma): the level is the "struggle point".
  noise_lev_long_release   entry only after a squeeze release: Bollinger Bands (20 bars, 2 sd) were inside the Keltner
                           channel (20-bar mean +/- 1.5 x mean true range) at any of the 6 bars before the check's bar
                           and are not inside it at the check's bar.
  noise_lev_long_calm      no entry when the price is more than 3 sd above the 20-bar mean (chasing a stretched move).
  reference                the live rule, re-scored on the same data and costs: report only, not a trial.

Bands use the signal ETF's regular-hours 5-minute bars, running on across days (full sessions only). Costs per side:
the measured median half-spreads at the fills (UPRO 1.06, TQQQ 0.83 bps; docs/29) plus 0.2 bps fees; 2x and 3x and
batch 29's assumed costs reported. Data and window as batch 61: 2016-01-04 to 2025-06-30 (later sealed), scored from
2016-07-01. A filter "beats the live rule" only if its since-2020 Sharpe is at least 0.20 above the reference's AND
its Sharpe after costs is above the reference's in both halves (2016-07..2020-12, 2021-01..2025-06); it also gets the
usual tier. Prior evidence is against (docs/lessons: levels as entries failed in batches 44, 46, 49, 50). Variants of
batch 27/29's family: every one is a counted trial; a pass would be labelled "hindsight variant". Trials 3.

  cd ~/abg-next && .venv/bin/python scripts/noise_filters_batch174.py fingerprint | run
  python scripts/noise_filters_batch174.py selftest
Writes research/books/batch174.json ("desk": "day") and batch174_<name>.csv. Research, not advice.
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
import noise_freq_batch61 as B61  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NB, CHECKS = B27.NBARS, B27.CHECKS
SPEC = {
    "batch": "batch174", "protocol": "v3.3", "desk": "day", "base": "batch29 noise_lev_long (58ef1a8473e453a6)", "signals": ["SPY", "QQQ"],
    "exec": {"SPY": "UPRO", "QQQ": "TQQQ"}, "lev_factor": 3.0,
    "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01", "half_split": "2021-01-01",
    "noise": {"lookback": 14, "vol_target_day": 0.02, "max_w": 1.0},
    "bands": {"n": 20, "bb_k": 2.0, "kc_k": 1.5, "release_bars": 6, "calm_sd": 3.0, "room_sigma": 0.5},
    "books": {"noise_lev_long_ref": "none", "noise_lev_long_room": "room", "noise_lev_long_release": "release", "noise_lev_long_calm": "calm"},
    "reference": "noise_lev_long_ref", "beats": {"recent_sharpe_gain": 0.20, "both_halves": True},
    "bps_side": {"UPRO": 1.06, "TQQQ": 0.83}, "fees_bps": 0.2, "bps_side_batch29": {"UPRO": 2.5, "TQQQ": 2.0},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 564, "this_batch": 3, "alpha": 0.05},
}
NAMES = list(SPEC["books"])


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 174 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def band_state(sig: dict) -> dict:
    """Days x 78 frames from the signal ETF's bars run end to end: squeeze on, 20-bar mean and sd (population)."""
    b = SPEC["bands"]
    C, H, L = sig["close"], sig["high"], sig["low"]
    c, h, l_ = (pd.Series(X.to_numpy().ravel()) for X in (C, H, L))
    pc = c.shift(1)
    tr = pd.concat([h - l_, (h - pc).abs(), (l_ - pc).abs()], axis=1).max(axis=1)
    mid, sd, atr = c.rolling(b["n"]).mean(), c.rolling(b["n"]).std(ddof=0), tr.rolling(b["n"]).mean()
    on = (b["bb_k"] * sd < b["kc_k"] * atr) & sd.notna() & atr.notna()
    was = on.shift(1).rolling(b["release_bars"]).max().fillna(0).astype(bool)

    def frame(x):
        return pd.DataFrame(x.to_numpy().reshape(C.shape), index=C.index, columns=C.columns)
    return {"on": frame(on), "released": frame(was & ~on & sd.notna()), "mid": frame(mid), "sd": frame(sd)}


def noise_filtered(sig: dict, ex: dict, bps: float, filt: str):
    """batch 61's noise_long at the 30-minute checks, with one entry filter. Daily gross, cost, round trips, entries blocked."""
    n, b = SPEC["noise"], SPEC["bands"]
    O, C, H, L, V, pc = sig["open"], sig["close"], sig["high"], sig["low"], sig["volume"], sig["prev_close"]
    o0 = O[0]
    sigma = C.div(o0, axis=0).sub(1).abs().rolling(n["lookback"], min_periods=n["lookback"]).mean().shift(1)
    vol = (C[NB - 1] / pc - 1).rolling(n["lookback"], min_periods=n["lookback"]).std().shift(1)
    w_all = (n["vol_target_day"] / vol / SPEC["lev_factor"]).clip(upper=n["max_w"])
    vwap = (((H + L + C) / 3) * V).cumsum(axis=1) / V.cumsum(axis=1).replace(0, np.nan)
    hi_ref = pd.concat([o0, pc], axis=1).max(axis=1)
    st = band_state(sig) if filt in ("release", "calm") else None
    y_high = H.max(axis=1).shift(1)
    days = sig["days"].intersection(ex["days"])
    g, c, tr, blocked = (pd.Series(0.0, sig["days"]) for _ in range(4))
    for d in days:
        w = w_all.get(d)
        if not (w and np.isfinite(w)) or not np.isfinite(pc.get(d, np.nan)) or sigma.loc[d, CHECKS].isna().any():
            continue
        pos, entry, pnl, cost, trips, blk = 0, 0.0, 0.0, 0.0, 0, 0
        for k in CHECKS:
            p = C.at[d, k]
            ub = hi_ref[d] * (1 + sigma.at[d, k])
            want = pos
            if pos and p < max(ub, vwap.at[d, k]):
                want = 0
            if not want and p > ub:
                room = y_high[d] / p - 1
                stop = ((filt == "room" and np.isfinite(room) and 0 < room < b["room_sigma"] * sigma.at[d, k])
                        or (filt == "release" and not st["released"].at[d, k])
                        or (filt == "calm" and np.isfinite(st["sd"].at[d, k]) and p > st["mid"].at[d, k] + b["calm_sd"] * st["sd"].at[d, k]))
                if stop:
                    blk += 1
                else:
                    want = 1
            if want != pos:
                if pos:
                    pnl += ex["open"].at[d, k + 1] / entry - 1
                    trips += 1
                else:
                    entry = ex["open"].at[d, k + 1]
                cost += bps / 1e4
                pos = want
        if pos:
            pnl += ex["close"].at[d, NB - 1] / entry - 1
            cost += bps / 1e4
            trips += 1
        g[d], c[d], tr[d], blocked[d] = w * pnl, w * cost, trips, blk
    return g, c, tr, blocked


def build(mats: dict, bps: dict) -> tuple[dict, dict, dict]:
    gross, cost, info = {}, {}, {}
    for name, filt in SPEC["books"].items():
        G, Cs, T, B = [], [], [], []
        for s in SPEC["signals"]:
            x = SPEC["exec"][s]
            g, c, t, b = noise_filtered(mats[s], mats[x], bps[x], filt)
            G.append(g), Cs.append(c), T.append(t), B.append(b)
        gross[name] = pd.concat(G, axis=1).fillna(0.0).sum(axis=1) / len(G)
        cost[name] = pd.concat(Cs, axis=1).fillna(0.0).sum(axis=1) / len(G)
        t = pd.concat(T, axis=1).fillna(0.0)
        yrs = max(len(t) / 252, 1e-9)
        info[name] = {"round_trips": int(t.sum().sum()), "round_trips_a_year": round(float(t.sum().sum() / yrs), 1),
                      "traded_days_share": round(float((t.sum(axis=1) > 0).mean()), 3),
                      "entry_checks_blocked": int(pd.concat(B, axis=1).fillna(0.0).sum().sum())}
    return gross, cost, info


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/noise_filters_batch174.py fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 174 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch174", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch174.json"
    if res_file.exists():
        sys.exit("batch 174 already ran; a rerun would be a new trial")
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
    bar, n_tr = ledger_bar(), SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    sf, hs = pd.Timestamp(SPEC["score_from"]), pd.Timestamp(SPEC["half_split"])
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "bps_side_used": bps, "info": info, "results": {}, "regimes": {}, "provenance": prov}
    for k in NAMES:
        g, c = gross[k].reindex(idx).fillna(0.0), cost[k].reindex(idx).fillna(0.0)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "dsr": q.get("dsr"), "sharpe_before_costs": _sharpe(g[g.index >= sf])})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(k, stt)
        sc["sharpe_at_batch29_costs"] = _sharpe((g - cost29[k].reindex(idx).fillna(0.0))[g.index >= sf])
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
        book.dropna().rename("ret").to_csv(folder / f"batch174_{k}.csv", header=True)
    ref = res["results"][SPEC["reference"]]
    for k in NAMES:
        sc, hv, rh = res["results"][k], res["results"][k]["halves_sharpe_excess"], ref["halves_sharpe_excess"]
        sc["beats_live_rule"] = bool(k != SPEC["reference"] and (sc["recent_wf_sharpe"] or -9) >= (ref["recent_wf_sharpe"] or 9) + SPEC["beats"]["recent_sharpe_gain"]
                                     and all((hv[h] or -9) > (rh[h] or 9) for h in hv))
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch174", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 174: indicator entry filters on the day rule (level room, squeeze release, not stretched)")
    keys = ("role", "from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_t", "dsr", "sharpe_before_costs", "sharpe_at_batch29_costs",
            "halves_sharpe_excess", "checks", "tier_v33", "beats_live_rule", "cost_text")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "bps_side_used")}))
    print("INFO " + json.dumps(info))
    for k in NAMES:
        print(json.dumps({"name": k, **{x: res["results"][k].get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Synthetic bars: no filter reproduces batch 61's 30-minute rule exactly; each filter blocks entries and never adds one."""
    base = B27._fake_bars(3, 400, 0.0)
    m, lev = B27.day_matrices(base), B27.day_matrices(B29._lev_bars(base, 3.0))
    g0, c0, t0, b0 = noise_filtered(m, lev, 2.0, "none")
    gr, cr, tr, _ = B61.noise_long(m, lev, B61.SPEC["checks"]["noise_lev_long_30m"], 2.0)
    assert np.allclose(g0.values, gr.values) and np.allclose(c0.values, cr.values) and b0.sum() == 0, "no filter does not match the live rule"
    st = band_state(m)
    C = m["close"]
    flat = pd.Series(C.to_numpy().ravel())
    i = 20 * NB + 40                                                 # a bar well inside the sample
    assert abs(st["mid"].to_numpy().ravel()[i] - flat.iloc[i - 19:i + 1].mean()) < 1e-9
    assert abs(st["sd"].to_numpy().ravel()[i] - flat.iloc[i - 19:i + 1].std(ddof=0)) < 1e-9
    assert not (st["released"] & st["on"]).to_numpy().any(), "released and on at the same bar"
    out = {"none": {"trips": int(t0.sum())}}
    for f in ("room", "release", "calm"):
        g, c, t, b = noise_filtered(m, lev, 2.0, f)
        out[f] = {"trips": int(t.sum()), "blocked": int(b.sum())}
        assert t.sum() <= t0.sum() and (b.sum() > 0 or t.sum() == t0.sum()), f"{f}: a filter added trades"
    print(json.dumps(out))
    assert out["release"]["blocked"] > 0, "the release filter never blocked"
    print("selftest ok")


if __name__ == "__main__":
    main()
