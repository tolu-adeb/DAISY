"""Batch 134: company name changes from SEC EDGAR's own records (formerNames), 2016 on: an independent, longer test of
batch 128's name-change short (server, protocol v3.3 rules, v3.4 sample, auto queue, stocks). Registered first; one
trial, ledger 506 -> 507; steps fetch + run.

Batch 128 found namechg20_short 1.58 (kept) on Alpaca's feed, which holds no changes before Oct 2019, so its regime test
had no 2016-19 trades. EDGAR's submissions file for each company (data.sec.gov/submissions/CIK##########.json) lists
formerNames with the date each old name ended. Fetch: that file for every pool CIK (sic.json), cached under
research/sec_names/<cik>.json, ~10 requests a second with the project's EDGAR user agent -> research/sec_names/
changes.csv (cik, old_name, to). Event day = the "to" date (the day EDGAR's name changed; filings usually carry it the
same day); every pool symbol of that CIK; one per company per 365 days; 2016-01-01 to the sample end.
  namechg_edgar20_short   short 20 sessions (2%, cap 50%, SPY hedge), same rule as batch 128.
Independent of batch 128's events in time before Oct 2019; overlapping after (EDGAR company names, not tickers). The
result prints the correlation with namechg20_short and the 2016-2019 part alone.
Expectations, written first: 0.8-1.4 since 2020 (EDGAR also records benign renames and has no ticker-only changes), the
2016-19 part positive; if 2016-19 is flat or negative, batch 128's result is a 2020s effect and stays "kept" only.

  cd ~/abg-next && .venv/bin/python scripts/namechg_edgar_batch134.py fetch | fingerprint | run | selftest   (or the batch runner)
Writes research/books/batch134.json and batch134_<book>.csv. Research, not advice.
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
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import time  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch134", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "source": {"url": "https://data.sec.gov/submissions/CIK{cik:010d}.json", "field": "formerNames", "start": "2016-01-01",
               "event_day": "to", "store": "research/sec_names/changes.csv"},
    "events": {"dedupe_days": 365},
    "books": {"namechg_edgar20_short": {"events": "edgar", "rule": SHORT20, "parent": None, "corr_with": "namechg20_short"}},
    "references": {"namechg20_short": "batch128_namechg20_short.csv", "hungry_union20_short": "batch92_hungry_union20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": [],
    "exam_rule": "passes tier",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 506, "this_batch": 1, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 134 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def fetch(s, data: Path) -> dict:
    """EDGAR submissions JSON per pool CIK (cached), formerNames -> research/sec_names/changes.csv."""
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out_dir = data / "research" / "sec_names"
    out_dir.mkdir(parents=True, exist_ok=True)
    clean = data / "research" / S26.POOL
    pool = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    sic = json.loads((clean / "sic.json").read_text())
    ciks = sorted({int(v["cik"]) for k, v in sic.items() if k in pool and v and v.get("cik")})
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA}
    rep, rows = {"ciks": len(ciks), "fetched": 0, "cached": 0, "failed": 0}, []
    with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
        for i, cik in enumerate(ciks):
            f = out_dir / f"{cik}.json"
            if not f.exists():
                time.sleep(0.11)
                try:
                    r = cl.get(SPEC["source"]["url"].format(cik=cik), headers=sh)
                except Exception:  # noqa: BLE001
                    r = None
                if r is None or r.status_code != 200:
                    rep["failed"] += 1
                    continue
                js = r.json()
                f.write_text(json.dumps({"formerNames": js.get("formerNames") or [], "name": js.get("name")}))
                rep["fetched"] += 1
            else:
                rep["cached"] += 1
            for x in json.loads(f.read_text()).get("formerNames") or []:
                rows.append({"cik": cik, "old_name": x.get("name"), "to": str(x.get("to") or "")[:10]})
            if (i + 1) % 200 == 0:
                print(f"PROGRESS {i + 1}/{len(ciks)}", flush=True)
    df = pd.DataFrame(rows, columns=["cik", "old_name", "to"])
    df = df[df["to"].str.len() == 10].drop_duplicates().sort_values("to")
    df.to_csv(out_dir / "changes.csv", index=False)
    rep.update({"changes": int(len(df)), "since_2016": int((df["to"] >= "2016-01-01").sum()), "first": df["to"].min() if len(df) else None})
    return rep


def edgar_events(ch: pd.DataFrame, sym_of: dict, kept: set, end: pd.Timestamp) -> tuple[pd.DataFrame, dict]:
    """One event per pool symbol of the CIK at each former-name end date, 2016 on, one per company per 365 days."""
    rows = [{"symbol": sym, "date": pd.Timestamp(t), "cik": int(c)} for c, t in zip(ch["cik"], ch["to"]) for sym in sym_of.get(int(c), []) if sym in kept]
    e = pd.DataFrame(rows, columns=["symbol", "date", "cik"])
    e = e[(e["date"] >= pd.Timestamp(SPEC["source"]["start"])) & (e["date"] <= end)].sort_values("date").reset_index(drop=True)
    keep, last = [], {}
    for i, (c, d) in enumerate(zip(e["cik"], e["date"])):
        if c in last and (d - last[c]).days < SPEC["events"]["dedupe_days"]:
            continue
        last[c] = d
        keep.append(i)
    e = e.iloc[keep][["symbol", "date"]].reset_index(drop=True)
    return e, {"events": int(len(e)), "names": int(e["symbol"].nunique()), "before_2019_10": int((e["date"] < "2019-10-01").sum())}


def selftest() -> None:
    ch = pd.DataFrame({"cik": [1, 1, 2, 3], "to": ["2017-05-01", "2017-09-01", "2015-01-01", "2020-02-03"]})
    e, rep = edgar_events(ch, {1: ["AAA"], 2: ["BBB"], 3: ["CCC", "CCD"]}, {"AAA", "BBB", "CCC"}, pd.Timestamp("2026-11-30"))
    assert list(e["symbol"]) == ["AAA", "CCC"] and rep["before_2019_10"] == 1, e
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/namechg_edgar_batch134.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 134 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch134", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch134.json"
    if res_file.exists():
        sys.exit("batch 134 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    refs = {k: folder / v for k, v in SPEC["references"].items()}
    store = data / SPEC["source"]["store"]
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", store] + list(refs.values())
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    prov = RG.provenance(Path(__file__), need, base=data)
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
    nc = pd.read_csv(store)
    if len(nc) == 0:                                  # the feed returned nothing: both books read "not in data", the trials count
        n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
        res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": ledger_bar(), "last_bar": str(idx[-1].date()),
               "states": {"name_change_rows": 0}, "results": {k: {"tier_v33": "not in data", "why": "the corporate-actions feed returned no rows", "hindsight": False}
                                                             for k in SPEC["books"]}, "provenance": prov}
        res_file.write_text(json.dumps(res, default=str, indent=1))
        row = RG.record(name="batch134", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"], where="server",
                        provenance=prov, result_file=res_file, note="docs/29 batch 134: EDGAR former names; no rows, book not in data")
        print(json.dumps({"trials_after": n_tr, "states": res["states"]}))
        for k, v in res["results"].items():
            print(json.dumps({"name": k, **v}))
        print(json.dumps({"ledger_row": row}))
        return
    sym_of: dict = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), []).append(sym)
    ev, state_rep = edgar_events(nc, sym_of, kept, end)
    selected = {"namechg_edgar20_short": ev}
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
            a2, b2 = books[k].align(ref_series[cw] if cw in ref_series else books[cw], join="inner")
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
            p = res["references"].get(b["parent"]) or res["results"][b["parent"]]
            if v.get("recent_wf_sharpe") is not None and p.get("recent_wf_sharpe") is not None:
                lift = v["recent_wf_sharpe"] - p["recent_wf_sharpe"]
                v["lift_over_parent"] = round(lift, 3)
                v["exam_earned"] = bool(passes or lift > (v.get("recent_wf_se") or 9))
        else:
            v["exam_earned"] = bool(passes)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch134_{k}.csv", header=True)
    row = RG.record(name="batch134", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 134: company name changes from EDGAR formerNames (2016 on), short 20; sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("STATES " + json.dumps(state_rep, default=str))
    for k, r in books.items():                                # the 2016-07..2019-09 part alone (before Alpaca's rename feed starts)
        x = (r - rf.reindex(r.index).fillna(0.0)).loc["2016-07-01":"2019-09-30"].dropna()
        print("PRE2019 " + json.dumps({"name": k, "days": int(len(x)), "sharpe": round(float(x.mean() / x.std() * 252 ** 0.5), 3) if len(x) > 60 and x.std() > 0 else None}))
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
