"""Batch 9 (docs/29, "Batch 9: Treasury auction cycle, FOMC drift, managed-vol SPY"), run on the laptop data route
(scripts/laptop_data.py: Yahoo adjusted closes, FRED DTB3, Treasury auction dates from fiscaldata.treasury.gov, FOMC
dates from federalreserve.gov). Registered before it runs. Searches only bars up to 2025-06-30; the holdout is not read.

Books (all new; none is a part of blend_v6, so a full pass here can earn its own holdout look):
  auction_cycle_ief   Treasury supply cycle (Lou, Yan & Zhang 2013): short IEF over the five sessions up to and
                      including each 10-year note auction day (entered at the close five sessions before), long IEF
                      over the five sessions after it. Original and reopened 10-year auctions, TIPS excluded.
  auction_cycle_tlt   the same rule on TLT around each 30-year bond auction.
  fomc_drift_spy      SPY held over each scheduled FOMC announcement day (in at the close before, out at its close);
                      unscheduled meetings and calls excluded (Lucca & Moench 2015, close-to-close version).
  vol_managed_spy     SPY at weight min(1.5, 15% / trailing 63-session realized volatility), set at each month end,
                      traded the next close; 1.5% a year on gross above 1x (Moreira & Muir 2017, capped).
  blend_v9            vol_managed_spy + every book here that clears the candidate bars, batch 3's blend rule.

Costs: SPY 0.75 bps a side, IEF and TLT 2 bps, borrow 0.5% a year on shorts. Bars: Yahoo adjusted closes, which fold in
dividends. Same tiers as batches 3 to 8: candidate (Sharpe 0.4, halves positive, t 2), keeper (Sharpe 1.1 and t at
the ledger bar), pass (Sharpe 1.2, each half 0.8, worst drop -15%, t at the ledger bar). A book can pass too.

  python scripts/laptop_batch9.py fingerprint
  python scripts/laptop_batch9.py run
Writes <DAISY_RESEARCH_DATA>/books/batch9.json and batch9_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import SPEC as B3, blend, drift_book, period_end, stats, yearly  # noqa: E402
from flow_batch5 import held_book  # noqa: E402
import laptop_data as LD  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch9", "data": "laptop route: Yahoo adjclose, FRED DTB3, fiscaldata auctions, federalreserve.gov FOMC",
    "holdout_from": "2025-07-01", "symbols": ["SPY", "IEF", "TLT"],
    "bps": {"SPY": 0.75, "IEF": 2.0, "TLT": 2.0}, "borrow_pa": 0.005, "spread_pa": 0.015,
    "books": {
        "auction_cycle_ief": {"asset": "IEF", "term": 10, "pre": 5, "post": 5},
        "auction_cycle_tlt": {"asset": "TLT", "term": 30, "pre": 5, "post": 5},
        "fomc_drift_spy": {"asset": "SPY"},
        "vol_managed_spy": {"asset": "SPY", "target": 0.15, "window": 63, "cap": 1.5},
    },
    "blend_core": ["vol_managed_spy"], "blend": B3["blend"],
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "keeper": {"sharpe": 1.1},
    "pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 114, "this_batch": 5, "alpha": 0.05},
}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 9 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    lg = (sp or SPEC)["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


# ---------------------------------------------------------------- event dates

def auctions(refresh: bool = False) -> pd.DataFrame:
    """Every Treasury note and bond auction since 1998 (fiscaldata), cached. Columns auction_date, years, tips."""
    f = LD.DATA / "events" / "auctions.csv"
    if f.exists() and not refresh:
        return pd.read_csv(f, parse_dates=["auction_date"])
    rows, page = [], 1
    while True:
        raw = LD._get("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query",
                      {"filter": "auction_date:gte:1998-01-01,security_type:in:(Note,Bond)", "page[size]": 10000,
                       "page[number]": page, "sort": "auction_date"})
        j = json.loads(raw)
        rows += j.get("data", [])
        if page >= int(j.get("meta", {}).get("total-pages", 1)):
            break
        page += 1
    df = pd.DataFrame(rows)

    def years(t: str) -> float:
        y = re.search(r"(\d+)-Year", str(t))
        m = re.search(r"(\d+)-Month", str(t))
        return (int(y.group(1)) if y else 0) + (int(m.group(1)) / 12 if m else 0)

    term = df["original_security_term"] if "original_security_term" in df else df["security_term"]
    out = pd.DataFrame({"auction_date": pd.to_datetime(df["auction_date"]), "years": term.map(years),
                        "tips": df.get("inflation_index_security", pd.Series("No", index=df.index)).astype(str).eq("Yes")
                        | df.get("tips", pd.Series("No", index=df.index)).astype(str).eq("Yes")})
    f.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(f, index=False)
    return out


def _text(html: bytes) -> str:
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html.decode("utf-8", "replace"), flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t.replace("&nbsp;", " "))


def _last_day(year: int, month_txt: str, d1: str, d2: str | None) -> pd.Timestamp | None:
    """The announcement day = the meeting's last day. month_txt may be 'Apr/May' or 'April'."""
    parts = month_txt.split("/")
    mon = parts[-1] if d2 and len(parts) > 1 else parts[0]
    idx = [m for m in MONTHS if m.lower().startswith(mon.lower()[:3])]
    if not idx:
        return None
    day = int(d2 or d1)
    try:
        return pd.Timestamp(year=year, month=MONTHS.index(idx[0]) + 1, day=day)
    except ValueError:
        return None


