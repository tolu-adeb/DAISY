"""Batch 56: FINRA short-selling bursts counted per name as a slow book, alone and with the supply count (diversified
4 of 5; Toluwani's direction, Dec 7 2026).

Registered Dec 7 2026 (docs/29, batch 56). Protocol v3.3 rules, v3.4 sample (scripts/sample26.py, bars to 2026-11-30).
Batches 54-55 showed the SEC supply count works as a broad monthly book and that its edge sits in persistence (serial
issuers). This batch brings in the second crowding source we hold, the FINRA dollar short-volume burst of batch 42
(an abnormal burst of short selling, one entry per name per 40 sessions), counted the same way, and asks whether the
two sources add up. Same engine as batch 54 (per-leg costs 10 bps + 5%/yr borrow on stocks, 3 bps on SPY; 10%
volatility target; gross cap 2; eligible price >= $5 and $2m a day; decided at the month's last session, held from the
next), all against SPY:

  burst6_short            >= 2 burst events in the last 126 sessions, equal weight.
  burst6_weighted_short   the same, short weights proportional to the burst count.
  crowd_weighted_short    score = supply count + 2 x burst count over 126 sessions; names with score >= 2, weights
                          proportional to the score (the two sources together).
  crowd_both_short        names with >= 2 supply events AND >= 1 burst in 126 sessions, equal weight (the overlap).

fetch pulls the FINRA daily files 2025-07-01 to 2026-11-30 into research/finra_shvol (batch 42's parser and pool);
run rebuilds the burst events on the extended sample with batch 42's rule (unchanged) and reports the event counts by
year, the share of burst names that are also supply names, and each book's correlation with batch 55's
supply6_weighted_short. Under 30 shorts a month (median) or under 252 sessions reads "not in data" and the trial counts.
Four trials, no blend, ledger 340 -> 344.

  cd ~/abg-next && .venv/bin/python scripts/crowding_batch56.py fingerprint | fetch | run

Writes research/books/batch56.json and batch56_<book>.csv. Research, not advice.
"""
from __future__ import annotations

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
import finra_shvol_batch42 as B42  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
from supply_rank_batch54 import book_returns, event_counts  # noqa: E402
from etf_books_batch import period_end  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch56", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "finra": {"from": "2025-07-01", "to": S26.SAMPLE_END, "url": B42.SPEC["finra"]["url"]}, "burst_rule": B42.SPEC["signal"],
    "supply_events": ["form_d", "unregistered_sale (8-K 3.02)", "late_filer (NT 10-K/10-Q)"],
    "filters": {"min_price": 5.0, "min_dollar_volume": 2e6, "dv_window": 63, "min_short_names": 30},
    "engine": {"vol_target_pa": 0.10, "vol_window": 63, "gross_cap": 2.0, "bps": {"stock": 10.0, "etf": 3.0}, "borrow_pa": 0.05, "rebalance": "month", "window": 126},
    "books": {"burst6_short": {"supply_w": 0.0, "burst_w": 1.0, "min_score": 2.0, "weight": "equal", "both": False},
              "burst6_weighted_short": {"supply_w": 0.0, "burst_w": 1.0, "min_score": 2.0, "weight": "score", "both": False},
              "crowd_weighted_short": {"supply_w": 1.0, "burst_w": 2.0, "min_score": 2.0, "weight": "score", "both": False},
              "crowd_both_short": {"supply_w": 1.0, "burst_w": 1.0, "min_score": 2.0, "weight": "equal", "both": True, "min_supply": 2.0, "min_burst": 1.0}},
    "hedge": "SPY", "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 340, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 56 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "finra_shvol"
    out.mkdir(parents=True, exist_ok=True)
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA}
    keep = set(json.loads((data / "research" / S26.POOL / "_pool.json").read_text())["ever_eligible"])
    rep = {"fetched": 0, "cached": 0, "missing": 0, "missing_sample": [], "rows": 0}
    days = pd.bdate_range(SPEC["finra"]["from"], SPEC["finra"]["to"])
    with httpx.Client(timeout=120.0, follow_redirects=True) as cl:
        for i, d in enumerate(days):
            ymd = d.strftime("%Y%m%d")
            f, miss = out / f"CNMSshvol{ymd}.csv", out / f"CNMSshvol{ymd}.missing"
            if f.exists():
                rep["cached"] += 1
                continue
            if miss.exists():
                rep["missing"] += 1
                continue
            time.sleep(0.15)
            try:
                r = cl.get(SPEC["finra"]["url"].format(ymd=ymd), headers=sh)
            except Exception:  # noqa: BLE001
                r = None
            if r is None or r.status_code != 200 or "|" not in r.text[:200]:
                miss.write_text(str(r.status_code if r is not None else "error"))
                rep["missing"] += 1
                if len(rep["missing_sample"]) < 12:
                    rep["missing_sample"].append(ymd)
                continue
            df = B42.parse_shvol(r.text, keep)
            df.to_csv(f, index=False)
            rep["fetched"] += 1
            rep["rows"] += int(len(df))
            if (i + 1) % 50 == 0:
                print(f"PROGRESS {i + 1}/{len(days)}", flush=True)
    return rep


