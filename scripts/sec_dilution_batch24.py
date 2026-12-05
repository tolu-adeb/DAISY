"""Batch 24 (docs/29, "Batch 24: SEC dilution and management-change events"), server, protocol v3.2. Registered first.

Fresh SEC events joined to the clean pool, rules fixed before any return is read, all counted. Two documented effects
that batches 22 and 23 have not touched:
  dilution     a company selling new shares tends to lag afterwards (seasoned-offering underperformance). Events: 8-K
               item 3.02 (unregistered sales of equity) from each company's filing history (batch 23's sec_8k store)
               and prospectus supplements 424B5 from EDGAR's full index (shelf takedowns; bond deals are in there too,
               so this is a noisy proxy, taken as is).
  management   8-K item 5.02 (departure or appointment of directors and officers) and item 2.04 (triggering events
               that accelerate a debt obligation).
Each is a 20-session short with batch 22's sizing and costs (2% an event, short capped at 50%, SPY hedge, borrow 5% a
year, 10 bps a side), on the clean pool ($2+, $0.5m median daily dollar volume). dilution20_short shorts both dilution
kinds; blend_v24 = batch 23's blend_v23 parts (SPY, tlt_month_end, rebal_flow_ls, late_filer20_short) + dilution20_short,
fixed now, before any of these books is seen. Report only (not trials): the every-regime test on dilution20_short and
blend_v24. Window, pool, timing, filters and scoring are batch 22's (data before 2025-07-01). Trials 6 (203 -> 209).

  cd ~/abg-next && .venv/bin/python scripts/sec_dilution_batch24.py fetch      # data step: 424B5 rows from form.idx
  cd ~/abg-next && .venv/bin/python scripts/sec_dilution_batch24.py fingerprint | run
Writes <data>/research/sec_index_424/, research/books/batch24.json and batch24_<name>.csv. Research, not advice.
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
import sec_distress_batch23 as B23  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
from etf_books_batch import blend  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
BOOK = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
SPEC = {
    "batch": "batch24", "protocol": "v3.2", "base": "batch23 (790038f272f061a4)", "since": "2015-01-01",
    "items_8k": {"unregistered_sale": "3.02", "officer_change": "5.02", "debt_trigger": "2.04"},
    "index_forms": {"shelf_takedown": ["424B5"]}, "index_years": [2015, 2025],
    "books": {"unreg_sale20_short": ["unregistered_sale"], "takedown20_short": ["shelf_takedown"],
              "officer_change20_short": ["officer_change"], "debt_trigger20_short": ["debt_trigger"],
              "dilution20_short": ["unregistered_sale", "shelf_takedown"]},
    "book_rule": BOOK, "borrow_pa": 0.05,
    "blends": {"blend_v24": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "dilution20_short"]},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 203, "this_batch": 6, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b23": B23.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 24 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "sec_index_424"
    out.mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    forms = {f for v in SPEC["index_forms"].values() for f in v}
    rep = {}
    with httpx.Client(timeout=120.0, follow_redirects=True) as cl:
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
                df.to_csv(f, index=False)
                rep[f"{y}Q{q}"] = {k: int(v) for k, v in df["form"].value_counts().items()}
    return rep


def all_events(data: Path, sic: dict, kept: set) -> tuple[dict[str, pd.DataFrame], dict]:
    sym_of = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    rows = []
    for f in (data / "research" / "sec_8k" / "cik").glob("*.json"):
        sym = sym_of.get(int(f.stem))
        if sym is None:
            continue
        for r in json.loads(f.read_text()):
            items = {x.strip() for x in str(r["items"]).split(",")}
            for ev, code in SPEC["items_8k"].items():
                if code in items:
                    rows.append({"symbol": sym, "date": r["date"], "form": r["form"], "event": ev})
    idx_files = sorted((data / "research" / "sec_index_424").glob("form_*.csv"))
    if idx_files:
        df = pd.concat([pd.read_csv(f) for f in idx_files], ignore_index=True)
        df["symbol"] = df["cik"].map(sym_of)
        df = df[df["symbol"].notna()]
        for ev, forms in SPEC["index_forms"].items():
            e = df[df["form"].isin(forms)]
            rows += [{"symbol": a, "date": b, "form": c, "event": ev} for a, b, c in zip(e["symbol"], e["date"], e["form"])]
    df = pd.DataFrame(rows, columns=["symbol", "date", "form", "event"])
    df["date"] = pd.to_datetime(df["date"])
    out, rep = {}, {}
    for ev in list(SPEC["items_8k"]) + list(SPEC["index_forms"]):
        e = df[df["event"] == ev].drop_duplicates(["symbol", "date"]).sort_values("date")
        out[ev] = e[["symbol", "date", "form"]]
        rep[ev] = {"events": int(len(e)), "names": int(e["symbol"].nunique()),
                   "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}}
    return out, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/sec_dilution_batch24.py fetch | fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 24 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch24", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch24.json"
    if res_file.exists():
        sys.exit("batch 24 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    k8 = data / "research" / "sec_8k" / "cik"
    i424 = sorted((data / "research" / "sec_index_424").glob("form_*.csv"))
    if not k8.exists() or not i424 or not (folder / "batch22_late_filer20_short.csv").exists():
        sys.exit("needs `fetch`, batch 23's 8-K store and batch 22 first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv",
              folder / "batch22_late_filer20_short.csv"] + i424 + sorted(k8.glob("*.json"))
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
    books, books0, info = {}, {}, {}
    for k, evs in SPEC["books"].items():
        e = pd.concat([ev[x] for x in evs], ignore_index=True).drop_duplicates(["symbol", "date"]).sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, BOOK, B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, BOOK, {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
    lf20 = pd.read_csv(folder / "batch22_late_filer20_short.csv", index_col=0, parse_dates=True)["ret"]
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in B22.SPEC["prior_files"].items() if (folder / f).exists()}
    pool = pd.DataFrame({"SPY": spy_ret, **{k: v.reindex(idx) for k, v in prior.items()}, "late_filer20_short": lf20.reindex(idx), **books})
    for name, cols in SPEC["blends"].items():
        P = pool[cols]
        P = P[P.notna().all(axis=1).cumsum() > 0]
        books[name] = blend(P, rf.reindex(P.index).fillna(0.0), B22.SPEC["blend"])["ret"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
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
        sc["tier_v32"] = ("passes" if base and sig and rs >= 1.2 else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
        if k in ("dilution20_short", "blend_v24"):
            res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch24_{k}.csv", header=True)
    row = RG.record(name="batch24", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 24: SEC dilution and management-change events")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "full_wf_sharpe",
            "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v32", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps(res["regimes"], default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
