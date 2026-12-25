"""Borrow and spread cost report for the exam-passed short anchors (Toluwani's yes, Dec 8 2026). REPORT ONLY: 0 trials,
no rule or tier change, no book replaced. Asked because Schultz (JFQA 2023) finds post-offering short alpha only in names
with borrow fees >= 10%/yr, and small-stock spreads run near 3% (Ardia, Guidotti, Kroencke, JFE 2024), while every DAISY
short book assumes 5%/yr borrow, 10 bps a side and that every name can be borrowed.

Anchors (events rebuilt exactly as batch 136; parity with the stored series checked first): hungry_union20_short,
hungry_union20_short_smallaud, formd20_short, formd20_short_smallaud. The x2/x3 "hfit" books are the same events at
more size plus a hedge: their cost change scales with size and is not rebuilt here. namechg20_short is not in this run.
Per event, from the name's daily high/low/close over the 21 sessions to the event day:
  spread  Abdi-Ranaldo (2017) close-high-low estimator (the published predecessor of EDGE; EDGE's code is not installed):
          S^2 = 4 mean[(c_t - m_t)(c_t - m_t+1)], c = log close, m = log mid of high and low; S = sqrt(max(S^2, 0)),
          floored at 0.04%; cost a side = S / 2.
  tier    HTB = in the top 2% of the pool by failed-to-deliver dollars over dollar volume in the latest SEC fails file
          published on or before the event (batch 40/41's measure, publication = last settlement day + 16 days);
          "unjudged" when no file covers it. ETB-now = Alpaca's easy_to_borrow flag TODAY (not point in time; second proxy).
Variants per anchor (all report only):
  as_registered   10 bps a side, 5%/yr borrow (the stored engine; must match batch 22's event_book)
  est_spread      estimated spread a side, 5%/yr borrow
  est_tiered      estimated spread; borrow 25%/yr in HTB events, 1%/yr in the rest, 5%/yr unjudged
  est_ex_htb      estimated spread, HTB events dropped, borrow 1%/yr (5% unjudged)
  est_htb_only    estimated spread, HTB events only, borrow 25%/yr (diagnostic)
  est_etb_now     estimated spread, only names Alpaca calls easy to borrow today, borrow 1%/yr (not point in time)
The 25% and 1% fees are assumptions from Muravyev-Pearson-Pollet's fee distribution until our own fee archive has
history (scripts/borrow_archive.py, nightly from Dec 8 2026).

  cd ~/abg-next && .venv/bin/python scripts/borrow_cost_report.py fingerprint | fetch | run | selftest
Writes research/books/borrow_cost_report.json and research/borrow/ohlc_events.pkl. Research, not advice.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "report": "borrow_cost_report", "trials": 0, "sample_end": S26.SAMPLE_END, "events_as": "batch136",
    "anchors": ["hungry_union20_short", "hungry_union20_short_smallaud", "formd20_short", "formd20_short_smallaud"],
    "spread": {"estimator": "abdi_ranaldo_2017", "window": 21, "floor": 0.0004},
    "htb": {"top_share": 0.02, "publication_lag_days": 16, "ftd_months": ["2025-07", "2026-11"]},
    "borrow_pa": {"registered": 0.05, "htb": 0.25, "easy": 0.01, "unjudged": 0.05}, "registered_bps": 10.0,
    "ledger_before": 560,
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Borrow cost report fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ar_spread(h: pd.Series, l: pd.Series, c: pd.Series) -> float:
    """Abdi-Ranaldo close-high-low spread over the given rows (a fraction of price)."""
    m = (np.log(h) + np.log(l)) / 2
    lc = np.log(c)
    x = ((lc - m) * (lc - m.shift(-1))).iloc[:-1].dropna()
    if len(x) < 5:
        return float("nan")
    return float(max(SPEC["spread"]["floor"], np.sqrt(max(4 * x.mean(), 0.0))))


def cost_book(ev: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame, spy: pd.Series, rf: pd.Series, b: dict) -> tuple[pd.Series, dict]:
    """batch 22's event_book with a per-event cost a side (ev.half) and borrow a year (ev.borrow)."""
    f = B22.SPEC["filters"]
    idx = C.index
    R = C.pct_change(fill_method=None)
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    rspy = spy.reindex(idx).pct_change(fill_method=None).fillna(0.0).to_numpy()
    rfa = rf.reindex(idx).fillna(0.0).to_numpy()
    n = len(idx)
    pos, used = {}, 0
    for sym, d, hs, br in zip(ev["symbol"], ev["date"], ev["half"], ev["borrow"]):
        if sym not in C.columns:
            continue
        k = idx.searchsorted(d, side="right")
        if k >= n - 1:
            continue
        if not (B22.filter_price(sym, idx[k], C[sym].iloc[k]) >= f["min_price"]) or not (dv[sym].iloc[k] >= f["min_dollar_volume"]):
            continue
        pos.setdefault(sym, []).append([k + 1, min(n, k + 1 + b["hold"]), hs, br])
        used += 1
    cols = sorted(pos)
    if not cols:
        return pd.Series(rfa, index=idx), {"events_used": 0}
    W, HS, BR = np.zeros((n, len(cols))), np.zeros((n, len(cols))), np.zeros((n, len(cols)))
    for j, sym in enumerate(cols):
        for a, e, hs, br in pos[sym]:
            W[a:e, j] += b["per_event"]
            HS[a - 1:e + 1, j] = hs                          # entry trade on close a-1, exit on close e-1
            BR[a:e, j] = br
    W = W * R[cols].notna().to_numpy()
    tot = W.sum(axis=1)
    W = W * np.where(tot > b["cap"], b["cap"] / np.where(tot > 0, tot, 1), 1.0)[:, None]
    Rn = R[cols].fillna(0.0).to_numpy()
    side = b["side"]
    w_stock = W.sum(axis=1)
    dW = np.abs(np.diff(np.vstack([np.zeros((1, len(cols))), W]), axis=0))   # change into session i, traded on close i-1
    trade_cost = np.append((dW[1:] * HS[:-1]).sum(axis=1), 0.0)
    hedge_next = np.abs(np.append(np.diff(w_stock), 0.0))
    ret = (rfa + side * ((W * Rn).sum(axis=1) - w_stock * rfa) - side * w_stock * (rspy - rfa)
           - trade_cost - hedge_next * B22.SPEC["bps"]["SPY"] / 1e4
           - (W * BR).sum(axis=1) / 252 - w_stock * B22.SPEC["spread_pa"] / 252)
    return pd.Series(ret, index=idx), {"events_used": used, "names": len(cols), "avg_gross": round(float(w_stock.mean()), 3)}


