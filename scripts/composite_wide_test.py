"""The composite score on a wide, moving pool (docs/29, "Composite score, wide pool"). Toluwani asked on Dec 3 2026
for a wider range of companies than today's S&P 500 survivors, not frozen at one date.

Registered before any run. The score, arms, timing and costs are those of scripts/composite_test.py. What changes:

  pool      every US common stock Alpaca lists on NYSE, NASDAQ or AMEX, active or no longer trading (tickers with a
            dot or dash, and five-letter tickers ending in W, R or U, are left out: classes, warrants, rights, units).
            At each month end a stock is eligible if it has 273 sessions of history, closed at $5 or more, and its
            median daily dollar volume over the last 20 sessions was $1 million or more. Stocks that listed later join
            once they qualify; stocks that later stopped trading count while they traded.
  prices    Alpaca daily bars (SIP, adjusted for splits and dividends) from 2018-06-01 to 2025-06-30.
  a stock that stops trading   earns nothing from its last bar and leaves at the next month end.
  records   scripts/edgar_facts.py records for every pool stock with an SEC ID. The SEC's ticker list covers only
            companies listed today, so a company that died usually has prices but no record and cannot be scored or
            sit in the benchmark. That bias remains; the run counts those names.
  sectors   ranks are inside ten broad groups built from each company's SIC code at the SEC (the map is in SPEC).
  window    scored from 2020-01-02 to 2025-06-30, about 66 months. The holdout (2025-07-01 on) is not read.
  benchmark the scored stocks of each month held equally (the same moving pool), and SPY.

Pass bars are the first run's, with the ledger's t bar over 77 trials plus these 2. Stated before the run: 66 months
cannot clear a t near 3.4 unless the Sharpe is near 1.5, so a fail on that bar alone is not evidence against the
score. The row to read is the long-only arm against the equal-weight pool.

  cd ~/abg-next && .venv/bin/python scripts/composite_wide_test.py prepare    # downloads the pool's data; no result
  cd ~/abg-next && .venv/bin/python scripts/composite_wide_test.py run        # once; refuses the live data directory

Writes <data>/research/books/composite_wide_v1.json and a daily-return file per arm. Research, not advice.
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
SPEC = {**copy.deepcopy(C.SPEC), "book": "composite_wide_v1", "score_from": "2020-01-02", "bars_from": "2018-06-01",
        "bars_to": "2025-06-30", "exchanges": ["NYSE", "NASDAQ", "AMEX"], "min_price": 5.0, "min_dollar_volume": 1e6,
        "liquidity_window": 20, "sic_groups": SIC_GROUPS, "trials_before": 77}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered(doc: Path | None = None) -> str | None:
    doc = doc or DOC
    if not doc.exists():
        return None
    m = re.search(r"Composite wide fingerprint: `([0-9a-f]{16})`", doc.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def common_stock(a: dict, exchanges: list | None = None) -> bool:
    """An Alpaca asset row that looks like one US common stock on a main exchange."""
    sym = str(a.get("symbol") or "")
    if a.get("class") != "us_equity" or a.get("exchange") not in (exchanges or SPEC["exchanges"]):
        return False
    if not sym.isalpha() or not 1 <= len(sym) <= 5:
        return False
    return not (len(sym) == 5 and sym[-1] in "WRU")


def eligible(close: pd.DataFrame, volume: pd.DataFrame, sp: dict | None = None) -> pd.DataFrame:
    """True where a stock passes the price and dollar-volume floor on that day, using only bars up to that day."""
    sp = sp or SPEC
    dv = (close * volume).rolling(sp["liquidity_window"], min_periods=sp["liquidity_window"]).median()
    return (close >= sp["min_price"]) & (dv >= sp["min_dollar_volume"])


def sic_group(sic, groups: list | None = None) -> str | None:
    try:
        n = int(sic)
    except (TypeError, ValueError):
        return None
    for lo, hi, name in groups or SIC_GROUPS:
        if lo <= n <= hi:
            return name
    return "other"


def add_bars(j: dict, close: dict, volume: dict) -> int:
    """Fold one page of Alpaca multi-symbol daily bars into {symbol: {day: value}} maps. Returns bars added."""
    n = 0
    for sym, rows in ((j or {}).get("bars") or {}).items():
        for r in rows or []:
            if r.get("t") and r.get("c") is not None:
                close.setdefault(sym, {})[r["t"][:10]] = float(r["c"])
                volume.setdefault(sym, {})[r["t"][:10]] = float(r.get("v") or 0.0)
                n += 1
    return n


def prepare(s, data: Path) -> dict:
    """Download the pool: asset list, daily bars, SEC records and SIC groups. Writes <data>/research/wide/."""
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    from edgar_facts import annual_records
    out = data / "research" / "wide"
    (out / "edgar").mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    t0, rep = time.time(), {}
    with httpx.Client(timeout=120.0, follow_redirects=True) as cl:
        assets = []
        for status in ("active", "inactive"):
            r = cl.get("https://paper-api.alpaca.markets/v2/assets", params={"status": status, "asset_class": "us_equity"}, headers=ah)
            if r.status_code != 200:
                sys.exit(f"alpaca assets HTTP {r.status_code}")
            rows = [a for a in r.json() if common_stock(a)]
            rep[f"assets_{status}"] = len(rows)
            assets += [{"symbol": a["symbol"], "status": status, "exchange": a.get("exchange"), "name": a.get("name")} for a in rows]
        syms = sorted({a["symbol"] for a in assets})
        cf, vf = out / "close.pkl", out / "volume.pkl"
        if not cf.exists():
            close, volume, calls, bad = {}, {}, 0, 0
            for i in range(0, len(syms), 100):
                token = None
                while True:
                    time.sleep(0.35)
                    p = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day", "start": SPEC["bars_from"], "end": SPEC["bars_to"],
                         "adjustment": "all", "feed": "sip", "limit": 10000}
                    r = cl.get("https://data.alpaca.markets/v2/stocks/bars", params={**p, **({"page_token": token} if token else {})}, headers=ah)
                    calls += 1
                    if r.status_code == 429:
                        time.sleep(30)
                        continue
                    if r.status_code != 200:
                        bad += 1
                        break
                    j = r.json()
                    add_bars(j, close, volume)
                    token = j.get("next_page_token")
                    if not token:
                        break
                if (i // 100 + 1) % 10 == 0:
                    print(json.dumps({"bars_symbols": min(i + 100, len(syms)), "of": len(syms), "calls": calls, "failed_batches": bad,
                                      "seconds": round(time.time() - t0)}), flush=True)
            C_ = pd.DataFrame(close).sort_index()
            C_.index = pd.to_datetime(C_.index)
            V_ = pd.DataFrame(volume).sort_index()
            V_.index = pd.to_datetime(V_.index)
            C_.to_pickle(cf)
            V_.reindex_like(C_).to_pickle(vf)
            rep.update({"bar_calls": calls, "failed_batches": bad})
        close, volume = pd.read_pickle(cf), pd.read_pickle(vf)
        ok = eligible(close, volume)
        ever = sorted(ok.columns[ok.any()])
        status_of = {a["symbol"]: a["status"] for a in assets}
        rep.update({"symbols_with_bars": int(close.shape[1]), "ever_eligible": len(ever),
                    "ever_eligible_no_longer_trading": sum(1 for x in ever if status_of.get(x) == "inactive")})
        cik = {str(v["ticker"]).upper(): int(v["cik_str"]) for v in cl.get("https://www.sec.gov/files/company_tickers.json", headers=sh).json().values()}
        gf = out / "_groups.json"
        groups = json.loads(gf.read_text()) if gf.exists() else {}
        no_id, failed = [], 0
        for i, sym in enumerate(ever):
            c = cik.get(sym)
            if c is None:
                no_id.append(sym)
                continue
            f = out / "edgar" / f"{sym}.json"
            try:
                if sym not in groups:
                    time.sleep(0.12)
                    groups[sym] = sic_group(cl.get(f"https://data.sec.gov/submissions/CIK{c:010d}.json", headers=sh).json().get("sic"))
                if not f.exists():
                    time.sleep(0.12)
                    r = cl.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{c:010d}.json", headers=sh)
                    f.write_text(json.dumps({"symbol": sym, "cik": c, "years": annual_records(r.json()) if r.status_code == 200 else []}))
            except Exception:
                failed += 1
            if (i + 1) % 200 == 0:
                gf.write_text(json.dumps(groups))
                print(json.dumps({"sec_names": i + 1, "of": len(ever), "no_sec_id": len(no_id), "failed": failed, "seconds": round(time.time() - t0)}), flush=True)
        gf.write_text(json.dumps(groups))
        (out / "_pool.json").write_text(json.dumps({"assets": assets, "ever_eligible": ever, "no_sec_id": no_id}))
        rep.update({"no_sec_id": len(no_id), "no_sec_id_no_longer_trading": sum(1 for x in no_id if status_of.get(x) == "inactive"),
                    "sec_failed": failed, "with_group": sum(1 for v in groups.values() if v), "seconds": round(time.time() - t0)})
    return rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "prepare", "run"):
        sys.exit("usage: python scripts/composite_wide_test.py fingerprint | prepare | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"book": SPEC["book"], "fingerprint": fingerprint(), "registered": registered(), "t_bar": C.t_bar(SPEC)}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Composite wide fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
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
    wide = data / "research" / "wide"
    if not (wide / "_pool.json").exists():
        sys.exit("run `prepare` first")
    meta = json.loads((wide / "_pool.json").read_text())
    cut = pd.Timestamp(SPEC["holdout_from"])
    close, volume = pd.read_pickle(wide / "close.pkl"), pd.read_pickle(wide / "volume.pkl")
    close, volume = close[close.index < cut][meta["ever_eligible"]], volume[volume.index < cut][meta["ever_eligible"]]
    ok = eligible(close, volume)
    records = C.load_records(wide / "edgar", list(close.columns))
    groups = {k: v for k, v in json.loads((wide / "_groups.json").read_text()).items() if v}
    tf = folder / "etf_trend_v1_long_short.csv"
    trend = pd.read_csv(tf, index_col=0, parse_dates=True)["ret"] if tf.exists() else None
    store = BarStore.from_settings(s)
    res = C.study(close, store.frame("SPY")["close"], records, groups, tbill(data / "research" / "dtb3.csv"), trend, sp=SPEC, eligible=ok)
    res["fingerprint"] = fingerprint()
    stopped = sorted(c for c in close.columns if close[c].last_valid_index() < close.index[-1] - pd.Timedelta(days=10))
    res["pool"] = {"ever_eligible": int(close.shape[1]), "with_records": int(sum(1 for v in records.values() if v)), "no_sec_id": len(meta["no_sec_id"]),
                   "stopped_trading_before_end": len(stopped), "stopped_with_records": int(sum(1 for x in stopped if records.get(x)))}
    series = res.pop("series")
    folder.mkdir(parents=True, exist_ok=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for arm, ser in series.items():
        ser.rename("ret").to_csv(folder / f"{SPEC['book']}_{arm}.csv", header=True)
    keep = ("verdict", "passed", "checks", "full", "universe", "spy", "halves_sharpe", "corr_monthly", "excess_pa", "t_over_universe",
            "t_over_tbills", "months", "turnover_per_year", "avg_hedge")
    print(json.dumps({"pool": res["pool"], "names_scored": res["names_scored"], "sectors_known": res["sectors_known"], "t_bar": res["t_bar"],
                      "found": res["found"], **{k: {x: v.get(x) for x in keep if x in v} for k, v in res["arms"].items()}}, default=str))
    from sharpe_windows import as_text
    for arm, v in res["arms"].items():
        if v.get("windows"):
            print(f"\n{arm}: Sharpe by window (reporting only)\n" + as_text({arm: v["windows"]["book"], "pool, equal weight": v["windows"]["universe"],
                                                                               "SPY": v["windows"]["spy"]}))


if __name__ == "__main__":
    main()
