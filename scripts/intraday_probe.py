"""Phase 6.1 probe: which intraday bars can we actually get on the keys already in .env?

One recent 1-minute request and one old 1-minute request (to measure how far back) per source, for SPY, plus
Finnhub's real-time trade websocket for 15 seconds and Alpaca's multi-symbol snapshot. Run it on the TEST copy
during market hours so the delay measurement means something:

    cd ~/abg-next && .venv/bin/python scripts/intraday_probe.py

About 14 requests in total, well inside every free quota. Keys are read from settings and never printed: every
error text is scrubbed of them before it is shown. Writes nothing, posts nothing, places no orders.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

NY = ZoneInfo("America/New_York")
SYM = "SPY"


def scrub(text: str, secrets: list) -> str:
    t = str(text)
    for s in secrets:
        if s:
            t = t.replace(s, "***")
    return t[:160]


def summarize(name: str, kind: str, status, stamps: list, now: datetime, err: str | None = None) -> dict:
    out = {"source": name, "request": kind, "http": status, "bars": len(stamps)}
    if stamps:
        first, last = min(stamps), max(stamps)
        out.update({"first": first.astimezone(NY).strftime("%Y-%m-%d %H:%M"), "last": last.astimezone(NY).strftime("%Y-%m-%d %H:%M"),
                    "delay_min": round((now - last).total_seconds() / 60, 1)})
    if err:
        out["note"] = err
    return out


def ts(x) -> datetime | None:
    try:
        if isinstance(x, (int, float)):
            return datetime.fromtimestamp(x / 1000 if x > 1e11 else x, timezone.utc)
        s = str(x).replace("Z", "+00:00")
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=NY)
    except (TypeError, ValueError):
        return None


def main() -> None:
    from abg.config import Settings
    s = Settings()
    keys = {"polygon": s.polygon_api_key, "finnhub": s.finnhub_api_key, "twelvedata": s.twelvedata_api_key,
            "tiingo": s.tiingo_api_key, "fmp": s.fmp_api_key, "alpaca_id": s.alpaca_key_id, "alpaca_secret": s.alpaca_secret_key}
    secrets = [v for v in keys.values() if v]
    now = datetime.now(timezone.utc)
    today = now.astimezone(NY).date()
    old = today - timedelta(days=730)
    old_end = old + timedelta(days=5)
    print("keys:", ", ".join(f"{k} {'found' if v else 'missing'}" for k, v in keys.items()))
    print(f"now {now.astimezone(NY):%Y-%m-%d %H:%M} ET")
    rows = []
    c = httpx.Client(timeout=30, headers={"User-Agent": "AIBG-DAISY research terminal"})

    def get(name, kind, url, params=None, headers=None, parse=None):
        try:
            r = c.get(url, params=params, headers=headers)
            try:
                j = r.json()
            except ValueError:
                j = None
            stamps = [t for t in (parse(j) if (parse and j is not None and r.status_code == 200) else []) if t]
            err = None if r.status_code == 200 and stamps else scrub(r.text if r.status_code != 200 else json.dumps(j)[:160], secrets)
            rows.append(summarize(name, kind, r.status_code, stamps, now, err))
        except Exception as e:
            rows.append({"source": name, "request": kind, "http": None, "bars": 0, "note": type(e).__name__})

    if keys["polygon"]:
        for kind, a, b in (("1min recent", today - timedelta(days=4), today), ("1min 2y ago", old, old_end)):
            get("polygon", kind, f"https://api.polygon.io/v2/aggs/ticker/{SYM}/range/1/minute/{a}/{b}",
                {"adjusted": "true", "sort": "asc", "limit": 50000, "apiKey": keys["polygon"]},
                parse=lambda j: [ts(x.get("t")) for x in j.get("results") or []])
    if keys["finnhub"]:
        get("finnhub", "1min candles", "https://finnhub.io/api/v1/stock/candle",
            {"symbol": SYM, "resolution": "1", "from": int((now - timedelta(days=3)).timestamp()), "to": int(now.timestamp()),
             "token": keys["finnhub"]}, parse=lambda j: [ts(x) for x in j.get("t") or []])
        get("finnhub", "quote", "https://finnhub.io/api/v1/quote", {"symbol": SYM, "token": keys["finnhub"]},
            parse=lambda j: [ts(j.get("t"))] if j.get("t") else [])
    if keys["twelvedata"]:
        for kind, extra in (("1min recent", {"outputsize": 5000}),
                            ("1min 2y ago", {"start_date": f"{old} 09:30:00", "end_date": f"{old_end} 16:00:00"})):
            get("twelvedata", kind, "https://api.twelvedata.com/time_series",
                {"symbol": SYM, "interval": "1min", "timezone": "America/New_York", "apikey": keys["twelvedata"], **extra},
                parse=lambda j: [ts(x.get("datetime")) for x in j.get("values") or []])
    if keys["tiingo"]:
        for kind, a, b in (("1min recent (IEX)", today - timedelta(days=4), today), ("1min 2y ago (IEX)", old, old_end)):
            get("tiingo", kind, f"https://api.tiingo.com/iex/{SYM}/prices",
                {"startDate": str(a), "endDate": str(b), "resampleFreq": "1min", "token": keys["tiingo"]},
                parse=lambda j: [ts(x.get("date")) for x in (j if isinstance(j, list) else [])])
    if keys["fmp"]:
        for kind, a, b in (("1min recent", today - timedelta(days=4), today), ("1min 2y ago", old, old_end)):
            get("fmp", kind, "https://financialmodelingprep.com/stable/historical-chart/1min",
                {"symbol": SYM, "from": str(a), "to": str(b), "apikey": keys["fmp"]},
                parse=lambda j: [ts(x.get("date")) for x in (j if isinstance(j, list) else [])])
    if keys["alpaca_id"] and keys["alpaca_secret"]:
        h = {"APCA-API-KEY-ID": keys["alpaca_id"], "APCA-API-SECRET-KEY": keys["alpaca_secret"]}
        start = (now - timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for kind, params in (("1min recent, IEX feed", {"feed": "iex", "start": start}),
                             ("1min recent, SIP feed", {"feed": "sip", "start": start,
                                                        "end": (now - timedelta(minutes=16)).strftime("%Y-%m-%dT%H:%M:%SZ")}),
                             ("1min 2y ago, SIP feed", {"feed": "sip", "start": f"{old}T13:30:00Z", "end": f"{old_end}T21:00:00Z"})):
            get("alpaca", kind, f"https://data.alpaca.markets/v2/stocks/{SYM}/bars",
                {"timeframe": "1Min", "limit": 10000, **params}, headers=h,
                parse=lambda j: [ts(x.get("t")) for x in j.get("bars") or []])
        get("alpaca", "snapshots, 5 symbols in one call, IEX", "https://data.alpaca.markets/v2/stocks/snapshots",
            {"symbols": "SPY,AAPL,MSFT,NVDA,AMZN", "feed": "iex"}, headers=h,
            parse=lambda j: [ts(((v or {}).get("latestTrade") or {}).get("t")) for v in (j or {}).values()])
    for r in rows:
        print(json.dumps(r))

    if keys["finnhub"]:                                       # real-time trades over the websocket, 15 seconds
        async def ws():
            import websockets
            n, last = 0, None
            try:
                async with websockets.connect(f"wss://ws.finnhub.io?token={keys['finnhub']}", open_timeout=10) as w:
                    for sym in (SYM, "AAPL", "NVDA"):
                        await w.send(json.dumps({"type": "subscribe", "symbol": sym}))
                    end = time.monotonic() + 15
                    while time.monotonic() < end:
                        try:
                            m = json.loads(await asyncio.wait_for(w.recv(), timeout=max(0.1, end - time.monotonic())))
                        except asyncio.TimeoutError:
                            break
                        if m.get("type") == "trade":
                            n += len(m.get("data") or [])
                            last = max([x.get("t", 0) for x in m["data"]] + [last or 0])
                lag = None if not last else round((datetime.now(timezone.utc) - ts(last)).total_seconds(), 1)
                print(json.dumps({"source": "finnhub", "request": "trade websocket, 3 symbols, 15 s", "trades": n, "lag_s": lag}))
            except Exception as e:
                print(json.dumps({"source": "finnhub", "request": "trade websocket", "note": scrub(type(e).__name__, secrets)}))
        asyncio.run(ws())


if __name__ == "__main__":
    main()