def tiers(ev: pd.DataFrame, pubs: list, H: pd.DataFrame) -> pd.Series:
    if not pubs:
        return pd.Series("unjudged", index=ev.index)
    pa = np.array([p.to_datetime64() for p in pubs])
    out = []
    for sym, d in zip(ev["symbol"], ev["date"]):
        i = int(np.searchsorted(pa, d.to_datetime64(), side="right")) - 1
        out.append("unjudged" if i < 0 or d > pubs[-1] + pd.Timedelta(days=31) else "htb" if bool(H.iloc[i].get(sym, False)) else "easy")
    return pd.Series(out, index=ev.index)


def selftest() -> None:
    rng = np.random.default_rng(1)
    mid = 50 * np.exp(np.cumsum(rng.normal(0, 0.01, 400)))
    s = 0.02
    side = rng.choice([-1, 1], 400)
    c = pd.Series(mid * (1 + side * s / 2))
    h = pd.Series(np.maximum(mid * (1 + s / 2), c) * 1.003)
    l = pd.Series(np.minimum(mid * (1 - s / 2), c) / 1.003)
    est = ar_spread(h, l, c)
    assert 0.01 < est < 0.03, est
    idx = pd.bdate_range("2019-01-01", periods=120)
    C = pd.DataFrame(20 * np.exp(np.cumsum(rng.normal(0, 0.02, (120, 3)), axis=0)), index=idx, columns=list("ABC"))
    V = pd.DataFrame(1e6, index=idx, columns=C.columns)
    spy = pd.Series(300 * np.exp(np.cumsum(rng.normal(0, 0.01, 120))), index=idx)
    rf = pd.Series(0.0001, index=idx)
    ev = pd.DataFrame({"symbol": ["A", "B", "A"], "date": [idx[30], idx[40], idx[60]]})
    b = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
    ref, _ = B22.event_book(ev, C, V, spy, rf, b, B22.SPEC["bps"], 0.05)
    mine, _ = cost_book(ev.assign(half=B22.SPEC["bps"]["stock"] / 1e4, borrow=0.05), C, V, spy, rf, b)
    assert float((ref - mine).abs().max()) < 1e-12, float((ref - mine).abs().max())
    dear, _ = cost_book(ev.assign(half=0.015, borrow=0.25), C, V, spy, rf, b)
    assert dear.sum() < mine.sum()
    t = tiers(ev.assign(date=[idx[30], idx[40], idx[50]]), [idx[35]], pd.DataFrame({"A": [False], "B": [True]}))
    assert list(t) == ["unjudged", "htb", "easy"], list(t)
    assert tiers(ev.assign(date=[idx[30], idx[40], idx[119]]), [idx[35]], pd.DataFrame({"A": [False], "B": [True]})).iloc[2] == "unjudged"
    print("selftest ok")


