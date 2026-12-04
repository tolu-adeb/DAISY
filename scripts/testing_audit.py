"""Numbers and chart for docs/30-testing-audit.md (Dec 4 2026). No market data: every number here comes from the
ledger figures recorded in docs/29, standard formulas, or clearly labelled simulations. Research, not advice.

  python scripts/testing_audit.py [out_dir]      # writes testing_audit.json and testing-audit.png
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np

N = NormalDist()
SEED = 20261204


def bonferroni_bar(trials: int, alpha: float = 0.05) -> float:
    return N.inv_cdf(1 - alpha / (2 * trials))


def se_sharpe(s: float, years: float) -> float:
    return math.sqrt((1 + s * s / 2) / years)


def years_to_separate(s1: float, s2: float, rho: float, z: float = 1.96) -> float:
    """Years of daily data for a Sharpe difference s1 - s2 to be z standard errors (Jobson-Korkie / Memmel)."""
    v = 2 - 2 * rho + 0.5 * (s1 ** 2 + s2 ** 2 - 2 * s1 * s2 * rho ** 2)
    return z * z * v / (s1 - s2) ** 2


def kish(w: np.ndarray) -> float:
    return float(w.sum() ** 2 / (w ** 2).sum())


def books_needed(s: float, rho: float, goal: float = 1.2) -> float | None:
    # combined Sharpe of n equal-risk books, each Sharpe s, pairwise correlation rho: s * sqrt(n / (1 + (n-1) rho))
    den = s * s - goal * goal * rho
    if den <= 0:
        return None
    return goal * goal * (1 - rho) / den


def winners_curse(n_trials: int, years_in: float, years_out: float, reps: int, rng) -> dict:
    """Simulated: n_trials strategies with true Sharpe 0; pick the best in-sample, read it out of sample."""
    ins = rng.normal(0, 1 / math.sqrt(years_in), size=(reps, n_trials))
    best = ins.max(axis=1)
    outs = rng.normal(0, 1 / math.sqrt(years_out), size=reps)
    return {"best_in_sample_median": float(np.median(best)), "best_in_sample_p90": float(np.percentile(best, 90)),
            "out_of_sample_median": float(np.median(outs)), "best": best, "out": outs}


def block_boot_median(x: np.ndarray, rng, paths=2000, block=21, days=1260) -> float:
    nb = math.ceil(days / block)
    ix = (rng.integers(0, len(x) - block, size=(paths, nb))[:, :, None] + np.arange(block)).reshape(paths, -1)[:, :days]
    p = x[ix]
    return float(np.median(p.mean(axis=1) / p.std(axis=1) * math.sqrt(252)))


def main() -> None:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    res: dict = {}

    # 1. ledger bar and the Sharpe it asks for
    res["ledger_bar"] = {n: round(bonferroni_bar(n), 3) for n in (41, 103, 166, 174, 300, 500, 1000)}
    bar174 = bonferroni_bar(174)
    res["sharpe_needed_for_bar_174"] = {y: round(bar174 / math.sqrt(y), 2) for y in (1.4, 5, 7.3, 10, 22, 32.8)}
    # SPY-like books nearly clear a "beats cash" t bar on long windows (docs/29 numbers)
    res["blend_v6_gap_to_spy"] = {"back_test": round(1.293 - 0.625, 3), "holdout": round(-0.132 - 0.728, 3)}
    res["t_from_beta_alone"] = {
        "SPY 1994-2026, Sharpe 0.506 over 32.8 y": round(0.506 * math.sqrt(32.8), 2),
        "SPY 2003-08..2025-06, Sharpe 0.551 over 21.9 y": round(0.551 * math.sqrt(21.9), 2),
        "blend_flow_long 1.065 over 21.9 y (recorded t 4.98)": round(1.065 * math.sqrt(21.9), 2),
    }

    # 2. the 17-month holdout: odds of clearing the 0.65 mark
    T = 17 / 12
    res["holdout_pass_odds"] = {s: round(1 - N.cdf((0.65 - s) / se_sharpe(s, T)), 3) for s in (0.0, 0.3, 0.6, 0.9, 1.2)}
    res["holdout_se_at_0"] = round(se_sharpe(0, T), 3)

    # 3. years to tell a strategy from SPY (Sharpe 0.6), z = 1.96
    res["years_vs_spy_0_6"] = {f"S={s} rho={r}": round(years_to_separate(s, 0.6, r), 1)
                               for s in (0.8, 1.0, 1.2, 1.5) for r in (0.0, 0.5, 0.8)}
    res["years_vs_zero"] = {s: round((1.96 / s) ** 2 * (1 + s * s / 2), 1) for s in (0.5, 0.8, 1.0, 1.2)}

    # 4. recency weights: effective sample size
    for name, start in (("1993_on", 1993.1), ("2006_on", 2006.0)):
        yrs = np.arange(start, 2026.92, 1 / 252)
        w = np.where(yrs >= 2024, 3.0, np.where(yrs >= 2020, 2.0, 1.0))
        res[f"recency_{name}"] = {"calendar_years": round(len(yrs) / 252, 1), "effective_years": round(kish(w) / 252, 1),
                                  "share_of_weight_2020_on": round(float(w[yrs >= 2020].sum() / w.sum()), 3),
                                  "share_of_weight_2024_on": round(float(w[yrs >= 2024].sum() / w.sum()), 3),
                                  "share_of_days_2024_on": round(float((yrs >= 2024).mean()), 3)}

    # 5. winner's curse, simulated (true Sharpe 0 everywhere)
    wc = {}
    for n in (10, 50, 166):
        r = winners_curse(n, 7.3, 17 / 12, 20000, rng)
        wc[n] = {k: round(v, 3) for k, v in r.items() if not isinstance(v, np.ndarray)}
        if n == 166:
            curse = r
    res["winners_curse_7_3y_in_1_4y_out"] = wc

    # 6. Monte Carlo gate echoes the in-sample Sharpe (simulated decayed edge)
    d = 252
    a = rng.standard_t(5, size=15 * d) / math.sqrt(5 / 3) * 0.01 + 1.2 * 0.01 / math.sqrt(252)   # Sharpe ~1.2, 15 y
    b = rng.standard_t(5, size=7 * d) / math.sqrt(5 / 3) * 0.01                                  # edge gone, 7 y
    hist = np.concatenate([a, b])
    sh = lambda x: float(x.mean() / x.std() * math.sqrt(252))
    res["montecarlo_echo"] = {"in_sample_sharpe_22y": round(sh(hist), 3), "bootstrap_median_5y": round(block_boot_median(hist, rng), 3),
                              "last_7y_sharpe": round(sh(b), 3), "true_sharpe_now": 0.0,
                              "note": "true Sharpe 1.2 for 15 years, then 0 for 7 years; one simulated history"}

    # 7. how many books 1.2 needs
    res["books_needed_for_1_2"] = {f"s={s} rho={r}": (None if books_needed(s, r) is None else round(books_needed(s, r), 1))
                                   for s in (0.3, 0.4, 0.5, 0.6) for r in (0.0, 0.1, 0.2)}

    (out_dir / "testing_audit.json").write_text(json.dumps(res, indent=1, default=str))
    chart(out_dir / "testing-audit.png", res, curse)
    print(json.dumps(res, indent=1, default=str))


def chart(path: Path, res: dict, curse: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    blue, orange, aqua, yellow, violet, red = "#257de0", "#f47230", "#00b894", "#f2a600", "#6a4ce2", "#ec4647"
    ink, ink2, grid = "#191919", "#666666", "#e6e6e6"
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": grid, "axes.labelcolor": ink2, "xtick.color": ink2,
                         "ytick.color": ink2, "axes.spines.top": False, "axes.spines.right": False})
    fig, ax = plt.subplots(2, 2, figsize=(14, 10))
    fig.suptitle("How we test strategies: four things the audit found", fontsize=15, color=ink, x=0.02, ha="left")

    # A: years needed to tell a strategy from SPY
    a = ax[0, 0]
    S = np.linspace(0.75, 1.8, 100)
    for rho, c in ((0.0, blue), (0.5, orange), (0.8, aqua)):
        a.plot(S, [years_to_separate(s, 0.6, rho) for s in S], color=c, lw=2, label=f"correlation with SPY {rho}")
    for y, lab in ((17 / 12, "the holdout (17 months)"), (1.0, "1 year of paper"), (7.3, "batch 6 search window")):
        a.axhline(y, color=ink2, lw=1, ls=":")
        a.text(0.76, y * 1.06, lab, ha="left", color=ink2, fontsize=9)
    a.axvline(1.2, color=red, lw=1)
    a.text(1.21, 60, "goal 1.2", color=red, fontsize=9)
    a.set_yscale("log"); a.set_ylim(0.5, 100)
    a.set_xlabel("true Sharpe of the strategy"); a.set_ylabel("years of data needed (log scale)")
    a.set_title("A. Years needed to tell a strategy from SPY (Sharpe 0.6)", loc="left", color=ink)
    a.legend(frameon=False, loc="upper right", bbox_to_anchor=(1, 0.93)); a.grid(color=grid, lw=0.6)

    # B: winner's curse, simulated
    b = ax[0, 1]
    bins = np.linspace(-2.5, 2.5, 60)
    b.hist(curse["best"], bins=bins, color=orange, alpha=0.85, label="best of 166 back-tests (7.3 years)")
    b.hist(curse["out"], bins=bins, color=blue, alpha=0.6, label="the same pick on 17 unseen months")
    b.axvline(0.668, color=ink, lw=1.2); b.annotate("blend_v6 minus SPY\nback-test +0.67", xy=(0.668, b.get_ylim()[1] * 0.45), xytext=(1.45, b.get_ylim()[1] * 0.55), fontsize=9, color=ink, arrowprops={"arrowstyle": "->", "color": ink})
    b.axvline(-0.86, color=ink, lw=1.2, ls="--"); b.text(-0.83, b.get_ylim()[1] * 0.45, "blend_v6 minus SPY\nholdout -0.86", fontsize=9, color=ink)
    b.set_title("B. SIMULATED: 166 strategies with no edge at all", loc="left", color=ink)
    b.set_xlabel("Sharpe above the benchmark (real lines: Sharpe gap to SPY, docs/29)"); b.set_ylabel("simulated runs")
    b.legend(frameon=True, facecolor="white", edgecolor="white", framealpha=1, loc="upper left"); b.grid(color=grid, lw=0.6)

    # C: Monte Carlo echo
    c = ax[1, 0]
    m = res["montecarlo_echo"]
    labels = ["back-test\n(22 years)", "Monte Carlo gate:\nmedian 5-year path", "last 7 years\nof the back-test", "true Sharpe today\n(by construction)"]
    vals = [m["in_sample_sharpe_22y"], m["bootstrap_median_5y"], m["last_7y_sharpe"], m["true_sharpe_now"]]
    cols = [blue, blue, aqua, aqua]
    bars = c.bar(labels, vals, color=cols, width=0.55)
    for r_, v in zip(bars, vals):
        c.text(r_.get_x() + r_.get_width() / 2, v + (0.03 if v >= 0 else -0.09), f"{v:.2f}", ha="center", color=ink)
    c.axhline(0, color=ink2, lw=0.8)
    c.set_ylim(min(vals) - 0.25, max(vals) + 0.3)
    c.set_title("C. SIMULATED: the Monte Carlo repeats the back-test, even after the edge died", loc="left", color=ink)
    c.set_ylabel("Sharpe"); c.grid(axis="y", color=grid, lw=0.6)

    # D: ranked changes (judgment, not computed)
    d = ax[1, 1]
    recs = [("Test the edge over SPY, not over cash", 9, "low"), ("Point-in-time paper log", 9, "medium"),
            ("Swap the Monte Carlo gate for a haircut", 7, "low"), ("Pin code + data in the fingerprint", 7, "low-medium"),
            ("New data, not more calendar tricks", 8, "high"), ("Clean the stock pool + delistings", 6, "medium"),
            ("Costs x2 / x3 stress on every candidate", 6, "low"), ("Recency weights out of the pass mark", 5, "low"),
            ("Count every look in the ledger", 5, "low-medium"), ("Gate on unrounded numbers", 4, "low")]
    y = np.arange(len(recs))[::-1]
    d.barh(y, [r[1] for r in recs], color=["#cfc6f7" if i < 4 else "#bcd8f7" for i in range(len(recs))], height=0.6)
    d.set_axisbelow(True)
    for yi, (i, (lab, imp, eff)) in zip(y, enumerate(recs)):
        d.text(0.15, yi, f"{i + 1}. {lab}", va="center", color=ink, fontsize=9)
        d.text(imp + 0.1, yi, f"effort {eff}", va="center", color=ink2, fontsize=8.5)
    d.set_yticks([]); d.set_xlim(0, 11.5)
    d.set_xlabel("expected impact on trustworthy results (0-10, judgment)")
    d.set_title("D. Ranked changes (judgment; top four shaded violet)", loc="left", color=ink)
    d.grid(axis="x", color=grid, lw=0.6)

    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(path, dpi=130, facecolor="white")


if __name__ == "__main__":
    main()
