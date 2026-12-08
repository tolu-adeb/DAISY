"""Batch 136: auditor size from PCAOB Form AP as a join on the supply-short edge (server, protocol v3.3 rules, v3.4 sample,
auto queue, stocks; NEW DATA SOURCE). Registered first; two trials, ledger 507 -> 509; steps fetch + run.

Lessons so far: fresh share supply by small, hungry issuers is the edge (Form D, the hungry union); free SEC event data
is close to exhausted, so new alpha needs a new source or a deeper join of what works. Form AP (filed with the PCAOB for
every issuer audit report since 2017) names the audit firm. Audit-quality studies find that issuers of small audit firms
carry more misstatement and going-concern risk; a hungry issuer selling stock with a small auditor should be the weaker
company. Small = the PCAOB's own line: a firm with 100 or fewer issuer clients is inspected every three years, not
yearly (counted here as distinct issuer CIKs on Form APs filed in the 365 days before the event, investment-company
audits left out). Point in time: an event uses the issuer's latest Form AP FILED BEFORE the event date; events with no
earlier Form AP (all of 2016, new issuers) are left out of both books.
  hungry_union20_short_smallaud   batch 92's union events (hungry Form D OR hungry late filer) whose auditor is small;
                                  short 20, 2% a position, cap 50%, SPY hedge (batch 92's base rule).
  formd20_short_smallaud          every Form D event (batch 30's) whose auditor is small; same rule.
References (no trial): both parents rebuilt on the same sample (the union must match batch 92's stored series, corr
>= 0.999, else nothing is scored) and both parents restricted to Form AP coverage (events with any earlier Form AP), so
the lift of the small-auditor filter is read on the same years.
Fetch: https://pcaobus.org/assets/PCAOBFiles/FirmFilings.zip (one public file) -> research/pcaob/FirmFilings.zip and
research/pcaob/form_ap.csv (firm_id, firm_name, issuer_cik, filing_date, report_type). Fetch exits non-zero if the file
cannot be read, so the batch never runs (and spends no trial) without it.
Expectations, written first: 55-75% of the union's covered events have a small auditor; the small-auditor books score
within +/-0.3 of their covered parents (the hungry filter already picks weak issuers, so the auditor adds little); a
lift above one SE would be new information and earns an exam; below the covered parent closes the join.

  cd ~/abg-next && .venv/bin/python scripts/auditor_batch136.py fetch | fingerprint | run | selftest   (or the batch runner)
Writes research/books/batch136.json and batch136_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import zipfile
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

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
SMALL = {"max_issuers": 100, "window_days": 365, "skip_report_type": "Investment Company", "known": "latest Form AP filed before the event date"}
SPEC = {
    "batch": "batch136", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "source": {"url": "https://pcaobus.org/assets/PCAOBFiles/FirmFilings.zip", "store": "research/pcaob/form_ap.csv"},
    "small": SMALL,
    "books": {"hungry_union20_short_smallaud": {"events": "union", "rule": SHORT20, "parent": "hungry_union20_short_covered"},
              "formd20_short_smallaud": {"events": "form_d", "rule": SHORT20, "parent": "formd20_short_covered"}},
    "parity": {"hungry_union20_short": "batch92_hungry_union20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": [],
    "monthly_lines": {"realistic": 0.10, "stretch": 0.20},
    "exam_rule": "passes tier, or above the covered parent by more than one SE",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 507, "this_batch": 2, "alpha": 0.05},
}


def fingerprint() -> str:
    deps = {"b30": B30.fingerprint(), "b81": B81.fingerprint(), "b92": B92.fingerprint()}
    return hashlib.sha256(json.dumps({**SPEC, **deps}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 136 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def _norm(c: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(c).strip().lower()).strip("_")


def parse_form_ap(raw: pd.DataFrame) -> pd.DataFrame:
    """PCAOB FirmFilings.csv -> firm_id, firm_name, issuer_cik, filing_date, report_type (tolerant of header spelling)."""
    cols = {_norm(c): c for c in raw.columns}

    def pick(*names):
        for n in names:
            if n in cols:
                return cols[n]
        return None
    fid, fname, cik = pick("firm_id"), pick("firm_name"), pick("issuer_cik")
    fdate, rtype = pick("filing_date", "form_filing_date"), pick("audit_report_type")
    if not (fid and cik and fdate):
        raise ValueError(f"Form AP columns not found (have {list(raw.columns)[:30]})")
    out = pd.DataFrame({"firm_id": pd.to_numeric(raw[fid], errors="coerce"), "firm_name": raw[fname] if fname else "",
                        "issuer_cik": pd.to_numeric(raw[cik], errors="coerce"),
                        "filing_date": pd.to_datetime(raw[fdate], errors="coerce", format="mixed").dt.normalize(),
                        "report_type": raw[rtype].astype(str) if rtype else ""})
    return out.dropna(subset=["firm_id", "issuer_cik", "filing_date"]).astype({"firm_id": int, "issuer_cik": int}).sort_values("filing_date").reset_index(drop=True)


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "pcaob"
    out.mkdir(parents=True, exist_ok=True)
    z = out / "FirmFilings.zip"
    ua = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA}
    with httpx.Client(timeout=300.0, follow_redirects=True) as cl:
        r = cl.get(SPEC["source"]["url"], headers=ua)
    if r.status_code != 200 or r.content[:2] != b"PK":
        sys.exit(f"Form AP download failed: HTTP {r.status_code}, {len(r.content)} bytes, starts {r.content[:20]!r}")
    z.write_bytes(r.content)
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    name = next((n for n in zf.namelist() if n.lower().endswith(".csv")), None)
    if not name:
        sys.exit(f"no csv in the Form AP zip: {zf.namelist()}")
    raw = pd.read_csv(zf.open(name), low_memory=False, encoding="utf-8-sig", encoding_errors="replace")
    fa = parse_form_ap(raw)
    fa.to_csv(out / "form_ap.csv", index=False)
    return {"zip_bytes": len(r.content), "csv": name, "raw_rows": int(len(raw)), "rows": int(len(fa)), "issuers": int(fa["issuer_cik"].nunique()),
            "firms": int(fa["firm_id"].nunique()), "first": str(fa["filing_date"].min().date()), "last": str(fa["filing_date"].max().date())}


def auditor_state(e: pd.DataFrame, fa: pd.DataFrame, cik_of: dict, g: dict = SMALL) -> pd.DataFrame:
    """Per event: covered (an earlier Form AP exists), firm_id, firm issuer count in the window before, small flag."""
    fa = fa[~fa["report_type"].astype(str).str.startswith(g["skip_report_type"])]
    by_cik = {c: d[["filing_date", "firm_id"]].to_numpy() for c, d in fa.groupby("issuer_cik")}
    by_firm = {f: d[["filing_date", "issuer_cik"]] for f, d in fa.groupby("firm_id")}
    cov, firm, n_iss = [], [], []
    for sym, d in zip(e["symbol"], e["date"]):
        c = cik_of.get(sym)
        rows = by_cik.get(c)
        if rows is None:
            cov.append(False), firm.append(None), n_iss.append(None)
            continue
        prior = rows[rows[:, 0] < d]
        if len(prior) == 0:
            cov.append(False), firm.append(None), n_iss.append(None)
            continue
        f = int(prior[-1, 1])
        h = by_firm[f]
        w = h[(h["filing_date"] < d) & (h["filing_date"] >= d - pd.Timedelta(days=g["window_days"]))]
        cov.append(True), firm.append(f), n_iss.append(int(w["issuer_cik"].nunique()))
    out = e.copy()
    out["covered"], out["firm_id"], out["firm_issuers"] = cov, firm, n_iss
    out["small"] = out["covered"] & (pd.to_numeric(out["firm_issuers"], errors="coerce").fillna(10 ** 9) <= g["max_issuers"])
    return out


def selftest() -> None:
    raw = pd.DataFrame({"Firm ID": [1, 1, 2, 2, 2, 3], "Firm Name": list("aabbbc"), "Issuer CIK": [10, 11, 20, 21, 10, 30],
                        "Filing Date": ["03/01/2018 10:00:00 AM", "2018-04-01 09:00:00", "03/05/2018", "03/06/2018", "06/01/2019", "03/01/2018"],
                        "Audit Report Type": ["Issuer", "Issuer", "Issuer", "Investment Company", "Issuer", "Issuer"]})
    fa = parse_form_ap(raw)
    assert len(fa) == 6 and fa["filing_date"].min() == pd.Timestamp("2018-03-01"), fa
    e = pd.DataFrame({"symbol": ["A", "A", "B", "C"], "date": pd.to_datetime(["2018-02-01", "2018-05-01", "2018-05-01", "2019-07-01"])})
    st = auditor_state(e, fa, {"A": 10, "B": 99, "C": 10}, {**SMALL, "max_issuers": 1})
    assert list(st["covered"]) == [False, True, False, True], st
    assert st["firm_issuers"].iloc[1] == 2 and not st["small"].iloc[1], st          # firm 1 had 2 issuers -> not small at max 1
    assert st["firm_id"].iloc[3] == 2 and st["firm_issuers"].iloc[3] == 1 and st["small"].iloc[3], st   # switched to firm 2; inv-co audit skipped
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/auditor_batch136.py fetch | fingerprint | run | selftest")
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
    if argv[0] == "fetch":
        print(json.dumps({"fetch": fetch(s, data)}, default=str))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 136 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch136", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch136.json"
    if res_file.exists():
        sys.exit("batch 136 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    store = data / SPEC["source"]["store"]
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
    fa = pd.read_csv(store, parse_dates=["filing_date"])
    st = {"union": auditor_state(union, fa, cik_of), "form_d": auditor_state(formd_all, fa, cik_of)}
    state_rep = {"form_ap": {"rows": int(len(fa)), "first": str(fa["filing_date"].min().date()), "last": str(fa["filing_date"].max().date())}}
    for k, d in st.items():
        cv = d[d["covered"]]
        state_rep[k] = {"events": int(len(d)), "covered": int(len(cv)), "small": int(d["small"].sum()),
                        "small_share_of_covered": round(float(cv["small"].mean()), 3) if len(cv) else None,
                        "firm_issuers_median": float(cv["firm_issuers"].median()) if len(cv) else None,
                        "covered_from": str(cv["date"].min().date()) if len(cv) else None}
    sets = {"hungry_union20_short_smallaud": st["union"][st["union"]["small"]], "formd20_short_smallaud": st["form_d"][st["form_d"]["small"]]}
    refs_e = {"hungry_union20_short": union, "formd20_short": formd_all,
              "hungry_union20_short_covered": st["union"][st["union"]["covered"]], "formd20_short_covered": st["form_d"][st["form_d"]["covered"]],
              "hungry_union20_short_bigaud": st["union"][st["union"]["covered"] & ~st["union"]["small"]],
              "formd20_short_bigaud": st["form_d"][st["form_d"]["covered"] & ~st["form_d"]["small"]]}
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
        a2, b2 = books[k].align(ref_books[b["parent"]], join="inner")
        ok2 = a2.notna() & b2.notna()
        parent_corr[k] = round(float(a2[ok2].corr(b2[ok2])), 3) if ok2.sum() > 100 else None
        info[k]["parent"], info[k]["corr_value"], info[k]["events_selected"], info[k]["names_selected"] = b["parent"], parent_corr[k], int(len(e)), int(e["symbol"].nunique())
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
    for k, b in SPEC["books"].items():
        v, p = res["results"][k], res["references"][b["parent"]]
        if v.get("recent_wf_sharpe") is not None and p.get("recent_wf_sharpe") is not None:
            lift = v["recent_wf_sharpe"] - p["recent_wf_sharpe"]
            v["lift_over_parent"] = round(lift, 3)
            v["exam_earned"] = bool(v["tier_v33"].startswith("passes") or lift > (v.get("recent_wf_se") or 9))
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch136_{k}.csv", header=True)
    row = RG.record(name="batch136", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 136: PCAOB Form AP auditor size (<=100 issuers) on the hungry union and Form D shorts; new data; sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("STATES " + json.dumps(state_rep, default=str))
    print("INFO " + json.dumps(info, default=str))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "month_mean_recent", "monthly_10pct", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd",
            "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "hindsight", "near_stretch", "stretch_2_0", "why",
            "cost_text", "parent_corr", "lift_over_parent", "exam_earned")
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
