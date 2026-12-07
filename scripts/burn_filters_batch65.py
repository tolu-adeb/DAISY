"""Batch 65: the cash-burn filter on the other supply filings, and burners split by how fast the cash runs out
(protocol v3.3 rules, v3.4 sample; Toluwani Dec 7 2026: "more depth strategy searching ... with the help of this new insight").

Batch 62 put the Form D and 8-K 3.02 shorts' return with issuers whose latest 10-K/10-Q showed a net loss and negative
operating cash flow. Two questions follow, rules fixed here before any return is read. Burning and the filing join are
batch 62's (latest filing on or before the event, within 400 days; burning = net loss and negative operating cash flow).
A. Does the filter lift the other supply filings, the ones that read kept, close or below on their own?
  late_burn20_short      NT 10-K/10-Q late filers (batch 22 events) at burning issuers; parent late_filer20_short 0.99
  resale_burn20_short    S-1 / 424B3 / F-forms resale registrations (batch 33 union) at burning issuers; parent 1.13
  shelf_burn20_short     S-3 / S-3ASR shelf registrations (batch 30 events) at burning issuers; parent shelf20_short, closed
  svspike_burn20_short   FINRA dollar short-volume bursts (batch 42 events) at burning issuers; parent sv_spike20_short, kept
B. Among burning Form D sellers, does the speed of the burn matter?
  formd_fastburn20_short burn rate = operating cash flow annualised / total assets <= -0.25 (a quarter or more of the
                         balance sheet a year), from the same filing
  formd_slowburn20_short burn rate > -0.25 (burning, but slowly)
All event books: batch 22 engine, short 20 sessions, 2% an event, short gross cap 50%, SPY hedge, 5% borrow, 10 bps a
side. References, 0 trials: the parents' stored series scored on the same days (hindsight: true rows), plus
formd_burn20_short's stored series (batch 62). Every result is a "(variant)"; a variant earns an exam if it reaches the
passes tier or reads above its parent by more than one standard error. Under MIN_EVENTS events used reads "not in
data" and the trial counts. Six trials, ledger 382 -> 388.

  cd ~/abg-next && .venv/bin/python scripts/burn_filters_batch65.py fingerprint | run   (or the batch runner; no fetch)
Writes research/books/batch65.json and batch65_<book>.csv. Research, not advice.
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
import burn_state_batch62 as B62  # noqa: E402
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import finra_shvol_batch42 as B42  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_resale_batch33 as B33  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch65", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "state": {"source": "research/sec_xbrl/filings_batch43.csv", "max_days": B62.STATE_MAX_DAYS, "burning": "net_income < 0 and ocf < 0",
              "burn_rate": "ocf * (365.25 / ocf_days) / assets", "fast_max": -0.25},
    "books": {"late_burn20_short": {"events": "late_filer", "state": "burn", "parent": "late_filer20_short"},
              "resale_burn20_short": {"events": "resale", "state": "burn", "parent": "resale20_short"},
              "shelf_burn20_short": {"events": "shelf", "state": "burn", "parent": "shelf20_short"},
              "svspike_burn20_short": {"events": "sv_spike", "state": "burn", "parent": "sv_spike20_short"},
              "formd_fastburn20_short": {"events": "form_d", "state": "fast", "parent": "formd_burn20_short"},
              "formd_slowburn20_short": {"events": "form_d", "state": "slow", "parent": "formd_burn20_short"}},
    "references": {"late_filer20_short": "batch22_late_filer20_short.csv", "resale20_short": "batch33_resale20_short.csv",
                   "shelf20_short": "batch30_shelf20_short.csv", "sv_spike20_short": "batch42_sv_spike20_short.csv",
                   "formd_burn20_short": "batch62_formd_burn20_short.csv"},
    "rule": SHORT20, "borrow_pa": 0.05, "min_events": MIN_EVENTS, "hindsight": [], "variants": True,
    "exam_rule": "passes tier, or above the parent by more than one SE",
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 382, "this_batch": 6, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b62": B62.fingerprint(), "b33": B33.fingerprint(), "b42": B42.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 65 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def state_join(events: pd.DataFrame, F: pd.DataFrame, cik_of: dict[str, int]) -> tuple[pd.DataFrame, dict]:
    """Batch 62's join plus the burn rate; state in {burn, noburn, no state}, speed in {fast, slow} for burners with a rate."""
    e = events[["symbol", "date"]].drop_duplicates().copy()
    e["date"] = pd.to_datetime(e["date"])
    e["cik"] = e["symbol"].map(cik_of).fillna(-1).astype(int)
    f = F.dropna(subset=["net_income", "ocf"])[["cik", "filed", "net_income", "ocf", "ocf_days", "assets"]].copy()
    f["filed"] = pd.to_datetime(f["filed"])
    f["cik"] = f["cik"].astype(int)
    j = pd.merge_asof(e.sort_values("date"), f.sort_values("filed"), left_on="date", right_on="filed", by="cik", direction="backward",
                      tolerance=pd.Timedelta(days=SPEC["state"]["max_days"]))
    has = j["filed"].notna()
    burn = has & (j["net_income"] < 0) & (j["ocf"] < 0)
    j["state"] = "no state"
    j.loc[has & ~burn, "state"] = "noburn"
    j.loc[burn, "state"] = "burn"
    okr = burn & (j["assets"] > 0) & (j["ocf_days"] > 0)
    j["burn_rate"] = np.where(okr, j["ocf"] * (365.25 / j["ocf_days"]) / j["assets"], np.nan)
    j["speed"] = np.where(okr & (j["burn_rate"] <= SPEC["state"]["fast_max"]), "fast", np.where(okr, "slow", "none"))
    rep = {"events": int(len(j)), "burn": int(burn.sum()), "noburn": int((j["state"] == "noburn").sum()), "no_state": int((~has).sum()),
           "fast": int((j["speed"] == "fast").sum()), "slow": int((j["speed"] == "slow").sum()), "burn_without_rate": int((burn & ~okr).sum()),
           "burn_rate_median": float(j.loc[okr, "burn_rate"].median()) if okr.any() else None}
    return j, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/burn_filters_batch65.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 65 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch65", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch65.json"
    if res_file.exists():
        sys.exit("batch 65 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    xbrl = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    refs = {k: folder / v for k, v in SPEC["references"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", xbrl] + list(refs.values())
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    stores = [sorted((data / "research" / d).glob("*.csv"))[-3:] for d in ("sec_index", "sec_index_supply", "sec_index_resale", "finra_shvol")]
    prov = RG.provenance(Path(__file__), need + [p for st in stores for p in st], base=data)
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
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev30, _ = B30.all_events(data, sic, kept)
    ev33, _ = B33.all_events(data, sic, kept)
    S_, T_, rep_shv = B42.load_shvol(data, C)
    bev, rep_b = B42.all_events(S_, T_, C, V)
    events = {"late_filer": ev22["late_filer"], "form_d": ev30["form_d"], "shelf": ev30["shelf"],
              "resale": pd.concat([ev33[x] for x in ("s1", "b3", "f")], ignore_index=True), "sv_spike": bev["sv_spike"]}
    events = {k: v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"])).pipe(lambda d: d[d["date"] <= end]).drop_duplicates(["symbol", "date"]).sort_values("date")
              for k, v in events.items()}
    F = pd.read_csv(xbrl, low_memory=False)
    joined, state_rep = {}, {}
    for k, e in events.items():
        joined[k], state_rep[k] = state_join(e, F, cik_of)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    ref_series = {k: pd.read_csv(p, index_col=0, parse_dates=True)["ret"] for k, p in refs.items()}
    books, books0, info, thin, parent_corr = {}, {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        j = joined[b["events"]]
        e = j[(j["state"] == "burn") if b["state"] == "burn" else (j["speed"] == b["state"])][["symbol", "date"]].sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, SPEC["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, SPEC["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
        p = ref_series[b["parent"]]
        a2, b2 = books[k].align(p, join="inner")
        ok2 = a2.notna() & b2.notna()
        parent_corr[k] = round(float(a2[ok2].corr(b2[ok2])), 3) if ok2.sum() > 100 else None
        info[k]["parent"], info[k]["corr_with_parent"], info[k]["events_in_state"] = b["parent"], parent_corr[k], int(len(e))
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "states": state_rep, "shvol": rep_shv, "bursts": rep_b.get("sv_spike"), "info": info, "parent_corr": parent_corr, "results": {}, "references": {}, "regimes": {}}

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
        sc["tier_v33"] = tier + (" (variant)" if trial else " (reference, no trial)")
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
        v, p = res["results"][k], res["references"][b["parent"]]
        if v.get("recent_wf_sharpe") is not None and p.get("recent_wf_sharpe") is not None:
            lift = v["recent_wf_sharpe"] - p["recent_wf_sharpe"]
            v["lift_over_parent"] = round(lift, 3)
            v["exam_earned"] = bool(v["tier_v33"].startswith("passes") or lift > (v.get("recent_wf_se") or 9))
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch65_{k}.csv", header=True)
    row = RG.record(name="batch65", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 65: cash-burn filter on late filers, resale and shelf registrations and short bursts; Form D burners split fast/slow (variants); sample to 2026-11")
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
