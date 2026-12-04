"""Clean wide stock pool (docs/30 change 6; Toluwani Dec 4 2026 10:20 AM ET: "what can we do to fix this?"). Data step
only: no returns are scored here and nothing counts as a trial.

The wide pool (scripts/composite_wide_test.py, stock batches 4 and 6) took every Alpaca us_equity ticker on NYSE,
NASDAQ or AMEX, so it held funds, ETFs and leveraged/inverse products (TQQQ, NVDL, MSTX...), and a stock that stopped
trading simply earned nothing after its last bar. This builds a clean copy:

  companies only   a name is removed when (a) its Alpaca name reads as a fund product (ETF, ETN, fund, index,
                   leveraged, inverse, issuer brands such as iShares, ProShares, Direxion, YieldMax, QQQ ...; or not common stock:
                   preferreds, debentures, notes, a coupon "%", units, royalty trusts; ADRs stay), or (b) it has
                   an SEC ID and its SEC industry code is a fund, commodity pool or blank-check shell (6221, 6722,
                   6726, 6770), or (c) it has an SEC ID but no industry code (operating companies carry one; trusts and
                   funds usually do not). Names with no SEC ID (most companies that died) stay if their name passes,
                   flagged "unverified".
  delisting loss   a name whose bars stop more than 10 days before the data ends gets one more bar on the next session:
                   -30% (Shumway 1997's average for performance delistings) when its last close was under $5 or at
                   least 50% below its 252-session high, else 0% (taken as a merger or move at the last price). Flagged.
  history          the 2016-01-01 to 2018-05-31 bars batch 6 fetched are joined to the wide bars (2018-06-01 to
                   2025-06-30); Alpaca's SIP bars start in 2016, so the pool cannot go earlier on this data.

  cd ~/abg-next && .venv/bin/python scripts/clean_pool.py build
Writes <data>/research/wide_clean/: close.pkl, volume.pkl (2016-01 to 2025-06-30), _pool.json, _groups.json,
removed.csv (every name taken out and why), delist.csv, sic.json, summary.json. Research, not advice.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

RULE = {
    "fund_name": r"\b(etfs?|etns?|funds?|index|indexes|ishares|proshares|direxion|spdr|vaneck|wisdomtree|graniteshares|"
                 r"yieldmax|roundhill|defiance|tuttle|t-rex|tidal|leveraged?|inverse|ultrapro|ultrashort|2x|3x|-1x|-2x|-3x|"
                 r"bull|bear|daily target|portfolio|exchange traded|notes due|ipath|microsectors|qqq|trust,? series)\b",
    "not_common": r"\b(preferred|interest in a share|cumulative|debentures?|senior notes|subordinated|units of beneficial interest|"
                  r"royalty trust)\b|\d+(\.\d+)?\s*%",
    "fund_sic": [6221, 6722, 6726, 6770], "no_sic_with_cik": "remove",
    "delist": {"gap_days": 10, "loss": -0.30, "low_price": 5.0, "drawdown": -0.50, "high_window": 252},
    "eligible": {"min_price": 5.0, "min_dollar_volume": 1e6, "window": 20},
    "end": "2025-06-30",
}


def fund_name(name: str) -> bool:
    return bool(re.search(RULE["fund_name"], str(name or "").lower()))


def not_common(name: str) -> bool:
    return bool(re.search(RULE["not_common"], str(name or "").lower()))


def matched(name: str) -> str | None:
    n = str(name or "").lower()
    for k in ("fund_name", "not_common"):
        m = re.search(RULE[k], n)
        if m:
            return m.group(0).strip()
    return None


def classify(sym: str, name: str, cik: int | None, sic) -> tuple[bool, str]:
    """(keep, reason)."""
    if fund_name(name):
        return False, "fund-like name"
    if not_common(name):
        return False, "preferred, debt, unit or royalty trust (not common stock)"
    if cik is None:
        return True, "kept, no SEC ID (unverified)"
    try:
        s = int(sic)
    except (TypeError, ValueError):
        return False, "SEC ID but no industry code (fund or trust)"
    if s in RULE["fund_sic"]:
        return False, f"SEC industry code {s} (fund, commodity pool or shell)"
    return True, "kept, SEC company"


def delist_bars(C: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Add the delisting bar to every name that stopped trading before the data ends."""
    d = RULE["delist"]
    idx = C.index
    end = idx[-1]
    rows = []
    C = C.copy()
    for s in C.columns:
        lv = C[s].last_valid_index()
        if lv is None or lv >= end - pd.Timedelta(days=d["gap_days"]):
            continue
        i = idx.get_loc(lv)
        if i + 1 >= len(idx):
            continue
        last = float(C[s].iloc[i])
        hi = float(C[s].iloc[max(0, i - d["high_window"] + 1):i + 1].max())
        perf = last < d["low_price"] or (hi > 0 and last / hi - 1 <= d["drawdown"])
        r = d["loss"] if perf else 0.0
        if r != 0.0:
            C.iloc[i + 1, C.columns.get_loc(s)] = last * (1 + r)
        rows.append({"symbol": s, "last_bar": str(lv.date()), "last_close": round(last, 4), "high_252": round(hi, 4),
                     "performance_delist": bool(perf), "delist_return": r})
    return C, rows


