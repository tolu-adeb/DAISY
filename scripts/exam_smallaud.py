"""Exam of hungry_union20_short_smallaud (batch 136: the hungry union short on issuers with a small auditor, PCAOB Form AP),
server, report only, 0 trials.

Batch 136 (Dec 8 2026) read 1.84 +/- 0.63 (passes, pre-registered, no hindsight; 19.7%/yr, PF 6.1, drop -8.6%, alpha t
4.68 vs 3.89, DSR 0.996, regimes robust, 3x costs 1.45); the big-auditor half of the same events read 0.79. By the rule
written first (passes tier earns an exam) this is its exam. Marks fixed in docs/29 and MARKS below before any number is
read; one look; nothing selected or tuned. Forward paper is the final exam. The book is rebuilt first and must match
batch 136's stored series within 1e-5 or nothing is scored.
Steps:
  1 halves      events split by ticker (sha256 even/odd); each half >= 0.35 Sharpe and alpha t >= 1.0.
  2 costs       3x trading costs: Sharpe >= 1.0 and excess return > 0.
  3 dsr         deflated Sharpe at the ledger count when the exam runs (509 or more) >= 0.95.
  4 regimes     the every-regime rule (scripts/laptop_regimes.py).
  5 auditor     neighbours, all pre-set: small = <= 50 and <= 200 issuer clients (instead of 100); client count over 180
                and 730 days (instead of 365). Every neighbour keeps a 2020-on Sharpe >= 1.2.
  6 drop        2020-on worst drop no worse than -20%.
  7 remainder   the covered big-auditor events rebuilt: under 0.8 (batch 136 read 0.794: reported, known before the exam).
  8 equal       2020-on Sharpe beside RSP over the same days, when RSP is in data.
  9 windows     informational: Sharpe before 2025-07-01 and from 2025-07-01 on.
Verdict: exam passed = every step with data passes; a pass puts the book on paper under the auto-paper rule.

  cd ~/abg-next && .venv/bin/python scripts/exam_smallaud.py fingerprint | run | selftest   (or the batch runner)
Writes <data>/research/books/exam_smallaud.json and exam_smallaud_<series>.csv. Research, not advice.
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
import auditor_batch136 as A136  # noqa: E402
import hungry_batch81 as B81  # noqa: E402
import hungry_union_batch92 as B92  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import late_hungry_batch90 as B90  # noqa: E402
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
    "dsr": {"trials_min": 509, "min": 0.95},
    "regimes": "laptop_regimes RULE: >=75% of windows positive, >=60% of stress windows positive, |down beta| <= 0.3",
    "auditor": {"neighbours": {"max50": {"max_issuers": 50, "window_days": 365}, "max200": {"max_issuers": 200, "window_days": 365},
                               "win180": {"max_issuers": 100, "window_days": 180}, "win730": {"max_issuers": 100, "window_days": 730}},
                "recent_min": 1.2},
    "drop": {"recent_max_dd_min": -0.20},
    "remainder": {"recent_max": 0.8, "what": "covered union events whose auditor is not small (batch 136 read 0.794, known before the exam)"},
    "equal_weight": {"recent_above_rsp": True, "missing": "not in data (step neither passes nor fails)"},
    "verdict": "exam passed = every step with data passes; tier stays what batch 136 gave; forward paper is the final exam",
}
BOOKS = {"hungry_union20_short_smallaud": {"stored": "batch136_hungry_union20_short_smallaud.csv"}}
SPEC = {"exam": "exam_smallaud", "of": list(BOOKS), "batch136": "0a5c754e40d7b432", "marks": MARKS, "books": BOOKS, "report_only": True, "trials_added": 0,
        "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "split_window": "2025-07-01", "rerun": "first run stopped on a name clash (split), no number read"}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "a136": A136.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Exam smallaud fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def half(sym: str) -> str:
    return "A" if int(hashlib.sha256(str(sym).encode()).hexdigest(), 16) % 2 == 0 else "B"


def split_aud(st: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """auditor_state output -> (small-auditor events, covered big-auditor events)."""
    return st[st["small"]][["symbol", "date"]].sort_values("date"), st[st["covered"] & ~st["small"]][["symbol", "date"]].sort_values("date")


def selftest() -> None:
    fa = pd.DataFrame({"firm_id": [1, 1, 2], "firm_name": list("aab"), "issuer_cik": [10, 11, 20], "filing_date": pd.to_datetime(["2018-03-01", "2018-04-01", "2018-03-05"]),
                       "report_type": ["Issuer"] * 3})
    e = pd.DataFrame({"symbol": ["A", "B", "C"], "date": pd.to_datetime(["2018-05-01"] * 3)})
    st = A136.auditor_state(e, fa, {"A": 10, "B": 20, "C": 99}, {**A136.SMALL, "max_issuers": 1})
    sm, big = split_aud(st)
    assert list(sm["symbol"]) == ["B"] and list(big["symbol"]) == ["A"], (sm, big)           # C has no Form AP: in neither
    assert half("A") in ("A", "B")
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/exam_smallaud.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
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
        sys.exit(f"not registered: write 'Exam smallaud fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    n_tr = max(MARKS["dsr"]["trials_min"], RG.trials())
    bar = NormalDist().inv_cdf(1 - 0.05 / (2 * n_tr))
    folder = data / "research" / "books"
    res_file = folder / "exam_smallaud.json"
    if res_file.exists():
        sys.exit("exam_smallaud already ran; it is one look")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl]
    need += [folder / b["stored"] for b in BOOKS.values()] + [data / A136.SPEC["source"]["store"]]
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
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    F = pd.read_csv(xbrl, low_memory=False)

    def tidy(v: pd.DataFrame) -> pd.DataFrame:                    # batch 136's own event preparation
        v = v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
        return v[v["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date").reset_index(drop=True)

    formd_all = tidy(ev30["form_d"])
    formd, _ = B81.flags(formd_all, F, cik_of)
    raises = pd.concat([formd_all, tidy(ev24["unregistered_sale"]), tidy(ev24["shelf_takedown"])], ignore_index=True)
    late, _ = B90.flags(tidy(ev22["late_filer"]), F, cik_of, raises)
    union = B92.union(formd[formd["burn"] | formd["repeat"]], late[late["burn"] | late["raised"]])
    fa = pd.read_csv(data / A136.SPEC["source"]["store"], parse_dates=["filing_date"])
    rule, bps, borrow = A136.SHORT20, B22.SPEC["bps"], A136.SPEC["borrow_pa"]

    def book(e: pd.DataFrame, zero: bool = False):
        return B22.event_book(e, C, V, spy, rf, rule, {"stock": 0.0, "SPY": 0.0} if zero else bps, borrow)

    def scored(r: pd.Series) -> dict:
        r = r[r.index >= pd.Timestamp(A136.SPEC["score_from"])].dropna()
        if len(r) < 252:
            return {"recent_wf_sharpe": None, "alpha_t": None, "dsr": None, "why": f"{len(r)} sessions"}
        sc = B19.score(r, rf, spy_ret, rsp, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, A136.SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"), "dsr": q.get("dsr")})
        return sc

    keys = ("recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "pf_monthly_recent", "recent_max_dd", "full_wf_sharpe", "alpha_t", "beta", "dsr")
    series, res = {}, {"exam": SPEC["exam"], "fingerprint": fingerprint(), "trials": RG.trials(), "dsr_trials": n_tr, "ledger_t_bar": bar,
                       "last_bar": str(idx[-1].date()), "marks": MARKS, "rsp_source": rsp_src, "books": {}}
    split = pd.Timestamp(SPEC["split_window"])
    for name, b in BOOKS.items():
        out = {"steps": {}}
        st0 = A136.auditor_state(union, fa, cik_of)
        e, rem = split_aud(st0)
        out["states"] = {"union": int(len(union)), "covered": int(st0["covered"].sum()), "small": int(len(e)), "big": int(len(rem))}
        full, info = book(e)
        full0, _ = book(e, zero=True)
        st = pd.read_csv(folder / b["stored"], index_col=0, parse_dates=True)["ret"]
        jj = full.dropna().index.intersection(st.index)
        out["rebuild_check"] = {"max_abs_diff": float((full.reindex(jj) - st.reindex(jj)).abs().max()), "days": int(len(jj))}
        if not out["rebuild_check"]["max_abs_diff"] <= 1e-5 or len(jj) < 1000:
            sys.exit(f"rebuilt {name} does not match batch 136's stored series: {json.dumps(out['rebuild_check'])}; nothing scored")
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
        r = full[full.index >= pd.Timestamp(A136.SPEC["score_from"])].dropna()
        cs = CS.stress(r, CS.cost_from_rerun(r, full0.reindex(r.index)), rf, spy_ret)
        row = (cs.get("by_cost_multiple") or {}).get(f"{MARKS['costs']['multiple']:g}x") or {}
        out["steps"]["costs"] = {"text": CS.as_text(name, cs), "by_multiple": cs.get("by_cost_multiple"),
                                 "passes": bool((row.get("sharpe") or -9) >= MARKS["costs"]["sharpe_min"] and (row.get("excess_pa") or -9) > 0)}
        # 3 dsr
        out["steps"]["dsr"] = {"dsr": base["dsr"], "trials": n_tr, "passes": bool((base["dsr"] or 0) >= MARKS["dsr"]["min"])}
        # 4 regimes
        rg = base.get("regimes") or {}
        out["steps"]["regimes"] = {**rg, "passes": bool(rg.get("robust"))}
        # 5 auditor neighbours
        nb = {}
        for nk, nv in MARKS["auditor"]["neighbours"].items():
            en, _ = split_aud(A136.auditor_state(union, fa, cik_of, {**A136.SMALL, **nv}))
            bn, _ = book(en)
            sn = scored(bn)
            nb[nk] = {"events": int(len(en)), **{k: sn.get(k) for k in keys}, "passes": bool((sn["recent_wf_sharpe"] or -9) >= MARKS["auditor"]["recent_min"])}
        out["steps"]["auditor"] = {"neighbours": nb, "passes": bool(all(v["passes"] for v in nb.values()))}
        # 6 drop
        out["steps"]["drop"] = {"recent_max_dd": base.get("recent_max_dd"), "passes": bool((base.get("recent_max_dd") or -9) >= MARKS["drop"]["recent_max_dd_min"])}
        # 7 remainder: covered big-auditor events
        rb, _ = book(rem)
        series[f"{name}_bigaud_diag"] = rb
        sr = scored(rb)
        out["steps"]["remainder"] = {"events": int(len(rem)), "names": int(rem["symbol"].nunique()), **{k: sr.get(k) for k in keys},
                                     "passes": bool((sr["recent_wf_sharpe"] if sr["recent_wf_sharpe"] is not None else 9) < MARKS["remainder"]["recent_max"])}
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
        v.dropna().rename("ret").to_csv(folder / f"exam_smallaud_{k}.csv", header=True)
    print(json.dumps({"exam": "exam_smallaud", "fingerprint": fingerprint(), "dsr_trials": n_tr, "bar": bar, "rsp": rsp_src,
                      "result_sha256": RG.sha256_file(res_file), "provenance": prov.get("combined")}, default=str))
    for name, out in res["books"].items():
        print(f"BOOK {name} " + json.dumps({"rebuild_check": out["rebuild_check"], "states": out["states"], "events": out["book"]["events"], **{k: out["book"].get(k) for k in keys}}, default=str))
        for h, v in out["steps"]["halves"]["by_half"].items():
            print(f"HALF {name} {h} " + json.dumps({"events": v["events"], "passes": v["passes"], **v["book"]}, default=str))
        print(f"COSTS {name} " + json.dumps({"text": out["steps"]["costs"]["text"], "passes": out["steps"]["costs"]["passes"]}))
        print(f"DSR {name} " + json.dumps(out["steps"]["dsr"]))
        print(f"REGIMES {name} " + json.dumps(out["steps"]["regimes"], default=str))
        print(f"AUDITOR {name} " + json.dumps(out["steps"]["auditor"], default=str))
        print(f"DROP {name} " + json.dumps(out["steps"]["drop"]))
        print(f"REMAINDER {name} " + json.dumps(out["steps"]["remainder"], default=str))
        print(f"EQUAL {name} " + json.dumps(out["steps"]["equal_weight"], default=str))
        print(f"WINDOWS {name} " + json.dumps(out["windows"], default=str))
        print(f"VERDICT {name} " + json.dumps({"exam_passed": out["exam_passed"], "failed_steps": out["failed_steps"]}))


if __name__ == "__main__":
    main()
