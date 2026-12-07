"""News feed probe (report only, 0 trials): why did batch 45's fetch bring back zero stories?

    cd ~/abg-next && .venv/bin/python scripts/news_probe.py fingerprint | run

Asks Alpaca's news endpoint six small questions and prints status codes, counts and the first headline of each, never a
key: (1) one week of 2024 with no symbol filter; (2) the same week for AAPL alone; (3) the same week for the first 40 pool
symbols as batch 45 sent them; (4) the same 40 one at a time, first five only; (5) batch 45's exact first request (2018-01-01
to 2025-06-30, sort asc, limit 50, include_content false, the first chunk); (6) the archive's row counts by source and mode.
Writes <data>/research/news/probe.json. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_guard as RG  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
URL = "https://data.alpaca.markets/v1beta1/news"
SPEC = {"probe": "news_probe", "of": "batch45 fetch", "week": ["2024-03-04", "2024-03-08"], "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"News probe fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ask(cl, headers, **params) -> dict:
    r = cl.get(URL, params=params, headers=headers)
    out = {"status": r.status_code, "params": {k: (v if k != "symbols" else f"{len(str(v).split(','))} symbols: {str(v)[:60]}...") for k, v in params.items()}}
    try:
        j = r.json()
    except Exception:
        out["body"] = r.text[:200]
        return out
    if isinstance(j, dict) and "news" in j:
        n = j["news"] or []
        out.update({"count": len(n), "next_page_token": bool(j.get("next_page_token")),
                    "first": {k: n[0].get(k) for k in ("created_at", "symbols", "headline", "source")} if n else None})
    else:
        out["body"] = json.dumps(j)[:300]
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/news_probe.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"probe": SPEC["probe"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    import httpx
    from abg.config import Settings
    import news_batch45 as B45
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if not (s.alpaca_key_id and s.alpaca_secret_key):
        sys.exit("no Alpaca keys in .env")
    h = {"APCA-API-KEY-ID": s.alpaca_key_id, "APCA-API-SECRET-KEY": s.alpaca_secret_key}
    a, b = SPEC["week"]
    syms = B45.pool_symbols(data)
    chunk = B45.chunks(syms)[0]
    rep = {"key_id_prefix_len": len(s.alpaca_key_id), "pool_names": len(syms), "chunk_size": len(chunk)}
    with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
        rep["1_week_all"] = ask(cl, h, start=a, end=b, limit=5, include_content="false")
        rep["2_week_aapl"] = ask(cl, h, start=a, end=b, limit=5, include_content="false", symbols="AAPL")
        rep["3_week_chunk40"] = ask(cl, h, start=a, end=b, limit=5, include_content="false", symbols=",".join(chunk))
        rep["4_week_single"] = {x: ask(cl, h, start=a, end=b, limit=5, include_content="false", symbols=x) for x in chunk[:5]}
        rep["5_batch45_first_request"] = ask(cl, h, start=B45.SPEC["news"]["from"] + "T00:00:00Z", end=B45.SPEC["news"]["to"] + "T23:59:59Z",
                                            sort="asc", limit=50, include_content="false", symbols=",".join(chunk))
        rep["5b_same_without_time_suffix"] = ask(cl, h, start=B45.SPEC["news"]["from"], end=B45.SPEC["news"]["to"], sort="asc", limit=50,
                                                include_content="false", symbols=",".join(chunk))
        rep["5c_same_without_symbols"] = ask(cl, h, start=B45.SPEC["news"]["from"] + "T00:00:00Z", end=B45.SPEC["news"]["to"] + "T23:59:59Z",
                                            sort="asc", limit=50, include_content="false")
    db = sqlite3.connect(data / "research" / "news" / "news.sqlite")
    rep["6_archive"] = db.execute("SELECT source, mode, COUNT(*), MIN(published), MAX(published) FROM items GROUP BY source, mode").fetchall()
    rep["6_progress_pool45"] = db.execute("SELECT COUNT(*) FROM progress WHERE key LIKE 'pool45:%'").fetchone()[0]
    (data / "research" / "news" / "probe.json").write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, default=str))


if __name__ == "__main__":
    main()
