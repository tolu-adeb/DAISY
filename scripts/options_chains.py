"""Fetch option chains for the station's buy and sell theses (Alpaca options data, indicative feed on the free plan).

Writes <data>/stocks/options/SYM.json: {"symbol", "day", "at", "source", "contracts": [{"occ", "type", "expiry",
"strike", "bid", "ask", "iv", "delta"}]}, only expiries 2 to 16 weeks out and strikes within 25% of the price.
The station's options alternative reads these files (station.options_play). Options are untested: this only lets a
thesis name a real contract and its quoted price. Keys come from .env and are never printed; errors print their type.

  cd ~/abg-next && .venv/bin/python scripts/options_chains.py [--limit N]
"""
from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
URL = "https://data.alpaca.markets/v1beta1/options/snapshots/{sym}"
PACE_S = 0.4


def parse_occ(occ: str) -> dict | None:
    """AAPL270115C00200000 -> type, expiry, strike."""
    try:
        tail = occ[-15:]
        return {"expiry": str(datetime.strptime(tail[:6], "%y%m%d").date()),
                "type": "call" if tail[6] == "C" else "put", "strike": int(tail[7:]) / 1000}
    except (ValueError, IndexError):
        return None


def contracts(snaps: dict) -> list[dict]:
    out = []
    for occ, v in (snaps or {}).items():
        meta = parse_occ(occ)
        if not meta:
            continue
        q = (v or {}).get("latestQuote") or {}
        out.append({"occ": occ, **meta, "bid": q.get("bp"), "ask": q.get("ap"), "iv": (v or {}).get("impliedVolatility"),
                    "delta": ((v or {}).get("greeks") or {}).get("delta")})
    return out


def fetch(client, sym: str, price: float, h: dict, today: date) -> tuple[list[dict], int, str | None]:
    params = {"feed": "indicative", "limit": 1000,
              "expiration_date_gte": str(today + timedelta(days=14)), "expiration_date_lte": str(today + timedelta(days=112)),
              "strike_price_gte": round(price * 0.75, 2), "strike_price_lte": round(price * 1.25, 2)}
    rows, calls = [], 0
    while True:
        time.sleep(PACE_S)
        calls += 1
        try:
            r = client.get(URL.format(sym=sym), params=params, headers=h)
        except Exception as e:
            return rows, calls, type(e).__name__
        if r.status_code != 200:
            return rows, calls, f"http {r.status_code}"
        j = r.json()
        rows += contracts(j.get("snapshots"))
        if not j.get("next_page_token"):
            return rows, calls, None
        params["page_token"] = j["next_page_token"]


async def main() -> None:
    import httpx
    from abg.config import Settings
    from abg.engine import AnalysisEngine
    from abg.stocks.desk import StockDesk

    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if not (s.alpaca_key_id and s.alpaca_secret_key):
        sys.exit("Alpaca keys missing in .env (ABG_ALPACA_KEY_ID / ABG_ALPACA_SECRET_KEY)")
    h = {"APCA-API-KEY-ID": s.alpaca_key_id, "APCA-API-SECRET-KEY": s.alpaca_secret_key}
    today = datetime.now(NY).date()
    async with AnalysisEngine(s) as eng:
        d = StockDesk(s, eng)
        briefs = [b for b in d.station()["briefs"] if (b.get("call") or {}).get("call") in ("Buy", "Sell")]
        todo = list(dict.fromkeys(b["symbol"] for b in briefs))
        if a.limit:
            todo = todo[:a.limit]
        out_dir = d.dir / "options"
        out_dir.mkdir(parents=True, exist_ok=True)
        rep = {"names": len(todo), "with_chain": 0, "contracts": 0, "calls": 0, "errors": {}}
        t0 = time.monotonic()
        with httpx.Client(timeout=30.0) as client:
            for sym in todo:
                try:
                    px = float(d.store.frame(sym)["close"].dropna().iloc[-1])
                except Exception:
                    rep["errors"][sym] = "no price"
                    continue
                rows, n, err = fetch(client, sym, px, h, today)
                rep["calls"] += n
                if err:
                    rep["errors"][sym] = err
                if rows:
                    rep["with_chain"] += 1
                    rep["contracts"] += len(rows)
                    body = json.dumps({"symbol": sym, "day": str(today), "at": datetime.now(NY).isoformat(timespec="seconds"),
                                       "source": "Alpaca options, indicative feed", "price_ref": px, "contracts": rows})
                    (out_dir / f"{sym.replace('^', '_')}.json").write_text(body)
                    # our own options history, free, kept from now on: one gzipped chain per name per day
                    arch = out_dir / "history" / str(today)
                    arch.mkdir(parents=True, exist_ok=True)
                    (arch / f"{sym.replace('^', '_')}.json.gz").write_bytes(gzip.compress(body.encode()))
        rep["seconds"] = round(time.monotonic() - t0, 1)
        rep["errors"] = rep["errors"] or None
        print(json.dumps(rep))


if __name__ == "__main__":
    asyncio.run(main())
