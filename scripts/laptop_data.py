"""Free public data for research batches run on Toluwani's laptop (docs/29, "Laptop data route", Dec 4 2026).

The server's Alpaca route stays the reference; this route exists because the cloud and the server sandbox cannot reach
public market data and the laptop can. Sources, all free and public, no keys:
  Yahoo chart API   daily adjusted closes (dividends and splits folded in: adjclose), ETFs and indices
  FRED DTB3         3-month T-bill (curl: Python's TLS client is refused there)
Everything is cached under <DAISY_RESEARCH_DATA> (default: ../research-data next to the repo) so a batch reads the
same bars every time, and each cache file records when it was fetched.

  python scripts/laptop_data.py SPY TLT IEF      # fetch or refresh those symbols' caches
Research, not advice.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("DAISY_RESEARCH_DATA", ROOT.parent / "research-data")).resolve()
UA = {"User-Agent": "Mozilla/5.0 (research script)"}


def _get(url: str, params: dict | None = None, tries: int = 5) -> bytes:
    import httpx
    wait = 5
    for i in range(tries):
        try:
            r = httpx.get(url, params=params, headers=UA, timeout=60.0, follow_redirects=True)
            if r.status_code == 200:
                return r.content
            if r.status_code not in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {r.status_code} for {url.split('?')[0]}")
        except Exception as e:  # network error: retry
            if i == tries - 1:
                raise RuntimeError(f"{type(e).__name__} for {url.split('?')[0]}") from None
        time.sleep(wait)
        wait *= 2
    raise RuntimeError(f"gave up on {url.split('?')[0]}")


def yahoo(sym: str, start: str = "1990-01-01", refresh: bool = False) -> pd.DataFrame:
    """Daily close and adjusted close for one symbol (columns close, adj), cached as <DATA>/yahoo/<sym>.csv."""
    f = DATA / "yahoo" / f"{sym.replace('^', '_')}.csv"
    if f.exists() and not refresh:
        return pd.read_csv(f, index_col=0, parse_dates=True)
    p1 = int(pd.Timestamp(start).timestamp())
    p2 = int(time.time())
    raw = _get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
               {"period1": p1, "period2": p2, "interval": "1d", "events": "div|split", "includeAdjustedClose": "true"})
    j = json.loads(raw)["chart"]["result"][0]
    ts = pd.to_datetime(j["timestamp"], unit="s").normalize()
    q = j["indicators"]["quote"][0]
    adj = (j["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
    df = pd.DataFrame({"close": q["close"], "adj": adj}, index=ts).dropna()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    f.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(f)
    (f.with_suffix(".fetched")).write_text(pd.Timestamp.now("UTC").isoformat())
    time.sleep(0.5)
    return df


def closes(syms: list[str], refresh: bool = False) -> pd.DataFrame:
    """Adjusted closes for several symbols on the union of their sessions (missing = NaN)."""
    return pd.DataFrame({s: yahoo(s, refresh=refresh)["adj"] for s in syms}).sort_index()


def tbill(refresh: bool = False) -> pd.Series:
    """FRED DTB3 as a fraction a year, carried forward."""
    f = DATA / "dtb3.csv"
    if refresh or not f.exists() or f.stat().st_size < 1000:
        out = subprocess.run(["curl", "-sSL", "--max-time", "60", "-A", UA["User-Agent"],
                              "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3"], capture_output=True, check=True)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(out.stdout)
    df = pd.read_csv(io.StringIO(f.read_text()))
    df.columns = ["date", "v"]
    s = pd.to_numeric(df["v"], errors="coerce")
    return pd.Series(s.to_numpy() / 100, index=pd.to_datetime(df["date"])).ffill().dropna()


def fred(series: str, refresh: bool = False) -> pd.Series:
    """Any FRED daily series in its own units (e.g. DGS10 in percent), via curl, cached as <DATA>/fred/<id>.csv."""
    f = DATA / "fred" / f"{series}.csv"
    if refresh or not f.exists() or f.stat().st_size < 1000:
        out = subprocess.run(["curl", "-sSL", "--max-time", "60", "-A", UA["User-Agent"],
                              f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"], capture_output=True, check=True)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(out.stdout)
    df = pd.read_csv(io.StringIO(f.read_text()))
    df.columns = ["date", "v"]
    return pd.Series(pd.to_numeric(df["v"], errors="coerce").to_numpy(), index=pd.to_datetime(df["date"])).dropna()


FRENCH = {"ff5": "F-F_Research_Data_5_Factors_2x3_daily_CSV", "mom": "F-F_Momentum_Factor_daily_CSV"}


def french(name: str, refresh: bool = False) -> pd.DataFrame:
    """Ken French daily factor file (ff5: Mkt-RF SMB HML RMW CMA RF; mom: Mom) as fractions a day, cached as CSV."""
    import zipfile
    f = DATA / "french" / f"{name}.csv"
    if refresh or not f.exists():
        raw = _get(f"https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{FRENCH[name]}.zip")
        z = zipfile.ZipFile(io.BytesIO(raw))
        text = z.read(z.namelist()[0]).decode("latin-1").splitlines()
        head = next(i for i, ln in enumerate(text) if ln.strip() and ln.split(",")[0].strip() == "" and "," in ln
                    and any(c.isalpha() for c in ln))
        cols = [c.strip() for c in text[head].split(",")[1:]]
        rows = [ln.split(",") for ln in text[head + 1:] if ln[:8].strip().isdigit() and len(ln.split(",")[0].strip()) == 8]
        df = pd.DataFrame([[float(x) / 100 for x in r[1:1 + len(cols)]] for r in rows], columns=cols,
                          index=pd.to_datetime([r[0].strip() for r in rows], format="%Y%m%d"))
        f.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(f)
    return pd.read_csv(f, index_col=0, parse_dates=True)


if __name__ == "__main__":
    for s in sys.argv[1:]:
        d = yahoo(s, refresh=True)
        print(json.dumps({"symbol": s, "first": str(d.index[0].date()), "last": str(d.index[-1].date()), "rows": len(d)}))
    t = tbill(refresh=True)
    print(json.dumps({"dtb3_last": str(t.index[-1].date())}))