def build(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    from composite_wide_test import sic_group
    wide, extra, out = data / "research" / "wide", data / "research" / "stock6", data / "research" / "wide_clean"
    out.mkdir(parents=True, exist_ok=True)
    meta = json.loads((wide / "_pool.json").read_text())
    names = {a["symbol"]: a.get("name") for a in meta["assets"]}
    status = {a["symbol"]: a.get("status") for a in meta["assets"]}
    Cw, Vw = pd.read_pickle(wide / "close.pkl"), pd.read_pickle(wide / "volume.pkl")
    if (extra / "close_extra.pkl").exists():
        Cx, Vx = pd.read_pickle(extra / "close_extra.pkl"), pd.read_pickle(extra / "volume_extra.pkl")
        join = Cw.index[0]
        C = pd.concat([Cx[Cx.index < join], Cw]).sort_index()
        V = pd.concat([Vx[Vx.index < join], Vw]).sort_index().reindex_like(C)
    else:
        C, V = Cw, Vw.reindex_like(Cw)
    C, V = C[C.index <= RULE["end"]], V[V.index <= RULE["end"]]
    e = RULE["eligible"]
    dv = (C * V).rolling(e["window"], min_periods=e["window"]).median()
    ok = (C >= e["min_price"]) & (dv >= e["min_dollar_volume"])
    ever = sorted(ok.columns[ok.any()])
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    sf = out / "sic.json"
    sic = json.loads(sf.read_text()) if sf.exists() else {}
    t0, failed = time.time(), 0
    with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
        cik = {str(v["ticker"]).upper(): int(v["cik_str"]) for v in cl.get("https://www.sec.gov/files/company_tickers.json", headers=sh).json().values()}
        for i, sym in enumerate(ever):
            c = cik.get(sym)
            if c is None or sym in sic:
                continue
            try:
                time.sleep(0.12)
                j = cl.get(f"https://data.sec.gov/submissions/CIK{c:010d}.json", headers=sh).json()
                sic[sym] = {"cik": c, "sic": j.get("sic") or None, "sec_name": j.get("name"), "entity": j.get("entityType")}
            except Exception:
                failed += 1
            if (i + 1) % 500 == 0:
                sf.write_text(json.dumps(sic))
                print(json.dumps({"sec": i + 1, "of": len(ever), "failed": failed, "seconds": round(time.time() - t0)}), flush=True)
    sf.write_text(json.dumps(sic))
    removed, kept, unverified = [], [], 0
    for sym in ever:
        info = sic.get(sym) or {}
        c = cik.get(sym)
        if c is not None and not info:
            removed.append({"symbol": sym, "name": names.get(sym), "reason": "SEC lookup failed (left out)", "status": status.get(sym)})
            continue
        keep, why = classify(sym, names.get(sym), c, info.get("sic"))
        if keep:
            kept.append(sym)
            unverified += "unverified" in why
        else:
            removed.append({"symbol": sym, "name": names.get(sym), "reason": why, "match": matched(names.get(sym)), "sic": info.get("sic"),
                            "status": status.get(sym)})
    Ck, Vk = C[kept], V[kept]
    Ck, drows = delist_bars(Ck)
    Ck.to_pickle(out / "close.pkl")
    Vk.reindex_like(Ck).to_pickle(out / "volume.pkl")
    pd.DataFrame(removed).to_csv(out / "removed.csv", index=False)
    pd.DataFrame(drows).to_csv(out / "delist.csv", index=False)
    groups = {k: sic_group(v.get("sic")) for k, v in sic.items() if k in kept and v.get("sic")}
    old_groups = json.loads((wide / "_groups.json").read_text()) if (wide / "_groups.json").exists() else {}
    groups = {**{k: v for k, v in old_groups.items() if k in kept and v}, **{k: v for k, v in groups.items() if v}}
    (out / "_groups.json").write_text(json.dumps(groups))
    no_id = [x for x in kept if cik.get(x) is None]
    (out / "_pool.json").write_text(json.dumps({"assets": [a for a in meta["assets"] if a["symbol"] in set(kept)], "ever_eligible": kept,
                                                "no_sec_id": no_id, "rule": RULE}))
    rr = pd.Series([r["reason"].split(" (")[0] if r["reason"].startswith("SEC industry") else r["reason"] for r in removed]).value_counts().to_dict()
    perf = sum(r["performance_delist"] for r in drows)
    summary = {"bars_from": str(C.index[0].date()), "bars_to": str(C.index[-1].date()), "symbols_with_bars": int(C.shape[1]),
               "ever_eligible_before": len(ever), "kept": len(kept), "removed": len(removed), "removed_by_reason": rr,
               "kept_unverified_no_sec_id": unverified,
               "removed_by_pattern": pd.Series([re.sub(r"\d+(\.\d+)?\s*%", "coupon %", r["match"]) for r in removed if r.get("match")],
                                               dtype=object).value_counts().to_dict(), "stopped_before_end": len(drows), "performance_delists_minus_30pct": perf,
               "other_delists_0pct": len(drows) - perf, "sec_failed": failed, "examples_removed": [r["symbol"] for r in removed[:40]],
               "known_names_check": {x: ("kept" if x in set(kept) else "removed" if x in {r["symbol"] for r in removed} else "not eligible")
                                     for x in ("TQQQ", "SQQQ", "NVDL", "MSTX", "MUU", "SPY", "QQQ", "GLD", "AAPL", "MSFT", "O", "NTRS", "IVZ", "IVR", "TSM", "BABA", "MARPS", "ACGLN", "AFGB")},
               "seconds": round(time.time() - t0)}
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    return summary


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] != ["build"]:
        sys.exit("usage: python scripts/clean_pool.py build")
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    print(json.dumps(build(s, data), indent=1))


if __name__ == "__main__":
    main()
