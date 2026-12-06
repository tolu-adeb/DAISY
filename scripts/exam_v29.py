"""Exam of blend_v29 (docs/29, "Exam of blend_v29"), server, report only. Marks fixed in docs/29 and MARKS below first.

Batch 29 put blend_v29 (blend_v25a's parts + noise_lev_long, the noise-band day rule traded through UPRO/TQQQ) in tier
"passes (hindsight variant)": 2020-on Sharpe 1.98 +/- 0.74, alpha t 5.07, DSR 0.9999, monthly profit factor 5.63.
Nothing here is selected, reweighted or tuned, so it adds no trials; no tier can rise from it and no series built
here can receive a tier or a paper account without its own registration. Data before 2025-07-01 (holdout sealed).

  1 costs        blend_v29 with the day leg's trading costs at 1x, 2x, 3x and 4x (2.0 bps a side on TQQQ, 2.5 on UPRO
                 at 1x; a signal read at a 5-minute bar's close fills at the NEXT bar's open; the other legs stay at
                 their stored 1x costs, whose own stress is exam_v25a's). Beside each: blend_v25a on the same days.
  2 no hindsight the same mix without the hindsight-picked share-sale leg: blend_v23's parts + noise_lev_long (v23n)
                 and blend_v24's parts + noise_lev_long (v24n), beside blend_v23 / blend_v24 rebuilt on the same days.
                 Reference series ("report, not a trial").
  3 halves       noise_lev_long on the SPY signal alone (UPRO) and on the QQQ signal alone (TQQQ).
  4 years        calendar-year returns of blend_v29 and the day leg; the day leg's correlation with each other part.

  cd ~/abg-next && .venv/bin/python scripts/exam_v29.py fingerprint | run   (or the batch runner)
Writes <data>/research/books/exam_v29.json and exam_v29_<series>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import intraday_batch27 as B27  # noqa: E402
import intraday_batch29 as B29  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
MARKS = {
    "costs": {"at_2x": {"blend_recent_min": 1.2, "above_v25a_same_days": True}, "at_3x": {"blend_recent_min": 1.0},
              "why": "the day leg alone halves at 1.9x; the mix must still clear the goal and still be helped by the day leg at double costs"},
    "no_hindsight": {"v23n_recent_min": 1.2, "v23n_above_v23_same_days": True,
                     "why": "the day leg must lift a mix that has no hindsight-picked leg"},
    "halves": {"each_recent_min": 0.6, "why": "SPY and QQQ signals overlap heavily, so each alone should keep about half of 1.26 or more"},
    "verdict": "exam passed = costs, no_hindsight and halves all pass; tier stays 'passes (hindsight variant)'; final exam = forward paper with intraday fills",
}
SPEC = {"exam": "exam_v29", "of": "blend_v29", "batch29": "58ef1a8473e453a6", "day_leg": "noise_lev_long", "cost_multiples": [1, 2, 3, 4],
        "mixes": {"blend_v29": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "unreg_sale20_short"],
                  "v23n": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short"],
                  "v24n": ["SPY", "tlt_month_end", "rebal_flow_ls", "late_filer20_short", "dilution20_short"]},
        "files": {**B29.SPEC["prior_files"], "dilution20_short": "batch24_dilution20_short.csv"},
        "marks": MARKS, "report_only": True, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b29": B29.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Exam v29 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def short(sc: dict) -> dict:
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_t", "dsr")
    return {k: sc.get(k) for k in keys}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/exam_v29.py fingerprint | run")
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"exam": SPEC["exam"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.config import Settings
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore
    from etf_books_batch import blend
    from overlay_test import tbill
    from sec_events_batch22 import SPEC as B22S
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Exam v29 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    folder = data / "research" / "books"
    res_file = folder / "exam_v29.json"
    if res_file.exists():
        sys.exit("exam_v29 already ran; it is one look")
    stored_day, stored_blend = folder / "batch29_noise_lev_long.csv", folder / "batch29_blend_v29.csv"
    need = [stored_day, stored_blend] + [folder / f for f in SPEC["files"].values()]
    if any(not f.exists() for f in need):
        sys.exit(f"missing: {[f.name for f in need if not f.exists()]}")
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv"] + need, base=data)
    st = MinuteStore(mdb)
    mats = {sym: B27.day_matrices(st.frame(sym, B29.SPEC["since"], B29.SPEC["holdout_from"])) for sym in ("SPY", "QQQ", "UPRO", "TQQQ")}
    st.close()
    cut = pd.Timestamp(B29.SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(B29.SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    b, bps = B29.SPEC["books"]["noise_lev_long"], B29.SPEC["bps_side"]
    G, Cc = {}, {}
    for sig, ex in (("SPY", "UPRO"), ("QQQ", "TQQQ")):
        g, c, _ = B29.noise_book(mats[sig], mats[ex], None, B29.SPEC["lev_factor"], b, bps[ex], bps[ex])
        G[sig], Cc[sig] = g.reindex(idx).fillna(0.0), c.reindex(idx).fillna(0.0)
    g_all, c_all = (G["SPY"] + G["QQQ"]) / 2, (Cc["SPY"] + Cc["QQQ"]) / 2

    def day(m: float) -> pd.Series:
        return rf + g_all - m * c_all

    sd = pd.read_csv(stored_day, index_col=0, parse_dates=True)["ret"]
    rebuild = float((day(1.0).reindex(sd.index) - sd).abs().max())
    if rebuild > 1e-9:
        sys.exit(f"the day leg does not rebuild (max difference {rebuild:.3g}); data changed since batch 29")
    parts = {k: pd.read_csv(folder / f, index_col=0, parse_dates=True)["ret"].reindex(idx) for k, f in SPEC["files"].items()}
    parts["SPY"] = spy_ret

    def mix(cols: list[str], day_leg: pd.Series | None) -> pd.Series:
        P = pd.DataFrame({k: parts[k] for k in cols})
        if day_leg is not None:
            P["noise_lev_long"] = day_leg
        P = P[P.notna().all(axis=1).cumsum() > 0]
        return blend(P, rf.reindex(P.index).fillna(0.0), B22S["blend"])["ret"]

    bar = B29.ledger_bar()
    n_tr = RG.trials()
    sf = pd.Timestamp(B29.SPEC["score_from"])

    def score(r: pd.Series) -> dict:
        r = r[r.index >= sf].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, B29.SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_t": a.get("alpha_t"), "dsr": q.get("dsr")})
        return sc

    series, res = {}, {"exam": SPEC["exam"], "fingerprint": fingerprint(), "trials": n_tr, "ledger_t_bar": bar, "rebuild_check": rebuild, "marks": MARKS,
                       "assumptions": {"bps_side_1x": {"TQQQ": bps["TQQQ"], "UPRO": bps["UPRO"]}, "fill": "next 5-minute bar's open after the signal bar closes",
                                       "measured_spread": "not in data (untested assumption)"}}
    # 1 costs
    cols29 = SPEC["mixes"]["blend_v29"]
    base25 = mix(cols29, None)
    costs = {}
    for m in SPEC["cost_multiples"]:
        r = mix(cols29, day(float(m)))
        series[f"blend_v29_cost{m}x"] = r
        sc, sd_leg = score(r), score(day(float(m)))
        ref = score(base25.reindex(r.dropna().index))
        costs[f"{m}x"] = {"blend": short(sc), "v25a_same_days_recent": ref.get("recent_wf_sharpe"), "day_leg_recent": sd_leg.get("recent_wf_sharpe"),
                          "day_leg_full": sd_leg.get("full_wf_sharpe"), "day_leg_recent_cagr": sd_leg.get("recent_cagr")}
    sb = pd.read_csv(stored_blend, index_col=0, parse_dates=True)["ret"]
    res["blend_rebuild_check"] = float((series["blend_v29_cost1x"].reindex(sb.index) - sb).abs().max())
    c2, c3 = costs["2x"], costs["3x"]
    costs["pass"] = bool((c2["blend"]["recent_wf_sharpe"] or -9) >= MARKS["costs"]["at_2x"]["blend_recent_min"]
                         and (c2["blend"]["recent_wf_sharpe"] or -9) > (c2["v25a_same_days_recent"] or 9)
                         and (c3["blend"]["recent_wf_sharpe"] or -9) >= MARKS["costs"]["at_3x"]["blend_recent_min"])
    res["costs"] = costs
    # 2 no hindsight
    nh = {}
    for name in ("v23n", "v24n"):
        with_day, without = mix(SPEC["mixes"][name], day(1.0)), mix(SPEC["mixes"][name], None)
        series[name] = with_day
        a, b0 = score(with_day), score(without.reindex(with_day.dropna().index))
        nh[name] = {"with_day_leg": short(a), "without_same_days": short(b0), "years": a.get("years_ret")}
    v = nh["v23n"]
    nh["pass"] = bool((v["with_day_leg"]["recent_wf_sharpe"] or -9) >= MARKS["no_hindsight"]["v23n_recent_min"]
                      and (v["with_day_leg"]["recent_wf_sharpe"] or -9) > (v["without_same_days"]["recent_wf_sharpe"] or 9))
    res["no_hindsight"] = nh
    # 3 halves
    hv = {}
    for sig in ("SPY", "QQQ"):
        r = rf + G[sig] - Cc[sig]
        series[f"noise_lev_long_{sig}"] = r
        hv[sig] = short(score(r))
    hv["pass"] = bool(all((hv[k]["recent_wf_sharpe"] or -9) >= MARKS["halves"]["each_recent_min"] for k in ("SPY", "QQQ")))
    res["halves"] = hv
    # 4 years and correlations (report)
    b29 = score(series["blend_v29_cost1x"])
    ex = pd.DataFrame({**{k: parts[k] for k in cols29}, "noise_lev_long": day(1.0)}).sub(rf, axis=0)
    ex = ex[ex.index >= pd.Timestamp("2020-01-01")].dropna()
    res["report"] = {"blend_v29_years": b29.get("years_ret"), "day_leg_years": score(day(1.0)).get("years_ret"),
                     "day_leg_corr_2020on": {k: round(float(ex["noise_lev_long"].corr(ex[k])), 3) for k in cols29}}
    res["exam_passed"] = bool(costs["pass"] and nh["pass"] and hv["pass"])
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, r in series.items():
        r.dropna().rename("ret").to_csv(folder / f"exam_v29_{k}.csv", header=True)
    print(json.dumps({"exam": "exam_v29", "fingerprint": fingerprint(), "trials": n_tr, "rebuild_check": rebuild, "blend_rebuild_check": res["blend_rebuild_check"],
                      "result_sha256": RG.sha256_file(res_file), "exam_passed": res["exam_passed"]}))
    print("ASSUME " + json.dumps(res["assumptions"]))
    for m in SPEC["cost_multiples"]:
        print(f"COSTS {m}x " + json.dumps(costs[f"{m}x"], default=str))
    print("COSTS pass " + json.dumps(costs["pass"]))
    for name in ("v23n", "v24n"):
        print(f"NOHINDSIGHT {name} " + json.dumps({k: nh[name][k] for k in ("with_day_leg", "without_same_days")}, default=str))
    print("NOHINDSIGHT pass " + json.dumps(nh["pass"]))
    print("HALVES " + json.dumps(hv, default=str))
    print("REPORT " + json.dumps(res["report"], default=str))


if __name__ == "__main__":
    main()
