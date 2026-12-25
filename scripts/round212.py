"""Shared parts of the Dec 24 2026 round of stock batches 212-220 (Toluwani, Dec 23 9:09 PM ET: "run about five new
batches now looking for new strategies", restarting the stock search early; aim: new families with low correlation to the
hungry-union shorts). Not a batch: each batch script registers its own fingerprint, which includes this module's.

What every batch of the round shares, fixed before any result:
- Pool, sample and engine as batches 136-170 (wide_clean26 to 2026-11-30; event books: decide on the close of the first
  session after the event, hold N sessions, weight a name per event, gross cap, SPY hedge).
- GRADED AT REAL COSTS (the Dec 8 rule, here applied to long books too): each event pays its own Abdi-Ranaldo half-spread
  (21 sessions before the event, floor 0.04%) a side, from raw Alpaca daily high/low/close of the pool (fetched once into
  research/ohlc_pool/ohlc_raw.pkl). Shorts pay 5% a year borrow (the rule until fee history exists); every short book also
  reports its break-even borrow fee and the mean and median fee IBKR charges today for its names (holds at today's fees when the break-even is above the mean) (latest research/borrow archive),
  so the result says whether it holds at today's fees. The flat 10 bp book is reported beside, as before.
- Drop limit -35% (his card, Dec 23 8:07 PM ET), via laptop_batch19.score.
- Every book reports its daily correlation with hungry_union20_short (rebuilt from batch 136's events); the round's aim is
  |corr| <= 0.3. Reported, not a pass mark.
- Under 200 events used reads "not in data". A pass earns an exam; auto-paper only after the exam (standing rule).
- Live-entry lesson (Dec 23 live entry report): books decided on a close and traded at that close are graded here at the
  NEXT session's close (the engine's rule), which is how the live desk can actually trade them.
"""
from __future__ import annotations

import hashlib
import json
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
import sec_events_batch22 as B22  # noqa: E402

COMMON = {"round": "dec24-2026", "pool": S26.POOL, "etf": S26.ETF, "sample_end": S26.SAMPLE_END, "score_from": "2016-07-01",
          "ohlc": {"store": "research/ohlc_pool/ohlc_raw.pkl", "adjustment": "raw", "feed": "sip", "start": "2016-01-01"},
          "spread": {"estimator": "abdi_ranaldo_2017", "window": 21, "floor": 0.0004, "missing": "median of the book's events"},
          "borrow_short_pa": 0.05, "carry_long_pa": 0.005, "min_events": 200, "corr_aim": 0.3, "dsr_min": 0.95,
          "trial_sharpe_sd_pa": 0.219, "monthly_lines": {"realistic": 0.10, "stretch": 0.20}, "alpha": 0.05}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**COMMON, "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def bar(n_trials: int) -> float:
    return NormalDist().inv_cdf(1 - COMMON["alpha"] / (2 * n_trials))


def half_frame(H: pd.DataFrame, L: pd.DataFrame, Cc: pd.DataFrame) -> pd.DataFrame:
    """Abdi-Ranaldo half-spread known on each close: the estimate over the 21 sessions before (borrow_cost_report.ar_spread,
    rolling); fewer than 5 usable rows -> NaN. Split days (|close move| > 40%) are dropped from the estimate."""
    w, fl = COMMON["spread"]["window"], COMMON["spread"]["floor"]
    m = (np.log(H) + np.log(L)) / 2
    lc = np.log(Cc)
    x = (lc - m) * (lc - m.shift(-1))
    jump = (Cc / Cc.shift(1) - 1).abs() > 0.4
    x = x.mask(jump | jump.shift(-1, fill_value=False))
    mean = x.shift(1).rolling(w, min_periods=5).mean()
    s = np.sqrt((4 * mean).clip(lower=0.0))
    return (s.clip(lower=fl) / 2).where(mean.notna()).astype("float32")