def weights(score: pd.DataFrame, elig: pd.DataFrame, reb: np.ndarray, b: dict, cols: pd.Index, sup: pd.DataFrame | None, bur: pd.DataFrame | None) -> tuple[pd.DataFrame, dict]:
    W = pd.DataFrame(np.nan, index=score.index, columns=cols)
    n_short = []
    for i in np.flatnonzero(reb):
        row = score.iloc[i].where(elig.iloc[i])
        ok = (row >= b["min_score"]).to_numpy().copy()
        if b["both"]:
            ok &= (sup.iloc[i] >= b["min_supply"]).to_numpy() & (bur.iloc[i] >= b["min_burst"]).to_numpy()
        sel = row[ok]
        n = len(sel)
        if n == 0:
            n_short.append(0)
            continue
        w = pd.Series(0.0, index=cols)
        if b["weight"] == "score":
            w[sel.index] = -sel / sel.sum()
        else:
            w[sel.index] = -1.0 / n
        w["SPY"] += 1.0
        W.iloc[i] = w.to_numpy()
        n_short.append(n)
    nz = [x for x in n_short if x > 0]
    return W, {"rebalances": int(len(n_short)), "rebalances_with_positions": int(len(nz)), "short_names_median": float(np.median(nz)) if nz else 0.0,
               "short_names_min": int(min(nz)) if nz else 0, "short_names_max": int(max(nz)) if nz else 0}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run"):
        sys.exit("usage: python scripts/crowding_batch56.py fingerprint | fetch | run")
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
    if argv[0] == "fetch":
        print(json.dumps(fetch(s, data)))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 56 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch56", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch56.json"
    if res_file.exists():
        sys.exit("batch 56 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    ref_file = folder / "batch55_supply6_weighted_short.csv"
    shv = sorted((data / "research" / "finra_shvol").glob("CNMSshvol*.csv"))
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv", ref_file]
    missing = [str(p) for p in need if not p.exists()]
    if missing or not shv:
        sys.exit("missing: " + ", ".join(missing + ([] if shv else ["research/finra_shvol/*.csv (run fetch)"])))
    idx_files = sorted((data / "research" / "sec_index").glob("form_*.csv")) + sorted((data / "research" / "sec_index_supply").glob("form_*.csv"))
    prov = RG.provenance(Path(__file__), need + idx_files + shv, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    E = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy_ret = E["SPY"].pct_change(fill_method=None)
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    supply = pd.concat([ev30["form_d"][["symbol", "date"]], ev24["unregistered_sale"][["symbol", "date"]], ev22["late_filer"][["symbol", "date"]]], ignore_index=True)
    supply["date"] = pd.to_datetime(supply["date"])
    supply = supply[supply["date"] <= end].drop_duplicates(["symbol", "date"])
    S, T, rep_shv = B42.load_shvol(data, C)
    bev, rep_b = B42.all_events(S, T, C, V)
    bursts = bev["sv_spike"][["symbol", "date"]].copy()
    bursts = bursts[bursts["date"] <= end]
    f, en = SPEC["filters"], SPEC["engine"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    cols = C.columns.append(pd.Index(["SPY"]))
    elig = ((B22.quoted_frame(C) >= f["min_price"]) & (dv >= f["min_dollar_volume"])).reindex(columns=cols).fillna(False)
    R = pd.concat([C, E[["SPY"]]], axis=1).pct_change(fill_method=None)
    bps_col = pd.Series({c: (en["bps"]["etf"] if c == "SPY" else en["bps"]["stock"]) for c in cols})
    borrow_col = pd.Series({c: (0.0 if c == "SPY" else en["borrow_pa"]) for c in cols})
    reb = period_end(idx, en["rebalance"])
    sup = event_counts(supply, idx, C.columns, en["window"]).reindex(columns=cols).fillna(0.0)
    bur = event_counts(bursts, idx, C.columns, en["window"]).reindex(columns=cols).fillna(0.0)
    both_names = set(bursts["symbol"]) & set(supply["symbol"])
    overlap = {"burst_names": int(bursts["symbol"].nunique()), "burst_names_also_supply": len(both_names),
               "share": round(len(both_names) / max(1, bursts["symbol"].nunique()), 3),
               "months_where_a_burst_name_has_2plus_supply": round(float(((bur[reb] >= 1) & (sup[reb] >= 2)).sum(axis=1).mean()), 1)}
    ref = pd.read_csv(ref_file, index_col=0, parse_dates=True)["ret"]
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    info = {"shvol": rep_shv, "bursts": rep_b.get("sv_spike"), "supply_events": int(len(supply)), "overlap": overlap, "last_bar": str(idx[-1].date()),
            "reference": "batch55_supply6_weighted_short"}
    books, books0, thin = {}, {}, {}
    for k, b in SPEC["books"].items():
        score = b["supply_w"] * sup + b["burst_w"] * bur
        W, inf = weights(score, elig, reb, b, cols, sup, bur)
        net, gross = book_returns(W, R, rf, bps_col, borrow_col, en["vol_target_pa"], en["vol_window"], en["gross_cap"])
        books[k], books0[k] = net, gross
        info[k] = {**inf, "corr_with_reference": round(float(net.corr(ref.reindex(net.index))), 3) if len(net) else None}
        thin[k] = inf["short_names_median"] < f["min_short_names"] or len(net) < 252
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "info": info, "results": {}, "regimes": {}}
    rref = ref[ref.index >= pd.Timestamp(SPEC["score_from"])].dropna()
    res["reference"] = {x: B19.score(rref, rf, spy_ret, None, bar).get(x) for x in ("recent_wf_sharpe", "recent_cagr", "pf_monthly_recent", "recent_max_dd")}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        if len(r) < 252:
            res["results"][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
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
        v.dropna().rename("ret").to_csv(folder / f"batch56_{k}.csv", header=True)
    row = RG.record(name="batch56", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 56: FINRA short-selling bursts counted per name as a slow book, alone and with the supply count")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("INFO " + json.dumps(info, default=str))
    print("REFERENCE " + json.dumps(res["reference"], default=str))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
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
