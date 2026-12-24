"""Batch 210: four versions of the weekly stock reversal (server, protocol v3.4, stocks). Toluwani's yes on the
card of Dec 23 2026 ("Yes, fix it and queue the tests"); rev_open added by his yes on the live entry card the same
night ("Yes, all three"). Four trials. HELD until stock batches restart (about Jan 5 2027).

Base: resid_rev_weekly_x_clean (batches 4, 6, 21), rules unchanged: top 500 by dollar volume, last week's return less the
matched sector ETF's, long the lowest tenth, short the highest tenth, picks on the week's last close, traded at the next
close. Its back-test Sharpe is 0.45 and its holdout is spent. Each trial changes ONE thing:
  rev_noearn    names with an 8-K item 2.02 (earnings release) filed from the session before the ranking week to the
                decision day are left out. A move on earnings is news and tends to continue; a move without news reverts.
  rev_neutral   the score is also taken net of its two-digit SIC group (groups of 5+), and the picks' weights get the
                smallest change that makes both dollars and SPY beta zero, then go back to 2x gross.
  rev_2wk       holds the average of this week's and last week's picks: half the book turns over each week.
  rev_open      the base's picks, traded at the next session's OPEN instead of its close. HINDSIGHT: the live entry
                report (0 trials, old pool, flat 5 bps) read 0.43 at the next open against 0.22 at the next close.
                The open is charged TWICE each stock's own half-spread (an assumption: quotes at the open are not in
                data); references at 1x and 3x, no trial. A day with no opening bar trades at the close before it,
                counted in INFO.
Costs: each stock's own Abdi-Ranaldo half-spread over the 21 sessions to the trade, floored at 0.02% a side (the rule of
Dec 8 2026 for short books); a day with too few bars pays that day's median, counted in INFO as assumed. Borrow 0.5% a
year and 1.5% a year on gross above 1x, as the base. References, no trial: the base at own spreads, and every book at
the base's flat 5 bps, because the estimator reads high on very liquid stocks (negative estimates are cut at zero).
Labels: the first three ideas are PUBLISHED (reversal without news; within-industry reversal; slower trading to save costs), and
rev_neutral was also prompted by the beta swings of the paper record, so every result is a VARIANT: a pass asks
Toluwani before paper, never auto. No sealed window is left, so new paper days are the only clean proof.
Expectations, written first: own-spread costs are 10-25% a year at 3.5x weekly turnover, so rev_noearn and rev_neutral
should read below 0.5 since 2020 and rev_2wk loses least to costs; at flat 5 bps each should read 0.4 to 0.9. A pass
would be a surprise. rev_open: 0.3 to 0.5 at flat 5 bps on this pool and below the base at twice its own spread. What we learn either way: whether the gross edge sits in the no-news names.

  cd ~/abg-next && .venv/bin/python scripts/reversal_batch210.py fingerprint | fetch | run | selftest
fetch writes research/reversal210/ohlc.pkl; run writes research/books/batch210.json and batch210_<book>.csv.
Research, not advice.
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
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import stock_ls_batch as S4  # noqa: E402
import stock_ls_batch6 as S6  # noqa: E402
from etf_books_batch import SECTORS, drift_book, period_end  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
RULE = S6.SPEC["batch4_books"]["resid_rev_weekly"]
SPEC = {
    "batch": "batch210", "protocol": "v3.4", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "base": {"book": "resid_rev_weekly_x", "rule": RULE, "spec": S6.SPEC["batch4_spec"]},
    "books": {"rev_noearn": {"drop_8k_item": "2.02", "sessions_before": 1}, "rev_neutral": {"sic_digits": 2, "min_group": 5, "zero": ["dollars", "beta_m"]},
              "rev_2wk": {"average_of_weeks": 2}, "rev_open": {"trade": "next open", "open_cost_mult": 2.0, "reference_mults": [1.0, 3.0]}},
    "spread": {"estimator": "abdi_ranaldo_2017", "window": 21, "min_pairs": 5, "half_floor": 0.0002, "missing": "median of the day"},
    "parity": {"file": "clean21_stock6_book_resid_rev_weekly_x.csv", "min_corr": 0.99},
    "variants": ["rev_noearn", "rev_neutral", "rev_2wk", "rev_open"],
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2017-01-01",
    "ledger": {"before": 603, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 210 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def s4_spec() -> dict:
    sp = copy.deepcopy(S4.SPEC)
    sp["books"] = {"resid_rev_weekly": copy.deepcopy(RULE)}
    return sp


def half_spreads(h: pd.DataFrame, l: pd.DataFrame, c: pd.DataFrame) -> pd.DataFrame:
    """borrow_cost_report.ar_spread / 2 for every name and day, from the window of bars that ends that day."""
    sp = SPEC["spread"]
    m, lc = (np.log(h) + np.log(l)) / 2, np.log(c)
    pair = ((lc - m) * (lc - m.shift(-1))).shift(1)            # the pair (t-1, t) is known on day t
    mean = pair.rolling(sp["window"] - 1, min_periods=sp["min_pairs"]).mean()
    return (np.sqrt((4 * mean).clip(lower=0.0)) / 2).clip(lower=sp["half_floor"])


def neutral(w: np.ndarray, beta: np.ndarray, gross: float) -> np.ndarray:
    """The smallest (least-squares) change to the picks' weights that zeroes dollars and beta, back at ``gross``."""
    on = w != 0
    X = np.column_stack([np.ones(on.sum()), beta[on]])
    out = np.zeros_like(w)
    out[on] = w[on] - X @ np.linalg.lstsq(X, w[on], rcond=None)[0]
    return out * gross / np.abs(out).sum()


