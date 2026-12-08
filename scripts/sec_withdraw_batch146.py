"""Batch 146: withdrawn registrations and employee-share registrations at hungry issuers (server, protocol v3.3 rules,
v3.4 sample, auto queue, stocks). New data: EDGAR form.idx rows for Form RW and S-8 (never used before), pool CIKs only.
Registered first; three trials, ledger 517 -> 520; steps fetch + run.

Lessons (docs/lessons-stocks.md): fresh share supply by small, hungry issuers is the edge; the filing notice carries it
(burn state alone is no signal); the auditor family is mapped (b144). Two filings not yet tested touch the same story:
  rw20_short          Form RW (the company withdraws a registration statement), at most one per company per 90 days:
                      an abandoned raise. Short 20 sessions.
  rw_hungry20_short   the same events where the issuer is a cash burner at the time (batch 62 burn state via batch 81
                      flags): a hungry issuer that failed to raise in public must raise worse, or shrink.
  s8_hungry20_short   Form S-8 (shares registered for employee pay plans), at most one per company per 180 days, at a cash
                      burner: a hungry issuer paying staff in new stock. Short 20 sessions.
Same rule as batches 136-144 (short 20, 2% an event, short gross cap 50%, SPY hedge, borrow 5%, 10 bps a side); events
need bars; fewer than 200 events used reads "not in data" (trial still counts). References (no trial): hungry_union20_short
rebuilt (must match its stored series, else nothing is scored) and rw/s8 without the hunger filter where not a trial.
Expectations, written first: rw20_short 0.3-0.8 (many withdrawals are benign: a merger closed, a shelf replaced);
rw_hungry20_short 0.6-1.2 on probably 200-400 events; s8_hungry20_short 0.3-0.8 (S-8 is routine; a weak notice). A pass
earns an exam; nothing here is expected to pass.

  cd ~/abg-next && .venv/bin/python scripts/sec_withdraw_batch146.py fetch | fingerprint | run | selftest   (or the runner)
Writes research/books/batch146.json and batch146_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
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
import sec_resale_batch33 as B33  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch146", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "source": {"store": "research/sec_index_rw", "index_years": [2015, 2026], "forms": {"rw": ["RW"], "s8": ["S-8"]}},
    "dedupe_days": {"rw": 90, "s8": 180},
    "books": {"rw20_short": {"events": "rw", "hungry": False, "rule": SHORT20},
              "rw_hungry20_short": {"events": "rw", "hungry": True, "rule": SHORT20},
              "s8_hungry20_short": {"events": "s8", "hungry": True, "rule": SHORT20}},
    "parity": {"hungry_union20_short": "batch92_hungry_union20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": [],
    "monthly_lines": {"realistic": 0.10, "stretch": 0.20},
    "exam_rule": "passes tier",
    "rerun": "first run 0dce326c8aa1f57b crashed before scoring (index folder hashed as a file); no trial counted",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 517, "this_batch": 3, "alpha": 0.05},
}


def fingerprint() -> str:
    deps = {"b30": B30.fingerprint(), "b81": B81.fingerprint(), "b92": B92.fingerprint(), "b22": B22.fingerprint()}
    return hashlib.sha256(json.dumps({**SPEC, **deps}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 146 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def fetch(s, data: Path) -> dict:
    """form.idx rows for RW and S-8, kept only for pool CIKs (research/sec_index_rw; finished quarters cached)."""
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / SPEC["source"]["store"]
    out.mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    forms = {f for v in SPEC["source"]["forms"].values() for f in v}
    clean = data / "research" / S26.POOL
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ciks = {int(v["cik"]) for k, v in sic.items() if k in kept and v and v.get("cik")}
    end = pd.Timestamp(S26.SAMPLE_END)
    rep, bad = {}, 0
    with httpx.Client(timeout=180.0, follow_redirects=True) as cl:
        for y in range(SPEC["source"]["index_years"][0], SPEC["source"]["index_years"][1] + 1):
            for q in range(1, 5):
                if pd.Timestamp(year=y, month=3 * q - 2, day=1) > end:
                    continue
                f = out / f"form_{y}Q{q}.csv"
                if f.exists():
                    rep[f"{y}Q{q}"] = "cached"
                    continue
                time.sleep(0.2)
                r = cl.get(f"https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{q}/form.idx", headers=sh)
                if r.status_code != 200:
                    rep[f"{y}Q{q}"], bad = f"HTTP {r.status_code}", bad + 1
                    continue
                df = B22.parse_index(r.text, forms)
                total = {k: int(v) for k, v in df["form"].value_counts().items()}
                df = df[df["cik"].isin(ciks)]
                df.to_csv(f, index=False)
                rep[f"{y}Q{q}"] = {"all": total, "pool": {k: int(v) for k, v in df["form"].value_counts().items()}}
    print(json.dumps(rep, default=str))
    if bad:
        sys.exit(f"{bad} quarter files failed; run fetch again")
    return rep


def events(data: Path, sic: dict, kept: set) -> tuple[dict[str, pd.DataFrame], dict]:
    """rw and s8 events (symbol, date) after the per-company dedupe window."""
    sym_of = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    files = sorted((data / SPEC["source"]["store"]).glob("form_*.csv"))
    df = pd.concat([pd.read_csv(f, dtype={"form": str}) for f in files], ignore_index=True) if files else pd.DataFrame(columns=["form", "company", "cik", "date"])
    df["symbol"] = df["cik"].map(sym_of)
    df = df[df["symbol"].notna()].copy()
    df["date"] = pd.to_datetime(df["date"])
    out, rep = {}, {}
    for ev, forms in SPEC["source"]["forms"].items():
        e = df[df["form"].isin(forms)].drop_duplicates(["symbol", "date"]).sort_values(["symbol", "date"])
        e = B33._dedupe(e, SPEC["dedupe_days"][ev])
        out[ev] = e[["symbol", "date"]].sort_values("date").reset_index(drop=True)
        rep[ev] = {"events": int(len(e)), "names": int(e["symbol"].nunique()),
                   "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}}
    return out, rep


def selftest() -> None:
    assert set(SPEC["books"]) == {"rw20_short", "rw_hungry20_short", "s8_hungry20_short"} and SPEC["ledger"]["this_batch"] == 3
    e = pd.DataFrame({"symbol": ["A", "A", "A", "B"], "date": pd.to_datetime(["2021-01-04", "2021-02-01", "2021-06-01", "2021-01-05"])})
    assert len(B33._dedupe(e, 90)) == 3 and len(B33._dedupe(e, 180)) == 2
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/sec_withdraw_batch146.py fetch | fingerprint | run | selftest")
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
        fetch(s, data)
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 146 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch146", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch146.json"
    if res_file.exists():
        sys.exit("batch 146 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    store = data / SPEC["source"]["store"]
    par = {k: folder / v for k, v in SPEC["parity"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl] + list(par.values())
    missing = [str(p) for p in need + [store] if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    idx_files = sorted((data / "research" / "sec_index").glob("form_*.csv")) + sorted((data / "research" / "sec_index_supply").glob("form_*.csv")) + sorted(store.glob("form_*.csv"))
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
    evs, ev_rep = events(data, sic, kept)
    st = {}
    for ev, e in evs.items():
        fl, frep = B81.flags(tidy(e), F, cik_of)
        st[ev], ev_rep[ev]["burn"] = fl, int(fl["burn"].sum())
    state_rep = ev_rep
    sets = {k: (st[b["events"]][st[b["events"]]["burn"]] if b["hungry"] else st[b["events"]]) for k, b in SPEC["books"].items()}
    refs_e = {"hungry_union20_short": union, "s8_20_short": st["s8"]}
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
        v.dropna().rename("ret").to_csv(folder / f"batch146_{k}.csv", header=True)
    row = RG.record(name="batch146", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 146: Form RW withdrawals and S-8 at hungry issuers (new EDGAR forms); sample to 2026-11")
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
