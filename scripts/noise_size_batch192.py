"""Batch 192 (docs/29, "Batch 192: the long-and-short day book at 2x and 3x size"), server runner, v3.3. Registered first.

Toluwani's ten-batch run (Dec 12 2026), batch 7 of 10, and his return ask (Dec 12, 3:34 PM ET: 40-55%/yr realistic,
60-70% stretch). Batch 180's noise_lev_both_short3x makes 23.2%/yr since 2020 at Sharpe 1.53 with a worst drop of
-11.1%. Its size is capped: weight = min(1, 2% / daily vol / 3) of the account in the 3x ETF, so most days it already
sits at the cap. The only honest way to more return at the same edge is more size, and the worst drop grows with it.
This batch measures that instead of assuming it. Rule, signals, ETFs and costs are batch 180's unchanged; only the
two sizing numbers move, both by the same multiple:

  noise_lev_both_short3x_x2   vol target 4% a day, cap 2.0 (up to 200% of the account in UPRO / TQQQ, intraday)
  noise_lev_both_short3x_x3   vol target 6% a day, cap 3.0 (up to 300%)
  reference                   batch 180's book (1x), re-scored, no trial

Flat at every close, so the most held is 2x / 3x the account for part of a day, inside a margin account's 4x intraday
buying power (needs >= $25k for day trades). Costs per trade scale with size. UPRO 1.06 / TQQQ 0.83 bps a side
(measured) + 0.2 fees + 0.5 bp locate per short (assumed). Alpaca SIP 5-minute bars 2016-01-04 to 2025-06-30 (later
sealed), scored from 2016-07-01. Usual tier plus the -20% guard: worst drop since 2020 past -20% is "soft drop" down to
-25% and below beyond. Expectation, written first: Sharpe about unchanged (costs scale with size, so slightly lower);
return about 2x / 3x (~46% / ~70% a year); worst drop about 2x / 3x (~-22% / ~-33%), so x3 likely fails the guard
and x2 sits at the edge of it. A pass is a "hindsight variant" (sized after seeing batch 180). Trials 2.

  cd ~/abg-next && .venv/bin/python scripts/noise_size_batch192.py fingerprint | run
  python scripts/noise_size_batch192.py selftest
Writes research/books/batch192.json ("desk": "day") and batch192_<name>.csv. Research, not advice.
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
    "batch": "batch192", "protocol": "v3.3", "desk": "day", "base": "batch180 noise_lev_both_short3x (26abc23039e866ea), rule unchanged",
    "sizes": {"noise_lev_both_short3x_x2": {"vol_target_day": 0.04, "max_w": 2.0}, "noise_lev_both_short3x_x3": {"vol_target_day": 0.06, "max_w": 3.0}},
    "reference": {"noise_lev_both_short3x_ref": {"vol_target_day": 0.02, "max_w": 1.0}},
    "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01", "half_split": "2021-01-01",
    "dd_guard": -0.20, "dd_soft": -0.25, "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 579, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["sizes"])


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 192 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def sized(mats: dict, idx: pd.DatetimeIndex, size: dict) -> tuple[pd.Series, pd.Series]:
    """batch 180's index book (gross, cost) with its sizing numbers swapped; batch 180's SPEC is restored afterwards."""
    n0 = dict(B180.SPEC["noise"])
    B180.SPEC["noise"].update(size)
    try:
        G, C = [], []
        for s in B180.SPEC["signals"]:
            x = B180.SPEC["long"][s]
            b = B180.SPEC["bps_side"][x] + B180.SPEC["fees_bps"]
            g, c, _, _ = B180.noise_both(mats[s], mats[x], None, b, b, "short3x")
            G.append(g), C.append(c)
    finally:
        B180.SPEC["noise"].clear()
        B180.SPEC["noise"].update(n0)
    return tuple(pd.concat(x, axis=1).fillna(0.0).sum(axis=1).reindex(idx).fillna(0.0) / len(x) for x in (G, C))


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/noise_size_batch192.py fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 192 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    RG.require_clean()
    RG.assert_not_run(name="batch192", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch192.json"
    if res_file.exists():
        sys.exit("batch 192 already ran; a rerun would be a new trial")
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
    for k, size in {**SPEC["reference"], **SPEC["sizes"]}.items():
        g, c = sized(mats, idx, size)
        ex = (g - c)[idx >= sf]
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_t": a.get("alpha_t"), "beta": a.get("beta"), "dsr": q.get("dsr"),
                   "sharpe_before_costs": _sharpe(g[idx >= sf]), "size": size})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(k, stt)
        sc["halves_sharpe_excess"] = {"2016_07_2020_12": _sharpe(ex[ex.index < hs]), "2021_01_2025_06": _sharpe(ex[ex.index >= hs])}
        ch = sc["checks"]
        sig_ok = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs, dd = sc["recent_wf_sharpe"] or -9, sc.get("recent_max_dd")
        sc["hindsight"] = "variant of batch 180 (sized after seeing it)"
        tier = ("passes" if base and sig_ok and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                else "close to goal" if base and rs >= 0.8 else "below")
        if tier == "passes" and dd is not None and dd < SPEC["dd_guard"]:
            tier = "passes (soft drop)" if dd >= SPEC["dd_soft"] else "below (drop past -25%)"
        sc["tier_v33"] = tier if k in SPEC["sizes"] else f"reference ({tier})"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        book.dropna().rename("ret").to_csv(folder / f"batch192_{k}.csv", header=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch192", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 192: long-and-short day book at 2x / 3x size")
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_t", "beta", "dsr", "sharpe_before_costs", "halves_sharpe_excess",
            "checks", "tier_v33", "cost_text")
    print(json.dumps({x: res[x] for x in ("trials_after", "ledger_t_bar", "last_bar")}))
    for k, sc in res["results"].items():
        print(json.dumps({"name": k, **{x: sc.get(x) for x in keys}}, default=str))
        print("REGIMES " + json.dumps({"name": k, **{x: res["regimes"][k].get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")}}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Synthetic bars: the 1x reference equals batch 180's own book; batch 180's SPEC is restored; doubling both sizing
    numbers exactly doubles gross and cost on days below the cap."""
    import intraday_batch29 as B29
    base = {s: B27._fake_bars(40 + i, 300, 0.0) for i, s in enumerate(B180.SPEC["signals"])}
    mats = {s: B27.day_matrices(b) for s, b in base.items()}
    mats.update({B180.SPEC["long"][s]: B27.day_matrices(B29._lev_bars(base[s], 3.0)) for s in base})
    idx = mats["SPY"]["days"]
    n0 = dict(B180.SPEC["noise"])
    g1, c1 = sized(mats, idx, SPEC["reference"]["noise_lev_both_short3x_ref"])
    assert B180.SPEC["noise"] == n0, "batch 180's SPEC was not restored"
    G, C = [], []
    for s in B180.SPEC["signals"]:
        x = B180.SPEC["long"][s]
        b = B180.SPEC["bps_side"][x] + B180.SPEC["fees_bps"]
        g, c, _, _ = B180.noise_both(mats[s], mats[x], None, b, b, "short3x")
        G.append(g), C.append(c)
    assert np.allclose(g1, pd.concat(G, axis=1).fillna(0.0).sum(axis=1).reindex(idx).fillna(0.0) / 2)
    huge = {"vol_target_day": 0.0002, "max_w": 1.0}           # far below the cap: weights scale exactly
    gs, cs = sized(mats, idx, huge)
    gd, cd = sized(mats, idx, {"vol_target_day": 0.0004, "max_w": 2.0})
    assert np.allclose(gd, 2 * gs) and np.allclose(cd, 2 * cs) and abs(gs).sum() > 0 and B180.SPEC["noise"] == n0
    print(json.dumps({"ref_trips_days": int((g1 != 0).sum()), "sum_gross_small": float(gs.sum())}))
    print("selftest ok")


if __name__ == "__main__":
    main()
