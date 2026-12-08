"""Batch 130: rights offerings and stock dividends from Alpaca's corporate-actions feed (server, protocol v3.3 rules,
v3.4 sample, auto queue; new event family). Registered first; two trials, ledger 502 -> 504; steps fetch + run.

Lessons: the edge is fresh share supply by small, hungry issuers (Form D, 8-K 3.02, NT; 424B5 shelf takedowns alone
did not work); name changes were batch 128. A rights offering is a raise sold to existing holders (new shares at a
discount: fresh supply); a stock dividend pays holders in shares instead of cash (a cash-saving act). Neither is in the
lessons list. Fetch: types rights_distribution and stock_dividend, 2016-01-01 to the sample end, yearly windows ->
research/alpaca_ca/rights_stockdiv.csv (kind, symbol, ex_date). Event day = ex-date (the offer is public before it; the
lag is stated, not fixed later); one event per company per 365 days; entry at the close of the first session after.
  rights20_short     the issuer (source symbol) of a rights distribution, in the pool, short 20 sessions (2%, cap 50%,
                     SPY hedge).
  stockdiv20_short   a pool company's stock dividend, short 20 sessions.
Expectations, written first: both "not in data" is likely (rights offerings and stock dividends are rare among pool
names: perhaps 50-200 each); if enough events, rights 0.3-1.0 (supply story), stock dividends -0.2 to 0.5. Under 200
events used = "not in data" and the trial counts. Reference: hungry_union20_short (batch 92) for correlation only.

  cd ~/abg-next && .venv/bin/python scripts/rights_batch130.py fetch | fingerprint | run | selftest   (or the batch runner)
Writes research/books/batch130.json and batch130_<book>.csv. Research, not advice.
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
    "batch": "batch130", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "source": {"url": "https://data.alpaca.markets/v1/corporate-actions", "types": ["rights_distribution", "stock_dividend"], "start": "2016-01-01",
               "event_day": "ex_date", "store": "research/alpaca_ca/rights_stockdiv.csv"},
    "events": {"dedupe_days": 365},
    "books": {"rights20_short": {"events": "rights_distribution", "rule": SHORT20, "parent": None, "corr_with": "hungry_union20_short"},
              "stockdiv20_short": {"events": "stock_dividend", "rule": SHORT20, "parent": None, "corr_with": "hungry_union20_short"}},
    "references": {"hungry_union20_short": "batch92_hungry_union20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": [],
    "exam_rule": "passes tier",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 502, "this_batch": 2, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 130 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def fetch(s, data: Path) -> dict:
    """Alpaca corporate actions (rights distributions, stock dividends) since 2016 for pool symbols -> research/alpaca_ca/rights_stockdiv.csv."""
    import httpx
    out_dir = data / "research" / "alpaca_ca"
    out_dir.mkdir(parents=True, exist_ok=True)
    clean = data / "research" / S26.POOL
    pool = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    src = SPEC["source"]
    rows, rep = [], {"requests": 0, "status": {}, "windows_refused": 0, "rows_all": 0}
    start, end = pd.Timestamp(src["start"]), pd.Timestamp(S26.SAMPLE_END)
    with httpx.Client(timeout=120.0) as cl:
        win = start
        step = pd.DateOffset(years=1)
        while win <= end:
            w_end = min(win + step - pd.Timedelta(days=1), end)
            token, refused = None, False
            while True:
                time.sleep(0.3)
                p = {"types": ",".join(src["types"]), "start": str(win.date()), "end": str(w_end.date()), "limit": 1000}
                r = cl.get(src["url"], params={**p, **({"page_token": token} if token else {})}, headers=ah)
                rep["requests"] += 1
                rep["status"][str(r.status_code)] = rep["status"].get(str(r.status_code), 0) + 1
                if r.status_code == 429:
                    time.sleep(30)
                    continue
                if r.status_code != 200:
                    refused = True
                    break
                js = r.json()
                ca = js.get("corporate_actions") or {}
                for x in ca.get("rights_distributions") or []:
                    rows.append({"kind": "rights_distribution", "symbol": x.get("source_symbol") or x.get("symbol"), "ex_date": x.get("ex_date")})
                for x in ca.get("stock_dividends") or []:
                    rows.append({"kind": "stock_dividend", "symbol": x.get("symbol"), "ex_date": x.get("ex_date")})
                token = js.get("next_page_token")
                if not token:
                    break
            if refused and step.years == 1:
                rep["windows_refused"] += 1
                step = pd.DateOffset(days=90)        # retry this window in 90-day pieces
                continue
            if refused:
                rep["windows_refused"] += 1
            win = w_end + pd.Timedelta(days=1)
    df = pd.DataFrame(rows, columns=["kind", "symbol", "ex_date"])
    rep["rows_all"] = int(len(df))
    rep["by_kind_all"] = df["kind"].value_counts().to_dict()
    df = df[df["ex_date"].notna() & df["symbol"].isin(pool)].drop_duplicates().sort_values("ex_date")
    df.to_csv(out_dir / "rights_stockdiv.csv", index=False)
    rep.update({"rows_pool": int(len(df)), "by_kind_pool": df["kind"].value_counts().to_dict(), "first": str(df["ex_date"].min()) if len(df) else None})
    return rep


def ca_events(df: pd.DataFrame, kept: set, end: pd.Timestamp) -> tuple[dict, dict]:
    """Per kind: pool events by ex-date, one per company per 365 days."""
    out, rep = {}, {}
    d = df.assign(date=pd.to_datetime(df["ex_date"], errors="coerce"))
    d = d[d["symbol"].isin(kept) & d["date"].notna() & (d["date"] <= end)].sort_values("date")
    for kind in ("rights_distribution", "stock_dividend"):
        e = d[d["kind"] == kind].reset_index(drop=True)
        keep, last = [], {}
        for i, (sym, t) in enumerate(zip(e["symbol"], e["date"])):
            if sym in last and (t - last[sym]).days < SPEC["events"]["dedupe_days"]:
                continue
            last[sym] = t
            keep.append(i)
        out[kind] = e.iloc[keep][["symbol", "date"]].reset_index(drop=True)
        rep[kind] = {"events": int(len(out[kind])), "names": int(out[kind]["symbol"].nunique())}
    return out, rep


def selftest() -> None:
    df = pd.DataFrame({"kind": ["rights_distribution", "rights_distribution", "stock_dividend", "stock_dividend"],
                       "symbol": ["A", "A", "B", "Z"], "ex_date": ["2020-01-02", "2020-05-01", "2021-01-04", "2021-01-04"]})
    ev, rep = ca_events(df, {"A", "B"}, pd.Timestamp("2026-11-30"))
    assert list(ev["rights_distribution"]["symbol"]) == ["A"] and list(ev["stock_dividend"]["symbol"]) == ["B"], ev
    assert rep["stock_dividend"]["events"] == 1
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/rights_batch130.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 130 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch130", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch130.json"
    if res_file.exists():
        sys.exit("batch 130 already ran; a rerun would be a new trial. Register a new batch instead")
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
               "states": {"rows": 0}, "results": {k: {"tier_v33": "not in data", "why": "the corporate-actions feed returned no rows", "hindsight": False}
                                                             for k in SPEC["books"]}, "provenance": prov}
        res_file.write_text(json.dumps(res, default=str, indent=1))
        row = RG.record(name="batch130", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"], where="server",
                        provenance=prov, result_file=res_file, note="docs/29 batch 130: rights/stock dividends; feed returned no rows, both books not in data")
        print(json.dumps({"trials_after": n_tr, "states": res["states"]}))
        for k, v in res["results"].items():
            print(json.dumps({"name": k, **v}))
        print(json.dumps({"ledger_row": row}))
        return
    ev, state_rep = ca_events(nc, kept, end)
    selected = {"rights20_short": ev["rights_distribution"], "stockdiv20_short": ev["stock_dividend"]}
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
        v.dropna().rename("ret").to_csv(folder / f"batch130_{k}.csv", header=True)
    row = RG.record(name="batch130", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 130: rights distributions and stock dividends from Alpaca corporate actions; sample to 2026-11")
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
