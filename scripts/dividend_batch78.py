"""Batch 78: dividend cuts, omissions, initiations and spin-offs from Alpaca's corporate-actions feed (server,
protocol v3.3 rules, v3.4 sample, auto queue; new data family). Registered first; four trials, ledger 417 -> 421;
steps fetch + run.

Batch 76 showed the corporate-actions feed is clean (yearly windows, 2016 on). This batch reads the cash-flow actions
in it. A dividend cut or omission is the cash-hunger signal of a company that used to pay; an initiation is the
opposite; a spin-off child is the published post-listing drift (new owners sell, then it re-rates).
Fetch: types cash_dividend and spin_off, 2016-01-01 to the sample end, paged, yearly windows (90-day pieces if
refused), pool symbols only, written to research/alpaca_ca/dividends.csv (symbol, ex_date, rate, special, foreign) and
research/alpaca_ca/spinoffs.csv (source_symbol, new_symbol, ex_date, rates). Event day = ex-date; entry at the close of
the first session after it. The feed carries no declaration date, so each dividend event is read at its ex-date, after
the announcement (a lag of days to weeks, like the Form D notice); that is written down here, not fixed later.
  divcut20_short       a regular (not special, not foreign) cash dividend whose rate is at least 25% under the issuer's
                       previous regular rate, the previous ex-date within 400 days; one event per issuer per 90 days.
  divomit20_short      an issuer with at least four regular dividends in the previous 400 days, whose next ex-date did
                       not come within 1.5 times its median gap: event = last ex-date + 1.5 gaps (an omission read from
                       silence; events only where that day is before the sample end). One per issuer per 365 days.
  divinit20_long       an issuer's first regular cash dividend in the feed, with no dividend of any kind in the feed
                       before it, event on or after 2017-01-01 (so the feed's first year is not read as "first").
  spinoff60_long       the spun-off child (new_symbol) held 60 sessions from the ex-date, where the child is in the pool.
Rules as before: batch 22 event book on the clean pool (scripts/sample26.py, to 2026-11-30), 2% a position, gross cap
50%, SPY hedge, 10 bps a side, 5%/yr borrow (shorts); score: 2020-on walk-forward Sharpe vs SPY, alpha t at the ledger
bar, DSR, PF rule, regimes, 1x/2x/3x costs, per-year PF, stretch line. Reference, 0 trials, hindsight: true:
formd20_short (batch 30) for correlation only. Under 200 events used reads "not in data" and the trial counts; if the
feed returns no rows every book reads "not in data" and the four trials count. A book earns an exam by passing.
Expectations, written first: divcut 0.5-1.0 (a cut is old news by the ex-date; the drift after cuts is documented but
slow); divomit 0.4-0.9 or not in data (few pool names omit; the event day is a construct); divinit_long -0.2 to 0.5
(hedged longs on names that have already run read below in every batch so far); spinoff60_long 0.2-0.8 or not in data
(a few dozen pool children in ten years).

  cd ~/abg-next && .venv/bin/python scripts/dividend_batch78.py fetch | fingerprint | run   (or the batch runner)
Writes research/books/batch78.json and batch78_<book>.csv. Research, not advice.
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
import time  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": 1}
LONG60 = {"hold": 60, "per_event": 0.02, "cap": 0.5, "side": 1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch78", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "source": {"url": "https://data.alpaca.markets/v1/corporate-actions", "types": ["cash_dividend", "spin_off"], "start": "2016-01-01",
               "event_day": "ex_date", "store": "research/alpaca_ca/dividends.csv", "store_spin": "research/alpaca_ca/spinoffs.csv"},
    "dividend": {"cut_min": 0.25, "prev_max_days": 400, "cut_dedupe_days": 90, "omit_min_count": 4, "omit_gap_mult": 1.5, "omit_dedupe_days": 365,
                 "init_from": "2017-01-01", "regular": "special false and foreign false"},
    "books": {"divcut20_short": {"events": "divcut", "rule": SHORT20, "parent": None, "corr_with": "formd20_short"},
              "divomit20_short": {"events": "divomit", "rule": SHORT20, "parent": None, "corr_with": "formd20_short"},
              "divinit20_long": {"events": "divinit", "rule": LONG20, "parent": None, "corr_with": None},
              "spinoff60_long": {"events": "spinoff", "rule": LONG60, "parent": None, "corr_with": None}},
    "references": {"formd20_short": "batch30_formd20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": [],
    "exam_rule": "passes tier, or (variants) above the parent by more than one SE",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 417, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 78 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def fetch(s, data: Path) -> dict:
    """Alpaca corporate actions (cash dividends and spin-offs) since 2016 for pool symbols -> research/alpaca_ca/dividends.csv and spinoffs.csv."""
    import httpx
    out_dir = data / "research" / "alpaca_ca"
    out_dir.mkdir(parents=True, exist_ok=True)
    clean = data / "research" / S26.POOL
    pool = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    src = SPEC["source"]
    rows, spins, rep = [], [], {"requests": 0, "status": {}, "windows_refused": 0, "rows_all": 0}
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
                for x in ca.get("cash_dividends") or []:
                    rows.append({"kind": "cash_dividend", "symbol": x.get("symbol"), "ex_date": x.get("ex_date"), "payable_date": x.get("payable_date"),
                                 "process_date": x.get("process_date"), "rate": x.get("rate"), "special": x.get("special"), "foreign": x.get("foreign")})
                for x in ca.get("spin_offs") or []:
                    spins.append({"source_symbol": x.get("source_symbol"), "new_symbol": x.get("new_symbol"), "ex_date": x.get("ex_date"),
                                  "process_date": x.get("process_date"), "source_rate": x.get("source_rate"), "new_rate": x.get("new_rate")})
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
    df = pd.DataFrame(rows, columns=["kind", "symbol", "ex_date", "payable_date", "process_date", "rate", "special", "foreign"])
    rep["rows_all"] = int(len(df))
    df = df[df["symbol"].isin(pool) & df["ex_date"].notna()].drop_duplicates(["symbol", "ex_date", "rate"]).sort_values(["symbol", "ex_date"])
    df.to_csv(out_dir / "dividends.csv", index=False)
    sp = pd.DataFrame(spins, columns=["source_symbol", "new_symbol", "ex_date", "process_date", "source_rate", "new_rate"])
    rep["spinoff_rows_all"] = int(len(sp))
    sp = sp[sp["ex_date"].notna() & (sp["new_symbol"].isin(pool) | sp["source_symbol"].isin(pool))].drop_duplicates(["source_symbol", "new_symbol", "ex_date"]).sort_values("ex_date")
    sp.to_csv(out_dir / "spinoffs.csv", index=False)
    rep.update({"dividend_rows_pool": int(len(df)), "dividend_names": int(df["symbol"].nunique()), "special": int((df["special"] == True).sum()),  # noqa: E712
                "spinoff_rows_pool": int(len(sp)), "spinoff_children_in_pool": int(sp["new_symbol"].isin(pool).sum()),
                "first": str(df["ex_date"].min()) if len(df) else None, "last": str(df["ex_date"].max()) if len(df) else None})
    return rep


def dividend_events(sp: pd.DataFrame, spin: pd.DataFrame, kept: set, end: pd.Timestamp, dv: dict) -> tuple[dict, dict]:
    """Cuts, omissions (read from silence), initiations and spin-off children from the cached feed tables. Rules fixed in SPEC."""
    sp["date"] = pd.to_datetime(sp["ex_date"])
    sp["rate"] = pd.to_numeric(sp["rate"], errors="coerce")
    sp = sp[(sp["date"] <= end) & sp["symbol"].isin(kept) & sp["rate"].notna() & (sp["rate"] > 0)].sort_values(["symbol", "date"]).reset_index(drop=True)
    reg = sp[(sp["special"].astype(str).str.lower() != "true") & (sp["foreign"].astype(str).str.lower() != "true")].copy()
    reg = reg.groupby(["symbol", "date"], as_index=False).agg(rate=("rate", "sum"))        # one regular payment per ex-date
    reg = reg.sort_values(["symbol", "date"]).reset_index(drop=True)
    g = reg.groupby("symbol")
    reg["prev_rate"], reg["prev_date"] = g["rate"].shift(1), g["date"].shift(1)
    reg["gap"] = (reg["date"] - reg["prev_date"]).dt.days
    # cuts
    cut = reg[(reg["prev_rate"] > 0) & (reg["gap"] <= dv["prev_max_days"]) & (reg["rate"] <= (1 - dv["cut_min"]) * reg["prev_rate"])].copy()
    cut["keep"] = True
    last_kept: dict[str, pd.Timestamp] = {}
    for i_, r_ in cut.iterrows():
        lk = last_kept.get(r_["symbol"])
        if lk is not None and (r_["date"] - lk).days < dv["cut_dedupe_days"]:
            cut.at[i_, "keep"] = False
        else:
            last_kept[r_["symbol"]] = r_["date"]
    cut = cut[cut["keep"]][["symbol", "date"]]
    # omissions, read from silence
    om_rows = []
    for sym, grp in reg.groupby("symbol"):
        d = grp["date"].tolist()
        last_om = None
        for n in range(len(d)):
            prior = [x for x in d[:n + 1] if (d[n] - x).days <= dv["prev_max_days"]]
            if len(prior) < dv["omit_min_count"]:
                continue
            gaps = pd.Series(prior).diff().dt.days.dropna()
            if gaps.empty:
                continue
            due = (d[n] + pd.Timedelta(days=float(gaps.median()) * dv["omit_gap_mult"])).normalize()
            nxt = d[n + 1] if n + 1 < len(d) else None
            if due > end or (nxt is not None and nxt <= due):
                continue
            if last_om is not None and (due - last_om).days < dv["omit_dedupe_days"]:
                continue
            om_rows.append({"symbol": sym, "date": due})
            last_om = due
    omit = pd.DataFrame(om_rows, columns=["symbol", "date"]).sort_values("date")
    # initiations
    first_any = sp.groupby("symbol")["date"].min()
    first_reg = reg.groupby("symbol")["date"].min()
    fa = first_any.reindex(first_reg.index)
    init_mask = (first_reg >= pd.Timestamp(dv["init_from"])) & (fa == first_reg)
    init = pd.DataFrame({"symbol": first_reg.index[init_mask], "date": first_reg[init_mask].values}).sort_values("date")
    # spin-off children
    spin["date"] = pd.to_datetime(spin["ex_date"])
    child = spin[(spin["date"] <= end) & spin["new_symbol"].isin(kept)].rename(columns={"new_symbol": "symbol"})[["symbol", "date"]].drop_duplicates().sort_values("date")
    state_rep = {"dividend_rows": int(len(sp)), "regular_payments": int(len(reg)), "names_paying": int(reg["symbol"].nunique()),
                 "cuts": int(len(cut)), "omissions": int(len(omit)), "initiations": int(len(init)), "spinoff_rows": int(len(spin)), "children_in_pool": int(len(child)),
                 "by_year": {k: {int(y): int(c) for y, c in v["date"].dt.year.value_counts().sort_index().items()} for k, v in
                             (("cuts", cut), ("omissions", omit), ("initiations", init), ("children", child))}}
    return {"cut": cut, "omit": omit, "init": init, "child": child}, state_rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/dividend_batch78.py fetch | fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 78 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch78", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch78.json"
    if res_file.exists():
        sys.exit("batch 78 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    refs = {k: folder / v for k, v in SPEC["references"].items()}
    store, store_spin = data / SPEC["source"]["store"], data / SPEC["source"]["store_spin"]
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", store, store_spin] + list(refs.values())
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
    sp = pd.read_csv(store)
    spin = pd.read_csv(store_spin)
    if len(sp) == 0 and len(spin) == 0:               # the feed returned nothing: every book reads "not in data", the trials count
        n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
        res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": ledger_bar(), "last_bar": str(idx[-1].date()),
               "states": {"dividend_rows": 0, "spinoff_rows": 0}, "results": {k: {"tier_v33": "not in data", "why": "the corporate-actions feed returned no rows", "hindsight": False}
                                                                                for k in SPEC["books"]}, "provenance": prov}
        res_file.write_text(json.dumps(res, default=str, indent=1))
        row = RG.record(name="batch78", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"], where="server",
                        provenance=prov, result_file=res_file, note="docs/29 batch 78: dividend actions; feed returned no rows, all four books not in data")
        print(json.dumps({"trials_after": n_tr, "states": res["states"]}))
        for k, v in res["results"].items():
            print(json.dumps({"name": k, **v}))
        print(json.dumps({"ledger_row": row}))
        return
    ev, state_rep = dividend_events(sp, spin, kept, end, SPEC["dividend"])
    cut, omit, init, child = ev["cut"], ev["omit"], ev["init"], ev["child"]
    selected = {"divcut20_short": cut, "divomit20_short": omit, "divinit20_long": init, "spinoff60_long": child}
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
        v.dropna().rename("ret").to_csv(folder / f"batch78_{k}.csv", header=True)
    row = RG.record(name="batch78", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 78: dividend cuts, omissions and initiations and spin-off children from Alpaca corporate actions; sample to 2026-11")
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
