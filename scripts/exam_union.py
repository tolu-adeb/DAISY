"""Exam of hungry_union20_short (batch 92's one sleeve for every hungry issuer), server, report only, 0 trials.

Batch 92 (Dec 8 2026) shorted every hungry issuer: a Form D by a cash burner or a repeat raiser (batch 81's rule) OR an
NT 10-K/10-Q by a cash burner or an issuer that raised (Form D, 8-K 3.02, 424B5) in the prior 365 days (batch 90's
rule). It read 1.79 (passes, pre-registered, no hindsight; 27.3%/yr, 2.1% a month, drop -14.1%, 1,588 events). By the
rule written before batch 65 ran, a book at the passes tier earns an exam, and this is it. Pass marks are fixed in
docs/29 and in MARKS below before any number is read; one look; nothing is selected, reweighted or tuned. No sealed
window (protocol v3.4); the forward paper record is the final exam. The book is rebuilt first and must match batch
92's stored series within 1e-5 or nothing is scored.
Steps:
  1 halves      events split by ticker (sha256 even/odd); the book rebuilt on each half.
  2 costs       1x/2x/3x trading costs (borrow and spread at 1x).
  3 dsr         deflated Sharpe at the ledger count when the exam runs (453 or more).
  4 regimes     the every-regime rule (scripts/laptop_regimes.py).
  5 state       neighbours, all pre-set, applied to both legs: filing window 300 and 500 days instead of 400 (repeat and
                raise window 365); repeat/raise window 180 and 730 days instead of 365 (filing window 400). Every
                neighbour must keep a 2020-on Sharpe of at least 1.0.
  6 drop        2020-on worst drop no worse than -20%.
  7 parent      daily correlation with formd_hungry20_short since 2020 (reported) and the remainder, Form D and NT
                filers that are not hungry (no-state names included), rebuilt: must read under 0.8.
  8 equal       2020-on Sharpe beside RSP over the same days, when RSP is in data.
  9 windows     informational: Sharpe before 2025-07-01 and from 2025-07-01 on.
Verdict: exam passed = every step with data passes; the tier stays passes; a passed exam makes the book a paper-track
candidate (Toluwani's yes) beside formd_hungry20_short, not a replacement.

  cd ~/abg-next && .venv/bin/python scripts/exam_union.py fingerprint | run | selftest   (or the batch runner)
Writes <data>/research/books/exam_union.json and exam_union_<series>.csv. Research, not advice.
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
import exam_fastburn as XF  # noqa: E402
import hungry_batch81 as B81  # noqa: E402
import hungry_union_batch92 as B92  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import serial_raise_batch71 as B71  # noqa: E402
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
    "dsr": {"trials_min": 453, "min": 0.95},
    "regimes": "laptop_regimes RULE: >=75% of windows positive, >=60% of stress windows positive, |down beta| <= 0.3",
    "state": {"neighbours": {"days300": {"max_days": 300, "repeat_days": 365}, "days500": {"max_days": 500, "repeat_days": 365},
                             "rep180": {"max_days": 400, "repeat_days": 180}, "rep730": {"max_days": 400, "repeat_days": 730}},
              "recent_min": 1.0},
    "drop": {"recent_max_dd_min": -0.20},
    "parent": {"remainder_recent_max": 0.8, "remainder": "Form D and NT filers that are not hungry (no-state included)", "corr_reported_only": True},
    "equal_weight": {"recent_above_rsp": True, "missing": "not in data (step neither passes nor fails)"},
    "verdict": "exam passed = every step with data passes; tier stays what batch 92 gave; forward paper is the final exam",
}
BOOKS = {"hungry_union20_short": {"parent": "union", "stored": "batch92_hungry_union20_short.csv", "parent_stored": "batch81_formd_hungry20_short.csv",
                                  "max_days": 400, "repeat_days": 365}}
SPEC = {"exam": "exam_union", "of": list(BOOKS), "batch81": "a2c1896814515977", "batch92": "3e9f74633f3a3553", "marks": MARKS, "books": BOOKS, "report_only": True, "trials_added": 0,
        "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "split_window": "2025-07-01"}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b81": B81.fingerprint(), "b92": B92.fingerprint(), "b71": B71.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Exam union fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def half(sym: str) -> str:
    return "A" if int(hashlib.sha256(str(sym).encode()).hexdigest(), 16) % 2 == 0 else "B"


def select(events: pd.DataFrame, F: pd.DataFrame, cik_of: dict[str, int], max_days: int, repeat_days: int) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Batch 81's selection with the two windows as parameters: (hungry events, remainder events, counts)."""
    e = events[["symbol", "date"]].drop_duplicates().copy().reset_index(drop=True)
    e["date"] = pd.to_datetime(e["date"])
    j = XF.state_join(e, F, cik_of, max_days, -0.25)
    burn_keys = set(zip(j.loc[j["state"] == "burn", "symbol"], j.loc[j["state"] == "burn", "date"]))
    e["burn"] = [(a, b) in burn_keys for a, b in zip(e["symbol"], e["date"])]
    e["repeat"] = B71.repeat_flag(e, repeat_days).astype(bool)
    pick = e["burn"] | e["repeat"]
    counts = {"events": int(len(e)), "burn": int(e["burn"].sum()), "repeat": int(e["repeat"].sum()), "hungry": int(pick.sum()), "remainder": int((~pick).sum())}
    return e[pick][["symbol", "date"]].sort_values("date"), e[~pick][["symbol", "date"]].sort_values("date"), counts