def fomc(refresh: bool = False) -> pd.DataFrame:
    """Scheduled FOMC announcement days (last day of each scheduled meeting), 1994 on, cached with a per-year count."""
    f = LD.DATA / "events" / "fomc.csv"
    if f.exists() and not refresh:
        return pd.read_csv(f, parse_dates=["date"])
    found = {}
    mon = r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    # recent years: one section per year on the calendars page
    t = _text(LD._get("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"))
    secs = re.split(r"(\d{4}) FOMC Meetings", t)
    for k in range(1, len(secs) - 1, 2):
        y, body = int(secs[k]), secs[k + 1]
        # drop minutes-release dates and the next-year note; a 25-char look-back also dropped the meeting after them
        body = re.sub(r"\(Released[^)]*\)", " ", body, flags=re.I)
        body = re.sub(r"Note: .*?\d{4}\.", " ", body)
        for m in re.finditer(mon + r"(?:/" + mon + r")?\s+(\d{1,2})(?:-(\d{1,2}))?(\*?)(?!\d|,?\s*\d{4})\s*(\([^)]*\))?", body):
            note = (m.group(6) or "").lower()
            if "unscheduled" in note or "notation" in note or "call" in note:
                continue
            mt = m.group(1) + ("/" + m.group(2) if m.group(2) else "")
            d = _last_day(y, mt, m.group(3), m.group(4))
            if d is not None:
                found.setdefault(y, set()).add(d)
    # earlier years: the historical page for each year
    for y in range(1994, 2026):
        if y in found and len(found[y]) >= 7:
            continue
        try:
            t = _text(LD._get(f"https://www.federalreserve.gov/monetarypolicy/fomchistorical{y}.htm"))
        except RuntimeError:
            continue
        got = set()
        for m in re.finditer(mon + r"\s+(\d{1,2})(?:\s*-\s*(?:" + mon + r"\s+)?(\d{1,2}))?,?\s+(?:\d{4}\s+)?(FOMC )?Meeting", t):
            pre = t[max(0, m.start() - 40):m.start()].lower()
            if "conference call" in pre or "unscheduled" in pre:
                continue
            mt = m.group(1) if not m.group(3) else m.group(1) + "/" + m.group(3)
            d = _last_day(y, mt, m.group(2), m.group(4))
            if d is not None and d.year == y:
                got.add(d)
        if got:
            found[y] = got
    # a meeting listed on two consecutive days (2003-09-15 and 16 on the historical page) is one meeting: keep the last day
    found = {y: {d for d in s if d + pd.Timedelta(days=1) not in s} for y, s in found.items()}
    out = pd.DataFrame({"date": sorted(d for s in found.values() for d in s)})
    f.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(f, index=False)
    return out


