"""Exam of sv_spike20_short (batch 42's lead) under protocol v3's own-exam steps, server, report only, 0 trials.

Asked Dec 6 2026 after batch 42 (sv_spike20_short = short a clean-pool company for 20 sessions after its 5-session dollar
short volume on FINRA's daily files reaches 3x its own 60-session median and the top 1% of the pool against its daily
dollar volume, SPY-hedged: 2020-on walk-forward Sharpe 1.31 +/- 0.58, 37.8%/yr vs SPY 14.4%, monthly PF 2.69 vs 1.80,
worst drop -44%, alpha t 2.78 under the 3.762 bar, DSR 0.81, not regime robust; tier "kept"). Pass marks are fixed in
docs/29 and in MARKS below before any number is read. Nothing here is selected, reweighted or tuned, so it adds no
trials; the tier cannot rise above what batch 42 gave it. Same window, pool, rules and costs as batch 42.

  1 halves     events split by ticker: sha256(symbol) even = A, odd = B; the book rebuilt on each.
  2 costs      the book at 1x/2x/3x trading costs.
  3 dsr        deflated Sharpe at the ledger's trial count when the exam runs (297 or more).
  4 regimes    the every-regime rule (scripts/laptop_regimes.py).
  5 overlap    is this the SEC short edge seen through another window? Share of spike events with a Form D, an 8-K 3.02
               or an NT 10-K/Q event for the same company within +/- 10 calendar days; daily return correlation since
               2020 with formd20_short, unreg_sale20_short, late_filer20_short and blend_v32; the book rebuilt on the
               spike events with NO SEC event within +/- 10 days (ex-overlap, a diagnostic, not a strategy).
  6 drop       the protocol's crash guard: 2020-on worst drop >= -20%; and where the drop came from (return by calendar
               year, the worst 63-session window and its dates, the share of events in that window).
  7 equal      2020-on Sharpe beside the equal-weight S&P 500 (RSP) when RSP is in data.

  cd ~/abg-next && .venv/bin/python scripts/exam_svspike.py fingerprint | run   (or the batch runner)
Writes <data>/research/books/exam_svspike.json and exam_svspike_<series>.csv. Research, not advice.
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
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
MARKS = {
    "halves": {"book_recent_min": 0.35, "book_alpha_t_min": 1.0},
    "costs": {"multiple": 3.0, "sharpe_min": 1.0, "excess_positive": True},
    "dsr": {"trials_min": 297, "min": 0.95},
    "regimes": "laptop_regimes RULE: >=75% of windows positive, >=60% of stress windows positive, |down beta| <= 0.3",
    "overlap": {"window_days": 10, "corr_max_vs_sec_books": 0.70, "ex_overlap_recent_min": 0.35, "ex_overlap_alpha_t_min": 1.0},
    "drop": {"recent_max_dd_min": -0.20, "worst_window_sessions": 63},
    "equal_weight": {"recent_above_rsp": True, "missing": "not in data (step neither passes nor fails)"},
    "verdict": "exam passed = every step with data passes; tier stays what batch 42 gave (kept); a variant needs a new registered trial",
}
SPEC = {"exam": "exam_svspike", "of": "sv_spike20_short", "batch42": "3fbf657b13765957", "split": "int(sha256(symbol), 16) % 2: 0 = A, 1 = B",
        "marks": MARKS, "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b42": B42.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Exam svspike fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def half(sym: str) -> str:
    return "A" if int(hashlib.sha256(str(sym).encode()).hexdigest(), 16) % 2 == 0 else "B"


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/exam_svspike.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"exam": SPEC["exam"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    import laptop_batch19 as B19
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Exam svspike fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    n_tr = max(MARKS["dsr"]["trials_min"], RG.trials())
    folder = data / "research" / "books"
    res_file = folder / "exam_svspike.json"
    if res_file.exists():
        sys.exit("exam_svspike already ran; it is one look")
    clean = data / "research" / "wide_clean"
    stored = folder / "batch42_sv_spike20_short.csv"
    others = {"formd20_short": folder / "batch30_formd20_short.csv", "unreg_sale20_short": folder / "batch24_unreg_sale20_short.csv",
              "late_filer20_short": folder / "batch22_late_filer20_short.csv"}
    for extra in ("batch32_blend_v32.csv",):
        if (folder / extra).exists():
            others["blend_v32"] = folder / extra
    shv = sorted((data / "research" / "finra_shvol").glob("CNMSshvol*.csv"))
    if not stored.exists() or not all(f.exists() for f in others.values()) or not shv:
        sys.exit("needs batches 22, 24, 30 and 42 first")
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "sic.json", data / "research" / "dtb3.csv", stored, *others.values()] + shv
    prov = RG.provenance(Path(__file__), inputs, base=data)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    S, T, _ = B42.load_shvol(data, C)
    ev42, _ = B42.all_events(S, T, C, V)
    sp = ev42["sv_spike"].drop_duplicates(["symbol", "date"]).sort_values("date")
    sec = pd.concat([B30.all_events(data, sic, kept)[0]["form_d"], B24.all_events(data, sic, kept)[0]["unregistered_sale"],
                     B22.events(data, sic)[0]["late_filer"]], ignore_index=True)
    sec["date"] = pd.to_datetime(sec["date"])
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    rsp, rsp_src = None, "not in data"
    for src in (data / "research" / "wide" / "close.pkl", data / "research" / "stock6" / "close_extra.pkl"):
        try:
            x = pd.read_pickle(src)
            if "RSP" in x.columns and x["RSP"].notna().sum() > 252:
                r_ = x["RSP"].sort_index().reindex(idx).pct_change(fill_method=None)
                rsp = r_ if rsp is None else rsp.combine_first(r_)
                rsp_src = "Alpaca bars in the wide pool files"
        except Exception:
            continue
    rule, bps, borrow = B42.SPEC["books"]["sv_spike20_short"]["rule"], B22.SPEC["bps"], B42.SPEC["borrow_pa"]
    bar = B42.ledger_bar()

    def book(e: pd.DataFrame, zero: bool = False):
        return B22.event_book(e, C, V, spy, rf, rule, {"stock": 0.0, "SPY": 0.0} if zero else bps, borrow)

    def scored(r: pd.Series) -> dict:
        r = r[r.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, rsp, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, B42.SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"), "dsr": q.get("dsr")})
        return sc

    series, res = {}, {"exam": SPEC["exam"], "fingerprint": fingerprint(), "trials": RG.trials(), "dsr_trials": n_tr, "ledger_t_bar": bar,
                       "last_bar": str(idx[-1].date()), "marks": MARKS, "steps": {}}
    full, info = book(sp)
    full0, _ = book(sp, zero=True)
    st = pd.read_csv(stored, index_col=0, parse_dates=True)["ret"]
    j = full.dropna().index.intersection(st.index)
    res["rebuild_check"] = {"max_abs_diff": float((full.reindex(j) - st.reindex(j)).abs().max()), "days": int(len(j))}
    if not res["rebuild_check"]["max_abs_diff"] <= 1e-5 or len(j) < 1000:
        sys.exit(f"rebuilt sv_spike20_short does not match batch 42's stored series: {json.dumps(res['rebuild_check'])}; nothing scored")
    base = scored(full)
    res["sv_spike20_short"] = {**base, "info": info}
    hv = {}
    for h in ("A", "B"):
        e = sp[sp["symbol"].map(half) == h]
        b, inf = book(e)
        series[f"sv_spike20_short_{h}"] = b
        sb = scored(b)
        ok = bool((sb["recent_wf_sharpe"] or -9) >= MARKS["halves"]["book_recent_min"] and (sb["alpha_t"] or -9) >= MARKS["halves"]["book_alpha_t_min"])
        hv[h] = {"events": int(len(e)), "names": int(e["symbol"].nunique()), "book_info": inf, "book": sb, "passes": ok}
    res["steps"]["halves"] = {"by_half": hv, "passes": bool(all(v["passes"] for v in hv.values()))}
    r = full[full.index >= pd.Timestamp(B22.SPEC["score_from"])].dropna()
    cs = CS.stress(r, CS.cost_from_rerun(r, full0.reindex(r.index)), rf, spy_ret)
    row = (cs.get("by_cost_multiple") or {}).get(f"{MARKS['costs']['multiple']:g}x") or {}
    res["steps"]["costs"] = {"stress": cs, "text": CS.as_text("sv_spike20_short", cs),
                             "passes": bool((row.get("sharpe") or -9) >= MARKS["costs"]["sharpe_min"] and (row.get("excess_pa") or -9) > 0)}
    res["steps"]["dsr"] = {"dsr": base["dsr"], "trials": n_tr, "passes": bool((base["dsr"] or 0) >= MARKS["dsr"]["min"])}
    rg = base.get("regimes") or {}
    res["steps"]["regimes"] = {**rg, "passes": bool(rg.get("robust"))}
    # 5 overlap with the SEC event books
    w = pd.Timedelta(days=MARKS["overlap"]["window_days"])
    sec_by = {k: g["date"].sort_values().to_numpy() for k, g in sec.groupby("symbol")}
    near = []
    for sym, d in zip(sp["symbol"], sp["date"]):
        arr = sec_by.get(sym)
        near.append(bool(arr is not None and len(arr) and (abs(arr - d.to_datetime64()).min() <= w.to_timedelta64())))
    sp2 = sp.assign(near=near)
    ex = sp2[~sp2["near"]].drop(columns="near")
    exb, exi = book(ex)
    series["sv_spike_ex_overlap_diag"] = exb
    sx = scored(exb)
    since = pd.Timestamp(B19.SPEC["recent_from"])
    corr = {}
    for k, f in others.items():
        o = pd.read_csv(f, index_col=0, parse_dates=True)["ret"]
        jj = pd.concat([full.rename("a"), o.rename("b")], axis=1).dropna()
        jj = jj[jj.index >= since]
        corr[k] = {"daily_corr_since_2020": float(jj["a"].corr(jj["b"])) if len(jj) > 100 else None, "days": int(len(jj))}
    cmax = max([v["daily_corr_since_2020"] for v in corr.values() if v["daily_corr_since_2020"] is not None] or [None])
    res["steps"]["overlap"] = {"spike_events": int(len(sp2)), "with_sec_event_within_10d": int(sp2["near"].sum()), "share_overlapping": float(sp2["near"].mean()),
                               "corr": corr, "ex_overlap_book": {"events": int(len(ex)), "names": int(ex["symbol"].nunique()), "info": exi, "score": sx},
                               "passes": bool(cmax is not None and cmax <= MARKS["overlap"]["corr_max_vs_sec_books"]
                                              and (sx["recent_wf_sharpe"] or -9) >= MARKS["overlap"]["ex_overlap_recent_min"]
                                              and (sx["alpha_t"] or -9) >= MARKS["overlap"]["ex_overlap_alpha_t_min"])}
    # 6 the drop
    rec = r[r.index >= since]
    eq = (1 + rec).cumprod()
    dd = eq / eq.cummax() - 1
    trough = dd.idxmin()
    peak = eq[:trough].idxmax()
    ws = MARKS["drop"]["worst_window_sessions"]
    roll = (1 + rec).rolling(ws).apply(np.prod, raw=True) - 1
    wend = roll.idxmin()
    wstart = rec.index[max(0, rec.index.get_loc(wend) - ws + 1)]
    in_win = sp2[(sp2["date"] >= wstart) & (sp2["date"] <= wend)]
    by_year = {int(y): float((1 + g).prod() - 1) for y, g in rec.groupby(rec.index.year)}
    res["steps"]["drop"] = {"recent_max_dd": float(dd.min()), "peak": str(peak.date()), "trough": str(trough.date()),
                            "worst_63_sessions": {"start": str(wstart.date()), "end": str(wend.date()), "return": float(roll.min()),
                                                  "events_in_window": int(len(in_win)), "spy_return": float((1 + spy_ret.loc[wstart:wend]).prod() - 1)},
                            "return_by_year": by_year, "passes": bool(dd.min() >= MARKS["drop"]["recent_max_dd_min"])}
    ew = base.get("equal_weight_recent_sharpe")
    res["steps"]["equal_weight"] = {"rsp_recent_sharpe": ew, "recent_sharpe": base["recent_wf_sharpe"], "source": rsp_src,
                                    "passes": None if ew is None else bool(base["recent_wf_sharpe"] > ew)}
    done = [v["passes"] for v in res["steps"].values() if v["passes"] is not None]
    res["exam_passed"] = bool(done and all(done))
    res["tier"] = "kept: batch 42's tier, unchanged by this exam" + ("" if res["exam_passed"] else "; failed exam steps reported beside it")
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in series.items():
        v.dropna().rename("ret").to_csv(folder / f"exam_svspike_{k}.csv", header=True)
    print(json.dumps({"exam": "exam_svspike", "fingerprint": fingerprint(), "rebuild_check": res["rebuild_check"], "dsr_trials": n_tr,
                      "result_sha256": RG.sha256_file(res_file), "provenance": prov.get("combined")}, default=str))
    keys = ("recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "pf_monthly_recent", "recent_max_dd", "full_wf_sharpe", "alpha_t", "beta", "dsr")
    for h, v in hv.items():
        print(json.dumps({"half": h, "events": v["events"], "names": v["names"], "passes": v["passes"], "book": {k: v["book"].get(k) for k in keys}}, default=str))
    print("COSTS " + json.dumps({"text": res["steps"]["costs"]["text"], "by_multiple": cs.get("by_cost_multiple"), "passes": res["steps"]["costs"]["passes"]}, default=str))
    print("DSR " + json.dumps(res["steps"]["dsr"], default=str))
    print("REGIMES " + json.dumps(res["steps"]["regimes"], default=str))
    ov = res["steps"]["overlap"]
    print("OVERLAP " + json.dumps({**{k: ov[k] for k in ("spike_events", "with_sec_event_within_10d", "share_overlapping", "corr", "passes")},
                                   "ex_overlap_book": {"events": ov["ex_overlap_book"]["events"], "names": ov["ex_overlap_book"]["names"],
                                                       **{k: sx.get(k) for k in keys}}}, default=str))
    print("DROP " + json.dumps(res["steps"]["drop"], default=str))
    print("EQUAL " + json.dumps(res["steps"]["equal_weight"], default=str))
    print(json.dumps({"exam_passed": res["exam_passed"], "tier": res["tier"]}))


if __name__ == "__main__":
    main()
