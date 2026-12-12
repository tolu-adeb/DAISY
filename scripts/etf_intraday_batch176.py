"""Batch 176 (docs/29, "Batch 176: ETF books, entry time and intraday stop"), server runner, protocol v3.3. Registered first.

Toluwani chose (Dec 11 2026, decision card) to run both tests on the two ETF paper books that trade at the close:

  tlt_month_end   batch 3: long TLT for the last five trading days of each month
  rebal_flow_ls   batch 5: long TLT / short SPY (or the reverse) over the same five days, side set a day before entry

Each daily book is a run of "episodes": enter at the close of the day before the first held day, exit at the close of
the last held day. Four variants, fixed before any return is read (one trial each):

  <book>_am     both trades move from the close to 10:00 ET of the same session (fill = open of the 10:00 5-minute
                bar). The side of rebal_flow_ls is set at the close a day earlier, so nothing is seen early.
  <book>_stop   the daily book plus an intraday stop: at each 5-minute close while held, if the position's return
                since entry is at or below -2 x the standard deviation of the position's daily return over the 63
                sessions ending at the entry day, sell at the next bar's open and stay in T-bills until the next
                episode.
  <book>_ref    the daily book on the same data: report only, not a trial.

Prices inside the day: the adjusted daily close times (5-minute price / that session's last 5-minute close), so
dividends and the auction gap do not leak in. A session without all 78 bars for a leg has no intraday price: the _am
trade falls back to that day's close and the stop is not checked that day (both counted). Costs per side as
registered for the daily books (SPY 0.75, TLT 2.0 bps), borrow 0.5% a year on shorts, 2x and 3x reported. T-bill
drag and borrow are charged for each night a position is held.

Window: 2016-01-04 to 2025-06-30 (later sealed), scored from 2016-07-01. A variant "beats the daily book" only if
the paired daily difference (variant minus daily) has t >= 2.0 AND its since-2020 Sharpe is above the daily book's;
it also gets the usual tier. Prior view, written first: the books decide nothing inside the day, so entry time
should be execution noise, and stops on five-day holds usually cut return. Variants of batches 3 and 5: a pass would
be labelled "hindsight variant". Trials 4.

  cd ~/abg-next && .venv/bin/python scripts/etf_intraday_batch176.py fingerprint | fetch | run
  python scripts/etf_intraday_batch176.py selftest
Writes research/books/batch176.json and batch176_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import etf_books_batch as B3  # noqa: E402
import flow_batch5 as B5  # noqa: E402
import intraday_batch27 as B27  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NB = B27.NBARS
SPEC = {
    "batch": "batch176", "protocol": "v3.3", "symbols": ["SPY", "TLT"],
    "since": "2016-01-04", "alpaca_to": "2025-06-30", "holdout_from": "2025-07-01", "score_from": "2016-07-01",
    "books": {"tlt_month_end": B3.SPEC["books"]["tlt_month_end"], "rebal_flow_ls": B5.SPEC["books"]["rebal_flow_ls"]},
    "modes": ["ref", "am", "stop"], "am_slot": 6, "stop": {"k": 2.0, "window": 63},
    "bps": {"SPY": 0.75, "TLT": 2.0}, "borrow_pa": 0.005,
    "beats": {"paired_t": 2.0, "recent_sharpe_above_daily": True},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 567, "this_batch": 4, "alpha": 0.05},
}
NAMES = [f"{b}_{m}" for b in SPEC["books"] for m in SPEC["modes"]]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 176 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def weights(close: pd.DataFrame, book: str) -> pd.DataFrame:
    """The daily book's weights: row d is held over day d (entered at the close before)."""
    if book == "tlt_month_end":
        _, e_pos = B3.month_pos(close.index)
        return pd.DataFrame({"TLT": (e_pos < SPEC["books"][book]["last_days"]).astype(float)}, index=close.index)
    return B5.flow_weights(close[["SPY", "TLT"]], SPEC["books"][book])


def intraday(close: pd.DataFrame, mats: dict) -> dict:
    """Per symbol, days x 78 adjusted prices at each bar's close and open (NaN rows where the session is not full)."""
    out = {}
    for sym, m in mats.items():
        scale = (close[sym].reindex(m["days"]) / m["close"][NB - 1])
        out[sym] = {"c": m["close"].mul(scale, axis=0).reindex(close.index), "o": m["open"].mul(scale, axis=0).reindex(close.index)}
    return out


