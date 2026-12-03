"""The news archive for the news-sentiment book (research/news-data/plan.md, steps N1 and N2; docs/29).

    cd ~/abg-next && .venv/bin/python scripts/news_archive.py forward              # daily: the last 3 days, every source
    cd ~/abg-next && .venv/bin/python scripts/news_archive.py backfill 2015-01-01  # once: Alpaca history and old 8-Ks
    cd ~/abg-next && .venv/bin/python scripts/news_archive.py status

Version 1 keeps professional news and SEC filings only (Toluwani, Dec 3 2026): no chatter, no paid data.

  alpaca    Alpaca's news API (Benzinga), on the paper keys already in .env; history from 2015
  polygon   the latest stories across all tickers (free plan: recent only), if ABG_POLYGON_API_KEY is set
  finnhub   company news per name (free plan: recent only), if ABG_FINNHUB_API_KEY is set
  edgar     every 8-K of each S&P core company with its items and the second the SEC accepted it. Item 2.02 is
            an earnings release. The text of the release (Exhibit 99.1) is not fetched yet.

One row per story per source in <data>/research/news/news.sqlite. A row is written once and never changed:
``published`` is the vendor's first-publish time and ``first_seen`` is when this job first saw it, so a later
back-test can use only what was knowable. ``mode`` says how the row arrived: a "forward" row was seen within days
of publishing; a "backfill" row was fetched long after, so its ``first_seen`` says nothing and only ``published``
counts. If a vendor later changes a headline, the change is logged in ``changes`` and the first text stays.
Keys travel in headers or parameters only and are never printed. Research, not advice; nothing is traded.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ALPACA = "https://data.alpaca.markets/v1beta1/news"
POLYGON = "/v2/reference/news"
FINNHUB = "https://finnhub.io/api/v1/company-news"
SEC = "https://data.sec.gov/submissions/"
PACE = {"alpaca": 0.35, "polygon": 13.0, "finnhub": 1.2, "edgar": 0.15}     # seconds between calls, under each free limit
SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  source TEXT NOT NULL, source_id TEXT NOT NULL, published TEXT, updated TEXT, first_seen TEXT NOT NULL,
  mode TEXT NOT NULL, kind TEXT NOT NULL, symbols TEXT, headline TEXT, summary TEXT, url TEXT, publisher TEXT,
  extra TEXT, PRIMARY KEY (source, source_id));
CREATE INDEX IF NOT EXISTS items_published ON items (published);
CREATE TABLE IF NOT EXISTS changes (source TEXT, source_id TEXT, seen TEXT, headline TEXT);
CREATE TABLE IF NOT EXISTS progress (source TEXT, key TEXT, cursor TEXT, PRIMARY KEY (source, key));
"""


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc(x) -> str | None:
    """Any vendor time (ISO text or Unix seconds) as UTC ISO text to the second; None if it cannot be read."""
    if x in (None, ""):
        return None
    try:
        if isinstance(x, (int, float)):
            d = datetime.fromtimestamp(float(x), timezone.utc)
        else:
            d = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
            d = d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
        return d.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError, OSError):
        return None


def open_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    return db


def store(db: sqlite3.Connection, rows: list[dict], mode: str, seen: str | None = None) -> int:
    """Write rows that are new; never overwrite. A changed headline on a known row is logged. Returns rows added."""
    seen = seen or now_utc()
    added = 0
    for r in rows:
        if not r.get("source_id"):
            continue
        key = (r["source"], str(r["source_id"]))
        old = db.execute("SELECT headline FROM items WHERE source=? AND source_id=?", key).fetchone()
        if old is None:
            db.execute("INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (*key, r.get("published"), r.get("updated"), seen, mode, r.get("kind", "news"),
                        ",".join(sorted(set(r.get("symbols") or []))), r.get("headline"), r.get("summary"), r.get("url"),
                        r.get("publisher"), json.dumps(r.get("extra") or {}, sort_keys=True)))
            added += 1
        elif r.get("headline") and old[0] != r["headline"]:
            last = db.execute("SELECT headline FROM changes WHERE source=? AND source_id=? ORDER BY rowid DESC LIMIT 1", key).fetchone()
            if last is None or last[0] != r["headline"]:
                db.execute("INSERT INTO changes VALUES (?,?,?,?)", (*key, seen, r["headline"]))
    db.commit()
    return added


