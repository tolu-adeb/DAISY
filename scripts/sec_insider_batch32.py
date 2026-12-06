"""Batch 32: insider filings, completed deals and the Form D blend (protocol v3.3, server runner).

Fresh SEC events from parts of EDGAR no batch has used, joined to the clean pool, rules fixed here before any return is
read:
  f144_20_short        Form 144, an insider's notice of a planned sale of restricted or control stock, filed under the
                       issuer's CIK. Short 20 sessions. Electronic filing became mandatory in April 2023, so most of the
                       history is 2023-04 on; if fewer than MIN_EVENTS events map to the pool the book reads "not in data".
  ins_cluster20_long   three or more Form 4 filings (insider transaction reports) under the issuer's CIK on distinct days
                       within 7 calendar days; long 20 sessions from the third. The index does not say buy or sell, so the
                       signal is filing intensity alone; both directions are registered as separate trials.
  ins_cluster20_short  the same events, short 20 sessions.
  acq20_short          8-K item 2.01 (completion of an acquisition or disposition): short the filer 20 sessions, the
                       post-deal acquirer drift.
  blend_v32            blend_v25a's parts + formd20_short (batch 30). The leg was chosen after its result, so this blend is
                       labelled HINDSIGHT whatever it scores.
Sizing and costs as batches 22-30 (2% an event, short gross capped 50%, long 100%, SPY hedge, borrow 5%, 10 bps a side).
Scoring v3.3 (Sharpe 1.2 + profit-factor goal, alpha t at the ledger bar, DSR, cost stress, regimes, 2.0 stretch flag).
Data: form.idx rows for forms 4 and 144 for pool CIKs (fetch step, research/sec_index_insider), the sec_8k store, bars
before 2025-07-01. Trials 5 (248 -> 253).

  cd ~/abg-next && .venv/bin/python scripts/sec_insider_batch32.py fetch | fingerprint | run   (or the batch runner)
Writes <data>/research/books/batch32.json and batch32_<book>.csv. Research, not advice.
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
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 1.0, "side": 1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch32", "protocol": "v3.3", "base": "batch30 (0ec72944fb412aa1)", "index_years": [2015, 2025],
    "index_forms": {"form144": ["144"], "form4": ["4"]},
    "cluster": {"form": "form4", "window_days": 7, "min_filings": 3},
    "items_8k": {"acq": "2.01"}, "since": "2015-01-01",
    "books": {"f144_20_short": {"events": ["form144"], "rule": SHORT20}, "ins_cluster20_long": {"events": ["cluster"], "rule": LONG20},
              "ins_cluster20_short": {"events": ["cluster"], "rule": SHORT20}, "acq20_short": {"events": ["acq"], "rule": SHORT20}},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS,
    "blends": {"blend_v32": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "formd20_short"]},
    "hindsight": ["blend_v32"],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 248, "this_batch": 5, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint(), "b30": B30.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 32 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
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
    """form.idx rows for forms 4 and 144, kept only for pool CIKs (Form 4 alone is ~150k rows a quarter)."""
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "sec_index_insider"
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


def all_events(data: Path, sic: dict, kept: set) -> tuple[dict[str, pd.DataFrame], dict]:
    """form144, cluster (3+ Form 4 filing days within 7 days, dated at the third) and acq (8-K item 2.01) events."""
    sym_of = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    files = sorted((data / "research" / "sec_index_insider").glob("form_*.csv"))
    df = pd.concat([pd.read_csv(f, dtype={"form": str}) for f in files], ignore_index=True) if files else pd.DataFrame(columns=["form", "company", "cik", "date"])
    df["symbol"] = df["cik"].map(sym_of)
    df = df[df["symbol"].notna()].copy()
    df["date"] = pd.to_datetime(df["date"])
    out = {}
    e = df[df["form"].isin(SPEC["index_forms"]["form144"])].drop_duplicates(["symbol", "date"]).sort_values("date")
    out["form144"] = e[["symbol", "date", "form"]]
    f4 = df[df["form"].isin(SPEC["index_forms"][SPEC["cluster"]["form"]])].drop_duplicates(["symbol", "date"]).sort_values(["symbol", "date"])
    k = SPEC["cluster"]["min_filings"] - 1
    back = f4.groupby("symbol")["date"].shift(k)
    trig = f4[(f4["date"] - back) <= pd.Timedelta(days=SPEC["cluster"]["window_days"])]
    out["cluster"] = trig.assign(form="4x3")[["symbol", "date", "form"]].sort_values("date")
    rows = []
    want = set(SPEC["items_8k"].values())
    for f in (data / "research" / "sec_8k" / "cik").glob("*.json"):
        sym = sym_of.get(int(f.stem))
        if sym is None:
            continue
        for r in json.loads(f.read_text()):
            if str(r.get("date", "")) < SPEC["since"]:
                continue
            items = {x.strip() for x in str(r["items"]).split(",")}
            for code in items & want:
                rows.append({"symbol": sym, "date": r["date"], "form": r["form"], "code": code})
    k8 = pd.DataFrame(rows, columns=["symbol", "date", "form", "code"])
    k8["date"] = pd.to_datetime(k8["date"])
    for ev, code in SPEC["items_8k"].items():
        e = k8[k8["code"] == code].drop_duplicates(["symbol", "date"]).sort_values("date")
        out[ev] = e[["symbol", "date", "form"]]
    rep = {ev: {"events": int(len(e)), "names": int(e["symbol"].nunique()),
                "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}} for ev, e in out.items()}
    rep["index_rows_mapped"] = int(len(df))
    rep["form4_filing_days"] = int(len(f4))
    return out, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/sec_insider_batch32.py fetch | fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 32 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch32", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch32.json"
    if res_file.exists():
        sys.exit("batch 32 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    iins = sorted((data / "research" / "sec_index_insider").glob("form_*.csv"))
    need = {"late_filer20_short": folder / "batch22_late_filer20_short.csv", "unreg_sale20_short": folder / "batch24_unreg_sale20_short.csv",
            "formd20_short": folder / "batch30_formd20_short.csv"}
    if not iins or not all(f.exists() for f in need.values()):
        sys.exit("needs `fetch`, batch 22, batch 24 and batch 30 first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv", *need.values()] + iins + sorted(
        (data / "research" / "sec_8k" / "cik").glob("*.json"))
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
        v.dropna().rename("ret").to_csv(folder / f"batch32_{k}.csv", header=True)
    row = RG.record(name="batch32", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 32: insider filings, completed deals, Form D blend")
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
