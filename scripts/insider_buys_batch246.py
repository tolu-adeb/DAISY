"""Batch 246: insider open-market PURCHASES from the SEC's structured Form 4 data (server; Dec 24 2026 non-price round,
item 9 of Toluwani's list). Registered first; three trials, ledger 636 -> 639; steps fetch (SEC data sets) + run.

Batch 32 (Dec 6) counted Form 4 FILINGS with no direction and found nothing ("mostly option exercises"). The SEC's Insider
Transactions Data Sets (free quarterly zips, sec.gov, from 2006) carry each transaction's code, so open-market purchases
(code P) can be told apart from grants, exercises and sales. That is the gap this batch tests.
Data kept: per Form 4 non-derivative transaction with code P and acquired flag A: issuer CIK, filing date, the reporting
owner's CIK and officer/director flag, shares x price. No person's name is read, stored or printed.
Idea, "published" (Lakonishok and Lee 2001; Jeng, Metrick and Zeckhauser 2003; cluster buying in Cohen, Malloy and Pomorski
2012's spirit): insiders' open-market buys are followed by months of outperformance, mostly in smaller names.
  insider_buy60_long        an officer or director files open-market purchases worth $25,000 or more in one filing; a name's
                            events within 30 days of a kept one are dropped; long 60 sessions, 2% an event, cap 100%, SPY hedged.
  insider_cluster60_long    three or more DIFFERENT officers or directors with such purchases (any size) filed within 30 days;
                            event on the filing date that makes three; 90-day dedupe; same book rule.
  liq_insider_buy60_long    the first book, only names among the 1,000 most traded at the last month end before the filing.
Event date = FILING date (public then); the engine decides on the close of the next session. Graded by round212 (per-event
real spread, drop limit -35%). Under 200 events used = "not in data", trial counted.
Expectations, written first: insider_buy60_long Sharpe 0.2-0.8 flat but real spreads on small names take 0.3-0.6 of it;
cluster 0.2-0.9 with few events; liquid version near 0. Correlation with the hungry union: negative (-0.1 to -0.4), since
these are long small names. The most likely outcome is "below", with the cluster book the best chance of "close to goal".

  cd ~/abg-next && .venv/bin/python scripts/insider_buys_batch246.py fingerprint | fetch | run | selftest
Writes research/sec_insider345/purchases.csv, research/books/batch246.json and batch246_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import time
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import liquid_filings_batch242 as B242  # noqa: E402
import liquid_round222 as L  # noqa: E402
import round212 as R  # noqa: E402
import run_guard as RG  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NAME = "batch246"
NOTE = "docs/29 batch 246: insider open-market purchases, SEC Form 4 data sets (published; non-price round)"
EDGAR_UA = "DAISY research terminal (student fund; contact via github.com/tolu-adeb/DAISY)"
LONG60 = {"hold": 60, "per_event": 0.02, "cap": 1.0, "side": 1}
SPEC = {"batch": NAME,
        "source": {"urls": ["https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/{q}_form345.zip",
                            "https://www.sec.gov/files/datastandardsinnovation/data/insider-transactions-data-sets/{q}_form345.zip"],
                   "from_quarter": "2016q1", "store": "research/sec_insider345/purchases.csv", "min_share_of_quarters": 0.9},
        "keep": {"document_type": "4", "trans_code": "P", "acquired": "A", "roles": ["officer", "director"]},
        "buy": {"min_value": 25000.0, "dedupe_days": 30}, "cluster": {"owners": 3, "window_days": 30, "dedupe_days": 90},
        "liquid_top_dv": 1000,
        "books": {"insider_buy60_long": LONG60, "insider_cluster60_long": LONG60, "liq_insider_buy60_long": LONG60},
        "ledger": {"before": 636, "this_batch": 3}}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "round": R.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(rf"Batch {NAME[5:]} fingerprint: `([0-9a-f]{{16}})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def quarters() -> list[str]:
    end = pd.Timestamp(R.S26.SAMPLE_END)
    p = pd.period_range(SPEC["source"]["from_quarter"].upper(), end.to_period("Q"), freq="Q")
    # a quarter's file is posted after it ends: the sample-end quarter is included only when the sample ends on its last day
    return [f"{x.year}q{x.quarter}" for x in p if x.end_time.normalize() <= end]


def _member(z: zipfile.ZipFile, stem: str) -> str:
    for n in z.namelist():
        if Path(n).stem.upper() == stem:
            return n
    raise KeyError(stem)


def parse_zip(raw: bytes) -> pd.DataFrame:
    """One quarter's zip -> purchase rows (issuer_cik, filing_date, owner_cik, insider, value)."""
    k = SPEC["keep"]
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        def rd(stem: str, cols: list) -> pd.DataFrame:              # header case is not promised by the readme: match upper-cased
            df = pd.read_csv(z.open(_member(z, stem)), sep="\t", dtype=str, usecols=lambda c: c.strip().upper() in cols,
                             on_bad_lines="skip", low_memory=False)
            df.columns = [c.strip().upper() for c in df.columns]
            lost = [c for c in cols if c not in df.columns]
            if lost:
                raise KeyError(f"{stem} lacks columns {lost}")
            return df
        sub = rd("SUBMISSION", ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK"])
        own = rd("REPORTINGOWNER", ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNER_RELATIONSHIP"])
        tr = rd("NONDERIV_TRANS", ["ACCESSION_NUMBER", "TRANS_CODE", "TRANS_SHARES", "TRANS_PRICEPERSHARE", "TRANS_ACQUIRED_DISP_CD"])
    sub = sub[sub["DOCUMENT_TYPE"].str.strip() == k["document_type"]]
    tr = tr[(tr["TRANS_CODE"].str.strip() == k["trans_code"]) & (tr["TRANS_ACQUIRED_DISP_CD"].str.strip() == k["acquired"])]
    tr = tr.assign(value=pd.to_numeric(tr["TRANS_SHARES"], errors="coerce") * pd.to_numeric(tr["TRANS_PRICEPERSHARE"], errors="coerce"))
    val = tr.groupby("ACCESSION_NUMBER")["value"].sum(min_count=1).rename("value")
    rel = own["RPTOWNER_RELATIONSHIP"].fillna("").str.lower()
    own = own.assign(insider=rel.apply(lambda x: any(r in x for r in k["roles"])))
    # a filing can name several owners: keep the first owner CIK and whether any of them is an officer or director
    o = own.groupby("ACCESSION_NUMBER").agg(owner_cik=("RPTOWNERCIK", "first"), insider=("insider", "any"))
    out = sub.set_index("ACCESSION_NUMBER").join(val, how="inner").join(o, how="left")
    out["filing_date"] = pd.to_datetime(out["FILING_DATE"].str.strip(), format="%d-%b-%Y", errors="coerce")
    out["issuer_cik"] = pd.to_numeric(out["ISSUERCIK"], errors="coerce")
    out = out.dropna(subset=["filing_date", "issuer_cik"])
    out["insider"] = out["insider"].fillna(False).astype(bool)
    return out[["issuer_cik", "filing_date", "owner_cik", "insider", "value"]].astype({"issuer_cik": "int64"}).reset_index(drop=True)


def fetch(s, data: Path) -> dict:
    import httpx
    src = SPEC["source"]
    out = data / src["store"]
    qs = quarters()
    if out.exists():
        have = pd.read_csv(out, usecols=["quarter"])["quarter"].nunique()
        if have >= src["min_share_of_quarters"] * len(qs):
            return {"insider": "cached", "quarters": int(have)}
    ua = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    parts, missing, t0 = [], [], time.time()
    with httpx.Client(timeout=300.0, headers=ua, follow_redirects=True) as cl:
        for q in qs:
            df = None
            for u in src["urls"]:
                for wait in (0, 3, 10):
                    time.sleep(0.5 + wait)
                    try:
                        r = cl.get(u.format(q=q))
                    except httpx.HTTPError:
                        continue
                    if r.status_code == 200 and r.content[:2] == b"PK":
                        df = parse_zip(r.content).assign(quarter=q)
                    if r.status_code in (200, 403, 404):
                        break
                if df is not None:
                    break
            if df is None:
                missing.append(q)
            else:
                parts.append(df)
            print(json.dumps({"quarter": q, "purchase_filings": None if df is None else int(len(df)), "seconds": round(time.time() - t0)}), flush=True)
    if len(parts) < src["min_share_of_quarters"] * len(qs):
        sys.exit(f"only {len(parts)} of {len(qs)} quarters downloaded (missing {missing[:6]}...); run fetch again")
    allp = pd.concat(parts, ignore_index=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    allp.to_csv(out, index=False)
    return {"insider": "fetched", "quarters": len(parts), "missing": missing, "purchase_filings": int(len(allp)),
            "first": str(allp["filing_date"].min().date()), "last": str(allp["filing_date"].max().date())}


def events(P: pd.DataFrame, cik_of: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(buy events, cluster events) as (symbol, date) from the purchase rows; officer/director filings only."""
    sym_of = {int(c): s for s, c in cik_of.items()}
    P = P[P["insider"] & P["issuer_cik"].isin(sym_of.keys())].copy()
    P["symbol"] = P["issuer_cik"].map(sym_of)
    P["date"] = pd.to_datetime(P["filing_date"])
    P = P[P["date"] <= pd.Timestamp(R.S26.SAMPLE_END)].sort_values(["symbol", "date"])
    b, c = SPEC["buy"], SPEC["cluster"]
    buy = P[P["value"] >= b["min_value"]][["symbol", "date"]].drop_duplicates()
    buy = _dedupe(buy, b["dedupe_days"])
    rows = []
    for sym, g in P.dropna(subset=["owner_cik"]).groupby("symbol"):
        d, o = g["date"].to_numpy(), g["owner_cik"].to_numpy()
        j0 = 0
        for j in range(len(g)):
            while (d[j] - d[j0]) / pd.Timedelta(days=1) > c["window_days"]:
                j0 += 1
            if len(set(o[j0:j + 1])) >= c["owners"]:
                rows.append((sym, pd.Timestamp(d[j])))
    cl = pd.DataFrame(rows, columns=["symbol", "date"]).drop_duplicates()
    return buy.sort_values("date").reset_index(drop=True), _dedupe(cl, c["dedupe_days"]).sort_values("date").reset_index(drop=True)


def _dedupe(e: pd.DataFrame, days: int) -> pd.DataFrame:
    """Keep a name's event only if its previous KEPT event is more than ``days`` days before it."""
    e = e.sort_values(["symbol", "date"])
    keep, last = [], {}
    for sym, d in zip(e["symbol"], e["date"]):
        p = last.get(sym)
        ok = p is None or (d - p).days > days
        keep.append(ok)
        if ok:
            last[sym] = d
    return e[pd.Series(keep, index=e.index)] if len(e) else e


def build(ctx: dict, P: pd.DataFrame):
    buy, cl = events(P, ctx["cik_of"])
    uni = L.universe(ctx["C"], ctx["V"], L.month_ends(ctx["idx"]), top=SPEC["liquid_top_dv"])
    liq = B242.liquid_only(buy, uni)
    sets = {"insider_buy60_long": buy, "insider_cluster60_long": cl, "liq_insider_buy60_long": liq}
    state = {k: {"events": int(len(v)), "names": int(v["symbol"].nunique()) if len(v) else 0} for k, v in sets.items()}
    state["purchase_filings_read"] = int(len(P))
    return sets, {k: LONG60 for k in sets}, state


def selftest() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("SUBMISSION.tsv", "ACCESSION_NUMBER\tFILING_DATE\tDOCUMENT_TYPE\tISSUERCIK\tX\n"
                   "a1\t05-JAN-2024\t4\t100\t.\na2\t06-JAN-2024\t4\t100\t.\na3\t07-JAN-2024\t4/A\t100\t.\na4\t08-JAN-2024\t4\t200\t.\n")
        z.writestr("REPORTINGOWNER.tsv", "ACCESSION_NUMBER\tRPTOWNERCIK\tRPTOWNER_RELATIONSHIP\n"
                   "a1\t9\tDirector\na2\t8\tTenPercentOwner\na2\t7\tOfficer\na4\t6\tOther\n")
        z.writestr("NONDERIV_TRANS.tsv", "ACCESSION_NUMBER\tTRANS_CODE\tTRANS_SHARES\tTRANS_PRICEPERSHARE\tTRANS_ACQUIRED_DISP_CD\n"
                   "a1\tP\t1000\t30\tA\na1\tP\t500\t30\tA\na1\tS\t10\t30\tD\na2\tP\t100\t10\tA\na3\tP\t100\t10\tA\na4\tP\t100\t10\tA\n")
    p = parse_zip(buf.getvalue()).sort_values("filing_date").reset_index(drop=True)
    # a1: two buys summed (45,000), the sale ignored; a2: any owner an officer -> insider; a3: amended form dropped; a4: "Other" is not an insider
    assert list(p["value"]) == [45000.0, 1000.0, 1000.0] and list(p["insider"]) == [True, True, False] and list(p["issuer_cik"]) == [100, 100, 200], p
    d = pd.to_datetime
    P = pd.DataFrame({"issuer_cik": [100] * 5 + [300], "filing_date": d(["2024-01-05", "2024-01-10", "2024-01-20", "2024-02-01", "2024-06-01", "2024-01-05"]),
                      "owner_cik": ["9", "9", "8", "7", "6", "5"], "insider": [True] * 6, "value": [45000.0, 30000.0, 100.0, 100.0, 50000.0, 1e6]})
    buy, cl = events(P, {"AAA": 100})
    # buys: Jan 5 kept, Jan 10 within 30 days dropped, Jun 1 kept; CIK 300 is not in the pool
    assert [x.strftime("%m-%d") for x in buy["date"]] == ["01-05", "06-01"] and set(buy["symbol"]) == {"AAA"}, buy
    # cluster: owners 9, 8, 7 within 30 days complete on Feb 1 (Jan 5 -> Feb 1 is 27 days)
    assert [x.strftime("%m-%d") for x in cl["date"]] == ["02-01"], cl
    assert quarters()[0] == "2016q1" and quarters()[-1] == "2026q3"
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run", "selftest"):
        sys.exit(f"usage: python scripts/{Path(__file__).name} fingerprint | fetch | run | selftest")
    if argv[0] == "selftest":
        R.selftest()
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": NAME, "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if argv[0] == "fetch":
        print(json.dumps({"fetch": fetch(s, data)}, default=str))
        return
    folder = R.guard(NAME, fingerprint(), registered(), SPEC["ledger"]["before"], data)
    store = data / SPEC["source"]["store"]
    if not store.exists():
        sys.exit("insider purchase store missing: run the fetch step first")
    ctx = R.load(s, data)
    P = pd.read_csv(store, parse_dates=["filing_date"], dtype={"owner_cik": str})
    sets, rules, state = build(ctx, P)
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = R.grade_all(NAME, sets, rules, ctx, n_tr)
    res["folder"] = folder
    prov = RG.provenance(Path(__file__), [store], base=data)
    R.finish(NAME, Path(__file__), fingerprint(), SPEC["ledger"]["this_batch"], SPEC, res, state, prov, NOTE)


if __name__ == "__main__":
    main()
