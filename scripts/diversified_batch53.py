"""Batch 53: diversified rank books that trade many stocks and ETFs at once (Toluwani's direction, Dec 7 2026).

Registered Dec 7 2026 (docs/29, batch 53). Protocol v3.3. Five monthly long-short books, each holding a tenth of the
eligible pool on each side (or every ETF of a set), dollar-neutral, scaled to a 10% volatility target with gross capped
at 2, costs charged on every weight change (10 bps a side on stocks, 3 bps on ETFs, 5%/yr borrow on shorts). Decided on
the last session of the month, held from the next session. Fundamentals are the first-reported XBRL values of batch 43,
known from their filing date only (point in time).

  xbrl_gprof_ls     long the top tenth, short the bottom tenth of gross profit over assets (latest filing known at the
                    month end).
  xbrl_issue_ls     long the tenth whose cover share count shrank most against the filing about a year earlier, short the
                    tenth that grew most (net share issuance over ~12 months).
  xbrl_accrual_ls   long low accruals (net income minus operating cash flow, over assets), short high accruals.
  mom12_vol_ls      long the top tenth, short the bottom tenth of 12-month return skipping the latest month, divided by
                    the name's 12-month daily volatility (volatility-scaled momentum) on the clean pool.
  etf_tsmom         every ETF of the batch 3 set (SPY, TLT, GLD, nine sectors, country funds): long where its 12-month
                    return is positive, short where negative, each position sized to equal risk; 3 bps a side.

Eligible stocks: price >= $5 and 63-session median dollar volume >= $2m at the rebalance (liquid enough for a monthly
book of hundreds of names). Fewer than 100 names on a side at the first rebalance reads "not in data". No blend.
Ledger 327 -> 332.

  cd ~/abg-next && .venv/bin/python scripts/diversified_batch53.py fingerprint | run

Writes research/books/batch53.json and batch53_<book>.csv. Research, not advice.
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
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import formd_content_batch39 as B39  # noqa: E402
import xbrl_fundamentals_batch43 as B43  # noqa: E402
from etf_books_batch import period_end  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch53", "protocol": "v3.3", "base": "monthly rank engine (this file); batch 43 point-in-time XBRL; batch 3 ETF set",
    "filters": {"min_price": 5.0, "min_dollar_volume": 2e6, "dv_window": 63, "min_names_per_side": 100},
    "engine": {"top_pct": 0.10, "vol_target_pa": 0.10, "vol_window": 63, "gross_cap": 2.0, "bps": {"stock": 10.0, "etf": 3.0}, "borrow_pa": 0.05,
               "rebalance": "month"},
    "signals": {"issue_prev_days": [300, 430], "mom_lookback": 252, "mom_skip": 21, "tsmom_lookback": 252},
    "books": {"xbrl_gprof_ls": {"kind": "stock", "signal": "gprof", "long_high": True},
              "xbrl_issue_ls": {"kind": "stock", "signal": "issue12", "long_high": False},
              "xbrl_accrual_ls": {"kind": "stock", "signal": "accrual", "long_high": False},
              "mom12_vol_ls": {"kind": "stock", "signal": "mom12vol", "long_high": True},
              "etf_tsmom": {"kind": "etf", "signal": "tsmom"}},
    "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 327, "this_batch": 5, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b43": B43.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 53 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# --------------------------------------------------------------------------------------------- point-in-time fundamentals
def fundamentals(data: Path, idx: pd.DatetimeIndex, sym_of: dict[int, str]) -> dict[str, pd.DataFrame]:
    """Three signal frames on the price calendar (value known at each session = latest filing filed on or before it)."""
    sg = SPEC["signals"]
    F = pd.read_csv(data / "research" / "sec_xbrl" / "filings_batch43.csv", parse_dates=["filed"])
    F = F[F["cik"].isin(sym_of)].copy()
    F["symbol"] = F["cik"].map(sym_of)
    F = F.sort_values(["cik", "filed"]).reset_index(drop=True)
    # 12-month share change: shares vs the latest filing filed 300-430 days before this one (same cik)
    prev = []
    for cik, g in F.groupby("cik", sort=False):
        fd, sh = g["filed"].to_numpy(), g["shares"].to_numpy()
        for i in range(len(g)):
            lo, hi = fd[i] - np.timedelta64(sg["issue_prev_days"][1], "D"), fd[i] - np.timedelta64(sg["issue_prev_days"][0], "D")
            m = (fd >= lo) & (fd <= hi) & ~np.isnan(sh)
            prev.append(sh[m][-1] if m.any() else np.nan)
    F["shares_prev12"] = prev
    F["issue12"] = np.where((F["shares"] > 0) & (F["shares_prev12"] > 0), F["shares"] / F["shares_prev12"] - 1.0, np.nan)
    F["accrual"] = np.where(F["assets"] > 0, (F["net_income"] - F["ocf"]) / F["assets"], np.nan)
    out = {}
    for col in ("gprof", "issue12", "accrual"):
        d = F.dropna(subset=[col])[["symbol", "filed", col]]
        d["day"] = idx[np.minimum(np.searchsorted(idx.values, d["filed"].values, side="left"), len(idx) - 1)]
        d = d[d["filed"] <= idx[-1]]
        d = d.sort_values(["symbol", "filed"]).drop_duplicates(["symbol", "day"], keep="last")
        W = d.pivot(index="day", columns="symbol", values=col).reindex(idx).ffill(limit=400)   # a value lives ~16 months at most
        out[col] = W
    return out


# ------------------------------------------------------------------------------------------------------ the rank engine
def rank_weights(score: pd.DataFrame, elig: pd.DataFrame, reb: np.ndarray, top_pct: float, long_high: bool, min_side: int) -> tuple[pd.DataFrame, dict]:
    """Dollar-neutral decile weights set on each rebalance session, held until the next; NaN rows before the first."""
    W = pd.DataFrame(np.nan, index=score.index, columns=score.columns)
    counts = []
    for i in np.flatnonzero(reb):
        row = score.iloc[i].where(elig.iloc[i]).dropna()
        n = len(row)
        k = int(np.floor(n * top_pct))
        if k < min_side:
            counts.append(0)
            continue
        srt = row.sort_values()
        lo, hi = srt.index[:k], srt.index[-k:]
        longs, shorts = (hi, lo) if long_high else (lo, hi)
        w = pd.Series(0.0, index=score.columns)
        w[longs] = 1.0 / k
        w[shorts] = -1.0 / k
        W.iloc[i] = w.to_numpy()
        counts.append(k)
    return W, {"rebalances": int(len(counts)), "names_per_side_median": float(np.median(counts)) if counts else 0.0,
               "names_per_side_min": int(min(counts)) if counts else 0}


def book_returns(W_target: pd.DataFrame, R: pd.DataFrame, rf: pd.Series, bps: float, borrow_pa: float, vol_target: float, vol_window: int,
                 gross_cap: float) -> tuple[pd.Series, pd.Series]:
    """Daily net return of holding the target weights from the session after each rebalance, scaled to the vol target
    from the book's own trailing volatility (known at the rebalance). Returns (net, gross-of-cost) series."""
    W = W_target.ffill().shift(1)                                  # decided on the rebalance close, held from the next session
    W = W.where(R.notna(), 0.0).fillna(0.0)
    raw = (W * R.fillna(0.0)).sum(axis=1)
    vol = raw.rolling(vol_window, min_periods=vol_window).std() * np.sqrt(252)
    lev = (vol_target / vol).shift(1).clip(upper=gross_cap).ffill().fillna(0.0)
    lev = lev.where(W.abs().sum(axis=1) > 0, 0.0)
    gross_w = W.abs().sum(axis=1) * lev
    lev = np.where(gross_w > gross_cap, lev * gross_cap / gross_w.replace(0, np.nan), lev)
    lev = pd.Series(lev, index=W.index).fillna(0.0)
    Wl = W.mul(lev, axis=0)
    ret_gross = (Wl * R.fillna(0.0)).sum(axis=1) + (1 - Wl.sum(axis=1)) * rf.reindex(W.index).fillna(0.0)
    turnover = Wl.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * bps / 1e4
    short_gross = -Wl.clip(upper=0).sum(axis=1)
    net = ret_gross - cost - short_gross * borrow_pa / 252
    first = Wl.abs().sum(axis=1).gt(0).idxmax() if Wl.abs().sum(axis=1).gt(0).any() else None
    if first is None:
        return pd.Series(dtype=float), pd.Series(dtype=float)
    return net[net.index >= first], ret_gross[ret_gross.index >= first]


