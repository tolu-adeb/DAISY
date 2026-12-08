"""Batch 112: the 2.0 short book plus the futures morning rules as a margin overlay (server, protocol v3.3 rules, v3.4
sample, auto queue, stocks turn). Registered first; two trials, ledger 484 -> 486. HINDSIGHT (parts chosen from
results; never a clean pass).

Mix ingredients report (Dec 8 2026): the anchor hungry_union20_short_x15_efit (2.02) has its worst months in sharp
rising months (squeezes), so its best partners earn in rising markets without tracking it. The futures morning rules have
near-zero correlation with the anchor and SPY and earn in its bad months; the NQ 50-day trend filter earns in those
months too but tracks equities. Futures need margin, not cash, so they ride on the same capital as an overlay: the mix
return each day is the anchor's return plus w times each futures book's excess return (over T-bills). Two pre-set mixes:
  mix_v112a   anchor + 0.5 x fut_morning_scale_in + 0.5 x fut_first60_follow
  mix_v112b   mix_v112a + 0.5 x fut_trend_50d
Parts are the stored daily series (research/books, net of costs, rf included); nothing is re-weighted. The overlay pays
no extra cost beyond what each part already pays. Days a futures part has no row count as flat for that part.
References (0 trials): the anchor and each part alone.
Expectations, written first: parts are about uncorrelated, so a: 2.10-2.40, 52-60%/yr, drop -15% to -20%; b: 2.00-2.35,
55-65%/yr, drop -16% to -22%. About 3.8-4.5% a month; neither reaches 10% a month.

  cd ~/abg-next && .venv/bin/python scripts/cross_mix_batch112.py fingerprint | run | selftest   (or the batch runner; no fetch)
Writes research/books/batch112.json and batch112_<series>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
ANCHOR = "hungry_union20_short_x15_efit"
SPEC = {
    "batch": "batch112", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "etf": S26.ETF,
    "stored": {ANCHOR: "batch110_hungry_union20_short_x15_efit.csv", "fut_morning_scale_in": "batch109_fut_morning_scale_in.csv",
               "fut_first60_follow": "batch84_fut_first60_follow.csv", "fut_trend_50d": "batch68_fut_trend_50d.csv"},
    "mixes": {"mix_v112a": {"fut_morning_scale_in": 0.5, "fut_first60_follow": 0.5},
              "mix_v112b": {"fut_morning_scale_in": 0.5, "fut_first60_follow": 0.5, "fut_trend_50d": 0.5}},
    "hindsight": ["mix_v112a", "mix_v112b"], "monthly_lines": {"realistic": 0.10, "stretch": 0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2020-01-02",
    "ledger": {"before": 484, "this_batch": 2, "alpha": 0.05},
}


def overlay_mix(anchor: pd.Series, parts: dict[str, pd.Series], w: dict[str, float], rf: pd.Series) -> pd.Series:
    """Anchor return plus w x each part's excess return; a part's missing day counts as flat (excess 0)."""
    out = anchor.copy()
    for k, wk in w.items():
        out = out + wk * (parts[k] - rf).reindex(anchor.index).fillna(0.0)
    return out


def selftest() -> None:
    idx = pd.bdate_range("2021-01-01", periods=5)
    a = pd.Series([0.01, -0.01, 0.0, 0.02, 0.0], index=idx)
    rf = pd.Series(0.0001, index=idx)
    p = pd.Series([0.0101, 0.0001], index=idx[:2])
    m = overlay_mix(a, {"x": p}, {"x": 0.5}, rf)
    assert abs(m.iloc[0] - 0.015) < 1e-12 and abs(m.iloc[1] - (-0.01)) < 1e-12 and (m.iloc[2:] == a.iloc[2:]).all()
    assert set(SPEC["mixes"]["mix_v112b"]) > set(SPEC["mixes"]["mix_v112a"]) and set(SPEC["hindsight"]) == set(SPEC["mixes"])
    print("selftest ok")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 112 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/cross_mix_batch112.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 112 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch112", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch112.json"
    if res_file.exists():
        sys.exit("batch 112 already ran; a rerun would be a new trial. Register a new batch instead")
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    need = [etf_file, data / "research" / "dtb3.csv"] + [folder / v for v in SPEC["stored"].values()]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    prov = RG.provenance(Path(__file__), need, base=data)
    end = pd.Timestamp(S26.SAMPLE_END)
    parts = {k: pd.read_csv(folder / v, index_col=0, parse_dates=True)["ret"].astype(float) for k, v in SPEC["stored"].items()}
    anchor = parts[ANCHOR]
    anchor = anchor[anchor.index <= end]
    idx = anchor.index
    EC = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy_ret = EC["SPY"].pct_change(fill_method=None)
    coverage = {k: {"first": str(v.index.min().date()), "last": str(v.index.max().date()), "days_in_anchor": int(v.reindex(idx).notna().sum())} for k, v in parts.items()}
    mixes = {k: overlay_mix(anchor, parts, w, rf) for k, w in SPEC["mixes"].items()}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "coverage": coverage, "results": {}, "references": {}, "regimes": {}}
    rec = pd.DataFrame({k: v.reindex(idx) for k, v in parts.items()}).loc["2020-01-01":]
    res["part_corr_recent"] = rec.corr().round(2).to_dict()

    def score_one(k: str, r: pd.Series, trial: bool) -> dict:
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"alpha_t": a.get("alpha_t"), "beta": a.get("beta"), "dsr": q.get("dsr")})
        mo = (1 + r).resample("ME").prod() - 1
        sc["month_mean_recent"], sc["month_median_recent"] = round(float(mo.mean()), 4), round(float(mo.median()), 4)
        sc["monthly_10pct"], sc["monthly_1p2x"] = bool(mo.mean() >= SPEC["monthly_lines"]["realistic"]), bool(mo.mean() >= SPEC["monthly_lines"]["stretch"])
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"]
        rs = sc["recent_wf_sharpe"] or -9
        tier = "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below"
        sc["tier_v33"] = tier + (" (hindsight)" if trial else " (reference, no trial)")
        sc["hindsight"] = True
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        return sc

    for k, r in mixes.items():
        res["results"][k] = score_one(k, r, True)
    for k, r in parts.items():
        res["references"][k] = score_one(k, r.reindex(idx), False)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in mixes.items():
        v.dropna().rename("ret").to_csv(folder / f"batch112_{k}.csv", header=True)
    row = RG.record(name="batch112", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 112: union 1.5x all-history-hedged short + futures morning rules (and NQ trend) as a margin overlay (hindsight); sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "coverage")}))
    print("PARTCORR " + json.dumps(res["part_corr_recent"]))
    keys = ("recent_wf_sharpe", "recent_wf_se", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "recent_max_dd", "crash_dd", "alpha_t", "beta", "dsr",
            "checks", "tier_v33", "near_stretch", "stretch_2_0", "month_mean_recent", "month_median_recent", "monthly_10pct", "monthly_1p2x")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    for k, v in res["references"].items():
        print("REFERENCE " + json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "robust")} for k, v in res["regimes"].items()}, default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