def fetch_ohlc(s, data: Path) -> dict:
    """Raw daily open/high/low/close of every pool name from Alpaca SIP to the sample end (cached; float32)."""
    import httpx
    out = data / COMMON["ohlc"]["store"]
    if out.exists():
        O = pd.read_pickle(out)
        if str(O["close"].index.max().date()) >= S26.SAMPLE_END[:7]:
            return {"ohlc": "cached", "symbols": int(O["close"].shape[1])}
    out.parent.mkdir(parents=True, exist_ok=True)
    syms = sorted(set(json.loads((data / "research" / S26.POOL / "_pool.json").read_text())["ever_eligible"]))
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    parts = {k: [] for k in ("open", "high", "low", "close")}
    fails, t0 = 0, time.time()
    with httpx.Client(timeout=120.0) as cl:
        for i in range(0, len(syms), 100):
            got = {k: {} for k in parts}
            token = None
            while True:
                time.sleep(0.35)
                prm = {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day", "start": COMMON["ohlc"]["start"],
                       "end": S26.SAMPLE_END + "T23:59:59Z", "adjustment": COMMON["ohlc"]["adjustment"], "feed": COMMON["ohlc"]["feed"],
                       "limit": 10000, **({"page_token": token} if token else {})}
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
                        for k, c in (("open", "o"), ("high", "h"), ("low", "l"), ("close", "c")):
                            got[k].setdefault(sym, {})[d] = b[c]
                token = j.get("next_page_token")
                if not token:
                    break
            for k in parts:
                if got[k]:
                    parts[k].append(pd.DataFrame(got[k]).astype("float32"))
            if (i // 100) % 10 == 0:
                print(json.dumps({"ohlc_symbols": i + 100, "of": len(syms), "failed": fails, "seconds": round(time.time() - t0)}), flush=True)
    O = {}
    for k, v in parts.items():
        f = pd.concat(v, axis=1) if v else pd.DataFrame()
        f.index = pd.to_datetime(f.index)
        O[k] = f.sort_index()
    if fails > len(syms) / 100 * 0.05:
        sys.exit(f"{fails} OHLC batches failed; run fetch again")
    pd.to_pickle(O, out)
    return {"ohlc": "fetched", "symbols": int(O["close"].shape[1]), "failed_batches": fails, "first": str(O["close"].index.min().date()),
            "last": str(O["close"].index.max().date())}


def load(s, data: Path) -> dict:
    """The pool, ETF prices, T-bill, SIC/CIK map, raw OHLC and the half-spread frame, all cut at the sample end."""
    from overlay_test import tbill
    end = pd.Timestamp(S26.SAMPLE_END)
    print(json.dumps(B22.use_quoted(data)), flush=True)
    clean = data / "research" / S26.POOL
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    EC = pd.read_pickle(data / "research" / S26.ETF / "alp_close.pkl").sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    O = pd.read_pickle(data / COMMON["ohlc"]["store"])
    O = {k: v[v.index <= end].reindex(columns=sorted(set(v.columns) & kept)) for k, v in O.items()}
    return {"data": data, "s": s, "C": C, "V": V, "idx": idx, "rf": rf, "spy": EC["SPY"], "spy_ret": EC["SPY"].pct_change(fill_method=None),
            "sic": sic, "kept": kept, "cik_of": {sym: int(v["cik"]) for sym, v in sic.items() if sym in kept and v and v.get("cik")},
            "O": O, "half": half_frame(O["high"], O["low"], O["close"]).ffill(limit=10)}


def with_costs(ev: pd.DataFrame, ctx: dict, side: int, borrow: float | None = None) -> pd.DataFrame:
    """Events with each one's half-spread (asof the event date) and its borrow or carry a year."""
    hf = ctx["half"]
    e = ev[["symbol", "date"]].copy()
    pos = hf.index.searchsorted(pd.to_datetime(e["date"]).to_numpy(), side="right") - 1
    col = {c: i for i, c in enumerate(hf.columns)}
    A = hf.to_numpy()
    e["half"] = [float(A[p, col[sym]]) if p >= 0 and sym in col else np.nan for sym, p in zip(e["symbol"], pos)]
    e["half"] = e["half"].fillna(float(e["half"].median()) if e["half"].notna().any() else COMMON["spread"]["floor"] / 2)
    e["borrow"] = (COMMON["borrow_short_pa"] if borrow is None else borrow) if side < 0 else COMMON["carry_long_pa"]
    return e


def fee_today(ev: pd.DataFrame, data: Path) -> dict:
    """Median and mean IBKR borrow fee (% a year) today for the book's names, from the latest research/borrow archive."""
    import trade_score_report as TSR
    arch = TSR.borrow_days(data)
    if not arch:
        return {"fee_today": "not in data"}
    day = max(arch)
    fee = {k: v[0] for k, v in arch[day].items() if v[0] is not None}
    names = sorted(set(ev["symbol"]))
    v = [fee[n] for n in names if n in fee]
    return {"fee_day": str(day.date()), "names": len(names), "names_with_fee": len(v),
            "fee_median_pct": round(float(np.median(v)), 2) if v else None, "fee_mean_pct": round(float(np.mean(v)), 2) if v else None}


def books(ev: pd.DataFrame, rule: dict, ctx: dict) -> dict:
    """flat (10 bp, the old engine), real (per-event spread + borrow/carry), zero (no costs); shorts also borrow 0 and 100%."""
    C, V, spy, rf = ctx["C"], ctx["V"], ctx["spy"], ctx["rf"]
    import borrow_cost_report as BCR
    side = rule["side"]
    e = ev[["symbol", "date"]].sort_values("date")
    out = {"flat": B22.event_book(e, C, V, spy, rf, rule, B22.SPEC["bps"], COMMON["borrow_short_pa"])}
    out["zero"] = B22.event_book(e, C, V, spy, rf, rule, {"stock": 0.0, "SPY": 0.0}, COMMON["borrow_short_pa"])
    out["real"] = BCR.cost_book(with_costs(e, ctx, side), C, V, spy, rf, rule)
    if side < 0:
        out["fee0"] = BCR.cost_book(with_costs(e, ctx, side, 0.0), C, V, spy, rf, rule)
        out["fee100"] = BCR.cost_book(with_costs(e, ctx, side, 1.0), C, V, spy, rf, rule)
    return out


def break_even_fee(r0: pd.Series, r100: pd.Series, rf: pd.Series) -> float | None:
    """The borrow fee a year at which the book's average excess return is zero (linear in the fee)."""
    a, b = float((r0 - rf.reindex(r0.index)).mean()), float((r100 - rf.reindex(r100.index)).mean())
    if a <= 0:
        return 0.0
    return round(a / (a - b), 3) if a > b else None


def combine(legs: list[pd.Series], rf: pd.Series) -> pd.Series:
    """A long-short book from legs that each carry rf: rf + sum of the legs' excess returns."""
    idx = legs[0].index
    return rf.reindex(idx).fillna(0.0) + sum(l.reindex(idx).fillna(0.0) - rf.reindex(idx).fillna(0.0) for l in legs)


def score(r: pd.Series, ctx: dict, n_tr: int, trial: bool, thin: bool, zero: pd.Series | None, union: pd.Series | None) -> dict:
    """batch 170's grading (B19.score + alpha t, Sharpe-difference t, DSR, cost stress, PF by year, monthly lines), tier on
    this series, plus the correlation with the hungry-union short."""
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    rf, spy_ret = ctx["rf"], ctx["spy_ret"]
    b = bar(n_tr)
    r = r[r.index >= pd.Timestamp(COMMON["score_from"])].dropna()
    if len(r) < 252:
        return {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "recent_wf_sharpe": None}
    sc = B19.score(r, rf, spy_ret, None, b)
    a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, COMMON["trial_sharpe_sd_pa"])
    sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"),
               "alpha_t": a.get("alpha_t"), "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "ledger_t_bar": round(b, 3)})
    if zero is not None:
        sc["cost_text"] = CS.as_text("book", CS.stress(r, CS.cost_from_rerun(r, zero.reindex(r.index)), rf, spy_ret))
    rr = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
    mo = (1 + rr).resample("ME").prod() - 1
    sc["month_mean_recent"], sc["month_median_recent"] = round(float(mo.mean()), 4), round(float(mo.median()), 4)
    ch = sc["checks"]
    sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= b and (sc["dsr"] or 0) >= COMMON["dsr_min"])
    base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
    rs = sc["recent_wf_sharpe"] or -9
    sc["v32_significant"] = sig
    tier = ("not in data" if (trial and thin) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
            else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
    sc["tier_v33"] = tier + ("" if trial else " (reference, no trial)")
    if union is not None:
        a2, b2 = r.align(union, join="inner")
        ok = a2.notna() & b2.notna()
        sc["corr_union"] = round(float(a2[ok].corr(b2[ok])), 3) if ok.sum() > 100 else None
    sc["regimes"] = regime_score(r, rf, spy_ret)
    return sc


def union_book(ctx: dict) -> pd.Series:
    """hungry_union20_short rebuilt from batch 136's events (flat costs, as stored) for the correlation column."""
    import borrow_cost_report as BCR
    ev, _ = BCR.events(ctx["s"], ctx["data"])
    return B22.event_book(ev["hungry_union20_short"], ctx["C"], ctx["V"], ctx["spy"], ctx["rf"],
                          {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}, B22.SPEC["bps"], COMMON["borrow_short_pa"])[0]


KEYS = ("from", "to", "recent_wf_sharpe", "spy_recent_sharpe", "full_wf_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
        "spy_pf_monthly_recent", "month_mean_recent", "month_median_recent", "recent_max_dd", "dd_boot_median", "dd_boot_p95", "dd_tier",
        "alpha_t", "ledger_t_bar", "dsr", "beta", "checks", "v32_significant", "tier_v33", "corr_union", "cost_text", "why")


def grade_all(name: str, sets: dict, rules: dict, ctx: dict, n_tr: int, extra_books: dict | None = None) -> dict:
    """Build and grade every book of a batch. sets: book -> events (symbol, date); rules: book -> event rule.
    extra_books: book -> callable(built) returning (real, flat, zero) series for combined books (long-short)."""
    union = union_book(ctx)
    built, res = {}, {"results": {}, "info": {}, "flat_cost": {}, "real_cost": {}}
    for k, e in sets.items():
        b = books(e, rules[k], ctx)
        built[k] = b
        info = dict(b["real"][1])
        info.update({"events_selected": int(len(e)), "names_selected": int(e["symbol"].nunique()) if len(e) else 0})
        res["info"][k] = info
    for k, b in built.items():
        thin = int(res["info"][k].get("events_used") or 0) < COMMON["min_events"]
        res["results"][k] = score(b["real"][0], ctx, n_tr, True, thin, b["zero"][0], union)
        fl = score(b["flat"][0], ctx, n_tr, True, thin, None, None)
        res["flat_cost"][k] = {x: fl.get(x) for x in ("recent_wf_sharpe", "recent_cagr", "tier_v33")}
        rc = {"spread_median_bps_side": round(float(with_costs(sets[k], ctx, rules[k]["side"])["half"].median() * 1e4), 1)}
        if rules[k]["side"] < 0:
            rc["break_even_fee"] = break_even_fee(b["fee0"][0], b["fee100"][0], ctx["rf"])
            rc.update(fee_today(sets[k], ctx["data"]))
            fm = rc.get("fee_mean_pct")
            rc["holds_at_todays_fees"] = (None if fm is None or rc["break_even_fee"] is None else bool(rc["break_even_fee"] * 100 > fm))
        res["real_cost"][k] = rc
    for k, f in (extra_books or {}).items():
        real, flat, zero, legs_thin = f(built)
        res["results"][k] = score(real, ctx, n_tr, True, legs_thin, zero, union)
        fl = score(flat, ctx, n_tr, True, legs_thin, None, None)
        res["flat_cost"][k] = {x: fl.get(x) for x in ("recent_wf_sharpe", "recent_cagr", "tier_v33")}
    res["reference_union"] = score(union, ctx, n_tr, False, False, None, None).get("recent_wf_sharpe")
    res["series"] = {k: built[k]["real"][0] for k in built}
    return res


def finish(name: str, script: Path, fp: str, n_add: int, spec: dict, res: dict, state: dict, prov: dict, note: str,
           extra_series: dict | None = None) -> None:
    folder = Path(res.pop("folder"))
    series = res.pop("series")
    out = {"batch": name, "fingerprint": fp, "trials_after": spec["ledger"]["before"] + n_add, "states": state, **res, "provenance": prov}
    res_file = folder / f"{name}.json"
    res_file.write_text(json.dumps(out, default=str, indent=1))
    for k, v in {**series, **(extra_series or {})}.items():
        v.dropna().rename("ret").to_csv(folder / f"{name}_{k}.csv", header=True)
    row = RG.record(name=name, script=script, spec_fingerprint=fp, trials_added=n_add, where="server", provenance=prov, result_file=res_file, note=note)
    print("STATES " + json.dumps(state, default=str))
    print("INFO " + json.dumps(res["info"], default=str))
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in KEYS}, "flat_cost": res["flat_cost"].get(k), "real_cost": res["real_cost"].get(k)}, default=str))
    print("REFERENCE " + json.dumps({"hungry_union20_short_recent_sharpe": res.get("reference_union")}))
    print(json.dumps({"ledger_row": row}))


