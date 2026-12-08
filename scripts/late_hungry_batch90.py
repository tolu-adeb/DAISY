"""Batch 90: the hungry-issuer reading on the late-filer short (server, protocol v3.3 rules, v3.4 sample, auto queue,
stocks turn). Registered first; two trials, ledger 447 -> 449.

The exam of formd_hungry20_short (Dec 7 2026) showed the Form D edge lives in hungry issuers: cash burners or repeat
raisers read 1.67, the rest 0.12. The late-filer short (NT 10-K / NT 10-Q, batch 22, late_filer20_short 0.99 since 2020)
has never been cut by the issuer's cash state or its raising. Two pre-set questions:
  late_filer_burn20_short (variant)    NT filings by a cash burner (batch 62's state: net loss and negative operating
                                       cash flow in the latest 10-K/10-Q within 400 days). Parent late_filer20_short.
  late_filer_hungry20_short (variant)  NT filings by a cash burner OR an issuer that raised money (Form D, 8-K item 3.02
                                       or a 424B5 takedown) in the prior 365 days. Parent late_filer20_short.
Rules as before: event books on the clean pool (scripts/sample26.py, to 2026-11-30), entry at the close of the first
session after the filing, 2% a position, gross cap 50%, SPY hedge, hold 20 sessions, 10 bps a side, 5%/yr borrow; under
200 events used reads "not in data". References (0 trials, hindsight: true, stored series): late_filer20_short (batch
22), formd_hungry20_short (batch 81). Variants earn an exam at the passes tier or above the parent by more than one SE.
Expectations, written first: late_filer_burn 1.1-1.4 (the burn state lifted the Form D book by 0.1 and left the 3.02
book's drop alone; late filers are a smaller, dirtier set, so a lift with a wide SE), 400-700 events, drop -12% to -20%;
late_filer_hungry 1.1-1.4 on 600-900 events, drop -12% to -20%. The 2020-21 squeeze is the risk: late_filer20_short's
drop is -16%, and a cut toward small cash burners may deepen it past the guard. Neither is a route to 10% a month;
both ask whether the hungry reading is a general marker or a Form D one. Stretch line: nothing expected at 1.8.

  cd ~/abg-next && .venv/bin/python scripts/late_hungry_batch90.py fingerprint | run | selftest   (or the batch runner; no fetch)
Writes research/books/batch90.json and batch90_<series>.csv. Research, not advice.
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
MIN_EVENTS = 200
SPEC = {
    "batch": "batch90", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "raise_days": 365, "raises": ["form_d", "unregistered_sale", "shelf_takedown"],
    "state": {"source": "research/sec_xbrl/filings_batch43.csv", "max_days": 400, "burning": "net_income < 0 and ocf < 0"},
    "books": {"late_filer_burn20_short": {"events": "late_filer", "select": "burn", "rule": SHORT20, "parent": "late_filer20_short"},
              "late_filer_hungry20_short": {"events": "late_filer", "select": "burn_or_raised", "rule": SHORT20, "parent": "late_filer20_short"}},
    "references": {"late_filer20_short": "batch22_late_filer20_short.csv", "formd_hungry20_short": "batch81_formd_hungry20_short.csv"},
    "rule": SHORT20, "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [],
    "variants": ["late_filer_burn20_short", "late_filer_hungry20_short"],
    "exam_rule": "passes tier, or (variants) above the parent by more than one SE",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 447, "this_batch": 2, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b65": B65.fingerprint(), "b24": B24.fingerprint(), "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 90 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def flags(e: pd.DataFrame, F: pd.DataFrame, cik_of: dict[str, int], raises: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Each late filing with burn (batch 62 state) and raised (a Form D / 3.02 / 424B5 by the same issuer in the prior
    SPEC raise_days, strictly before) flags, plus counts."""
    e = e[["symbol", "date"]].copy().reset_index(drop=True)
    e["date"] = pd.to_datetime(e["date"])
    j, rep = B65.state_join(e, F, cik_of)
    burn_keys = set(zip(j.loc[j["state"] == "burn", "symbol"], j.loc[j["state"] == "burn", "date"]))
    e["burn"] = [(a, b) in burn_keys for a, b in zip(e["symbol"], e["date"])]
    r = raises[["symbol", "date"]].drop_duplicates().assign(date=lambda d: pd.to_datetime(d["date"])).rename(columns={"date": "raised_on"})
    m = pd.merge_asof(e.sort_values("date").reset_index(), r.sort_values("raised_on"), left_on="date", right_on="raised_on", by="symbol",
                      direction="backward", allow_exact_matches=False, tolerance=pd.Timedelta(days=SPEC["raise_days"]))
    e["raised"] = m.set_index("index")["raised_on"].notna().reindex(e.index).fillna(False).astype(bool)
    rep.update({"raised": int(e["raised"].sum()), "burn_or_raised": int((e["burn"] | e["raised"]).sum()), "burn_and_raised": int((e["burn"] & e["raised"]).sum())})
    return e, rep


