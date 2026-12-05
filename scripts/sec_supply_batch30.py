"""Batch 30 (docs/29, "Batch 30: share-supply filings and IPO lockups"), server runner, protocol v3.3. Registered first.

Fresh SEC events from a part of EDGAR's full index no batch has used, joined to the clean pool, rules fixed before any
return is read, all counted. Every one is a forced or announced increase in the supply of a company's shares, the
family where the two kept SEC edges (NT late filers, 8-K 3.02 unregistered sales) came from:
  shelf        S-3 and S-3ASR registration statements: the company registers shares to sell later (shelf);
  form_d       Form D: notice of an exempt (private) offering of securities;
  followon     424B4 prospectus after a company's first one: a seasoned public offering;
  lockup       the first 424B4 of a company is its IPO prospectus; insiders' 180-day lockup ends 180 calendar days
               later, when their selling is allowed: short from about 8 calendar days before the end for 10 sessions.
Shorts use batch 22's sizing and costs (2% an event, short gross capped at 50%, SPY hedge, borrow 5% a year, 10 bps a
side), 20 sessions except the lockup book (10). supply20_short = shelf + form_d + followon together; blend_v30 =
blend_v25a's parts + supply20_short, fixed now, before any of these books is seen. Scoring v3.3 (profit factor beside
Sharpe; the pass tier needs the profit-factor condition). Every-regime test on all six (report only). Data: form.idx
rows for these forms (fetch step, cached under research/sec_index_supply), bars before 2025-07-01. Trials 6.

  cd ~/abg-next && .venv/bin/python scripts/sec_supply_batch30.py fetch | fingerprint | run   (or the batch runner)
Writes <data>/research/sec_index_supply/, research/books/batch30.json and batch30_<name>.csv. Research, not advice.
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
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
from etf_books_batch import blend  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
SHORT10 = {"hold": 10, "per_event": 0.02, "cap": 0.5, "side": -1}
SPEC = {
    "batch": "batch30", "protocol": "v3.3", "base": "batch28 (73c3d474501a3587)", "index_years": [2015, 2025],
    "index_forms": {"shelf": ["S-3", "S-3ASR"], "form_d": ["D"], "prospectus": ["424B4"]},
    "lockup": {"days": 180, "lead_days": 8, "hold": 10},
    "books": {"shelf20_short": {"events": ["shelf"], "rule": SHORT20}, "formd20_short": {"events": ["form_d"], "rule": SHORT20},
              "followon20_short": {"events": ["followon"], "rule": SHORT20}, "lockup10_short": {"events": ["lockup"], "rule": SHORT10},
              "supply20_short": {"events": ["shelf", "form_d", "followon"], "rule": SHORT20}},
    "borrow_pa": 0.05,
    "blends": {"blend_v30": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "supply20_short"]},
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 239, "this_batch": 6, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint(), "b24": B24.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 30 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "sec_index_supply"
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
    """shelf, form_d, followon (a company's 424B4 after its first) and lockup (first 424B4 + 180 days - 8) events."""
    sym_of = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    files = sorted((data / "research" / "sec_index_supply").glob("form_*.csv"))
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True) if files else pd.DataFrame(columns=["form", "company", "cik", "date"])
    df["symbol"] = df["cik"].map(sym_of)
    df = df[df["symbol"].notna()].copy()
    df["date"] = pd.to_datetime(df["date"])
    out = {}
    for ev in ("shelf", "form_d"):
        e = df[df["form"].isin(SPEC["index_forms"][ev])].drop_duplicates(["symbol", "date"]).sort_values("date")
        out[ev] = e[["symbol", "date", "form"]]
    p = df[df["form"].isin(SPEC["index_forms"]["prospectus"])].drop_duplicates(["symbol", "date"]).sort_values(["symbol", "date"])
    first = p.groupby("symbol")["date"].transform("min")
    out["followon"] = p[p["date"] > first][["symbol", "date", "form"]].sort_values("date")
    ipo = p[p["date"] == first]
    lk = ipo.assign(date=ipo["date"] + pd.Timedelta(days=SPEC["lockup"]["days"] - SPEC["lockup"]["lead_days"]), form="lockup")
    out["lockup"] = lk[["symbol", "date", "form"]].sort_values("date")
    rep = {ev: {"events": int(len(e)), "names": int(e["symbol"].nunique()),
                "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}} for ev, e in out.items()}
    rep["index_rows_mapped"] = int(len(df))
    return out, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/sec_supply_batch30.py fetch | fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 30 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch30", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch30.json"
    if res_file.exists():
        sys.exit("batch 30 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    isup = sorted((data / "research" / "sec_index_supply").glob("form_*.csv"))
    need = [folder / "batch22_late_filer20_short.csv", folder / "batch24_unreg_sale20_short.csv"]
    if not isup or not all(f.exists() for f in need):
        sys.exit("needs `fetch`, batch 22 and batch 24 first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv"] + need + isup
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
    for k, b in SPEC["books"].items():
        e = pd.concat([ev[x] for x in b["events"]], ignore_index=True).drop_duplicates(["symbol", "date"]).sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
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
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch30_{k}.csv", header=True)
    row = RG.record(name="batch30", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 30: share-supply filings and IPO lockups")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "checks", "v32_significant", "tier_v33", "near_stretch", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
