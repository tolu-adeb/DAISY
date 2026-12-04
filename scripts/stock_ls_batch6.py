"""Stock long-short batch 6 (docs/29, "Stock long-short batch 6"): batch 4's two near-miss stock books, unchanged, on
a longer survivor-free pool (2016 on instead of mid-2018), plus the five-book blend over the longer window.
Registered before it runs. Needs batches 3, 4 and 5 run (ETF bars, the wide pool's bars, their daily returns).

  resid_rev_weekly_x   batch 4's resid_rev_weekly, rule unchanged, scored from early 2017
  resid_mom_monthly_x  batch 4's resid_mom_monthly, rule unchanged, scored from early 2017
  blend_v6             SPY + tlt_month_end + rebal_flow_ls + the two books above, batch 3's blend rule, scored once all
                       five are live (about 2018 on)

New data: Alpaca daily bars 2016-01-01 to 2018-05-31 for every US common stock Alpaca lists (active or not, the
wide pool's filter), joined to the wide pool's bars from 2018-06-01. The months before 2019-08 were never scored by
batch 4, so each book also reports that fresh segment on its own: it is the confirmation test.

Pool rule, sector match, costs, accounting and bars are batch 4's and batch 3's. Bars from 2025-07-01 are never read.

  cd ~/abg-next && .venv/bin/python scripts/stock_ls_batch6.py fingerprint
  cd ~/abg-next && .venv/bin/python scripts/stock_ls_batch6.py run

Writes <data>/research/books/stock_batch6.json and stock6_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import stock_ls_batch as S4  # noqa: E402
from etf_books_batch import SECTORS, blend, drift_book, stats, yearly  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "stock_batch6", "holdout_from": "2025-07-01", "extra_bars": ["2016-01-01", "2018-05-31"],
    "books_from_batch4": {"resid_rev_weekly_x": "resid_rev_weekly", "resid_mom_monthly_x": "resid_mom_monthly"},
    "batch4_spec": {k: S4.SPEC[k] for k in ("pool_n", "min_price", "min_history", "dv_window", "beta_window", "bps", "borrow_pa", "spread_pa")},
    "batch4_books": {k: S4.SPEC["books"][k] for k in ("resid_rev_weekly", "resid_mom_monthly")},
    "fresh_before": "2019-08-01",
    "blend_books": ["SPY", "tlt_month_end", "rebal_flow_ls", "resid_rev_weekly_x", "resid_mom_monthly_x"],
    "prior_files": {"tlt_month_end": "etf3_book_tlt_month_end.csv", "rebal_flow_ls": "flow5_book_rebal_flow_ls.csv"},
    "blend": S4.SPEC["blend"],
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "blend_pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 103, "this_batch": 3, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Stock long-short batch 6 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    lg = (sp or SPEC)["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def study(C, V, E, spy, tbill_pa, prior: dict, sp: dict | None = None) -> dict:
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    C, V, E, spy = (x[x.index < cut] for x in (C, V, E, spy))
    rf = tbill_pa.reindex(C.index).ffill().fillna(0.0) / 252
    s4 = copy.deepcopy(S4.SPEC)
    s4["books"] = copy.deepcopy(sp["batch4_books"])
    tg, maps = S4.build_books(C, V, E, spy, s4)
    R = C[next(iter(tg.values())).columns].pct_change(fill_method=None)
    bps = {c: s4["bps"] for c in R.columns}
    books = {}
    for new, old in sp["books_from_batch4"].items():
        books[new] = drift_book(R, tg[old], rf, bps, {"default": s4["borrow_pa"]}, s4["spread_pa"], s4["books"][old]["lag"])["ret"]
    books = pd.DataFrame(books)
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar(sp)
    fresh = pd.Timestamp(sp["fresh_before"])
    out = {"batch": sp["batch"], "fingerprint": fingerprint(), "ledger_t_bar": bar, "trials_after": sp["ledger"]["before"] + sp["ledger"]["this_batch"],
           "pool_months": len(maps), "pool_names_ever": int(R.shape[1]), "first_pool_month": str(min(maps).date()) if maps else None,
           "books": {}, "blends": {}}
    for k in books.columns:
        st = stats(books[k], rf)
        c = sp["candidate"]
        ok = "note" not in st and st["sharpe"] >= c["sharpe"] and min(st["halves_sharpe"]) > 0 and st["t"] >= c["t"]
        r = books[k].dropna()
        out["books"][k] = {**st, "fresh_segment": stats(books[k][books.index < fresh], rf),
                           "corr_spy_daily": round(float(r.corr(spy_ret.reindex(r.index))), 3) if len(r) > 120 else None,
                           "candidate": bool(ok), "clears_ledger_bar": bool(ok and st["t"] >= bar), "years_ret": yearly(books[k])}
    allb = books.join(pd.DataFrame(prior).reindex(books.index)).join(spy_ret.rename("SPY"))
    out["corr_monthly"] = (((1 + allb).groupby(allb.index.to_period("M")).prod(min_count=1) - 1).corr().round(2)).to_dict()
    have = [c for c in sp["blend_books"] if c in allb.columns]
    x = allb[have]
    x = x[x.notna().all(axis=1).cumsum() > 0]
    bl = blend(x, rf, sp["blend"])["ret"]
    bl = bl[bl.index >= bl.dropna().index[0]] if bl.notna().any() else bl
    st = stats(bl, rf)
    p = sp["blend_pass"]
    checks = {} if "note" in st else {"sharpe": st["sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
                                      "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar}
    out["blends"]["blend_v6"] = {**st, "books": have, "missing": [c for c in sp["blend_books"] if c not in have], "checks": checks,
                                 "verdict": "passes" if checks and all(checks.values()) else "fails",
                                 "gap_to_goal": None if "note" in st else round(st["sharpe"] - p["sharpe"], 3), "years_ret": yearly(bl),
                                 "spy_same_window": stats(spy_ret.reindex(bl.dropna().index), rf)}
    series = {**{f"book_{k}": books[k] for k in books.columns}, "blend_v6": bl}
    try:
        from sharpe_windows import window_table
        out["sharpe_table"] = {k: window_table(v, rf, sp["holdout_from"]) for k, v in {"SPY": spy_ret, **series}.items()}
    except Exception as e:
        out["sharpe_table_error"] = repr(e)
    out["_series"] = series
    return out


def fetch_extra(s, sp: dict) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    import httpx
    from composite_wide_test import add_bars, common_stock
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    rep = {}
    close, volume, calls, bad = {}, {}, 0, 0
    with httpx.Client(timeout=120.0, follow_redirects=True) as cl:
        syms = set()
        for status in ("active", "inactive"):
            r = cl.get("https://paper-api.alpaca.markets/v2/assets", params={"status": status, "asset_class": "us_equity"}, headers=ah)
            if r.status_code != 200:
                sys.exit(f"alpaca assets HTTP {r.status_code}")
            rows = [a["symbol"] for a in r.json() if common_stock(a)]
            rep[f"assets_{status}"] = len(rows)
            syms |= set(rows)
        syms = sorted(syms)
        t0 = time.time()
        for i in range(0, len(syms), 100):
            token = None
            while True:
                time.sleep(0.35)
                p = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day", "start": sp["extra_bars"][0],
                     "end": sp["extra_bars"][1] + "T23:59:59Z", "adjustment": "all", "feed": "sip", "limit": 10000}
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
                print(json.dumps({"extra_bars_symbols": min(i + 100, len(syms)), "of": len(syms), "calls": calls,
                                  "failed_batches": bad, "seconds": round(time.time() - t0)}), flush=True)
    C, V = pd.DataFrame(close).sort_index(), pd.DataFrame(volume).sort_index()
    C.index, V.index = pd.to_datetime(C.index), pd.to_datetime(V.index)
    rep.update({"extra_calls": calls, "failed_batches": bad, "extra_symbols_with_bars": int(C.shape[1])})
    return C, V.reindex_like(C), rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/stock_ls_batch6.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Stock long-short batch 6 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    res_file = folder / f"{SPEC['batch']}.json"
    if res_file.exists():
        sys.exit("this batch already ran; a rerun would be a new trial. Register a new batch instead")
    wide = data / "research" / "wide"
    if not (wide / "close.pkl").exists() or not (data / "research" / "etf3" / "alp_close.pkl").exists():
        sys.exit("needs the wide pool's bars and batch 3's ETF bars first")
    cache = data / "research" / "stock6"
    cache.mkdir(parents=True, exist_ok=True)
    rep = {}
    if not (cache / "close_extra.pkl").exists():
        Cx, Vx, rep = fetch_extra(s, SPEC)
        Cx.to_pickle(cache / "close_extra.pkl")
        Vx.to_pickle(cache / "volume_extra.pkl")
        (cache / "fetch.json").write_text(json.dumps(rep))
    Cx, Vx = pd.read_pickle(cache / "close_extra.pkl"), pd.read_pickle(cache / "volume_extra.pkl")
    Cw, Vw = pd.read_pickle(wide / "close.pkl"), pd.read_pickle(wide / "volume.pkl")
    join = Cw.index[0]
    C = pd.concat([Cx[Cx.index < join], Cw]).sort_index()
    V = pd.concat([Vx[Vx.index < join], Vw]).sort_index().reindex_like(C)
    EC = pd.read_pickle(data / "research" / "etf3" / "alp_close.pkl")
    C, V = C[C.index >= EC.index[0]], V[V.index >= EC.index[0]]
    E = EC[SECTORS].reindex(C.index)
    spy = EC["SPY"].reindex(C.index)
    prior = {}
    for k, f in SPEC["prior_files"].items():
        if (folder / f).exists():
            prior[k] = pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"]
    res = study(C, V, E, spy, tbill(data / "research" / "dtb3.csv"), prior)
    series = res.pop("_series")
    res["data"] = {**rep, "join_day": str(join.date()), "symbols": int(C.shape[1])}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"stock6_{k}.csv", header=True)
    print("YEARS " + json.dumps({k: v["years_ret"] for k, v in {**res["books"], **res["blends"]}.items()}))
    print("CORR " + json.dumps(res["corr_monthly"]))
    slim = {"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"], "pool_months": res["pool_months"],
            "first_pool_month": res["first_pool_month"], "pool_names_ever": res["pool_names_ever"], "data": res["data"],
            "books": {k: {x: v.get(x) for x in ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "corr_spy_daily", "candidate")}
                      | {"fresh": {x: v["fresh_segment"].get(x) for x in ("from", "to", "years", "sharpe", "t", "note")}} for k, v in res["books"].items()},
            "blend": {x: res["blends"]["blend_v6"].get(x) for x in ("from", "books", "missing", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "checks", "verdict", "gap_to_goal")},
            "spy_same_window": res["blends"]["blend_v6"]["spy_same_window"].get("sharpe")}
    print(json.dumps(slim, default=str))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
