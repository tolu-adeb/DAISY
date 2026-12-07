"""Batch 58: one labelled hindsight mix, so the combination of the event books and the crowding book is on the ledger.

Registered Dec 7 2026 (docs/29, batch 58). Protocol v3.3 rules, v3.4 sample (scripts/sample26.py, bars to 2026-11-30).
HINDSIGHT: every part was chosen after its own result was seen, so the mix can never be a clean pass; it is recorded with
its label so the ledger holds what the parts do together.

  blend_v58   SPY, tlt_month_end, rebal_flow_ls, late_filer20_short, unreg_sale20_short, formd20_short (blend_v32's parts)
              + crowd_guard63_short (batch 57, kept (variant)); batch 3's blend rule (inverse-volatility weights at month
              ends from trailing data, 10% target volatility, gross cap, 5 bps on the weight moved), one trial.

Parts are rebuilt on the extended sample exactly as the holdout exam did (batch 22 event engine on research/wide_clean26,
ETF legs on research/etf26), the crowding leg is batch 57's stored series; each rebuilt part is checked against its
stored search-window series (correlation >= 0.95) and blend_v32 is rebuilt on the same sample as the reference line
(no trial: its rule is unchanged). One trial, ledger 348 -> 349.

  cd ~/abg-next && .venv/bin/python scripts/mix_batch58.py fingerprint | run

Writes research/books/batch58.json and batch58_<series>.csv. Research, not advice.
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
import sample26 as S26  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402
from etf_books_batch import SPEC as B3, blend, calendar_book, month_pos  # noqa: E402
from flow_batch5 import SPEC as B5, flow_weights, held_book  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
V32 = ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short", "formd20_short"]
SPEC = {
    "batch": "batch58", "protocol": "v3.3 rules, v3.4 sample", "sample_end": S26.SAMPLE_END, "pool": S26.POOL, "etf": S26.ETF,
    "mixes": {"blend_v58": V32 + ["crowd_guard63_short"]}, "reference": {"blend_v32": V32}, "blend": B22.SPEC["blend"], "rule": SHORT20, "borrow_pa": 0.05,
    "stored_parts": {"formd20_short": "batch30_formd20_short.csv", "late_filer20_short": "batch22_late_filer20_short.csv",
                     "unreg_sale20_short": "batch24_unreg_sale20_short.csv", "crowd_guard63_short": "batch57_crowd_guard63_short.csv"},
    "hindsight": ["blend_v58"], "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01",
    "ledger": {"before": 348, "this_batch": 1, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 58 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/mix_batch58.py fingerprint | run")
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
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 58 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch58", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch58.json"
    if res_file.exists():
        sys.exit("batch 58 already ran; a rerun would be a new trial. Register a new batch instead")
    clean = data / "research" / S26.POOL
    etf_file = data / "research" / S26.ETF / "alp_close.pkl"
    stored = {k: folder / v for k, v in SPEC["stored_parts"].items()}
    need = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", clean / "_pool.json", etf_file, data / "research" / "dtb3.csv"] + list(stored.values())
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    idx_files = sorted((data / "research" / "sec_index").glob("form_*.csv")) + sorted((data / "research" / "sec_index_supply").glob("form_*.csv"))
    prov = RG.provenance(Path(__file__), need + idx_files, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    EC = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = EC["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    ev22, _ = B22.events(data, {k: v for k, v in sic.items() if k in kept})
    ev24, _ = B24.all_events(data, sic, kept)
    ev30, _ = B30.all_events(data, sic, kept)
    events = {"late_filer20_short": ev22["late_filer"], "unreg_sale20_short": ev24["unregistered_sale"].drop_duplicates(["symbol", "date"]).sort_values("date"),
              "formd20_short": ev30["form_d"]}
    parts: dict[str, pd.Series] = {"SPY": spy_ret}
    info = {}
    for k, e in events.items():
        e = e[pd.to_datetime(e["date"]) <= end]
        parts[k], info[k] = B22.event_book(e, C, V, spy, rf, SHORT20, B22.SPEC["bps"], SPEC["borrow_pa"])
    ret = EC.pct_change(fill_method=None)
    _, e_pos = month_pos(idx)
    parts["tlt_month_end"] = calendar_book(ret["TLT"], e_pos < B3["books"]["tlt_month_end"]["last_days"], rf, B3["bps"]["TLT"]).where(ret["TLT"].notna())
    W = flow_weights(EC[["SPY", "TLT"]], B5["books"]["rebal_flow_ls"])
    parts["rebal_flow_ls"] = held_book(ret[["SPY", "TLT"]], W, rf, B5["bps"], B5["borrow_pa"])
    parts["crowd_guard63_short"] = pd.read_csv(stored["crowd_guard63_short"], index_col=0, parse_dates=True)["ret"].reindex(idx)
    repro = {}
    for k, f in stored.items():
        st = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
        a, b = parts[k].align(st, join="inner")
        ok = a.notna() & b.notna()
        repro[k] = {"days": int(ok.sum()), "corr": round(float(a[ok].corr(b[ok])), 4) if ok.sum() > 100 else None}
    if any((v["corr"] or 0) < 0.95 for v in repro.values()):
        sys.exit("a rebuilt part does not match its stored series: " + json.dumps(repro))
    series = {}
    for name, cols in {**SPEC["reference"], **SPEC["mixes"]}.items():
        P = pd.DataFrame({c: parts[c].reindex(idx) for c in cols})
        P = P[P.notna().all(axis=1).cumsum() > 0]
        series[name] = blend(P, rf.reindex(P.index).fillna(0.0), SPEC["blend"])["ret"]
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "reproduction": repro, "part_info": info, "results": {}, "regimes": {}, "part_corr_recent": {}}
    rec = pd.DataFrame({k: v for k, v in parts.items() if k != "SPY"}).loc["2020-01-01":]
    res["part_corr_recent"] = rec.corr().round(2).to_dict()
    for k, r in series.items():
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        if len(r) < 252:
            res["results"][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions"}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        rec_r = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rec_r.groupby(rec_r.index.year):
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
        tier = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        sc["tier_v33"] = tier + (" (hindsight)" if sc["hindsight"] else " (reference, no trial)")
        sc["cost_text"] = "costs are inside each part; the mix pays 5 bps on the weight moved at month ends"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in {**series, **{p: parts[p] for p in ("formd20_short", "late_filer20_short", "unreg_sale20_short", "tlt_month_end", "rebal_flow_ls")}}.items():
        v.dropna().rename("ret").to_csv(folder / f"batch58_{k}.csv", header=True)
    row = RG.record(name="batch58", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 58: hindsight mix blend_v58 = blend_v32 parts + crowd_guard63_short, on the sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("REPRODUCTION " + json.dumps(repro))
    print("PARTCORR " + json.dumps(res["part_corr_recent"]))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "hindsight", "tier_v33", "near_stretch", "stretch_2_0")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