def simulate(close: pd.DataFrame, W: pd.DataFrame, px: dict, rf: pd.Series, mode: str) -> tuple[pd.Series, pd.Series, dict]:
    """Daily net return, daily cost and counts for one book in one mode ("ref", "am", "stop")."""
    idx, cols = close.index, [c for c in W.columns]
    C = close[cols].to_numpy()
    w = W.reindex(idx).fillna(0.0).to_numpy()
    bps = np.array([SPEC["bps"][c] for c in cols]) / 1e4
    rfa = rf.reindex(idx).fillna(0.0).to_numpy()
    pnl, cost, held = np.zeros(len(idx)), np.zeros(len(idx)), np.zeros((len(idx), len(cols)))
    info = {"episodes": 0, "stops": 0, "fallback_to_close": 0, "days_no_intraday": 0}
    Pc = [px[c]["c"].to_numpy() for c in cols] if mode != "ref" else None
    Po = [px[c]["o"].to_numpy() for c in cols] if mode != "ref" else None
    slot = SPEC["am_slot"]

    def at_open(d: int, k: int):
        p = np.array([Po[j][d, k] for j in range(len(cols))])
        return p if np.isfinite(p[we != 0]).all() else None

    i = 1
    while i < len(idx):
        if not w[i].any() or w[i - 1].any():
            i += 1
            continue
        h0 = i
        while i + 1 < len(idx) and (w[i + 1] == w[h0]).all():
            i += 1
        h1, E, we = i, h0 - 1, w[h0]
        i += 1
        if not np.isfinite(C[E:h1 + 1][:, we != 0]).all():
            continue
        info["episodes"] += 1
        side = np.abs(we) @ bps
        entry, exit_px, x_day = C[E], C[h1], h1
        if mode == "am":
            p = at_open(E, slot)
            if p is None:
                info["fallback_to_close"] += 1
            else:
                entry = p
                pnl[E] += we[we != 0] @ (C[E][we != 0] / p[we != 0] - 1)
            p = at_open(h1, slot)
            if p is None:
                info["fallback_to_close"] += 1
            else:
                exit_px = p
        if mode == "stop":
            hist = pos_ret_like(close[cols], we, E)
            lim = -SPEC["stop"]["k"] * hist if hist is not None else None
            for d in range(h0, h1 + 1):
                if lim is None:
                    break
                bars = np.array([Pc[j][d] for j in range(len(cols))])[we != 0]          # legs x 78
                if not np.isfinite(bars).all():
                    info["days_no_intraday"] += 1
                    continue
                cum = (we[we != 0][:, None] * (bars / C[E][we != 0][:, None] - 1)).sum(axis=0)
                hit = np.nonzero(cum[:NB - 1] <= lim)[0]
                p = at_open(d, int(hit[0]) + 1) if len(hit) else None
                if p is not None:
                    exit_px, x_day = p, d
                    info["stops"] += 1
                    break
        nz = we != 0
        for d in range(h0, x_day + 1):
            held[d] = we
            last = exit_px[nz] if d == x_day else C[d][nz]
            first = entry[nz] if d == h0 else C[d - 1][nz]
            if mode == "am" and d == h0:
                first = C[E][nz]                                                    # day E's part is already booked
            pnl[d] += we[nz] @ (last / first - 1)
        cost[E] += side
        cost[x_day] += side
    borrow = (-np.clip(held, None, 0)).sum(axis=1) * SPEC["borrow_pa"] / 252
    net = rfa + pnl - held.sum(axis=1) * rfa - cost - borrow
    live = close[cols].pct_change(fill_method=None).notna().all(axis=1).to_numpy()
    return pd.Series(np.where(live, net, np.nan), index=idx), pd.Series(cost, index=idx), info


def pos_ret_like(close: pd.DataFrame, we: np.ndarray, E: int) -> float | None:
    """Standard deviation of this position's daily return over the window of sessions ending at the entry day."""
    n = SPEC["stop"]["window"]
    r = (close.pct_change(fill_method=None).iloc[max(E - n + 1, 1):E + 1].to_numpy() * we).sum(axis=1)
    return float(np.std(r, ddof=1)) if len(r) == n and np.isfinite(r).all() and np.std(r) > 0 else None


