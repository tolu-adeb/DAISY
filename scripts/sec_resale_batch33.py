"""Batch 33: resale and small-cap share registrations (protocol v3.3, server runner, auto queue).

The strongest family found so far is announced new share supply at small companies (NT late filers, 8-K 3.02 private
sales, Form D private placements). The registrations that let those privately placed shares be SOLD into the market are
a different filing and a later moment: the overhang. Fresh form.idx rows joined to the clean pool, rules fixed here
before any return is read:
  s1_20_short      S-1 registration statements, excluding a company's first-ever S-1 (an IPO registration: no listed
                   stock yet) and counting at most one S-1 per company per 90 days (amendment chains are one event).
                   Resale S-1s register PIPE and warrant shares for sale; short 20 sessions.
  b3_20_short      424B3 prospectuses (the final resale prospectus), at most one per company per 60 days and not for
                   SIC 6000-6999 (banks and brokers file 424B3s daily for structured notes). Short 20 sessions.
  f_20_short       F-1, F-3 and F-3ASR (foreign private issuers' registrations, the ADRs in the pool), one per company
                   per 90 days, excluding a company's first-ever F-1. Short 20 sessions.
  resale20_short   the three together (one event per company per day).
  blend_v33        blend_v32's parts (SPY, tlt_month_end, rebal_flow_ls, late_filer20_short, unreg_sale20_short,
                   formd20_short) + resale20_short. HINDSIGHT by construction (the Form D leg was chosen after batch 30).
Sizing and costs as batches 22-32 (2% an event, short gross capped 50%, SPY hedge, borrow 5%, 10 bps a side). Scoring
v3.3 (Sharpe 1.2 + profit-factor goal, alpha t at the ledger bar, DSR, cost stress, regimes, 2.0 stretch flag); a book
with fewer than MIN_EVENTS events used reads "not in data" and its trial still counts. Data: form.idx rows for these
forms kept for pool CIKs (fetch step, research/sec_index_resale), bars before 2025-07-01. Trials 5 (253 -> 258).

  cd ~/abg-next && .venv/bin/python scripts/sec_resale_batch33.py fetch | fingerprint | run   (or the batch runner)
Writes <data>/research/books/batch33.json and batch33_<book>.csv. Research, not advice.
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
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
from etf_books_batch import blend  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch33", "protocol": "v3.3", "base": "batch32 (e58b1e422c3d18df)", "index_years": [2015, 2025],
    "index_forms": {"s1": ["S-1"], "b3": ["424B3"], "f": ["F-1", "F-3", "F-3ASR"]},
    "dedupe_days": {"s1": 90, "b3": 60, "f": 90}, "skip_first_ever": ["s1", "f"], "b3_exclude_sic": [6000, 6999],
    "books": {"s1_20_short": {"events": ["s1"], "rule": SHORT20}, "b3_20_short": {"events": ["b3"], "rule": SHORT20},
              "f_20_short": {"events": ["f"], "rule": SHORT20}, "resale20_short": {"events": ["s1", "b3", "f"], "rule": SHORT20}},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS,
    "blends": {"blend_v33": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "formd20_short", "resale20_short"]},
    "hindsight": ["blend_v33"],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 253, "this_batch": 5, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint(), "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 33 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def pool_ciks(data: Path) -> set[int]:
    clean = data / "research" / "wide_clean"
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    return {int(v["cik"]) for k, v in sic.items() if k in kept and v and v.get("cik")}


def fetch(s, data: Path) -> dict:
    """form.idx rows for the resale forms, kept only for pool CIKs (424B3 alone is tens of thousands of rows a quarter)."""
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "sec_index_resale"
    out.mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    forms = {f for v in SPEC["index_forms"].values() for f in v}
    ciks = pool_ciks(data)
    rep = {}
    with httpx.Client(timeout=180.0, follow_redirects=True) as cl:
        for y in range(SPEC["index_years"][0], SPEC["index_years"][1] + 1):
            for q in range(1, 5):
                f = out / f"form_{y}Q{q}.csv"
                if f.exists():
                    rep[f"{y}Q{q}"] = "cached"
                    continue
                time.sleep(0.2)
                r = cl.get(f"https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{q}/form.idx", headers=sh)
                if r.status_code != 200:
                    rep[f"{y}Q{q}"] = f"HTTP {r.status_code}"
                    continue
                df = B22.parse_index(r.text, forms)
                total = {k: int(v) for k, v in df["form"].value_counts().items()}
                df = df[df["cik"].isin(ciks)]
                df.to_csv(f, index=False)
                rep[f"{y}Q{q}"] = {"all": total, "pool": {k: int(v) for k, v in df["form"].value_counts().items()}}
    return rep


def _dedupe(e: pd.DataFrame, days: int) -> pd.DataFrame:
    """Keep a company's filing only if its previous kept filing is more than ``days`` days before it."""
    keep, last = [], {}
    for sym, d in zip(e["symbol"], e["date"]):
        p = last.get(sym)
        ok = p is None or (d - p).days > days
        keep.append(ok)
        if ok:
            last[sym] = d
    return e[pd.Series(keep, index=e.index)]


