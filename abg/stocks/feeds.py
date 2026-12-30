"""Where the desk's news comes from (docs/22.3), all on free plans and all rate-limited:

    Finnhub   market news (general, merger), company news, the IPO calendar
    SEC EDGAR recent filings per company (8-K, S-1/F-1, 13D/G, Form 4) from the free JSON API

Keys travel as request parameters only and are never logged. EDGAR asks for a User-Agent that names the
application; it is a setting (``ABG_STOCKS_EDGAR_USER_AGENT``) and the default names this app, not a person.
Analyst rating changes are not on Finnhub's free plan, so they are "not in data".
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import news as N

log = logging.getLogger(__name__)
NY = ZoneInfo("America/New_York")
EDGAR_UA = "AIBG-DAISY research terminal (github.com/tolu-adeb/DAISY)"
FINNHUB = "https://finnhub.io/api/v1"
FMP = "https://financialmodelingprep.com/stable"
FINRA_SHORT = "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"


class NewsFeeds:
    def __init__(self, settings, http):
        from abg.swing.wide import Sources
        self.s = settings
        self.src = Sources(settings, http)
        self.http = http
        self._cik: dict | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.src.finnhub_key)

    def _per_min(self) -> float:
        return float(getattr(self.s, "swing_wide_finnhub_per_min", 50) or 50)

    async def _fh(self, path: str, params: dict):
        return await self.src._get("finnhub", self._per_min(), FINNHUB + path, {**params, "token": self.src.finnhub_key})

    # ------------------------------------------------------------------ Finnhub
    async def market_news(self, category: str = "general") -> list[dict]:
        j = await self._fh("/news", {"category": category})
        out = []
        for r in j or []:
            if not isinstance(r, dict) or not r.get("headline"):
                continue
            at = datetime.fromtimestamp(r["datetime"], NY) if r.get("datetime") else None
            out.append(N.article(None, r["headline"], r.get("summary") or "", r.get("url"), at, r.get("source"),
                                 kind="news", extra={"category": category, "related": r.get("related") or ""}))
        return out

    async def company_news(self, symbol: str, days: int = 3, name: str | None = None, limit: int = 15) -> list[dict]:
        to = datetime.now(NY).date()
        j = await self._fh("/company-news", {"symbol": symbol, "from": (to - timedelta(days=days)).isoformat(),
                                             "to": to.isoformat()})
        rows = sorted([r for r in (j or []) if isinstance(r, dict) and r.get("headline")],
                      key=lambda r: -(r.get("datetime") or 0))[:limit]
        return [N.article(symbol, r["headline"], r.get("summary") or "", r.get("url"),
                          datetime.fromtimestamp(r["datetime"], NY) if r.get("datetime") else None,
                          r.get("source"), name=name) for r in rows]

    async def polygon_news(self, symbol: str, days: int = 3, name: str | None = None, limit: int = 50) -> list[dict]:
        """Polygon's ticker news: a second source for names Finnhub covers thinly. Raises when the key's plan
        does not include it; the caller reports that and carries on."""
        if not self.src.polygon_key:
            return []
        to = datetime.now(NY).date()
        j = await self.src._get("polygon", float(getattr(self.s, "swing_wide_polygon_per_min", 5) or 5), self.src._poly("/v2/reference/news"),
                                {"ticker": symbol, "published_utc.gte": (to - timedelta(days=days)).isoformat(), "order": "desc",
                                 "sort": "published_utc", "limit": max(1, min(1000, limit)), "apiKey": self.src.polygon_key})
        out = []
        for r in (j or {}).get("results") or []:
            if not isinstance(r, dict) or not r.get("title"):
                continue
            try:
                at = datetime.fromisoformat(str(r.get("published_utc") or "").replace("Z", "+00:00"))
            except ValueError:
                at = None
            out.append(N.article(symbol, r["title"], r.get("description") or "", r.get("article_url"), at,
                                 (r.get("publisher") or {}).get("name"), name=name, extra={"via": "polygon"}))
        return out

    async def recommendation(self, symbol: str) -> dict | None:
        """Wall Street's buy / hold / sell counts for the latest month (Finnhub, free plan). Third-party
        opinion, shown as such. Price targets are not on the free plan."""
        j = await self._fh("/stock/recommendation", {"symbol": symbol})
        rows = [r for r in (j or []) if isinstance(r, dict) and r.get("period")]
        if not rows:
            return None
        r = max(rows, key=lambda x: x["period"])
        n = {k: int(r.get(k) or 0) for k in ("strongBuy", "buy", "hold", "sell", "strongSell")}
        tot = sum(n.values())
        if not tot:
            return None
        score = (2 * n["strongBuy"] + n["buy"] - n["sell"] - 2 * n["strongSell"]) / tot
        label = "Buy" if score >= 0.75 else "Outperform" if score >= 0.25 else "Hold" if score > -0.25 else "Underperform" if score > -0.75 else "Sell"
        return {"period": r["period"], **n, "analysts": tot, "score": round(score, 3), "label": label, "source": "Finnhub"}

    async def ipo_calendar(self, frm: date, to: date) -> list[dict]:
        j = await self._fh("/calendar/ipo", {"from": frm.isoformat(), "to": to.isoformat()})
        out = []
        for r in (j or {}).get("ipoCalendar") or []:
            if not r.get("date") or not r.get("name"):
                continue
            out.append({"date": r["date"], "symbol": (r.get("symbol") or "").upper() or None, "name": r["name"],
                        "exchange": r.get("exchange"), "price": r.get("price"), "shares": r.get("numberOfShares"),
                        "value": r.get("totalSharesValue"), "status": r.get("status")})
        return sorted(out, key=lambda x: x["date"])

    # ------------------------------------------------------------------ company events for the context tags (docs/22.16)
    async def _fmp(self, path: str, **params):
        """One FMP /stable call. None without a key or on any failure: a missing feed is "not in data", never a guess."""
        key = getattr(self.s, "fmp_api_key", None)
        if not key:
            return None
        try:
            await self.src._pace("fmp", 120)
            d = await self.http.get_json(f"{FMP}{path}", provider="fmp", params={**params, "apikey": key}, timeout=30)
        except Exception as e:                           # the type only: a message could carry the URL and its key
            log.info("FMP %s unavailable (%s)", path, type(e).__name__)
            return None
        return d if isinstance(d, list) else None

    async def events(self, symbol: str) -> dict:
        """The raw rows the event tags are read from, for one name: last earnings results, analyst rating changes,
        dividends (FMP) and short interest (FINRA, free). Each piece is None when its feed did not answer."""
        # Our FMP plan (seen on the server, Dec 30 2026) refuses a limit over 5 and many symbols outright (HTTP 402).
        out = {"earnings": await self._fmp("/earnings", symbol=symbol, limit=5),
               "grades": await self._fmp("/grades", symbol=symbol),
               "dividends": await self._fmp("/dividends", symbol=symbol, limit=4), "short": None}
        if out["earnings"] is None and self.enabled:        # Finnhub covers the names FMP's plan leaves out. It dates a
            try:                                            # result by its quarter end, so the tag goes stale a month sooner.
                rows = await self._fh("/stock/earnings", {"symbol": symbol})
                out["earnings"] = [{"date": r.get("period"), "epsActual": r.get("actual"), "epsEstimated": r.get("estimate")}
                                   for r in rows if isinstance(r, dict)] if isinstance(rows, list) else None
            except Exception as e:
                log.info("Finnhub earnings for %s unavailable (%s)", symbol, type(e).__name__)
        try:
            r = await self.http.request("POST", FINRA_SHORT, provider="finra", timeout=30, headers={"Accept": "application/json"},
                                        json={"limit": 1000, "compareFilters": [{"compareType": "EQUAL", "fieldName": "symbolCode",
                                                                                 "fieldValue": symbol.replace("-", ".")}]})
            rows = r.json()
            out["short"] = rows if isinstance(rows, list) else None
        except Exception as e:
            log.info("FINRA short interest for %s unavailable (%s)", symbol, type(e).__name__)
        return out

    async def mergers(self) -> list | None:
        """The newest merger filings, one call for the whole pass. Our plan serves five rows, so this can show that
        a name IS in a deal; it can never show that it is not."""
        return await self._fmp("/mergers-acquisitions-latest", page=0, limit=5)

    # ------------------------------------------------------------------ SEC EDGAR
    def _ua(self) -> dict:
        return {"User-Agent": getattr(self.s, "stocks_edgar_user_agent", None) or EDGAR_UA,
                "Accept-Encoding": "gzip, deflate"}

    def _cik_cache(self) -> Path:
        return Path(self.s.data_dir).expanduser() / "stocks" / "sec_tickers.json"

    async def cik_map(self) -> dict:
        """ticker -> CIK, from the SEC's own list; cached for a week."""
        if self._cik is not None:
            return self._cik
        p = self._cik_cache()
        try:
            d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
        except (OSError, ValueError):
            d = None
        if d and time.time() - float(d.get("at", 0)) < 7 * 86400:
            self._cik = d["map"]
            return self._cik
        try:
            await self.src._pace("sec", 120)
            j = await self.http.get_json("https://www.sec.gov/files/company_tickers.json", provider="sec",
                                         headers=self._ua(), timeout=30)
            m = {str(v["ticker"]).upper().replace(".", "-"): int(v["cik_str"]) for v in (j or {}).values()
                 if v.get("ticker") and v.get("cik_str")}
            if len(m) < 1000:
                raise ValueError("short ticker list")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"at": time.time(), "map": m}), encoding="utf-8")
            self._cik = m
        except Exception as e:
            log.info("EDGAR ticker list unavailable (%s)", type(e).__name__)
            self._cik = (d or {}).get("map") or {}
        return self._cik

    async def filings(self, symbol: str, days: int = 5, name: str | None = None) -> list[dict]:
        cik = (await self.cik_map()).get(symbol)
        if not cik:
            return []
        await self.src._pace("sec", 120)
        j = await self.http.get_json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", provider="sec",
                                     headers=self._ua(), timeout=30)
        rec = ((j or {}).get("filings") or {}).get("recent") or {}
        since = (datetime.now(NY).date() - timedelta(days=days)).isoformat()
        out = []
        forms = rec.get("form") or []
        for form, day, acc, doc, items in zip(forms, rec.get("filingDate") or [], rec.get("accessionNumber") or [],
                                              rec.get("primaryDocument") or [], rec.get("items") or [""] * len(forms)):
            if day < since or form not in N.FILING_FORMS:
                continue
            url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}" if acc and doc else None
            its = [x.strip() for x in str(items or "").split(",") if x.strip()]     # an 8-K's item numbers say what happened
            what = "; ".join(N.ITEM_WORDS[i] for i in its if i in N.ITEM_WORDS)
            a = N.article(symbol, f"{symbol} filed: {N.FILING_FORMS[form]}" + (f": {what}" if what else ""), "", url,
                          f"{day}T00:00:00-05:00", "SEC EDGAR", kind="filing", name=name, extra={"form": form, "items": its})
            a["sent"], a["rel"] = 0.0, 1.0
            out.append(a)
        return out[:10]
