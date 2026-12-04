"""Batch 17 (docs/29, "Batch 17: data-discovery scan"), laptop route. Registered before it runs; new protocol.

Toluwani (Dec 4 9:40 AM ET): look for our own patterns in the data, not only published strategies. A systematic scan of
simple, flow-like rules across 22 ETFs, on data to 2023-12-31 only, in three stages so that mining many rules cannot
manufacture a winner:
  1 discover  (first data to 2012-12-31): every rule in the grid below is scored; the direction (long or short) comes from
              this window. Survivors: Benjamini-Hochberg false-discovery rate 10% over the WHOLE scan (two-sided).
  2 confirm   (2013-01-01 to 2023-12-31, never seen in stage 1): each survivor, rule and direction frozen, must earn a
              positive Sharpe with one-sided t at the Bonferroni bar over the number of survivors (alpha 5%).
  3 qualify   (whole search window, 2020-23 counted double): the new protocol's bars, the regime test, the SPY-Sharpe
              floor and the Monte Carlo gate, as batch 16 plus the floor. The exam (2024-now) comes later, once, for a
              full pass only, pass mark written first.
Ledger: the scan's size is reported as a family (its own FDR control); every discovery survivor taken to stage 2 counts
as one trial in the main ledger, plus 2 for the survivors' mix; the count is fixed by the rule above, set at run time.

Grid (all decided at the prior close; costs per trade in bps; shorts pay 0.5%/yr borrow):
  calendar   hold one ETF on one turn-of-month session (5 before month end .. 5 after start), on one weekday, or on the
             session before a market holiday: 22 x 16 = 352 rules
  lead-lag   position in ETF B today = sign of ETF A's return yesterday (1-day) or over the last 5 sessions (5-day); A also
             includes ^VIX (signal only): 23 x 22 x 2 - 44 = 968 rules
  flow       pairs (A, B): at the close 4 sessions before month end, long the month-to-date loser, short the winner, held
             for the last 3 sessions (a rebalancing flow, as rebal_flow_ls but on every pair): 231 rules
Reported beside SPY: the equal-weight S&P 500 (RSP, from 2003) over the same days (Toluwani: do well in the AI-led market
without fitting to it).
Mix: inverse-vol mix of the qualified-stage survivors (if 3 or more), 10% and 15% risk levels.
Intraday seasonality is not in data on this route (Yahoo has no long intraday history).

  python scripts/laptop_batch17.py fingerprint | run
Writes <DAISY_RESEARCH_DATA>/books/batch17.json, batch17_scan.csv and batch17_<name>.csv. Research, not advice.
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
from etf_books_batch import month_pos  # noqa: E402
import laptop_batch14 as B14  # noqa: E402
import laptop_batch16 as B16  # noqa: E402
import laptop_data as LD  # noqa: E402
from laptop_regimes import regime_score  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
ETFS = ["SPY", "QQQ", "IWM", "DIA", "MDY", "TLT", "IEF", "SHY", "LQD", "GLD", "EFA", "EEM",
        "XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY", "TIP"]
SPEC = {
    "batch": "batch17", "protocol": "new + SPY-Sharpe floor", "etfs": ETFS, "signal_only": ["^VIX"], "reference_only": ["RSP"],
    "search_end": "2023-12-31", "discover_end": "2012-12-31", "confirm_from": "2013-01-01",
    "bps": {"default": 2.0, "SPY": 0.75, "QQQ": 1.0, "SHY": 1.0, "EEM": 4.0, "XLB": 3.0, "XLE": 3.0, "XLF": 2.0, "XLI": 3.0,
            "XLK": 3.0, "XLP": 3.0, "XLU": 3.0, "XLV": 3.0, "XLY": 3.0, "TIP": 3.0, "MDY": 2.0},
    "borrow_pa": 0.005,
    "calendar": {"end_days": [5, 4, 3, 2, 1], "start_days": [1, 2, 3, 4, 5], "weekdays": [0, 1, 2, 3, 4], "pre_holiday": True},
    "leadlag": {"looks": [1, 5]},
    "flow": {"signal_day_from_end": 3, "hold_last": 3},
    "discover": {"fdr_q": 0.10, "min_days": 1000},
    "confirm": {"alpha": 0.05},
    "mix": {"min_books": 3},
    "risk_levels": B14.SPEC["risk_levels"], "blend": {**B14.SPEC["blend"], "min_books": 3},
    "qualify": {"spy_sharpe_floor": True, **{k: B16.SPEC[k] for k in ("candidate", "pass", "keeper", "close_to_goal", "montecarlo",
                                                                       "recent_from", "recent_weight", "regimes")}},
    "ledger": {"before": 164, "this_batch": "discovery survivors + 2 (set by the rule at run time)", "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 17 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def bps(sym: str) -> float:
    return SPEC["bps"].get(sym, SPEC["bps"]["default"]) / 1e4


def gross_and_cost(pos: pd.DataFrame, R: pd.DataFrame, rf: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Excess return before costs, and costs (trading + borrow), of positions held during each session."""
    ex = R.sub(rf, axis=0)
    g = (pos * ex).sum(axis=1, min_count=1)
    trade = pos.fillna(0.0).diff().abs()
    trade.iloc[0] = pos.fillna(0.0).iloc[0].abs()
    c = sum(trade[s] * bps(s) for s in pos.columns) + (-pos.clip(upper=0)).sum(axis=1) * SPEC["borrow_pa"] / 252
    live = R[pos.columns].notna().all(axis=1)
    return g.where(live), c.where(live)


