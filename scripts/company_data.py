"""Second source for the Thesis Station's company facts: a business description, sector and industry (FMP's
company profile), peers (Finnhub's peer list, same industry) and growth and valuation for the name and its peers
(Finnhub's metrics). Written to <data>/stocks/company/<SYM>.json; the station merges it under the Explore profile,
which wins wherever it has a value.

Run it on the TEST copy, from ~/abg-next, after the live pass (after 17:05 ET), because the free API quotas may be
shared with the live site:

    cd ~/abg-next && .venv/bin/python scripts/company_data.py                 # station names
    cd ~/abg-next && .venv/bin/python scripts/company_data.py --limit 10      # a short trial

Free-tier budget: FMP allows 250 calls a day, so at most --fmp-max names (default 120) use it, and only names
without a description. Finnhub allows 60 a minute; calls are paced at 30 (the live site may share the key) and each peer's metrics are fetched
once. Keys are read from settings and never printed; errors print their type only. Posts nothing.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

FINNHUB = "https://finnhub.io/api/v1"
FMP = "https://financialmodelingprep.com/stable"
METRICS = {"pe": "peTTM", "forward_pe": "forwardPE", "eps_growth_pct": "epsGrowthTTMYoy",
           "revenue_growth_pct": "revenueGrowthTTMYoy", "net_margin_pct": "netProfitMarginTTM",
           "gross_margin_pct": "grossMarginTTM", "roe_pct": "roeTTM"}


def _num(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


class Paced:
    """One HTTP client, at most `per_min` calls a minute to each host."""
    def __init__(self, client, per_min: dict):
        self.c, self.per_min, self.last = client, per_min, {}

    async def get(self, host: str, url: str, params: dict):
        gap = 60.0 / self.per_min[host]
        wait = self.last.get(host, 0) + gap - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        self.last[host] = time.monotonic()
        r = await self.c.get(url, params=params, timeout=20)
        if r.status_code == 429:
            raise RuntimeError("rate limited")
        r.raise_for_status()
        return r.json()


async def main() -> None:
    import logging

    import httpx
    logging.getLogger("httpx").setLevel(logging.WARNING)      # its INFO lines would show request URLs, keys included

    from abg.config import Settings
    from abg.engine import AnalysisEngine
    from abg.stocks.desk import StockDesk

    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--fmp-max", type=int, default=120)
    ap.add_argument("--peers", type=int, default=5)
    ap.add_argument("--refresh", action="store_true", help="fetch again even if fetched in the last 7 days")
    a = ap.parse_args()

    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    fh, fmp = s.finnhub_api_key, s.fmp_api_key
    print(f"data dir: {data.name} | finnhub key {'found' if fh else 'missing'} | fmp key {'found' if fmp else 'missing'}")
    async with AnalysisEngine(s) as eng:
        d = StockDesk(s, eng)
        try:
            syms = list(dict.fromkeys(b["symbol"] for b in d.station()["briefs"]))
            prof_dir = d._p("profiles")
        finally:
            d.store.close()
    if a.limit:
        syms = syms[:a.limit]
    out_dir = d._p("company")
    out_dir.mkdir(parents=True, exist_ok=True)
    got = {"names": len(syms), "skipped_fresh": 0, "description": 0, "sector": 0, "peers_with_pe": 0, "growth": 0,
           "fmp_calls": 0, "finnhub_calls": 0, "errors": 0}
    metric_cache: dict[str, dict] = {}
    t0 = time.monotonic()
    async with httpx.AsyncClient(headers={"User-Agent": "AIBG-DAISY research terminal"}) as cl:
        P = Paced(cl, {"finnhub": 30, "fmp": 30})          # half the free limit: the live site may share the keys

        async def metrics(sym):
            if sym in metric_cache:
                return metric_cache[sym]
            m = {}
            if fh:
                try:
                    got["finnhub_calls"] += 1
                    raw = (await P.get("finnhub", f"{FINNHUB}/stock/metric", {"symbol": sym, "metric": "all", "token": fh})
                           or {}).get("metric") or {}
                    m = {k: _num(raw.get(v)) for k, v in METRICS.items()}
                except Exception as e:
                    got["errors"] += 1
                    print(f"  {sym}: metrics failed ({type(e).__name__})")
            metric_cache[sym] = m
            return m

        for i, sym in enumerate(syms, 1):
            f = out_dir / f"{sym.replace('^', '_')}.json"
            if f.exists() and not a.refresh:
                try:
                    if time.time() - json.loads(f.read_text(encoding="utf-8")).get("at_ts", 0) < 7 * 86400:
                        got["skipped_fresh"] += 1
                        continue
                except (OSError, ValueError):
                    pass
            rec = {"symbol": sym, "at": time.strftime("%Y-%m-%d"), "at_ts": time.time(), "sources": []}
            have_desc = False
            try:
                pf = json.loads((prof_dir / f"{sym.replace('^', '_')}.json").read_text(encoding="utf-8"))
                have_desc = bool((pf.get("fundamentals") or {}).get("description"))
            except (OSError, ValueError):
                pass
            if fmp and not have_desc and got["fmp_calls"] < a.fmp_max:
                try:
                    got["fmp_calls"] += 1
                    r = (await P.get("fmp", f"{FMP}/profile", {"symbol": sym, "apikey": fmp}) or [{}])[0]
                    rec.update({"name": r.get("companyName"), "sector": r.get("sector"), "industry": r.get("industry"),
                                "description": r.get("description"), "market_cap": _num(r.get("marketCap") or r.get("mktCap")),
                                "employees": _num(r.get("fullTimeEmployees")), "city": r.get("city"), "state": r.get("state"),
                                "country": r.get("country"), "website": r.get("website")})
                    rec["sources"].append("FMP company profile")
                except Exception as e:
                    got["errors"] += 1
                    print(f"  {sym}: profile failed ({type(e).__name__})")
            if fh:
                try:
                    got["finnhub_calls"] += 1
                    peers = [p for p in (await P.get("finnhub", f"{FINNHUB}/stock/peers", {"symbol": sym, "token": fh}) or [])
                             if isinstance(p, str) and p != sym and "." not in p][:a.peers]
                except Exception as e:
                    got["errors"] += 1
                    peers = []
                    print(f"  {sym}: peers failed ({type(e).__name__})")
                rec["metrics"] = await metrics(sym)
                rec["peers"] = [{"symbol": p, **{k: (await metrics(p)).get(k) for k in ("pe", "forward_pe")}} for p in peers]
                rec["sources"].append("Finnhub peers and metrics")
            got["description"] += 1 if (rec.get("description") or have_desc) else 0
            got["sector"] += 1 if rec.get("sector") else 0
            got["peers_with_pe"] += 1 if any(p.get("pe") or p.get("forward_pe") for p in rec.get("peers") or []) else 0
            got["growth"] += 1 if (rec.get("metrics") or {}).get("eps_growth_pct") is not None else 0
            f.write_text(json.dumps(rec), encoding="utf-8")
            if i % 10 == 0:
                print(f"  {i}/{len(syms)} done, {time.monotonic() - t0:.0f} s")
    got["seconds"] = round(time.monotonic() - t0)
    print(json.dumps(got))


if __name__ == "__main__":
    asyncio.run(main())
