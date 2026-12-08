"""Drop anatomy: where the hedged union and Form D books lose (server, report only, 0 trials).

Batch 124 taught: batch 57's squeeze stand-aside lifts the union book's Sharpe (2.01 -> 2.10) but leaves its worst drop
where it was (x15 -18.2%, x2 -23.65%), so the worst drop is not the 2020-21 squeeze. Before another guard is designed,
this report says when and with what market the drops happen. For each stored series since 2020: the three deepest
non-overlapping drawdowns (peak, trough, recovery or "not recovered", depth, sessions), and over each peak-to-trough
window SPY's return, the pool's equal-weight return minus SPY's (eligible names: price >= $5, 63-session median dollar
volume >= $2m, as batch 57), and the book's monthly returns. No rule is chosen here; the next batch is designed from it.

  cd ~/abg-next && .venv/bin/python scripts/drop_anatomy.py fingerprint | run | selftest   (or the batch runner)
Writes research/books/drop_anatomy.json. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"report": "drop_anatomy", "from": "2020-01-02", "episodes": 3, "report_only": True, "trials_added": 0,
        "series": {"hungry_union20_short_x15_hfit": "batch118_hungry_union20_short_x15_hfit.csv",
                   "hungry_union20_short_x2_hfit": "batch118_hungry_union20_short_x2_hfit.csv",
                   "hungry_union20_short_x2_hfit_g63": "batch124_hungry_union20_short_x2_hfit_g63.csv",
                   "formd_fastburn20_short_x3_hfit": "batch122_formd_fastburn20_short_x3_hfit.csv",
                   "formd_hungry20_short_x2_hfit": "batch122_formd_hungry20_short_x2_hfit.csv",
                   "hungry_union20_short": "batch92_hungry_union20_short.csv"},
        "pool_filter": {"min_price": 5.0, "min_dollar_volume": 2e6, "dv_window": 63}}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Drop anatomy fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def episodes(r: pd.Series, n: int) -> list[dict]:
    """The n deepest non-overlapping drawdowns of the compounded series (peak = last high before the trough)."""
    eq = (1 + r.fillna(0.0)).cumprod()
    dd = eq / eq.cummax() - 1
    out, used = [], pd.Series(False, index=r.index)
    while len(out) < n:
        free = dd[~used]
        if free.empty or free.min() >= 0:
            break
        t = free.idxmin()
        pk = eq.loc[:t].idxmax()
        after = eq.loc[t:]
        rec = after[after >= eq.loc[pk]]
        end = rec.index[0] if len(rec) else None
        used.loc[pk:(end if end is not None else r.index[-1])] = True
        out.append({"peak": str(pk.date()), "trough": str(t.date()), "recovered": str(end.date()) if end is not None else "not recovered",
                    "depth": round(float(dd.loc[t]), 4), "sessions_down": int(len(eq.loc[pk:t]) - 1)})
    return out


def window_ret(x: pd.Series, a: str, b: str) -> float | None:
    w = x.loc[pd.Timestamp(a):pd.Timestamp(b)].iloc[1:]
    return round(float((1 + w.fillna(0.0)).prod() - 1), 4) if len(w) else None


def selftest() -> None:
    idx = pd.bdate_range("2020-01-01", periods=12)
    r = pd.Series([0.1, -0.2, -0.1, 0.5, 0.0, -0.05, 0.1, -0.3, 0.0, 0.6, 0.0, 0.0], index=idx)
    e = episodes(r, 3)
    assert e[0]["peak"] == str(idx[6].date()) and e[0]["trough"] == str(idx[7].date()) and abs(e[0]["depth"] + 0.3) < 1e-9
    assert e[1]["peak"] == str(idx[0].date()) and e[1]["trough"] == str(idx[2].date()) and e[1]["recovered"] == str(idx[3].date())
    assert len(e) == 3 and e[2]["depth"] == -0.05
    assert window_ret(r, str(idx[0].date()), str(idx[2].date())) == round(0.8 * 0.9 - 1, 4)
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/drop_anatomy.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered()}))
        return
    sys.path.insert(0, str(ROOT))
    import sample26 as S26
    from abg.config import Settings
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Drop anatomy fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = data / "research" / "books"
    clean = data / "research" / S26.POOL
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    spy = pd.read_pickle(data / "research" / S26.ETF / "alp_close.pkl").sort_index().reindex(C.index).ffill()["SPY"]
    g = SPEC["pool_filter"]
    dv = (C * V).rolling(g["dv_window"], min_periods=g["dv_window"]).median()
    elig = (C >= g["min_price"]) & (dv >= g["min_dollar_volume"])
    ew = C.pct_change(fill_method=None).where(elig.shift(1, fill_value=False)).mean(axis=1)
    spy_r = spy.pct_change(fill_method=None)
    res = {"report": SPEC["report"], "fingerprint": fingerprint(), "books": {}, "missing": []}
    for k, f in SPEC["series"].items():
        p = folder / f
        if not p.exists():
            res["missing"].append(f)
            continue
        r = pd.read_csv(p, index_col=0, parse_dates=True)["ret"].astype(float).loc[SPEC["from"]:].dropna()
        eps = episodes(r, SPEC["episodes"])
        for e in eps:
            e["spy"] = window_ret(spy_r, e["peak"], e["trough"])
            e["pool_minus_spy"] = None if e["spy"] is None else round(window_ret(ew, e["peak"], e["trough"]) - e["spy"], 4)
            w = r.loc[pd.Timestamp(e["peak"]):pd.Timestamp(e["trough"])].iloc[1:]
            e["book_months"] = {str(m.date())[:7]: round(float(v), 4) for m, v in ((1 + w).resample("ME").prod() - 1).items()}
        res["books"][k] = eps
        print("BOOK " + json.dumps({"name": k, "episodes": eps}))
    (folder / "drop_anatomy.json").write_text(json.dumps(res, indent=1))
    print("MISSING " + json.dumps(res["missing"]))


if __name__ == "__main__":
    main()