def rules(close: pd.DataFrame, rf: pd.Series) -> dict[str, tuple[pd.Series, pd.Series]]:
    idx = close.index
    R = close.pct_change(fill_method=None)
    s_pos, e_pos = month_pos(idx)
    dow = idx.dayofweek.to_numpy()
    nxt = np.r_[idx[1:].to_numpy(), np.datetime64("NaT")]
    gap = np.array([np.busday_count(a.astype("M8[D]"), b.astype("M8[D]")) if not np.isnat(b) else 1 for a, b in zip(idx.to_numpy(), nxt)])
    pre_hol = gap > 1
    out, cal = {}, SPEC["calendar"]
    days = {f"end-{k}": e_pos == k - 1 for k in cal["end_days"]}
    days.update({f"start+{k}": s_pos == k for k in cal["start_days"]})
    days.update({f"dow{d}": dow == d for d in cal["weekdays"]})
    if cal["pre_holiday"]:
        days["pre_holiday"] = pre_hol
    for a in ETFS:
        for k, m in days.items():
            pos = pd.DataFrame({a: np.where(m, 1.0, 0.0)}, index=idx)
            out[f"cal|{a}|{k}"] = gross_and_cost(pos, R[[a]], rf)
    sig_src = ETFS + SPEC["signal_only"]
    for look in SPEC["leadlag"]["looks"]:
        mom = close[sig_src] / close[sig_src].shift(look) - 1
        sig = np.sign(mom).shift(1)                       # yesterday's close
        for a in sig_src:
            for b in ETFS:
                if a == b:
                    continue
                pos = pd.DataFrame({b: sig[a]}, index=idx)
                out[f"ll{look}|{a}->{b}"] = gross_and_cost(pos, R[[b]], rf)
    f = SPEC["flow"]
    per = idx.to_period("M")
    first = pd.Series(close.index, index=idx).groupby(per).transform("first")
    for i, a in enumerate(ETFS):
        for b in ETFS[i + 1:]:
            pa, pb = close[a], close[b]
            prev_a = pa.shift(1).where(s_pos == 1).ffill()      # last close of the previous month
            prev_b = pb.shift(1).where(s_pos == 1).ffill()
            mtd_a, mtd_b = pa / prev_a - 1, pb / prev_b - 1
            on_sig = e_pos == f["signal_day_from_end"]
            d = (mtd_a - mtd_b).where(on_sig)                    # > 0: a won the month so far
            hold = pd.Series(np.where(e_pos < f["hold_last"], 1.0, np.nan), index=idx)
            sgn = np.sign(d).ffill().where(hold.notna())
            pos = pd.DataFrame({a: -sgn, b: sgn}, index=idx).fillna(0.0)
            out[f"flow|{a}~{b}"] = gross_and_cost(pos, R[[a, b]], rf)
    del first
    return out


def tstat(x: pd.Series) -> tuple[float, float, int]:
    x = x.dropna()
    if len(x) < 2 or x.std() == 0:
        return 0.0, 0.0, len(x)
    sh = float(x.mean() / x.std() * math.sqrt(252))
    return sh, sh * math.sqrt(len(x) / 252), len(x)


