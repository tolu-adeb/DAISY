"""Batch 194 (docs/29, "Batch 194: the four-ETF day book at 2x size"), server runner, v3.3. Registered first.

Toluwani's ten-batch run (Dec 12 2026), batch 8 of 10, and his return ask (40-55%/yr realistic). Batch 192 showed size
moves return and drawdown together at the same Sharpe: batch 180's index book at 2x made 45.6%/yr with a -16.2% worst
drop since 2020 (-21.7% since 2016, regimes not robust). Batch 190's four-ETF book (UPRO, TQQQ, TECL, SOXL) has the same
edge with about half the drawdown (1.59 since 2020, 22.2%/yr, -6.7%, regimes robust), so it is the better base for size.

  noise_day4_both_x2   batch 190's book, both sizing numbers doubled (vol target 4% a day, cap 2.0 per sleeve)
  reference            batch 190's 1x book re-scored, no trial

Rule, sleeves and costs are batch 190's unchanged: UPRO 1.06 / TQQQ 0.83 bps a side (measured), TECL / SOXL from batch
188's measured direct medians (research/books/batch188.json; stops "not in data" if missing), + 0.2 fees + 0.5 bp locate
per short (assumed); costs scale with size. Flat at every close; at most 2x the account held intraday (inside 4x
day-trading buying power, needs >= $25k). Alpaca SIP 5-minute bars 2016-01-04 to 2025-06-30, scored from 2016-07-01.
Usual tier plus the -20% guard on the since-2020 worst drop (-20% to -25% = "passes (soft drop)", past -25% = below);
the 2016-now worst drop is reported beside it. Expectation, written first: Sharpe about 1.59, return about 44%/yr, worst
drop about -13% since 2020. A pass is a "hindsight variant". Trials 1.

  cd ~/abg-next && .venv/bin/python scripts/noise_day4x2_batch194.py fingerprint | run
  python scripts/noise_day4x2_batch194.py selftest
Writes research/books/batch194.json ("desk": "day") and batch194_<name>.csv. Research, not advice.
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
SPEC = {
    "batch": "batch194", "protocol": "v3.3", "desk": "day", "base": "batch190 noise_day4_both (115aa5003c88943c), rule and costs unchanged",
    "sizes": {"noise_day4_both_x2": {"vol_target_day": 0.04, "max_w": 2.0}},
    "reference": {"noise_day4_both_ref": {"vol_target_day": 0.02, "max_w": 1.0}},
    "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01", "half_split": "2021-01-01",
    "dd_guard": -0.20, "dd_soft": -0.25, "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 581, "this_batch": 1, "alpha": 0.05},
}
NAMES = list(SPEC["sizes"])


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 194 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def sized(mats: dict, idx: pd.DatetimeIndex, bps: dict, size: dict) -> tuple[pd.Series, pd.Series]:
    """batch 190's four-ETF book (gross, cost) with batch 180's sizing numbers swapped; restored afterwards."""
    n0 = dict(B180.SPEC["noise"])
    B180.SPEC["noise"].update(size)
    try:
        g, c, _ = B190.build(mats, idx, bps)
    finally:
        B180.SPEC["noise"].clear()
        B180.SPEC["noise"].update(n0)
    return g, c


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/noise_day4x2_batch194.py fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 194 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    RG.require_clean()
    RG.assert_not_run(name="batch194", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch194.json"
    if res_file.exists():
        sys.exit("batch 194 already ran; a rerun would be a new trial")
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
    sf, hs = pd.Timestamp(SPEC["score_from"]), pd.Timestamp(SPEC["half_split"])
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "bps_side_used": bps,
           "last_bar": str(idx[-1].date()), "results": {}, "regimes": {}, "provenance": prov}
    for k, size in {**SPEC["reference"], **SPEC["sizes"]}.items():
        g, c = sized(mats, idx, bps, size)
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
        sc["hindsight"] = "variant of batch 190 (sized after seeing batches 190 and 192)"
        tier = ("passes" if base and sig_ok and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                else "close to goal" if base and rs >= 0.8 else "below")
        if tier == "passes" and dd is not None and dd < SPEC["dd_guard"]:
            tier = "passes (soft drop)" if dd >= SPEC["dd_soft"] else "below (drop past -25%)"
        sc["tier_v33"] = tier if k in SPEC["sizes"] else f"reference ({tier})"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        book.dropna().rename("ret").to_csv(folder / f"batch194_{k}.csv", header=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch194", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 194: four-ETF day book at 2x size")
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_t", "beta", "dsr", "sharpe_before_costs", "halves_sharpe_excess",
            "checks", "tier_v33", "cost_text")
    print(json.dumps({x: res[x] for x in ("trials_after", "ledger_t_bar", "last_bar")}))
    for k, sc in res["results"].items():
        print(json.dumps({"name": k, **{x: sc.get(x) for x in keys}}, default=str))
        print("REGIMES " + json.dumps({"name": k, **{x: res["regimes"][k].get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")}}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Synthetic bars: the 1x reference equals batch 190's own book; batch 180's SPEC is restored; doubling both sizing
    numbers exactly doubles gross and cost when far below the cap."""
    import intraday_batch29 as B29
    base = {s: B27._fake_bars(60 + i, 250, 0.0) for i, s in enumerate(B190.SPEC["sleeves"])}
    mats = {s: B27.day_matrices(b) for s, b in base.items()}
    mats.update({x: B27.day_matrices(B29._lev_bars(base[s], 3.0)) for s, x in B190.SPEC["sleeves"].items()})
    idx = mats["SPY"]["days"]
    bps = {"UPRO": 1.06, "TQQQ": 0.83, "TECL": 2.127, "SOXL": 2.293}
    n0 = dict(B180.SPEC["noise"])
    g1, c1 = sized(mats, idx, bps, SPEC["reference"]["noise_day4_both_ref"])
    g0, c0, _ = B190.build(mats, idx, bps)
    assert B180.SPEC["noise"] == n0 and np.allclose(g1, g0) and np.allclose(c1, c0)
    gs, cs = sized(mats, idx, bps, {"vol_target_day": 0.0002, "max_w": 1.0})
    gd, cd = sized(mats, idx, bps, {"vol_target_day": 0.0004, "max_w": 2.0})
    assert np.allclose(gd, 2 * gs) and np.allclose(cd, 2 * cs) and abs(gs).sum() > 0 and B180.SPEC["noise"] == n0
    print("selftest ok")


if __name__ == "__main__":
    main()
