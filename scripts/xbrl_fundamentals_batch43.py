"""Batch 43: point-in-time XBRL fundamentals from SEC companyfacts, joined to the clean pool as 20-session event books.

Registered Dec 7 2026 (docs/29, batch 43). Protocol v3.3. The free-sources decision of Dec 6 (Toluwani: FINRA first, then
SEC XBRL fundamentals, then Alpaca news) puts the SEC's structured financial statements next. Every value is the one
FIRST reported, read on the day the filing reached the SEC (``filed``), so a later restatement never leaks back; a test
uses a filing only from the close of the first session after its filed date, as the batch 22 event book does. Data:
data.sec.gov/api/xbrl/companyfacts per pool CIK (free, no key), forms 10-K/10-Q/10-KT/10-QT/20-F/40-F, amendments
excluded. Five pre-registered event books on the clean pool, SPY-hedged, batch 22 costs (10 bps stock, 0.75 bps SPY,
5%/yr borrow on shorts):

  issue20_short       the filing's cover share count is >= 5% above the company's previous filing (previous filing
                      within 200 days): short 20 sessions. Confirmed dilution, the fundamentals twin of the 8-K 3.02
                      and Form D edges.
  buyback20_long      the cover share count is <= 2% below the previous filing: long 20 sessions.
  agrow20_short       total assets at the filing's balance-sheet date are up against the first-reported value about a
                      year earlier, and the growth is in the top 10% of all pool filings filed in the previous 365
                      days (cutoff from the past only; at least 100 filings in that window): short 20 sessions.
  burn_issue20_short  the filing's net income and operating cash flow (longest period in the filing) are both
                      negative and the share count is >= 2% above the previous filing: short 20 sessions.
  gprof20_long        gross profit (or revenue less cost) over the filing's longest period, annualised, divided by
                      total assets, in the top 10% of pool filings filed in the previous 365 days: long 20 sessions.

No blend this batch. Fewer than MIN_EVENTS events used reads "not in data" and the trial still counts. Ledger
297 -> 302. Commands:

  cd ~/abg-next && .venv/bin/python scripts/xbrl_fundamentals_batch43.py fetch        (companyfacts per pool CIK, ~15 min)
  cd ~/abg-next && .venv/bin/python scripts/xbrl_fundamentals_batch43.py fingerprint | run

Writes <data>/research/sec_xbrl/facts/<cik>.csv (fetch), research/books/batch43.json and batch43_<book>.csv (run).
Research, not advice.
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
import sec_events_batch22 as B22  # noqa: E402
import formd_content_batch39 as B39  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 1.0, "side": 1}
MIN_EVENTS = 200
FORMS = ["10-K", "10-Q", "10-KT", "10-QT", "20-F", "40-F"]
TAGS = {
    "shares": ("dei", ["EntityCommonStockSharesOutstanding"]),
    "assets": ("us-gaap", ["Assets"]),
    "net_income": ("us-gaap", ["NetIncomeLoss", "ProfitLoss"]),
    "ocf": ("us-gaap", ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"]),
    "gross_profit": ("us-gaap", ["GrossProfit"]),
    "revenue": ("us-gaap", ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet",
                            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet"]),
    "cost": ("us-gaap", ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"]),
}
SPEC = {
    "batch": "batch43", "protocol": "v3.3", "base": "batch22 event book; SEC XBRL companyfacts, first-reported values, event = filed date",
    "source": {"url": "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", "forms": FORMS, "tags": TAGS, "amendments": "excluded"},
    "signal": {"issue_min": 0.05, "burn_issue_min": 0.02, "buyback_max": -0.02, "prev_filing_max_days": 200,
               "asset_prev_window_days": [320, 410], "top_share": 0.10, "rank_window_days": 365, "rank_min_filings": 100,
               "annualise_days": 365.25, "duration_min_days": 80},
    "books": {"issue20_short": {"events": "issue", "rule": SHORT20}, "buyback20_long": {"events": "buyback", "rule": LONG20},
              "agrow20_short": {"events": "agrow", "rule": SHORT20}, "burn_issue20_short": {"events": "burn_issue", "rule": SHORT20},
              "gprof20_long": {"events": "gprof", "rule": LONG20}},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 297, "this_batch": 5, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 43 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def facts_rows(doc: dict, cik: int) -> list[dict]:
    """The selected concepts of one companyfacts document as flat rows (one per reported value)."""
    rows = []
    facts = doc.get("facts") or {}
    forms = set(FORMS)
    for field, (tax, names) in TAGS.items():
        for name in names:
            node = (facts.get(tax) or {}).get(name)
            if not node:
                continue
            units = node.get("units") or {}
            unit = "shares" if field == "shares" else "USD"
            for e in units.get(unit) or []:
                if e.get("form") not in forms or e.get("val") is None or not e.get("filed") or not e.get("end"):
                    continue
                rows.append({"cik": cik, "field": field, "tag": name, "start": e.get("start") or "", "end": e["end"], "val": float(e["val"]),
                             "accn": e.get("accn") or "", "form": e["form"], "filed": e["filed"]})
    return rows


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    base = data / "research" / "sec_xbrl" / "facts"
    base.mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    sym_of = B39.pool_ciks(data)
    rep = {"pool_ciks": len(sym_of), "fetched": 0, "cached": 0, "missing_cached": 0, "missing": 0, "failed": 0, "rows": 0, "seconds": 0}
    t0 = time.time()
    with httpx.Client(timeout=120.0, follow_redirects=True) as cl:
        for i, cik in enumerate(sorted(sym_of)):
            out, miss = base / f"{cik}.csv", base / f"{cik}.missing"
            if out.exists():
                rep["cached"] += 1
                continue
            if miss.exists():
                rep["missing_cached"] += 1
                continue
            time.sleep(0.12)
            try:
                r = cl.get(SPEC["source"]["url"].format(cik=cik), headers=sh)
            except Exception:
                rep["failed"] += 1
                continue
            if r.status_code == 404:
                miss.write_text("404")
                rep["missing"] += 1
                continue
            if r.status_code != 200:
                rep["failed"] += 1
                continue
            try:
                rows = facts_rows(r.json(), cik)
            except Exception:
                rep["failed"] += 1
                continue
            pd.DataFrame(rows, columns=["cik", "field", "tag", "start", "end", "val", "accn", "form", "filed"]).to_csv(out, index=False)
            rep["fetched"] += 1
            rep["rows"] += len(rows)
            if (i + 1) % 250 == 0:
                print(json.dumps({"done": i + 1, "of": len(sym_of), "seconds": round(time.time() - t0)}), flush=True)
    rep["seconds"] = round(time.time() - t0)
    return rep


def load_facts(data: Path) -> pd.DataFrame:
    files = sorted((data / "research" / "sec_xbrl" / "facts").glob("*.csv"))
    cols = ["cik", "field", "tag", "start", "end", "val", "accn", "form", "filed"]
    parts = [pd.read_csv(f, dtype={"start": str, "end": str, "accn": str, "form": str, "filed": str}) for f in files]
    parts = [p for p in parts if len(p)]
    df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=cols)
    df["end"] = pd.to_datetime(df["end"], errors="coerce")
    df["filed"] = pd.to_datetime(df["filed"], errors="coerce")
    df["start"] = pd.to_datetime(df["start"].replace("", np.nan), errors="coerce")
    df = df.dropna(subset=["end", "filed", "accn"])
    return df[df["accn"].str.len() > 0].copy()


def _longest_period(df: pd.DataFrame, min_days: int) -> pd.DataFrame:
    """Per (accn, field): the entry ending at the filing's latest period end for that field with the longest duration
    (ties broken by the tag order in TAGS). Columns accn, field, val, days."""
    d = df.dropna(subset=["start"]).copy()
    if d.empty:
        return pd.DataFrame(columns=["accn", "field", "val", "days"])
    d = d[d["end"] == d.groupby(["accn", "field"])["end"].transform("max")]
    d["days"] = (d["end"] - d["start"]).dt.days
    d = d[d["days"] >= min_days]
    d["pref"] = [TAGS[f][1].index(t) if t in TAGS[f][1] else 99 for f, t in zip(d["field"], d["tag"])]
    d = d.sort_values(["accn", "field", "days", "pref"], ascending=[True, True, False, True]).drop_duplicates(["accn", "field"])
    return d[["accn", "field", "val", "days"]]


def filings(df: pd.DataFrame) -> pd.DataFrame:
    """One row per (cik, accn): first-reported cover shares, assets, asset growth, income, cash flow, gross profitability."""
    sg = SPEC["signal"]
    F = df.groupby("accn").agg(cik=("cik", "first"), form=("form", "first"), filed=("filed", "min")).reset_index()
    sh = df[df["field"] == "shares"]
    sh = sh[sh["end"] == sh.groupby("accn")["end"].transform("max")]
    F = F.merge(sh.groupby("accn").agg(shares=("val", "sum"), shares_end=("end", "first")).reset_index(), on="accn", how="left")
    a = df[df["field"] == "assets"]
    a = a[a["end"] == a.groupby("accn")["end"].transform("max")].drop_duplicates("accn")
    F = F.merge(a[["accn", "val", "end"]].rename(columns={"val": "assets", "end": "assets_end"}), on="accn", how="left")
    # first-reported assets per (cik, period end); matched to each filing's end a year earlier, known by its filed date
    fa = (df[df["field"] == "assets"].sort_values("filed").drop_duplicates(["cik", "end"], keep="first")
          [["cik", "end", "val", "filed"]].rename(columns={"end": "prev_end", "val": "prev_assets", "filed": "prev_filed"}).sort_values("prev_end"))
    lo, hi = sg["asset_prev_window_days"]
    t = F.dropna(subset=["assets_end"]).assign(target=lambda x: x["assets_end"] - pd.Timedelta(days=lo)).sort_values("target")
    t = pd.merge_asof(t, fa, left_on="target", right_on="prev_end", by="cik", direction="backward", tolerance=pd.Timedelta(days=hi - lo))
    okg = (t["prev_assets"] > 0) & (t["assets"] > 0) & (t["prev_filed"] <= t["filed"])
    t["asset_growth"] = np.where(okg, t["assets"] / t["prev_assets"] - 1.0, np.nan)
    F = F.merge(t[["accn", "asset_growth"]], on="accn", how="left")
    lp = _longest_period(df[df["field"].isin(["net_income", "ocf", "gross_profit", "revenue", "cost"])], sg["duration_min_days"])
    for field in ("net_income", "ocf", "gross_profit", "revenue", "cost"):
        x = lp[lp["field"] == field][["accn", "val", "days"]].rename(columns={"val": field, "days": field + "_days"})
        F = F.merge(x, on="accn", how="left")
    gp, days = F["gross_profit"].copy(), F["gross_profit_days"].copy()
    alt = gp.isna() & F["revenue"].notna() & F["cost"].notna() & (F["revenue_days"] == F["cost_days"])
    gp[alt], days[alt] = F.loc[alt, "revenue"] - F.loc[alt, "cost"], F.loc[alt, "revenue_days"]
    F["gprof"] = np.where(gp.notna() & (F["assets"] > 0) & (days > 0), gp * (sg["annualise_days"] / days) / F["assets"], np.nan)
    F = F.sort_values(["cik", "filed", "accn"]).reset_index(drop=True)
    prev = F.groupby("cik")[["shares", "filed"]].shift(1)
    gap = (F["filed"] - prev["filed"]).dt.days
    ok = (gap <= sg["prev_filing_max_days"]) & (prev["shares"] > 0) & (F["shares"] > 0)
    F["share_chg"] = np.where(ok, F["shares"] / prev["shares"] - 1.0, np.nan)
    return F


def trailing_cut(F: pd.DataFrame, col: str, q: float) -> pd.Series:
    """For each filing, the q-quantile of `col` over pool filings filed in the previous rank_window_days (past only)."""
    sg = SPEC["signal"]
    d = F.dropna(subset=[col]).sort_values("filed")
    fd, vals = d["filed"].to_numpy(), d[col].to_numpy()
    cut = pd.Series(np.nan, index=F.index)
    for t in F["filed"].unique():
        lo = np.searchsorted(fd, np.datetime64(t) - np.timedelta64(sg["rank_window_days"], "D"), side="left")
        hi = np.searchsorted(fd, np.datetime64(t), side="left")
        if hi - lo >= sg["rank_min_filings"]:
            cut[F["filed"] == t] = np.quantile(vals[lo:hi], q)
    return cut


def all_events(F: pd.DataFrame, sym_of: dict[int, str]) -> tuple[dict[str, pd.DataFrame], dict]:
    sg = SPEC["signal"]
    F = F[F["cik"].isin(sym_of)].copy()
    F["symbol"] = F["cik"].map(sym_of)
    F["agrow_cut"] = trailing_cut(F, "asset_growth", 1 - sg["top_share"])
    F["gprof_cut"] = trailing_cut(F, "gprof", 1 - sg["top_share"])
    sel = {
        "issue": F["share_chg"] >= sg["issue_min"],
        "buyback": F["share_chg"] <= sg["buyback_max"],
        "agrow": F["asset_growth"].notna() & F["agrow_cut"].notna() & (F["asset_growth"] >= F["agrow_cut"]),
        "burn_issue": (F["net_income"] < 0) & (F["ocf"] < 0) & (F["share_chg"] >= sg["burn_issue_min"]),
        "gprof": F["gprof"].notna() & F["gprof_cut"].notna() & (F["gprof"] >= F["gprof_cut"]),
    }
    ev, rep = {}, {"filings": int(len(F)), "names": int(F["symbol"].nunique()), "with_shares_chg": int(F["share_chg"].notna().sum()),
                   "with_asset_growth": int(F["asset_growth"].notna().sum()), "with_gprof": int(F["gprof"].notna().sum()),
                   "with_income_and_ocf": int((F["net_income"].notna() & F["ocf"].notna()).sum()),
                   "first_filed": str(F["filed"].min().date()) if len(F) else None, "last_filed": str(F["filed"].max().date()) if len(F) else None}
    for k, m in sel.items():
        e = F.loc[m.fillna(False), ["symbol", "filed"]].rename(columns={"filed": "date"}).drop_duplicates(["symbol", "date"]).sort_values("date")
        ev[k] = e.reset_index(drop=True)
        rep[k] = {"events": int(len(e)), "names": int(e["symbol"].nunique())}
    return ev, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/xbrl_fundamentals_batch43.py fetch | fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 43 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch43", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch43.json"
    if res_file.exists():
        sys.exit("batch 43 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    files = sorted((data / "research" / "sec_xbrl" / "facts").glob("*.csv"))
    if not files:
        sys.exit("needs `fetch` first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv"] + files
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sym_of = B39.pool_ciks(data)
    df = load_facts(data)
    F = filings(df)
    F = F[F["filed"] < cut]
    ev, ev_rep = all_events(F, sym_of)
    ev_rep = {"fact_rows": int(len(df)), "cik_files": len(files), **ev_rep}
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = ev[b["events"]]
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        if len(r) < 252:
            res["results"][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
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
        sc["tier_v33"] = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                          else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        if thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch43_{k}.csv", header=True)
    F.to_csv(data / "research" / "sec_xbrl" / "filings_batch43.csv", index=False)
    row = RG.record(name="batch43", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 43: XBRL fundamentals at filing (share issuance, buyback, asset growth, cash burn + issuance, gross profitability)")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep, default=str))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "near_stretch", "stretch_2_0", "why", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