def targets(C: pd.DataFrame, E: pd.DataFrame, maps: dict, earn: dict[str, np.ndarray], sic2: pd.Series) -> tuple[dict, dict]:
    """Weekly targets of the base and the three trials. ``earn``: symbol -> sorted earnings filing dates."""
    ever = sorted({s for m in maps.values() for s in m["names"]})
    R, RE = C[ever].pct_change(fill_method=None), E.pct_change(fill_method=None)
    months, look, frac = sorted(maps), RULE["look"], RULE["frac"]
    tg = {k: pd.DataFrame(np.nan, index=C.index, columns=ever) for k in ("base", *SPEC["books"])}
    b, g = SPEC["books"]["rev_noearn"], SPEC["books"]["rev_neutral"]
    dropped, prev = [], None
    for i in np.flatnonzero(period_end(C.index, "week")):
        d = C.index[i]
        past = [m for m in months if m <= d]
        if not past or i < look + b["sessions_before"]:
            continue
        mp = maps[past[-1]]
        names = mp["names"]
        r = R.iloc[i - look + 1:i + 1][names].to_numpy()
        e = RE.iloc[i - look + 1:i + 1][mp["sector"].reindex(names).to_list()].to_numpy()
        res = r - e * mp["beta_s"].reindex(names).to_numpy()
        ok = np.isfinite(res).sum(axis=0) >= look - 1
        sc = pd.Series(np.where(ok, np.nansum(res, axis=0), np.nan), index=names)
        w = S4.ls_weights(sc, frac, ever, long_low=True)
        tg["base"].iloc[i] = w
        a = np.datetime64(C.index[i - look + 1 - b["sessions_before"]])
        out = [s for s in names if s in earn and np.searchsorted(earn[s], np.datetime64(d), "right") > np.searchsorted(earn[s], a, "left")]
        dropped.append(len(out))
        tg["rev_noearn"].iloc[i] = S4.ls_weights(sc.drop(out), frac, ever, long_low=True)
        grp = sic2.reindex(names)
        by = sc.groupby(grp)
        net = sc - by.transform("mean").where(by.transform("count") >= g["min_group"]).fillna(0.0)
        wn = S4.ls_weights(net, frac, ever, long_low=True)
        tg["rev_neutral"].iloc[i] = neutral(wn, mp["beta_m"].reindex(ever).fillna(0.0).to_numpy(), float(np.abs(wn).sum()))
        tg["rev_2wk"].iloc[i] = w if prev is None else (w + prev) / 2
        prev = w
    tg["rev_open"] = tg["base"]                                # the same picks; only the trade moves (open_book)
    return tg, {"weeks": len(dropped), "earnings_names_left_out_per_week": round(float(np.mean(dropped)), 1) if dropped else None}


