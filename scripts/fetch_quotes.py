#!/usr/bin/env python3
"""Build 1-minute NBBO quote bars (bid/ask/spread) for DAISY's minute store.

Sources (keys come from DAISY's .env / environment, same names the terminal already uses):
  alpaca   ABG_ALPACA_KEY_ID + ABG_ALPACA_SECRET_KEY. Free plan works for history (SIP, older than 15 min).
           Data from 2016. 200 calls/min on the free plan -> --rate 190.
  massive  ABG_POLYGON_API_KEY (Massive = Polygon; base from ABG_POLYGON_BASE_URL). Quotes need the
           Stocks Advanced plan. Data from 2003-09-10. No rate cap on paid plans.

Quote ticks are big: a liquid name has 100k-5M updates a day, 10k (Alpaca) / 50k (Massive) per call.
Every day of SPY since 2016 is days of API time, so sample: --days-per-month 3 and --hours edges give a spread history
that is plenty for cost models at ~1/7 the cost. Re-running resumes (finished days are skipped).

Examples
    python scripts/fetch_quotes.py --source alpaca --tickers AAPL,SPY --start 2024-01-01 --end 2024-01-31
    python scripts/fetch_quotes.py --source massive --universe sp500-current --start 2010-01-01 --days-per-month 3 --workers 8
    python scripts/fetch_quotes.py --finalize-only            # rebuild quotes/*.parquet from staging

Output: <out>/quotes/<TICKER>.parquet + <out>/quotes_qa.csv. Read with abg.minute.quotes.read_quotes or
join to trade bars with join_bars_quotes. See docs/31-minute-store.md.
"""
from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402
import requests  # noqa: E402

from abg.minute.calendar import trading_days  # noqa: E402
from abg.minute.quotes import (QuoteStats, day_stage_path, finalize_quotes, quote_minutes,  # noqa: E402
                               stage_day)
from abg.minute.universe import add_universe_args, build_universe  # noqa: E402

log = logging.getLogger("fetch_quotes")
NY = ZoneInfo("America/New_York")
SOURCE_START = {"alpaca": date(2016, 1, 4), "massive": date(2003, 9, 10)}


class RateLimiter:
    def __init__(self, per_minute: float):
        self.gap = 60.0 / per_minute if per_minute > 0 else 0.0
        self.lock = threading.Lock()
        self.next = 0.0

    def wait(self) -> None:
        if not self.gap:
            return
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next)
            self.next = t + self.gap
        if t > now:
            time.sleep(t - now)


# --hours: which parts of each day to download. "edges" (first and last 30 regular-hours minutes) is
# where the tradebook fills, for roughly a tenth of the API calls of a full day.
HOURS = {"all": [((4, 0), (20, 0))], "rth": [((9, 30), (16, 0))],
         "edges": [((9, 30), (10, 0)), ((15, 30), (16, 0))]}
HOURS_MODE = "all"


def _windows(day: date) -> list[tuple[datetime, datetime]]:
    return [(datetime.combine(day, dtime(*a), NY), datetime.combine(day, dtime(*b), NY)) for a, b in HOURS[HOURS_MODE]]


def in_windows(bars: pd.DataFrame, mode: str) -> pd.DataFrame:
    """Keep quote bars inside the fetched windows (the in-day carry-forward would otherwise invent
    minutes across the gap between two windows)."""
    if mode == "all" or bars.empty:
        return bars
    et = pd.to_datetime(bars["ts"], utc=True).dt.tz_convert(NY)
    m = et.dt.hour * 60 + et.dt.minute
    keep = pd.Series(False, index=bars.index)
    for (ah, am), (bh, bm) in HOURS[mode]:
        keep |= (m >= ah * 60 + am) & (m < bh * 60 + bm)
    return bars[keep.to_numpy()].reset_index(drop=True)


def _get(session: requests.Session, limiter: RateLimiter, url: str, **kw) -> dict:
    for attempt in range(6):
        limiter.wait()
        r = session.get(url, timeout=60, **kw)
        if r.status_code == 429 or r.status_code >= 500:
            wait = min(60, 2 ** attempt * 2)
            log.debug("%s from %s; retry in %ss", r.status_code, url.split("?")[0], wait)
            time.sleep(wait)
            continue
        if r.status_code in (401, 403):
            raise SystemExit(f"{r.status_code} from {url.split('?')[0]}: check the API key / plan ({r.text[:200]})")
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"gave up on {url.split('?')[0]} after retries")