def snap(dates: pd.Series, idx: pd.DatetimeIndex) -> np.ndarray:
    """Positions in idx of each date that is a session (non-sessions dropped)."""
    pos = idx.get_indexer(pd.DatetimeIndex(dates))
    return np.unique(pos[pos >= 0])


# ---------------------------------------------------------------- books

def auction_weights(idx: pd.DatetimeIndex, events: np.ndarray, pre: int, post: int) -> np.ndarray:
    """-1 on sessions E-pre+1..E (short held into the auction close), +1 on E+1..E+post. Later events win on overlap."""
    w = np.zeros(len(idx))
    for e in events:
        w[max(0, e - pre + 1):e + 1] = -1.0
        w[e + 1:min(len(idx), e + 1 + post)] = 1.0
    return w


def build(close: pd.DataFrame, rf: pd.Series, auc: pd.DataFrame, fom: pd.DataFrame, sp: dict) -> tuple[pd.DataFrame, dict]:
    ret = close.pct_change(fill_method=None)
    idx = close.index
    info, out = {}, {}
    for name in ("auction_cycle_ief", "auction_cycle_tlt"):
        b = sp["books"][name]
        a = auc[(~auc["tips"]) & (auc["years"].round() == b["term"]) & (auc["years"] >= b["term"] - 0.5)]
        ev = snap(a["auction_date"], idx)
        info[name] = {"events": int(len(ev)), "first": str(idx[ev[0]].date()) if len(ev) else None}
        W = pd.DataFrame({b["asset"]: auction_weights(idx, ev, b["pre"], b["post"])}, index=idx)
        out[name] = held_book(ret[[b["asset"]]], W, rf, sp["bps"], sp["borrow_pa"])
    ev = snap(fom["date"], idx)
    per_year = pd.Series(idx[ev].year).value_counts().sort_index()
    info["fomc_drift_spy"] = {"events": int(len(ev)), "per_year": {int(k): int(v) for k, v in per_year.items()}}
    W = pd.DataFrame({"SPY": np.isin(np.arange(len(idx)), ev).astype(float)}, index=idx)
    out["fomc_drift_spy"] = held_book(ret[["SPY"]], W, rf, sp["bps"], sp["borrow_pa"])
    b = sp["books"]["vol_managed_spy"]
    vol = ret["SPY"].rolling(b["window"], min_periods=b["window"]).std() * math.sqrt(252)
    w = (b["target"] / vol).clip(upper=b["cap"])
    tgt = pd.DataFrame({"SPY": np.where(period_end(idx, "month"), w, np.nan)}, index=idx)
    out["vol_managed_spy"] = drift_book(ret[["SPY"]], tgt, rf, sp["bps"], {"default": sp["borrow_pa"]}, sp["spread_pa"], 1)["ret"]
    books = pd.DataFrame(out)
    return books.where(books.notna().cumsum() > 0), info