def own_cost_book(R: pd.DataFrame, tgt: pd.DataFrame, rf: pd.Series, half: pd.DataFrame, borrow: float, spread_pa: float, lag: int) -> pd.DataFrame:
    """etf_books_batch.drift_book with a cost a side per name and day; equal to it when the cost is flat (selftest)."""
    r, hs = R.fillna(0.0).to_numpy(), half.to_numpy()
    rfa, t = rf.reindex(R.index).fillna(0.0).to_numpy(), tgt.shift(lag).to_numpy()
    n, k = r.shape
    w, started = np.zeros(k), False
    out, turn = np.full(n, np.nan), np.zeros(n)
    for i in range(n):
        if started:
            x = float(w @ (r[i] - rfa[i]))
            out[i] = rfa[i] + x - float(-w.clip(max=0).sum()) * borrow / 252 - max(np.abs(w).sum() - 1, 0.0) * spread_pa / 252
            gr = 1 + rfa[i] + x
            w = w * (1 + r[i]) / gr if gr > 0 else w
        if not np.isnan(t[i]).all():
            new = np.nan_to_num(t[i])
            tr = np.abs(new - w)
            out[i] = (out[i] if started else rfa[i]) - float(tr @ hs[i])
            turn[i], w, started = tr.sum(), new, True
    return pd.DataFrame({"ret": out, "turnover": turn}, index=R.index)


def open_book(O: pd.DataFrame, C: pd.DataFrame, tgt: pd.DataFrame, rf: pd.Series, half: pd.DataFrame, borrow: float, spread_pa: float,
              mult: float) -> pd.DataFrame:
    """own_cost_book on a grid of opens and closes: a pick made at a close trades at the next open, where a side costs
    ``mult`` times the half-spread known the night before."""
    n = len(C)
    P, T, H = np.empty((2 * n, C.shape[1])), np.full((2 * n, C.shape[1]), np.nan), np.repeat(half.to_numpy(), 2, axis=0)
    P[0::2], P[1::2], T[1::2] = O.to_numpy(), C.to_numpy(), tgt.to_numpy()
    H[0::2] = half.shift(1).fillna(half).to_numpy() * mult
    b = own_cost_book(pd.DataFrame(P).pct_change(fill_method=None), pd.DataFrame(T), pd.Series(np.repeat(rf.reindex(C.index).fillna(0.0).to_numpy() / 2, 2)),
                      pd.DataFrame(H), borrow / 2, spread_pa / 2, 1)
    x = b["ret"].to_numpy().reshape(-1, 2)
    return pd.DataFrame({"ret": (1 + x[:, 0]) * (1 + x[:, 1]) - 1, "turnover": b["turnover"].to_numpy().reshape(-1, 2).sum(axis=1)}, index=C.index)


def earnings(data: Path, sic: dict, kept: set) -> dict[str, np.ndarray]:
    sym_of: dict[int, list] = {}
    for sym, v in sic.items():                                 # share classes of one company share its filings
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), []).append(sym)
    out = {}
    for cik, syms in sym_of.items():
        f = data / "research" / "sec_8k" / "cik" / f"{cik}.json"
        rows = json.loads(f.read_text()) if f.exists() else []
        ds = sorted({r["date"] for r in rows if SPEC["books"]["rev_noearn"]["drop_8k_item"] in {x.strip() for x in str(r["items"]).split(",")}})
        for s in syms if ds else []:
            out[s] = np.array(ds, dtype="datetime64[ns]")
    return out


def load(data: Path) -> tuple:
    end = pd.Timestamp(S26.SAMPLE_END)
    clean = data / "research" / S26.POOL
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C = C[C.index <= end]
    E = pd.read_pickle(data / "research" / S26.ETF / "alp_close.pkl").sort_index().reindex(C.index)
    V = V.reindex_like(C)
    return C, V, E, S4.month_maps(C, V, E[SECTORS], E["SPY"], s4_spec())


