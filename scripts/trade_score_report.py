"""Score the paper filing shorts trade by trade, and check their assumed costs against real quotes (Toluwani, Dec 23 2026:
"score the books based on trade and not on the day" and "how can we be sure the costs are accurate"). REPORT ONLY: 0
trials, no rule, tier or book changes, nothing retuned from paper.

Trades. A paper trade is one name's unbroken stretch in a book's decided_<book>_<session>.json files; its return is the sum
of its daily short-stock-plus-SPY-hedge returns before costs (the engine's own arithmetic, equal weight per trade). Each is
ranked against every back-test event of that book (to SAMPLE_END) over the SAME ages: a trade opened in the window from age
0, one that closed in it up to age 20, one held throughout from the middle. A rank of 0.50 is a typical back-test trade.
Trades overlap in time and move together, so the honest test is the window test: paper's return per position-day against the
same number computed over back-to-back back-test windows of the same length from 2020 on.
Costs. For every paper order: the median quoted half-spread over the last five minutes before that close (Alpaca SIP
quotes), beside the 10 bps the engine charges and beside the Abdi-Ranaldo estimate the graded back-tests use for the same
name. Borrow: IBKR's public fee file and Alpaca's easy-to-borrow flag on the days held (scripts/borrow_archive.py) beside
the assumed 5% a year. Day-trade ETFs: our logged fill against the quote standing at that second.
Paper names are never printed (public log): counts and medians only.

  cd ~/abg-next && .venv/bin/python scripts/trade_score_report.py fingerprint | preflight | fetch | run | selftest
Writes research/trade_score/*.pkl and research/books/trade_score_report.json. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import borrow_cost_report as BCR  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "report": "trade_score_report", "trials": 0, "sample_end": S26.SAMPLE_END, "hold": 20, "window_from": "2020-01-01",
    "books": ["hungry_union20_short", "hungry_union20_short_smallaud", "formd20_short", "late_filer20_short", "unreg_sale20_short", "dilution20_short"],
    "day_books": ["noise_lev_long", "noise_lev_both_short3x", "noise_day4_both"],
    "assumed": {"bps_side": 10.0, "borrow_pa": 0.05, "funding_pa": 0.015}, "quote_minutes": 5, "min_position_days": 20,
}
NY = "America/New_York"


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Trade score report fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def weights(paper: Path, book: str) -> tuple[pd.DataFrame, dict]:
    """Stock weights held in each logged session, and the close each session's trades were made on."""
    rows, closes = {}, {}
    for f in sorted(paper.glob(f"decided_{book}_20??-??-??.json")):
        j = json.loads(f.read_text())
        s = pd.Timestamp(j["for_session"])
        rows[s] = {k: v for k, v in j["weights"].items() if k != "SPY" and abs(v) > 1e-9}
        closes[s] = pd.Timestamp(j["trade_close"])
    W = pd.DataFrame.from_dict(rows, orient="index").sort_index().fillna(0.0) if rows else pd.DataFrame()
    return W, closes


def spells(W: pd.DataFrame, hold: int) -> list[dict]:
    """Unbroken stretches: symbol, first and last row, the age its first day has, and how it is censored."""
    out, n = [], len(W)
    for c in W.columns:
        on = (W[c].abs() > 1e-9).to_numpy()
        i = 0
        while i < n:
            if not on[i]:
                i += 1
                continue
            j = i
            while j + 1 < n and on[j + 1]:
                j += 1
            ln = min(j - i + 1, hold)
            opened, closed = i > 0, j < n - 1
            age = 0 if opened else hold - ln if closed else (hold - ln) // 2
            out.append({"symbol": c, "i": i, "j": j, "len": ln, "age": age, "opened": opened, "closed": closed})
            i = j + 1
    return out


