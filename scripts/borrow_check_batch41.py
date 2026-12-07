"""Batch 41: do the three SEC short edges survive without the hard-to-borrow names? (protocol v3.3, server runner, auto queue)

The search's three edges are shorts after SEC filings: NT 10-K/Q late filers (batch 22), 8-K 3.02 unregistered sales
(batch 24) and Form D private placements (batch 30). All three assume a 5% a year borrow and that every name can be
borrowed. Batch 40's fails-to-deliver files mark, twice a month, the names where the borrow was failing at the time.
This batch rebuilds each book without the events in names that were in that state when the event happened, as
registered trials, and adds the one-sleeve union that a live desk would actually run:
  late_exhtb20_short    NT 10-K/Q events, minus hard-to-borrow names at the event;
  unreg_exhtb20_short   8-K 3.02 events, minus hard-to-borrow names;
  formd_exhtb20_short   Form D events, minus hard-to-borrow names;
  sec_short_union20_short   all three event lists as one book (one event per company per day), nothing removed.
                        HINDSIGHT: its parts were chosen after their results; it is the implementation sleeve, not a
                        discovery, and is labelled so.
Hard to borrow at the event = in the latest fails file published on or before the event date (publication taken as the
file's last settlement date + 16 calendar days, as in batch 40), the company's failed balance in dollars was in the top
2% of the pool for that file (batch 40's measure). Events before the first published file (mid-2017) cannot be judged
and are kept; their share is reported. Sizing and costs as batch 22 (2% an event, short gross capped 50%, SPY hedge,
borrow 5%, 10 bps a side, 20 sessions). The three stored books are the references and the removed events' books are
diagnostics (what the excluded names earned); none of those is a trial. The ex-HTB books are variants of seen edges
and are labelled so; a variant replaces its parent only after an exam. No blend. Scoring v3.3 (Sharpe 1.2 +
profit-factor goal, alpha t at the ledger bar, DSR, cost stress, regimes, per-year PF line, 2.0 stretch flag); fewer
than MIN_EVENTS events used reads "not in data" and the trial still counts. Data: research/ftd (batch 40's fetch),
research/sec_index, sec_8k, sec_index_supply, bars before 2025-07-01; no fetch. Trials 4 (290 -> 294).

  cd ~/abg-next && .venv/bin/python scripts/borrow_check_batch41.py fingerprint | run   (or the batch runner)
Writes <data>/research/books/batch41.json and batch41_<book>.csv. Research, not advice.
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
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch41", "protocol": "v3.3", "base": "batch22 (late filer), batch24 (unreg sale), batch30 (form d), batch40 (fails measure 2759623c4bf740f4)",
    "htb": {"ratio": "mean(fails x close) / mean(close x volume) over the file's settlement days", "top_share": 0.02, "publication_lag_days": 16,
            "unjudged_before_first_file": "kept"},
    "sources": {"late_filer": "batch22 events()['late_filer']", "unreg_sale": "batch24 all_events()['unregistered_sale']", "form_d": "batch30 all_events()['form_d']"},
    "books": {"late_exhtb20_short": {"source": "late_filer", "exclude_htb": True, "rule": SHORT20},
              "unreg_exhtb20_short": {"source": "unreg_sale", "exclude_htb": True, "rule": SHORT20},
              "formd_exhtb20_short": {"source": "form_d", "exclude_htb": True, "rule": SHORT20},
              "sec_short_union20_short": {"source": "union", "exclude_htb": False, "rule": SHORT20}},
    "hindsight": ["sec_short_union20_short"],
    "variant_of": {"late_exhtb20_short": "late_filer20_short", "unreg_exhtb20_short": "unreg_sale20_short", "formd_exhtb20_short": "formd20_short"},
    "reference": {"late_filer20_short": "batch22_late_filer20_short.csv", "unreg_sale20_short": "batch24_unreg_sale20_short.csv",
                  "formd20_short": "batch30_formd20_short.csv"},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "blends": {},
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 290, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint(), "b24": B24.fingerprint(), "b30": B30.fingerprint()},
                                     sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 41 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def htb_state(data: Path, C: pd.DataFrame, V: pd.DataFrame) -> tuple[list[pd.Timestamp], pd.DataFrame, dict]:
    """Per fails file: publication date and a bool row per symbol, True when the name's ratio was in the top 2% of the pool."""
    files = sorted((data / "research" / "ftd").glob("cnsfails*.csv"))
    idx = C.index
    DV = C * V
    rows, pubs = [], []
    for f in files:
        df = pd.read_csv(f, dtype={"symbol": str})
        if df.empty:
            continue
        df["date"] = pd.to_datetime(df["date"])
        df = df[df["symbol"].isin(C.columns) & df["date"].isin(idx)]
        days = sorted(set(df["date"]))
        if not days:
            continue
        F = df.pivot_table(index="date", columns="symbol", values="fails", aggfunc="sum").reindex(days).fillna(0.0)
        F = F.reindex(columns=C.columns).fillna(0.0)
        dv = DV.loc[days].mean()
        ratio = ((F * C.loc[days]).mean() / dv).where(dv > 0)
        rows.append(ratio.rename(f.stem))
        pubs.append(days[-1] + pd.Timedelta(days=SPEC["htb"]["publication_lag_days"]))
    if not rows:
        return [], pd.DataFrame(columns=C.columns), {"files": 0}
    R = pd.DataFrame(rows)
    top = R.quantile(1 - SPEC["htb"]["top_share"], axis=1)
    H = R.ge(top, axis=0) & (R > 0)
    rep = {"files": int(len(R)), "first_publication": str(pubs[0].date()), "last_publication": str(pubs[-1].date()),
           "names_ever_htb": int(H.any().sum()), "mean_htb_names_per_file": float(H.sum(axis=1).mean())}
    return pubs, H, rep