def study(close: pd.DataFrame, tb: pd.Series, auc: pd.DataFrame, fom: pd.DataFrame, sp: dict | None = None) -> dict:
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    close = close[close.index < cut].dropna(how="all")          # nothing from the holdout is read
    rf = tb.reindex(close.index).ffill().fillna(0.0) / 252
    books, info = build(close, rf, auc[auc["auction_date"] < cut], fom[fom["date"] < cut], sp)
    spy = close["SPY"].pct_change(fill_method=None)
    bar = ledger_bar(sp)
    p, c = sp["pass"], sp["candidate"]
    res = {"batch": sp["batch"], "fingerprint": fingerprint(), "ledger_t_bar": bar, "events": info,
           "trials_after": sp["ledger"]["before"] + sp["ledger"]["this_batch"], "books": {}, "blends": {}}

    def grade(st: dict) -> dict:
        if "note" in st:
            return {"checks": {}, "verdict": "not in data", "keeper": False}
        ch = {"sharpe": st["sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
              "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar}
        return {"checks": ch, "verdict": "passes" if all(ch.values()) else "fails",
                "keeper": bool(st["sharpe"] >= sp["keeper"]["sharpe"] and st["t"] >= bar)}

    cand = []
    for k in books.columns:
        st = stats(books[k], rf)
        ok = "note" not in st and st["sharpe"] >= c["sharpe"] and min(st["halves_sharpe"]) > 0 and st["t"] >= c["t"]
        r = books[k].dropna()
        res["books"][k] = {**st, **grade(st), "candidate": bool(ok),
                           "corr_spy_daily": round(float(r.corr(spy.reindex(r.index))), 3) if len(r) > 120 else None,
                           "years_ret": yearly(books[k])}
        if ok:
            cand.append(k)
    res["candidates"] = cand
    allb = books.join(spy.rename("SPY"))
    res["corr_monthly"] = (((1 + allb).groupby(allb.index.to_period("M")).prod(min_count=1) - 1).corr().round(2)).to_dict()
    cols = list(dict.fromkeys(sp["blend_core"] + cand))
    bl = blend(books[cols], rf, sp["blend"])["ret"]
    bl = bl[bl.index >= bl.dropna().index[0]] if bl.notna().any() else bl
    st = stats(bl, rf)
    res["blends"]["blend_v9"] = {**st, **grade(st), "books": cols, "years_ret": yearly(bl),
                                 "gap_to_goal": None if "note" in st else round(st["sharpe"] - p["sharpe"], 3),
                                 "spy_same_window": stats(spy.reindex(bl.dropna().index), rf)}
    series = {**{f"book_{k}": books[k] for k in books.columns}, "blend_v9": bl}
    try:
        from sharpe_windows import window_table
        res["sharpe_table"] = {k: window_table(v, rf, sp["holdout_from"]) for k, v in {"SPY": spy, **series}.items()}
    except Exception as e:
        res["sharpe_table_error"] = repr(e)
    res["_series"] = series
    return res


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "events"):
        sys.exit("usage: python scripts/laptop_batch9.py fingerprint | events | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if argv[0] == "events":                     # fetch and check the event dates only (no returns read)
        a, f = auctions(refresh=True), fomc(refresh=True)
        a = a[~a["tips"]]
        print(json.dumps({"auctions_10y": int((a["years"].round() == 10).sum()), "auctions_30y": int((a["years"].round() == 30).sum()),
                          "auction_first": str(a["auction_date"].min().date()),
                          "fomc_per_year": {int(k): int(v) for k, v in f["date"].dt.year.value_counts().sort_index().items()}}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 9 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = LD.DATA / "books"
    folder.mkdir(parents=True, exist_ok=True)
    res_file = folder / "batch9.json"
    if res_file.exists():
        sys.exit("batch 9 already ran; a rerun would be a new trial. Register a new batch instead")
    close = LD.closes(SPEC["symbols"])
    res = study(close, LD.tbill(), auctions(), fomc())
    series = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch9_{k}.csv", header=True)
    print("EVENTS " + json.dumps(res["events"]))
    print("YEARS " + json.dumps({k: v["years_ret"] for k, v in {**res["books"], **res["blends"]}.items()}))
    keys = ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "corr_spy_daily", "candidate", "verdict", "keeper")
    print(json.dumps({"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"], "candidates": res["candidates"],
                      "books": {k: {x: v.get(x) for x in keys} for k, v in res["books"].items()},
                      "blend": {x: res["blends"]["blend_v9"].get(x) for x in keys + ("books", "checks", "gap_to_goal")},
                      "spy_same_window": res["blends"]["blend_v9"]["spy_same_window"].get("sharpe")}, default=str))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
