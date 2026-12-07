"""Batch 69: the cash-burn insight pushed further, and three new Form D and filing patterns (server, protocol v3.3 rules,
v3.4 sample, auto queue). Registered first; five trials, ledger 388 -> 393.

What batches 62 and 65 found: the Form D short's return sits with cash-burning issuers, and among them with the fast
burners (operating cash burn a quarter or more of assets a year). The filter did not carry to late filers, resale
registrations, shelves or short bursts. Open questions this batch answers, each a pre-set book:
  takedown_burn20_short   the one supply filing not yet tried with the filter: 424B5 shelf takedowns (batch 24's
                          takedown20_short, 0.36) kept only when the issuer is burning cash (net loss and negative
                          operating cash flow in its latest 10-K/10-Q within 400 days). Parent takedown20_short.
  fastburn_filing20_short the state alone, no capital raise: short 20 sessions after a 10-K/10-Q (or 20-F/40-F) whose
                          numbers show a fast burn (rate <= -0.25), event = filed date. If the Form D notice is what
                          matters, this reads far under formd_fastburn (1.75). Batch 43's burn_issue20_short (burn plus
                          share issuance at filing) read 0.32. Filing rows in data end 2025-06, so the book is flat
                          after; its 2020-on window is 2020-01 to 2025-06.
  cashgen20_long          the opposite side: long 20 sessions after a filing showing profit and strong cash generation
                          (net income > 0, operating cash flow annualised >= +10% of assets), SPY-hedged. Batch 43's
                          filing-day longs failed (gprof20_long -0.74, buyback20_long -0.99); written down as unlikely.
  formd_repeat20_short    a new pattern needing no financials: Form D by an issuer that already filed a Form D in the
                          previous 365 days (a serial raiser). Cash hunger read from behaviour instead of statements.
                          Parent formd20_short.
  formd_nostate20_short   Form D events with no 10-K/10-Q in reach (1,613 of 4,366 in batch 65: non-reporting or
                          newly listed issuers). Tells whether the parent's edge lives only in the measured burners.
                          Parent formd20_short.
Rules as before: event books on the clean pool (scripts/sample26.py, to 2026-11-30), entry at the close of the first
session after the filing, 20 sessions, 2% a position, gross cap 50%, SPY hedge, 10 bps a side, 5%/yr borrow; score:
2020-on walk-forward Sharpe vs SPY, alpha t at the ledger bar, DSR, PF rule, regimes, 1x/2x/3x costs, per-year PF,
stretch line. References, 0 trials, hindsight: true rows: the parents' stored series (batch 24, 30) and
formd_fastburn20_short (batch 65) scored on the same days. A book under 200 events used reads "not in data" and the
trial counts. Variants of a parent earn an exam if they reach the passes tier or beat the parent by more than one SE;
the two filing books and the long have no parent on the ledger and earn an exam only by passing.
Expectations, written first: takedown_burn 0.4-0.9 (the filter lifted only Form D so far; "below" likely);
fastburn_filing 0.2-0.6 (below; the notice matters); cashgen_long -0.5 to 0.3 (below); formd_repeat 1.2-1.7 (serial
raisers are the hungry ones; passes would be the first clean pattern without the XBRL join); formd_nostate 0.3-1.0
(unknown; above 1.0 would mean the Form D edge is wider than the burn state).

  cd ~/abg-next && .venv/bin/python scripts/burn_more_batch69.py fingerprint | run   (or the batch runner; no fetch)
Writes research/books/batch69.json and batch69_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import burn_state_batch62 as B62  # noqa: E402
import burn_filters_batch65 as B65  # noqa: E402
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": 1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch69", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "state": {"source": "research/sec_xbrl/filings_batch43.csv", "max_days": B62.STATE_MAX_DAYS, "burning": "net_income < 0 and ocf < 0",
              "burn_rate": "ocf * (365.25 / ocf_days) / assets", "fast_max": -0.25, "cashgen_min": 0.10, "filing_forms": ["10-K", "10-Q", "10-KT", "10-QT", "20-F", "40-F"]},
    "repeat_days": 365,
    "books": {"takedown_burn20_short": {"events": "shelf_takedown", "select": "burn", "rule": SHORT20, "parent": "takedown20_short"},
              "fastburn_filing20_short": {"events": "filing", "select": "fast", "rule": SHORT20, "parent": None, "corr_with": "formd_fastburn20_short"},
              "cashgen20_long": {"events": "filing", "select": "cashgen", "rule": LONG20, "parent": None, "corr_with": None},
              "formd_repeat20_short": {"events": "form_d", "select": "repeat", "rule": SHORT20, "parent": "formd20_short"},
              "formd_nostate20_short": {"events": "form_d", "select": "no state", "rule": SHORT20, "parent": "formd20_short"}},
    "references": {"takedown20_short": "batch24_takedown20_short.csv", "formd20_short": "batch30_formd20_short.csv",
                   "formd_fastburn20_short": "batch65_formd_fastburn20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": ["takedown_burn20_short", "formd_repeat20_short", "formd_nostate20_short"],
    "exam_rule": "passes tier, or (variants) above the parent by more than one SE",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 388, "this_batch": 5, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b62": B62.fingerprint(), "b65": B65.fingerprint(), "b24": B24.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 69 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def filing_events(F: pd.DataFrame, sym_of: dict[int, str], end: pd.Timestamp) -> tuple[pd.DataFrame, dict]:
    """Every pool filing as an event at its filed date, with the burn state, burn rate and cash-generation rate."""
    st = SPEC["state"]
    f = F[F["form"].isin(st["filing_forms"])].copy()
    f["cik"] = f["cik"].astype(int)
    f["symbol"] = f["cik"].map(sym_of)
    f = f[f["symbol"].notna()].copy()
    f["date"] = pd.to_datetime(f["filed"])
    f = f[(f["date"] <= end)].dropna(subset=["net_income", "ocf"])
    okr = (f["assets"] > 0) & (f["ocf_days"] > 0)
    f["rate"] = np.where(okr, f["ocf"] * (365.25 / f["ocf_days"]) / f["assets"], np.nan)
    burn = (f["net_income"] < 0) & (f["ocf"] < 0)
    f["select"] = "none"
    f.loc[burn & okr & (f["rate"] <= st["fast_max"]), "select"] = "fast"
    f.loc[(f["net_income"] > 0) & (f["ocf"] > 0) & okr & (f["rate"] >= st["cashgen_min"]), "select"] = "cashgen"
    f = f.drop_duplicates(["symbol", "date"]).sort_values("date")
    rep = {"filings": int(len(f)), "names": int(f["symbol"].nunique()), "first": str(f["date"].min().date()) if len(f) else None,
           "last": str(f["date"].max().date()) if len(f) else None, "burn": int(burn.sum()), "fast": int((f["select"] == "fast").sum()),
           "cashgen": int((f["select"] == "cashgen").sum()), "rate_median_burners": float(f.loc[burn & okr, "rate"].median()) if (burn & okr).any() else None}
    return f[["symbol", "date", "select"]], rep


def repeat_flag(e: pd.DataFrame, days: int) -> pd.Series:
    """True where the same symbol had an event in the previous `days` days (strictly before)."""
    orig = e.index
    e = e.sort_values(["symbol", "date"])
    prev = e.groupby("symbol")["date"].shift(1)
    gap = (e["date"] - prev).dt.days
    return (gap.notna() & (gap > 0) & (gap <= days)).reindex(orig)


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/burn_more_batch69.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 69 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch69", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch69.json"
    if res_file.exists():
        sys.exit("batch 69 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    refs = {k: folder / v for k, v in SPEC["references"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl] + list(refs.values())
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    stores = [sorted((data / "research" / d).glob("*.csv"))[-3:] for d in ("sec_index_supply", "sec_index_424", "sec_8k")]
    prov = RG.provenance(Path(__file__), need + [p for st in stores for p in st], base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    E = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = E["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    cik_of = {sym: int(v["cik"]) for sym, v in sic.items() if sym in kept and v and v.get("cik")}
    sym_of: dict[int, str] = {}
    for sym, c in cik_of.items():
        sym_of.setdefault(c, sym)
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    F = pd.read_csv(xbrl, low_memory=False)

    def tidy(v: pd.DataFrame) -> pd.DataFrame:
        v = v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
        return v[v["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date")

    formd, takedown = tidy(ev30["form_d"]), tidy(ev24["shelf_takedown"])
    j_formd, rep_formd = B65.state_join(formd, F, cik_of)
    j_take, rep_take = B65.state_join(takedown, F, cik_of)
    fil, rep_fil = filing_events(F, sym_of, end)
    formd = formd.copy().reset_index(drop=True)
    formd["repeat"] = repeat_flag(formd, SPEC["repeat_days"]).astype(bool)
    state_rep = {"form_d": rep_formd, "shelf_takedown": rep_take, "filing": rep_fil,
                 "form_d_repeat": int(formd["repeat"].sum()), "form_d_first_or_lone": int((~formd["repeat"]).sum())}
    selected = {
        "takedown_burn20_short": j_take[j_take["state"] == "burn"],
        "fastburn_filing20_short": fil[fil["select"] == "fast"],
        "cashgen20_long": fil[fil["select"] == "cashgen"],
        "formd_repeat20_short": formd[formd["repeat"]],
        "formd_nostate20_short": j_formd[j_formd["state"] == "no state"],
    }
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    ref_series = {k: pd.read_csv(p, index_col=0, parse_dates=True)["ret"] for k, p in refs.items()}
    books, books0, info, thin, parent_corr = {}, {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = selected[k][["symbol", "date"]].sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
        cw = b["parent"] or b.get("corr_with")
        parent_corr[k] = None
        if cw:
            a2, b2 = books[k].align(ref_series[cw], join="inner")
            ok2 = a2.notna() & b2.notna()
            parent_corr[k] = round(float(a2[ok2].corr(b2[ok2])), 3) if ok2.sum() > 100 else None
        info[k]["parent"], info[k]["corr_with"], info[k]["corr_value"], info[k]["events_selected"] = b["parent"], cw, parent_corr[k], int(len(e))
        info[k]["names_selected"] = int(e["symbol"].nunique())
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "states": state_rep, "info": info, "parent_corr": parent_corr, "results": {}, "references": {}, "regimes": {}}

    def score_one(k: str, r: pd.Series, trial: bool) -> dict:
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        if len(r) < 252:
            return {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": not trial, "recent_wf_sharpe": None}
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in books0:
            sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        rec = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rec.groupby(rec.index.year):
            up, dn = float(g[g > 0].sum()), float(-g[g < 0].sum())
            yr[int(y)] = round(up / dn, 3) if dn > 0 else None
        vals = [v for v in yr.values() if v is not None]
        sc["pf_by_year_recent"], sc["pf_year_mean"], sc["pf_year_worst"] = yr, (round(sum(vals) / len(vals), 3) if vals else None), (min(vals) if vals else None)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        tier = ("not in data" if (trial and thin.get(k)) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        tag = " (variant)" if (trial and k in SPEC["variants"]) else "" if trial else " (reference, no trial)"
        sc["tier_v33"] = tier + tag
        sc["hindsight"] = not trial
        if trial and thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        sc["parent_corr"] = parent_corr.get(k)
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        return sc

    for k, r in books.items():
        res["results"][k] = score_one(k, r, True)
    for k, r in ref_series.items():
        res["references"][k] = score_one(k, r, False)
    for k, b in SPEC["books"].items():
        v = res["results"][k]
        passes = v.get("tier_v33", "").startswith("passes")
        if b["parent"]:
            p = res["references"][b["parent"]]
            if v.get("recent_wf_sharpe") is not None and p.get("recent_wf_sharpe") is not None:
                lift = v["recent_wf_sharpe"] - p["recent_wf_sharpe"]
                v["lift_over_parent"] = round(lift, 3)
                v["exam_earned"] = bool(passes or lift > (v.get("recent_wf_se") or 9))
        else:
            v["exam_earned"] = bool(passes)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch69_{k}.csv", header=True)
    row = RG.record(name="batch69", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 69: cash-burn filter on 424B5 takedowns; fast burn at the filing itself; cash-generation long; serial Form D raisers; Form D with no financials in reach; sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("STATES " + json.dumps(state_rep, default=str))
    print("INFO " + json.dumps(info, default=str))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "hindsight", "near_stretch", "stretch_2_0", "why", "cost_text",
            "parent_corr", "lift_over_parent", "exam_earned")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    for k, v in res["references"].items():
        print("REFERENCE " + json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
