"""Batch 162 (SIDE batch, published signals; Toluwani "yes all 3", Dec 8 2026): two rules copied from papers and tested on
the years their authors never saw (server, protocol v3.3 scoring, auto queue). Registered first; three trials, ledger
536 -> 539; steps fetch + run. These are KNOWN anomalies, labelled as such; the main search stays on unpublished patterns.
The third report idea (overnight-return quarterly timing, Lou-Polk-Skouras) needs first-half-hour VWAP: its own batch.

1. Third-Friday settlement spike. Baltussen, Terstegge, Whelan, "The Derivative Payoff Bias" (2024 version): 2003-2021, the
   third-Thursday close to Friday a.m. settlement is +18 bp (SPY close-to-open t 3.5), Friday intraday -16 bp; long
   overnight + short Friday intraday about 27 bp an event before costs, 24 after.
     opex_overnight        buy SPY at the close of the session before the monthly expiry session, sell at that session's
                           open. Expiry session = the third Friday, or the last session before it when it is a holiday.
     opex_overnight_fade   the same plus short SPY from that open to that close.
   Confirmation written first: mean return per event and its t over 2022-01 .. 2026-11 (about 59 events the authors never
   saw), beside SPY's mean close-to-open on every other day. "Confirmed" = mean > 0 with t >= 2.0 on those events.
2. Rebalancing pressure outside month-end. Harvey, Mazzoleni, Melone, "The Unintended Consequences of Rebalancing" (NBER
   w33554): a 60/40 stock/bond portfolio's drift from target predicts next-day stock-minus-bond returns with a negative
   sign (sample 1997-09 .. 2023-03, t about 4; strategy Sharpe about 1). Their threshold signal is the average, over bands
   0% to 2.5% in 0.1% steps, of a portfolio that rebalances to 60/40 when its equity weight is further than the band from
   target; the strategy weight is -signal / 1.5%. OUR READING where the appendix was not available: each band's daily
   value is that portfolio's equity-weight deviation at the close (before any rebalance that close).
     rebal_threshold_xme   position for day t+1 = -signal_t / 1.5% x quarter-month weight (the paper's coefficients 0.2723,
                           0.4153, 0.5845 for month 1, 2, 3 of the quarter, divided by their mean), in SPY minus IEF,
                           close to close; ZERO when day t is one of the month's last five sessions (that part is DAISY's
                           month-end book already). Reference (no trial): the same with month-end days kept.
   Confirmation written first: Sharpe and mean daily return t over 2023-03-20 .. 2026-11-30 (after the paper's sample).
   "Confirmed" = positive with t >= 2.0 there.
Deviations, stated: SPY and IEF ETFs for S&P and 10-year note futures; Alpaca adjusted daily bars from 2016 only (the
paper's own years before 2016 are not re-run); costs 0.75 bp a side SPY, 2 bp a side IEF; cash earns the T-bill rate.

  cd ~/abg-next && .venv/bin/python scripts/side_published_batch162.py fetch | fingerprint | run | selftest
Writes research/side162/{close,open}.pkl, research/books/batch162.json and batch162_<book>.csv. Research, not advice.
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
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch162", "protocol": "v3.3 scoring; side batch of published signals", "sample_end": S26.SAMPLE_END,
    "symbols": ["SPY", "IEF"], "from": "2016-01-01", "store": "research/side162",
    "bps": {"SPY": 0.75, "IEF": 2.0},
    "opex": {"confirm_from": "2022-01-01", "confirm_t": 2.0, "paper": "Baltussen, Terstegge, Whelan (2024), 2003-2021"},
    "rebal": {"target": 0.6, "bands": [round(0.001 * i, 3) for i in range(26)], "scale": 0.015, "quarter_month_coef": [0.2723, 0.4153, 0.5845],
              "skip_last_sessions": 5, "confirm_from": "2023-03-20", "confirm_t": 2.0, "paper": "Harvey, Mazzoleni, Melone (NBER w33554), 1997-09..2023-03"},
    "books": ["opex_overnight", "opex_overnight_fade", "rebal_threshold_xme"], "published": True, "hindsight": [],
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 536, "this_batch": 3, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 162 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def expiry_sessions(idx: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """One session a month: the third Friday, or the last session before it when the exchange is shut that day."""
    out = []
    for p in sorted(set(idx.to_period("M"))):
        first = p.start_time.normalize()
        fri = first + pd.Timedelta(days=(4 - first.weekday()) % 7 + 14)
        days = idx[(idx <= fri) & (idx > fri - pd.Timedelta(days=5))]
        if len(days) and (idx[-1] >= fri or days[-1] == fri):
            out.append(days[-1])
    return pd.DatetimeIndex(out)


def opex_books(C: pd.Series, O: pd.Series, rf: pd.Series, bps: float) -> tuple[dict[str, pd.Series], pd.DataFrame]:
    """Daily return series (booked on the expiry session) for the two opex books, and the per-event table."""
    idx = C.index
    night = O / C.shift(1) - 1                                   # previous close -> today's open
    day = C / O - 1                                              # today's open -> close
    ev = expiry_sessions(idx)
    ev = ev[ev.isin(idx[1:])]
    c = bps / 1e4
    a = pd.Series(0.0, index=idx)
    b = pd.Series(0.0, index=idx)
    a.loc[ev] = night.loc[ev] - 2 * c
    b.loc[ev] = night.loc[ev] - day.loc[ev] - 4 * c
    tab = pd.DataFrame({"night": night.loc[ev], "day": day.loc[ev], "net_overnight": a.loc[ev], "net_fade": b.loc[ev]})
    return {"opex_overnight": a + rf.reindex(idx).fillna(0.0), "opex_overnight_fade": b + rf.reindex(idx).fillna(0.0)}, tab


def threshold_signal(rs: pd.Series, rb: pd.Series, target: float, bands: list[float]) -> pd.Series:
    """Average over bands of the equity-weight deviation of a portfolio that resets to target once beyond the band."""
    n = len(rs)
    tot = np.zeros(n)
    s, b = rs.to_numpy(), rb.to_numpy()
    for d in bands:
        w = target
        for i in range(n):
            w = w * (1 + s[i]) / (w * (1 + s[i]) + (1 - w) * (1 + b[i]))
            dev = w - target
            tot[i] += dev
            if abs(dev) > d:
                w = target
    return pd.Series(tot / len(bands), index=rs.index)


def rebal_book(C: pd.DataFrame, rf: pd.Series, skip_month_end: bool) -> pd.Series:
    r = C[["SPY", "IEF"]].pct_change(fill_method=None).dropna()
    g = SPEC["rebal"]
    sig = threshold_signal(r["SPY"], r["IEF"], g["target"], g["bands"])
    coef = np.array(g["quarter_month_coef"]) / np.mean(g["quarter_month_coef"])
    qm = pd.Series(coef[(r.index.month - 1) % 3], index=r.index)
    pos = -sig / g["scale"] * qm
    if skip_month_end:
        per = r.index.to_period("M")
        rank_from_end = pd.Series(1, index=r.index).groupby(per).transform(lambda x: np.arange(len(x), 0, -1))
        pos = pos.where(rank_from_end > g["skip_last_sessions"], 0.0)
    held = pos.shift(1).fillna(0.0)                              # signal at close t, held over day t+1
    cost = held.diff().abs().fillna(held.abs()) * (SPEC["bps"]["SPY"] + SPEC["bps"]["IEF"]) / 1e4
    return (held * (r["SPY"] - r["IEF"]) - cost + rf.reindex(r.index).fillna(0.0)).rename("ret")


def mean_t(x: pd.Series) -> dict:
    x = x.dropna()
    if len(x) < 3 or x.std() == 0:
        return {"n": int(len(x)), "mean_bp": None, "t": None}
    return {"n": int(len(x)), "mean_bp": round(float(x.mean()) * 1e4, 2), "t": round(float(x.mean() / x.std() * np.sqrt(len(x))), 2)}


def selftest() -> None:
    idx = pd.bdate_range("2022-04-01", "2022-06-30")
    idx = idx[idx != pd.Timestamp("2022-04-15")]                 # Good Friday 2022 was the third Friday
    ev = expiry_sessions(idx)
    assert list(ev.strftime("%Y-%m-%d")) == ["2022-04-14", "2022-05-20", "2022-06-17"], list(ev)
    C = pd.Series(100.0, index=idx)
    O = pd.Series(100.0, index=idx)
    O.loc["2022-05-20"] = 101.0
    bk, tab = opex_books(C, O, pd.Series(0.0, index=idx), 0.75)
    assert abs(bk["opex_overnight"].loc["2022-05-20"] - (0.01 - 1.5e-4)) < 1e-12 and bk["opex_overnight"].abs().sum() < 0.0105
    assert abs(tab.loc["2022-05-20", "net_fade"] - (0.01 - (100 / 101 - 1) - 3e-4)) < 1e-12
    rs = pd.Series([0.10, 0.0, 0.0], index=idx[:3])
    rb = pd.Series(0.0, index=idx[:3])
    s0 = threshold_signal(rs, rb, 0.6, [0.0])                    # band 0: resets every day, so only day 1 deviates
    s9 = threshold_signal(rs, rb, 0.6, [0.9])                    # huge band: never resets, deviation persists
    dev = 0.66 / 1.06 - 0.6
    assert abs(s0.iloc[0] - dev) < 1e-12 and abs(s0.iloc[1]) < 1e-12 and abs(s9.iloc[2] - dev) < 1e-12
    assert len(SPEC["rebal"]["bands"]) == 26 and SPEC["rebal"]["bands"][-1] == 0.025
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/side_published_batch162.py fetch | fingerprint | run | selftest")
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
    store = data / SPEC["store"]
    if argv[0] == "fetch":
        from etf_books_batch import fetch_alpaca
        store.mkdir(parents=True, exist_ok=True)
        C, O = fetch_alpaca(s, SPEC["symbols"], SPEC, SPEC["from"], SPEC["sample_end"] + "T23:59:59Z")
        if len(C) < 2000 or set(SPEC["symbols"]) - set(C.columns):
            sys.exit(f"fetch too thin: {len(C)} days, columns {list(C.columns)}")
        C.to_pickle(store / "close.pkl")
        O.to_pickle(store / "open.pkl")
        print(json.dumps({"days": int(len(C)), "first": str(C.index[0].date()), "last": str(C.index[-1].date()), "columns": list(C.columns)}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 162 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch162", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch162.json"
    if res_file.exists():
        sys.exit("batch 162 already ran; a rerun would be a new trial. Register a new batch instead")
    need = [store / "close.pkl", store / "open.pkl", data / "research" / "dtb3.csv"]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    prov = RG.provenance(Path(__file__), need, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    end = pd.Timestamp(S26.SAMPLE_END)
    C, O = pd.read_pickle(store / "close.pkl").sort_index(), pd.read_pickle(store / "open.pkl").sort_index()
    C, O = C[C.index <= end].dropna(subset=["SPY"]), O[O.index <= end]
    O = O.reindex(C.index)
    idx = C.index
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy_ret = C["SPY"].pct_change(fill_method=None)
    books, tab = opex_books(C["SPY"], O["SPY"], rf, SPEC["bps"]["SPY"])
    books["rebal_threshold_xme"] = rebal_book(C, rf, True)
    refs = {"rebal_threshold_all_days": rebal_book(C, rf, False)}
    night_all = (O["SPY"] / C["SPY"].shift(1) - 1).drop(tab.index, errors="ignore")
    cf = pd.Timestamp(SPEC["opex"]["confirm_from"])
    opex = {"events": int(len(tab)),
            "paper_years_2016_2021": {k: mean_t(tab.loc[tab.index < cf, k]) for k in tab.columns},
            "confirm_2022_on": {k: mean_t(tab.loc[tab.index >= cf, k]) for k in tab.columns},
            "other_days_night": {"before": mean_t(night_all[night_all.index < cf]), "confirm": mean_t(night_all[night_all.index >= cf])}}
    t_on = opex["confirm_2022_on"]["net_overnight"]["t"]
    t_fd = opex["confirm_2022_on"]["net_fade"]["t"]
    opex["confirmed"] = {"opex_overnight": bool(t_on is not None and t_on >= SPEC["opex"]["confirm_t"]),
                         "opex_overnight_fade": bool(t_fd is not None and t_fd >= SPEC["opex"]["confirm_t"])}
    rc = pd.Timestamp(SPEC["rebal"]["confirm_from"])
    rebal = {}
    for k, r in {"rebal_threshold_xme": books["rebal_threshold_xme"], **refs}.items():
        ex = (r - rf.reindex(r.index).fillna(0.0))
        parts = {"paper_years_to_2023_03": ex[ex.index < rc], "confirm_2023_03_on": ex[ex.index >= rc]}
        rebal[k] = {w: {**mean_t(x), "sharpe": round(float(x.mean() / x.std() * np.sqrt(252)), 2) if x.std() > 0 else None,
                        "days_in_position": int((x != 0).sum())} for w, x in parts.items()}
    t_rb = rebal["rebal_threshold_xme"]["confirm_2023_03_on"]["t"]
    rebal["confirmed"] = bool(t_rb is not None and t_rb >= SPEC["rebal"]["confirm_t"])
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "published": True, "opex": opex, "rebal": rebal, "results": {}, "references": {}, "regimes": {}}

    def score_one(k: str, r: pd.Series, trial: bool) -> dict:
        r = r.dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"),
                   "alpha_t": a.get("alpha_t"), "dsr": q.get("dsr")})
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"]
        rs = sc["recent_wf_sharpe"] or -9
        tier = "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below"
        sc["tier_v33"] = tier + (" (published signal)" if trial else " (reference, no trial)")
        sc["hindsight"], sc["published"] = not trial, True
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        return sc

    for k in SPEC["books"]:
        res["results"][k] = score_one(k, books[k], True)
    for k, r in refs.items():
        res["references"][k] = score_one(k, r, False)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k in SPEC["books"]:
        books[k].dropna().rename("ret").to_csv(folder / f"batch162_{k}.csv", header=True)
    row = RG.record(name="batch162", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 162: published side signals (third-Friday opex spike x2; rebalancing threshold outside month-end); 2016 to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("OPEX " + json.dumps(opex, default=str))
    print("REBAL " + json.dumps(rebal, default=str))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "recent_max_dd",
            "full_wf_sharpe", "full_max_dd", "alpha_pa", "beta", "alpha_t", "dsr", "checks", "tier_v33")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    for k, v in res["references"].items():
        print("REFERENCE " + json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "robust")} for k, v in res["regimes"].items()}, default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
