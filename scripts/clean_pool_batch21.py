"""Batch 21 (docs/29, "Batch 21: stock tests on the clean pool"), server, protocol v3.2. Registered before it runs.

Reruns every test that used the wide stock pool, rules unchanged, on the clean pool from scripts/clean_pool.py build
(companies only, delisting losses, 2016 bars joined):
  stock batch 4    resid_rev_weekly, resid_mom_monthly, bab_ls and blend_all_cands, window as batch 4 (2018-06 bars on)
  stock batch 6    resid_rev_weekly_x, resid_mom_monthly_x and the five-book blend_v6 (2016 bars on)
  composite wide   long_only and market_neutral arms, window as composite_wide_v1 (2018-06 bars on)
Each module's own study() runs with its own SPEC, changed only in its name and the ledger count, so its own verdict
is the before/after on the old bars; every series is also scored with v3.2 (alpha t vs SPY at the unrounded bar,
deflated Sharpe >= 0.95 over the full trial count) beside the same numbers for the old wide-pool series.
The holdout (2025-07-01 on) is not read. Trials 9 (183 -> 192). Ledger row through run_guard.

  cd ~/abg-next && .venv/bin/python scripts/clean_pool_batch21.py fingerprint | run
Writes <data>/research/books/batch21.json and clean21_<test>_<series>.csv. Research, not advice.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import clean_pool as CP  # noqa: E402
import composite_test as CT  # noqa: E402
import composite_wide_test as CW  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import stock_ls_batch as S4  # noqa: E402
import stock_ls_batch6 as S6  # noqa: E402
from etf_books_batch import SECTORS  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch21", "protocol": "v3.2", "pool_rule": CP.RULE, "holdout_from": "2025-07-01",
    "tests": {"stock4": {"bars_from": "2018-06-01", "trials": 4, "spec": S4.SPEC},
              "stock6": {"bars_from": "2016-01-01", "trials": 3, "spec": S6.SPEC},
              "composite": {"bars_from": "2018-06-01", "trials": 2, "spec": CW.SPEC}},
    "recent_from": "2020-01-01", "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 183, "this_batch": 9, "alpha": 0.05},
}
OLD = {"stock4": "stock4_{}.csv", "stock6": "stock6_{}.csv", "composite": "composite_wide_v1_{}.csv"}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True, default=str).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 21 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def v32(r: pd.Series, spy: pd.Series, rf: pd.Series) -> dict:
    r = r.dropna()
    r = r[r.index < pd.Timestamp(SPEC["holdout_from"])]
    if len(r) < 252:
        return {"note": "not in data"}
    ex = r - rf.reindex(r.index).fillna(0.0)
    sh = float(ex.mean() / ex.std() * math.sqrt(252)) if ex.std() > 0 else None
    rec = ex[ex.index >= pd.Timestamp(SPEC["recent_from"])]
    rs = float(rec.mean() / rec.std() * math.sqrt(252)) if len(rec) > 126 and rec.std() > 0 else None
    sx = (spy.reindex(rec.index) - rf.reindex(rec.index).fillna(0.0)).dropna()
    n = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    a = ES.alpha_t_vs_spy(r, spy, rf)
    q = ES.deflated_sharpe(r, rf, n, SPEC["trial_sharpe_sd_pa"])
    eq = (1 + r).cumprod()
    out = {"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "sharpe": sh, "recent_sharpe": rs,
           "spy_recent_sharpe": float(sx.mean() / sx.std() * math.sqrt(252)) if len(sx) > 126 else None,
           "cagr": float(eq.iloc[-1] ** (252 / len(r)) - 1), "max_dd": float((eq / eq.cummax().clip(lower=1.0) - 1).min()),
           "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"), "dsr": q.get("dsr")}
    out["v32_significant"] = bool(out["alpha_t"] is not None and out["alpha_t"] >= ledger_bar() and (out["dsr"] or 0) >= SPEC["dsr_min"])
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/clean_pool_batch21.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 21 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch21", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    res_file = folder / "batch21.json"
    if res_file.exists():
        sys.exit("batch 21 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    if not (clean / "close.pkl").exists():
        sys.exit("run `scripts/clean_pool.py build` first")
    prov = RG.provenance(Path(__file__), [clean / "close.pkl", clean / "volume.pkl", clean / "_pool.json", clean / "_groups.json",
                                          data / "research" / "etf3" / "alp_close.pkl", data / "research" / "dtb3.csv"], base=data)
    cut = pd.Timestamp(SPEC["holdout_from"])
    Cc, Vc = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    Cc, Vc = Cc[Cc.index < cut], Vc[Vc.index < cut]
    EC = pd.read_pickle(data / "research" / "etf3" / "alp_close.pkl")
    tb = tbill(data / "research" / "dtb3.csv")
    n0 = SPEC["ledger"]["before"]
    res = {"batch": "batch21", "fingerprint": fingerprint(), "trials_after": n0 + SPEC["ledger"]["this_batch"], "ledger_t_bar": ledger_bar(),
           "pool": json.loads((clean / "summary.json").read_text()) if (clean / "summary.json").exists() else None, "tests": {}}
    new = {}

    def window(t):
        C = Cc[(Cc.index >= SPEC["tests"][t]["bars_from"]) & (Cc.index >= EC.index[0])]
        return C, Vc.reindex_like(C)

    # stock batch 4
    C, V = window("stock4")
    sp4 = copy.deepcopy(S4.SPEC) | {"batch": "stock_batch4_clean", "ledger": {**S4.SPEC["ledger"], "before": n0, "this_batch": 4}}
    prior = {}
    b3 = folder / "etf_batch3.json"
    for k in (json.loads(b3.read_text()).get("candidates", []) if b3.exists() else []):
        f = folder / f"etf3_book_{k}.csv"
        if f.exists():
            prior[k] = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
    r4 = S4.study(C, V, EC[SECTORS].reindex(C.index), EC["SPY"].reindex(C.index), tb, prior, sp=sp4)
    new["stock4"] = r4.pop("_series")
    res["tests"]["stock4"] = {"own_verdict": {"candidates": r4.get("candidates"), "blend": {x: r4["blends"]["blend_all_cands"].get(x) for x in ("sharpe", "t", "max_dd", "verdict")},
                                              "books": {k: {x: v.get(x) for x in ("sharpe", "t", "halves_sharpe", "max_dd", "candidate")} for k, v in r4["books"].items()}},
                              "pool_names_ever": r4.get("pool_names_ever")}
    # stock batch 6
    C, V = window("stock6")
    sp6 = copy.deepcopy(S6.SPEC) | {"batch": "stock_batch6_clean", "ledger": {**S6.SPEC["ledger"], "before": n0 + 4, "this_batch": 3}}
    prior6 = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in S6.SPEC["prior_files"].items() if (folder / f).exists()}
    r6 = S6.study(C, V, EC[SECTORS].reindex(C.index), EC["SPY"].reindex(C.index), tb, prior6, sp=sp6)
    new["stock6"] = r6.pop("_series")
    res["tests"]["stock6"] = {"own_verdict": {"blend": {x: r6["blends"]["blend_v6"].get(x) for x in ("from", "sharpe", "t", "halves_sharpe", "max_dd", "checks", "verdict")},
                                              "books": {k: {x: v.get(x) for x in ("sharpe", "t", "max_dd", "candidate")} | {"fresh": {x: v["fresh_segment"].get(x) for x in ("sharpe", "t")}}
                                                        for k, v in r6["books"].items()}},
                              "first_pool_month": r6.get("first_pool_month"), "pool_names_ever": r6.get("pool_names_ever")}
    # composite on the wide pool
    C, V = window("composite")
    meta = json.loads((clean / "_pool.json").read_text())
    cols = [c for c in meta["ever_eligible"] if c in C.columns]
    C, V = C[cols], V[cols]
    spc = copy.deepcopy(CW.SPEC) | {"book": "composite_wide_clean", "trials_before": n0 + 7}
    ok = CW.eligible(C, V, spc)
    records = CT.load_records(data / "research" / "wide" / "edgar", cols)
    groups = {k: v for k, v in json.loads((clean / "_groups.json").read_text()).items() if v}
    tf = folder / "etf_trend_v1_long_short.csv"
    trend = pd.read_csv(tf, index_col=0, parse_dates=True)["ret"] if tf.exists() else None
    spy_close = BarStore.from_settings(s).frame("SPY")["close"]
    rc = CT.study(C, spy_close, records, groups, tb, trend, sp=spc, eligible=ok)
    new["composite"] = rc.pop("series")
    res["tests"]["composite"] = {"own_verdict": {k: {x: v.get(x) for x in ("verdict", "passed", "full", "universe", "spy", "t_over_universe")}
                                                 for k, v in rc["arms"].items()}, "names_scored": rc.get("names_scored")}
    # v3.2 beside the old wide-pool series
    idx = EC.index[EC.index < cut]
    rf = tb.reindex(idx).ffill().fillna(0.0) / 252
    spy = EC["SPY"].reindex(idx).pct_change(fill_method=None)
    cmp_ = {}
    for t, ser in new.items():
        for k, v in ser.items():
            f = folder / OLD[t].format(k)
            old = pd.read_csv(f, index_col=0, parse_dates=True)["ret"] if f.exists() else None
            cmp_[f"{t}:{k}"] = {"clean": v32(v, spy, rf), "old_wide": v32(old, spy, rf) if old is not None else {"note": "not in data"}}
    res["before_after_v32"] = cmp_
    res["provenance"] = prov
    folder.mkdir(parents=True, exist_ok=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for t, ser in new.items():
        for k, v in ser.items():
            v.dropna().rename("ret").to_csv(folder / f"clean21_{t}_{k}.csv", header=True)
    row = RG.record(name="batch21", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 21: stock tests on the clean pool")
    print(json.dumps({"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"], "pool": res["pool"]}, default=str))
    for t, v in res["tests"].items():
        print(t.upper() + " " + json.dumps(v, default=str))
    keys = ("from", "sharpe", "recent_sharpe", "spy_recent_sharpe", "cagr", "max_dd", "alpha_t", "dsr", "v32_significant")
    for k, v in cmp_.items():
        print("CMP " + json.dumps({"series": k, "clean": {x: v["clean"].get(x) for x in keys}, "old": {x: v["old_wide"].get(x) for x in keys}}, default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
