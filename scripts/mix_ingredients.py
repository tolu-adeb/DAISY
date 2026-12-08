"""Mix ingredients: every stored daily book series (stocks and futures) scored as a possible mix part (server, report
only, 0 trials).

Toluwani, Dec 7 2026: the search "should also know when to go back and pull something that could help when testing for
a mix". This report reads every <data>/research/books/*.csv that holds a daily "ret" column (batch books of both desks,
kept or closed; exam half-books and diagnostics left out), and from 2020-01-01 to the sample end reports for each:
Sharpe, return a year, worst drop, correlation with SPY, correlation with the anchor (the best clean book,
hungry_union20_short_x15_efit), and the series' mean
month during the anchor's 12 worst months (a part that earns in the anchor's bad months is a hedge). Nothing is selected
here; a mix built from this list is a hindsight trial registered on its own.

  cd ~/abg-next && .venv/bin/python scripts/mix_ingredients.py fingerprint | run | selftest   (or the batch runner)
Writes research/books/mix_ingredients.json and mix_ingredients.csv. Research, not advice.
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
import sample26 as S26  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"report": "mix_ingredients", "from": "2020-01-01", "sample_end": S26.SAMPLE_END, "anchor": "batch110_hungry_union20_short_x15_efit.csv",
        "skip_prefix": ["exam_", "mix_ingredients"], "skip_contains": ["_A.csv", "_B.csv", "_diag", "remainder"], "min_days": 250, "bad_months": 12,
        "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Mix ingredients fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def keep(name: str) -> bool:
    return name.endswith(".csv") and not any(name.startswith(p) for p in SPEC["skip_prefix"]) and not any(c in name for c in SPEC["skip_contains"])


def row(r: pd.Series, anchor: pd.Series, spy: pd.Series, bad: pd.Index) -> dict:
    j = pd.concat([r.rename("r"), anchor.rename("a"), spy.rename("s")], axis=1).dropna()
    mo = (1 + r).resample("ME").prod() - 1
    eq = (1 + r).cumprod()
    return {"days": int(len(r)), "sharpe": round(float(r.mean() / r.std() * np.sqrt(252)), 3) if r.std() > 0 else None,
            "ret_pa": round(float(eq.iloc[-1] ** (252 / len(r)) - 1), 4), "max_dd": round(float((eq / eq.cummax() - 1).min()), 4),
            "corr_anchor": round(float(j["r"].corr(j["a"])), 3) if len(j) > 100 else None,
            "corr_spy": round(float(j["r"].corr(j["s"])), 3) if len(j) > 100 else None,
            "mean_month_in_anchor_bad_months": round(float(mo.reindex(bad).mean()), 4) if mo.reindex(bad).notna().sum() >= 6 else None}


def selftest() -> None:
    assert keep("batch92_hungry_union20_short.csv") and not keep("exam_union_x_A.csv") and not keep("batch65_x_remainder_diag.csv")
    idx = pd.bdate_range("2020-01-01", periods=600)
    rng = np.random.default_rng(0)
    a = pd.Series(rng.normal(0.001, 0.01, len(idx)), index=idx)
    s = pd.Series(rng.normal(0.0004, 0.01, len(idx)), index=idx)
    am = (1 + a).resample("ME").prod() - 1
    bad = am.nsmallest(12).index
    r0 = row(-a, a, s, bad)
    assert r0["corr_anchor"] == -1.0 and r0["mean_month_in_anchor_bad_months"] > 0, r0
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/mix_ingredients.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Mix ingredients fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = data / "research" / "books"
    lo, hi = pd.Timestamp(SPEC["from"]), pd.Timestamp(SPEC["sample_end"])
    E = pd.read_pickle(data / "research" / S26.ETF / "alp_close.pkl").sort_index()
    spy = E["SPY"].pct_change(fill_method=None).loc[lo:hi]
    anchor = pd.read_csv(folder / SPEC["anchor"], index_col=0, parse_dates=True)["ret"].loc[lo:hi]
    am = (1 + anchor).resample("ME").prod() - 1
    bad = am.nsmallest(SPEC["bad_months"]).index
    rows, skipped = [], []
    for p in sorted(folder.glob("*.csv")):
        if not keep(p.name):
            continue
        try:
            x = pd.read_csv(p, index_col=0, parse_dates=True)
            if "ret" not in x.columns:
                skipped.append(p.name); continue
            r = x["ret"].astype(float).loc[lo:hi].dropna()
        except Exception:
            skipped.append(p.name); continue
        if len(r) < SPEC["min_days"]:
            continue
        rows.append({"series": p.stem, **row(r, anchor, spy, bad)})
    df = pd.DataFrame(rows).sort_values("corr_anchor")
    df.to_csv(folder / "mix_ingredients.csv", index=False)
    out = {"report": SPEC["report"], "fingerprint": fingerprint(), "series": int(len(df)), "skipped": skipped[:50],
           "anchor_bad_months": [str(d.date()) for d in bad]}
    (folder / "mix_ingredients.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out))
    cols = ["series", "sharpe", "ret_pa", "max_dd", "corr_anchor", "corr_spy", "mean_month_in_anchor_bad_months"]
    good = df[(df["sharpe"] >= 0.5)].sort_values("corr_anchor")
    print("LOWCORR " + good[cols].head(30).to_json(orient="records"))
    print("BADMONTH " + df.sort_values("mean_month_in_anchor_bad_months", ascending=False)[cols].head(20).to_json(orient="records"))


if __name__ == "__main__":
    main()