ALPACA_COLS = ("t", "bp", "ap", "bs", "as")
MASSIVE_COLS = ("sip_timestamp", "bid_price", "ask_price", "bid_size", "ask_size")


def _page(rows, cols) -> pd.DataFrame:
    """One API page -> a small frame with only the quote columns (a liquid name's day is millions of
    ticks; holding them as Python dicts would take GBs per worker)."""
    df = pd.DataFrame(rows or [])
    return df[[c for c in cols if c in df]]


def fetch_alpaca(session, limiter, ticker: str, day: date, s) -> pd.DataFrame:
    url = f"https://data.alpaca.markets/v2/stocks/{ticker.replace('-', '.')}/quotes"
    headers = {"APCA-API-KEY-ID": s.alpaca_key_id, "APCA-API-SECRET-KEY": s.alpaca_secret_key}
    pages: list[pd.DataFrame] = []
    for a, b in _windows(day):
        _alpaca_window(session, limiter, url, headers, a, b, pages)
    return pd.concat(pages, ignore_index=True)


def _alpaca_window(session, limiter, url, headers, a, b, pages) -> None:
    params = {"start": a.isoformat(), "end": b.isoformat(), "limit": 10000, "feed": "sip", "sort": "asc"}
    while True:
        js = _get(session, limiter, url, params=params, headers=headers)
        pages.append(_page(js.get("quotes"), ALPACA_COLS))
        tok = js.get("next_page_token")
        if not tok:
            break
        params["page_token"] = tok


def fetch_massive(session, limiter, ticker: str, day: date, s) -> pd.DataFrame:
    base = (s.polygon_base_url or "https://api.polygon.io").rstrip("/")
    # key in a header, never in the URL: request errors print the URL into the run log
    headers = {"Authorization": f"Bearer {s.polygon_api_key}"}
    pages: list[pd.DataFrame] = []
    for a, b in _windows(day):
        url = f"{base}/v3/quotes/{ticker.replace('-', '.')}"
        params = {"timestamp.gte": int(a.timestamp() * 1e9), "timestamp.lt": int(b.timestamp() * 1e9),
                  "limit": 50000, "order": "asc", "sort": "timestamp"}
        while True:
            js = _get(session, limiter, url, params=params, headers=headers)
            pages.append(_page(js.get("results"), MASSIVE_COLS))
            nxt = js.get("next_url")
            if not nxt:
                break
            url, params = nxt, None
    return pd.concat(pages, ignore_index=True)


FETCHERS = {"alpaca": fetch_alpaca, "massive": fetch_massive}