def all_events(data: Path, sic: dict, kept: set) -> tuple[dict[str, pd.DataFrame], dict]:
    """s1, b3 and f events after the first-ever and dedupe rules; the index covers 2015 on, so 'first-ever' means first since 2015."""
    sym_of, sic_of = {}, {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
            try:
                sic_of[sym] = int(str(v.get("sic") or "").strip() or 0)
            except ValueError:
                sic_of[sym] = 0
    files = sorted((data / "research" / "sec_index_resale").glob("form_*.csv"))
    df = pd.concat([pd.read_csv(f, dtype={"form": str}) for f in files], ignore_index=True) if files else pd.DataFrame(columns=["form", "company", "cik", "date"])
    df["symbol"] = df["cik"].map(sym_of)
    df = df[df["symbol"].notna()].copy()
    df["date"] = pd.to_datetime(df["date"])
    out, rep = {}, {}
    lo, hi = SPEC["b3_exclude_sic"]
    for ev, forms in SPEC["index_forms"].items():
        e = df[df["form"].isin(forms)].drop_duplicates(["symbol", "date"]).sort_values(["symbol", "date"])
        raw = int(len(e))
        if ev in SPEC["skip_first_ever"]:
            first = e.groupby("symbol")["date"].transform("min")
            e = e[e["date"] > first]
        if ev == "b3":
            e = e[~e["symbol"].map(lambda s_: lo <= sic_of.get(s_, 0) <= hi)]
        e = _dedupe(e, SPEC["dedupe_days"][ev])
        out[ev] = e[["symbol", "date", "form"]].sort_values("date")
        rep[ev] = {"rows": raw, "events": int(len(e)), "names": int(e["symbol"].nunique()),
                   "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}}
    rep["index_rows_mapped"] = int(len(df))
    return out, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/sec_resale_batch33.py fetch | fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if argv[0] == "fetch":
        print(json.dumps(fetch(s, data)))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 33 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch33", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch33.json"
    if res_file.exists():
        sys.exit("batch 33 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    ires = sorted((data / "research" / "sec_index_resale").glob("form_*.csv"))
    need = {"late_filer20_short": folder / "batch22_late_filer20_short.csv", "unreg_sale20_short": folder / "batch24_unreg_sale20_short.csv",
            "formd20_short": folder / "batch30_formd20_short.csv"}
    if not ires or not all(f.exists() for f in need.values()):
        sys.exit("needs `fetch`, batch 22, batch 24 and batch 30 first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv", *need.values()] + ires
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ev, ev_rep = all_events(data, sic, kept)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = pd.concat([ev[x] for x in b["events"]], ignore_index=True).drop_duplicates(["symbol", "date"]).sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in B22.SPEC["prior_files"].items() if (folder / f).exists()}
    for k, f in need.items():
        prior[k] = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
    pool = pd.DataFrame({"SPY": spy_ret, **{k: v.reindex(idx) for k, v in prior.items()}, **books})
    for name, cols in SPEC["blends"].items():
        P = pool[cols]
        P = P[P.notna().all(axis=1).cumsum() > 0]
        books[name] = blend(P, rf.reindex(P.index).fillna(0.0), B22.SPEC["blend"])["ret"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        if len(r) < 252:
            res["results"][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": k in SPEC["hindsight"]}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in books0:
            sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["hindsight"] = k in SPEC["hindsight"]
        sc["tier_v33"] = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                          else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        if thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch33_{k}.csv", header=True)
    row = RG.record(name="batch33", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 33: resale and small-cap share registrations")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "checks", "v32_significant", "tier_v33", "hindsight", "near_stretch", "stretch_2_0", "why", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
