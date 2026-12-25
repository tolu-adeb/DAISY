"""Stock long-short batch 4 (docs/29, "Stock long-short batch 4"): three market-neutral stock books on a moving,
survivor-free pool, plus one blend with every candidate so far. Registered before it runs. Needs ETF books batch 3
to have run first (it reads that batch's Alpaca ETF bars and its candidate books).

Pool: the wide pool's Alpaca bars (scripts/composite_wide_test.py prepare: every US common stock, active or no longer
trading, adjusted for splits and dividends, 2018-06-01 to 2025-06-30). At each month end the pool is the 500 names
with the largest median dollar volume over the last 20 sessions, among those with a close of $5 or more and 273
sessions of history. A name that stops trading earns nothing after its last bar (a delisting loss after the last
bar is not in data, which flatters the long leg of a reversal book; stated now).

Sector: at each month end every pool name is matched to the one of nine SPDR sector ETFs its last 252 daily returns
correlate with most, and its beta to that ETF is measured over the same days. No outside sector map is needed.

  resid_rev_weekly   5-session sector-residual return; long the worst tenth, short the best tenth, equal weight,
                     decided at each week's last close and traded on the next close
  resid_mom_monthly  sector-residual return from 252 to 21 sessions back, divided by the residuals' volatility
                     (Blitz-Huij-Martens); long the best tenth, short the worst tenth, monthly, next close
  bab_ls             beta to SPY over 252 sessions, shrunk 0.6/0.4 toward 1; long the lowest fifth and short the
                     highest fifth, each leg scaled to a beta of 1 (Frazzini-Pedersen), monthly, next close
  blend_all_cands    SPY plus every book (batch 3 or 4) that clears the candidate bars, with batch 3's blend rule

Costs 5 bps a side, borrow 0.5% a year, 1.5% a year on gross above 1x, T-bills on the rest (batch 3's accounting).

  cd ~/abg-next && .venv/bin/python scripts/stock_ls_batch.py fingerprint
  cd ~/abg-next && .venv/bin/python scripts/stock_ls_batch.py run

Writes <data>/research/books/stock_batch4.json and stock4_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import SECTORS, blend, drift_book, period_end, stats, yearly  # noqa: E402
from statistics import NormalDist  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "stock_batch4", "holdout_from": "2025-07-01", "pool_n": 500, "min_price": 5.0, "min_history": 273,
    "dv_window": 20, "beta_window": 252, "sector_etfs": SECTORS,
    "books": {
        "resid_rev_weekly": {"look": 5, "frac": 0.10, "rebalance": "week", "lag": 1},
        "resid_mom_monthly": {"look": 252, "skip": 21, "frac": 0.10, "min_obs": 200, "rebalance": "month", "lag": 1},
        "bab_ls": {"shrink": 0.6, "frac": 0.20, "leg_cap": 2.0, "rebalance": "month", "lag": 1},
    },
    "bps": 5.0, "borrow_pa": 0.005, "spread_pa": 0.015,
    "blend": {"vol_window": 252, "target_vol": 0.10, "gross_cap": 2.0, "rebalance_bps": 2.0, "min_books": 2},
    "candidate": {"sharpe": 0.4, "halves_positive": True, "t": 2.0},
    "blend_pass": {"sharpe": 1.2, "halves_min": 0.8, "max_dd": -0.15},
    "ledger": {"before": 95, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Stock long-short batch 4 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar(sp: dict | None = None) -> float:
    lg = (sp or SPEC)["ledger"]
    return round(NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"]))), 2)


def month_maps(C: pd.DataFrame, V: pd.DataFrame, E: pd.DataFrame, spy: pd.Series, sp: dict) -> dict:
    """For each month end: pool names, matched sector ETF, beta to it and beta to SPY. Trailing data only."""
    R = C.pct_change(fill_method=None)
    RE = E.pct_change(fill_method=None)
    rs = spy.pct_change(fill_method=None)
    dv = (C * V).rolling(sp["dv_window"], min_periods=sp["dv_window"] // 2).median()
    hist = C.notna().cumsum()
    Q = B22.quoted_frame(C)
    out = {}
    win = sp["beta_window"]
    for i in np.flatnonzero(period_end(C.index, "month")):
        if i < win:
            continue
        d = C.index[i]
        ok = (Q.iloc[i] >= sp["min_price"]) & (hist.iloc[i] >= sp["min_history"]) & dv.iloc[i].notna()
        names = dv.iloc[i][ok].nlargest(sp["pool_n"]).index
        if len(names) < 100:
            continue
        x = R.iloc[i - win + 1:i + 1][names]
        e = RE.iloc[i - win + 1:i + 1]
        m = rs.iloc[i - win + 1:i + 1]
        good = x.notna().sum() >= int(win * 0.8)
        x = x.loc[:, good]
        xs = (x - x.mean()) / x.std()
        es = (e - e.mean()) / e.std()
        corr = pd.DataFrame(np.nan_to_num(xs.fillna(0).to_numpy()).T @ np.nan_to_num(es.to_numpy()) / (len(x) - 1),
                            index=x.columns, columns=e.columns)
        sec = corr.idxmax(axis=1)
        beta_s = pd.Series({s: float(x[s].cov(e[sec[s]]) / e[sec[s]].var()) for s in x.columns})
        beta_m = x.apply(lambda c: c.cov(m) / m.var())
        out[d] = {"names": list(x.columns), "sector": sec, "beta_s": beta_s, "beta_m": beta_m}
    return out


def ls_weights(score: pd.Series, frac: float, cols, long_low: bool) -> np.ndarray:
    score = score.dropna()
    n = max(int(len(score) * frac), 1)
    o = score.sort_values()
    lo, hi = o.index[:n], o.index[-n:]
    w = pd.Series(0.0, index=cols)
    long_, short_ = (lo, hi) if long_low else (hi, lo)
    w[long_], w[short_] = 1.0 / n, -1.0 / n
    return w.to_numpy()


def build_books(C: pd.DataFrame, V: pd.DataFrame, E: pd.DataFrame, spy: pd.Series, sp: dict | None = None) -> tuple[pd.DataFrame, dict]:
    sp = sp or SPEC
    maps = month_maps(C, V, E, spy, sp)
    months = sorted(maps)
    ever = sorted({s for m in maps.values() for s in m["names"]})
    C = C[ever]
    R = C.pct_change(fill_method=None)
    RE = E.pct_change(fill_method=None)
    rs = spy.pct_change(fill_method=None)
    bk = sp["books"]
    tg = {k: pd.DataFrame(np.nan, index=C.index, columns=ever) for k in bk}
    # weekly residual reversal: uses the latest month-end map at or before the decision day
    b = bk.get("resid_rev_weekly")
    for i in (np.flatnonzero(period_end(C.index, "week")) if b else []):
        d = C.index[i]
        past = [m for m in months if m <= d]
        if not past or i < b["look"]:
            continue
        mp = maps[past[-1]]
        names = mp["names"]
        r = R.iloc[i - b["look"] + 1:i + 1][names]
        es = RE.iloc[i - b["look"] + 1:i + 1][mp["sector"].reindex(names).to_list()].to_numpy()
        res = r.to_numpy() - es * mp["beta_s"].reindex(names).to_numpy()
        valid = np.isfinite(res).sum(axis=0) >= b["look"] - 1
        sc = pd.Series(np.where(valid, np.nansum(res, axis=0), np.nan), index=names)
        tg["resid_rev_weekly"].iloc[i] = ls_weights(sc, b["frac"], ever, long_low=True)
    b = bk.get("resid_mom_monthly")
    for d in (months if b else []):
        i = C.index.get_loc(d)
        if i < b["look"]:
            continue
        mp = maps[d]
        names = mp["names"]
        r = R.iloc[i - b["look"] + 1:i - b["skip"] + 1][names]
        e = RE.iloc[i - b["look"] + 1:i - b["skip"] + 1]
        sc = {}
        for s in names:
            y, x = r[s], e[mp["sector"][s]]
            ok = y.notna() & x.notna()
            if ok.sum() < b["min_obs"]:
                continue
            y, x = y[ok], x[ok]
            beta = float(np.cov(y, x)[0, 1] / x.var())
            u = y - beta * x
            sc[s] = float(u.sum() / (u.std() * math.sqrt(len(u)))) if u.std() > 0 else np.nan
        tg["resid_mom_monthly"].iloc[i] = ls_weights(pd.Series(sc), b["frac"], ever, long_low=False)
    b = bk.get("bab_ls")
    for d in (months if b else []):
        i = C.index.get_loc(d)
        mp = maps[d]
        bm = (b["shrink"] * mp["beta_m"] + (1 - b["shrink"])).dropna()
        n = max(int(len(bm) * b["frac"]), 1)
        o = bm.sort_values()
        lo, hi = o.index[:n], o.index[-n:]
        w = pd.Series(0.0, index=ever)
        w[lo] = min((1.0 / n) / max(o[lo].mean(), 0.1), b["leg_cap"] / n)
        w[hi] = -min((1.0 / n) / o[hi].mean(), b["leg_cap"] / n)
        tg["bab_ls"].iloc[i] = w.to_numpy()
    return tg, maps


def study(C, V, E, spy, tbill_pa, prior_books: dict[str, pd.Series], sp: dict | None = None) -> dict:
    sp = sp or SPEC
    cut = pd.Timestamp(sp["holdout_from"])
    C, V, E, spy = (x[x.index < cut] for x in (C, V, E, spy))         # nothing from the holdout is read
    rf = tbill_pa.reindex(C.index).ffill().fillna(0.0) / 252
    tg, maps = build_books(C, V, E, spy, sp)
    R = C[next(iter(tg.values())).columns].pct_change(fill_method=None)
    bps = {c: sp["bps"] for c in R.columns}
    books = {}
    gross = {}
    for k, t in tg.items():
        res = drift_book(R, t, rf, bps, {"default": sp["borrow_pa"]}, sp["spread_pa"], sp["books"][k]["lag"])
        books[k] = res["ret"]
        gross[k] = round(float(res["gross"][res["ret"].notna()].mean()), 2)
    books = pd.DataFrame(books)
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar(sp)
    out = {"batch": sp["batch"], "fingerprint": fingerprint(), "ledger_t_bar": bar, "trials_after": sp["ledger"]["before"] + sp["ledger"]["this_batch"],
           "pool_months": len(maps), "pool_names_ever": int(R.shape[1]), "books": {}, "blends": {}}
    cand = []
    for k in books.columns:
        st = stats(books[k], rf)
        c = sp["candidate"]
        ok = "note" not in st and st["sharpe"] >= c["sharpe"] and min(st["halves_sharpe"]) > 0 and st["t"] >= c["t"]
        r = books[k].dropna()
        out["books"][k] = {**st, "avg_gross": gross[k], "corr_spy_daily": round(float(r.corr(spy_ret.reindex(r.index))), 3) if len(r) > 120 else None,
                           "candidate": bool(ok), "clears_ledger_bar": bool(ok and st["t"] >= bar), "years_ret": yearly(books[k])}
        if ok:
            cand.append(k)
    out["spy"] = {**stats(spy_ret, rf), "years_ret": yearly(spy_ret)}
    allb = books.join(pd.DataFrame(prior_books).reindex(books.index)) if prior_books else books
    m = allb.join(spy_ret.rename("SPY"))
    out["corr_monthly"] = (((1 + m).groupby(m.index.to_period("M")).prod(min_count=1) - 1).corr().round(2)).to_dict()
    cols = ["SPY"] + list(prior_books) + cand
    bl = blend(m[cols], rf, sp["blend"])["ret"]
    bl = bl[bl.index >= bl.dropna().index[0]] if bl.notna().any() else bl
    st = stats(bl, rf)
    p = sp["blend_pass"]
    checks = {} if "note" in st else {"sharpe": st["sharpe"] >= p["sharpe"], "halves": min(st["halves_sharpe"]) >= p["halves_min"],
                                      "max_dd": st["max_dd"] >= p["max_dd"], "t": st["t"] >= bar}
    out["blends"]["blend_all_cands"] = {**st, "books": cols, "checks": checks, "verdict": "passes" if checks and all(checks.values()) else "fails",
                                        "gap_to_goal": None if "note" in st else round(st["sharpe"] - p["sharpe"], 3), "years_ret": yearly(bl),
                                        "spy_same_window": stats(spy_ret.reindex(bl.dropna().index), rf)}
    out["candidates"] = cand
    series = {**{f"book_{k}": books[k] for k in books.columns}, "blend_all_cands": bl}
    try:
        from sharpe_windows import window_table
        out["sharpe_table"] = {k: window_table(v, rf, sp["holdout_from"]) for k, v in {"SPY": spy_ret, **series}.items()}
    except Exception as e:
        out["sharpe_table_error"] = repr(e)
    out["_series"] = series
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/stock_ls_batch.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Stock long-short batch 4 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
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
    b3 = folder / "etf_batch3.json"
    wide = data / "research" / "wide"
    if not b3.exists() or not (wide / "close.pkl").exists():
        sys.exit("needs ETF books batch 3 run and the wide pool's bars (composite_wide_test.py prepare) first")
    C, V = pd.read_pickle(wide / "close.pkl"), pd.read_pickle(wide / "volume.pkl")
    EC = pd.read_pickle(data / "research" / "etf3" / "alp_close.pkl")
    C = C[C.index >= EC.index[0]]
    E = EC[SECTORS].reindex(C.index)
    spy = EC["SPY"].reindex(C.index)
    prior = {}
    for k in json.loads(b3.read_text()).get("candidates", []):
        f = folder / f"etf3_book_{k}.csv"
        if f.exists():
            prior[k] = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
    res = study(C, V, E, spy, tbill(data / "research" / "dtb3.csv"), prior)
    series = res.pop("_series")
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"stock4_{k}.csv", header=True)
    slim = {"trials_after": res["trials_after"], "ledger_t_bar": res["ledger_t_bar"], "candidates": res["candidates"],
            "pool_months": res["pool_months"], "pool_names_ever": res["pool_names_ever"],
            "books": {k: {x: v.get(x) for x in ("from", "years", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "avg_gross", "corr_spy_daily", "candidate")}
                      for k, v in res["books"].items()},
            "blend": {x: res["blends"]["blend_all_cands"].get(x) for x in ("from", "books", "sharpe", "t", "halves_sharpe", "cagr", "vol", "max_dd", "checks", "verdict", "gap_to_goal")},
            "spy_same_window": res["blends"]["blend_all_cands"]["spy_same_window"].get("sharpe")}
    print(json.dumps(slim, default=str))
    print("YEARS " + json.dumps({k: v["years_ret"] for k, v in {**res["books"], **res["blends"], "SPY": res["spy"]}.items()}))
    print("CORR " + json.dumps(res["corr_monthly"]))
    try:
        from sharpe_windows import as_text
        print(as_text(res["sharpe_table"]))
    except Exception as e:
        print("table:", repr(e))


if __name__ == "__main__":
    main()
