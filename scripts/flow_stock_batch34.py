"""Batch 34: forced calendar flows on the clean stock pool (protocol v3.3, server runner, auto queue).

A different data family from the SEC-event batches 22-33: prices and volume alone, on the clean pool, at the dates
when money is forced to move (month-end and quarter-end window dressing and rebalancing, the June index
reconstitution). Rules fixed here before any return is read. Every book is a cross-sectional rank among the pool's
eligible names (price >= $2 and median dollar volume >= $0.5m on the rank date, batch 22's filters), turned into dated
events and run through batch 22's event machinery (2% a name, long gross capped 100% / short gross 50%, so a decile of
200+ names is equal-weighted under the cap; SPY hedge of the same gross; borrow 5% on shorts; 10 bps a side):
  me_loser5_long       at the session three before each month end: the bottom decile of 21-session returns, long from the
                       next close for 5 sessions (the last two of the month and the first three of the next).
  me_winner5_short     the same date and hold: the top decile of 21-session returns, short.
  qe_loser5_long       me_loser5_long at quarter ends only (March, June, September, December).
  june_recon20_long    at the last session of May: among the smaller half of eligible names by median dollar volume,
                       the top decile of 252-session returns, long 20 sessions (the names most likely being added to the
                       small-cap indexes at the June reconstitution; dollar volume stands in for market cap).
  blend_v34            blend_v32's parts + me_loser5_long, fixed now. HINDSIGHT by construction (the Form D leg).
Scoring v3.3 (Sharpe 1.2 + profit-factor goal, alpha t at the ledger bar, DSR, cost stress, regimes, 2.0 stretch flag).
Data: the clean pool's close and volume (2016-01 to 2025-06-30), bars before 2025-07-01. Trials 5 (258 -> 263).

  cd ~/abg-next && .venv/bin/python scripts/flow_stock_batch34.py fingerprint | run   (or the batch runner)
Writes <data>/research/books/batch34.json and batch34_<book>.csv. Research, not advice.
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
from etf_books_batch import blend  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
LONG5 = {"hold": 5, "per_event": 0.02, "cap": 1.0, "side": 1}
SHORT5 = {"hold": 5, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 1.0, "side": 1}
SPEC = {
    "batch": "batch34", "protocol": "v3.3", "base": "batch33 (6d6873942c2d90ba)",
    "rank": {"lookback": 21, "decile": 0.10, "month_end_offset_sessions": 3, "recon_lookback": 252, "recon_rank_month": 5, "recon_small_half": True},
    "books": {"me_loser5_long": {"events": "me_loser", "rule": LONG5}, "me_winner5_short": {"events": "me_winner", "rule": SHORT5},
              "qe_loser5_long": {"events": "qe_loser", "rule": LONG5}, "june_recon20_long": {"events": "recon", "rule": LONG20}},
    "borrow_pa": 0.05,
    "blends": {"blend_v34": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "formd20_short", "me_loser5_long"]},
    "hindsight": ["blend_v34"],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 258, "this_batch": 5, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 34 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def rank_dates(idx: pd.DatetimeIndex) -> dict[str, pd.DatetimeIndex]:
    """Month-end minus 3 sessions (all months / quarter months) and the last session of May."""
    s = pd.Series(np.arange(len(idx)), index=idx)
    last = s.groupby([idx.year, idx.month]).max()
    off = SPEC["rank"]["month_end_offset_sessions"]
    me = [idx[i - off] for i in last.values if i - off >= 0]
    me = pd.DatetimeIndex(me)
    qe = me[me.month.isin([3, 6, 9, 12])]
    may = pd.DatetimeIndex([idx[i] for (y, m), i in last.items() if m == SPEC["rank"]["recon_rank_month"]])
    return {"me": me, "qe": qe, "may": may}


def all_events(C: pd.DataFrame, V: pd.DataFrame) -> tuple[dict[str, pd.DataFrame], dict]:
    f = B22.SPEC["filters"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    elig = (B22.quoted_frame(C) >= f["min_price"]) & (dv >= f["min_dollar_volume"])
    r21 = C / C.shift(SPEC["rank"]["lookback"]) - 1
    r252 = C / C.shift(SPEC["rank"]["recon_lookback"]) - 1
    d = rank_dates(C.index)
    q = SPEC["rank"]["decile"]
    out = {k: [] for k in ("me_loser", "me_winner", "qe_loser", "recon")}

    def pick(ret: pd.Series, ok: pd.Series, top: bool) -> list[str]:
        x = ret[ok & ret.notna()]
        if len(x) < 50:
            return []
        n = max(int(len(x) * q), 1)
        return list((x.nlargest(n) if top else x.nsmallest(n)).index)

    for dt in d["me"]:
        ok = elig.loc[dt]
        out["me_loser"] += [(s_, dt) for s_ in pick(r21.loc[dt], ok, top=False)]
        out["me_winner"] += [(s_, dt) for s_ in pick(r21.loc[dt], ok, top=True)]
    for dt in d["qe"]:
        out["qe_loser"] += [(s_, dt) for s_ in pick(r21.loc[dt], elig.loc[dt], top=False)]
    for dt in d["may"]:
        ok = elig.loc[dt]
        if SPEC["rank"]["recon_small_half"]:
            cut = dv.loc[dt][ok].median()
            ok = ok & (dv.loc[dt] <= cut)
        out["recon"] += [(s_, dt) for s_ in pick(r252.loc[dt], ok, top=True)]
    ev, rep = {}, {}
    for k, rows in out.items():
        e = pd.DataFrame(rows, columns=["symbol", "date"]).assign(form=k)
        ev[k] = e.sort_values("date")
        rep[k] = {"events": int(len(e)), "names": int(e["symbol"].nunique()), "dates": int(e["date"].nunique()),
                  "by_year": {int(a): int(b) for a, b in e["date"].dt.year.value_counts().sort_index().items()}}
    return ev, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/flow_stock_batch34.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 34 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch34", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch34.json"
    if res_file.exists():
        sys.exit("batch 34 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    need = {"late_filer20_short": folder / "batch22_late_filer20_short.csv", "unreg_sale20_short": folder / "batch24_unreg_sale20_short.csv",
            "formd20_short": folder / "batch30_formd20_short.csv"}
    if not all(f.exists() for f in need.values()):
        sys.exit("needs batches 22, 24 and 30 first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", data / "research" / "dtb3.csv", *need.values()]
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    ev, ev_rep = all_events(C, V)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info = {}, {}, {}
    for k, b in SPEC["books"].items():
        e = ev[b["events"]]
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in B22.SPEC["prior_files"].items() if (folder / f).exists()}
    for k, f in need.items():
        prior[k] = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
    pool = pd.DataFrame({"SPY": spy_ret, **{k: v.reindex(idx) for k, v in prior.items()}, **books})
    for name, cols in SPEC["blends"].items():
        P = pool[cols]
        P = P[P.notna().all(axis=1).cumsum() > 0]
        books[name] = blend(P, rf.reindex(P.index).fillna(0.0), B22.SPEC["blend"])["ret"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        if len(r) < 252:
            res["results"][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": k in SPEC["hindsight"]}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in books0:
            sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        rec = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rec.groupby(rec.index.year):
            up, dn = float(g[g > 0].sum()), float(-g[g < 0].sum())
            yr[int(y)] = round(up / dn, 3) if dn > 0 else None
        vals = [v for v in yr.values() if v is not None]
        sc["pf_by_year_recent"] = yr
        sc["pf_year_mean"] = round(float(np.mean(vals)), 3) if vals else None
        sc["pf_year_worst"] = min(vals) if vals else None
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["hindsight"] = k in SPEC["hindsight"]
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch34_{k}.csv", header=True)
    row = RG.record(name="batch34", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 34: forced calendar flows on the clean stock pool")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "hindsight", "near_stretch", "stretch_2_0", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
