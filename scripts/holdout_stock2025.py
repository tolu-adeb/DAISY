"""The one holdout look at 2025-07-01 to 2026-11-30 for the stock candidates (Toluwani's yes, Dec 7 2026 2:24 AM ET).

Registered in docs/29 ("Holdout exam of the stock candidates, July 2025 to now") with the pass marks written before any
holdout day is read; one look; report only, 0 trials. After it, the sealed window is spent for every book here and the
stock sample's end moves to the present.

Books, rebuilt with their rules unchanged from the same stores plus the holdout bars and filings:
  formd20_short      the clean exam: pre-registered pass, no hindsight, exam passed; its parts never saw the window.
  blend_v25a         SPY + tlt_month_end + rebal_flow_ls + late_filer20_short + unreg_sale20_short. COMPROMISED: the two
                     bond legs spent their holdout in blend_v6 (docs/29), and the share-sale leg was picked in hindsight.
  blend_v32          blend_v25a's parts + formd20_short. COMPROMISED for the same reasons.
  late_filer20_short, unreg_sale20_short, tlt_month_end, rebal_flow_ls, SPY: reported as parts (the two bond legs'
                     holdout numbers already exist from blend_v6 and are repeated here, not re-judged).

Pass marks (MARKS below): holdout Sharpe after costs at least half the search value (formd 0.75, v25a 0.85, v32 0.97),
worst drop no deeper than -15%, Sharpe above SPY's over the same days; at least 120 sessions and, for an event book, at
least 30 events used inside the window, else "not in data". A rebuilt series must match its stored one on the search
window (daily correlation >= 0.95), else that book's result is void. About 17 months is little data: a book whose true
Sharpe is 1.5 clears 0.75 about 4 times in 5; one whose true Sharpe is 0 about 1 time in 5.

  cd ~/abg-next && .venv/bin/python scripts/holdout_stock2025.py fetch         (form index 2025Q3..2026Q4, holdout bars)
  cd ~/abg-next && .venv/bin/python scripts/holdout_stock2025.py fingerprint | run

Writes <data>/research/books/holdout_stock2025.json and holdout_stock2025_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_guard as RG  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
import stock_ls_batch6 as S6  # noqa: E402
from etf_books_batch import SECTORS, SPEC as B3, blend, calendar_book, fetch_alpaca, month_pos, stats  # noqa: E402
from flow_batch5 import SPEC as B5, flow_weights, held_book  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MARKS = {
    "formd20_short": {"sharpe_min": 0.75, "max_dd_min": -0.15, "above_spy": True, "compromised": False},
    "blend_v25a": {"sharpe_min": 0.85, "max_dd_min": -0.15, "above_spy": True, "compromised": True,
                   "why": "tlt_month_end and rebal_flow_ls spent their holdout in blend_v6; unreg_sale leg picked in hindsight"},
    "blend_v32": {"sharpe_min": 0.97, "max_dd_min": -0.15, "above_spy": True, "compromised": True,
                  "why": "same legs as blend_v25a plus formd20_short"},
    "min_sessions": 120, "min_events_in_window": 30, "reproduce_min_corr": 0.95,
}
SPEC = {
    "test": "holdout_stock2025", "holdout_from": "2025-07-01", "holdout_to": "2026-11-30", "index_quarters": ["2025Q3", "2026Q4"],
    "stored": {"formd20_short": "batch30_formd20_short.csv", "late_filer20_short": "batch22_late_filer20_short.csv",
               "unreg_sale20_short": "batch24_unreg_sale20_short.csv", "blend_v25a": "batch25_blend_v25a.csv", "blend_v32": "batch32_blend_v32.csv"},
    "mixes": {"blend_v25a": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short"],
              "blend_v32": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "formd20_short"]},
    "marks": MARKS, "borrow_pa": 0.05, "report_only": True, "trials_added": 0, "one_look": True,
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Holdout stock 2025 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def quarters() -> list[tuple[int, int]]:
    a, b = SPEC["index_quarters"]
    ya, qa, yb, qb = int(a[:4]), int(a[-1]), int(b[:4]), int(b[-1])
    out = []
    for y in range(ya, yb + 1):
        for q in range(1, 5):
            if (y, q) >= (ya, qa) and (y, q) <= (yb, qb):
                out.append((y, q))
    return out


def fetch(s, data: Path) -> dict:
    """Form index quarters after the search window into the batch 22 and batch 30 stores; holdout bars into the holdout_v6 cache."""
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    forms22 = {f for v in B22.SPEC["events"].values() for f in v}
    forms30 = {f for v in B30.SPEC["index_forms"].values() for f in v}
    rep = {"index": {}, "bars": {}}
    with httpx.Client(timeout=120.0, follow_redirects=True) as cl:
        for y, q in quarters():
            f22, f30 = data / "research" / "sec_index" / f"form_{y}Q{q}.csv", data / "research" / "sec_index_supply" / f"form_{y}Q{q}.csv"
            if f22.exists() and f30.exists():
                rep["index"][f"{y}Q{q}"] = "cached"
                continue
            time.sleep(0.2)
            r = cl.get(f"https://www.sec.gov/Archives/edgar/full-index/{y}/QTR{q}/form.idx", headers=sh)
            if r.status_code != 200:
                rep["index"][f"{y}Q{q}"] = f"HTTP {r.status_code}"
                continue
            n = {}
            for f, forms in ((f22, forms22), (f30, forms30)):
                if not f.exists():
                    df = B22.parse_index(r.text, forms)
                    f.parent.mkdir(parents=True, exist_ok=True)
                    df.to_csv(f, index=False)
                    n[f.parent.name] = {k: int(v) for k, v in df["form"].value_counts().items()}
            rep["index"][f"{y}Q{q}"] = n
    cache = data / "research" / "holdout_v6"
    cache.mkdir(parents=True, exist_ok=True)
    if not (cache / "etf_close.pkl").exists():
        EC, _ = fetch_alpaca(s, ["SPY", "TLT"] + SECTORS, B3, "2016-01-01", SPEC["holdout_to"] + "T23:59:59Z")
        EC.to_pickle(cache / "etf_close.pkl")
        rep["bars"]["etf"] = "fetched"
    else:
        rep["bars"]["etf"] = "cached"
    if not (cache / "close_new.pkl").exists():
        Cn, Vn, _ = S6.fetch_extra(s, {"extra_bars": [SPEC["holdout_from"], SPEC["holdout_to"]]})
        Cn.to_pickle(cache / "close_new.pkl")
        Vn.to_pickle(cache / "volume_new.pkl")
        rep["bars"]["stocks"] = "fetched"
    else:
        rep["bars"]["stocks"] = "cached"
    return rep


def window_stats(r: pd.Series, rf: pd.Series, spy_ret: pd.Series, cut: pd.Timestamp, end: pd.Timestamp) -> dict:
    h = r[(r.index >= cut) & (r.index <= end)].dropna()
    if len(h) < MARKS["min_sessions"]:
        return {"note": "not in data", "n_days": int(len(h))}
    st = stats(h, rf)
    m = (1 + h).groupby(h.index.to_period("M")).prod() - 1
    up, dn = float(m[m > 0].sum()), float(-m[m < 0].sum())
    sp = spy_ret.reindex(h.index)
    st.update({"n_days": int(len(h)), "pf_monthly": round(up / dn, 3) if dn > 0 else None, "total_return": round(float((1 + h).prod() - 1), 4),
               "spy_sharpe_same_days": stats(sp, rf).get("sharpe"), "spy_total_return": round(float((1 + sp.fillna(0)).prod() - 1), 4),
               "monthly": {str(k): round(float(v), 4) for k, v in m.items()}, "first": str(h.index[0].date()), "last": str(h.index[-1].date())})
    return st


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/holdout_stock2025.py fetch | fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"test": SPEC["test"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if argv[0] == "fetch":
        print(json.dumps(fetch(s, data)))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Holdout stock 2025 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = data / "research" / "books"
    out_file = folder / "holdout_stock2025.json"
    if out_file.exists():
        sys.exit("the holdout look for the stock candidates already happened; it runs once")
    clean = data / "research" / "wide_clean"
    cache = data / "research" / "holdout_v6"
    stored = {k: folder / f for k, f in SPEC["stored"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", cache / "etf_close.pkl", cache / "close_new.pkl",
            cache / "volume_new.pkl", data / "research" / "dtb3.csv"] + list(stored.values())
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("needs `fetch` and the stored series first; missing: " + ", ".join(missing[:5]))
    idx_files = sorted((data / "research" / "sec_index").glob("form_*.csv")) + sorted((data / "research" / "sec_index_supply").glob("form_*.csv"))
    prov = RG.provenance(Path(__file__), need + idx_files, base=data)
    cut, end = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["holdout_to"])
    # ---- from here on the holdout is read --------------------------------------------------------------------
    Cw, Vw = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    Cw, Vw = Cw[Cw.index < cut], Vw[Vw.index < cut]
    Cn, Vn = pd.read_pickle(cache / "close_new.pkl"), pd.read_pickle(cache / "volume_new.pkl")
    Cn, Vn = Cn[(Cn.index >= cut) & (Cn.index <= end)], Vn[(Vn.index >= cut) & (Vn.index <= end)]
    C = pd.concat([Cw, Cn.reindex(columns=Cw.columns)]).sort_index()
    V = pd.concat([Vw, Vn.reindex(columns=Vw.columns)]).sort_index().reindex_like(C)
    idx = C.index
    EC = pd.read_pickle(cache / "etf_close.pkl")
    EC = EC[EC.index <= end].reindex(idx).ffill()
    tb = tbill(data / "research" / "dtb3.csv")
    rf = tb.reindex(idx).ffill().fillna(0.0) / 252
    spy = EC["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ev22, rep22 = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, rep24 = B24.all_events(data, sic, kept)
    ev30, rep30 = B30.all_events(data, sic, kept)
    events = {"late_filer20_short": ev22["late_filer"], "unreg_sale20_short": ev24["unregistered_sale"].drop_duplicates(["symbol", "date"]).sort_values("date"),
              "formd20_short": ev30["form_d"]}
    cover = {k: {"last_event": str(e["date"].max().date()), "events_in_window": int(((e["date"] >= cut) & (e["date"] <= end)).sum()),
                 "events_before": int((e["date"] < cut).sum())} for k, e in events.items()}
    cover["bars"] = {"clean_pool_last": str(Cw.index[-1].date()), "new_bars_first": str(Cn.index[0].date()) if len(Cn) else None,
                     "new_bars_last": str(Cn.index[-1].date()) if len(Cn) else None, "new_bar_names": int(Cn.notna().any().sum()) if len(Cn) else 0,
                     "etf_last": str(EC.dropna(how="all").index[-1].date()), "tbill_last": str(tb.dropna().index[-1].date())}
    parts: dict[str, pd.Series] = {"SPY": spy_ret}
    info = {}
    for k, e in events.items():
        parts[k], info[k] = B22.event_book(e, C, V, spy, rf, SHORT20, B22.SPEC["bps"], SPEC["borrow_pa"])
    ret = EC.pct_change(fill_method=None)
    _, e_pos = month_pos(idx)
    parts["tlt_month_end"] = calendar_book(ret["TLT"], e_pos < B3["books"]["tlt_month_end"]["last_days"], rf, B3["bps"]["TLT"]).where(ret["TLT"].notna())
    W = flow_weights(EC[["SPY", "TLT"]], B5["books"]["rebal_flow_ls"])
    parts["rebal_flow_ls"] = held_book(ret[["SPY", "TLT"]], W, rf, B5["bps"], B5["borrow_pa"])
    series = dict(parts)
    for name, cols in SPEC["mixes"].items():
        P = pd.DataFrame({c: parts[c].reindex(idx) for c in cols})
        P = P[P.notna().all(axis=1).cumsum() > 0]
        series[name] = blend(P, rf.reindex(P.index).fillna(0.0), B22.SPEC["blend"])["ret"]
    repro = {}
    for k, f in stored.items():
        st = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
        a, b = series[k][series[k].index < cut].align(st, join="inner")
        ok = a.notna() & b.notna()
        repro[k] = {"days": int(ok.sum()), "corr": round(float(a[ok].corr(b[ok])), 4) if ok.sum() > 100 else None,
                    "max_abs_diff": round(float((a[ok] - b[ok]).abs().max()), 8) if ok.sum() else None}
        repro[k]["valid"] = repro[k]["corr"] is not None and repro[k]["corr"] >= MARKS["reproduce_min_corr"]
    results, verdicts = {}, {}
    for k, r in series.items():
        results[k] = window_stats(r, rf, spy_ret, cut, end)
        if k in info:
            inw = events[k][(events[k]["date"] >= cut) & (events[k]["date"] <= end)]
            results[k]["events_in_window"] = int(len(inw))
            results[k]["names_in_window"] = int(inw["symbol"].nunique())
    for k in ("formd20_short", "blend_v25a", "blend_v32"):
        m, st = MARKS[k], results[k]
        if not repro[k]["valid"]:
            verdicts[k] = {"verdict": "void: the rebuild does not match the stored series", "compromised": m["compromised"]}
            continue
        if "note" in st or (k == "formd20_short" and st.get("events_in_window", 0) < MARKS["min_events_in_window"]):
            verdicts[k] = {"verdict": "not in data", "compromised": m["compromised"], "events_in_window": st.get("events_in_window")}
            continue
        checks = {"sharpe": st["sharpe"] >= m["sharpe_min"], "max_dd": st["max_dd"] >= m["max_dd_min"],
                  "above_spy": st["sharpe"] > (st.get("spy_sharpe_same_days") or 0)}
        word = "holds up" if all(checks.values()) else "does not hold up"
        verdicts[k] = {"verdict": word + (" (compromised legs: not a clean pass)" if m["compromised"] and word == "holds up" else ""),
                       "checks": checks, "marks": m}
    res = {"test": SPEC["test"], "fingerprint": fingerprint(), "window": [str(cut.date()), str(end.date())], "coverage": cover,
           "event_reports": {"batch22": rep22, "batch24": {k: v for k, v in rep24.items() if k in ("unregistered_sale",)}, "batch30": {"form_d": rep30.get("form_d")}},
           "reproduction": repro, "results": results, "verdicts": verdicts, "info_full": info, "provenance": prov, "marks": MARKS}
    out_file.write_text(json.dumps(res, indent=1, default=str))
    for k, r in series.items():
        r[(r.index >= cut) & (r.index <= end)].dropna().rename("ret").to_csv(folder / f"holdout_stock2025_{k}.csv", header=True)
    print("COVERAGE " + json.dumps(cover, default=str))
    print("REPRODUCTION " + json.dumps(repro, default=str))
    for k, v in results.items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in ("sharpe", "max_dd", "total_return", "pf_monthly", "spy_sharpe_same_days", "spy_total_return",
                                                              "n_days", "events_in_window", "names_in_window", "note")}}, default=str))
    print("MONTHLY " + json.dumps({k: results[k].get("monthly") for k in ("formd20_short", "blend_v25a", "blend_v32", "SPY") if "monthly" in results.get(k, {})}))
    print("VERDICTS " + json.dumps(verdicts, default=str))


if __name__ == "__main__":
    main()