def pick_days(start: date, end: date, per_month: int) -> list[date]:
    days = trading_days(start, end)
    if per_month <= 0:
        return days
    out: list[date] = []
    by_month: dict[tuple[int, int], list[date]] = {}
    for d in days:
        by_month.setdefault((d.year, d.month), []).append(d)
    for ds in by_month.values():
        k = min(per_month, len(ds))
        idx = sorted({round(i * (len(ds) - 1) / max(k - 1, 1)) for i in range(k)}) if k > 1 else [len(ds) // 2]
        out += [ds[i] for i in idx]
    return sorted(out)


PLAN: dict = {}


def main(argv=None, fetchers=None, settings=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=sorted(FETCHERS), default="alpaca")
    ap.add_argument("--out", type=Path, default=Path("data/minute"))
    add_universe_args(ap)
    ap.add_argument("--start", help="YYYY-MM-DD (default: the source's first day)")
    ap.add_argument("--end", help="YYYY-MM-DD (default: yesterday)")
    ap.add_argument("--days-per-month", type=int, default=0, help="sample N evenly spaced days per month (0 = all)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--rate", type=float, default=None, help="max calls per minute (default 190 alpaca, unlimited massive)")
    ap.add_argument("--hours", choices=sorted(HOURS), default="all",
                    help="all (04:00-20:00), rth (09:30-16:00) or edges (09:30-10:00 + 15:30-16:00, ~1/10 the calls)")
    ap.add_argument("--max-spread-pct", type=float, default=0.10, help="drop quotes wider than this fraction of mid")
    ap.add_argument("--finalize-only", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    root = args.out = Path(args.out).expanduser()
    fetchers = fetchers or FETCHERS
    global HOURS_MODE
    HOURS_MODE = args.hours
    mode_file = root / "_quote_hours.txt"
    if not args.finalize_only:
        if mode_file.exists() and mode_file.read_text().strip() != args.hours:
            raise SystemExit(f"{root} was built with --hours {mode_file.read_text().strip()}; use that or another --out")
        root.mkdir(parents=True, exist_ok=True)
        mode_file.write_text(args.hours)

    touched: set[str] = set()
    if not args.finalize_only:
        universe, _ = build_universe(args)
        if universe is None:
            raise SystemExit("--universe all is not supported for quotes; pick a list")
        start = date.fromisoformat(args.start) if args.start else SOURCE_START[args.source]
        if start < SOURCE_START[args.source]:
            log.warning("%s quotes start %s; moving --start up", args.source, SOURCE_START[args.source])
            start = SOURCE_START[args.source]
        end = date.fromisoformat(args.end) if args.end else date.today() - timedelta(days=1)
        days = pick_days(start, end, args.days_per_month)
        jobs = [(t, d) for t in sorted(universe) for d in days if not day_stage_path(root, t, d).exists()]
        log.info("%d tickers x %d days = %d ticker-days to fetch (%d already staged)", len(universe), len(days),
                 len(jobs), len(universe) * len(days) - len(jobs))
        if args.dry_run:      # PLAN feeds a batch script's runner preflight: ticker-days (a floor on calls), calls a minute
            PLAN.update(calls=len(jobs), per_minute=args.rate or (190 if args.source == "alpaca" else None))
            return 0
        if settings is None:
            from abg.config import Settings
            settings = Settings()
        if args.source == "alpaca" and not (settings.alpaca_key_id and settings.alpaca_secret_key):
            raise SystemExit("set ABG_ALPACA_KEY_ID and ABG_ALPACA_SECRET_KEY")
        if args.source == "massive" and not settings.polygon_api_key:
            raise SystemExit("set ABG_POLYGON_API_KEY (Massive Stocks Advanced plan for quotes)")
        rate = args.rate if args.rate is not None else (190 if args.source == "alpaca" else 0)
        limiter = RateLimiter(rate)
        fetch = fetchers[args.source]
        local = threading.local()
        total = QuoteStats()
        lock = threading.Lock()

        def run(t: str, d: date) -> tuple[str, int, int]:
            if not hasattr(local, "s"):
                local.s = requests.Session()
            raw = fetch(local.s, limiter, t, d, settings)
            st = QuoteStats()
            bars = in_windows(quote_minutes(raw, st, args.max_spread_pct), args.hours)
            stage_day(root, t, d, bars)
            with lock:
                total.merge(st)
            return t, st.ticks_in, len(bars)

        t0, done = time.time(), 0
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
            futs = {ex.submit(run, t, d): (t, d) for t, d in jobs}
            for f in as_completed(futs):
                t, d = futs[f]
                try:
                    _, n_ticks, n_bars = f.result()
                    touched.add(t)
                except SystemExit:
                    ex.shutdown(cancel_futures=True)
                    raise
                except Exception as e:  # one bad day must not kill a long run; it is retried next time
                    log.warning("%s %s failed: %s (will retry on the next run)", t, d, e)
                    continue
                done += 1
                if done % 50 == 0 or done == len(jobs):
                    rate_now = done / max(time.time() - t0, 1)
                    log.info("%d/%d ticker-days (%.1f/s, ~%.0f min left)", done, len(jobs), rate_now,
                             (len(jobs) - done) / max(rate_now, 1e-9) / 60)
        if total.reasons:
            log.info("ticks in %s, used %s; dropped: %s", f"{total.ticks_in:,}", f"{total.ticks_used:,}", dict(total.reasons))

    qdir = root / "_qstaging"
    tickers = sorted(p.name for p in qdir.iterdir() if p.is_dir()) if args.finalize_only and qdir.is_dir() else sorted(touched)
    rows = [finalize_quotes(root, t) for t in tickers]
    if rows:
        qa_path = root / "quotes_qa.csv"
        new = pd.DataFrame(rows)
        if qa_path.exists():
            old = pd.read_csv(qa_path)
            new = pd.concat([old[~old["ticker"].isin(new["ticker"])], new], ignore_index=True)
        new.sort_values("ticker").to_csv(qa_path, index=False)
        print(f"\nquotes QA: {qa_path} ({len(rows)} tickers updated)")
        cols = ["ticker", "days_with_quotes", "rth_spread_bps_median", "rth_spread_bps_p90"]
        print(pd.DataFrame(rows)[[c for c in cols if c in rows[0]]].head(15).to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