def select_late(events: pd.DataFrame, raises: pd.DataFrame, F: pd.DataFrame, cik_of: dict[str, int], max_days: int, raise_days: int) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Batch 90's late-filer selection with the two windows as parameters: burner OR raised strictly before within raise_days."""
    e = events[["symbol", "date"]].drop_duplicates().copy().reset_index(drop=True)
    e["date"] = pd.to_datetime(e["date"])
    j = XF.state_join(e, F, cik_of, max_days, -0.25)
    burn_keys = set(zip(j.loc[j["state"] == "burn", "symbol"], j.loc[j["state"] == "burn", "date"]))
    e["burn"] = [(a, b) in burn_keys for a, b in zip(e["symbol"], e["date"])]
    r = raises[["symbol", "date"]].drop_duplicates().assign(date=lambda d: pd.to_datetime(d["date"])).rename(columns={"date": "raised_on"})
    m = pd.merge_asof(e.sort_values("date").reset_index(), r.sort_values("raised_on"), left_on="date", right_on="raised_on", by="symbol",
                      direction="backward", allow_exact_matches=False, tolerance=pd.Timedelta(days=raise_days))
    e["raised"] = m.set_index("index")["raised_on"].notna().reindex(e.index).fillna(False).astype(bool)
    pick = e["burn"] | e["raised"]
    counts = {"events": int(len(e)), "burn": int(e["burn"].sum()), "raised": int(e["raised"].sum()), "hungry": int(pick.sum()), "remainder": int((~pick).sum())}
    return e[pick][["symbol", "date"]], e[~pick][["symbol", "date"]], counts


def select_union(pe: tuple, F: pd.DataFrame, cik_of: dict[str, int], max_days: int, repeat_days: int) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """pe = (Form D events, NT events, raise events). Hungry union and the not-hungry remainder, one event a name a day."""
    fd, lf, raises = pe
    h1, r1, c1 = select(fd, F, cik_of, max_days, repeat_days)
    h2, r2, c2 = select_late(lf, raises, F, cik_of, max_days, repeat_days)
    hu = B92.union(h1, h2)
    rem = B92.union(r1, r2)
    rem = rem[~rem.set_index(["symbol", "date"]).index.isin(hu.set_index(["symbol", "date"]).index)]   # a name-day hungry on either leg is hungry
    return hu, rem, {"form_d": c1, "late_filer": c2, "union": int(len(hu)), "remainder": int(len(rem))}


