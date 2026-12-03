"""Fill the company profile cache for every name on the Thesis Station, so no brief depends on someone first
opening the name in Explore. Uses the same code as the Explore page (StockDesk.profile), so the same providers,
the same cache files and the same free-API pacing.

Run it on the TEST copy, from ~/abg-next, outside the live pass windows (16:20-17:05 ET and 06:30):

    cd ~/abg-next && .venv/bin/python scripts/warm_profiles.py            # station names
    cd ~/abg-next && .venv/bin/python scripts/warm_profiles.py --limit 20 # a short trial

It posts nothing and changes no rule, pitch or score. Names already cached for the current screen day are skipped.
It prints how many profiles came back with a description, an industry, a market value and a P/E.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path


async def main() -> None:
    from abg.config import Settings
    from abg.engine import AnalysisEngine
    from abg.stocks.desk import StockDesk

    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="at most this many names (0 = all station names)")
    ap.add_argument("--pause", type=float, default=2.0, help="seconds between names, to stay inside free API limits")
    ap.add_argument("--refresh", action="store_true", help="fetch again even if cached today")
    a = ap.parse_args()

    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    print(f"data dir: {data.name}")
    async with AnalysisEngine(s) as eng:
        d = StockDesk(s, eng)
        try:
            syms = list(dict.fromkeys(b["symbol"] for b in d.station()["briefs"]))
            if a.limit:
                syms = syms[:a.limit]
            day = d.screen_meta().get("day")
            got = {"names": len(syms), "fetched": 0, "cached": 0, "failed": 0,
                   "description": 0, "industry": 0, "market_cap": 0, "pe": 0}
            t0 = time.monotonic()
            for i, sym in enumerate(syms, 1):
                f = d._p("profiles") / f"{sym.replace('^', '_')}.json"
                fresh = False
                if f.exists() and not a.refresh:
                    try:
                        fresh = json.loads(f.read_text(encoding="utf-8")).get("day") == day
                    except (OSError, ValueError):
                        fresh = False
                try:
                    p = await d.profile(sym, refresh=a.refresh)
                except Exception as e:                       # one bad name must not stop the rest
                    p = None
                    print(f"  {sym}: failed ({type(e).__name__})")
                if p is None:
                    got["failed"] += 1
                else:
                    got["cached" if fresh else "fetched"] += 1
                    fu = p.get("fundamentals") or {}
                    for k, key in (("description", "description"), ("industry", "industry"),
                                   ("market_cap", "market_cap"), ("pe", "pe")):
                        got[k] += 1 if fu.get(key) else 0
                if i % 10 == 0:
                    print(f"  {i}/{len(syms)} done, {time.monotonic() - t0:.0f} s")
                if not fresh:
                    await asyncio.sleep(a.pause)
            got["seconds"] = round(time.monotonic() - t0)
            print(json.dumps(got))
        finally:
            d.store.close()


if __name__ == "__main__":
    asyncio.run(main())
