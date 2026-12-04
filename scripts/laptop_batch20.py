"""Batch 20 (docs/29, "Batch 20: Treasury cash and Fed liquidity flows"), laptop route, protocol v3.2. Registered first.

Fresh data under v3.2 (no more daily-ETF calendar rules): the Fed's balance sheet and the Treasury's own daily cash
statement. Every rule is fixed from economics before any return is read; nothing is fitted, so each record is out of
sample year by year by construction.

  liq4w_spy       Fed net liquidity = Fed total assets (WALCL) - Treasury General Account (WTREGEN) - overnight
                  reverse repo (RRPONTSYD, billions x 1000), Wednesday levels. Hold SPY when its 4-week change is above
                  zero (money flowing into the system), T-bills otherwise.
  liq13w_spy      neighbour: the same with a 13-week change.
  withheld_spy_ief  Withheld income and payroll taxes (Daily Treasury Statement deposits, every row whose category
                  contains "withheld") as a real-time pay-roll nowcast: 63-statement-day sum, its growth over the same
                  window 252 statement days earlier, and that growth against its own trailing 252-day average. Hold SPY
                  when growth is above its average (the job economy speeding up), IEF otherwise; 50/50 when not in data.
  withheld21_spy_ief  neighbour: 21-statement-day sum.
  blend_v20       batch 3's inverse-vol blend (10% target, gross cap 2) of SPY, tlt_month_end, rebal_flow_ls,
                  liq4w_spy and withheld_spy_ief (the main forms only, fixed before the run).
Timing: a statement dated d is public the next business afternoon; a Wednesday Fed level is public Thursday 4:30 PM.
Both are used from the close two sessions after their date, and held from the session after that.
Scored with v3.1 (recent 2020-now headline with error, tiers, crash safety, beats SPY on the same days, equal-weight
shown) and v3.2 (alpha t vs SPY at the ledger bar, deflated Sharpe >= 0.95 with the full trial count, unrounded),
plus cost stress (1x/2x/3x) and the regime test. Trials 5 (178 -> 183). Uses run_guard (clean checkout, ledger row).

  python scripts/laptop_batch20.py fingerprint | run
Writes <DAISY_RESEARCH_DATA>/books/batch20.json and batch20_<name>.csv. Research, not advice.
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
from etf_books_batch import SPEC as B3, blend, calendar_book  # noqa: E402
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import laptop_batch19 as B19  # noqa: E402
import laptop_data as LD  # noqa: E402
import run_guard as RG  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch20", "protocol": "v3.2",
    "liquidity": {"series": ["WALCL", "WTREGEN", "RRPONTSYD"], "rrp_scale": 1000.0, "changes_weeks": {"liq4w_spy": 4, "liq13w_spy": 13}},
    "withheld": {"table": "deposits_withdrawals_operating_cash", "match": "withheld", "transaction_type": "Deposits",
                 "exclude_account": "total", "sums": {"withheld_spy_ief": 63, "withheld21_spy_ief": 21}, "yoy": 252, "avg": 252,
                 "min_days_per_year": 200},
    "lag_sessions": 2, "bps": {"SPY": 0.75, "IEF": 2.0, "TLT": 2.0},
    "blend_books": ["SPY", "tlt_month_end", "rebal_flow_ls", "liq4w_spy", "withheld_spy_ief"], "blend": B3["blend"],
    "score_from": "2006-01-01", "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 178, "this_batch": 5, "alpha": 0.05},
}
NAMES = ["liq4w_spy", "liq13w_spy", "withheld_spy_ief", "withheld21_spy_ief", "blend_v20"]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 20 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))      # unrounded (v3.2)


def to_sessions(sig: pd.Series, idx: pd.DatetimeIndex) -> pd.Series:
    """A signal dated d (value known only after d) -> weight held on each session: usable from the close
    ``lag_sessions`` sessions after d, held from the next session."""
    s = sig.dropna().sort_index()
    pos = idx.searchsorted(s.index, side="left")                 # first session on or after the date
    ok = pos < len(idx)
    on = pd.Series(s.to_numpy()[ok], index=idx[pos[ok]])
    on = on[~on.index.duplicated(keep="last")].reindex(idx).ffill()
    return on.shift(SPEC["lag_sessions"] + 1)


def liquidity(fred: dict) -> pd.Series:
    w = fred["WALCL"]
    tga = fred["WTREGEN"].reindex(w.index)
    rrp = fred["RRPONTSYD"].reindex(w.index, method="ffill").fillna(0.0) * SPEC["liquidity"]["rrp_scale"]
    return (w - tga - rrp).dropna()


def withheld(dep: pd.DataFrame) -> tuple[pd.Series, dict]:
    sp = SPEC["withheld"]
    d = dep.copy()
    cat = d["transaction_catg"].astype(str).str.lower()
    acc = d["account_type"].astype(str).str.lower()
    m = cat.str.contains(sp["match"]) & (d["transaction_type"].astype(str) == sp["transaction_type"]) & ~acc.str.contains(sp["exclude_account"])
    d = d[m]
    amt = pd.to_numeric(d["transaction_today_amt"], errors="coerce")
    daily = amt.groupby(pd.to_datetime(d["record_date"])).sum().sort_index()
    all_days = pd.DatetimeIndex(sorted(pd.to_datetime(dep["record_date"]).unique()))
    daily = daily.reindex(all_days)
    cover = daily.notna().groupby(daily.index.year).sum().astype(int).to_dict()
    labels = sorted(map(str, d["transaction_catg"].unique()))
    return daily, {"days_per_year": cover, "labels": labels[:20]}


def withheld_signal(daily: pd.Series, n: int) -> pd.Series:
    sp = SPEC["withheld"]
    bad_years = [y for y, c in daily.notna().groupby(daily.index.year).sum().items() if c < sp["min_days_per_year"]]
    x = daily.fillna(0.0).rolling(n).sum()
    g = x / x.shift(sp["yoy"]) - 1
    sig = (g > g.rolling(sp["avg"]).mean()).astype(float).where(g.rolling(sp["avg"]).mean().notna())
    sig[sig.index.year.isin(bad_years)] = np.nan
    return sig


def switch_book(ret: pd.DataFrame, h: pd.Series, rf: pd.Series, bps: dict) -> pd.Series:
    """Weight h in SPY, 1-h in IEF (h NaN -> 0.5); costs on both legs on each change."""
    hh = h.fillna(0.5).to_numpy()
    r = hh * ret["SPY"].fillna(0.0).to_numpy() + (1 - hh) * ret["IEF"].fillna(0.0).to_numpy()
    trade = np.abs(np.append(hh[1:], hh[-1]) - hh)
    out = r - trade * (bps["SPY"] + bps["IEF"]) / 1e4
    return pd.Series(out, index=ret.index).where(ret["SPY"].notna() & ret["IEF"].notna())


def build(close: pd.DataFrame, rf: pd.Series, fred: dict, dep: pd.DataFrame, bps: dict) -> tuple[dict, dict]:
    idx = close.index
    ret = close.pct_change(fill_method=None)
    out, info = {}, {}
    nl = liquidity(fred)
    for k, wks in SPEC["liquidity"]["changes_weeks"].items():
        sig = (nl.diff(wks) > 0).astype(float).where(nl.diff(wks).notna())
        h = to_sessions(sig, idx)
        held = h.fillna(0.0).to_numpy()
        r = calendar_book(ret["SPY"], held, rf, bps["SPY"]).where(ret["SPY"].notna())
        out[k] = r[h.notna()]
        info[k] = {"share_in_spy": round(float(h.mean()), 3), "from": str(h.dropna().index[0].date())}
    daily, cov = withheld(dep)
    info["withheld_data"] = cov
    for k, n in SPEC["withheld"]["sums"].items():
        sig = withheld_signal(daily, n)
        h = to_sessions(sig, idx)
        first = h.first_valid_index()
        r = switch_book(ret, h, rf, bps)
        out[k] = r[r.index >= first] if first is not None else r.iloc[:0]
        info[k] = {"share_in_spy": round(float(h.mean()), 3), "days_not_in_data": int(h[h.index >= first].isna().sum()) if first is not None else None}
    return out, info


def study(close: pd.DataFrame, tb: pd.Series, fred: dict, dep: pd.DataFrame) -> dict:
    import laptop_recheck as RC
    close = close[close["SPY"].notna()]
    idx = close.index
    rf = tb.reindex(idx).ffill().fillna(0.0) / 252
    books = RC.all_books(close, rf)
    spy = books["SPY"]
    rsp = close["RSP"].pct_change(fill_method=None) if "RSP" in close else None
    new, info = build(close, rf, fred, dep, SPEC["bps"])
    zero, _ = build(close, rf, fred, dep, {k: 0.0 for k in SPEC["bps"]})
    df = pd.DataFrame({"SPY": spy, "tlt_month_end": books["tlt_month_end"], "rebal_flow_ls": books["rebal_flow_ls"],
                       **{k: new[k] for k in ("liq4w_spy", "withheld_spy_ief")}})[SPEC["blend_books"]]
    df = df[df.notna().all(axis=1).cumsum() > 0]
    new["blend_v20"] = blend(df, rf, SPEC["blend"])["ret"]
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "info": info, "results": {}}
    for k in NAMES:
        r = new[k].dropna()
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])]
        sc = B19.score(r, rf, spy, rsp, bar)
        a = ES.alpha_t_vs_spy(r, spy, rf)
        d = ES.sharpe_diff_t(r, spy, rf)
        q = ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k != "blend_v20":
            z = zero[k].reindex(r.index)
            sc["cost_stress"] = CS.stress(r, CS.cost_from_rerun(r, z), rf, spy)
            sc["cost_text"] = CS.as_text(k, sc["cost_stress"])
        sig_ok = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and sc["dsr"] is not None and sc["dsr"] >= SPEC["dsr_min"])
        ch = sc["checks"]
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig_ok
        sc["tier_v32"] = ("passes" if base and sig_ok and rs >= 1.2 else "kept" if base and rs >= 1.0 else
                          "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
    res["_series"] = new
    return res


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/laptop_batch20.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 20 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch20", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = LD.DATA / "books"
    res_file = folder / "batch20.json"
    if res_file.exists():
        sys.exit("batch 20 already ran; a rerun would be a new trial. Register a new batch instead")
    import laptop_recheck as RC
    syms = sorted(set(RC.B9.SPEC["symbols"] + RC.B10.SPEC["symbols"] + RC.B12.SPEC["symbols"] + ["SPY", "TLT", "IEF", "LQD", "RSP"]))
    close = LD.closes(syms, refresh=True)
    tb = LD.tbill(refresh=True)
    fred = {s: LD.fred(s) for s in SPEC["liquidity"]["series"]}
    dep = pd.read_csv(LD.DATA / "dts" / f"{SPEC['withheld']['table']}.csv", low_memory=False)
    prov = RG.provenance(Path(__file__), RG.data_files(LD.DATA, ["yahoo/*.csv", "dtb3.csv", "fred/*.csv", "dts/*.csv"]), base=LD.DATA)
    res = study(close, tb, fred, dep)
    res["provenance"] = prov
    series = res.pop("_series")
    folder.mkdir(parents=True, exist_ok=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch20_{k}.csv", header=True)
    row = RG.record(name="batch20", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="laptop", provenance=prov, result_file=res_file, note="docs/29 batch 20: Treasury cash and Fed liquidity")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print(json.dumps({"info": res["info"]}, default=str))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "equal_weight_recent_sharpe", "recent_cagr", "spy_recent_cagr",
            "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks",
            "v32_significant", "tier_v32", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
        print("REGIMES " + k + " " + json.dumps(v.get("regimes"), default=str)[:600])
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
