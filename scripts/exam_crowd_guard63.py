"""Exam of crowd_guard63_short (batch 57's lead) under protocol v3's own-exam steps, server, report only, 0 trials.

Batch 57 (Dec 7 2026): the crowding book (supply count + 2 x FINRA short-selling bursts over 126 sessions, short weights
by score, long SPY, monthly) flat for a month when the pool's equal-weight 63-session return beats SPY's by more than
15%: 2020-on walk-forward Sharpe 1.49 +/- 0.55, 19.8%/yr vs SPY 14.3%, monthly PF 3.64 vs 1.89, drop -16%, alpha t
4.06 over the 3.80 bar, DSR 0.92 under 0.95, regime robust; tier "kept (variant)". The marker was written with the
2020-21 squeeze in view and fired only there (Dec 31 2020, Jan 29 2021). Pass marks are fixed in docs/29 and in MARKS
below before any number is read. Nothing here is selected, reweighted or tuned, so it adds no trials; the tier cannot
rise above what batch 57 gave it. Same sample (to 2026-11-30), pool, rules and costs as batch 57.

  1 halves      names split by ticker: sha256(symbol) even = A, odd = B; the book rebuilt on each (marker unchanged).
  2 costs       the book at 1x/2x/3x trading costs.
  3 dsr         deflated Sharpe at the ledger's trial count when the exam runs (348 or more).
  4 regimes     the every-regime rule (scripts/laptop_regimes.py).
  5 marker      fragility: the book rebuilt at each neighbour of the marker (threshold 10/15/20%, window 42/63/84
                sessions, nine combinations); firings, 2020-on Sharpe and drop for each. Reported, never selected.
  6 overlap     daily return correlation since 2020 with formd20_short, unreg_sale20_short, late_filer20_short (stored
                series, to 2025-06) and with the unguarded base; the months the marker was flat and what the base lost
                in them.
  7 drop        2020-on worst drop >= -20%; return by calendar year; the worst 63-session window and its dates.
  8 equal       2020-on Sharpe beside the equal-weight S&P 500 (RSP) when RSP is in data.

  cd ~/abg-next && .venv/bin/python scripts/exam_crowd_guard63.py fingerprint | run   (or the batch runner)
Writes <data>/research/books/exam_crowd_guard63.json and exam_crowd_guard63_<series>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import finra_shvol_batch42 as B42  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
import squeeze_guard_batch57 as B57  # noqa: E402
from supply_rank_batch54 import book_returns, event_counts  # noqa: E402
from etf_books_batch import period_end  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
MARKS = {
    "halves": {"book_recent_min": 0.60, "book_alpha_t_min": 1.5},
    "costs": {"multiple": 3.0, "sharpe_min": 1.0, "excess_positive": True},
    "dsr": {"trials_min": 348, "min": 0.95},
    "regimes": "laptop_regimes RULE: >=75% of windows positive, >=60% of stress windows positive, |down beta| <= 0.3",
    "marker": {"thresholds": [0.10, 0.15, 0.20], "windows": [42, 63, 84], "neighbour_recent_min": 1.0, "neighbour_dd_min": -0.25,
               "note": "passes when every neighbour keeps Sharpe >= 1.0 and drop >= -25%; the registered marker is not changed whatever this shows"},
    "overlap": {"corr_max_vs_event_books": 0.70},
    "drop": {"recent_max_dd_min": -0.20, "worst_window_sessions": 63},
    "equal_weight": {"recent_above_rsp": True, "missing": "not in data (step neither passes nor fails)"},
    "verdict": "exam passed = every step with data passes; tier stays what batch 57 gave (kept (variant)); the forward paper record is the exam that counts",
}
SPEC = {"exam": "exam_crowd_guard63", "of": "crowd_guard63_short", "batch57": "fa1ce7d33639c0d2", "split": "int(sha256(symbol), 16) % 2: 0 = A, 1 = B",
        "marks": MARKS, "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b57": B57.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Exam crowd guard63 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def half(sym: str) -> str:
    return "A" if int(hashlib.sha256(str(sym).encode()).hexdigest(), 16) % 2 == 0 else "B"


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/exam_crowd_guard63.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"exam": SPEC["exam"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Exam crowd guard63 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    n_tr = max(MARKS["dsr"]["trials_min"], RG.trials())
    folder = data / "research" / "books"
    res_file = folder / "exam_crowd_guard63.json"
    if res_file.exists():
        sys.exit("exam_crowd_guard63 already ran; it is one look")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    stored = folder / "batch57_crowd_guard63_short.csv"
    base_file = folder / "batch56_crowd_weighted_short.csv"
    others = {"formd20_short": folder / "batch30_formd20_short.csv", "unreg_sale20_short": folder / "batch24_unreg_sale20_short.csv",
              "late_filer20_short": folder / "batch22_late_filer20_short.csv"}
    shv = sorted((data / "research" / "finra_shvol").glob("CNMSshvol*.csv"))
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", stored, base_file, *others.values()]
    missing = [str(p) for p in need if not p.exists()]
    if missing or not shv:
        sys.exit("missing: " + ", ".join(missing))
    idx_files = sorted((data / "research" / "sec_index").glob("form_*.csv")) + sorted((data / "research" / "sec_index_supply").glob("form_*.csv"))
    prov = RG.provenance(Path(__file__), need + idx_files + shv, base=data)
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    E = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = E["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    supply = pd.concat([ev30["form_d"][["symbol", "date"]], ev24["unregistered_sale"][["symbol", "date"]], ev22["late_filer"][["symbol", "date"]]], ignore_index=True)
    supply["date"] = pd.to_datetime(supply["date"])
    supply = supply[supply["date"] <= end].drop_duplicates(["symbol", "date"])
    S, T, _ = B42.load_shvol(data, C)
    bev, _ = B42.all_events(S, T, C, V)
    bursts = bev["sv_spike"][["symbol", "date"]]
    bursts = bursts[bursts["date"] <= end]
    sp = B57.SPEC
    f, en, base = sp["filters"], sp["engine"], sp["base"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    elig_stock = (C >= f["min_price"]) & (dv >= f["min_dollar_volume"])
    cols = C.columns.append(pd.Index(["SPY"]))
    elig = elig_stock.reindex(columns=cols).fillna(False)
    R = pd.concat([C, E[["SPY"]]], axis=1).pct_change(fill_method=None)
    bps_col = pd.Series({c: (en["bps"]["etf"] if c == "SPY" else en["bps"]["stock"]) for c in cols})
    borrow_col = pd.Series({c: (0.0 if c == "SPY" else en["borrow_pa"]) for c in cols})
    reb = period_end(idx, en["rebalance"])
    Rs = C.pct_change(fill_method=None)
    ew = Rs.where(elig_stock.shift(1).fillna(False)).mean(axis=1).fillna(0.0)

    def marker(window: int, threshold: float) -> pd.Series:
        cum = (1 + ew).rolling(window).apply(np.prod, raw=True) - 1
        cum = cum - (spy / spy.shift(window) - 1)
        return (cum > threshold).fillna(False)

    sup = event_counts(supply, idx, C.columns, base["window"]).reindex(columns=cols).fillna(0.0)
    bur = event_counts(bursts, idx, C.columns, base["window"]).reindex(columns=cols).fillna(0.0)
    score = base["supply_w"] * sup + base["burst_w"] * bur
    ok_all = elig & (score >= base["min_score"])
    m0 = sp["markers"]["ew63x"]
    mk = marker(m0["window"], m0["threshold"])

    def build(ok_mask, mark):
        W, inf = B57.weights(score, ok_mask, reb, base["weight"], cols, mark)
        net, gross = book_returns(W, R, rf, bps_col, borrow_col, en["vol_target_pa"], en["vol_window"], en["gross_cap"])
        return net, gross, inf

    def score_book(r: pd.Series, gross: pd.Series | None = None) -> dict:
        r = r[r.index >= pd.Timestamp(sp["score_from"])].dropna()
        if len(r) < 252:
            return {"note": "not in data", "sessions": int(len(r))}
        sc = B19.score(r, rf, spy_ret, None, 0.0)
        a = ES.alpha_t_vs_spy(r, spy_ret, rf)
        out = {k: sc.get(k) for k in ("recent_wf_sharpe", "recent_wf_se", "recent_cagr", "pf_monthly_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd")}
        out.update({"alpha_t": a.get("alpha_t"), "from": str(r.index[0].date())})
        if gross is not None:
            out["cost_stress"] = CS.stress(r, CS.cost_from_rerun(r, gross.reindex(r.index)), rf, spy_ret)
        return out

    res = {"exam": SPEC["exam"], "fingerprint": fingerprint(), "trials_at_exam": n_tr, "marks": MARKS, "steps": {}}
    # rebuild check
    net0, gross0, inf0 = build(ok_all, mk)
    st = pd.read_csv(stored, index_col=0, parse_dates=True)["ret"]
    both = pd.concat([net0.rename("new"), st.rename("stored")], axis=1).dropna()
    res["rebuild"] = {"days": int(len(both)), "corr": round(float(both["new"].corr(both["stored"])), 4), "max_abs_diff": float((both["new"] - both["stored"]).abs().max()),
                      "fired_at": inf0["stood_aside_at"]}
    if res["rebuild"]["corr"] < 0.999:
        res["rebuild"]["note"] = "rebuild does not match the stored series; every step below is void"
    book = score_book(net0, gross0)
    res["book"] = book
    # 1 halves
    hv = {}
    for h in ("A", "B"):
        names = [c for c in C.columns if half(c) == h]
        mask = ok_all.copy()
        mask.loc[:, [c for c in C.columns if c not in set(names)]] = False
        n, g, inf = build(mask, mk)
        sb = score_book(n, g)
        sb["names_per_month_median"] = inf["short_names_median"]
        sb["passes"] = bool((sb.get("recent_wf_sharpe") or -9) >= MARKS["halves"]["book_recent_min"] and (sb.get("alpha_t") or -9) >= MARKS["halves"]["book_alpha_t_min"])
        hv[h] = sb
        n.dropna().rename("ret").to_csv(folder / f"exam_crowd_guard63_half{h}.csv", header=True)
    res["steps"]["halves"] = {"by_half": hv, "passes": bool(all(v["passes"] for v in hv.values()))}
    # 2 costs
    cs = book.get("cost_stress", {})
    by = cs.get("by_cost_multiple", {})
    k3 = f"{MARKS['costs']['multiple']:.0f}x" if f"{MARKS['costs']['multiple']:.0f}x" in by else (list(by)[-1] if by else None)
    s3 = by.get(k3, {}) if k3 else {}
    res["steps"]["costs"] = {"at": k3, "sharpe": s3.get("sharpe"), "excess_pa": s3.get("excess_pa"), "text": CS.as_text("crowd_guard63_short", cs) if cs else "not in data",
                             "passes": bool(s3.get("sharpe") is not None and s3["sharpe"] >= MARKS["costs"]["sharpe_min"] and (s3.get("excess_pa") or 0) > 0)}
    # 3 dsr
    r0 = net0[net0.index >= pd.Timestamp(sp["score_from"])].dropna()
    q = ES.deflated_sharpe(r0, rf, n_tr, 0.219)
    res["steps"]["dsr"] = {"trials": n_tr, "dsr": q.get("dsr"), "passes": bool((q.get("dsr") or 0) >= MARKS["dsr"]["min"])}
    # 4 regimes
    rg = regime_score(r0, rf, spy_ret)
    res["steps"]["regimes"] = {**{k: rg.get(k) for k in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}, "passes": bool(rg.get("robust"))}
    # 5 marker fragility
    grid = {}
    for w in MARKS["marker"]["windows"]:
        for th in MARKS["marker"]["thresholds"]:
            n, g, inf = build(ok_all, marker(w, th))
            sb = score_book(n)
            grid[f"w{w}_t{int(th * 100)}"] = {"fired": inf["months_stood_aside"], "fired_at": inf["stood_aside_at"], "recent_wf_sharpe": sb.get("recent_wf_sharpe"),
                                            "recent_max_dd": sb.get("recent_max_dd"), "recent_cagr": sb.get("recent_cagr")}
    okg = all((v["recent_wf_sharpe"] or -9) >= MARKS["marker"]["neighbour_recent_min"] and (v["recent_max_dd"] or -9) >= MARKS["marker"]["neighbour_dd_min"] for v in grid.values())
    vals = [v["recent_wf_sharpe"] for v in grid.values() if v["recent_wf_sharpe"] is not None]
    res["steps"]["marker"] = {"grid": grid, "sharpe_range": [min(vals), max(vals)] if vals else None, "passes": bool(okg)}
    # 6 overlap
    basef = pd.read_csv(base_file, index_col=0, parse_dates=True)["ret"]
    corr = {}
    rec0 = r0[r0.index >= pd.Timestamp("2020-01-01")]
    for k, p in {**others, "crowd_weighted_short (base)": base_file}.items():
        o = pd.read_csv(p, index_col=0, parse_dates=True)["ret"]
        j = pd.concat([rec0.rename("x"), o.rename("y")], axis=1).dropna()
        corr[k] = {"corr": round(float(j["x"].corr(j["y"])), 3) if len(j) > 60 else None, "days": int(len(j))}
    flat = {}
    for d in inf0["stood_aside_at"]:
        d0 = pd.Timestamp(d)
        nxt = idx[idx > d0]
        if len(nxt):
            m_end = nxt[period_end(nxt, "month")][0] if period_end(nxt, "month").any() else nxt[-1]
            seg = basef[(basef.index > d0) & (basef.index <= m_end)]
            flat[d] = {"to": str(m_end.date()), "base_return_while_flat": round(float((1 + seg).prod() - 1), 4), "spy": round(float((1 + spy_ret[(spy_ret.index > d0) & (spy_ret.index <= m_end)]).prod() - 1), 4)}
    res["steps"]["overlap"] = {"corr_since_2020": corr, "flat_months": flat,
                               "passes": bool(all((v["corr"] or 0) <= MARKS["overlap"]["corr_max_vs_event_books"] for k, v in corr.items() if "base" not in k))}
    # 7 drop
    cum = (1 + rec0).cumprod()
    dd = cum / cum.cummax() - 1
    yr = {int(y): round(float((1 + g).prod() - 1), 4) for y, g in rec0.groupby(rec0.index.year)}
    w = MARKS["drop"]["worst_window_sessions"]
    roll = (1 + rec0).rolling(w).apply(np.prod, raw=True) - 1
    wi = roll.idxmin() if roll.notna().any() else None
    res["steps"]["drop"] = {"recent_max_dd": round(float(dd.min()), 4), "trough": str(dd.idxmin().date()), "by_year": yr,
                            "worst_63_window": {"end": str(wi.date()) if wi is not None else None, "start": str(rec0.index[rec0.index.get_loc(wi) - w + 1].date()) if wi is not None else None,
                                                "return": round(float(roll.min()), 4) if wi is not None else None},
                            "passes": bool(dd.min() >= MARKS["drop"]["recent_max_dd_min"])}
    # 8 equal weight
    try:
        rsp = BarStore.from_settings(s).frame("RSP")["close"].sort_index().reindex(idx).ffill()
        rr = rsp.pct_change(fill_method=None)[rec0.index].dropna()
        if len(rr) > 252:
            ex = rr - rf.reindex(rr.index).fillna(0.0)
            rsp_sh = float(ex.mean() / ex.std() * np.sqrt(252))
            res["steps"]["equal_weight"] = {"rsp_recent_sharpe": round(rsp_sh, 3), "book_recent_sharpe": book.get("recent_wf_sharpe"), "passes": bool((book.get("recent_wf_sharpe") or -9) > rsp_sh)}
        else:
            res["steps"]["equal_weight"] = {"note": "not in data", "passes": None}
    except Exception as ex:  # noqa: BLE001
        res["steps"]["equal_weight"] = {"note": f"not in data ({type(ex).__name__})", "passes": None}
    with_data = [v["passes"] for v in res["steps"].values() if v.get("passes") is not None]
    res["verdict"] = {"exam_passed": bool(all(with_data)) and "note" not in res["rebuild"], "steps_with_data": len(with_data),
                      "failed": [k for k, v in res["steps"].items() if v.get("passes") is False], "tier_stays": "kept (variant)"}
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    net0.dropna().rename("ret").to_csv(folder / "exam_crowd_guard63_rebuilt.csv", header=True)
    print("REBUILD " + json.dumps(res["rebuild"], default=str))
    print("BOOK " + json.dumps({k: v for k, v in book.items() if k != "cost_stress"}, default=str))
    for k, v in res["steps"].items():
        print(f"STEP {k} " + json.dumps(v, default=str)[:1800])
    print("VERDICT " + json.dumps(res["verdict"], default=str))


if __name__ == "__main__":
    main()