def study(close: pd.DataFrame, tb: pd.Series) -> dict:
    end = pd.Timestamp(SPEC["search_end"])
    close = close[(close.index <= end) & close["SPY"].notna()]
    idx = close.index
    rf = tb.reindex(idx).ffill().fillna(0.0) / 252
    spy = close["SPY"].pct_change(fill_method=None)
    rsp = close["RSP"].pct_change(fill_method=None) if "RSP" in close else None
    allr = rules(close, rf)
    d_end, c_from = pd.Timestamp(SPEC["discover_end"]), pd.Timestamp(SPEC["confirm_from"])
    rows = []
    for k, (g, c) in allr.items():
        gd, cd = g[g.index <= d_end], c[c.index <= d_end]
        sh_g, _, n = tstat(gd)
        s = 1.0 if sh_g >= 0 else -1.0
        sh, t, n = tstat(s * gd - cd)
        rows.append({"rule": k, "family": k.split("|")[0], "sign": s, "disc_days": n, "disc_sharpe": round(sh, 3), "disc_t": round(t, 2)})
    scan = pd.DataFrame(rows)
    ok = scan["disc_days"] >= SPEC["discover"]["min_days"]
    p = pd.Series(1.0, index=scan.index)
    p[ok] = [2 * (1 - NormalDist().cdf(abs(t))) if sh > 0 else 1.0 for t, sh in zip(scan.loc[ok, "disc_t"], scan.loc[ok, "disc_sharpe"])]
    scan["disc_p"] = p
    m = int(ok.sum())
    order = p[ok].sort_values()
    q = SPEC["discover"]["fdr_q"]
    thresh = [(i + 1) / m * q for i in range(m)]
    passed = [i for i, (pv, th) in enumerate(zip(order.to_numpy(), thresh)) if pv <= th]
    surv_idx = list(order.index[:max(passed) + 1]) if passed else []
    scan["discovered"] = scan.index.isin(surv_idx)
    n_surv = len(surv_idx)
    t_conf = NormalDist().inv_cdf(1 - SPEC["confirm"]["alpha"] / max(n_surv, 1))
    conf = {}
    for i in surv_idx:
        k, s = scan.at[i, "rule"], scan.at[i, "sign"]
        g, c = allr[k]
        sh, t, n = tstat((s * g - c)[g.index >= c_from])
        scan.loc[i, ["conf_sharpe", "conf_t"]] = [round(sh, 3), round(t, 2)]
        scan.loc[i, "confirmed"] = bool(sh > 0 and t >= t_conf)
        if sh > 0 and t >= t_conf:
            conf[k] = rf + (s * g - c)
    trials_after = SPEC["ledger"]["before"] + n_surv + 2
    bar = round(NormalDist().inv_cdf(1 - SPEC["ledger"]["alpha"] / (2 * trials_after)), 2)
    B16.SPEC["ledger"] = {"before": SPEC["ledger"]["before"], "this_batch": n_surv + 2, "alpha": SPEC["ledger"]["alpha"]}
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "scan_size": int(len(scan)), "scanned_with_enough_data": m,
           "discovered": n_surv, "confirm_t_bar": round(t_conf, 2), "confirmed": list(conf), "trials_after": trials_after,
           "ledger_t_bar": bar, "family_counts": scan.groupby("family")["discovered"].sum().astype(int).to_dict(), "results": {}}
    books = dict(conf)
    if len(conf) >= SPEC["mix"]["min_books"]:
        Bk = pd.DataFrame(conf)
        for lvl, r in SPEC["risk_levels"].items():
            out = B14.mix(Bk, rf, SPEC["blend"], "inverse_vol", r["target_vol"], r["gross_cap"])["ret"]
            books[f"mix17_{lvl}"] = out[out.index >= out.dropna().index[0]]
    for k, r in books.items():
        st = B16.evaluate(r, rf, spy)
        if "note" in st:
            res["results"][k] = st
            continue
        spy_sh = B16.evaluate(spy.reindex(r.dropna().index), rf, spy)
        mc = B16.montecarlo(r, rf)
        rg = regime_score(r, rf, spy)
        gr = B16.grade(st, mc, bar, rg)
        floor = bool(st["weighted_sharpe"] > spy_sh.get("weighted_sharpe", 9))
        if not floor:
            gr["candidate"], gr["verdict"] = False, "fails"
            gr["tier"] = "below (SPY floor)" if gr["tier"] != "below" else "below"
        rsp_sh = B16.evaluate(rsp.reindex(r.dropna().index).dropna(), rf, spy) if rsp is not None else {}
        res["results"][k] = {**st, "montecarlo": mc, "regimes": rg, **gr, "spy_weighted_sharpe": spy_sh.get("weighted_sharpe"),
                             "equal_weight_sp500_weighted_sharpe": rsp_sh.get("weighted_sharpe"),
                             "beats_spy_sharpe": floor, "beats_spy_return": bool(st["cagr"] > st["spy_cagr"])}
    res["_scan"], res["_series"] = scan, books
    return res


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/laptop_batch17.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 17 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    folder = LD.DATA / "books"
    folder.mkdir(parents=True, exist_ok=True)
    res_file = folder / "batch17.json"
    if res_file.exists():
        sys.exit("batch 17 already ran; a rerun would be a new trial. Register a new batch instead")
    close = LD.closes(ETFS + SPEC["signal_only"] + SPEC["reference_only"], refresh=True)
    res = study(close, LD.tbill(refresh=True))
    scan, series = res.pop("_scan"), res.pop("_series")
    scan.to_csv(folder / "batch17_scan.csv", index=False)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"batch17_{re.sub(r'[^A-Za-z0-9_+.-]', '_', k)}.csv", header=True)
    print(json.dumps({k: res[k] for k in ("scan_size", "scanned_with_enough_data", "discovered", "confirm_t_bar", "confirmed",
                                          "trials_after", "ledger_t_bar", "family_counts")}, default=str))
    top = scan.sort_values("disc_p").head(30)
    print("TOP30_DISCOVERY " + top.to_json(orient="records"))
    keys = ("from", "years", "weighted_sharpe", "spy_weighted_sharpe", "equal_weight_sp500_weighted_sharpe", "beats_spy_sharpe", "sharpe_2020_23", "t", "halves_sharpe",
            "cagr", "spy_cagr", "max_dd", "corr_spy", "montecarlo", "checks", "tier")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys},
                          "regimes": {x: v.get("regimes", {}).get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "robust")}}, default=str))


if __name__ == "__main__":
    main()
