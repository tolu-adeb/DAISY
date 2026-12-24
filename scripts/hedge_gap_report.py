"""Hedge gap report: how far the average stock trailed SPY since 2020, and what tonight's SPY-hedged books look like once
that gap is taken out (server, report only, 0 trials; Dec 24 2026).

Why: every long book of the Dec 24 rounds (batches 212-246) is long stocks and short SPY. Since 2020 SPY, led by a few very
large names, has beaten the average stock, so such a book loses money even when its stock picks are average. Before any
retest is worth a trial, measure the gap and re-read the stored books with it removed.
Written before the run:
- Benchmarks, daily, equal weight, re-picked at each month end from data known then: POOL = every pool name passing the
  event engine's filters (close >= $2, 20-session median dollar volume >= $500k); TOP1000 and TOP500 = the most traded
  names with close >= $5 (liquid_round222.universe). Reported: return a year since 2020-01-02 for SPY and each benchmark,
  the gap to SPY, and the gap by calendar year.
- Attribution, for every stored daily series research/books/batch<212..246>_<book>.csv: OLS since 2020-01-02 of the book's
  return over T-bills on two factors, (POOL - SPY) and (TOP1000 - SPY). Reported: the two loadings, the intercept a year
  ("alpha after the size gap") and its plain OLS t (NOT the protocol's Newey-West alpha t, and not a grade).
- This is a diagnosis of stored results. It changes no rule and grades nothing. A book whose intercept looks good here has
  only earned a NEW registered, hindsight-labelled trial with a tradable hedge; nothing goes to paper from this report.
Expectation: POOL trails SPY by 5-10% a year and TOP1000 by 2-5%; most long books' intercepts move from clearly negative
to near zero; one or two (insider buys, residual momentum) may turn positive but with |t| under 2.

  cd ~/abg-next && .venv/bin/python scripts/hedge_gap_report.py fingerprint | run | selftest   (or the batch runner)
Writes research/books/hedge_gap_report.json. Research, not advice.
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
DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"report": "hedge_gap_report", "from": "2020-01-02", "batches": [212, 246], "pool_filter": {"min_price": 2.0, "min_dollar_volume": 5e5, "dv_window": 20},
        "tops": [1000, 500], "factors": ["pool_minus_spy", "top1000_minus_spy"], "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Hedge gap report fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ew_return(C: pd.DataFrame, members: dict) -> pd.Series:
    """Equal-weight daily return; the names picked on a month end are held from the next session to the next month end."""
    R = C.pct_change(fill_method=None)
    me = sorted(members)
    out = pd.Series(np.nan, index=C.index)
    for i, d in enumerate(me):
        nxt = me[i + 1] if i + 1 < len(me) else C.index[-1]
        days = C.index[(C.index > d) & (C.index <= nxt)]
        if len(days) and len(members[d]):
            out.loc[days] = R.loc[days, list(members[d])].mean(axis=1)
    return out


def ann(r: pd.Series) -> float:
    r = r.dropna()
    return float((1 + r).prod() ** (252 / len(r)) - 1) if len(r) else float("nan")


def attribute(y: pd.Series, X: pd.DataFrame) -> dict:
    """OLS of y on X with an intercept: loadings, intercept a year and its plain t."""
    df = pd.concat([y.rename("y"), X], axis=1).dropna()
    if len(df) < 250:
        return {"sessions": int(len(df)), "note": "not in data"}
    A = np.column_stack([np.ones(len(df)), df[X.columns].to_numpy()])
    b, *_ = np.linalg.lstsq(A, df["y"].to_numpy(), rcond=None)
    e = df["y"].to_numpy() - A @ b
    cov = (e @ e) / (len(df) - A.shape[1]) * np.linalg.inv(A.T @ A)
    return {"sessions": int(len(df)), "alpha_pa": round(float(b[0] * 252), 4), "alpha_t_plain": round(float(b[0] / np.sqrt(cov[0, 0])), 2),
            **{f"load_{c}": round(float(v), 3) for c, v in zip(X.columns, b[1:])}}


def selftest() -> None:
    idx = pd.bdate_range("2020-01-01", periods=600)
    rng = np.random.default_rng(3)
    f1, f2 = pd.Series(rng.normal(-0.0003, 0.006, 600), idx), pd.Series(rng.normal(-0.0001, 0.004, 600), idx)
    y = 0.0004 + 0.5 * f1 + 0.2 * f2 + pd.Series(rng.normal(0, 0.001, 600), idx)
    a = attribute(y, pd.DataFrame({"pool_minus_spy": f1, "top1000_minus_spy": f2}))
    assert abs(a["alpha_pa"] - 0.1008) < 0.02 and abs(a["load_pool_minus_spy"] - 0.5) < 0.03 and abs(a["load_top1000_minus_spy"] - 0.2) < 0.04, a
    assert attribute(y.iloc[:100], pd.DataFrame({"f": f1})).get("note") == "not in data"
    C = pd.DataFrame({"A": [10, 11, 12.1, 12.1], "B": [10, 10, 10, 20.0]}, index=pd.to_datetime(["2024-01-31", "2024-02-01", "2024-02-29", "2024-03-01"]))
    ew = ew_return(C, {pd.Timestamp("2024-01-31"): ["A"], pd.Timestamp("2024-02-29"): ["A", "B"]})
    assert np.isnan(ew.iloc[0]) and abs(ew.iloc[1] - 0.10) < 1e-12 and abs(ew.iloc[2] - 0.10) < 1e-12 and abs(ew.iloc[3] - 0.5) < 1e-12, ew
    assert abs(ann(pd.Series([0.01] * 252)) - (1.01 ** 252 - 1)) < 1e-9
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/hedge_gap_report.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered(), "report_only": True}))
        return
    sys.path.insert(0, str(ROOT))
    import liquid_round222 as L
    import round212 as R
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Hedge gap report fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    ctx = R.load(s, data)
    C, V, idx, rf, spy = ctx["C"], ctx["V"], ctx["idx"], ctx["rf"], ctx["spy_ret"]
    me = L.month_ends(idx)
    f = SPEC["pool_filter"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    pool = {d: list(C.columns[((C.loc[d] >= f["min_price"]) & (dv.loc[d] >= f["min_dollar_volume"])).to_numpy()]) for d in me}
    bench = {"pool": ew_return(C, pool)}
    for n in SPEC["tops"]:
        bench[f"top{n}"] = ew_return(C, {d: list(v) for d, v in L.universe(C, V, me, top=n).items()})
    start = pd.Timestamp(SPEC["from"])
    cut = lambda x: x[x.index >= start]
    out = {"report": SPEC["report"], "fingerprint": fingerprint(), "from": SPEC["from"], "to": str(idx[-1].date()),
           "return_pa": {"SPY": round(ann(cut(spy)), 4), **{k: round(ann(cut(v)), 4) for k, v in bench.items()}},
           "names_median": {"pool": int(np.median([len(v) for v in pool.values()]))}}
    out["gap_to_spy_pa"] = {k: round(out["return_pa"][k] - out["return_pa"]["SPY"], 4) for k in bench}
    out["gap_by_year"] = {k: {int(y): round(ann(v[v.index.year == y]) - ann(spy[spy.index.year == y]), 4) for y in range(start.year, idx[-1].year + 1)}
                          for k, v in bench.items()}
    X = pd.DataFrame({"pool_minus_spy": cut(bench["pool"] - spy), "top1000_minus_spy": cut(bench["top1000"] - spy)})
    books = {}
    lo, hi = SPEC["batches"]
    for p in sorted((data / "research" / "books").glob("batch2*_*.csv")):
        m = re.fullmatch(r"batch(\d+)_(.+)", p.stem)
        if not m or not (lo <= int(m.group(1)) <= hi):
            continue
        r = pd.read_csv(p, index_col=0, parse_dates=True)["ret"].astype(float)
        r = r[~r.index.duplicated()]
        books[f"{m.group(1)}_{m.group(2)}"] = attribute(cut(r - rf.reindex(r.index)), X)
    out["books"] = books
    (data / "research" / "books" / "hedge_gap_report.json").write_text(json.dumps(out, indent=1))
    print("BENCH " + json.dumps({k: out[k] for k in ("return_pa", "gap_to_spy_pa", "gap_by_year", "names_median")}))
    for k, v in books.items():
        print("BOOK " + json.dumps({"book": k, **v}))


if __name__ == "__main__":
    main()