def build(close: pd.DataFrame, mats: dict, rf: pd.Series) -> tuple[dict, dict, dict]:
    px = intraday(close, mats)
    net, cost, info = {}, {}, {}
    for book in SPEC["books"]:
        W = weights(close, book)
        for mode in SPEC["modes"]:
            k = f"{book}_{mode}"
            net[k], cost[k], info[k] = simulate(close, W, px, rf, mode)
    return net, cost, info


def fetch(s, data: Path) -> dict:
    from abg.research_bot.intraday import MinuteStore, backfill
    st = MinuteStore.for_data_dir(data)
    out = backfill(st, s.alpaca_key_id, s.alpaca_secret_key, tuple(SPEC["symbols"]), SPEC["since"])
    cov = {}
    for sym in SPEC["symbols"]:
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        n = df.groupby(df.index.normalize()).size() if len(df) else pd.Series(dtype=int)
        cov[sym] = {"sessions": int(len(n)), "full_sessions": int((n == NB).sum())} if len(n) else "not in data"
    st.close()
    folder = data / "research" / "etf_intraday"
    folder.mkdir(parents=True, exist_ok=True)
    C, _ = B3.fetch_alpaca(s, SPEC["symbols"], SPEC, SPEC["since"][:8] + "01", SPEC["alpaca_to"] + "T23:59:59Z")
    C.to_csv(folder / "alp_close.csv")
    return {"errors": {k: v for k, v in out["by_symbol"].items() if v.get("error")} or None, "coverage": cov,
            "daily": {c: [str(C[c].dropna().index[0].date()), str(C[c].dropna().index[-1].date()), int(C[c].notna().sum())] for c in C.columns}}


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def paired_t(a: pd.Series, b: pd.Series) -> dict:
    d = (a - b).dropna()
    sd = float(d.std())
    return {"diff_pa": round(float(d.mean() * 252), 5), "t": round(float(d.mean() / sd * math.sqrt(len(d))), 2) if sd > 0 else None,
            "days_different": int((d.abs() > 1e-12).sum())}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/etf_intraday_batch176.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 176 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    if argv[0] == "fetch":
        print("FETCH " + json.dumps(fetch(s, data), default=str))
        return
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.research_bot.intraday import MinuteStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    RG.require_clean()
    RG.assert_not_run(name="batch176", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch176.json"
    if res_file.exists():
        sys.exit("batch 176 already ran; a rerun would be a new trial")
    mdb, daily = data / "research_bot" / "minute.sqlite3", data / "research" / "etf_intraday" / "alp_close.csv"
    need = [mdb, daily, data / "research" / "dtb3.csv"]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing (run fetch first): " + ", ".join(missing))
    prov = RG.provenance(Path(__file__), need, base=data)
    cut = pd.Timestamp(SPEC["holdout_from"])
    close = pd.read_csv(daily, index_col=0, parse_dates=True)[SPEC["symbols"]].sort_index()
    close = close[close.index < cut]                                              # nothing from the holdout is read
    st = MinuteStore(mdb)
    mats = {}
    for sym in SPEC["symbols"]:
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        if df.empty:
            sys.exit(f"{sym}: not in data (no 5-minute bars)")
        mats[sym] = B27.day_matrices(df)
    st.close()
    idx = close.index
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy_ret = close["SPY"].pct_change(fill_method=None)
    net, cost, info = build(close, mats, rf)
    bar, n_tr = ledger_bar(), SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    sf = pd.Timestamp(SPEC["score_from"])
    full = {sym: int(len(mats[sym]["days"])) for sym in mats}
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "full_5min_sessions": full, "daily_sessions": int(len(idx)), "info": info, "results": {}, "regimes": {}, "provenance": prov}
    for k in NAMES:
        r = net[k][net[k].index >= sf].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_t": a.get("alpha_t"), "dsr": q.get("dsr")})
        stt = CS.stress(r, cost[k].reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(k, stt)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        ref = k.endswith("_ref")
        sc["role"] = "reference (daily book), not a trial" if ref else "trial"
        sc["hindsight"] = "variant of batch 3/5's books"
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        net[k].dropna().rename("ret").to_csv(folder / f"batch176_{k}.csv", header=True)
    for k in NAMES:
        sc, rk = res["results"][k], k.rsplit("_", 1)[0] + "_ref"
        if k == rk:
            continue
        sc["vs_daily"] = paired_t(net[k][net[k].index >= sf], net[rk][net[rk].index >= sf])
        sc["beats_daily_book"] = bool((sc["vs_daily"]["t"] or -9) >= SPEC["beats"]["paired_t"]
                                      and (sc["recent_wf_sharpe"] or -9) > (res["results"][rk]["recent_wf_sharpe"] or 9))
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch176", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 176: ETF books traded at 10:00 instead of the close; intraday stop on the ETF books")
    keys = ("role", "from", "recent_wf_sharpe", "recent_wf_se", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "recent_max_dd",
            "full_wf_sharpe", "full_max_dd", "alpha_t", "dsr", "tier_v33", "vs_daily", "beats_daily_book", "cost_text")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "full_5min_sessions", "daily_sessions")}))
    print("INFO " + json.dumps(info))
    for k in NAMES:
        print(json.dumps({"name": k, **{x: res["results"][k].get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Synthetic bars: the reference equals the registered daily books; no intraday data makes _am the daily book; a stop
    that cannot trigger equals the daily book; a tight stop triggers, only cuts exposure, and never trades later."""
    bars = {"SPY": B27._fake_bars(5, 420, 0.0), "TLT": B27._fake_bars(6, 420, 0.0)}
    mats = {k: B27.day_matrices(v) for k, v in bars.items()}
    close = pd.DataFrame({k: m["close"][NB - 1] * (1 + 0.0003 * np.arange(len(m["days"]))) for k, m in mats.items()})
    rf = pd.Series(0.0001, index=close.index)
    ret = close.pct_change(fill_method=None)
    net, cost, info = build(close, mats, rf)
    _, e_pos = B3.month_pos(close.index)
    want = B3.calendar_book(ret["TLT"], e_pos < 5, rf, SPEC["bps"]["TLT"]).where(ret["TLT"].notna())
    a, b = net["tlt_month_end_ref"].iloc[1:-1], want.iloc[1:-1]
    assert np.allclose(a, b, atol=1e-12), "reference tlt_month_end differs from batch 3's book"
    want = B5.held_book(ret[["SPY", "TLT"]], weights(close, "rebal_flow_ls"), rf, SPEC["bps"], SPEC["borrow_pa"])
    assert np.allclose(net["rebal_flow_ls_ref"].iloc[1:-1], want.iloc[1:-1], atol=1e-12), "reference rebal_flow_ls differs from batch 5's book"
    empty = {k: {**m, "close": m["close"].iloc[:0], "open": m["open"].iloc[:0], "days": m["days"][:0]} for k, m in mats.items()}
    n0, _, i0 = build(close, empty, rf)
    for bk in SPEC["books"]:
        assert np.allclose(n0[f"{bk}_am"].dropna(), n0[f"{bk}_ref"].dropna()), "am without intraday data is not the daily book"
        assert np.allclose(n0[f"{bk}_stop"].dropna(), n0[f"{bk}_ref"].dropna()) and i0[f"{bk}_stop"]["stops"] == 0
        d = (net[f"{bk}_am"] - net[f"{bk}_ref"]).dropna()
        assert (d.abs() > 1e-12).sum() > 0 and abs(d.sum()) < 0.5, "am never differed from the daily book"
        assert info[f"{bk}_am"]["fallback_to_close"] == 0
    k0 = SPEC["stop"]["k"]
    try:
        SPEC["stop"]["k"] = 1e6
        far, _, fi = build(close, mats, rf)
        SPEC["stop"]["k"] = 0.05
        tight, tc, ti = build(close, mats, rf)
    finally:
        SPEC["stop"]["k"] = k0
    for bk in SPEC["books"]:
        assert fi[f"{bk}_stop"]["stops"] == 0 and np.allclose(far[f"{bk}_stop"].dropna(), far[f"{bk}_ref"].dropna())
        assert ti[f"{bk}_stop"]["stops"] > 0
        assert abs(tc[f"{bk}_stop"].sum() - cost[f"{bk}_ref"].sum()) < 1e-12, "a stop changed the number of trades"
    print(json.dumps({"info": info, "tight_stops": {b: ti[f"{b}_stop"]["stops"] for b in SPEC["books"]},
                      "episodes": {b: info[f"{b}_ref"]["episodes"] for b in SPEC["books"]}}))
    print("selftest ok")


if __name__ == "__main__":
    main()