def event_paths(ev: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame, spy: pd.Series, hold: int) -> tuple[np.ndarray, np.ndarray]:
    """Per back-test event that passes the book's own filters: (its first held row, daily hedged short returns by age; NaN
    after a name's last bar)."""
    f, idx = B22.SPEC["filters"], C.index
    R = C.pct_change(fill_method=None)
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    rs = spy.reindex(idx).pct_change(fill_method=None).fillna(0.0).to_numpy()
    first, paths = [], []
    for sym, d in zip(ev["symbol"], ev["date"]):
        if sym not in C.columns:
            continue
        k = idx.searchsorted(d, side="right")
        if k >= len(idx) - 1 or not B22.filter_price(sym, idx[k], C[sym].iat[k]) >= f["min_price"] or not dv[sym].iat[k] >= f["min_dollar_volume"]:
            continue
        r = R[sym].to_numpy()[k + 1:k + 1 + hold]
        x = np.full(hold, np.nan)
        x[:len(r)] = rs[k + 1:k + 1 + len(r)] - r
        first.append(k + 1)
        paths.append(x)
    return np.array(first, dtype=int), np.array(paths).reshape(-1, hold)


def window_stats(first: np.ndarray, P: np.ndarray, start: int, n: int, length: int, floor: int) -> np.ndarray:
    """Mean hedged return per position-day in back-to-back windows of ``length`` sessions."""
    day = first[:, None] + np.arange(P.shape[1])[None, :]
    ok = np.isfinite(P)
    tot, cnt = np.zeros(n), np.zeros(n)
    np.add.at(tot, day[ok], P[ok])
    np.add.at(cnt, day[ok], 1)
    out = []
    for a in range(start, n - length + 1, length):
        c = cnt[a:a + length].sum()
        if c >= floor:
            out.append(tot[a:a + length].sum() / c)
    return np.array(out)


def rank(x: float, h: np.ndarray) -> float:
    return float(((h < x).sum() + 0.5 * (h == x).sum()) / len(h)) if len(h) else float("nan")


def q(xs, p=(0.25, 0.5, 0.75, 0.9)) -> dict:
    x = pd.Series(list(xs), dtype=float).dropna()
    return {"n": int(len(x)), **({"mean": round(float(x.mean()), 2), **{f"p{int(v * 100)}": round(float(x.quantile(v)), 2) for v in p}} if len(x) else {})}


def orders(paper: Path) -> set:
    """(symbol, close) of every paper stock order in the scored books."""
    out = set()
    for b in SPEC["books"]:
        W, tc = weights(paper, b)
        if len(W) < 2:
            continue
        ch = W.diff().abs().iloc[1:]
        out |= {(c, str(tc[s].date())) for s in ch.index for c in ch.columns if ch.at[s, c] > 1e-4}
    return out


def _get(cl, url, prm, ah):
    r = None
    for wait in (0, 2, 5, 15):
        time.sleep(wait or 0.32)
        try:
            r = cl.get(url, params=prm, headers=ah)
        except Exception:  # noqa: BLE001
            continue
        if r.status_code in (200, 400, 403, 422):
            break
    return r


def half_bps(rows: list) -> float:
    b = pd.DataFrame(rows)
    if b.empty or not {"ap", "bp"} <= set(b):
        return float("nan")
    b = b[(b["bp"] > 0) & (b["ap"] >= b["bp"])]
    return float(((b["ap"] - b["bp"]) / (b["ap"] + b["bp"])).median() * 1e4) if len(b) else float("nan")


def day_fills(data: Path) -> list[dict]:
    from abg.research_bot import order_log as OL
    seen, out = set(), []
    for r in OL.view(data)["rows"]:
        k = (r.get("day"), r.get("time"), r.get("symbol"), r.get("side"))
        if r.get("book") in SPEC["day_books"] and r.get("price") and re.fullmatch(r"\d\d:\d\d:\d\d", str(r.get("time"))) and k not in seen:
            seen.add(k)
            out.append({"day": k[0], "time": k[1], "symbol": k[2], "side": k[3], "price": float(r["price"])})
    return out


