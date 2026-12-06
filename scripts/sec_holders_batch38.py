"""Batch 38: the holder books as designed (filer paired by accession number) and S-4 acquirers (protocol v3.3, server runner, auto queue).

Batch 37 read the filer of a 13G or 13D from the accession path of each form.idx row; that path carries the row's own CIK,
so its two holder books tested a weaker rule than registered. A filing has one row per entity involved, all sharing one
accession number (the last part of the File Name): for a 13G or 13D on a pool company, the subject row carries the
company's CIK and the other row(s) the filer's. This batch pairs them and reruns the two ideas as designed, and adds the
last unused form on the index. Rules fixed here before any return is read; 2% an event, short gross capped 50%, long
100%, SPY hedge, borrow 5% (shorts), 10 bps a side, 20 sessions from the close of the first session after the filing:
  g_new_acc20_long   a filer's first Schedule 13G on a pool company (no 13G or 13G/A by that filer on it before, from
                     2016 so that "first" has a year of history behind it), one event per company per 10 calendar days.
                     Long.
  g2d_acc20_long     a Schedule 13D (not an amendment) by a filer who filed a 13G or 13G/A on the same company in the
                     previous 365 days: a passive holder turning active. Long.
  s4_20_short        Form S-4 (not S-4/A, S-4MEF or S-4 POS) filed by a pool company: it registers shares to pay for an
                     acquisition or exchange offer; stock-financed acquirers are the classic underperformers. One event
                     per company per 90 days. Short.
A filing with no paired filer row (one-row accessions) is dropped and counted. No blend. Scoring v3.3 (Sharpe 1.2 +
profit-factor goal, alpha t at the ledger bar, DSR, cost stress, regimes, per-year PF line, 2.0 stretch flag); fewer
than MIN_EVENTS events used reads "not in data" and the trial still counts. Data: form.idx rows for these forms
2015-2025 with the accession number (fetch step, cached under research/sec_index_holders2), bars before 2025-07-01.
Trials 3 (278 -> 281).

  cd ~/abg-next && .venv/bin/python scripts/sec_holders_batch38.py fetch | fingerprint | run   (or the batch runner)
Writes <data>/research/sec_index_holders2/, research/books/batch38.json and batch38_<book>.csv. Research, not advice.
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

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 1.0, "side": 1}
MIN_EVENTS = 200
G_FORMS = ["SC 13G", "SCHEDULE 13G"]
GA_FORMS = ["SC 13G/A", "SCHEDULE 13G/A"]
D_FORMS = ["SC 13D", "SCHEDULE 13D"]
SPEC = {
    "batch": "batch38", "protocol": "v3.3", "base": "batch37 (f3bb48510ba84731) corrected; batch22 index parser", "index_years": [2015, 2025],
    "index_forms": {"g": G_FORMS, "ga": GA_FORMS, "d": D_FORMS, "s4": ["S-4"]},
    "filer": "the CIK of the other row(s) sharing the accession number; rows whose accession has no other row are dropped",
    "events": {"g_new": {"first_from": "2016-01-01", "dedupe_days": 10}, "g2d": {"lookback_days": 365}, "s4": {"dedupe_days": 90}},
    "books": {"g_new_acc20_long": {"events": ["g_new"], "rule": LONG20}, "g2d_acc20_long": {"events": ["g2d"], "rule": LONG20},
              "s4_20_short": {"events": ["s4"], "rule": SHORT20}},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 278, "this_batch": 3, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 38 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def parse_index(text: str, forms: set[str]) -> pd.DataFrame:
    """Batch 22's form.idx parser plus the accession number (last part of the File Name), which ties a filing's rows together."""
    rows = []
    for ln in text.splitlines():
        if not ln[:12].strip() or ln.startswith(("Form Type", "-----", "Description", "Last Data", "Comments", "Anonymous", "Cloud")):
            continue
        m = B22.LINE.match(ln)
        if m and m.group(1).strip() in forms:
            d = m.group(4).replace("-", "")
            acc = m.group(5).rsplit("/", 1)[-1].removesuffix(".txt")
            rows.append({"form": m.group(1).strip(), "company": m.group(2).strip(), "cik": int(m.group(3)),
                         "date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "accession": acc})
    return pd.DataFrame(rows, columns=["form", "company", "cik", "date", "accession"])


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "sec_index_holders2"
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
                df = parse_index(r.text, forms)
                df.to_csv(f, index=False)
                rep[f"{y}Q{q}"] = {k: int(v) for k, v in df["form"].value_counts().items()}
    return rep


def _dedupe(e: pd.DataFrame, days: int) -> pd.DataFrame:
    """Keep one event per company per `days` calendar days (the first)."""
    keep, last = [], {}
    for i, (sym, d) in enumerate(zip(e["symbol"], e["date"])):
        if sym in last and (d - last[sym]).days < days:
            continue
        last[sym] = d
        keep.append(i)
    return e.iloc[keep]


def all_events(data: Path, sic: dict, kept: set) -> tuple[dict[str, pd.DataFrame], dict]:
    sym_of = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    files = sorted((data / "research" / "sec_index_holders2").glob("form_*.csv"))
    cols = ["form", "company", "cik", "date", "accession"]
    raw = pd.concat([pd.read_csv(f, dtype={"form": str, "accession": str}) for f in files], ignore_index=True) if files else pd.DataFrame(columns=cols)
    raw["date"] = pd.to_datetime(raw["date"])
    F = SPEC["index_forms"]
    rep = {"index_rows": int(len(raw))}
    # holder filings: pair each pool company's (subject) row with the other rows of the same accession (the filer)
    h = raw[raw["form"].isin(F["g"] + F["ga"] + F["d"])].copy()
    h["symbol"] = h["cik"].map(sym_of)
    n_rows = h.groupby("accession")["cik"].transform("nunique")
    subj = h[h["symbol"].notna() & (n_rows >= 2)].copy()
    filer_of = {}
    for acc, g in h[h["accession"].isin(set(subj["accession"]))].groupby("accession"):
        filer_of[acc] = sorted(set(g["cik"]))
    rows = []
    for sym, cik, acc, form, d in zip(subj["symbol"], subj["cik"], subj["accession"], subj["form"], subj["date"]):
        for other in filer_of.get(acc, []):
            if other != cik:
                rows.append({"symbol": sym, "filer_cik": int(other), "form": form, "date": d, "accession": acc})
    df = pd.DataFrame(rows, columns=["symbol", "filer_cik", "form", "date", "accession"]).sort_values(["date", "symbol"])
    rep["holder_rows_on_pool"] = int(h["symbol"].notna().sum())
    rep["holder_rows_unpaired_dropped"] = int((h["symbol"].notna() & (n_rows < 2)).sum())
    rep["holder_pairs"] = int(len(df))
    out = {}
    g_all = df[df["form"].isin(F["g"] + F["ga"])]
    first = g_all.groupby(["symbol", "filer_cik"]).head(1)
    g_new = first[first["form"].isin(F["g"]) & (first["date"] >= pd.Timestamp(SPEC["events"]["g_new"]["first_from"]))]
    g_new = g_new.drop_duplicates(["symbol", "date"]).sort_values("date")
    out["g_new"] = _dedupe(g_new, SPEC["events"]["g_new"]["dedupe_days"])[["symbol", "date", "form"]]
    lb = pd.Timedelta(days=SPEC["events"]["g2d"]["lookback_days"])
    g_by = {k: v["date"].to_numpy() for k, v in g_all.groupby(["symbol", "filer_cik"])}
    d_rows = df[df["form"].isin(F["d"])]
    hit = []
    for sym, filer, d in zip(d_rows["symbol"], d_rows["filer_cik"], d_rows["date"]):
        prior = g_by.get((sym, filer))
        hit.append(prior is not None and bool(((prior < d.to_datetime64()) & (prior >= (d - lb).to_datetime64())).any()))
    out["g2d"] = d_rows[hit].drop_duplicates(["symbol", "date"]).sort_values("date")[["symbol", "date", "form"]]
    rep["g2d_filers"] = int(d_rows[hit]["filer_cik"].nunique()) if len(d_rows) else 0
    # S-4 by a pool company (the registrant's own row)
    s4 = raw[raw["form"].isin(F["s4"])].copy()
    s4["symbol"] = s4["cik"].map(sym_of)
    s4 = s4[s4["symbol"].notna()].drop_duplicates(["symbol", "date"]).sort_values("date")
    out["s4"] = _dedupe(s4, SPEC["events"]["s4"]["dedupe_days"])[["symbol", "date", "form"]]
    for ev, e in out.items():
        rep[ev] = {"events": int(len(e)), "names": int(e["symbol"].nunique()),
                   "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}}
    return out, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/sec_holders_batch38.py fetch | fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 38 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch38", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch38.json"
    if res_file.exists():
        sys.exit("batch 37 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    ih = sorted((data / "research" / "sec_index_holders2").glob("form_*.csv"))
    if not ih:
        sys.exit("needs `fetch` first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv"] + ih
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
        v.dropna().rename("ret").to_csv(folder / f"batch38_{k}.csv", header=True)
    row = RG.record(name="batch38", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 37: 13G holders, 13G-to-13D switches, Form 15, Form 25, tender offers")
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
