"""Batch 62: the kept supply shorts split by the issuer's reported cash burn (protocol v3.3 rules, v3.4 sample; variants).

Batch 39 showed the Form D edge is the fact of a private sale, not the size of the raise; batch 43 showed that XBRL
fundamentals alone carry no edge. The open question is whether the two together sharpen the kept shorts: is a share
sale by a company that is burning cash a worse sign than one by a company that is not? The state is read from the
company's latest 10-K/10-Q (SEC companyfacts, first-reported values, research/sec_xbrl/filings_batch43.csv) filed on
or before the event day and no more than STATE_MAX_DAYS before it. Burning = net income < 0 AND operating cash flow
< 0 in that filing. Rules fixed here before any return is read:
  formd_burn20_short     Form D events (batch 30 rules) at burning issuers, short 20 sessions
  formd_noburn20_short   Form D events at issuers with a filing in reach that are not burning
  unreg_burn20_short     8-K item 3.02 events (batch 24 rules) at burning issuers
  unreg_noburn20_short   8-K item 3.02 events at non-burning issuers
Events with no filing in reach are counted and left out of both halves (reported as "no state"). References, 0 trials:
formd20_short and unreg_sale20_short rebuilt on the same sample (checked against their stored series, corr >= 0.95 or
the run stops) and each variant's correlation with its parent. Every result is a "(variant)": a variant replaces its
parent only after its own exam. Engine and scoring as batches 22-58 (2% an event, short gross cap 50%, SPY hedge, 5%
borrow, 10 bps a side; Sharpe 1.2 + PF goal, alpha t at the ledger bar, DSR, cost stress, regimes, per-year PF, 2.0
stretch flag; under MIN_EVENTS events used reads "not in data" and the trial counts). Trials 4 (365 -> 369).

  cd ~/abg-next && .venv/bin/python scripts/burn_state_batch62.py fingerprint | run   (or the batch runner; no fetch)
Writes <data>/research/books/batch62.json and batch62_<book>.csv. Research, not advice.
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
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
STATE_MAX_DAYS = 400
SPEC = {
    "batch": "batch62", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "state": {"source": "research/sec_xbrl/filings_batch43.csv (batch 43 fetch, first-reported values, filed date)",
              "burning": "net_income < 0 and ocf < 0 in the latest filing filed <= event day", "max_days": STATE_MAX_DAYS},
    "parents": {"formd": "batch 30 form_d events", "unreg": "batch 24 unregistered_sale (8-K 3.02) events"},
    "books": {"formd_burn20_short": {"parent": "formd", "state": "burn"}, "formd_noburn20_short": {"parent": "formd", "state": "noburn"},
              "unreg_burn20_short": {"parent": "unreg", "state": "burn"}, "unreg_noburn20_short": {"parent": "unreg", "state": "noburn"}},
    "references": {"formd20_short": "batch30_formd20_short.csv", "unreg_sale20_short": "batch24_unreg_sale20_short.csv"},
    "rule": SHORT20, "borrow_pa": 0.05, "min_events": MIN_EVENTS, "min_repro_corr": 0.95, "hindsight": [], "variants": True,
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 365, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint(), "b24": B24.fingerprint(), "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 62 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def burn_state(events: pd.DataFrame, F: pd.DataFrame, cik_of: dict[str, int]) -> tuple[pd.DataFrame, dict]:
    """Each event joined to the issuer's latest filing filed on or before the event day within STATE_MAX_DAYS.
    Adds columns state ('burn', 'noburn' or 'no state') and filed."""
    e = events[["symbol", "date"]].drop_duplicates().copy()
    e["date"] = pd.to_datetime(e["date"])
    e["cik"] = e["symbol"].map(cik_of).fillna(-1).astype(int)       # names without a CIK get no filing: "no state"
    f = F.dropna(subset=["net_income", "ocf"])[["cik", "filed", "net_income", "ocf"]].copy()
    f["filed"] = pd.to_datetime(f["filed"])
    f["cik"] = f["cik"].astype(int)
    f = f.sort_values("filed")
    e = e.sort_values("date")
    j = pd.merge_asof(e, f, left_on="date", right_on="filed", by="cik", direction="backward", tolerance=pd.Timedelta(days=STATE_MAX_DAYS))
    has = j["filed"].notna()
    burn = has & (j["net_income"] < 0) & (j["ocf"] < 0)
    j["state"] = "no state"
    j.loc[has & ~burn, "state"] = "noburn"
    j.loc[burn, "state"] = "burn"
    rep = {"events": int(len(j)), "burn": int((j["state"] == "burn").sum()), "noburn": int((j["state"] == "noburn").sum()),
           "no_state": int((j["state"] == "no state").sum()),
           "median_filing_age_days": float((j.loc[has, "date"] - j.loc[has, "filed"]).dt.days.median()) if has.any() else None}
    return j, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/burn_state_batch62.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 62 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch62", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch62.json"
    if res_file.exists():
        sys.exit("batch 62 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    stored = {k: folder / v for k, v in SPEC["references"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl] + list(stored.values())
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    idx_files = sorted((data / "research" / "sec_index_supply").glob("form_*.csv")) + sorted((data / "research" / "sec_8k" / "cik").glob("*.json"))
    prov = RG.provenance(Path(__file__), need + idx_files, base=data)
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
    cik_of = {sym: int(v["cik"]) for sym, v in sic.items() if sym in kept and v and v.get("cik")}
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    parents = {"formd": ev30["form_d"], "unreg": ev24["unregistered_sale"].drop_duplicates(["symbol", "date"]).sort_values("date")}
    parents = {k: v[pd.to_datetime(v["date"]) <= end] for k, v in parents.items()}
    F = pd.read_csv(xbrl, low_memory=False)
    states, state_rep = {}, {}
    for k, e in parents.items():
        states[k], state_rep[k] = burn_state(e, F, cik_of)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    refs, repro, parent_corr = {}, {}, {}
    ref_name = {"formd": "formd20_short", "unreg": "unreg_sale20_short"}
    for k, e in parents.items():
        refs[ref_name[k]], info[ref_name[k]] = B22.event_book(e, C, V, spy, rf, SPEC["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        st = pd.read_csv(stored[ref_name[k]], index_col=0, parse_dates=True)["ret"]
        a, b = refs[ref_name[k]].align(st, join="inner")
        ok = a.notna() & b.notna()
        repro[ref_name[k]] = {"days": int(ok.sum()), "corr": round(float(a[ok].corr(b[ok])), 4) if ok.sum() > 100 else None}
    if any((v["corr"] or 0) < SPEC["min_repro_corr"] for v in repro.values()):
        sys.exit("a rebuilt parent does not match its stored series: " + json.dumps(repro))
    for k, b in SPEC["books"].items():
        j = states[b["parent"]]
        e = j[j["state"] == b["state"]][["symbol", "date"]].sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, SPEC["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, SPEC["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
        p = refs[ref_name[b["parent"]]]
        a2, b2 = books[k].align(p, join="inner")
        ok2 = a2.notna() & b2.notna()
        parent_corr[k] = round(float(a2[ok2].corr(b2[ok2])), 3) if ok2.sum() > 100 else None
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "states": state_rep, "reproduction": repro, "parent_corr": parent_corr, "info": info, "results": {}, "references": {}, "regimes": {}}

    def score_one(k: str, r: pd.Series, trial: bool) -> dict | None:
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        if len(r) < 252:
            return {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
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
        sc["hindsight"] = False
        tier = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        sc["tier_v33"] = tier + (" (variant)" if trial else " (reference, no trial)")
        if not trial:
            sc["hindsight"] = True        # a reference rerun of a book already on the ledger: never a new pass
        if thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        sc["parent_corr"] = parent_corr.get(k)
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        return sc

    for k, r in books.items():
        res["results"][k] = score_one(k, r, True)
    for k, r in refs.items():
        res["references"][k] = score_one(k, r, False)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in {**books, **refs}.items():
        v.dropna().rename("ret").to_csv(folder / f"batch62_{k}.csv", header=True)
    row = RG.record(name="batch62", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 62: Form D and 8-K 3.02 shorts split by the issuer's XBRL cash-burn state (variants); sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("STATES " + json.dumps(state_rep, default=str))
    print("REPRODUCTION " + json.dumps(repro))
    print("PARENTCORR " + json.dumps(parent_corr))
    print("INFO " + json.dumps(info, default=str))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "hindsight", "near_stretch", "stretch_2_0", "why", "cost_text", "parent_corr")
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
