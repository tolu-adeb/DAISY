"""Batch 39: inside the Form D filing: security type, size of the raise, issuer revenue (protocol v3.3, server runner, auto queue).

formd20_short (batch 30) shorts a pool company for 20 sessions after it files a Form D, the notice of an exempt (private)
sale of securities; batch 36 showed the edge in every size third. The form itself is structured XML with what was sold
and how much. This batch opens it to ask what drives the edge, as registered variants, the same sizing and costs as
batch 30 (2% an event, short gross capped 50%, SPY hedge, borrow 5%, 10 bps a side, 20 sessions), rules fixed here
before any return is read:
  formd_equity20_short      offerings that include equity (isEquityType true);
  formd_debt20_short        debt-only offerings (isDebtType true, no equity): a falsification test, no share supply;
  formd_bigraise20_short    equity offerings whose amount sold so far is at or above the median, measured against the
                            company's liquidity (total amount sold / median 20-session dollar volume on the first session
                            after the filing; median over eligible equity events with a stated amount);
  formd_smallraise20_short  equity offerings below that median;
  formd_norev20_short       equity offerings by issuers reporting "No Revenues" (pre-revenue companies, the most dilutive).
formd20_short is rebuilt from its stored series for the same-day comparison, and formd_doc_all (every event with a
parsed document, no selection) is reported as a coverage check; neither is a trial. Every result is labelled "variant":
a variant replaces formd20_short in the paper track or a blend only after its own exam. No blend. Scoring v3.3 (Sharpe
1.2 + profit-factor goal, alpha t at the ledger bar, DSR, cost stress, regimes, per-year PF line, 2.0 stretch flag);
fewer than MIN_EVENTS events used reads "not in data" and the trial still counts. Data: form.idx rows for form D
2015-2025 with the accession number, then each filing's primary_doc.xml for pool companies (fetch step, cached under
research/sec_formd; a document that cannot be fetched is counted and its event dropped), bars before 2025-07-01.
Trials 5 (281 -> 286).

  cd ~/abg-next && .venv/bin/python scripts/formd_content_batch39.py fetch | fingerprint | run   (or the batch runner)
Writes <data>/research/sec_formd/, research/books/batch39.json and batch39_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from statistics import NormalDist

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_holders_batch38 as B38  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch39", "protocol": "v3.3", "base": "batch30 (0ec72944fb412aa1) formd20_short; batch36 (6c6c35009e2d2907); batch38 parser",
    "index_years": [2015, 2025], "index_forms": ["D"], "doc": "primary_doc.xml",
    "fields": ["isEquityType", "isDebtType", "totalAmountSold", "totalOfferingAmount", "industryGroupType", "revenueRange",
               "isBusinessCombinationTransaction"],
    "raise_measure": "totalAmountSold / median 20-session dollar volume on the first session after the filing; median cut over eligible equity events with a stated amount",
    "books": {"formd_equity20_short": {"select": "equity", "rule": SHORT20}, "formd_debt20_short": {"select": "debt_only", "rule": SHORT20},
              "formd_bigraise20_short": {"select": "big_raise", "rule": SHORT20}, "formd_smallraise20_short": {"select": "small_raise", "rule": SHORT20},
              "formd_norev20_short": {"select": "no_revenue", "rule": SHORT20}},
    "reference": {"formd20_short": "batch30_formd20_short.csv"}, "coverage_check": "formd_doc_all", "variant_of": "formd20_short",
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 281, "this_batch": 5, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 39 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def pool_ciks(data: Path) -> dict[int, str]:
    sic = json.loads((data / "research" / "wide_clean" / "sic.json").read_text())
    kept = set(json.loads((data / "research" / "wide_clean" / "_pool.json").read_text())["ever_eligible"])
    sym_of = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    return sym_of


def index_rows(data: Path) -> pd.DataFrame:
    files = sorted((data / "research" / "sec_formd" / "index").glob("form_*.csv"))
    cols = ["form", "company", "cik", "date", "accession"]
    df = pd.concat([pd.read_csv(f, dtype={"form": str, "accession": str}) for f in files], ignore_index=True) if files else pd.DataFrame(columns=cols)
    return df[df["form"].isin(SPEC["index_forms"])].copy()


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    base = data / "research" / "sec_formd"
    (base / "index").mkdir(parents=True, exist_ok=True)
    (base / "docs").mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    rep = {"index": {}, "docs": {"fetched": 0, "cached": 0, "missing_cached": 0, "failed": 0, "total": 0}}
    with httpx.Client(timeout=120.0, follow_redirects=True) as cl:
        for y in range(SPEC["index_years"][0], SPEC["index_years"][1] + 1):
            for q in range(1, 5):
                f = base / "index" / f"form_{y}Q{q}.csv"
                if f.exists():
                    rep["index"][f"{y}Q{q}"] = "cached"
                    continue
                time.sleep(0.2)
                r = cl.get(f"https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{q}/form.idx", headers=sh)
                if r.status_code != 200:
                    rep["index"][f"{y}Q{q}"] = f"HTTP {r.status_code}"
                    continue
                df = B38.parse_index(r.text, set(SPEC["index_forms"]))
                df.to_csv(f, index=False)
                rep["index"][f"{y}Q{q}"] = int(len(df))
        sym_of = pool_ciks(data)
        df = index_rows(data)
        df = df[df["cik"].isin(sym_of)].drop_duplicates("accession")
        rep["docs"]["total"] = int(len(df))
        for cik, acc in zip(df["cik"], df["accession"]):
            out = base / "docs" / f"{acc}.xml"
            miss = base / "docs" / f"{acc}.missing"
            if out.exists():
                rep["docs"]["cached"] += 1
                continue
            if miss.exists():
                rep["docs"]["missing_cached"] += 1
                continue
            time.sleep(0.12)
            try:
                r = cl.get(f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{SPEC['doc']}", headers=sh)
            except Exception as e:  # noqa: BLE001
                rep["docs"]["failed"] += 1
                rep["docs"].setdefault("last_error", str(e)[:120])
                continue
            if r.status_code == 200 and b"<" in r.content[:50]:
                out.write_bytes(r.content)
                rep["docs"]["fetched"] += 1
            else:
                miss.write_text(str(r.status_code))
                rep["docs"]["failed"] += 1
    return rep


def parse_doc(path: Path) -> dict:
    """The fields in SPEC['fields'] from a Form D primary_doc.xml, namespace ignored; absent fields read None."""
    out = {k: None for k in SPEC["fields"]}
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        out["parse_error"] = True
        return out
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag in out and out[tag] is None:
            txt = (el.text or "").strip()
            if tag == "industryGroupType" or tag == "revenueRange":
                out[tag] = txt or None
            elif tag.startswith("is"):
                out[tag] = txt.lower() == "true"
            else:
                try:
                    out[tag] = float(txt)
                except ValueError:
                    out[tag] = None                           # "Indefinite" offering amounts read None
    return out


def events_with_docs(data: Path, sym_of: dict, C: pd.DataFrame, V: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Form D events on pool companies with their parsed document and liquidity at decision time (batch 22's filters)."""
    df = index_rows(data)
    df = df[df["cik"].isin(sym_of)].drop_duplicates("accession").copy()
    df["symbol"] = df["cik"].map(sym_of)
    df["date"] = pd.to_datetime(df["date"])
    f = B22.SPEC["filters"]
    idx = C.index
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    rows, n_doc, n_missing, n_bad = [], 0, 0, 0
    for sym, d, acc in zip(df["symbol"], df["date"], df["accession"]):
        p = data / "research" / "sec_formd" / "docs" / f"{acc}.xml"
        if not p.exists():
            n_missing += 1
            continue
        doc = parse_doc(p)
        if doc.get("parse_error"):
            n_bad += 1
            continue
        n_doc += 1
        if sym not in C.columns:
            continue
        k = idx.searchsorted(d, side="right")
        if k >= len(idx) - 1:
            continue
        px, liq = C[sym].iloc[k], dv[sym].iloc[k]
        if not (px >= f["min_price"]) or not (liq >= f["min_dollar_volume"]):
            continue
        rows.append({"symbol": sym, "date": d, "form": "D", "dv": float(liq), **doc})
    e = pd.DataFrame(rows)
    e["equity"] = e["isEquityType"].fillna(False).astype(bool) if len(e) else []
    e["debt_only"] = (e["isDebtType"].fillna(False).astype(bool) & ~e["equity"]) if len(e) else []
    e["ratio"] = e["totalAmountSold"] / e["dv"] if len(e) else []
    eq_stated = e[e["equity"] & e["ratio"].notna() & (e["totalAmountSold"] > 0)] if len(e) else e
    cut = float(eq_stated["ratio"].median()) if len(eq_stated) else None
    e["big_raise"] = (e["equity"] & e["ratio"].notna() & (e["totalAmountSold"] > 0) & (e["ratio"] >= cut)) if cut is not None else False
    e["small_raise"] = (e["equity"] & e["ratio"].notna() & (e["totalAmountSold"] > 0) & (e["ratio"] < cut)) if cut is not None else False
    e["no_revenue"] = e["equity"] & (e["revenueRange"].fillna("").str.strip().str.lower() == "no revenues") if len(e) else []
    rep = {"index_events_on_pool": int(len(df)), "docs_parsed": n_doc, "docs_missing": n_missing, "docs_unparsable": n_bad,
           "eligible_events": int(len(e)), "ratio_median_cut": cut,
           "counts": {k: int(e[k].sum()) for k in ("equity", "debt_only", "big_raise", "small_raise", "no_revenue")} if len(e) else {},
           "revenue_ranges": {str(k): int(v) for k, v in e["revenueRange"].fillna("none").value_counts().head(12).items()} if len(e) else {},
           "industry_top": {str(k): int(v) for k, v in e["industryGroupType"].fillna("none").value_counts().head(10).items()} if len(e) else {},
           "amount_sold_stated_share": float((e["totalAmountSold"] > 0).mean()) if len(e) else None}
    return e, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/formd_content_batch39.py fetch | fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 39 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch39", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch39.json"
    if res_file.exists():
        sys.exit("batch 39 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    ix = sorted((data / "research" / "sec_formd" / "index").glob("form_*.csv"))
    docs = sorted((data / "research" / "sec_formd" / "docs").glob("*.xml"))
    ref = folder / SPEC["reference"]["formd20_short"]
    if not ix or not docs or not ref.exists():
        sys.exit("needs `fetch` (index and documents) and batch 30's stored formd20_short series first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv", ref] + ix + docs
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sym_of = pool_ciks(data)
    ev, ev_rep = events_with_docs(data, sym_of, C, V)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    sel = {k: ev[ev[b["select"]]] for k, b in SPEC["books"].items()}
    sel[SPEC["coverage_check"]] = ev
    for k, e in sel.items():
        rule = SPEC["books"].get(k, {"rule": SHORT20})["rule"]
        e = e[["symbol", "date", "form"]].sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, rule, B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, rule, {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
    reference = {"formd20_short": pd.read_csv(ref, index_col=0, parse_dates=True)["ret"].reindex(idx)}
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}, "reference": {}}
    for k, r in {**books, **reference}.items():
        is_ref = k in reference or k == SPEC["coverage_check"]
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        if len(r) < 252:
            (res["reference"] if is_ref else res["results"])[k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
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
        sc["variant_of"] = None if k in reference else SPEC["variant_of"]
        tier = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        sc["tier_v33"] = tier if is_ref else (tier + " (variant)" if tier != "not in data" else tier)
        if thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        if k not in reference:
            sc["corr_with_formd20"] = float(rec.corr(reference["formd20_short"].reindex(rec.index)))
        (res["reference"] if is_ref else res["results"])[k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch39_{k}.csv", header=True)
    row = RG.record(name="batch39", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 39: inside the Form D filing (security type, raise size, revenue)")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep, default=str))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "variant_of", "corr_with_formd20", "near_stretch",
            "stretch_2_0", "why", "cost_text")
    for k, v in res["reference"].items():
        print("REFERENCE " + json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