def fetch(s, data: Path) -> dict:
    import httpx
    import ftd_formd_batch40 as B40
    from abg.stocks.feeds import EDGAR_UA
    import borrow_archive
    rep: dict = {"archive": borrow_archive.archive(s, data)}
    keep = set(json.loads((data / "research" / S26.POOL / "_pool.json").read_text())["ever_eligible"])
    out = data / "research" / "ftd"
    out.mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    got, missing = 0, []
    with httpx.Client(timeout=180.0, follow_redirects=True) as cl:
        for p in pd.period_range(*SPEC["htb"]["ftd_months"], freq="M"):
            for h in "ab":
                tag = f"{p.strftime('%Y%m')}{h}"
                f = out / f"cnsfails{tag}.csv"
                if f.exists():
                    continue
                ok = False
                for u in B40.SPEC["ftd"]["urls"]:
                    time.sleep(0.2)
                    try:
                        r = cl.get(u.format(ym=tag[:6], h=h), headers=sh)
                    except Exception:  # noqa: BLE001
                        continue
                    if r.status_code == 200 and r.content[:2] == b"PK":
                        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                            name = [n for n in z.namelist() if not n.endswith("/")][0]
                            B40.parse_ftd(z.read(name), keep).to_csv(f, index=False)
                        got, ok = got + 1, True
                        break
                if not ok:
                    missing.append(tag)
    rep["ftd"] = {"fetched": got, "missing": missing}
    ev = events(s, data)[0]
    syms = sorted({x for e in ev.values() for x in e["symbol"]})
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    H, L, Cc = {}, {}, {}
    fails = 0
    with httpx.Client(timeout=120.0) as cl:
        for i in range(0, len(syms), 100):
            token = None
            while True:
                time.sleep(0.35)
                prm = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day", "start": "2016-01-01", "end": S26.SAMPLE_END + "T23:59:59Z",
                       "adjustment": "all", "feed": "sip", "limit": 10000, **({"page_token": token} if token else {})}
                r = None
                for wait in (0, 2, 5, 15):
                    time.sleep(wait)
                    try:
                        r = cl.get("https://data.alpaca.markets/v2/stocks/bars", params=prm, headers=ah)
                    except httpx.HTTPError:
                        r = None
                        continue
                    if r.status_code == 200:
                        break
                if r is None or r.status_code != 200:
                    fails += 1
                    break
                j = r.json()
                for sym, rows in (j.get("bars") or {}).items():
                    for b in rows or []:
                        d = b["t"][:10]
                        H.setdefault(sym, {})[d], L.setdefault(sym, {})[d], Cc.setdefault(sym, {})[d] = b["h"], b["l"], b["c"]
                token = j.get("next_page_token")
                if not token:
                    break
    store = data / "research" / "borrow"
    store.mkdir(parents=True, exist_ok=True)
    pd.to_pickle({"high": pd.DataFrame(H), "low": pd.DataFrame(L), "close": pd.DataFrame(Cc)}, store / "ohlc_events.pkl")
    rep["ohlc"] = {"symbols_asked": len(syms), "symbols_with_bars": len(Cc), "failed_batches": fails}
    return rep