def fetch(s, data: Path) -> dict:
    """Daily open, high, low and close of every name the pool ever holds (spread estimates; the open for rev_open)."""
    import httpx
    out = data / "research" / "reversal210" / "ohlc.pkl"
    if out.exists() and "o" in pd.read_pickle(out):
        return {"ohlc": "cached"}
    maps = load(data)[3]
    syms = sorted({x for m in maps.values() for x in m["names"]})
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    got: dict = {k: {} for k in "ohlc"}
    with httpx.Client(timeout=120.0) as cl:
        for i in range(0, len(syms), 100):
            token = None
            while True:
                prm = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day", "start": "2016-01-01", "end": S26.SAMPLE_END + "T23:59:59Z",
                       "adjustment": "all", "feed": "sip", "limit": 10000, **({"page_token": token} if token else {})}
                for wait in (0.35, 2, 5, 15):
                    time.sleep(wait)
                    r = cl.get("https://data.alpaca.markets/v2/stocks/bars", params=prm, headers=ah)
                    if r.status_code == 200:
                        break
                r.raise_for_status()                           # an incomplete store is never written
                j = r.json()
                for sym, rows in (j.get("bars") or {}).items():
                    for b in rows or []:
                        for k in "ohlc":
                            got[k].setdefault(sym, {})[b["t"][:10]] = b[k]
                token = j.get("next_page_token")
                if not token:
                    break
    dfs = {}
    for k, v in got.items():
        dfs[k] = pd.DataFrame(v).sort_index()
        dfs[k].index = pd.to_datetime(dfs[k].index)
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.to_pickle(dfs, out)
    return {"symbols_asked": len(syms), "symbols_with_bars": int(dfs["c"].shape[1])}