def fetch(s, data: Path) -> dict:
    import httpx
    paper, store = data / "research" / "paper", data / "research" / "trade_score"
    store.mkdir(parents=True, exist_ok=True)
    od, now = sorted(orders(paper)), pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=16)
    syms = sorted({c for b in SPEC["books"] for c in weights(paper, b)[0].columns} | {"SPY"})
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    bars, quotes, fills, bad = {"h": {}, "l": {}, "c": {}}, {}, [], {}
    with httpx.Client(timeout=60.0) as cl:
        for i in range(0, len(syms), 100):
            token = None
            while True:
                r = _get(cl, "https://data.alpaca.markets/v2/stocks/bars",
                         {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day", "start": "2026-10-15", "end": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          "adjustment": "all", "feed": "sip", "limit": 10000, **({"page_token": token} if token else {})}, ah)
                if r is None or r.status_code != 200:
                    raise RuntimeError(f"bars: http {None if r is None else r.status_code}")
                for sym, rows in (r.json().get("bars") or {}).items():
                    for b in rows or []:
                        for k in bars:
                            bars[k].setdefault(sym, {})[b["t"][:10]] = b[k]
                token = r.json().get("next_page_token")
                if not token:
                    break
        U = "https://data.alpaca.markets/v2/stocks/{}/quotes"
        for sym, d in od:
            end = pd.Timestamp(f"{d} 16:00", tz=NY).tz_convert("UTC")
            if end > now:
                continue
            r = _get(cl, U.format(sym), {"start": (end - pd.Timedelta(minutes=SPEC["quote_minutes"])).isoformat(), "end": end.isoformat(), "limit": 10000, "feed": "sip"}, ah)
            code = "none" if r is None else str(r.status_code)
            bad[code] = bad.get(code, 0) + 1
            if code == "200":
                quotes[(sym, d)] = half_bps(r.json().get("quotes") or [])
        for x in day_fills(data):
            t = pd.Timestamp(f"{x['day']} {x['time']}", tz=NY).tz_convert("UTC")
            r = _get(cl, U.format(x["symbol"]), {"start": (t - pd.Timedelta(seconds=5)).isoformat(), "end": (t + pd.Timedelta(seconds=5)).isoformat(), "limit": 10000, "feed": "sip"}, ah)
            j = pd.DataFrame((r.json().get("quotes") or []) if r is not None and r.status_code == 200 else [])
            if j.empty:
                continue
            j = j[(j["bp"] > 0) & (j["ap"] >= j["bp"]) & (pd.to_datetime(j["t"], utc=True) >= t)]
            if len(j):
                b, a = float(j["bp"].iat[0]), float(j["ap"].iat[0])
                buy = str(x["side"]).startswith("buy")
                fills.append({**x, "half_bps": (a - b) / (a + b) * 1e4, "worse_bps": ((a if buy else -b) - (x["price"] if buy else -x["price"])) / x["price"] * 1e4})
    pd.to_pickle({"bars": {k: pd.DataFrame(v) for k, v in bars.items()}, "quotes": quotes, "fills": fills, "orders": od}, store / "fetch.pkl")
    return {"symbols": len(syms), "orders": len(od), "quotes": len(quotes), "quote_http": bad, "day_fills": len(fills)}


def borrow_days(data: Path) -> dict:
    """{archive day: {symbol: (fee % a year or None, easy to borrow or None)}}"""
    out = {}
    for p in sorted((data / "research" / "borrow").glob("20??-??-??")):
        fee, etb, head = {}, {}, None
        if (p / "ibkr_usa.txt").exists():
            for ln in (p / "ibkr_usa.txt").read_text(errors="replace").splitlines():
                c = ln.split("|")
                if ln.startswith("#SYM"):
                    head = [h.strip("#").lower() for h in c]
                elif head and not ln.startswith("#") and len(c) >= len(head) - 1:
                    try:
                        fee[c[0].strip().replace(" ", ".")] = float(c[head.index("feerate")])
                    except (ValueError, IndexError):
                        pass
        if (p / "alpaca_assets.json").exists():
            etb = {k: bool(v[1] and v[2]) for k, v in json.loads((p / "alpaca_assets.json").read_text()).items()}
        if fee or etb:
            out[pd.Timestamp(p.name)] = {k: (fee.get(k), etb.get(k)) for k in set(fee) | set(etb)}
    return out


def score_book(W: pd.DataFrame, H: pd.DataFrame, spy: pd.Series, first: np.ndarray, P: np.ndarray, start: int, n: int, hold: int) -> dict:
    """The trade score of one book: every paper trade ranked against back-test trades at the same ages, then the window test."""
    rs = spy.pct_change(fill_method=None)
    W = W[W.index.isin(H.index)]
    R = H.pct_change(fill_method=None)
    rows, daysum, dayn, stock, hedge = [], 0.0, 0, 0.0, 0.0
    cum = np.cumsum(np.nan_to_num(P), axis=1)
    alive = np.isfinite(P)
    for t in spells(W, hold):
        if t["symbol"] not in R.columns:
            continue
        ds = W.index[t["i"]:t["j"] + 1]
        r = R.loc[ds, t["symbol"]]
        h = rs.loc[ds].where(r.notna(), 0.0)
        x = (h - r.fillna(0.0)).iloc[:hold]
        a, b = t["age"], t["age"] + t["len"] - 1
        ok = alive[:, a]
        ref = cum[ok, b] - (cum[ok, a - 1] if a else 0.0)
        rows.append({**t, "ret": float(x.sum()), "rank": rank(float(x.sum()), ref), "exp": float(ref.mean()), "hit_exp": float((ref > 0).mean())})
        daysum, dayn = daysum + float(x.sum()), dayn + int(r.notna().sum())
        stock, hedge = stock - float(r.fillna(0.0).sum()), hedge + float(h.sum())
    T = pd.DataFrame(rows)
    if T.empty or not dayn:
        return {"trades": 0}
    win = window_stats(first, P, start, n, len(W), SPEC["min_position_days"])
    m, sd = (float(win.mean()), float(win.std(ddof=1))) if len(win) > 5 else (float("nan"), float("nan"))
    per = daysum / dayn
    big = T["ret"].abs().sort_values(ascending=False)
    return {"trades": int(len(T)), "opened": int(T["opened"].sum()), "closed": int(T["closed"].sum()), "sessions": int(len(W)), "backtest_trades": int(len(P)),
            "mean_ret_pct": round(T["ret"].mean() * 100, 2), "median_ret_pct": round(T["ret"].median() * 100, 2), "backtest_same_ages_pct": round(T["exp"].mean() * 100, 2),
            "win_rate": round(float((T["ret"] > 0).mean()), 3), "backtest_win_rate": round(float(T["hit_exp"].mean()), 3), "mean_rank": round(float(T["rank"].mean()), 3),
            "top_decile": round(float((T["rank"] > 0.9).mean()), 3), "bottom_decile": round(float((T["rank"] < 0.1).mean()), 3),
            "share_of_move_in_5_biggest": round(float(big.head(5).sum() / big.sum()), 3),
            "stock_leg_pct": round(stock / len(T) * 100, 2), "hedge_leg_pct": round(hedge / len(T) * 100, 2),
            "per_day_bps": round(per * 1e4, 1), "backtest_windows": int(len(win)), "backtest_per_day_bps": round(m * 1e4, 1), "window_sd_bps": round(sd * 1e4, 1),
            "window_rank": round(rank(per, win), 3), "z_vs_backtest": round((per - m) / sd, 2) if sd > 0 else None,
            "share_of_windows_negative": round(float((win < 0).mean()), 3) if len(win) else None,
            "months_to_tell_from_zero": round((2 * sd / m) ** 2 * len(W) / 21, 1) if sd > 0 and m > 0 else None}


def costs(P: np.ndarray, half: float | None, borrow_pa: float, hold: int) -> dict:
    """What a back-test trade earns before and after costs at a given half-spread, and the half-spread that wipes it out."""
    a = SPEC["assumed"]
    gross = float(np.nansum(P, axis=1).mean() * 1e4)
    carry = (borrow_pa + a["funding_pa"]) * hold / 252 * 1e4
    return {"gross_bps": round(gross, 1), "carry_bps": round(carry, 1), "net_bps": None if half is None else round(gross - carry - 2 * half - 1.5, 1),
            "break_even_half_spread_bps": round((gross - carry - 1.5) / 2, 1)}


def run(s, data: Path) -> dict:
    from overlay_test import tbill  # noqa: F401  (path check: run from the test copy)
    import sec_dilution_batch24 as B24
    paper, hold = data / "research" / "paper", SPEC["hold"]
    D = pd.read_pickle(data / "research" / "trade_score" / "fetch.pkl")
    B = {k: v.sort_index() for k, v in D["bars"].items()}
    for v in B.values():
        v.index = pd.to_datetime(v.index)
    now = pd.Timestamp.now(tz=NY)
    if now.time() < pd.Timestamp("16:20").time():
        B = {k: v[v.index < now.tz_localize(None).normalize()] for k, v in B.items()}
    end, clean = pd.Timestamp(S26.SAMPLE_END), data / "research" / S26.POOL
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    spy = pd.read_pickle(data / "research" / S26.ETF / "alp_close.pkl").sort_index().reindex(C.index).ffill()["SPY"]
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    ev = dict(BCR.events(s, data)[0])
    ev22, ev24 = B22.events(data, {k: v for k, v in sic.items() if k in kept})[0], B24.all_events(data, sic, kept)[0]
    ev["late_filer20_short"] = ev22["late_filer"]
    for b in ("unreg_sale20_short", "dilution20_short"):
        ev[b] = pd.concat([ev24[x] for x in B24.SPEC["books"][b]])
    start = int(C.index.searchsorted(pd.Timestamp(SPEC["window_from"])))
    arch = borrow_days(data)
    out = {"report": SPEC["report"], "fingerprint": fingerprint(), "trials": 0, "last_bar": str(B["c"].index[-1].date()), "borrow_archive_days": len(arch), "books": {}, "costs": {}}
    qv, ar, pairs = D["quotes"], {}, []
    for (sym, d), h in qv.items():
        hh, ll, cc = (B[k][sym].loc[:d].dropna().tail(SPEC_WINDOW + 1) if sym in B[k] else pd.Series(dtype=float) for k in "hlc")
        ar[(sym, d)] = BCR.ar_spread(hh, ll, cc) / 2 * 1e4 if len(cc) > 5 else float("nan")
        pairs.append((h, ar[(sym, d)]))
    for b in SPEC["books"]:
        W, tc = weights(paper, b)
        if len(W) < 3:
            out["books"][b] = {"trades": 0, "note": "not in data: too few decision files"}
            continue
        e = ev[b][["symbol", "date"]].assign(date=lambda x: pd.to_datetime(x["date"])).drop_duplicates().sort_values("date")
        first, P = event_paths(e[e["date"] <= end], C, V, spy, hold)
        out["books"][b] = score_book(W, B["c"], B["c"]["SPY"], first, P, start, len(C), hold)
        ch = W.diff().abs().iloc[1:]
        tr = [(c, str(tc[x].date()), ch.at[x, c]) for x in ch.index for c in ch.columns if ch.at[x, c] > 1e-4]
        tr = [(qv[(c, d)], ar[(c, d)], w) for c, d, w in tr if np.isfinite(qv.get((c, d), np.nan))]
        wq = float(np.average([x[0] for x in tr], weights=[x[2] for x in tr])) if tr else None
        fees, etb, gone = [], [], 0
        for x in W.index:
            past = [k for k in arch if k <= x]
            for c in W.columns[W.loc[x].abs() > 1e-9] if past else []:
                fee, easy = arch[past[-1]].get(c, (None, None))
                gone += fee is None
                if fee is not None:
                    fees.append(fee)
                if easy is not None:
                    etb.append(easy)
        fee_pa = float(np.mean(fees)) / 100 if fees else SPEC["assumed"]["borrow_pa"]
        out["costs"][b] = {"quoted_half_bps": q(x[0] for x in tr), "traded_weighted_half_bps": None if wq is None else round(wq, 1), "estimated_half_bps": q(x[1] for x in tr),
                           "fee_pct_pa": q(fees), "name_days_without_fee": int(gone), "easy_to_borrow_share": round(float(np.mean(etb)), 3) if etb else None,
                           "backtest_trade_at_assumed": costs(P, SPEC["assumed"]["bps_side"], SPEC["assumed"]["borrow_pa"], hold),
                           "backtest_trade_at_measured": costs(P, wq, fee_pa, hold)}
    p = pd.DataFrame(pairs, columns=["quoted", "estimated"]).dropna()
    out["estimator_check"] = {"pairs": int(len(p)), "quoted": q(p["quoted"]), "estimated": q(p["estimated"]),
                              "rank_corr": round(float(p["quoted"].rank().corr(p["estimated"].rank())), 3) if len(p) > 10 else None}
    F = pd.DataFrame(D["fills"])
    out["day_fills"] = {} if F.empty else {k: {"half_bps": q(g["half_bps"]), "real_fill_worse_by_bps": q(g["worse_bps"])} for k, g in F.groupby("symbol")}
    (data / "research" / "books" / "trade_score_report.json").write_text(json.dumps(out, indent=1, default=str))
    return out


SPEC_WINDOW = BCR.SPEC["spread"]["window"]


def selftest() -> None:
    idx = pd.bdate_range("2019-06-03", periods=600)
    rng = np.random.default_rng(1)
    C = pd.DataFrame(20 * np.cumprod(1 + rng.normal(-0.001, 0.02, (600, 60)), axis=0), index=idx, columns=[f"S{i}" for i in range(60)])
    V, spy = pd.DataFrame(1e6, index=idx, columns=C.columns), pd.Series(300 * np.cumprod(1 + rng.normal(0.0004, 0.01, 600)), index=idx)
    ev = pd.DataFrame({"symbol": [f"S{i % 60}" for i in range(300)], "date": [idx[30 + int(k)] for k in rng.integers(0, 520, 300)]})
    first, P = event_paths(ev, C, V, spy, 20)
    # one trade, alone in the engine at zero cost, earns exactly the path's sum
    one = ev.iloc[[0]]
    f1, p1 = event_paths(one, C, V, spy, 20)
    eng, _ = B22.event_book(one.assign(form="x"), C, V, spy, pd.Series(0.0, index=idx), {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}, {"stock": 0.0, "SPY": 0.0}, 0.0)
    assert abs((eng.sum() + 20 * 0.02 * B22.SPEC["spread_pa"] / 252) / 0.02 - p1.sum()) < 1e-9
    W = pd.DataFrame(0.0, index=idx[-12:], columns=["S0", "S1", "S2"])
    W.iloc[:4, 0], W.iloc[5:, 1], W.iloc[:, 2] = -0.02, -0.02, -0.02
    t = {x["symbol"]: x for x in spells(W, 20)}
    assert (t["S0"]["age"], t["S0"]["len"]) == (16, 4) and (t["S1"]["age"], t["S1"]["len"]) == (0, 7) and t["S2"]["age"] == 4
    sc = score_book(W, C, spy, first, P, 150, 600, 20)
    assert sc["trades"] == 3 and 0 <= sc["mean_rank"] <= 1 and sc["backtest_windows"] > 10
    day = sum(float(-(C[c].pct_change().loc[W.index[W[c] != 0]] - spy.pct_change().loc[W.index[W[c] != 0]]).sum()) for c in W)
    assert abs(sc["per_day_bps"] - day / 23 * 1e4) < 0.06
    assert abs(half_bps([{"bp": 9.99, "ap": 10.01}]) - 10) < 1e-6 and rank(2, np.array([1, 2, 3])) == 0.5
    c = costs(P, 10.0, 0.05, 20)
    assert abs(costs(P, c["break_even_half_spread_bps"], 0.05, 20)["net_bps"]) < 0.2
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "preflight", "fetch", "run", "selftest"):
        sys.exit("usage: python scripts/trade_score_report.py fingerprint | preflight | fetch | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return None
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if argv[0] == "preflight":
        print(json.dumps({"calls": len(orders(data / "research" / "paper")) + len(day_fills(data)) + 20, "per_minute": 120}))
        return None
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Trade score report fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    if argv[0] == "fetch":
        print(json.dumps({"fetch": fetch(s, data)}))
        return None
    out = run(s, data)
    print(json.dumps({k: out[k] for k in ("report", "last_bar", "borrow_archive_days", "estimator_check", "day_fills")}))
    for b in SPEC["books"]:
        print("TRADES " + json.dumps({"book": b, **out["books"][b]}))
    for b, c in out["costs"].items():
        print("COSTS " + json.dumps({"book": b, **c}))
    return None


if __name__ == "__main__":
    main()