def split_htb(ev: pd.DataFrame, pubs: list[pd.Timestamp], H: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """(kept events, removed events, counts). An event is removed when its name was hard to borrow in the latest file
    published on or before the event date; events before the first publication are kept and counted as unjudged."""
    if not pubs:
        return ev, ev.iloc[0:0], {"events": int(len(ev)), "unjudged": int(len(ev)), "removed": 0}
    pub_arr = np.array([p.to_datetime64() for p in pubs])
    flags, unjudged = [], 0
    for sym, d in zip(ev["symbol"], ev["date"]):
        i = int(np.searchsorted(pub_arr, d.to_datetime64(), side="right")) - 1
        if i < 0:
            unjudged += 1
            flags.append(False)
            continue
        flags.append(bool(H.iloc[i].get(sym, False)))
    flags = np.array(flags, dtype=bool)
    rec = ev["date"] >= pd.Timestamp("2020-01-01")
    rep = {"events": int(len(ev)), "unjudged": unjudged, "removed": int(flags.sum()),
           "removed_share_judged": float(flags.sum() / max(1, len(ev) - unjudged)),
           "removed_share_2020_on": float(flags[rec.to_numpy()].mean()) if rec.any() else None}
    return ev[~flags], ev[flags], rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/borrow_check_batch41.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 41 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch41", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch41.json"
    if res_file.exists():
        sys.exit("batch 41 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    ftd_files = sorted((data / "research" / "ftd").glob("cnsfails*.csv"))
    refs = {k: folder / v for k, v in SPEC["reference"].items()}
    i22 = sorted((data / "research" / "sec_index").glob("form_*.csv"))
    i30 = sorted((data / "research" / "sec_index_supply").glob("form_*.csv"))
    k8 = sorted((data / "research" / "sec_8k" / "cik").glob("*.json"))
    if not ftd_files or not i22 or not i30 or not k8 or not all(p.exists() for p in refs.values()):
        sys.exit("needs batch 40's fails files, the SEC stores of batches 22/24/30 and their stored book series first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv"] + list(refs.values()) + ftd_files + i22 + i30 + k8
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    src = {"late_filer": B22.events(data, sic)[0]["late_filer"], "unreg_sale": B24.all_events(data, sic, kept)[0]["unregistered_sale"],
           "form_d": B30.all_events(data, sic, kept)[0]["form_d"]}
    src = {k: v[["symbol", "date", "form"]].assign(date=pd.to_datetime(v["date"])).sort_values("date") for k, v in src.items()}
    src["union"] = pd.concat(list(src.values()), ignore_index=True).drop_duplicates(["symbol", "date"]).sort_values("date")
    pubs, H, htb_rep = htb_state(data, C, V)
    ev, removed, split_rep = {}, {}, {}
    for k, b in SPEC["books"].items():
        base = src[b["source"]]
        if b["exclude_htb"]:
            ev[k], removed[k], split_rep[k] = split_htb(base, pubs, H)
        else:
            ev[k], split_rep[k] = base, {"events": int(len(base))}
    ev_rep = {"htb": htb_rep, "sources": {k: {"events": int(len(v)), "names": int(v["symbol"].nunique())} for k, v in src.items()}, "split": split_rep}
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin, diag = {}, {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        books[k], info[k] = B22.event_book(ev[k], C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(ev[k], C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
        if k in removed and len(removed[k]):
            dk = k.replace("_exhtb", "_htbonly")
            diag[dk], info[dk] = B22.event_book(removed[k], C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
    reference = {k: pd.read_csv(p, index_col=0, parse_dates=True)["ret"].reindex(idx) for k, p in refs.items()}
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}, "reference": {}, "diagnostics": {}}
    for k, r in {**books, **reference, **diag}.items():
        kind = "results" if k in books else "reference" if k in reference else "diagnostics"
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        if len(r) < 252:
            res[kind][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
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
        sc["pf_by_year_recent"], sc["pf_year_mean"], sc["pf_year_worst"] = yr, (round(sum(vals) / len(vals), 3) if vals else None), (min(vals) if vals else None)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["hindsight"] = k in SPEC["hindsight"]
        var = SPEC["variant_of"].get(k)
        sc["variant_of"] = var
        tier = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        if kind == "results":
            sc["tier_v33"] = tier + (" (variant)" if var and tier != "not in data" else "") + (" (hindsight)" if sc["hindsight"] else "")
        else:
            sc["tier_v33"] = tier if kind == "reference" else "diagnostic (not a trial)"
        if thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        if var:
            sc["corr_with_parent"] = float(rec.corr(reference[var].reindex(rec.index)))
            sc["parent_recent_wf_sharpe"] = res["reference"].get(var, {}).get("recent_wf_sharpe")
        res[kind][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch41_{k}.csv", header=True)
    row = RG.record(name="batch41", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 41: SEC short edges without hard-to-borrow names; union sleeve")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep, default=str))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "hindsight", "variant_of", "corr_with_parent",
            "parent_recent_wf_sharpe", "near_stretch", "stretch_2_0", "why", "cost_text")
    for k, v in res["reference"].items():
        print("REFERENCE " + json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    for k, v in res["diagnostics"].items():
        print("DIAGNOSTIC " + json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
