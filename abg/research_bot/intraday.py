"""Intraday bar store for the day families: 5-minute bars from Alpaca's free market data (SIP feed, history
since 2016; the latest 15 minutes are held back on the free plan, so this is a research feed, not a live one).

Bars are kept in <data>/research_bot/minute.sqlite3, regular session only (09:30 to 16:00 ET), timestamps in
New York time without a zone. Keys come from the server's .env (ABG_ALPACA_KEY_ID / ABG_ALPACA_SECRET_KEY) and are
never printed; errors report their type only.

  cd ~/abg-next && .venv/bin/python -m abg.research_bot.intraday backfill [--since 2016-01-04] [--symbols A,B]
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

NY = ZoneInfo("America/New_York")
URL = "https://data.alpaca.markets/v2/stocks/bars"
# twenty liquid names for the first day family: two index ETFs and the most traded large caps
LIQUID = ("SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "AMD", "AVGO", "JPM", "XOM",
          "UNH", "LLY", "COST", "NFLX", "BA", "CRM", "WMT")
PACE_S = 0.4                       # 150 calls a minute, under the free plan's 200

SCHEMA = """CREATE TABLE IF NOT EXISTS bar5 (symbol TEXT NOT NULL, ts TEXT NOT NULL, open REAL, high REAL, low REAL,
close REAL, volume REAL, PRIMARY KEY (symbol, ts));
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);"""


class MinuteStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path), timeout=10.0)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    @classmethod
    def for_data_dir(cls, data_dir) -> "MinuteStore":
        return cls(Path(data_dir) / "research_bot" / "minute.sqlite3")

    def upsert(self, symbol: str, rows: list[tuple]) -> int:
        self.db.executemany("INSERT OR REPLACE INTO bar5 VALUES (?,?,?,?,?,?,?)", [(symbol, *r) for r in rows])
        self.db.commit()
        return len(rows)

    def last_ts(self, symbol: str) -> str | None:
        r = self.db.execute("SELECT MAX(ts) FROM bar5 WHERE symbol=?", (symbol,)).fetchone()
        return r[0] if r else None

    def frame(self, symbol: str, start: str | None = None, end: str | None = None) -> pd.DataFrame:
        sql, args = "SELECT ts, open, high, low, close, volume FROM bar5 WHERE symbol=?", [symbol]
        if start:
            sql, args = sql + " AND ts >= ?", args + [start]
        if end:
            sql, args = sql + " AND ts < ?", args + [end]
        df = pd.read_sql_query(sql + " ORDER BY ts", self.db, params=args)
        if df.empty:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        df["ts"] = pd.to_datetime(df["ts"])
        return df.set_index("ts")

    def stats(self) -> dict:
        rows = self.db.execute("SELECT symbol, COUNT(*), MIN(ts), MAX(ts) FROM bar5 GROUP BY symbol").fetchall()
        return {s: {"bars": n, "first": a, "last": b} for s, n, a, b in rows}

    def close(self):
        self.db.close()


def _session_rows(bars: list[dict]) -> list[tuple]:
    out = []
    for b in bars:
        t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(NY)
        if (t.hour, t.minute) < (9, 30) or t.hour >= 16:
            continue
        out.append((t.replace(tzinfo=None).isoformat(timespec="minutes"), b["o"], b["h"], b["l"], b["c"], b["v"]))
    return out


def backfill(store: MinuteStore, key_id: str, secret: str, symbols=LIQUID, since: str = "2016-01-04",
             feed: str = "sip", client=None) -> dict:
    import httpx
    own = client is None
    client = client or httpx.Client(timeout=30.0)
    h = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret}
    end = (datetime.now(timezone.utc) - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    report, calls, t0 = {}, 0, time.time()
    try:
        for sym in symbols:
            last = store.last_ts(sym)
            start = (pd.Timestamp(last).tz_localize(NY) + pd.Timedelta(minutes=5)).tz_convert("UTC") if last \
                else pd.Timestamp(since, tz="UTC")
            params = {"symbols": sym, "timeframe": "5Min", "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "end": end,
                      "limit": 10000, "feed": feed, "adjustment": "all"}
            n, err = 0, None
            while True:
                time.sleep(PACE_S)
                calls += 1
                try:
                    r = client.get(URL, params=params, headers=h)
                except Exception as e:                         # network: report the type only
                    err = type(e).__name__
                    break
                if r.status_code != 200:
                    err = f"http {r.status_code}"
                    break
                j = r.json()
                n += store.upsert(sym, _session_rows((j.get("bars") or {}).get(sym) or []))
                tok = j.get("next_page_token")
                if not tok:
                    break
                params["page_token"] = tok
            params.pop("page_token", None)
            report[sym] = {"new_bars": n, **({"error": err} if err else {})}
            print(json.dumps({"symbol": sym, **report[sym]}), file=sys.stderr, flush=True)
    finally:
        if own:
            client.close()
    return {"symbols": len(symbols), "calls": calls, "seconds": round(time.time() - t0, 1), "by_symbol": report,
            "feed": feed, "since": since}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != "backfill":
        sys.exit("usage: python -m abg.research_bot.intraday backfill [--since YYYY-MM-DD] [--symbols A,B]")
    since = argv[argv.index("--since") + 1] if "--since" in argv else "2016-01-04"
    syms = tuple(argv[argv.index("--symbols") + 1].upper().split(",")) if "--symbols" in argv else LIQUID
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if not (s.alpaca_key_id and s.alpaca_secret_key):
        sys.exit("Alpaca keys missing in .env (ABG_ALPACA_KEY_ID / ABG_ALPACA_SECRET_KEY)")
    st = MinuteStore.for_data_dir(data)
    out = backfill(st, s.alpaca_key_id, s.alpaca_secret_key, syms, since)
    stats = st.stats()
    out["stored"] = {k: stats.get(k) for k in syms}
    st.close()
    print(json.dumps({k: v for k, v in out.items() if k != "by_symbol"}, default=str))
    bad = {k: v for k, v in out["by_symbol"].items() if v.get("error")}
    print(json.dumps({"errors": bad or None}))


if __name__ == "__main__":
    main()
