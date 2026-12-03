"""Time the dashboard's API routes on a running server (Phase 4). Read-only: GET requests only.

    cd ~/abg-next && .venv/bin/python scripts/route_timing.py                 # the test site, port 8001
    .venv/bin/python scripts/route_timing.py --base http://127.0.0.1:8001 --runs 3

The admin token is read from the .env next to this checkout and sent only in the Authorization header; it is
never printed. Each route is called once cold (the first call after a restart or a data change) and then
``--runs`` more times warm. Routes over one second warm are flagged.
"""
from __future__ import annotations

import argparse
import statistics
import time
import urllib.error
import urllib.request
from pathlib import Path

ROUTES = ["/api/stocks/desk", "/api/stocks/watchlist", "/api/stocks/pitches", "/api/stocks/scorecard",
          "/api/stocks/explore?limit=12&only=eligible", "/api/stocks/strategy", "/api/stocks/research",
          "/api/stocks/news", "/api/stocks/newsfeed", "/api/stocks/portfolio", "/api/stocks/settings",
          "/api/stocks/glossary", "/api/stocks/live"]


def token(env: Path) -> str | None:
    try:
        for line in env.read_text().splitlines():
            if line.startswith("ABG_ADMIN_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    except OSError:
        return None
    return None


def hit(base: str, path: str, tok: str | None, timeout: float) -> tuple[float, int, int]:
    req = urllib.request.Request(base.rstrip("/") + path)
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            n = len(r.read())
            code = r.status
    except urllib.error.HTTPError as e:
        n, code = 0, e.code
    except Exception:
        n, code = 0, -1
    return (time.perf_counter() - t0) * 1000, code, n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8001")
    ap.add_argument("--env", default=str(Path(__file__).resolve().parents[1] / ".env"))
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--name", default="NVDA", help="also time one Explore name card")
    a = ap.parse_args()
    tok = token(Path(a.env).expanduser())
    routes = ROUTES + ([f"/api/stocks/name/{a.name}"] if a.name else [])
    print(f"base {a.base} | token {'found' if tok else 'not found (public routes only)'} | warm runs {a.runs}")
    print(f"{'route':48} {'cold ms':>9} {'warm ms':>9} {'status':>6} {'KB':>8}  flag")
    for p in routes:
        cold, code, n = hit(a.base, p, tok, a.timeout)
        warm = [hit(a.base, p, tok, a.timeout)[0] for _ in range(max(0, a.runs))]
        w = statistics.median(warm) if warm else cold
        flag = "SLOW" if w > 1000 else ("slow cold" if cold > 1000 else "")
        print(f"{p[:48]:48} {cold:9.0f} {w:9.0f} {code:6d} {n / 1024:8.1f}  {flag}")


if __name__ == "__main__":
    main()