# ---------------------------------------------------------------------------------------------- parsers (pure)
def alpaca_rows(j: dict) -> list[dict]:
    out = []
    for a in (j or {}).get("news") or []:
        if not isinstance(a, dict) or a.get("id") is None or not a.get("headline"):
            continue
        out.append({"source": "alpaca", "source_id": a["id"], "published": utc(a.get("created_at")), "updated": utc(a.get("updated_at")),
                    "symbols": [str(s).upper() for s in a.get("symbols") or []], "headline": a["headline"],
                    "summary": a.get("summary") or "", "url": a.get("url"), "publisher": a.get("source"),
                    "extra": {"author": a.get("author")}})
    return out


def polygon_rows(j: dict) -> list[dict]:
    out = []
    for a in (j or {}).get("results") or []:
        if not isinstance(a, dict) or not a.get("id") or not a.get("title"):
            continue
        out.append({"source": "polygon", "source_id": a["id"], "published": utc(a.get("published_utc")),
                    "symbols": [str(s).upper() for s in a.get("tickers") or []], "headline": a["title"],
                    "summary": a.get("description") or "", "url": a.get("article_url"),
                    "publisher": (a.get("publisher") or {}).get("name")})
    return out


def finnhub_rows(j, symbol: str) -> list[dict]:
    out = []
    for a in j if isinstance(j, list) else []:
        if not isinstance(a, dict) or not a.get("id") or not a.get("headline"):
            continue
        out.append({"source": "finnhub", "source_id": a["id"], "published": utc(a.get("datetime")), "symbols": [symbol.upper()],
                    "headline": a["headline"], "summary": a.get("summary") or "", "url": a.get("url"), "publisher": a.get("source")})
    return out


def edgar_rows(block: dict, symbol: str, cik: int) -> list[dict]:
    """8-K filings from one block of the SEC's submissions JSON (``filings.recent`` or an older page): columns of
    equal length. ``published`` is the acceptance time as the SEC gives it."""
    forms = (block or {}).get("form") or []
    col = lambda k: (block.get(k) or [None] * len(forms))                      # noqa: E731
    out = []
    for i, f in enumerate(forms):
        if f not in ("8-K", "8-K/A"):
            continue
        acc, items = col("accessionNumber")[i], (col("items")[i] or "")
        if not acc:
            continue
        doc = col("primaryDocument")[i]
        url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}" if doc else None
        out.append({"source": "edgar", "source_id": acc, "kind": "filing", "published": utc(col("acceptanceDateTime")[i]),
                    "symbols": [symbol.upper()], "headline": f"{f} items {items}" if items else f, "url": url, "publisher": "SEC",
                    "extra": {"form": f, "items": [x for x in str(items).split(",") if x], "filed": col("filingDate")[i],
                              "report": col("reportDate")[i], "earnings": "2.02" in str(items)}})
    return out


# ---------------------------------------------------------------------------------------------- fetchers
def _get(cl, src: str, url: str, **kw):
    """One paced GET. Waits and retries twice on HTTP 429; returns parsed JSON, or raises with the status only."""
    for attempt in range(3):
        time.sleep(PACE[src])
        r = cl.get(url, **kw)
        if r.status_code == 429 and attempt < 2:
            time.sleep(30 * (attempt + 1))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"{src} HTTP {r.status_code}")
        return r.json()


def alpaca_pull(cl, db, headers: dict, start: str, end: str | None, mode: str, symbols: str | None = None, max_pages: int = 100000) -> dict:
    """Every story between start and end, oldest first, 50 a page. Returns calls made and rows added."""
    p = {"start": start, "sort": "asc", "limit": 50, "include_content": "false"}
    if end:
        p["end"] = end
    if symbols:
        p["symbols"] = symbols
    calls = added = 0
    token = None
    while calls < max_pages:
        j = _get(cl, "alpaca", ALPACA, params={**p, **({"page_token": token} if token else {})}, headers=headers)
        calls += 1
        added += store(db, alpaca_rows(j), mode)
        token = (j or {}).get("next_page_token")
        if not token:
            break
    return {"calls": calls, "added": added}


def edgar_pull(cl, db, headers: dict, symbol: str, cik: int, mode: str, older: bool) -> int:
    j = _get(cl, "edgar", f"{SEC}CIK{cik:010d}.json", headers=headers)
    filings = (j or {}).get("filings") or {}
    added = store(db, edgar_rows(filings.get("recent") or {}, symbol, cik), mode)
    for f in (filings.get("files") or []) if older else []:
        if f.get("name"):
            added += store(db, edgar_rows(_get(cl, "edgar", SEC + f["name"], headers=headers), symbol, cik), mode)
    return added


