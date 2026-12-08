"""Batch 138: two more Form AP joins on the supply-short edge (server, protocol v3.3 rules, v3.4 sample, auto queue,
stocks; data from batch 136's PCAOB Form AP store). Registered first; two trials, ledger 509 -> 511; step run only.

Lessons: batch 136 found the auditor splits the hungry-union short: small-auditor issuers 1.84, big-auditor 0.79 on the
same events. Two questions the data can answer next, both written before any number is read:
  hungry_union20_short_audchg     union events whose issuer CHANGED audit firm in the 365 days before (its latest Form AP
                                  before the event names a firm whose first Form AP for that issuer is within 365 days,
                                  and an earlier Form AP names another firm). Auditor turnover = disagreement or a
                                  cheaper firm; expected the stronger short if the edge is weak-issuer quality.
  rest_smallaud20_short           the NOT-hungry Form D and late-filer events (batch 92's remainder, 0.2-0.4 on its own)
                                  at small auditors (batch 136's rule). Tests whether a small auditor is a marker on its
                                  own or only sharpens hunger.
Same rule as batch 136 (short 20, 2%, cap 50%, SPY hedge); Form AP point in time (filed before the event date).
References (no trial): batch 136's small-auditor union (stored), the union rebuilt (parity with batch 92 >= 0.999 corr).
Expectations, written first: audchg has few events (likely under 200 = "not in data"; if in data, within +/-0.4 of the
union); rest_smallaud 0.3-0.8 (below): small auditor sharpens hunger, not a signal alone. A pass earns an exam.

  cd ~/abg-next && .venv/bin/python scripts/auditor_more_batch138.py fingerprint | run | selftest   (or the batch runner)
Writes research/books/batch138.json and batch138_<book>.csv. Research, not advice.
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

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
SMALL = A136.SMALL
CHANGE = {"window_days": 365, "known": "Form APs filed before the event date"}
SPEC = {
    "batch": "batch138", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "source": {"store": "research/pcaob/form_ap.csv", "from": "batch136 fetch"}, "small": SMALL, "change": CHANGE,
    "books": {"hungry_union20_short_audchg": {"events": "union_change", "rule": SHORT20, "parent": "hungry_union20_short_covered"},
              "rest_smallaud20_short": {"events": "rest_small", "rule": SHORT20, "parent": "rest20_short_covered"}},
    "parity": {"hungry_union20_short": "batch92_hungry_union20_short.csv"},
    "stored_refs": {"hungry_union20_short_smallaud": "batch136_hungry_union20_short_smallaud.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": [],
    "monthly_lines": {"realistic": 0.10, "stretch": 0.20},
    "exam_rule": "passes tier, or above the covered parent by more than one SE",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 509, "this_batch": 2, "alpha": 0.05},
}


def fingerprint() -> str:
    deps = {"b30": B30.fingerprint(), "b81": B81.fingerprint(), "b92": B92.fingerprint(), "a136": A136.fingerprint()}
    return hashlib.sha256(json.dumps({**SPEC, **deps}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 138 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def changed(e: pd.DataFrame, fa: pd.DataFrame, cik_of: dict, days: int = CHANGE["window_days"]) -> pd.Series:
    """True where the issuer's audit firm at the event (latest Form AP filed before it) first audited it within `days`
    before the event and an earlier Form AP of the issuer names another firm."""
    fa = fa[~fa["report_type"].astype(str).str.startswith(SMALL["skip_report_type"])].sort_values("filing_date")
    by_cik = {c: d[["filing_date", "firm_id"]].reset_index(drop=True) for c, d in fa.groupby("issuer_cik")}
    out = []
    for sym, d in zip(e["symbol"], e["date"]):
        h = by_cik.get(cik_of.get(sym))
        h = h[h["filing_date"] < d] if h is not None else None
        if h is None or len(h) < 2:
            out.append(False)
            continue
        f = h["firm_id"].iloc[-1]
        first = h.loc[h["firm_id"] == f, "filing_date"].min()
        out.append(bool((h["firm_id"] != f).any() and h.loc[h["filing_date"] < first, "firm_id"].ne(f).any() and first >= d - pd.Timedelta(days=days)))
    return pd.Series(out, index=e.index, dtype=bool)


def selftest() -> None:
    fa = pd.DataFrame({"firm_id": [1, 2, 3, 3], "issuer_cik": [10, 10, 20, 20], "report_type": ["Issuer"] * 4,
                       "filing_date": pd.to_datetime(["2018-03-01", "2019-03-01", "2018-03-01", "2019-03-01"])})
    e = pd.DataFrame({"symbol": ["A", "A", "B", "A"], "date": pd.to_datetime(["2019-02-01", "2019-06-01", "2019-06-01", "2020-06-01"])})
    ch = changed(e, fa, {"A": 10, "B": 20})
    assert list(ch) == [False, True, False, False], ch          # A before its switch; A 3 months after; B never; A 15 months after
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/auditor_more_batch138.py fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 138 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch138", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch138.json"
    if res_file.exists():
        sys.exit("batch 138 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    store = data / SPEC["source"]["store"]
    par = {k: folder / v for k, v in SPEC["parity"].items()}
    sref = {k: folder / v for k, v in SPEC["stored_refs"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl, store] + list(par.values()) + list(sref.values())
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
    rest = B92.union(formd[~(formd["burn"] | formd["repeat"])], late[~(late["burn"] | late["raised"])])
    rest = rest[~rest.set_index(["symbol", "date"]).index.isin(union.set_index(["symbol", "date"]).index)].reset_index(drop=True)
    su, sr = A136.auditor_state(union, fa, cik_of), A136.auditor_state(rest, fa, cik_of)
    su["changed"] = changed(su, fa, cik_of)
    state_rep = {"form_ap": {"rows": int(len(fa)), "last": str(fa["filing_date"].max().date())},
                 "union": {"events": int(len(su)), "covered": int(su["covered"].sum()), "changed": int(su["changed"].sum()), "small": int(su["small"].sum())},
                 "rest": {"events": int(len(sr)), "covered": int(sr["covered"].sum()), "small": int(sr["small"].sum())}}
    sets = {"hungry_union20_short_audchg": su[su["changed"]], "rest_smallaud20_short": sr[sr["small"]]}
    refs_e = {"hungry_union20_short": union, "hungry_union20_short_covered": su[su["covered"]], "hungry_union20_short_nochg": su[su["covered"] & ~su["changed"]],
              "rest20_short_covered": sr[sr["covered"]], "rest20_short_bigaud": sr[sr["covered"] & ~sr["small"]]}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]

    def build(e: pd.DataFrame, bps) -> tuple[pd.Series, dict]:
        return B22.event_book(e[["symbol", "date"]].sort_values("date"), C, V, spy, rf, SHORT20, bps, SPEC["borrow_pa"])

    ref_books = {k: build(e, B22.SPEC["bps"])[0] for k, e in refs_e.items()}
    ref_books.update({k: pd.read_csv(p, index_col=0, parse_dates=True)["ret"] for k, p in sref.items()})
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
        v.dropna().rename("ret").to_csv(folder / f"batch138_{k}.csv", header=True)
    row = RG.record(name="batch138", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 138: Form AP auditor change on the hungry union; small auditor on the not-hungry remainder; sample to 2026-11")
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
