"""Batch 13 (docs/29, "Batch 13: post-earnings drift on the announcement return"), server run (needs the SEC 8-K
archive and the test store). Registered before it runs. Bars from 2025-07-01 (the holdout) are never read.

Post-earnings-announcement drift without analyst estimates (Brandt, Kishore, Santa-Clara & Venkatachalam 2008; Chan,
Jegadeesh & Lakonishok 1996): a stock's abnormal return over its earnings release keeps drifting the same way for weeks.

  events      every 8-K item 2.02 of each S&P core name (batch 8's loader and session rule: a release at or after
              16:00 New York time belongs to the next session). E = the release session.
  surprise    EAR = the stock's return minus SPY's from the close of E-2 to the close of E+1 (three sessions).
  rank        at the close of E+1, the EAR is compared with every EAR of the past 252 sessions (all names, known by
              then): top fifth -> long, bottom fifth -> short. Flat until 252 sessions of EARs exist.
  hold        from the close of E+1 for 60 sessions (E+2 .. E+61). Each open position has a FIXED weight 1/K per side,
              K = that side's average open count over the past 252 sessions (known in advance, at least 10), each side
              capped at 1x gross; a side with fewer than 10 open positions is flat.
  book        pead_ear_60d = long leg - short leg (both stocks; no index hedge). 5 bps a side, borrow 0.5% a year,
              T-bills on the rest (batch 3's accounting via held_book).
  prices      the test store's daily closes for the S&P core (today's members: survivors; both legs share the bias).

  cd ~/abg-next && .venv/bin/python scripts/pead_batch13.py fingerprint
  cd ~/abg-next && .venv/bin/python scripts/pead_batch13.py run
Writes <data>/research/books/pead_batch13.json and pead13_book.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import stats, yearly  # noqa: E402
from flow_batch5 import held_book  # noqa: E402
from eap_batch8 import event_sessions, load_events  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "pead_batch13", "holdout_from": "2025-07-01", "after_close_hour_ny": 16,
    "ear": {"from": -2, "to": 1}, "rank_window": 252, "quantile": 0.2, "hold": 60, "min_open": 10, "side_cap": 1.0,
    "bps": 5.0, "borrow_pa": 0.005,
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "keeper": {"sharpe": 1.1},
    "pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 135, "this_batch": 1, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 13 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    lg = (sp or SPEC)["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def signals(close: pd.DataFrame, spy: pd.Series, ev_sessions: dict[str, pd.Series], sp: dict) -> pd.DataFrame:
    """One row per release: name, E position, EAR, and the side (+1/-1/0) decided at the close of E+1."""
    idx = close.index
    a, b = sp["ear"]["from"], sp["ear"]["to"]
    rows = []
    for name, sess in ev_sessions.items():
        if name not in close:
            continue
        c = close[name].to_numpy()
        s = spy.reindex(idx).to_numpy()
        for e in idx.get_indexer(pd.DatetimeIndex(sess.dropna().unique())):
            if e < 0 or e + a < 0 or e + b >= len(idx):
                continue
            p0, p1, q0, q1 = c[e + a], c[e + b], s[e + a], s[e + b]
            if np.isnan([p0, p1, q0, q1]).any() or p0 <= 0 or q0 <= 0:
                continue
            rows.append((name, e, (p1 / p0 - 1) - (q1 / q0 - 1)))
    df = pd.DataFrame(rows, columns=["name", "e", "ear"]).sort_values("e").reset_index(drop=True)
    side = np.zeros(len(df))
    dec = df["e"].to_numpy() + b                                    # decided at the close of E+1
    ear = df["ear"].to_numpy()
    for i in range(len(df)):
        past = ear[(dec < dec[i]) & (dec >= dec[i] - sp["rank_window"])]   # EARs known before this one
        if len(past) < 200 or dec[0] > dec[i] - sp["rank_window"]:
            continue
        lo, hi = np.quantile(past, [sp["quantile"], 1 - sp["quantile"]])
        side[i] = 1.0 if ear[i] >= hi else (-1.0 if ear[i] <= lo else 0.0)
    df["decide"], df["side"] = dec, side
    return df


def weights(close: pd.DataFrame, sig: pd.DataFrame, sp: dict) -> tuple[pd.DataFrame, dict]:
    idx, n = close.index, len(close.index)
    L = pd.DataFrame(0.0, index=idx, columns=close.columns)
    S = L.copy()
    for r in sig[sig["side"] != 0].itertuples():
        lo, hi = r.decide + 1, min(n, r.decide + 1 + sp["hold"])        # held on sessions E+2 .. E+61
        if lo >= n:
            continue
        tgt = L if r.side > 0 else S
        tgt.iloc[lo:hi, tgt.columns.get_loc(r.name)] = 1.0
    live = close.notna() & close.shift(1).notna()
    L, S = L.where(live, 0.0), S.where(live, 0.0)
    out = {}
    for nm, M in (("long", L), ("short", S)):
        cnt = M.sum(axis=1)
        K = cnt.rolling(252, min_periods=252).mean().shift(1).clip(lower=sp["min_open"])
        on = (cnt >= sp["min_open"]) & K.notna()
        w = M.div(K, axis=0).where(on, 0.0).fillna(0.0)
        g = w.sum(axis=1)
        out[nm] = w.mul((sp["side_cap"] / g).clip(upper=1.0).fillna(1.0), axis=0)
        out[f"{nm}_open_avg"] = round(float(cnt[on].mean()), 1) if on.any() else None
    return out["long"] - out["short"], {"long_open_avg": out["long_open_avg"], "short_open_avg": out["short_open_avg"]}


def study(close: pd.DataFrame, events: dict[str, pd.Series], spy: pd.Series, tbill_pa: pd.Series, sp: dict | None = None) -> dict:
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    spy = spy[spy.index < cut]
    close = close[close.index < cut].reindex(spy.index)
    rf = tbill_pa.reindex(close.index).ffill().fillna(0.0) / 252
    ev = {k: event_sessions(v, close.index, sp["after_close_hour_ny"]) for k, v in events.items() if k in close}
    sig = signals(close, spy, ev, sp)
    W, info = weights(close, sig, sp)
    ret = close.pct_change(fill_method=None)
    bk = held_book(ret.fillna(0.0), W, rf, {c: sp["bps"] for c in close.columns}, sp["borrow_pa"])
    active = (W.abs().sum(axis=1) > 0)
    bk = bk.where(active.cummax())
    st = stats(bk, rf)
    bar = ledger_bar(sp)
    p, c = sp["pass"], sp["candidate"]
    ok = "note" not in st and st["sharpe"] >= c["sharpe"] and min(st["halves_sharpe"]) > 0 and st["t"] >= c["t"]
    ch = {} if "note" in st else {"sharpe": st["sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
                                  "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar}
    spr = spy.pct_change(fill_method=None)
    r = bk.dropna()
    res = {"batch": sp["batch"], "fingerprint": fingerprint(), "ledger_t_bar": bar,
           "trials_after": sp["ledger"]["before"] + sp["ledger"]["this_batch"],
           "events": int(len(sig)), "signals_long": int((sig["side"] > 0).sum()), "signals_short": int((sig["side"] < 0).sum()),
           **info, "names": int(close.shape[1]),
           "book": {**st, "checks": ch, "verdict": "passes" if ch and all(ch.values()) else "fails", "candidate": bool(ok),
                    "keeper": bool(ok and st["sharpe"] >= sp["keeper"]["sharpe"] and st["t"] >= bar),
                    "corr_spy_daily": round(float(r.corr(spr.reindex(r.index))), 3) if len(r) > 120 else None,
                    "avg_gross": round(float(W.abs().sum(axis=1)[active].mean()), 2) if active.any() else None,
                    "years_ret": yearly(bk)}}
    try:
        from sharpe_windows import window_table
        res["sharpe_table"] = {"SPY": window_table(spr, rf, sp["holdout_from"]), "pead_ear_60d": window_table(bk, rf, sp["holdout_from"])}
    except Exception as e:
        res["sharpe_table_error"] = repr(e)
    res["_series"] = bk
    return res


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/pead_batch13.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 13 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    res_file = folder / f"{SPEC['batch']}.json"
    if res_file.exists():
        sys.exit("this batch already ran; a rerun would be a new trial. Register a new batch instead")
    events = load_events(data / "research" / "news" / "news.sqlite", SPEC["holdout_from"])
    store = BarStore.from_settings(s)
    syms = [x for x in Universe.load(store).stocks if x != "SPY" and x in events]
    frames = {}
    for x in syms:
        f = store.frame(x)
        if len(f):
            frames[x] = f["close"][f.index < SPEC["holdout_from"]]
    close = pd.DataFrame(frames)
    spy = store.frame("SPY")["close"]
    res = study(close, events, spy, tbill(data / "research" / "dtb3.csv"))
    bk = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    bk.dropna().rename("ret").to_csv(folder / "pead13_book.csv", header=True)
    print("YEARS " + json.dumps(res["book"]["years_ret"]))
    slim = {k: v for k, v in res.items() if k not in ("book", "sharpe_table")}
    slim["book"] = {x: res["book"].get(x) for x in ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd",
                                                    "corr_spy_daily", "avg_gross", "candidate", "checks", "verdict", "keeper")}
    print(json.dumps(slim, default=str))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
