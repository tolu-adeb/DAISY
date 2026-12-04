"""Batch 23 (docs/29, "Batch 23: SEC distress events and the late-filer mix"), server, protocol v3.2. Registered first.

Batch 22's lead: shorting companies that announce a late 10-K/10-Q (NT filing) for 20 sessions earned about 6% a year
over SPY with beta near zero (alpha t 2.35, under the 3.66 bar). This batch asks two questions, rules fixed before any
return is read, all counted:
  1. Does it add to the kept mix?  blend_v23 = batch 3's inverse-vol blend of SPY, tlt_month_end, rebal_flow_ls and
     late_filer20_short (exactly as batch 22 built it; no activist book).
  2. Do other distress filings carry the same signal?  8-K items from each company's SEC filing history
     (data.sec.gov/submissions, "items" of every original 8-K; amendments left out): 4.01 auditor change, 4.02 non-reliance on past statements
     (restatement), 3.01 notice of delisting or failure to meet a listing rule. Each is a 20-session short with batch
     22's sizing (2% an event, short capped at 50%, SPY hedge, borrow 5% a year, 10 bps a side), and distress20_short
     shorts every event of the four kinds (NT filings included). blend_v23_distress = the kept mix + distress20_short.
Report only (not trials): the every-regime test (scripts/laptop_regimes.py rule) on late_filer20_short.
Window, pool, timing, filters and scoring are batch 22's. Trials 6 (197 -> 203). Ledger row through run_guard.

  cd ~/abg-next && .venv/bin/python scripts/sec_distress_batch23.py fetch      # data step: 8-K items per company
  cd ~/abg-next && .venv/bin/python scripts/sec_distress_batch23.py fingerprint | run
Writes <data>/research/sec_8k/, research/books/batch23.json and batch23_<name>.csv. Research, not advice.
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
from etf_books_batch import blend  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
BOOK = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
SPEC = {
    "batch": "batch23", "protocol": "v3.2", "base": "batch22 (4943dd5a4d5ccda8)", "since": "2015-01-01",
    "items": {"auditor_change": "4.01", "restatement": "4.02", "delist_notice": "3.01"}, "forms_8k": ["8-K"],
    "books": {"auditor20_short": ["auditor_change"], "restate20_short": ["restatement"], "delist_notice20_short": ["delist_notice"],
              "distress20_short": ["late_filer", "auditor_change", "restatement", "delist_notice"]},
    "book_rule": BOOK, "borrow_pa": 0.05,
    "blends": {"blend_v23": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short"],
               "blend_v23_distress": ["SPY", "tlt_month_end", "rebal_flow_ls", "distress20_short"]},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 197, "this_batch": 6, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 23 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def rows_8k(block: dict, since: str) -> list[dict]:
    out = []
    forms, dates, items = block.get("form") or [], block.get("filingDate") or [], block.get("items") or []
    for f, d, it in zip(forms, dates, items):
        if f in SPEC["forms_8k"] and d >= since and it:
            out.append({"form": f, "date": d, "items": it})
    return out


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    clean = data / "research" / "wide_clean"
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ciks = sorted({int(v["cik"]) for k, v in sic.items() if k in kept and v and v.get("cik")})
    out = data / "research" / "sec_8k"
    (out / "cik").mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    t0, failed, n8 = time.time(), 0, 0
    with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
        for i, c in enumerate(ciks):
            f = out / "cik" / f"{c}.json"
            if f.exists():
                continue
            try:
                time.sleep(0.12)
                j = cl.get(f"https://data.sec.gov/submissions/CIK{c:010d}.json", headers=sh).json()
                rows = rows_8k(j.get("filings", {}).get("recent", {}), SPEC["since"])
                for extra in j.get("filings", {}).get("files", []) or []:
                    if str(extra.get("filingTo", "9999")) < SPEC["since"]:
                        continue
                    time.sleep(0.12)
                    rows += rows_8k(cl.get(f"https://data.sec.gov/submissions/{extra['name']}", headers=sh).json(), SPEC["since"])
                f.write_text(json.dumps(rows))
                n8 += len(rows)
            except Exception:
                failed += 1
            if (i + 1) % 500 == 0:
                print(json.dumps({"companies": i + 1, "of": len(ciks), "failed": failed, "seconds": round(time.time() - t0)}), flush=True)
    files = list((out / "cik").glob("*.json"))
    return {"companies": len(ciks), "with_file": len(files), "failed": failed, "seconds": round(time.time() - t0)}


def distress_events(data: Path, sic: dict, kept: set) -> tuple[dict[str, pd.DataFrame], dict]:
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
            for ev, code in SPEC["items"].items():
                if code in items:
                    rows.append({"symbol": sym, "date": r["date"], "form": r["form"], "event": ev})
    df = pd.DataFrame(rows, columns=["symbol", "date", "form", "event"])
    df["date"] = pd.to_datetime(df["date"])
    out, rep = {}, {}
    for ev in SPEC["items"]:
        e = df[df["event"] == ev].drop_duplicates(["symbol", "date"]).sort_values("date")
        out[ev] = e[["symbol", "date", "form"]]
        rep[ev] = {"events": int(len(e)), "names": int(e["symbol"].nunique()),
                   "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}}
    return out, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/sec_distress_batch23.py fetch | fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 23 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch23", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch23.json"
    if res_file.exists():
        sys.exit("batch 23 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    k8 = data / "research" / "sec_8k" / "cik"
    if not k8.exists() or not (folder / "batch22_late_filer20_short.csv").exists():
        sys.exit("needs `fetch` and batch 22 first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv",
              folder / "batch22_late_filer20_short.csv"] + sorted((data / "research" / "sec_index").glob("form_*.csv")) + sorted(k8.glob("*.json"))
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev, ev_rep = distress_events(data, sic, kept)
    ev["late_filer"] = ev22["late_filer"]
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
           "events": ev_rep, "info": info, "results": {}}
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
    res["regimes_late_filer20_short"] = regime_score(lf20[lf20.index >= pd.Timestamp(B22.SPEC["score_from"])], rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch23_{k}.csv", header=True)
    row = RG.record(name="batch23", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 23: SEC distress events, late-filer mix")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "full_wf_sharpe",
            "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v32", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES late_filer20_short " + json.dumps(res["regimes_late_filer20_short"], default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