def etf_tsmom(E: pd.DataFrame, rf: pd.Series, reb: np.ndarray) -> tuple[pd.Series, pd.Series, dict]:
    sg, en = SPEC["signals"], SPEC["engine"]
    R = E.pct_change(fill_method=None)
    sig = np.sign(E / E.shift(sg["tsmom_lookback"]) - 1)
    vol = R.rolling(en["vol_window"], min_periods=en["vol_window"]).std() * np.sqrt(252)
    raw = (sig / vol).where(vol > 0)
    W = pd.DataFrame(np.nan, index=E.index, columns=E.columns)
    for i in np.flatnonzero(reb):
        row = raw.iloc[i].dropna()
        if len(row) < 10:
            continue
        w = row / row.abs().sum()                                # equal-risk signs, gross 1 before the vol target
        W.iloc[i] = w.reindex(E.columns).fillna(0.0).to_numpy()
    net, gross = book_returns(W, R, rf, en["bps"]["etf"], 0.0, en["vol_target_pa"], en["vol_window"], en["gross_cap"])
    return net, gross, {"etfs": int(E.shape[1]), "rebalances": int(W.notna().any(axis=1).sum())}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/diversified_batch53.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 53 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch53", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch53.json"
    if res_file.exists():
        sys.exit("batch 53 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    xb = data / "research" / "sec_xbrl" / "filings_batch43.csv"
    etf_file = data / "research" / "etf3" / "alp_close.pkl"
    if not xb.exists() or not etf_file.exists():
        sys.exit("needs batch 43's filings table and batch 3's ETF closes")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", data / "research" / "dtb3.csv", xb, etf_file]
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    f, en, sg = SPEC["filters"], SPEC["engine"], SPEC["signals"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    elig = (B22.quoted_frame(C) >= f["min_price"]) & (dv >= f["min_dollar_volume"])
    reb = period_end(idx, en["rebalance"])
    R = C.pct_change(fill_method=None)
    sym_of = B39.pool_ciks(data)
    fund = fundamentals(data, idx, sym_of)
    mom = (C.shift(sg["mom_skip"]) / C.shift(sg["mom_skip"] + sg["mom_lookback"]) - 1)
    vol12 = R.rolling(sg["mom_lookback"], min_periods=int(sg["mom_lookback"] * 0.8)).std() * np.sqrt(252)
    signals = {"gprof": fund["gprof"].reindex(columns=C.columns), "issue12": fund["issue12"].reindex(columns=C.columns),
               "accrual": fund["accrual"].reindex(columns=C.columns), "mom12vol": (mom / vol12).where(vol12 > 0)}
    E = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    E = E[[c for c in E.columns if c not in ("SSO", "SDS")]]
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        if b["kind"] == "etf":
            books[k], books0[k], info[k] = etf_tsmom(E, rf, period_end(E.index, en["rebalance"]))
            thin[k] = info[k]["rebalances"] < 24
            continue
        W, inf = rank_weights(signals[b["signal"]], elig, reb, en["top_pct"], b["long_high"], f["min_names_per_side"])
        books[k], books0[k] = book_returns(W, R, rf, en["bps"]["stock"], en["borrow_pa"], en["vol_target_pa"], en["vol_window"], en["gross_cap"])
        cov = signals[b["signal"]].where(elig).notna().sum(axis=1)
        info[k] = {**inf, "names_with_signal_median": float(cov[cov > 0].median()) if (cov > 0).any() else 0.0,
                   "first_rebalance_with_names": str(W.dropna(how="all").index[0].date()) if W.notna().any(axis=1).any() else None}
        thin[k] = inf["names_per_side_median"] < f["min_names_per_side"] or len(books[k]) < 252
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "info": info, "results": {}, "regimes": {}}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        if len(r) < 252:
            res["results"][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        rec = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rec.groupby(rec.index.year):
            up, dn = float(g[g > 0].sum()), float(-g[g < 0].sum())
            yr[int(y)] = round(up / dn, 3) if dn > 0 else None
        vals = [v for v in yr.values() if v is not None]
        sc["pf_by_year_recent"], sc["pf_year_mean"], sc["pf_year_worst"] = yr, (round(sum(vals) / len(vals), 3) if vals else None), (min(vals) if vals else None)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["hindsight"] = False
        sc["tier_v33"] = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                          else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        if thin.get(k):
            sc["why"] = f"too few names or sessions: {info[k]}"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch53_{k}.csv", header=True)
    row = RG.record(name="batch53", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 53: diversified monthly rank books (XBRL profitability, issuance, accruals; vol-scaled momentum; ETF trend)")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("INFO " + json.dumps(info, default=str))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "near_stretch", "stretch_2_0", "why", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
