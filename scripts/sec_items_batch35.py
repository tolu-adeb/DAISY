"""Batch 35: 8-K items no batch has used: charter amendments, bankruptcy, change in control, new debt (protocol v3.3, server runner, auto queue).

Back to the SEC 8-K store after the calendar-flow family closed (batch 34). Items joined to the clean pool, rules fixed
here before any return is read (2% an event, short gross capped 50%, long 100%, SPY hedge, borrow 5%, 10 bps a side,
20 sessions from the close of the first session after the filing):
  charter20_short    item 5.03, amendments to the articles or bylaws / change in fiscal year. At small companies this is
                     where reverse stock splits are reported; at large ones it is routine governance, so the item is noisy
                     by construction and the test is whether the reverse-split signal survives the noise. Short.
  bankrupt20_short   item 1.03, bankruptcy or receivership. Short (the borrow is often impossible in practice; the book
                     is a test of the drift, not a tradable plan, and says so in its words).
  control20_long     item 5.01, changes in control of the registrant. Long.
  debt20_short       item 2.03, creation of a direct financial obligation (new borrowing). Short.
No blend this batch: a mix with an untested leg has only ever lost ground (batches 28, 33, 34). Scoring v3.3 (Sharpe
1.2 + profit-factor goal, alpha t at the ledger bar, DSR, cost stress, regimes, per-year PF line, 2.0 stretch flag);
fewer than MIN_EVENTS events used reads "not in data" and the trial still counts. Data: the sec_8k store from 2015,
bars before 2025-07-01. Trials 4 (263 -> 267).

  cd ~/abg-next && .venv/bin/python scripts/sec_items_batch35.py fingerprint | run   (or the batch runner)
Writes <data>/research/books/batch35.json and batch35_<book>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 1.0, "side": 1}
MIN_EVENTS = 200
SPEC = {
    "batch": "batch35", "protocol": "v3.3", "base": "batch34 (717e128657e47c9b)",
    "items_8k": {"charter": "5.03", "bankrupt": "1.03", "control": "5.01", "debt": "2.03"}, "since": "2015-01-01",
    "books": {"charter20_short": {"events": ["charter"], "rule": SHORT20}, "bankrupt20_short": {"events": ["bankrupt"], "rule": SHORT20},
              "control20_long": {"events": ["control"], "rule": LONG20}, "debt20_short": {"events": ["debt"], "rule": SHORT20}},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 263, "this_batch": 4, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 35 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def all_events(data: Path, sic: dict, kept: set) -> tuple[dict[str, pd.DataFrame], dict]:
    """Item events from the sec_8k store for pool companies."""
    sym_of = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    rows, n_store = [], 0
    want = set(SPEC["items_8k"].values())
    for f in (data / "research" / "sec_8k" / "cik").glob("*.json"):
        sym = sym_of.get(int(f.stem))
        if sym is None:
            continue
        n_store += 1
        for r in json.loads(f.read_text()):
            if str(r.get("date", "")) < SPEC["since"]:
                continue
            items = {x.strip() for x in str(r["items"]).split(",")}
            for code in items & want:
                rows.append({"symbol": sym, "date": r["date"], "form": r["form"], "code": code})
    k8 = pd.DataFrame(rows, columns=["symbol", "date", "form", "code"])
    k8["date"] = pd.to_datetime(k8["date"])
    out, rep = {}, {}
    for ev, code in SPEC["items_8k"].items():
        e = k8[k8["code"] == code].drop_duplicates(["symbol", "date"]).sort_values("date")
        out[ev] = e[["symbol", "date", "form"]]
        rep[ev] = {"events": int(len(e)), "names": int(e["symbol"].nunique()),
                   "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}}
    rep["companies_with_8k_store"] = n_store
    return out, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/sec_items_batch35.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 35 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch35", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch35.json"
    if res_file.exists():
        sys.exit("batch 35 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    store = sorted((data / "research" / "sec_8k" / "cik").glob("*.json"))
    if not store:
        sys.exit("needs the sec_8k store (batch 23/24 fetch) first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv"] + store
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ev, ev_rep = all_events(data, sic, kept)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = pd.concat([ev[x] for x in b["events"]], ignore_index=True).drop_duplicates(["symbol", "date"]).sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}}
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
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch35_{k}.csv", header=True)
    row = RG.record(name="batch35", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 35: 8-K charter, bankruptcy, control and debt items")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep))
    print("INFO " + json.dumps(info))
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
