"""Daily archive of free short-borrow data (Toluwani's yes, Dec 8 2026; report only, no trading use yet).

Saves, once per day, under <data>/research/borrow/YYYY-MM-DD/:
  ibkr_usa.txt        Interactive Brokers' public short-stock file (ftp2.interactivebrokers.com, user "shortstock",
                      blank password, usa.txt): symbol, currency, name, contract id, ISIN, rebate rate, fee rate,
                      shares available. Saved as served.
  alpaca_assets.json  Alpaca paper API active US equities: symbol -> [tradable, shortable, easy_to_borrow].
Fee history starts the first day this runs: it is not point in time for anything before that. Called at the end of the
nightly paper_track run (never blocks it) or by hand:  .venv/bin/python scripts/borrow_archive.py run | selftest
"""
from __future__ import annotations

import ftplib
import io
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
IBKR = {"host": "ftp2.interactivebrokers.com", "user": "shortstock", "file": "usa.txt"}


def parse_ibkr(text: str) -> dict:
    """Counts from the IBKR file: rows, rows with a fee, fee median (rows are '|' separated after a #SYM header)."""
    head, fees = None, []
    rows = 0
    for ln in text.splitlines():
        p = ln.split("|")
        if ln.startswith("#SYM"):
            head = [h.strip("#").lower() for h in p]
            continue
        if head is None or ln.startswith("#") or len(p) < len(head) - 1:
            continue
        rows += 1
        try:
            fees.append(float(p[head.index("feerate")]))
        except (ValueError, IndexError):
            pass
    fees.sort()
    return {"rows": rows, "with_fee": len(fees), "fee_median_pct": fees[len(fees) // 2] if fees else None}


def archive(s, data: Path, today: str | None = None) -> dict:
    today = today or datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    out = data / "research" / "borrow" / today
    out.mkdir(parents=True, exist_ok=True)
    rep: dict = {"day": today}
    f = out / "ibkr_usa.txt"
    if not f.exists():
        try:
            buf = io.BytesIO()
            with ftplib.FTP(IBKR["host"], timeout=60) as ftp:
                ftp.login(IBKR["user"], "")
                ftp.retrbinary(f"RETR {IBKR['file']}", buf.write)
            f.write_bytes(buf.getvalue())
        except Exception as e:  # noqa: BLE001
            rep["ibkr"] = f"failed ({type(e).__name__})"
    if f.exists():
        rep["ibkr"] = parse_ibkr(f.read_text(errors="replace"))
    a = out / "alpaca_assets.json"
    if not a.exists():
        try:
            import httpx
            ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
            r = httpx.get("https://paper-api.alpaca.markets/v2/assets", params={"status": "active", "asset_class": "us_equity"},
                          headers=ah, timeout=120.0)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            a.write_text(json.dumps({x["symbol"]: [bool(x.get("tradable")), bool(x.get("shortable")), bool(x.get("easy_to_borrow"))]
                                     for x in r.json()}))
        except Exception as e:  # noqa: BLE001
            rep["alpaca"] = f"failed ({type(e).__name__}: {str(e)[:80]})"
    if a.exists():
        d = json.loads(a.read_text())
        rep["alpaca"] = {"names": len(d), "shortable": sum(v[1] for v in d.values()), "easy_to_borrow": sum(v[2] for v in d.values())}
    return rep


def selftest() -> None:
    txt = "#BOF|2026.12.08|10:00:00\n#SYM|CUR|NAME|CON|ISIN|REBATERATE|FEERATE|AVAILABLE|\nAAA|USD|A INC|1|US1|3.1|0.25|1000000|\n" \
          "BBB|USD|B INC|2|US2|-20|24.0|>10000000|\nCCC|USD|C INC|3|US3|1|1.5|500|\n#EOF|3\n"
    r = parse_ibkr(txt)
    assert r == {"rows": 3, "with_fee": 3, "fee_median_pct": 1.5}, r
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("run", "selftest"):
        sys.exit("usage: python scripts/borrow_archive.py run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    print(json.dumps({"borrow_archive": archive(s, Path(s.data_dir).expanduser().resolve())}))


if __name__ == "__main__":
    main()
