"""Exam of formd_fastburn20_short (batch 65's fast-burner variant of the Form D short), server, report only, 0 trials.

Batch 65 (Dec 7 2026) split the Form D cash burners by burn speed: sellers whose latest 10-K/10-Q showed a net loss and
negative operating cash flow, and whose annualised operating cash burn was a quarter or more of total assets
(burn rate = ocf * (365.25 / ocf_days) / assets <= -0.25), read 1.75 (passes, variant); the slow burners 0.36. By the
rule written before batch 65 ran, a variant that reaches the passes tier earns an exam, and this is it. Pass marks are
fixed in docs/29 and in MARKS below before any number is read; one look; nothing is selected, reweighted or tuned.
There is no sealed window (protocol v3.4); July 2025 to November 2026 was the grandparent's one holdout look, so no
step is out of sample; the forward paper record is the final exam. The book is rebuilt first and must match batch 65's
stored series within 1e-5 or nothing is scored.
Steps:
  1 halves      events split by ticker (sha256 even/odd); the fast-burn book rebuilt on each half.
  2 costs       1x/2x/3x trading costs (borrow and spread at 1x).
  3 dsr         deflated Sharpe at the ledger count when the exam runs (388 or more).
  4 regimes     the every-regime rule (scripts/laptop_regimes.py).
  5 state       the speed rule's neighbours, all pre-set: fast threshold -0.20 and -0.30 of assets a year instead of
                -0.25; filing window 300 and 500 days instead of 400 (threshold -0.25). Every neighbour must keep a
                2020-on Sharpe of at least 1.0; a threshold that works at one setting only is a fitted threshold.
  6 drop        2020-on worst drop no worse than -20%.
  7 parent      daily correlation with the parent (formd_burn20_short) since 2020 (reported) and the remainder, the
                slow burners (burning, rate above -0.25), rebuilt: the speed split does something only if the remainder
                reads under 0.8. Burners with no usable rate (assets or ocf_days missing) are in neither book and are
                counted.
  8 equal       2020-on Sharpe beside RSP over the same days, when RSP is in data.
  9 windows     informational, not a step: Sharpe before 2025-07-01 and from 2025-07-01 on (seen for the grandparent).
Verdict: exam passed = every step with data passes; the tier stays what batch 65 gave it (passes, variant); a passed
exam makes the book a candidate beside formd_burn20_short and formd20_short, not a replacement.

  cd ~/abg-next && .venv/bin/python scripts/exam_fastburn.py fingerprint | run   (or the batch runner)
Writes <data>/research/books/exam_fastburn.json and exam_fastburn_<series>.csv. Research, not advice.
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
import burn_state_batch62 as B62  # noqa: E402
import burn_filters_batch65 as B65  # noqa: E402
import numpy as np  # noqa: E402
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
MARKS = {
    "halves": {"book_recent_min": 0.35, "book_alpha_t_min": 1.0},
    "costs": {"multiple": 3.0, "sharpe_min": 1.0, "excess_positive": True},
    "dsr": {"trials_min": 388, "min": 0.95},
    "regimes": "laptop_regimes RULE: >=75% of windows positive, >=60% of stress windows positive, |down beta| <= 0.3",
    "state": {"neighbours": {"fast020": {"max_days": 400, "fast_max": -0.20}, "fast030": {"max_days": 400, "fast_max": -0.30},
                             "days300": {"max_days": 300, "fast_max": -0.25}, "days500": {"max_days": 500, "fast_max": -0.25}},
              "recent_min": 1.0},
    "drop": {"recent_max_dd_min": -0.20},
    "parent": {"remainder_recent_max": 0.8, "remainder": "slow burners (burn rate > -0.25)", "corr_reported_only": True},
    "equal_weight": {"recent_above_rsp": True, "missing": "not in data (step neither passes nor fails)"},
    "verdict": "exam passed = every step with data passes; tier stays what batch 65 gave; forward paper is the final exam",
}
BOOKS = {"formd_fastburn20_short": {"parent": "formd", "stored": "batch65_formd_fastburn20_short.csv", "parent_stored": "batch62_formd_burn20_short.csv",
                                    "fast_max": -0.25, "max_days": 400}}
SPEC = {"exam": "exam_fastburn", "of": list(BOOKS), "batch65": "bca7887bf18b0576", "batch62": "6804882d2c66d861", "marks": MARKS, "books": BOOKS, "report_only": True, "trials_added": 0,
        "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "split_window": "2025-07-01"}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b62": B62.fingerprint(), "b65": B65.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Exam fastburn fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def half(sym: str) -> str:
    return "A" if int(hashlib.sha256(str(sym).encode()).hexdigest(), 16) % 2 == 0 else "B"


def state_join(events: pd.DataFrame, F: pd.DataFrame, cik_of: dict[str, int], max_days: int, fast_max: float) -> pd.DataFrame:
    """Batch 65's join with the filing window and the fast threshold as parameters. state in {burn, noburn, no state};
    speed in {fast, slow, none} (none = burning but assets or ocf_days unusable)."""
    e = events[["symbol", "date"]].drop_duplicates().copy()
    e["date"] = pd.to_datetime(e["date"])
    e["cik"] = e["symbol"].map(cik_of).fillna(-1).astype(int)
    f = F.dropna(subset=["net_income", "ocf"])[["cik", "filed", "net_income", "ocf", "ocf_days", "assets"]].copy()
    f["filed"] = pd.to_datetime(f["filed"])
    f["cik"] = f["cik"].astype(int)
    j = pd.merge_asof(e.sort_values("date"), f.sort_values("filed"), left_on="date", right_on="filed", by="cik", direction="backward",
                      tolerance=pd.Timedelta(days=max_days))
    has = j["filed"].notna()
    burn = has & (j["net_income"] < 0) & (j["ocf"] < 0)
    j["state"] = "no state"
    j.loc[has & ~burn, "state"] = "noburn"
    j.loc[burn, "state"] = "burn"
    okr = burn & (j["assets"] > 0) & (j["ocf_days"] > 0)
    j["burn_rate"] = np.where(okr, j["ocf"] * (365.25 / j["ocf_days"]) / j["assets"], np.nan)
    j["speed"] = np.where(okr & (j["burn_rate"] <= fast_max), "fast", np.where(okr, "slow", "none"))
    return j


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/exam_fastburn.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"exam": SPEC["exam"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    import laptop_batch19 as B19
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Exam fastburn fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    n_tr = max(MARKS["dsr"]["trials_min"], RG.trials())
    bar = NormalDist().inv_cdf(1 - 0.05 / (2 * n_tr))
    folder = data / "research" / "books"
    res_file = folder / "exam_fastburn.json"
    if res_file.exists():
        sys.exit("exam_fastburn already ran; it is one look")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl]
    need += [folder / b["stored"] for b in BOOKS.values()] + [folder / b["parent_stored"] for b in BOOKS.values()]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    prov = RG.provenance(Path(__file__), need, base=data)
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    E = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = E["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    rsp, rsp_src = None, "not in data"
    if "RSP" in E.columns and E["RSP"].notna().sum() > 252:
        rsp, rsp_src = E["RSP"].pct_change(fill_method=None), "etf26"
    else:
        for src in (data / "research" / "wide" / "close.pkl", data / "research" / "stock6" / "close_extra.pkl"):
            try:
                x = pd.read_pickle(src)
                if "RSP" in x.columns and x["RSP"].notna().sum() > 252:
                    r_ = x["RSP"].sort_index().reindex(idx).pct_change(fill_method=None)
                    rsp = r_ if rsp is None else rsp.combine_first(r_)
                    rsp_src = "Alpaca bars in the wide pool files"
            except Exception:
                continue
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    cik_of = {sym: int(v["cik"]) for sym, v in sic.items() if sym in kept and v and v.get("cik")}
    ev30, _ = B30.all_events(data, sic, kept)
    parents = {"formd": ev30["form_d"]}
    parents = {k: v[pd.to_datetime(v["date"]) <= end] for k, v in parents.items()}
    F = pd.read_csv(xbrl, low_memory=False)
    rule, bps, borrow = B62.SPEC["rule"], B22.SPEC["bps"], B62.SPEC["borrow_pa"]

    def book(e: pd.DataFrame, zero: bool = False):
        return B22.event_book(e, C, V, spy, rf, rule, {"stock": 0.0, "SPY": 0.0} if zero else bps, borrow)

    def scored(r: pd.Series) -> dict:
        r = r[r.index >= pd.Timestamp(B62.SPEC["score_from"])].dropna()
        if len(r) < 252:
            return {"recent_wf_sharpe": None, "alpha_t": None, "dsr": None, "why": f"{len(r)} sessions"}
        sc = B19.score(r, rf, spy_ret, rsp, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, B62.SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"), "dsr": q.get("dsr")})
        return sc

    keys = ("recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "pf_monthly_recent", "recent_max_dd", "full_wf_sharpe", "alpha_t", "beta", "dsr")
    series, res = {}, {"exam": SPEC["exam"], "fingerprint": fingerprint(), "trials": RG.trials(), "dsr_trials": n_tr, "ledger_t_bar": bar,
                       "last_bar": str(idx[-1].date()), "marks": MARKS, "rsp_source": rsp_src, "books": {}}
    split = pd.Timestamp(SPEC["split_window"])
    for name, b in BOOKS.items():
        out = {"steps": {}}
        pe = parents[b["parent"]]
        j = state_join(pe, F, cik_of, b["max_days"], b["fast_max"])
        e = j[j["speed"] == "fast"][["symbol", "date"]].sort_values("date")
        out["states"] = {"events": int(len(j)), "burn": int((j["state"] == "burn").sum()), "fast": int((j["speed"] == "fast").sum()),
                         "slow": int((j["speed"] == "slow").sum()), "burn_without_rate": int(((j["state"] == "burn") & (j["speed"] == "none")).sum()),
                         "burn_rate_median": float(j["burn_rate"].median()) if j["burn_rate"].notna().any() else None}
        full, info = book(e)
        full0, _ = book(e, zero=True)
        st = pd.read_csv(folder / b["stored"], index_col=0, parse_dates=True)["ret"]
        jj = full.dropna().index.intersection(st.index)
        out["rebuild_check"] = {"max_abs_diff": float((full.reindex(jj) - st.reindex(jj)).abs().max()), "days": int(len(jj))}
        if not out["rebuild_check"]["max_abs_diff"] <= 1e-5 or len(jj) < 1000:
            sys.exit(f"rebuilt {name} does not match batch 65's stored series: {json.dumps(out['rebuild_check'])}; nothing scored")
        base = scored(full)
        out["book"] = {**{k: base.get(k) for k in keys}, "info": info, "events": int(len(e)), "names": int(e["symbol"].nunique())}
        # 1 halves
        hv = {}
        for h in ("A", "B"):
            eh = e[e["symbol"].map(half) == h]
            bh, inf = book(eh)
            series[f"{name}_{h}"] = bh
            sb = scored(bh)
            ok = bool((sb["recent_wf_sharpe"] or -9) >= MARKS["halves"]["book_recent_min"] and (sb["alpha_t"] or -9) >= MARKS["halves"]["book_alpha_t_min"])
            hv[h] = {"events": int(len(eh)), "names": int(eh["symbol"].nunique()), "book": {k: sb.get(k) for k in keys}, "passes": ok}
        out["steps"]["halves"] = {"by_half": hv, "passes": bool(all(v["passes"] for v in hv.values()))}
        # 2 costs
        r = full[full.index >= pd.Timestamp(B62.SPEC["score_from"])].dropna()
        cs = CS.stress(r, CS.cost_from_rerun(r, full0.reindex(r.index)), rf, spy_ret)
        row = (cs.get("by_cost_multiple") or {}).get(f"{MARKS['costs']['multiple']:g}x") or {}
        out["steps"]["costs"] = {"text": CS.as_text(name, cs), "by_multiple": cs.get("by_cost_multiple"),
                                 "passes": bool((row.get("sharpe") or -9) >= MARKS["costs"]["sharpe_min"] and (row.get("excess_pa") or -9) > 0)}
        # 3 dsr
        out["steps"]["dsr"] = {"dsr": base["dsr"], "trials": n_tr, "passes": bool((base["dsr"] or 0) >= MARKS["dsr"]["min"])}
        # 4 regimes
        rg = base.get("regimes") or {}
        out["steps"]["regimes"] = {**rg, "passes": bool(rg.get("robust"))}
        # 5 state neighbours
        nb = {}
        for nk, nv in MARKS["state"]["neighbours"].items():
            jn = state_join(pe, F, cik_of, nv["max_days"], nv["fast_max"])
            en = jn[jn["speed"] == "fast"][["symbol", "date"]].sort_values("date")
            bn, _ = book(en)
            sn = scored(bn)
            nb[nk] = {"events": int(len(en)), **{k: sn.get(k) for k in keys}, "passes": bool((sn["recent_wf_sharpe"] or -9) >= MARKS["state"]["recent_min"])}
        out["steps"]["state"] = {"neighbours": nb, "passes": bool(all(v["passes"] for v in nb.values()))}
        # 6 drop
        out["steps"]["drop"] = {"recent_max_dd": base.get("recent_max_dd"), "passes": bool((base.get("recent_max_dd") or -9) >= MARKS["drop"]["recent_max_dd_min"])}
        # 7 parent: correlation and the non-burning remainder
        ps = pd.read_csv(folder / b["parent_stored"], index_col=0, parse_dates=True)["ret"]
        since = pd.Timestamp(B19.SPEC["recent_from"])
        pj = pd.concat([full.rename("a"), ps.rename("b")], axis=1).dropna()
        pj = pj[pj.index >= since]
        rem = j[j["speed"] == "slow"][["symbol", "date"]].sort_values("date")
        rb, ri = book(rem)
        series[f"{name}_remainder_diag"] = rb
        sr = scored(rb)
        out["steps"]["parent"] = {"corr_since_2020": float(pj["a"].corr(pj["b"])) if len(pj) > 100 else None, "days": int(len(pj)),
                                  "remainder": {"events": int(len(rem)), "names": int(rem["symbol"].nunique()), **{k: sr.get(k) for k in keys}},
                                  "passes": bool((sr["recent_wf_sharpe"] if sr["recent_wf_sharpe"] is not None else 9) < MARKS["parent"]["remainder_recent_max"])}
        # 8 equal weight
        ew = base.get("equal_weight_recent_sharpe")
        out["steps"]["equal_weight"] = {"rsp_recent_sharpe": ew, "recent_sharpe": base["recent_wf_sharpe"], "source": rsp_src,
                                        "passes": None if ew is None else bool(base["recent_wf_sharpe"] > ew)}
        # 9 windows (informational)
        rr = full.dropna()
        out["windows"] = {"before_2025_07": {k: scored(rr[rr.index < split]).get(k) for k in ("recent_wf_sharpe", "recent_cagr", "recent_max_dd")},
                          "from_2025_07_seen_for_parent": ES.sharpe_se((rr[rr.index >= split] - rf.reindex(rr.index)[rr.index >= split]).dropna()) if hasattr(ES, "sharpe_se") else None}
        done = [v["passes"] for v in out["steps"].values() if v["passes"] is not None]
        out["exam_passed"] = bool(done and all(done))
        out["failed_steps"] = [k for k, v in out["steps"].items() if v["passes"] is False]
        res["books"][name] = out
        series[name] = full
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"exam_fastburn_{k}.csv", header=True)
    print(json.dumps({"exam": "exam_fastburn", "fingerprint": fingerprint(), "dsr_trials": n_tr, "bar": bar, "rsp": rsp_src,
                      "result_sha256": RG.sha256_file(res_file), "provenance": prov.get("combined")}, default=str))
    for name, out in res["books"].items():
        print(f"BOOK {name} " + json.dumps({"rebuild_check": out["rebuild_check"], "states": out["states"], "events": out["book"]["events"], **{k: out["book"].get(k) for k in keys}}, default=str))
        for h, v in out["steps"]["halves"]["by_half"].items():
            print(f"HALF {name} {h} " + json.dumps({"events": v["events"], "passes": v["passes"], **v["book"]}, default=str))
        print(f"COSTS {name} " + json.dumps({"text": out["steps"]["costs"]["text"], "passes": out["steps"]["costs"]["passes"]}))
        print(f"DSR {name} " + json.dumps(out["steps"]["dsr"]))
        print(f"REGIMES {name} " + json.dumps(out["steps"]["regimes"], default=str))
        print(f"STATE {name} " + json.dumps(out["steps"]["state"], default=str))
        print(f"DROP {name} " + json.dumps(out["steps"]["drop"]))
        print(f"PARENT {name} " + json.dumps(out["steps"]["parent"], default=str))
        print(f"EQUAL {name} " + json.dumps(out["steps"]["equal_weight"], default=str))
        print(f"WINDOWS {name} " + json.dumps(out["windows"], default=str))
        print(f"VERDICT {name} " + json.dumps({"exam_passed": out["exam_passed"], "failed_steps": out["failed_steps"]}))


if __name__ == "__main__":
    main()
