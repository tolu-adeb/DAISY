"""Batch 25 (docs/29, "Batch 25: filing lag and the share-sale mix"), server, protocol v3.2. Registered first.

Two things, rules fixed before any return is read, all counted:
  filing lag   a company's own filing timing as the signal (no NT form needed): a 10-K or 10-Q filed at least 7 calendar
               days LATER than the same form a year earlier (the filing nearest 365 days before, within 45 days) is a
               "slipped" filer, shorted 20 sessions (slip20_short); one filed at least 7 days EARLIER is an "early"
               filer, held long 20 sessions (early20_long). Amendments (10-K/A, 10-Q/A) are not events. Idea from
               Chambers and Penman (1984) and the late-filer literature; the 7-day and 20-session numbers are fixed
               here, not searched. Sizing and costs as batch 22 (2% an event, shorts capped at 50%, longs at 100%, SPY
               hedge, borrow 5% a year on shorts, 10 bps a side).
  share-sale   blend_v25a = batch 23's parts with unreg_sale20_short in place of batch 24's dilution union (SPY,
               tlt_month_end, rebal_flow_ls, late_filer20_short, unreg_sale20_short). This leg was chosen AFTER batch 24
               showed the union's weaker half, so it is counted as a trial and labelled as hindsight in docs/29.
  blend_v25    = blend_v25a's parts + slip20_short + early20_long, fixed now, before the lag books are seen.
Report only (not trials): every-regime test on the two lag books and the two blends. Window, pool, timing, filters and
scoring are batch 22's (data before 2025-07-01). Trials 4 (216 -> 220; runs after batch 26, order swapped Dec 5 so batch 26 could run before the presentation). Ledger row through run_guard.

  cd ~/abg-next && .venv/bin/python scripts/sec_filing_lag_batch25.py fetch      # data step: 10-K / 10-Q rows from form.idx
  cd ~/abg-next && .venv/bin/python scripts/sec_filing_lag_batch25.py fingerprint | run
Writes <data>/research/sec_index_10x/, research/books/batch25.json and batch25_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
from etf_books_batch import blend  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG = {"hold": 20, "per_event": 0.02, "cap": 1.0, "side": 1}
SPEC = {
    "batch": "batch25", "protocol": "v3.2", "base": "batch24 (417f39f6dbe86ff7)", "index_years": [2015, 2025],
    "forms": ["10-K", "10-Q"], "lag": {"year_days": 365, "match_window_days": 45, "slip_days": 7, "early_days": -7},
    "books": {"slip20_short": {"event": "slipped", "rule": SHORT}, "early20_long": {"event": "early", "rule": LONG}},
    "borrow_pa": {"short": 0.05},
    "blends": {"blend_v25a": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short"],
               "blend_v25": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "slip20_short", "early20_long"]},
    "hindsight": {"blend_v25a": "unreg_sale20_short chosen after batch 24's result"},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 216, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b24": B24.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 25 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "sec_index_10x"
    out.mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    forms = set(SPEC["forms"])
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


def lag_events(data: Path, sic: dict, kept: set) -> tuple[dict[str, pd.DataFrame], dict]:
    """Slipped and early filers: each 10-K / 10-Q matched to the same company's same form nearest a year earlier."""
    sym_of = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    df = pd.concat([pd.read_csv(f) for f in sorted((data / "research" / "sec_index_10x").glob("form_*.csv"))], ignore_index=True)
    df = df[df["form"].isin(SPEC["forms"])].copy()
    df["symbol"] = df["cik"].map(sym_of)
    df = df[df["symbol"].notna()]
    df["date"] = pd.to_datetime(df["date"])
    df = df.drop_duplicates(["cik", "form", "date"]).sort_values(["cik", "form", "date"])
    lg = SPEC["lag"]
    rows = []
    for (cik, form), g in df.groupby(["cik", "form"], sort=False):
        d = g["date"].to_numpy()
        for i in range(len(d)):
            target = d[i] - np.timedelta64(lg["year_days"], "D")
            prev = d[:i]
            if len(prev) == 0:
                continue
            j = int(np.argmin(np.abs(prev - target)))
            off = (prev[j] - target) / np.timedelta64(1, "D")              # +: last year's was later than a year ago; -: earlier
            if abs(off) > lg["match_window_days"]:
                continue
            lag_days = -off                                                 # this filing vs same date last year, in days late
            ev = "slipped" if lag_days >= lg["slip_days"] else "early" if lag_days <= lg["early_days"] else None
            if ev:
                rows.append({"symbol": g["symbol"].iloc[0], "date": pd.Timestamp(d[i]), "form": form, "event": ev, "lag_days": float(lag_days)})
    out = pd.DataFrame(rows, columns=["symbol", "date", "form", "event", "lag_days"])
    res, rep = {}, {"filings_mapped": int(len(df))}
    for ev in ("slipped", "early"):
        e = out[out["event"] == ev].drop_duplicates(["symbol", "date"]).sort_values("date")
        res[ev] = e[["symbol", "date", "form"]]
        rep[ev] = {"events": int(len(e)), "names": int(e["symbol"].nunique()), "median_lag_days": float(e["lag_days"].median()) if len(e) else None,
                   "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}}
    return res, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/sec_filing_lag_batch25.py fetch | fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 25 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch25", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch25.json"
    if res_file.exists():
        sys.exit("batch 25 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    i10 = sorted((data / "research" / "sec_index_10x").glob("form_*.csv"))
    need = [folder / "batch22_late_filer20_short.csv", folder / "batch24_unreg_sale20_short.csv"]
    if not i10 or not all(f.exists() for f in need):
        sys.exit("needs `fetch`, batch 22 and batch 24 first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv"] + need + i10
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ev, ev_rep = lag_events(data, sic, kept)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info = {}, {}, {}
    for k, b in SPEC["books"].items():
        books[k], info[k] = B22.event_book(ev[b["event"]], C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"]["short"])
        books0[k], _ = B22.event_book(ev[b["event"]], C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"]["short"])
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in B22.SPEC["prior_files"].items() if (folder / f).exists()}
    prior["late_filer20_short"] = pd.read_csv(need[0], index_col=0, parse_dates=True)["ret"]
    prior["unreg_sale20_short"] = pd.read_csv(need[1], index_col=0, parse_dates=True)["ret"]
    pool = pd.DataFrame({"SPY": spy_ret, **{k: v.reindex(idx) for k, v in prior.items()}, **books})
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
        sc["hindsight"] = SPEC["hindsight"].get(k)
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch25_{k}.csv", header=True)
    row = RG.record(name="batch25", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 25: filing lag books, share-sale mix")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "full_wf_sharpe",
            "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v32", "hindsight", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