def status(db) -> dict:
    rows = db.execute("SELECT source, mode, COUNT(*), MIN(published), MAX(published) FROM items GROUP BY source, mode").fetchall()
    return {"items": [{"source": s, "mode": m, "rows": n, "first": a, "last": b} for s, m, n, a, b in rows],
            "earnings_8k": db.execute("SELECT COUNT(*) FROM items WHERE source='edgar' AND extra LIKE '%\"earnings\": true%'").fetchone()[0],
            "headline_changes": db.execute("SELECT COUNT(*) FROM changes").fetchone()[0]}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("forward", "backfill", "status"):
        sys.exit("usage: python scripts/news_archive.py forward [days] | backfill <YYYY-MM-DD> | status")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import httpx
    from abg.config import Settings
    from abg.stocks.feeds import EDGAR_UA
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    db = open_db(data / "research" / "news" / "news.sqlite")
    if argv[0] == "status":
        print(json.dumps(status(db), indent=1))
        return
    syms = list(Universe.load(BarStore.from_settings(s)).stocks)
    mode = argv[0]
    out: dict = {"mode": mode, "names": len(syms)}
    errors: dict = {}
    t0 = time.time()
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
        if mode == "forward":
            days = int(argv[1]) if len(argv) > 1 else 3
            start = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
            if s.alpaca_key_id and s.alpaca_secret_key:
                try:
                    out["alpaca"] = alpaca_pull(cl, db, ah, start, None, mode, max_pages=2000)
                except Exception as e:
                    errors["alpaca"] = str(e) if isinstance(e, RuntimeError) else type(e).__name__
            else:
                out["alpaca"] = "no keys"
            if s.polygon_api_key:
                try:
                    j = _get(cl, "polygon", s.polygon_base_url + POLYGON, params={"published_utc.gte": start, "order": "desc",
                             "sort": "published_utc", "limit": 1000, "apiKey": s.polygon_api_key})
                    out["polygon"] = {"calls": 1, "added": store(db, polygon_rows(j), mode)}
                except Exception as e:
                    errors["polygon"] = str(e) if isinstance(e, RuntimeError) else type(e).__name__
            if s.finnhub_api_key:
                n = bad = 0
                to = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                for x in syms:
                    try:
                        n += store(db, finnhub_rows(_get(cl, "finnhub", FINNHUB, params={"symbol": x, "from": start, "to": to,
                                                                                         "token": s.finnhub_api_key}), x), mode)
                    except Exception:
                        bad += 1
                out["finnhub"] = {"calls": len(syms), "added": n, "failed": bad}
        else:
            since = argv[1] if len(argv) > 1 else "2015-01-01"
            if not (s.alpaca_key_id and s.alpaca_secret_key):
                sys.exit("no Alpaca keys in .env: the backfill needs them")
            n = calls = 0
            for i, x in enumerate(syms):                    # one name at a time, so a stop can resume where it was
                done = db.execute("SELECT cursor FROM progress WHERE source='alpaca' AND key=?", (x,)).fetchone()
                if done and done[0] == since:
                    continue
                try:
                    r = alpaca_pull(cl, db, ah, since, None, mode, symbols=x)
                    n, calls = n + r["added"], calls + r["calls"]
                    db.execute("INSERT OR REPLACE INTO progress VALUES ('alpaca', ?, ?)", (x, since))
                    db.commit()
                except Exception as e:
                    errors[f"alpaca:{x}"] = str(e) if isinstance(e, RuntimeError) else type(e).__name__
                    if len(errors) > 25:
                        break
                if (i + 1) % 25 == 0:
                    print(json.dumps({"alpaca_names": i + 1, "of": len(syms), "added": n, "calls": calls, "errors": len(errors),
                                      "seconds": round(time.time() - t0)}), flush=True)
            out["alpaca"] = {"calls": calls, "added": n}
        try:                                                # SEC 8-Ks, both modes (older pages only in the backfill)
            r = cl.get("https://www.sec.gov/files/company_tickers.json", headers=sh)
            if r.status_code != 200:
                raise RuntimeError(f"edgar HTTP {r.status_code}")
            cik = {str(v["ticker"]).upper(): int(v["cik_str"]) for v in r.json().values()}
            n = miss = bad = 0
            for x in syms:
                c = cik.get(x) or cik.get(x.replace(".", "-")) or cik.get(x.replace("-", "."))
                if c is None:
                    miss += 1
                    continue
                try:
                    n += edgar_pull(cl, db, sh, x, c, mode, older=mode == "backfill")
                except Exception:
                    bad += 1
            out["edgar"] = {"added": n, "no_sec_id": miss, "failed": bad}
        except Exception as e:
            errors["edgar"] = str(e) if isinstance(e, RuntimeError) else type(e).__name__
    out.update({"errors": errors or None, "seconds": round(time.time() - t0), "status": status(db)})
    print(json.dumps(out))


if __name__ == "__main__":
    main()
