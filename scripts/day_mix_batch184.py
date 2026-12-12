"""Batch 184 (docs/29, "Batch 184: the desk mix with the long-and-short day leg"), server runner, protocol v3.3. Registered first.

Toluwani's ten-batch run (Dec 12 2026), batch 3 of 10. The goal is the whole desk's Sharpe, not one book's. Batch 180's
noise_lev_both_short3x (the day rule with a plain intraday short side) passed with 23.2% a year, a beta of -0.07 and
the same Sharpe as the long-only live leg. blend_v29 (paper since Dec 5) is blend_v25a's parts plus the long-only
day leg in the house monthly inverse-vol blend. One trial:

  blend_v184        blend_v29's parts with the day leg swapped for batch 180's noise_lev_both_short3x (stored file
                    batch180_noise_lev_both_short3x.csv), same blend rule (sec_events_batch22 SPEC["blend"])
  blend_v29_ref     the same blend with batch 180's long-only reference day leg at measured spreads: report only

Parts as batch 29 stored them (SPY; tlt_month_end; rebal_flow_ls; late_filer20_short; unreg_sale20_short, the short
books at their original flat costs, not the per-stock spreads used since Dec 8: an untested gap, both mixes share it).
Window as the day legs: to 2025-06-30, scored from 2016-07-01. Usual tier; also the difference in since-2020 Sharpe
and both halves vs blend_v29_ref. Expectation, written first: a small rise (the new leg is less correlated with SPY
and the other parts), not a large one, since the blend scales each part by its volatility. Hindsight: the day leg is
itself a hindsight variant, so any pass is labelled "passes (hindsight)". Trials 1.

  cd ~/abg-next && .venv/bin/python scripts/day_mix_batch184.py fingerprint | run
  python scripts/day_mix_batch184.py selftest
Writes research/books/batch184.json and batch184_<name>.csv. Research, not advice.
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
SPEC = {
    "batch": "batch184", "protocol": "v3.3", "base": "blend_v29 (batch 29, 58ef1a8473e453a6)",
    "parts": {"tlt_month_end": "etf3_book_tlt_month_end.csv", "rebal_flow_ls": "flow5_book_rebal_flow_ls.csv",
              "late_filer20_short": "batch22_late_filer20_short.csv", "unreg_sale20_short": "batch24_unreg_sale20_short.csv"},
    "day_legs": {"blend_v184": "batch180_noise_lev_both_short3x.csv", "blend_v29_ref": "batch180_noise_lev_long_ref.csv"},
    "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01", "half_split": "2021-01-01",
    "reference": "blend_v29_ref", "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 576, "this_batch": 1, "alpha": 0.05},
}
NAMES = list(SPEC["day_legs"])


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 184 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def mixes(parts: pd.DataFrame, legs: dict, rf: pd.Series, rule: dict) -> dict:
    """The house blend of the shared parts plus one day leg each (columns named "day_leg")."""
    from etf_books_batch import blend
    out = {}
    for name, leg in legs.items():
        P = parts.assign(day_leg=leg.reindex(parts.index))
        P = P[P.notna().all(axis=1).cumsum() > 0]
        out[name] = blend(P, rf.reindex(P.index).fillna(0.0), rule)["ret"]
    return out


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/day_mix_batch184.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.config import Settings
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    from sec_events_batch22 import SPEC as B22S
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 184 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch184", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch184.json"
    if res_file.exists():
        sys.exit("batch 184 already ran; a rerun would be a new trial")
    need = [folder / f for f in list(SPEC["parts"].values()) + list(SPEC["day_legs"].values())] + [data / "research" / "dtb3.csv"]
    missing = [p.name for p in need if not p.exists()]
    if missing:
        sys.exit(f"missing: {missing}")
    prov = RG.provenance(Path(__file__), need, base=data)
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252

    def rd(f):
        return pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"].reindex(idx)
    parts = pd.DataFrame({"SPY": spy_ret, **{k: rd(f) for k, f in SPEC["parts"].items()}})
    legs = {k: rd(f) for k, f in SPEC["day_legs"].items()}
    books = mixes(parts, legs, rf, B22S["blend"])
    bar, n_tr = ledger_bar(), SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    sf, hs = pd.Timestamp(SPEC["score_from"]), pd.Timestamp(SPEC["half_split"])
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "day_leg_corr": {k: {p: round(float((legs[k] - rf).corr(parts[p] - rf)), 3) for p in parts} for k in legs},
           "results": {}, "regimes": {}, "provenance": prov}
    for k in NAMES:
        r = books[k][books[k].index >= sf].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_t": a.get("alpha_t"), "beta": a.get("beta"), "dsr": q.get("dsr")})
        e = r - rf.reindex(r.index).fillna(0.0)
        sc["halves_sharpe_excess"] = {"2016_07_2020_12": _sharpe(e[e.index < hs]), "2021_01_2025_06": _sharpe(e[e.index >= hs])}
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["hindsight"] = "day leg is a hindsight variant (batch 180)"
        sc["role"] = "reference, not a trial" if k == SPEC["reference"] else "trial"
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        books[k].dropna().rename("ret").to_csv(folder / f"batch184_{k}.csv", header=True)
    ref = res["results"][SPEC["reference"]]
    t = res["results"]["blend_v184"]
    t["vs_ref"] = {"recent_sharpe_diff": round((t["recent_wf_sharpe"] or 0) - (ref["recent_wf_sharpe"] or 0), 3),
                   "halves_higher": all((t["halves_sharpe_excess"][h] or -9) > (ref["halves_sharpe_excess"][h] or 9) for h in t["halves_sharpe_excess"])}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch184", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 184: blend_v29 with the long-and-short day leg")
    keys = ("role", "from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_t", "beta", "dsr", "halves_sharpe_excess", "checks", "tier_v33", "vs_ref")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "day_leg_corr")}))
    for k in NAMES:
        print(json.dumps({"name": k, **{x: res["results"][k].get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Synthetic parts: the two mixes differ only through the day leg; identical legs give identical mixes; a leg
    that is pure T-bills gets left out by the blend (flat for its window) rather than zeroing the mix."""
    from sec_events_batch22 import SPEC as B22S
    rng = np.random.default_rng(184)
    idx = pd.bdate_range("2016-01-04", periods=900)
    rf = pd.Series(0.0001, index=idx)
    parts = pd.DataFrame({c: rf + rng.normal(0.0003, 0.01, len(idx)) for c in ["SPY", "a", "b", "c", "d"]}, index=idx)
    leg = rf + rng.normal(0.0005, 0.008, len(idx))
    same = mixes(parts, {"x": leg, "y": leg.copy()}, rf, B22S["blend"])
    assert np.allclose(same["x"].dropna(), same["y"].dropna())
    diff = mixes(parts, {"x": leg, "y": rf + rng.normal(0.0005, 0.008, len(idx))}, rf, B22S["blend"])
    assert not np.allclose(diff["x"].dropna(), diff["y"].dropna())
    flat = mixes(parts, {"z": rf.copy()}, rf, B22S["blend"])["z"].dropna()
    assert len(flat) > 500 and flat.std() > 0, "a flat leg zeroed the mix"
    print(json.dumps({"rows": int(len(flat)), "sharpe_x": _sharpe(diff["x"] - rf)}))
    print("selftest ok")


if __name__ == "__main__":
    main()
