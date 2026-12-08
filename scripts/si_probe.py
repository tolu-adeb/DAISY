"""Short-interest probe (report only, 0 trials): can the server get FINRA's twice-monthly equity short interest, from
what date, for exchange-listed names? A NEW information source for the stock search (not in docs/lessons-stocks.md:
short VOLUME was batch 42/56; short INTEREST, the outstanding position, has not been used).

    cd ~/abg-next && .venv/bin/python scripts/si_probe.py fingerprint | run | selftest

Asks, never with a key: (1) FINRA API consolidatedShortInterest, POST, one symbol (AAPL), newest rows; (2) the same,
oldest row (sort ascending) to find where history starts; (3) the same for one pool name (the middle of the
sorted pool list); (4) GET form of (1); (5-6) the CDN file pattern shrtYYYYMMDD.csv for two settlement dates (2024-01-12,
2019-01-15). Prints status, row count, field names and the first row of each. Writes <data>/research/short_interest/
probe.json. A short-interest batch is registered only if (2)/(3) show exchange-listed history back to 2017 or earlier
(enough for 2020-on walk-forward with warm-up); otherwise the source is "not in data" on the free route.
Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
DOC = ROOT / "docs" / "29-edge-search.md"
API = "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"
CDN = "https://cdn.finra.org/equity/otcmarket/biweekly/shrt{ymd}.csv"
SPEC = {"probe": "si_probe", "api": API, "cdn": CDN, "cdn_dates": ["20240112", "20190115"], "need_from": "2017-12-31",
        "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Short-interest probe fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def body(sym: str, asc: bool) -> dict:
    return {"limit": 3, "compareFilters": [{"compareType": "EQUAL", "fieldName": "symbolCode", "fieldValue": sym}],
            "sortFields": ["settlementDate" if asc else "-settlementDate"]}


def summarise(r) -> dict:
    out = {"status": getattr(r, "status_code", None)}
    if r is None:
        return out
    t = r.text or ""
    out["bytes"] = len(t)
    try:
        js = r.json()
        rows = js if isinstance(js, list) else js.get("data") or js.get("rows") or []
        out["rows"] = len(rows) if isinstance(rows, list) else None
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            out["fields"] = sorted(rows[0])[:30]
            out["first"] = {k: rows[0][k] for k in list(rows[0])[:12]}
            out["dates"] = [x.get("settlementDate") for x in rows]
        elif not isinstance(js, list):
            out["json_head"] = str(js)[:300]
    except Exception:  # noqa: BLE001
        out["text_head"] = t[:300].replace("\n", " | ")
    return out


def selftest() -> None:
    b = body("AAPL", True)
    assert b["sortFields"] == ["settlementDate"] and b["compareFilters"][0]["fieldValue"] == "AAPL"
    class R:  # noqa: D401
        status_code, text = 200, '[{"settlementDate":"2018-01-12","symbolCode":"AAPL","currentShortPositionQuantity":1}]'
        def json(self):
            return json.loads(self.text)
    s = summarise(R())
    assert s["rows"] == 1 and s["dates"] == ["2018-01-12"] and "symbolCode" in s["fields"]
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/si_probe.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"probe": SPEC["probe"], "fingerprint": fingerprint(), "registered": registered()}))
        return
    sys.path.insert(0, str(ROOT))
    import httpx
    from abg.config import Settings
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Short-interest probe fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    pj = data / "research" / "wide_clean26" / "_pool.json"
    pool = sorted(json.loads(pj.read_text())["ever_eligible"]) if pj.exists() else []
    small = pool[len(pool) // 2] if pool else None                      # one pool name (small caps dominate the pool)
    h = {"Accept": "application/json", "Content-Type": "application/json"}
    res = {"probe": SPEC["probe"], "fingerprint": fingerprint(), "small_cap": small, "asks": {}}

    def go(name, fn):
        try:
            res["asks"][name] = summarise(fn())
        except Exception as e:  # noqa: BLE001
            res["asks"][name] = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
        print("ASK " + json.dumps({"name": name, **res["asks"][name]}, default=str), flush=True)

    with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
        go("api_post_aapl_newest", lambda: cl.post(API, json=body("AAPL", False), headers=h))
        go("api_post_aapl_oldest", lambda: cl.post(API, json=body("AAPL", True), headers=h))
        if small:
            go("api_post_small_oldest", lambda: cl.post(API, json=body(small, True), headers=h))
        go("api_get_limit3", lambda: cl.get(API, params={"limit": 3}, headers=h))
        for d in SPEC["cdn_dates"]:
            go(f"cdn_{d}", lambda d=d: cl.get(CDN.format(ymd=d)))
    oldest = [x for k, a in res["asks"].items() if k.endswith("oldest") for x in (a.get("dates") or []) if x]
    res["oldest_seen"] = min(oldest) if oldest else None
    res["history_ok"] = bool(res["oldest_seen"] and str(res["oldest_seen"]) <= SPEC["need_from"])
    out = data / "research" / "short_interest"
    out.mkdir(parents=True, exist_ok=True)
    (out / "probe.json").write_text(json.dumps(res, indent=1, default=str))
    print("VERDICT " + json.dumps({"oldest_seen": res["oldest_seen"], "history_ok": res["history_ok"], "small_cap": small}))


if __name__ == "__main__":
    main()
