"""Batch 168: early audit-partner switches (server, protocol v3.3 rules, v3.4 sample, auto queue, stocks). Novelty-first
(Toluwani, Dec 8 2026: new to the world). Registered first; one trial, ledger 560 -> 561; step run (reads the Form AP zip).

Idea: PCAOB Form AP (2017 on) is the only public record of who signs an audit. Partners rotate by rule after five years,
so a partner who leaves after one to three years at the SAME firm is an unscheduled change: a disagreement, a risk
review pulling a partner off a troubled client, or the partner quitting the client. The new partner shows up only when the
Form AP is filed, about a month after the 10-K. Literature check (Dec 8 deep research + search): partner identity
disclosure has a published null for short-window reaction (Doxey et al. 2021); partner workload and rotation are studied
for audit quality; no published paper found that trades early partner switches for returns. Label: "no match found".
  early_partner_switch20_short  event: a pool company's Form AP names a different Engagement Partner ID than its previous
                                annual Form AP, at the same audit firm, within 550 days, where the previous partner's run
                                was fully observed (it began with a switch we saw) and lasted at most 3 annual cycles.
                                Event date = the new Form AP's filing date. One event per name per 60 days. Short 20 sessions.
Annual cycles: Form AP rows for issuer audits only (employee benefit plan and investment company audits dropped); rows
within 180 days of a cycle's first row belong to that cycle (re-issued reports); the cycle's partner is its first row's.
Reference (no trial): other_partner_switch20_short = the same-firm switches that are not early (mostly 5-year rotations or
runs that started before Form AP existed). Also hungry_union20_short rebuilt (parity). Same engine as batches 136-160
(2% an event, gross cap 50%, SPY hedge, borrow 5%, 10 bps a side); under 200 events used reads "not in data".
Expectations, written first: events maybe 200-500 (left censoring: no early switch can be seen before 2019); Sharpe
0.2-0.8; a firm-level change was batch 138 (audchg 1.41 on 190 events, not in data) so trouble at the auditor is a real
channel, but partner-only changes are milder. A pass earns an exam.

  cd ~/abg-next && .venv/bin/python scripts/partner_switch_batch168.py fingerprint | run | selftest   (or the runner)
Writes research/books/batch168.json and batch168_<book>.csv. Research, not advice.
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
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import hungry_batch81 as B81  # noqa: E402
import late_hungry_batch90 as B90  # noqa: E402
import hungry_union_batch92 as B92  # noqa: E402
import auditor_batch136 as A136  # noqa: E402
import sec_resale_batch33 as B33  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch168", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "source": {"zip": "research/pcaob/FirmFilings.zip", "cols": ["Firm ID", "Issuer CIK", "Filing Date", "Engagement Partner ID", "Audit Report Type"]},
    "link": {"small": A136.SMALL},
    "switch": {"report_type": "Issuer", "cycle_days": 180, "max_gap_days": 550, "max_prior_run": 3, "dedupe_days": 60},
    "books": {"early_partner_switch20_short": {"rule": SHORT20}},
    "parity": {"hungry_union20_short": "batch92_hungry_union20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": [],
    "monthly_lines": {"realistic": 0.10, "stretch": 0.20},
    "exam_rule": "passes tier",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 560, "this_batch": 1, "alpha": 0.05},
}


def fingerprint() -> str:
    deps = {"b30": B30.fingerprint(), "b81": B81.fingerprint(), "b92": B92.fingerprint(), "b22": B22.fingerprint(), "a136": A136.fingerprint()}
    return hashlib.sha256(json.dumps({**SPEC, **deps}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 168 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def read_ap(zip_path: Path) -> pd.DataFrame:
    """Form AP rows: firm_id, issuer_cik, filing_date, partner (id text), report_type; investment-company audits dropped."""
    import io
    import zipfile
    zf = zipfile.ZipFile(io.BytesIO(zip_path.read_bytes()))
    name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
    raw = pd.read_csv(zf.open(name), low_memory=False, encoding="utf-8-sig", encoding_errors="replace", dtype=str, usecols=SPEC["source"]["cols"])
    return tidy_ap(raw)


def tidy_ap(raw: pd.DataFrame) -> pd.DataFrame:
    fa = pd.DataFrame({"firm_id": pd.to_numeric(raw["Firm ID"], errors="coerce"), "issuer_cik": pd.to_numeric(raw["Issuer CIK"], errors="coerce"),
                       "filing_date": pd.to_datetime(raw["Filing Date"], errors="coerce", format="mixed").dt.normalize(),
                       "partner": raw["Engagement Partner ID"].astype(str).str.strip(), "report_type": raw["Audit Report Type"].astype(str)})
    fa = fa.dropna(subset=["firm_id", "issuer_cik", "filing_date"])
    fa = fa[~fa["report_type"].str.startswith(SPEC["link"]["small"]["skip_report_type"]) & (fa["partner"] != "") & (fa["partner"] != "nan")]
    return fa.astype({"firm_id": int, "issuer_cik": int}).sort_values("filing_date").reset_index(drop=True)


def cycles(fa: pd.DataFrame) -> pd.DataFrame:
    """One row per issuer audit cycle: issuer_cik, filing_date (cycle start), firm_id, partner."""
    w = SPEC["switch"]
    fa = fa[fa["report_type"].str.startswith(w["report_type"])].sort_values(["issuer_cik", "filing_date"])
    rows = []
    for c, g in fa.groupby("issuer_cik"):
        start = None
        for d, f, p in zip(g["filing_date"], g["firm_id"], g["partner"]):
            if start is None or (d - start).days > w["cycle_days"]:
                start = d
                rows.append((c, d, f, p))
    return pd.DataFrame(rows, columns=["issuer_cik", "filing_date", "firm_id", "partner"])


def switches(fa: pd.DataFrame, cik_of: dict[str, int]) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """(early events, other same-firm switch events, counts), each (symbol, date)."""
    w = SPEC["switch"]
    sym_of = {}
    for sym, c in cik_of.items():
        sym_of.setdefault(c, sym)
    cy = cycles(fa[fa["issuer_cik"].isin(sym_of)])
    early, other = [], []
    n_sw = n_firm = 0
    for c, g in cy.groupby("issuer_cik"):
        g = g.sort_values("filing_date").reset_index(drop=True)
        run, observed = 1, False                      # run length of the current partner; True once a run began at a seen switch
        for i in range(1, len(g)):
            prev, cur = g.iloc[i - 1], g.iloc[i]
            gap = (cur["filing_date"] - prev["filing_date"]).days
            if cur["firm_id"] != prev["firm_id"] or gap > w["max_gap_days"]:
                if cur["firm_id"] != prev["firm_id"]:
                    n_firm += 1
                run, observed = 1, False
                continue
            if cur["partner"] == prev["partner"]:
                run += 1
                continue
            n_sw += 1
            (early if observed and run <= w["max_prior_run"] else other).append((sym_of[c], cur["filing_date"]))
            run, observed = 1, True
    out = []
    for rows in (early, other):
        e = pd.DataFrame(rows, columns=["symbol", "date"]).drop_duplicates().sort_values(["symbol", "date"])
        e = B33._dedupe(e, w["dedupe_days"]) if len(e) else e
        out.append(e.sort_values("date").reset_index(drop=True))
    return out[0], out[1], {"cycles": int(len(cy)), "same_firm_switches": n_sw, "firm_changes": n_firm,
                            "early": int(len(out[0])), "other": int(len(out[1])), "early_names": int(out[0]["symbol"].nunique()) if len(out[0]) else 0}




def selftest() -> None:
    assert set(SPEC["books"]) == {"early_partner_switch20_short"} and SPEC["ledger"]["this_batch"] == 1
    IT = "Issuer, other than Employee Benefit Plan or Investment Company"
    rows = [  # issuer 10: P1 2017-19 (censored), P2 2020-21 (observed, 2 cycles), P3 2022 -> early switch on 2022-03-01
        ("1", "10", "2017-03-01", "P1", IT), ("1", "10", "2018-03-01", "P1", IT), ("1", "10", "2018-04-15", "P9", IT),   # re-issue: same cycle
        ("1", "10", "2019-03-01", "P1", IT), ("1", "10", "2020-03-01", "P2", IT), ("1", "10", "2021-03-01", "P2", IT),
        ("1", "10", "2022-03-01", "P3", IT), ("1", "10", "2022-06-01", "PX", "Employee Benefit Plan"),
        # issuer 11: firm change then partner change at the new firm (new run not observed from a switch) -> other
        ("1", "11", "2018-03-01", "Q1", IT), ("2", "11", "2019-03-01", "Q2", IT), ("2", "11", "2020-03-01", "Q3", IT)]
    raw = pd.DataFrame(rows, columns=["Firm ID", "Issuer CIK", "Filing Date", "Engagement Partner ID", "Audit Report Type"])
    fa = tidy_ap(raw)
    cy = cycles(fa)
    assert len(cy[cy["issuer_cik"] == 10]) == 6, cy
    e, o, rep = switches(fa, {"A": 10, "B": 11})
    assert list(zip(e["symbol"], e["date"].dt.strftime("%Y-%m-%d"))) == [("A", "2022-03-01")], e
    assert set(zip(o["symbol"], o["date"].dt.strftime("%Y-%m-%d"))) == {("A", "2020-03-01"), ("B", "2020-03-01")}, o
    assert rep["firm_changes"] == 1
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/partner_switch_batch168.py fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 168 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch168", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch168.json"
    if res_file.exists():
        sys.exit("batch 168 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    store = data / SPEC["source"]["zip"]
    par = {k: folder / v for k, v in SPEC["parity"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl, store] + list(par.values())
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
    F = pd.read_csv(xbrl, low_memory=False)

    def tidy(v: pd.DataFrame) -> pd.DataFrame:
        v = v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
        return v[v["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date").reset_index(drop=True)

    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    formd_all = tidy(ev30["form_d"])
    formd, rep_formd = B81.flags(formd_all, F, cik_of)
    raises = pd.concat([formd_all, tidy(ev24["unregistered_sale"]), tidy(ev24["shelf_takedown"])], ignore_index=True)
    late, rep_late = B90.flags(tidy(ev22["late_filer"]), F, cik_of, raises)
    union = B92.union(formd[formd["burn"] | formd["repeat"]], late[late["burn"] | late["raised"]])
    fa = read_ap(store)
    early, other, state_rep = switches(fa, cik_of)
    state_rep.update({"form_ap_rows": int(len(fa)), "partners": int(fa["partner"].nunique())})
    sets = {"early_partner_switch20_short": early[early["date"] <= end]}
    refs_e = {"hungry_union20_short": union, "other_partner_switch20_short": other[other["date"] <= end]}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]

    def build(e: pd.DataFrame, bps) -> tuple[pd.Series, dict]:
        return B22.event_book(e[["symbol", "date"]].sort_values("date"), C, V, spy, rf, SHORT20, bps, SPEC["borrow_pa"])

    ref_books = {k: build(e, B22.SPEC["bps"])[0] for k, e in refs_e.items()}
    for k, p in par.items():
        stored = pd.read_csv(p, index_col=0, parse_dates=True)["ret"]
        a2, b2 = ref_books[k].align(stored, join="inner")
        ok2 = a2.notna() & b2.notna()
        if ok2.sum() <= 100 or float(a2[ok2].corr(b2[ok2])) < 0.999:
            sys.exit(f"rebuilt {k} does not match its stored series; nothing scored")
    books, books0, info, thin, parent_corr = {}, {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = sets[k]
        books[k], info[k] = build(e, B22.SPEC["bps"])
        books0[k], _ = build(e, {"stock": 0.0, "SPY": 0.0})
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
        a2, b2 = books[k].align(ref_books["hungry_union20_short"], join="inner")
        ok2 = a2.notna() & b2.notna()
        parent_corr[k] = round(float(a2[ok2].corr(b2[ok2])), 3) if ok2.sum() > 100 else None
        info[k]["corr_union"], info[k]["events_selected"], info[k]["names_selected"] = parent_corr[k], int(len(e)), int(e["symbol"].nunique())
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
        rr = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rr.groupby(rr.index.year):
            up, dn = float(g[g > 0].sum()), float(-g[g < 0].sum())
            yr[int(y)] = round(up / dn, 3) if dn > 0 else None
        vals = [v for v in yr.values() if v is not None]
        sc["pf_by_year_recent"], sc["pf_year_mean"], sc["pf_year_worst"] = yr, (round(sum(vals) / len(vals), 3) if vals else None), (min(vals) if vals else None)
        mo = (1 + rr).resample("ME").prod() - 1
        sc["month_mean_recent"], sc["month_median_recent"] = round(float(mo.mean()), 4), round(float(mo.median()), 4)
        sc["monthly_10pct"], sc["monthly_1p2x"] = bool(mo.mean() >= SPEC["monthly_lines"]["realistic"]), bool(mo.mean() >= SPEC["monthly_lines"]["stretch"])
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        tier = ("not in data" if (trial and thin.get(k)) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        sc["tier_v33"] = tier + ("" if trial else " (reference, no trial)")
        sc["hindsight"] = not trial
        if trial and thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        sc["parent_corr"] = parent_corr.get(k)
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        return sc

    for k, r in books.items():
        res["results"][k] = score_one(k, r, True)
    for k, r in ref_books.items():
        res["references"][k] = score_one(k, r, False)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch168_{k}.csv", header=True)
    row = RG.record(name="batch168", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 168: early audit-partner switches at the same firm (Form AP partner id; novelty-first); sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("STATES " + json.dumps(state_rep, default=str))
    print("INFO " + json.dumps(info, default=str))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "month_mean_recent", "monthly_10pct", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd",
            "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "hindsight", "near_stretch", "stretch_2_0", "why",
            "cost_text", "parent_corr")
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