def selftest() -> None:
    """Toy data, given out of date order: A burns (filing 300 d before) and raised 100 d before; B raised 400 d before (too
    old) and on the day itself (not before); C neither; D raised 10 d before, no state."""
    ev = pd.DataFrame({"symbol": ["D", "A", "B", "C"], "date": pd.to_datetime(["2022-03-01", "2021-06-01", "2021-06-01", "2021-01-04"])})
    F = pd.DataFrame({"cik": [1], "filed": pd.to_datetime(["2020-08-05"]), "net_income": [-5.0], "ocf": [-4.0], "ocf_days": [365], "assets": [10.0]})
    raises = pd.DataFrame({"symbol": ["A", "B", "B", "D"], "date": pd.to_datetime(["2021-02-21", "2020-04-27", "2021-06-01", "2022-02-19"])})
    e, rep = flags(ev, F, {"A": 1, "B": 2, "C": 3, "D": 4}, raises)
    got = {s: (bool(b), bool(r)) for s, b, r in zip(e["symbol"], e["burn"], e["raised"])}
    assert got == {"A": (True, True), "B": (False, False), "C": (False, False), "D": (False, True)}, got
    assert list(e["symbol"]) == ["D", "A", "B", "C"], "row order kept"
    assert (rep["burn"], rep["raised"], rep["burn_or_raised"], rep["burn_and_raised"]) == (1, 2, 2, 1), rep
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/late_hungry_batch90.py fingerprint | run | selftest")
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
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 90 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch90", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch90.json"
    if res_file.exists():
        sys.exit("batch 90 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    idx_files = sorted((data / "research" / "sec_index").glob("form_*.csv")) + sorted((data / "research" / "sec_index_supply").glob("form_*.csv"))
    prov = RG.provenance(Path(__file__), need + idx_files, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    EC = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = EC["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    cik_of = {sym: int(v["cik"]) for sym, v in sic.items() if sym in kept and v and v.get("cik")}
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    F = pd.read_csv(xbrl, low_memory=False)

    def tidy(v: pd.DataFrame) -> pd.DataFrame:
        v = v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
        return v[v["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date").reset_index(drop=True)

    raises = pd.concat([tidy(ev30["form_d"]), tidy(ev24["unregistered_sale"]), tidy(ev24["shelf_takedown"])], ignore_index=True)
    late, rep_late = flags(tidy(ev22["late_filer"]), F, cik_of, raises)
    state_rep = {"late_filer": rep_late, "raises": int(len(raises.drop_duplicates(["symbol", "date"])))}
    selected = {"late_filer_burn20_short": late[late["burn"]][["symbol", "date"]],
                "late_filer_hungry20_short": late[late["burn"] | late["raised"]][["symbol", "date"]]}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    missing_ref = [k for k, v in SPEC["references"].items() if not (folder / v).exists()]
    if missing_ref:
        sys.exit("missing stored reference series: " + ", ".join(missing_ref))
    ref_series = {k: pd.read_csv(folder / v, index_col=0, parse_dates=True)["ret"] for k, v in SPEC["references"].items()}
    books, books0, info, thin, parent_corr = {}, {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = selected[k].sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
        a2, b2 = books[k].align(ref_series[b["parent"]], join="inner")
        ok2 = a2.notna() & b2.notna()
        parent_corr[k] = round(float(a2[ok2].corr(b2[ok2])), 3) if ok2.sum() > 100 else None
        info[k]["parent"], info[k]["corr_value"], info[k]["events_selected"], info[k]["names_selected"] = b["parent"], parent_corr[k], int(len(e)), int(e["symbol"].nunique())
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "states": state_rep, "info": info, "parent_corr": parent_corr, "results": {}, "references": {}, "regimes": {}}
    rec = pd.DataFrame({**{k: v for k, v in books.items()}, **{k: v for k, v in ref_series.items()}}).loc["2020-01-01":]
    res["book_corr_recent"] = rec.corr().round(2).to_dict()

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
        rr = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rr.groupby(rr.index.year):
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
        hind = (k in SPEC["hindsight"]) or not trial
        tag = " (hindsight)" if k in SPEC["hindsight"] else " (variant)" if (trial and k in SPEC["variants"]) else "" if trial else " (reference, no trial)"
        sc["tier_v33"] = tier + tag
        sc["hindsight"] = hind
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
        v, p = res["results"][k], res["references"][b["parent"]]
        if v.get("recent_wf_sharpe") is not None and p.get("recent_wf_sharpe") is not None:
            lift = v["recent_wf_sharpe"] - p["recent_wf_sharpe"]
            v["lift_over_parent"] = round(lift, 3)
            v["exam_earned"] = bool(v["tier_v33"].startswith("passes") or lift > (v.get("recent_wf_se") or 9))
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch90_{k}.csv", header=True)
    row = RG.record(name="batch90", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 90: late-filer short cut to cash burners and to burners-or-recent-raisers (variants); sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("STATES " + json.dumps(state_rep, default=str))
    print("INFO " + json.dumps(info, default=str))
    print("BOOKCORR " + json.dumps(res["book_corr_recent"]))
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