def events(s, data: Path) -> tuple[dict, dict]:
    """The four anchors' event lists, built exactly as batch 136 builds them."""
    import auditor_batch136 as B136
    import hungry_batch81 as B81
    import hungry_union_batch92 as B92
    import late_hungry_batch90 as B90
    import sec_dilution_batch24 as B24
    import sec_supply_batch30 as B30
    end = pd.Timestamp(S26.SAMPLE_END)
    clean = data / "research" / S26.POOL
    sic = json.loads((clean / "sic.json").read_text())
    C = pd.read_pickle(clean / "close.pkl")
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    cik_of = {sym: int(v["cik"]) for sym, v in sic.items() if sym in kept and v and v.get("cik")}
    F = pd.read_csv(data / "research" / "sec_xbrl" / "filings_batch43.csv", low_memory=False)

    def tidy(v: pd.DataFrame) -> pd.DataFrame:
        v = v[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"]))
        return v[v["date"] <= end].drop_duplicates(["symbol", "date"]).sort_values("date").reset_index(drop=True)

    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    formd_all = tidy(ev30["form_d"])
    formd, _ = B81.flags(formd_all, F, cik_of)
    raises = pd.concat([formd_all, tidy(ev24["unregistered_sale"]), tidy(ev24["shelf_takedown"])], ignore_index=True)
    late, _ = B90.flags(tidy(ev22["late_filer"]), F, cik_of, raises)
    union = B92.union(formd[formd["burn"] | formd["repeat"]], late[late["burn"] | late["raised"]])
    fa = pd.read_csv(data / B136.SPEC["source"]["store"], parse_dates=["filing_date"])
    su, sf = B136.auditor_state(union, fa, cik_of), B136.auditor_state(formd_all, fa, cik_of)
    ev = {"hungry_union20_short": union[["symbol", "date"]], "hungry_union20_short_smallaud": su[su["small"]][["symbol", "date"]],
          "formd20_short": formd_all[["symbol", "date"]], "formd20_short_smallaud": sf[sf["small"]][["symbol", "date"]]}
    return {k: v.sort_values("date").reset_index(drop=True) for k, v in ev.items()}, {"parity": B136.SPEC["parity"]}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run", "selftest"):
        sys.exit("usage: python scripts/borrow_cost_report.py fingerprint | fetch | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Borrow cost report fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    if argv[0] == "fetch":
        print(json.dumps({"fetch": fetch(s, data)}, default=str))
        return
    import borrow_check_batch41 as B41
    import laptop_batch19 as B19
    import auditor_batch136 as B136
    end = pd.Timestamp(S26.SAMPLE_END)
    clean = data / "research" / S26.POOL
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    EC = pd.read_pickle(data / "research" / S26.ETF / "alp_close.pkl").sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = EC["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    ev, meta = events(s, data)
    O = pd.read_pickle(data / "research" / "borrow" / "ohlc_events.pkl")
    Hh, Ll, Cc = (O[k].sort_index() for k in ("high", "low", "close"))
    for X in (Hh, Ll, Cc):
        X.index = pd.to_datetime(X.index)
    pubs, Hb, htb_rep = B41.htb_state(data, C, V)
    days = sorted(p for p in (data / "research" / "borrow").glob("20*-*-*") if (p / "alpaca_assets.json").exists())
    etb = {k: v[2] for k, v in json.loads((days[-1] / "alpaca_assets.json").read_text()).items()} if days else {}
    bp = SPEC["borrow_pa"]
    w = SPEC["spread"]["window"]
    out, books = {"report": SPEC["report"], "fingerprint": fingerprint(), "trials": 0, "htb_files": htb_rep,
                  "etb_now_day": days[-1].name if days else None, "anchors": {}}, {}
    for name in SPEC["anchors"]:
        e = ev[name].copy()
        half = []
        for sym, d in zip(e["symbol"], e["date"]):
            if sym not in Cc.columns:
                half.append(np.nan)
                continue
            sl = slice(None, d)
            hh, ll, cc = Hh[sym].loc[sl].dropna().tail(w + 1), Ll[sym].loc[sl].dropna().tail(w + 1), Cc[sym].loc[sl].dropna().tail(w + 1)
            half.append(ar_spread(hh, ll, cc) / 2 if len(cc) > 5 else np.nan)
        e["half"] = pd.Series(half, index=e.index)
        med = float(e["half"].median())
        e["half"] = e["half"].fillna(med)
        e["tier"] = tiers(e, pubs, Hb)
        e["etb_now"] = e["symbol"].map(lambda x: etb.get(x))
        reg = e.assign(half=SPEC["registered_bps"] / 1e4, borrow=bp["registered"])
        tb = e["tier"].map({"htb": bp["htb"], "easy": bp["easy"], "unjudged": bp["unjudged"]})
        var = {"as_registered": reg,
               "est_spread": e.assign(borrow=bp["registered"]),
               "est_tiered": e.assign(borrow=tb),
               "est_ex_htb": e[e["tier"] != "htb"].assign(borrow=tb[e["tier"] != "htb"]),
               "est_htb_only": e[e["tier"] == "htb"].assign(borrow=bp["htb"]),
               "est_etb_now": e[e["etb_now"] == True].assign(borrow=bp["easy"])}  # noqa: E712
        stored = pd.read_csv(data / "research" / "books" / meta["parity"][name], index_col=0, parse_dates=True)["ret"] \
            if name in meta["parity"] else None
        rec = {"events": int(len(e)), "half_spread_pct": {q: round(float(e["half"].quantile(q)) * 100, 3) for q in (0.25, 0.5, 0.75, 0.9)},
               "tiers": e["tier"].value_counts().to_dict(), "tiers_2020_on": e.loc[e["date"] >= "2020-01-01", "tier"].value_counts().to_dict(),
               "etb_now": {"yes": int((e["etb_now"] == True).sum()), "no": int((e["etb_now"] == False).sum()),  # noqa: E712
                           "unknown": int(e["etb_now"].isna().sum())}, "variants": {}}
        for k, x in var.items():
            r, info = cost_book(x[["symbol", "date", "half", "borrow"]], C, V, spy, rf, B136.SHORT20)
            r = r[r.index >= pd.Timestamp(B136.SPEC["score_from"])].dropna()
            if k == "as_registered" and stored is not None:
                a2, b2 = r.align(stored, join="inner")
                ok = a2.notna() & b2.notna()
                rec["parity_corr"] = round(float(a2[ok].corr(b2[ok])), 5) if ok.sum() > 100 else None
            if int(info.get("events_used") or 0) < 100:
                rec["variants"][k] = {"events_used": info.get("events_used"), "tier": "not in data"}
                continue
            sc = B19.score(r, rf, spy_ret, None, 9.0)
            rec["variants"][k] = {**info, **{q: sc.get(q) for q in ("recent_wf_sharpe", "recent_cagr", "full_wf_sharpe", "pf_monthly_recent", "recent_max_dd")}}
            books[f"{name}__{k}"] = r
        out["anchors"][name] = rec
    folder = data / "research" / "books"
    (folder / "borrow_cost_report.json").write_text(json.dumps(out, default=str, indent=1))
    print(json.dumps({"report": "borrow_cost_report", "htb_files": htb_rep, "etb_now_day": out["etb_now_day"]}, default=str))
    for k, v in out["anchors"].items():
        print("ANCHOR " + json.dumps({"name": k, **{x: v.get(x) for x in ("events", "parity_corr", "half_spread_pct", "tiers", "tiers_2020_on", "etb_now")}}, default=str))
        for vk, vv in v["variants"].items():
            print("VARIANT " + json.dumps({"anchor": k, "variant": vk, **vv}, default=str))


if __name__ == "__main__":
    main()