def guard(name: str, fp: str, registered: str | None, before: int, data: Path) -> Path:
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered != fp:
        sys.exit(f"not registered: write '{name.replace('batch', 'Batch ')} fingerprint: `{fp}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name=name, spec_fingerprint=fp)
    if RG.trials() != before:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {before}: register again")
    folder = data / "research" / "books"
    if (folder / f"{name}.json").exists():
        sys.exit(f"{name} already ran; a rerun would be a new trial. Register a new batch instead")
    if not (data / COMMON["ohlc"]["store"]).exists():
        sys.exit("raw OHLC store missing: run the fetch step first")
    return folder


def selftest() -> None:
    idx = pd.bdate_range("2020-01-01", periods=80)
    rng = np.random.default_rng(2)
    mid = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 80))), idx)
    sp = 0.004                                                     # true spread 0.4%
    Cc = mid * (1 + sp / 2 * rng.choice([-1, 1], 80))
    H, L = np.maximum(mid * 1.01, Cc), np.minimum(mid * 0.99, Cc)
    hf = half_frame(pd.DataFrame({"A": H}), pd.DataFrame({"A": L}), pd.DataFrame({"A": Cc}))["A"]
    assert hf.iloc[:5].isna().all() and hf.dropna().min() >= COMMON["spread"]["floor"] / 2 - 1e-9 and hf.dropna().median() < 0.02
    rf = pd.Series(0.0001, idx)
    r0, r100 = rf + 0.001, rf + 0.001 - 0.5 * 1.0 / 252                       # half-gross short book: fee 100% costs 0.5/252 a day
    assert abs(break_even_fee(r0, r100, rf) - 0.504) < 1e-3
    ls = combine([rf + 0.002, rf - 0.001], rf)
    assert abs(float(ls.iloc[0]) - (0.0001 + 0.001)) < 1e-12
    print("selftest ok")


if __name__ == "__main__":
    selftest()
