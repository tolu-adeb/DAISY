"""Batch 128: company name and ticker changes from Alpaca's corporate-actions feed (server, protocol v3.3 rules, v3.4
sample, auto queue; new event family). Registered first; two trials, ledger 500 -> 502; steps fetch + run.

Lessons: the edge lives in hungry small issuers (fresh supply on an unpunished stock); free event families are nearly
mapped; short interest (batch 126) added nothing. A name or ticker change is a different, untested public act: small
issuers rename when they pivot (new business, new story), often right before or after raising money. The feed already
worked for splits and dividends (batches 76, 78). Fetch: type name_change, 2016-01-01 to the sample end, yearly
windows (90-day pieces if refused) -> research/alpaca_ca/name_changes.csv (old_symbol, new_symbol, process_date).
Event day = process_date; the pool symbol is new_symbol if in the pool, else old_symbol; one event per company per
365 days; entry at the close of the first session after it.
  namechg20_short        every such change, short 20 sessions (2%/event, cap 50%, SPY hedge).
  namechg_raise20_short  the changes whose company also had a Form D, 8-K 3.02 or 424B5 raise in the prior 365 days.
Expectations, written first: namechg20 0.2-0.7 (renames mix healthy rebrands with pivots); namechg_raise 0.5-1.2 or
"not in data" (fewer than 200 events). Under 200 events used = "not in data" and the trial counts; an empty feed = both
"not in data". Reference, 0 trials: hungry_union20_short (batch 92) for correlation only.

  cd ~/abg-next && .venv/bin/python scripts/namechg_batch128.py fetch | fingerprint | run | selftest   (or the batch runner)
Writes research/books/batch128.json and batch128_<book>.csv. Research, not advice.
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
    "batch": "batch128", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "source": {"url": "https://data.alpaca.markets/v1/corporate-actions", "types": ["name_change"], "start": "2016-01-01",
               "event_day": "process_date", "store": "research/alpaca_ca/name_changes.csv"},
    "events": {"dedupe_days": 365, "raise_window_days": 365, "raises": ["form_d", "unregistered_sale", "shelf_takedown"]},
    "books": {"namechg20_short": {"events": "all", "rule": SHORT20, "parent": None, "corr_with": "hungry_union20_short"},
              "namechg_raise20_short": {"events": "raise", "rule": SHORT20, "parent": None, "corr_with": "hungry_union20_short"}},
    "references": {"hungry_union20_short": "batch92_hungry_union20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": [],
    "exam_rule": "passes tier",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 500, "this_batch": 2, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 128 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def fetch(s, data: Path) -> dict:
    """Alpaca corporate actions (name changes) since 2016 touching pool symbols -> research/alpaca_ca/name_changes.csv."""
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
                for x in ca.get("name_changes") or []:
                    rows.append({"old_symbol": x.get("old_symbol"), "new_symbol": x.get("new_symbol"), "process_date": x.get("process_date")})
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
    df = pd.DataFrame(rows, columns=["old_symbol", "new_symbol", "process_date"])
    rep["rows_all"] = int(len(df))
    df = df[df["process_date"].notna() & (df["new_symbol"].isin(pool) | df["old_symbol"].isin(pool))].drop_duplicates().sort_values("process_date")
    df.to_csv(out_dir / "name_changes.csv", index=False)
    rep.update({"rows_pool": int(len(df)), "first": str(df["process_date"].min()) if len(df) else None, "last": str(df["process_date"].max()) if len(df) else None})
    return rep


def namechg_events(nc: pd.DataFrame, kept: set, end: pd.Timestamp, raises: pd.DataFrame) -> tuple[dict, dict]:
    """All pool name/ticker changes (one per company per 365 days) and the subset with a raise in the prior 365 days."""
    e = nc.assign(date=pd.to_datetime(nc["process_date"], errors="coerce"))
    e["symbol"] = np.where(e["new_symbol"].isin(kept), e["new_symbol"], e["old_symbol"])
    e = e[e["symbol"].isin(kept) & e["date"].notna() & (e["date"] <= end)].sort_values("date").reset_index(drop=True)
    keep, last = [], {}
    for i, (sym, d) in enumerate(zip(e["symbol"], e["date"])):
        if sym in last and (d - last[sym]).days < SPEC["events"]["dedupe_days"]:
            continue
        last[sym] = d
        keep.append(i)
    e = e.iloc[keep][["symbol", "date"]].reset_index(drop=True)
    r = raises[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"])).sort_values("date")
    win = pd.Timedelta(days=SPEC["events"]["raise_window_days"])
    had = np.array([bool(((r["symbol"] == sym) & (r["date"] < d) & (r["date"] >= d - win)).any()) for sym, d in zip(e["symbol"], e["date"])], dtype=bool)
    ev = {"all": e, "raise": e[had].reset_index(drop=True) if len(e) else e}
    return ev, {"changes_in_pool": int(len(e)), "with_raise": int(len(ev["raise"])), "names": int(e["symbol"].nunique()) if len(e) else 0}


def selftest() -> None:
    nc = pd.DataFrame({"old_symbol": ["OLD", "X1", "OLD2", "ZZZ"], "new_symbol": ["NEW", "X2", "NEW2", "NOPE"],
                       "process_date": ["2020-01-10", "2020-03-01", "2020-06-01", "2020-07-01"]})
    raises = pd.DataFrame({"symbol": ["NEW", "X1"], "date": ["2019-06-01", "2018-01-01"]})
    ev, rep = namechg_events(nc, {"NEW", "X1", "OLD2"}, pd.Timestamp("2026-11-30"), raises)
    assert list(ev["all"]["symbol"]) == ["NEW", "X1", "OLD2"] and list(ev["raise"]["symbol"]) == ["NEW"], ev
    nc2 = pd.DataFrame({"old_symbol": ["A", "A"], "new_symbol": ["A", "A"], "process_date": ["2020-01-01", "2020-06-01"]})
    assert len(namechg_events(nc2, {"A"}, pd.Timestamp("2026-11-30"), raises)[0]["all"]) == 1
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/namechg_batch128.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 128 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch128", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch128.json"
    if res_file.exists():
        sys.exit("batch 128 already ran; a rerun would be a new trial. Register a new batch instead")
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
        row = RG.record(name="batch128", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"], where="server",
                        provenance=prov, result_file=res_file, note="docs/29 batch 128: name changes; feed returned no rows, both books not in data")
        print(json.dumps({"trials_after": n_tr, "states": res["states"]}))
        for k, v in res["results"].items():
            print(json.dumps({"name": k, **v}))
        print(json.dumps({"ledger_row": row}))
        return
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    raises = pd.concat([ev30["form_d"][["symbol", "date"]], ev24["unregistered_sale"][["symbol", "date"]], ev24["shelf_takedown"][["symbol", "date"]]], ignore_index=True)
    ev, state_rep = namechg_events(nc, kept, end, raises)
    selected = {"namechg20_short": ev["all"], "namechg_raise20_short": ev["raise"]}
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
        v.dropna().rename("ret").to_csv(folder / f"batch128_{k}.csv", header=True)
    row = RG.record(name="batch128", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 128: company name/ticker changes from Alpaca corporate actions (all; with a raise in prior 365 d); sample to 2026-11")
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