def selftest() -> None:
    """Toy data: A's filing is 300 d before its first event (burn) and 448 d before its second (too old; repeat); B repeats inside 365 d only; D neither."""
    ev = pd.DataFrame({"symbol": ["A", "B", "A", "B", "D"], "date": pd.to_datetime(["2021-01-04", "2021-02-01", "2021-06-01", "2021-08-02", "2021-09-01"])})
    F = pd.DataFrame({"cik": [1], "filed": pd.to_datetime(["2020-03-10"]), "net_income": [-5.0], "ocf": [-4.0], "ocf_days": [365], "assets": [10.0]})
    cik_of = {"A": 1, "B": 2, "D": 3}
    h, r, c = select(ev, F, cik_of, 400, 365)
    assert c == {"events": 5, "burn": 1, "repeat": 2, "hungry": 3, "remainder": 2}, c           # A first (burn), A second + B second (repeat); B first + D remain
    assert set(r["symbol"]) == {"B", "D"} and len(h) == 3, (h, r)
    h2, _, c2 = select(ev, F, cik_of, 200, 365)                                                   # 200-day window: A's filing is too old to count
    assert c2["burn"] == 0 and c2["hungry"] == 2, c2
    _, _, c3 = select(ev, F, cik_of, 400, 100)                                                    # 100-day repeat window: B's 182-day gap no longer repeats
    assert c3["repeat"] == 0 and c3["hungry"] == 1, c3
    lf = pd.DataFrame({"symbol": ["A", "D", "E"], "date": pd.to_datetime(["2021-06-01", "2021-09-01", "2021-09-01"])})
    raises = pd.DataFrame({"symbol": ["E"], "date": pd.to_datetime(["2021-05-01"])})
    hl, rl, cl = select_late(lf, raises, F, cik_of, 400, 365)
    assert set(hl["symbol"]) == {"E"} and set(rl["symbol"]) == {"A", "D"}, (hl, rl)         # A's filing is 448 d old at 2021-06-01
    hu, rem, cu = select_union((ev, lf, raises), F, cik_of, 400, 365)
    assert cu["union"] == 4 and set(map(tuple, hu[["symbol"]].values.tolist())) == {("A",), ("B",), ("E",)}, hu
    assert ("A", pd.Timestamp("2021-06-01")) in set(zip(hu["symbol"], hu["date"])) and ("A", pd.Timestamp("2021-06-01")) not in set(zip(rem["symbol"], rem["date"])), rem
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/exam_union.py fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Exam union fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    n_tr = max(MARKS["dsr"]["trials_min"], RG.trials())
    bar = NormalDist().inv_cdf(1 - 0.05 / (2 * n_tr))
    folder = data / "research" / "books"
    res_file = folder / "exam_union.json"
    if res_file.exists():
        sys.exit("exam_union already ran; it is one look")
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
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    cut = lambda v: v[pd.to_datetime(v["date"]) <= end]                                                      # noqa: E731
    raises = pd.concat([cut(ev30["form_d"])[["symbol", "date"]], cut(ev24["unregistered_sale"])[["symbol", "date"]], cut(ev24["shelf_takedown"])[["symbol", "date"]]])
    parents = {"union": (cut(ev30["form_d"]), cut(ev22["late_filer"]), raises)}
    F = pd.read_csv(xbrl, low_memory=False)
    rule, bps, borrow = B92.SPEC["books"]["hungry_union20_short"]["rule"], B22.SPEC["bps"], B92.SPEC["borrow_pa"]

    def book(e: pd.DataFrame, zero: bool = False):
        return B22.event_book(e, C, V, spy, rf, rule, {"stock": 0.0, "SPY": 0.0} if zero else bps, borrow)

    def scored(r: pd.Series) -> dict:
        r = r[r.index >= pd.Timestamp(B81.SPEC["score_from"])].dropna()
        if len(r) < 252:
            return {"recent_wf_sharpe": None, "alpha_t": None, "dsr": None, "why": f"{len(r)} sessions"}
        sc = B19.score(r, rf, spy_ret, rsp, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, B81.SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"), "dsr": q.get("dsr")})
        return sc

    keys = ("recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "pf_monthly_recent", "recent_max_dd", "full_wf_sharpe", "alpha_t", "beta", "dsr")
    series, res = {}, {"exam": SPEC["exam"], "fingerprint": fingerprint(), "trials": RG.trials(), "dsr_trials": n_tr, "ledger_t_bar": bar,
                       "last_bar": str(idx[-1].date()), "marks": MARKS, "rsp_source": rsp_src, "books": {}}
    split = pd.Timestamp(SPEC["split_window"])
    for name, b in BOOKS.items():
        out = {"steps": {}}
        pe = parents[b["parent"]]
        e, rem, out["states"] = select_union(pe, F, cik_of, b["max_days"], b["repeat_days"])
        full, info = book(e)
        full0, _ = book(e, zero=True)
        st = pd.read_csv(folder / b["stored"], index_col=0, parse_dates=True)["ret"]
        jj = full.dropna().index.intersection(st.index)
        out["rebuild_check"] = {"max_abs_diff": float((full.reindex(jj) - st.reindex(jj)).abs().max()), "days": int(len(jj))}
        if not out["rebuild_check"]["max_abs_diff"] <= 1e-5 or len(jj) < 1000:
            sys.exit(f"rebuilt {name} does not match batch 92's stored series: {json.dumps(out['rebuild_check'])}; nothing scored")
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
        r = full[full.index >= pd.Timestamp(B81.SPEC["score_from"])].dropna()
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
            en, _, _ = select_union(pe, F, cik_of, nv["max_days"], nv["repeat_days"])
            bn, _ = book(en)
            sn = scored(bn)
            nb[nk] = {"events": int(len(en)), **{k: sn.get(k) for k in keys}, "passes": bool((sn["recent_wf_sharpe"] or -9) >= MARKS["state"]["recent_min"])}
        out["steps"]["state"] = {"neighbours": nb, "passes": bool(all(v["passes"] for v in nb.values()))}
        # 6 drop
        out["steps"]["drop"] = {"recent_max_dd": base.get("recent_max_dd"), "passes": bool((base.get("recent_max_dd") or -9) >= MARKS["drop"]["recent_max_dd_min"])}
        # 7 parent: correlation and the neither-burning-nor-repeating remainder
        ps = pd.read_csv(folder / b["parent_stored"], index_col=0, parse_dates=True)["ret"]
        since = pd.Timestamp(B19.SPEC["recent_from"])
        pj = pd.concat([full.rename("a"), ps.rename("b")], axis=1).dropna()
        pj = pj[pj.index >= since]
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
        v.dropna().rename("ret").to_csv(folder / f"exam_union_{k}.csv", header=True)
    print(json.dumps({"exam": "exam_union", "fingerprint": fingerprint(), "dsr_trials": n_tr, "bar": bar, "rsp": rsp_src,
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
