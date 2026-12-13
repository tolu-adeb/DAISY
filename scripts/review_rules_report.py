"""Before-and-after report for two rule changes from the adopted day-desk review (docs/29, "Review rules report"),
server, report only, 0 trials. Toluwani "adopt all" (Dec 12 2026); a rule changes only after he sees this and says yes.

Change 3, drawdown range: the -20% guard reads one historical path. For every stored book series
(research/books/batch*_<book>.csv, column ret) this draws 500 stationary block-bootstrap paths of its 2020-on daily
excess return (mean block 21 sessions, same length, the period's average T-bill added back) and reports the median and
95th-percentile worst drop beside the historical one. Proposed rule, written first: a full pass also needs a bootstrap
median worst drop no deeper than -20% and a 95th percentile no deeper than -30% (the soft band moves with them: -25% /
-35%).

Change 6, size-neutral regime check: today a window counts as positive when its compounded excess return is above zero,
and |down-month beta to SPY| must be <= 0.3. Both move with size (compounding drag; beta scales with leverage), so the
same trades at 2x can fail. Proposed, written first: a window is positive when its mean daily excess is above zero, and
the down-month test uses correlation (beta x SPY vol / book vol) <= 0.3. Shares 75% / 60% unchanged. The report scores
every book old and new, and again at 2x, to show the new test gives the same answer at both sizes.

  cd ~/abg-next && .venv/bin/python scripts/review_rules_report.py fingerprint | run
  python scripts/review_rules_report.py selftest
Writes research/books/review_rules_report.json and .csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import laptop_regimes as LR  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"report": "review_rules_report", "from": "2020-01-02", "paths": 500, "block": 21, "seed": 7,
        "dd_rule": {"median_min": -0.20, "p95_min": -0.30, "soft_median_min": -0.25, "soft_p95_min": -0.35},
        "regime_new": {"window_sign": "mean daily excess", "down_test": "correlation", "max_abs_down_corr": 0.3}, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Review rules fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def worst_drop(paths: np.ndarray) -> np.ndarray:
    """Worst drop of each row of daily returns."""
    eq = np.cumprod(1 + paths, axis=1)
    return (eq / np.maximum.accumulate(eq, axis=1) - 1).min(axis=1)


def boot(ex: np.ndarray, rf_mean: float, n: int, block: int, rng) -> np.ndarray:
    """Stationary block bootstrap (geometric blocks, mean length `block`) of excess returns, rf_mean added back."""
    T = len(ex)
    out = np.empty((n, T))
    for i in range(n):
        idx, t = np.empty(T, dtype=int), 0
        while t < T:
            s, L = rng.integers(T), rng.geometric(1 / block)
            seg = (np.arange(s, s + L) % T)[: T - t]
            idx[t:t + len(seg)] = seg
            t += len(seg)
        out[i] = ex[idx] + rf_mean
    return out


def regime_new(r: pd.Series, rf: pd.Series, spy: pd.Series) -> dict:
    r = r.dropna()
    ex = r - rf.reindex(r.index).fillna(0.0)
    win = {}
    for kind, d in (("stress", LR.STRESS), ("calm", LR.CALM)):
        for k, (a, b) in d.items():
            x = ex[(ex.index >= a) & (ex.index <= b)]
            if len(x) >= LR.RULE["min_days"]:
                win[k] = {"kind": kind, "mean": float(x.mean())}
    if not win:
        return {"note": "not in data"}
    pos = [v["mean"] > 0 for v in win.values()]
    spos = [v["mean"] > 0 for v in win.values() if v["kind"] == "stress"]
    m = pd.DataFrame({"b": ex, "s": spy.reindex(ex.index) - rf.reindex(ex.index).fillna(0.0)}).resample("ME").sum(min_count=10).dropna()
    dn = m[m["s"] < 0]
    corr = float(dn["b"].corr(dn["s"])) if len(dn) >= 12 and dn["b"].std() > 0 else None
    out = {"pos_share": round(float(np.mean(pos)), 2), "stress_pos_share": round(float(np.mean(spos)), 2) if spos else None,
           "down_corr": None if corr is None else round(corr, 2)}
    out["robust"] = bool(out["pos_share"] >= LR.RULE["pos_share"] and (out["stress_pos_share"] or 0) >= LR.RULE["stress_pos_share"]
                         and corr is not None and abs(corr) <= SPEC["regime_new"]["max_abs_down_corr"])
    return out


def dd_tier(hist: float, med: float, p95: float) -> str:
    d = SPEC["dd_rule"]
    if hist >= -0.20 and med >= d["median_min"] and p95 >= d["p95_min"]:
        return "inside"
    if hist >= -0.25 and med >= d["soft_median_min"] and p95 >= d["soft_p95_min"]:
        return "soft"
    return "outside"


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/review_rules_report.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered(), "report_only": True, "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    from abg.stocks.store import BarStore
    from overlay_test import tbill
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Review rules fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.assert_not_run(name="review_rules_report", spec_fingerprint=fingerprint())
    folder = data / "research" / "books"
    files = sorted(f for f in folder.glob("batch*_*.csv") if not f.name.endswith(".grade.csv"))
    prov = RG.provenance(Path(__file__), [data / "research" / "dtb3.csv"], base=data)
    spy_c = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy_c.pct_change(fill_method=None)
    rf_all = tbill(data / "research" / "dtb3.csv").reindex(spy.index).ffill().fillna(0.0) / 252
    rng = np.random.default_rng(SPEC["seed"])
    rows = []
    for f in files:
        try:
            r = pd.read_csv(f, index_col=0, parse_dates=True).iloc[:, 0].astype(float).dropna()
        except Exception:                                       # noqa: BLE001  unreadable file: listed, skipped
            rows.append({"file": f.name, "error": "unreadable"})
            continue
        r = r[~r.index.duplicated()]
        rf = rf_all.reindex(r.index).ffill().fillna(0.0)
        rr = r[r.index >= pd.Timestamp(SPEC["from"])]
        if len(rr) < 250:
            rows.append({"file": f.name, "error": "under 250 sessions since 2020"})
            continue
        ex = (rr - rf.reindex(rr.index)).to_numpy()
        hist = float(worst_drop(rr.to_numpy()[None, :])[0])
        bd = worst_drop(boot(ex, float(rf.reindex(rr.index).mean()), SPEC["paths"], SPEC["block"], rng))
        med, p95 = float(np.median(bd)), float(np.percentile(bd, 5))
        old1, new1 = LR.regime_score(r, rf, spy), regime_new(r, rf, spy)
        r2 = rf + 2 * (r - rf)
        old2, new2 = LR.regime_score(r2, rf, spy), regime_new(r2, rf, spy)
        rows.append({"file": f.name, "sessions_2020_on": len(rr), "dd_hist": round(hist, 4), "dd_boot_median": round(med, 4), "dd_boot_p95": round(p95, 4),
                     "dd_old": "inside" if hist >= -0.20 else "soft" if hist >= -0.25 else "outside", "dd_new": dd_tier(hist, med, p95),
                     "regime_old_1x": old1.get("robust"), "regime_old_2x": old2.get("robust"), "regime_new_1x": new1.get("robust"), "regime_new_2x": new2.get("robust"),
                     "down_beta_1x": old1.get("down_beta"), "down_corr_1x": new1.get("down_corr")})
    df = pd.DataFrame(rows)
    ok = df[df.get("error").isna()] if "error" in df else df
    summ = {"books": int(len(ok)), "skipped": int(len(df) - len(ok)),
            "dd_moves": ok.groupby(["dd_old", "dd_new"]).size().rename("n").reset_index().to_dict("records"),
            "regime_old_size_flips": int((ok["regime_old_1x"] != ok["regime_old_2x"]).sum()),
            "regime_new_size_flips": int((ok["regime_new_1x"] != ok["regime_new_2x"]).sum()),
            "regime_old_vs_new_1x": ok.groupby(["regime_old_1x", "regime_new_1x"]).size().rename("n").reset_index().to_dict("records"),
            "median_gap_p95_vs_hist": round(float((ok["dd_boot_p95"] - ok["dd_hist"]).median()), 4)}
    res_file = folder / "review_rules_report.json"
    res_file.write_text(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "summary": summ, "provenance": prov}, default=str, indent=1))
    df.to_csv(folder / "review_rules_report.csv", index=False)
    row = RG.record(name="review_rules_report", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=0, where="server",
                    provenance=prov, result_file=res_file, note="docs/29 review rules report: bootstrap drawdown + size-neutral regime (before/after)")
    print("SUMMARY " + json.dumps(summ, default=str))
    keep = [x for x in ("noise_day4_both", "noise_lev_both_short3x", "smallaud", "hungry_union", "mix_v15", "blend_v29", "formd20_short") ]
    sel = ok[ok["file"].str.contains("|".join(keep))]
    print("SELECTED " + sel.to_json(orient="records"))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Bootstrap keeps the mean and length; worst drop is right; the new regime test gives the same answer at 1x and 2x
    while the old one can flip."""
    rng = np.random.default_rng(1)
    ex = rng.normal(0.0004, 0.01, 1500)
    b = boot(ex, 0.0001, 200, 21, rng)
    assert b.shape == (200, 1500) and abs(b.mean() - (ex.mean() + 0.0001)) < 2e-4
    assert abs(worst_drop(np.array([[0.1, -0.5, 0.2]]))[0] + 0.5) < 1e-12
    idx = pd.bdate_range("2016-01-04", "2023-12-29")
    spy = pd.Series(rng.normal(0.0004, 0.012, len(idx)), idx)
    rf = pd.Series(0.00005, idx)
    r = rf + pd.Series(rng.normal(0.0006, 0.01, len(idx)), idx) - 0.5 * (spy - spy.mean())
    for k in (1, 2, 3):
        rk = rf + k * (r - rf)
        n = regime_new(rk, rf, spy)
        assert n["robust"] == regime_new(r, rf, spy)["robust"] and n["down_corr"] == regime_new(r, rf, spy)["down_corr"]
    assert dd_tier(-0.15, -0.16, -0.28) == "inside" and dd_tier(-0.15, -0.16, -0.32) == "soft" and dd_tier(-0.22, -0.3, -0.4) == "outside"
    print("selftest ok")


if __name__ == "__main__":
    main()