def selftest() -> None:
    import borrow_cost_report as BC
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2020-01-01", periods=620)
    cols = [f"S{i:03d}" for i in range(120)]
    mk = pd.Series(rng.normal(0, 0.01, len(idx)), index=idx)
    walk = lambda n, sd: 50 * np.exp(np.cumsum(mk.to_numpy()[:, None] * rng.uniform(0.5, 1.5, n) + rng.normal(0, sd, (len(idx), n)), axis=0))  # noqa: E731
    C = pd.DataFrame(walk(len(cols), 0.01), index=idx, columns=cols)
    E = pd.DataFrame(walk(len(SECTORS) + 1, 0.004), index=idx, columns=["SPY", *SECTORS])
    V, rf = pd.DataFrame(1e6, index=idx, columns=cols), pd.Series(0.0001, index=idx)
    sp = s4_spec()
    ref, maps = S4.build_books(C, V, E[SECTORS], E["SPY"], sp)
    weeks = ref["resid_rev_weekly"].dropna(how="all").index
    d, w0 = weeks[-1], ref["resid_rev_weekly"].loc[weeks[-1]]
    star = w0.idxmax()                                         # a pick that reports on the decision day must be left out
    before = idx[idx.get_loc(d) - RULE["look"]]                # the session before the ranking week still counts
    second = w0.drop(star).idxmax()
    early = w0.idxmin()
    earn = {star: np.array([d], "datetime64[ns]"), second: np.array([before], "datetime64[ns]"),
            early: np.array([idx[idx.get_loc(before) - 1]], "datetime64[ns]")}
    sic2 = pd.Series([str(i % 4) for i in range(len(cols))], index=cols)
    tg, info = targets(C, E[SECTORS], maps, earn, sic2)
    pd.testing.assert_frame_equal(tg["base"], ref["resid_rev_weekly"], check_names=False)
    assert info["weeks"] == len(weeks)
    ne = tg["rev_noearn"].loc[d]
    assert ne[star] == 0 and ne[second] == 0 and ne[early] < 0
    wn = tg["rev_neutral"].loc[d]
    bm = maps[max(m for m in maps if m <= d)]["beta_m"].reindex(wn.index).fillna(0.0)
    assert abs(wn.sum()) < 1e-9 and abs(float(wn @ bm)) < 1e-9 and abs(wn.abs().sum() - 2) < 1e-9
    pd.testing.assert_series_equal(tg["rev_2wk"].loc[d], (w0 + ref["resid_rev_weekly"].loc[weeks[-2]]) / 2, check_names=False)
    R = C[ref["resid_rev_weekly"].columns].pct_change(fill_method=None)
    flat = pd.DataFrame(5e-4, index=idx, columns=R.columns)
    mine = own_cost_book(R, tg["base"], rf, flat, sp["borrow_pa"], sp["spread_pa"], 1)
    old = drift_book(R, tg["base"], rf, {c: 5.0 for c in R}, {"default": sp["borrow_pa"]}, sp["spread_pa"], 1)
    pd.testing.assert_frame_equal(mine, old[["ret", "turnover"]])
    Cb, cost = C[R.columns], float(mine["turnover"].sum()) * 5e-4
    op = open_book(Cb, Cb, tg["base"], rf, flat, sp["borrow_pa"], sp["spread_pa"], 1.0)     # open = that day's close: the base's own trade
    assert np.allclose(op["ret"].dropna(), mine["ret"].dropna(), atol=1e-4) and np.allclose(op["turnover"], mine["turnover"], atol=1e-6)   # half a day's financing apart
    twice = open_book(Cb, Cb, tg["base"], rf, flat, sp["borrow_pa"], sp["spread_pa"], 2.0)
    assert abs(float((op["ret"] - twice["ret"]).sum()) - cost) < 1e-3 * cost                # the open pays twice the spread
    d5 = pd.bdate_range("2021-01-04", periods=5)                                              # picked at the third close, bought at the next open
    c5, o5 = pd.DataFrame({"A": [100.0, 100, 100, 110, 110]}, index=d5), pd.DataFrame({"A": [100.0, 100, 100, 105, 110]}, index=d5)
    t5, z5 = pd.DataFrame({"A": [np.nan, np.nan, 1.0, np.nan, np.nan]}, index=d5), pd.DataFrame(0.0, index=d5, columns=["A"])
    got = open_book(o5, c5, t5, pd.Series(0.0, index=d5), z5, 0.0, 0.0, 1.0)["ret"]
    assert abs(got.iloc[3] - (110 / 105 - 1)) < 1e-12 and got.iloc[4] == 0
    H, L = C * (1 + rng.uniform(0, 0.02, C.shape)), C * (1 - rng.uniform(0, 0.02, C.shape))
    hs = half_spreads(H, L, C)
    i = 300
    for s in cols[:20]:
        one = BC.ar_spread(H[s].iloc[i - 20:i + 1], L[s].iloc[i - 20:i + 1], C[s].iloc[i - 20:i + 1]) / 2
        assert abs(one - hs[s].iloc[i]) < 1e-12
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run", "selftest"):
        sys.exit("usage: python scripts/reversal_batch210.py fingerprint | fetch | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 210 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    if argv[0] == "fetch":
        print(json.dumps(fetch(s, data)))
        return
    RG.require_clean()
    RG.assert_not_run(name="batch210", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch210.json"
    if res_file.exists():
        sys.exit("batch 210 already ran; a rerun would be a new trial. Register a new batch instead")
    clean, k8 = data / "research" / S26.POOL, data / "research" / "sec_8k" / "cik"
    par, ohlc = folder / SPEC["parity"]["file"], data / "research" / "reversal210" / "ohlc.pkl"
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / S26.ETF / "alp_close.pkl", data / "research" / "dtb3.csv", par, ohlc]
    missing = [str(p) for p in need if not p.exists()] + ([] if any(k8.glob("*.json")) else [str(k8)])
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    prov = RG.provenance(Path(__file__), need + sorted(k8.glob("*.json")), base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V, E, maps = load(data)
    sic = json.loads((clean / "sic.json").read_text())
    earn = earnings(data, sic, set(C.columns))
    codes = {k: str(v["sic"]).zfill(4)[:SPEC["books"]["rev_neutral"]["sic_digits"]] for k, v in sic.items() if v and v.get("sic")}
    tg, info = targets(C, E[SECTORS], maps, earn, pd.Series(codes, dtype=object))
    cols = tg["base"].columns
    info.update({"names_ever": len(cols), "names_with_earnings_dates": sum(c in earn for c in cols), "names_with_sic": sum(c in codes for c in cols)})
    O = pd.read_pickle(ohlc)
    own = half_spreads(*(O[k].reindex(index=C.index, columns=cols) for k in "hlc"))
    traded = tg["base"].shift(1).fillna(0.0) != 0
    info["spread_missing_share"] = round(float(own.isna().to_numpy()[traded.to_numpy()].mean()), 4)
    info["half_spread_bps_median"] = round(float(np.nanmedian(own.to_numpy()[traded.to_numpy()])) * 1e4, 2)
    own = own.T.fillna(own.median(axis=1)).T.fillna(SPEC["spread"]["half_floor"])
    rf = tbill(data / "research" / "dtb3.csv").reindex(C.index).ffill().fillna(0.0) / 252
    spy_ret = E["SPY"].ffill().pct_change(fill_method=None)
    R = C[cols].pct_change(fill_method=None)
    sp = s4_spec()
    flat, zero = pd.DataFrame(sp["bps"] / 1e4, index=C.index, columns=cols), pd.DataFrame(0.0, index=C.index, columns=cols)

    ro = SPEC["books"]["rev_open"]
    oc = (O["o"] / O["c"]).reindex(index=C.index, columns=cols)        # the open as a share of the close: free of adjustment scale
    info["open_missing_share"] = round(float(oc.isna().to_numpy()[traded.to_numpy()].mean()), 4)
    Op = (C[cols] * oc).fillna(C[cols].shift(1))
    assert RULE["lag"] == 1

    def build(k: str, half: pd.DataFrame, mult: float = ro["open_cost_mult"]) -> pd.DataFrame:
        if k == "rev_open":
            return open_book(Op, C[cols], tg[k], rf, half, sp["borrow_pa"], sp["spread_pa"], mult)
        return own_cost_book(R, tg[k], rf, half, sp["borrow_pa"], sp["spread_pa"], RULE["lag"])

    at_flat = {k: build(k, flat)["ret"] for k in tg}
    x = pd.concat([at_flat["base"], pd.read_csv(par, index_col=0, parse_dates=True)["ret"]], axis=1, join="inner").dropna()
    corr = float(x.iloc[:, 0].corr(x.iloc[:, 1])) if len(x) > 100 else float("nan")
    if not corr >= SPEC["parity"]["min_corr"]:
        sys.exit(f"the rebuilt base does not match its stored series (correlation {corr:.4f} on {len(x)} days); nothing scored")
    info["parity_corr"] = round(corr, 5)
    bar, n_tr = ledger_bar(), SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(C.index[-1].date()),
           "info": info, "results": {}, "references": {}, "regimes": {}}

    def score_one(k: str, r: pd.Series, r0: pd.Series, trial: bool) -> dict:
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"),
                   "alpha_t": a.get("alpha_t"), "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"),
                   "cost_text": CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, r0.reindex(r.index)), rf, spy_ret)),
                   "month_mean_recent": round(float(B19.monthly_returns(r[r.index >= S26.RECENT_FROM]).mean()), 4)})
        ch, rs = sc["checks"], sc["recent_wf_sharpe"] or -9
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        sc["v32_significant"] = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        sc["tier_v33"] = (("passes" if base and sc["v32_significant"] and rs >= 1.2 and ch["pf_rule"] else "kept" if base and rs >= 1.0
                           else "close to goal" if base and rs >= 0.8 else "below") + (" (variant)" if trial else " (reference, no trial)"))
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        return sc

    series = {}
    for k in tg:
        b, b0 = build(k, own), build(k, zero)["ret"]
        info[f"{k}_turnover_a_week"] = round(float(b["turnover"][b["turnover"] > 0].mean()), 2)
        series[k] = b["ret"]
        res["results" if k != "base" else "references"][k] = score_one(k, b["ret"], b0, k != "base")
        res["references"][f"{k}_flat5"] = score_one(f"{k}_flat5", at_flat[k], b0, False)
    for m in ro["reference_mults"]:
        res["references"][f"rev_open_cost{m:g}x"] = score_one(f"rev_open_cost{m:g}x", build("rev_open", own, m)["ret"], build("rev_open", zero)["ret"], False)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k in SPEC["books"]:
        series[k].dropna().rename("ret").to_csv(folder / f"batch210_{k}.csv", header=True)
    row = RG.record(name="batch210", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"], where="server",
                    provenance=prov, result_file=res_file, note="docs/29 batch 210: weekly stock reversal without earnings names, neutral, two-week hold, traded at the next open")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("INFO " + json.dumps(info, default=str))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "month_mean_recent", "pf_monthly_recent",
            "spy_pf_monthly_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_pa", "beta", "alpha_t", "dsr", "checks", "v32_significant", "tier_v33", "cost_text")
    for part, tag in (("results", ""), ("references", "REFERENCE ")):
        for k, v in res[part].items():
            print(tag + json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "robust")} for k, v in res["regimes"].items()}, default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
