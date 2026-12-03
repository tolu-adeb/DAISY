"""The composite score on a frozen 2020 pool (docs/29, "Composite score, 2020 pool"). Toluwani asked on Dec 3 2026
for a pool of all the companies that were in the index at the start of 2020, not only today's survivors.

Registered before any run. The score, arms, timing and costs are those of scripts/composite_test.py. What changes:

  pool      every S&P 500 member on 2020-01-02, from the dated membership history (fja05680/sp500, renames merged),
            held fixed. Names dropped from the index later stay in the pool for as long as they trade.
  prices    the store's bars; for a pool name the store does not hold, Alpaca daily bars (SIP, adjusted) from
            2018-06-01. A name with no prices from either is counted and left out: that is the bias that remains
            (free feeds rarely carry companies that were bought out or went bankrupt).
  a name that stops trading   earns nothing from its last bar and leaves at the next month end.
  records   scripts/edgar_facts.py records, fetched for the pool names that have an SEC ID today.
  sectors   ranks are inside ten broad groups built from each company's SIC code at the SEC (the map is in SPEC).
            This repairs the first run, where no sector list was stored and ranks fell back to the whole universe.
  window    scored from 2020-01-02 to 2025-06-30, about 66 months. The holdout (2025-07-01 on) is not read.

Pass bars are the first run's, with the ledger's t bar over 77 trials plus these 2. Stated before the run: 66 months
cannot clear a t of about 3.4 unless the Sharpe is near 1.5, so a fail on that bar alone is not evidence against
the score, and the row to read is the long-only arm against the equal-weight pool.

  cd ~/abg-next && .venv/bin/python scripts/composite_pool_test.py prepare    # fetches the pool's data; no result
  cd ~/abg-next && .venv/bin/python scripts/composite_pool_test.py run        # once; refuses the live data directory

Writes <data>/research/books/composite_pool2020_v1.json and a daily-return file per arm. Research, not advice.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import composite_test as C  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
# SIC code ranges -> ten broad groups (first match wins)
SIC_GROUPS = [[1000, 1499, "energy and mining"], [2900, 2999, "energy and mining"], [4900, 4999, "utilities"],
              [6500, 6599, "real estate"], [6798, 6798, "real estate"], [6000, 6799, "financials"],
              [2830, 2839, "health care"], [3840, 3859, "health care"], [8000, 8099, "health care"],
              [3570, 3579, "technology"], [3660, 3679, "technology"], [7370, 7379, "technology"],
              [4800, 4899, "communications"], [2000, 2199, "consumer staples"], [5400, 5499, "consumer staples"],
              [5000, 5999, "consumer"], [7000, 7999, "consumer"], [1500, 3999, "industrials and materials"],
              [4000, 4799, "industrials and materials"]]
SPEC = {**copy.deepcopy(C.SPEC), "book": "composite_pool2020_v1", "pool_day": "2020-01-02", "score_from": "2020-01-02",
        "extra_bars_from": "2018-06-01", "sic_groups": SIC_GROUPS, "trials_before": 77}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered(doc: Path | None = None) -> str | None:
    doc = doc or DOC
    if not doc.exists():
        return None
    m = re.search(r"Composite pool fingerprint: `([0-9a-f]{16})`", doc.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def pool_on(rows: list[tuple], day: str) -> list[str]:
    """Members on ``day`` from (symbol, start, end or None) stints; the end day itself is no longer a member."""
    return sorted({s for s, a, b in rows if a <= day and (b is None or b > day)})


def sic_group(sic, groups: list | None = None) -> str | None:
    try:
        n = int(sic)
    except (TypeError, ValueError):
        return None
    for lo, hi, name in groups or SIC_GROUPS:
        if lo <= n <= hi:
            return name
    return "other"


def bars_frame(j: dict) -> pd.Series:
    """Alpaca daily bars JSON -> closes by day."""
    rows = (j or {}).get("bars") or []
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series({pd.Timestamp(r["t"][:10]): float(r["c"]) for r in rows if r.get("t") and r.get("c") is not None})
    return s.sort_index()


def prepare(s, data: Path) -> dict:
    """Fetch what the pool needs and write <data>/research/edgar/pool2020/: members, SIC groups, extra closes."""
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    from abg.stocks.index_sources import SP500_HISTORY_URL, parse_history
    from abg.stocks.store import BarStore
    from edgar_facts import annual_records
    out = data / "research" / "edgar" / "pool2020"
    out.mkdir(parents=True, exist_ok=True)
    rec_dir = data / "research" / "edgar"
    store = BarStore.from_settings(s)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    t0 = time.time()
    with httpx.Client(timeout=90.0, follow_redirects=True) as cl:
        hist = parse_history(cl.get(SP500_HISTORY_URL).text, "sp500")
        pool = pool_on(hist.membership_rows(), SPEC["pool_day"])
        cik = {str(v["ticker"]).upper(): int(v["cik_str"]) for v in cl.get("https://www.sec.gov/files/company_tickers.json", headers=sh).json().values()}
        groups, no_id, rec_new, bars_new, no_bars = {}, [], 0, 0, []
        for i, sym in enumerate(pool):
            c = cik.get(sym) or cik.get(sym.replace("-", ".")) or cik.get(sym.replace(".", "-"))
            if c is None:
                no_id.append(sym)
            else:
                try:
                    time.sleep(0.15)
                    groups[sym] = sic_group(cl.get(f"https://data.sec.gov/submissions/CIK{c:010d}.json", headers=sh).json().get("sic"))
                    f = rec_dir / f"{sym}.json"
                    if not f.exists():
                        time.sleep(0.15)
                        r = cl.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c:010d}.json", headers=sh)
                        if r.status_code == 200:
                            f.write_text(json.dumps({"symbol": sym, "cik": c, "years": annual_records(r.json())}))
                            rec_new += 1
                except Exception:
                    pass
            if not len(store.frame(sym)) and not (out / f"{sym}.csv").exists():
                try:
                    time.sleep(0.35)
                    closes, token = [], None
                    for _ in range(5):
                        p = {"timeframe": "1Day", "start": SPEC["extra_bars_from"], "end": "2025-06-30", "adjustment": "all", "feed": "sip", "limit": 10000}
                        r = cl.get(f"https://data.alpaca.markets/v2/stocks/{sym.replace('-', '.')}/bars", params={**p, **({"page_token": token} if token else {})}, headers=ah)
                        if r.status_code != 200:
                            break
                        closes.append(bars_frame(r.json()))
                        token = r.json().get("next_page_token")
                        if not token:
                            break
                    ser = pd.concat(closes) if closes else pd.Series(dtype=float)
                    if len(ser) > 30:
                        ser.rename("close").to_csv(out / f"{sym}.csv", header=True)
                        bars_new += 1
                    else:
                        no_bars.append(sym)
                except Exception:
                    no_bars.append(sym)
            if (i + 1) % 50 == 0:
                print(json.dumps({"done": i + 1, "of": len(pool), "seconds": round(time.time() - t0)}), flush=True)
    meta = {"pool_day": SPEC["pool_day"], "pool": pool, "groups": groups, "no_sec_id": no_id, "no_bars": no_bars}
    (out / "_pool.json").write_text(json.dumps(meta))
    return {"pool": len(pool), "in_store": sum(1 for x in pool if len(store.frame(x))), "bars_fetched": bars_new, "no_bars": len(no_bars),
            "no_bars_names": no_bars[:40], "no_sec_id": len(no_id), "records_fetched": rec_new, "groups": pd.Series(groups).value_counts().to_dict(),
            "seconds": round(time.time() - t0)}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "prepare", "run"):
        sys.exit("usage: python scripts/composite_pool_test.py fingerprint | prepare | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"book": SPEC["book"], "fingerprint": fingerprint(), "registered": registered(), "t_bar": C.t_bar(SPEC)}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Composite pool fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if argv[0] == "prepare":
        print(json.dumps(prepare(s, data)))
        return
    folder = data / "research" / "books"
    res_file = folder / f"{SPEC['book']}.json"
    if res_file.exists():
        sys.exit("this book already ran; a rerun would be a new trial. Register a new version instead")
    pdir = data / "research" / "edgar" / "pool2020"
    if not (pdir / "_pool.json").exists():
        sys.exit("run `prepare` first")
    meta = json.loads((pdir / "_pool.json").read_text())
    store = BarStore.from_settings(s)
    cut = SPEC["holdout_from"]
    frames, missing = {}, []
    for x in meta["pool"]:
        f = store.frame(x)
        ser = f["close"] if len(f) else (pd.read_csv(pdir / f"{x}.csv", index_col=0, parse_dates=True)["close"] if (pdir / f"{x}.csv").exists() else None)
        if ser is None or not len(ser):
            missing.append(x)
            continue
        frames[x] = ser[ser.index < cut]
    close = pd.DataFrame(frames)
    records = C.load_records(data / "research" / "edgar", list(frames))
    tf = folder / "etf_trend_v1_long_short.csv"
    trend = pd.read_csv(tf, index_col=0, parse_dates=True)["ret"] if tf.exists() else None
    res = C.study(close, store.frame("SPY")["close"], records, {k: v for k, v in meta["groups"].items() if v},
                  tbill(data / "research" / "dtb3.csv"), trend, sp=SPEC)
    res["fingerprint"] = fingerprint()
    res["pool"] = {"members": len(meta["pool"]), "with_prices": len(frames), "no_prices": missing, "with_records": len(records),
                   "stopped_trading_before_end": sorted(c for c in close.columns if close[c].last_valid_index() < close.index[-1] - pd.Timedelta(days=10))}
    series = res.pop("series")
    folder.mkdir(parents=True, exist_ok=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for arm, ser in series.items():
        ser.rename("ret").to_csv(folder / f"{SPEC['book']}_{arm}.csv", header=True)
    keep = ("verdict", "passed", "checks", "full", "universe", "spy", "halves_sharpe", "corr_monthly", "excess_pa", "t_over_universe",
            "t_over_tbills", "months", "turnover_per_year", "avg_hedge")
    print(json.dumps({"pool": {**res["pool"], "no_prices": len(missing), "stopped_trading_before_end": len(res["pool"]["stopped_trading_before_end"])},
                      "names_scored": res["names_scored"], "sectors_known": res["sectors_known"], "t_bar": res["t_bar"], "found": res["found"],
                      **{k: {x: v.get(x) for x in keep if x in v} for k, v in res["arms"].items()}}, default=str))


if __name__ == "__main__":
    main()
