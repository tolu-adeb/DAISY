"""Batch 28 (docs/29, "Batch 28: SEC bad-news items and distress clusters"), server, protocol v3.3. Registered first.

Fresh SEC events joined to the clean pool, rules fixed before any return is read, all counted. 8-K items that batches
22-25 have not touched, each a documented bad-news disclosure with a drift after it in the literature:
  impairment    item 2.06, material impairments (write-downs);
  restructuring item 2.05, costs of exit or disposal activities (restructurings);
  rights_change item 3.03, material modification of the rights of security holders (reverse splits, poison pills,
                dividend cuts written into the charter).
Plus one join of filings with each other rather than with prices: a distress CLUSTER, the second bad-news filing of a
company within 60 days (bad news = 8-K items 3.02, 4.01, 4.02, 3.01, 2.04, 5.02, 2.05, 2.06 or an NT 10-K / NT 10-Q),
shorted from the second filing. Each is a 20-session short with batch 22's sizing and costs (2% an event, short gross
capped at 50%, SPY hedge, borrow 5% a year, 10 bps a side) on the clean pool. negative_union20_short shorts the three new
items together; blend_v28 = blend_v25a's parts (SPY, tlt_month_end, rebal_flow_ls, late_filer20_short,
unreg_sale20_short) + negative_union20_short, fixed now, before any of these books is seen. Scoring is protocol v3.3:
everything in v3.2 plus the profit-factor condition (monthly profit factor since 2020 >= 2.0, above SPY's, return above
SPY's, 2020-on worst drop >= -20%), reported beside Sharpe for every book. Every-regime test on all six (report only).
Data: batch 23's sec_8k store and batch 22's NT index (no fetch), bars before 2025-07-01. Trials 6 (227 -> 233).

  cd ~/abg-next && .venv/bin/python scripts/sec_negative_batch28.py fingerprint | run   (or the batch runner)
Writes <data>/research/books/batch28.json and batch28_<name>.csv. Research, not advice.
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
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
from etf_books_batch import blend  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
BOOK = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
SPEC = {
    "batch": "batch28", "protocol": "v3.3", "base": "batch25 (feb8c573c800bf4f)", "since": "2015-01-01",
    "items_8k": {"impairment": "2.06", "restructuring": "2.05", "rights_change": "3.03"},
    "cluster": {"items": ["3.02", "4.01", "4.02", "3.01", "2.04", "5.02", "2.05", "2.06"], "nt_forms": ["NT 10-K", "NT 10-Q"],
                "window_days": 60, "min_events": 2},
    "books": {"impair20_short": ["impairment"], "restruct20_short": ["restructuring"], "rights20_short": ["rights_change"],
              "cluster20_short": ["cluster"], "negative_union20_short": ["impairment", "restructuring", "rights_change"]},
    "book_rule": BOOK, "borrow_pa": 0.05,
    "blends": {"blend_v28": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "negative_union20_short"]},
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 227, "this_batch": 6, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b24": B24.fingerprint(), "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 28 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def all_events(data: Path, sic: dict, kept: set) -> tuple[dict[str, pd.DataFrame], dict]:
    """Item events from the sec_8k store, NT events from the batch 22 index, and the distress cluster built from both."""
    sym_of = {}
    for sym, v in sic.items():
        if sym in kept and v and v.get("cik"):
            sym_of.setdefault(int(v["cik"]), sym)
    want = set(SPEC["items_8k"].values()) | set(SPEC["cluster"]["items"])
    rows = []
    for f in (data / "research" / "sec_8k" / "cik").glob("*.json"):
        sym = sym_of.get(int(f.stem))
        if sym is None:
            continue
        for r in json.loads(f.read_text()):
            if str(r.get("date", "")) < SPEC["since"]:
                continue
            items = {x.strip() for x in str(r["items"]).split(",")}
            for code in items & want:
                rows.append({"symbol": sym, "date": r["date"], "form": r["form"], "code": code})
    df = pd.DataFrame(rows, columns=["symbol", "date", "form", "code"])
    df["date"] = pd.to_datetime(df["date"])
    nt, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    nt = nt["late_filer"].assign(code="NT")
    nt = nt[nt["date"] >= pd.Timestamp(SPEC["since"])]
    out, rep = {}, {}
    for ev, code in SPEC["items_8k"].items():
        e = df[df["code"] == code].drop_duplicates(["symbol", "date"]).sort_values("date")
        out[ev] = e[["symbol", "date", "form"]]
    bad = pd.concat([df[df["code"].isin(SPEC["cluster"]["items"])][["symbol", "date", "form", "code"]], nt[["symbol", "date", "form", "code"]]],
                    ignore_index=True).drop_duplicates(["symbol", "date"]).sort_values(["symbol", "date"])
    w = pd.Timedelta(days=SPEC["cluster"]["window_days"])
    prev = bad.groupby("symbol")["date"].shift(1)
    trig = bad[(bad["date"] - prev) <= w] if SPEC["cluster"]["min_events"] == 2 else bad.iloc[0:0]
    out["cluster"] = trig[["symbol", "date", "form"]].sort_values("date")
    for ev, e in out.items():
        rep[ev] = {"events": int(len(e)), "names": int(e["symbol"].nunique()),
                   "by_year": {int(k): int(v) for k, v in e["date"].dt.year.value_counts().sort_index().items()}}
    rep["bad_news_pool"] = {"events": int(len(bad)), "names": int(bad["symbol"].nunique())}
    return out, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/sec_negative_batch28.py fingerprint | run")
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
        sys.exit(f"not registered: write 'Batch 28 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch28", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch28.json"
    if res_file.exists():
        sys.exit("batch 28 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / "wide_clean"
    k8 = data / "research" / "sec_8k" / "cik"
    need = [folder / "batch22_late_filer20_short.csv", folder / "batch24_unreg_sale20_short.csv"]
    if not k8.exists() or not all(f.exists() for f in need):
        sys.exit("needs batch 23's 8-K store, batch 22 and batch 24 first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv"] + need + sorted(
        (data / "research" / "sec_index").glob("form_*.csv")) + sorted(k8.glob("*.json"))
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
    books, books0, info = {}, {}, {}
    for k, evs in SPEC["books"].items():
        e = pd.concat([ev[x] for x in evs], ignore_index=True).drop_duplicates(["symbol", "date"]).sort_values("date")
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, BOOK, B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, BOOK, {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
    prior = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"] for k, f in B22.SPEC["prior_files"].items() if (folder / f).exists()}
    prior["late_filer20_short"] = pd.read_csv(need[0], index_col=0, parse_dates=True)["ret"]
    prior["unreg_sale20_short"] = pd.read_csv(need[1], index_col=0, parse_dates=True)["ret"]
    pool = pd.DataFrame({"SPY": spy_ret, **{k: v.reindex(idx) for k, v in prior.items()}, **books})
    for name, cols in SPEC["blends"].items():
        P = pool[cols]
        P = P[P.notna().all(axis=1).cumsum() > 0]
        books[name] = blend(P, rf.reindex(P.index).fillna(0.0), B22.SPEC["blend"])["ret"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        if k in books0:
            sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch28_{k}.csv", header=True)
    row = RG.record(name="batch28", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 28: SEC bad-news items and distress clusters")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "checks", "v32_significant", "tier_v33", "near_stretch", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
