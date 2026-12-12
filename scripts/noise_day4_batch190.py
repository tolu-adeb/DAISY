"""Batch 190 (docs/29, "Batch 190: one day book, four 3x ETFs, measured costs"), server runner, protocol v3.3. Registered first.

Toluwani's ten-batch run (Dec 12 2026), batch 6 of 10. Batches 180 and 186 found the long-and-short day rule works
through UPRO / TQQQ (index) and TECL / SOXL (tech). The deployable form is one book. One trial:

  noise_day4_both   plain average of four sleeves, each batch 180's noise_lev_both_short3x rule unchanged:
                    SPY -> UPRO, QQQ -> TQQQ, XLK -> TECL, SOXX -> SOXL (signal on the 1x ETF, long or sold short in
                    the 3x ETF, flat at the close)

Costs, fixed now and read at run time: UPRO 1.06 / TQQQ 0.83 bps a side (measured, docs/29), TECL / SOXL = batch 188's
measured "direct" medians (research/books/batch188.json, costs_bps_side[ETF].direct); + 0.2 fees + 0.5 bp locate per
short (assumed). If batch 188's file is missing the run stops ("not in data"). 2x / 3x reported. Alpaca SIP 5-minute
bars 2016-01-04 to 2025-06-30 (later sealed), scored from 2016-07-01. Usual tier; also halves, each sleeve, and the
correlation between the index pair and the tech pair. Expectation, written first: about the 50/50 mix in batch 186's
report (~1.6 since 2020) less any cost change from batch 188. A pass is a "hindsight variant". Trials 1.

  cd ~/abg-next && .venv/bin/python scripts/noise_day4_batch190.py fingerprint | run
  python scripts/noise_day4_batch190.py selftest
Writes research/books/batch190.json ("desk": "day") and batch190_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import intraday_batch27 as B27  # noqa: E402
import noise_tech3x_batch186 as B186  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch190", "protocol": "v3.3", "desk": "day", "base": "batch180 noise_lev_both_short3x (26abc23039e866ea), rule unchanged",
    "sleeves": {"SPY": "UPRO", "QQQ": "TQQQ", "XLK": "TECL", "SOXX": "SOXL"},
    "bps_side_measured": {"UPRO": 1.06, "TQQQ": 0.83}, "bps_from_batch188": ["TECL", "SOXL"], "fees_bps": 0.2, "locate_bps_per_short": 0.5,
    "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01", "half_split": "2021-01-01",
    "book": "noise_day4_both", "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 578, "this_batch": 1, "alpha": 0.05},
}
NAMES = [SPEC["book"]]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 190 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def bps_table(b188: dict) -> dict:
    out = dict(SPEC["bps_side_measured"])
    for t in SPEC["bps_from_batch188"]:
        v = ((b188.get("costs_bps_side") or {}).get(t) or {}).get("direct")
        if not v:
            raise ValueError(f"{t}: not in data (batch 188 has no measured spread)")
        out[t] = float(v)
    return out


def build(mats: dict, idx: pd.DatetimeIndex, bps: dict) -> tuple[pd.Series, pd.Series, dict]:
    G, C, info = {}, {}, {}
    for sig, ex in SPEC["sleeves"].items():
        g, c, tl, ts = B186.run_rule(mats[sig], mats[ex], bps[ex] + SPEC["fees_bps"], SPEC["locate_bps_per_short"])
        G[sig], C[sig] = g.reindex(idx).fillna(0.0), c.reindex(idx).fillna(0.0)
        info[sig] = {"exec": ex, "bps_side": bps[ex], "long_trips": int(tl.sum()), "short_trips": int(ts.sum())}
    return pd.DataFrame(G).mean(axis=1), pd.DataFrame(C).mean(axis=1), {"sleeves": info, "G": G, "C": C}


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/noise_day4_batch190.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.config import Settings
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 190 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch190", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch190.json"
    if res_file.exists():
        sys.exit("batch 190 already ran; a rerun would be a new trial")
    f188 = folder / "batch188.json"
    if not f188.exists():
        sys.exit("not in data: research/books/batch188.json (measured TECL/SOXL spreads) is missing")
    try:
        bps = bps_table(json.loads(f188.read_text()))
    except ValueError as e:
        sys.exit(str(e))
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv", f188], base=data)
    st = MinuteStore(mdb)
    mats = {}
    for sym in list(SPEC["sleeves"]) + list(SPEC["sleeves"].values()):
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        if df.empty:
            sys.exit(f"{sym}: not in data")
        mats[sym] = B27.day_matrices(df)
    st.close()
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    g, c, info = build(mats, idx, bps)
    bar, n_tr = ledger_bar(), SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    sf, hs, y20 = pd.Timestamp(SPEC["score_from"]), pd.Timestamp(SPEC["half_split"]), pd.Timestamp("2020-01-01")
    sl = {}
    for sig in SPEC["sleeves"]:
        net = (info["G"][sig] - info["C"][sig])[idx >= sf]
        sl[sig] = {**info["sleeves"][sig], "sharpe_net": _sharpe(net), "sharpe_net_since_2020": _sharpe(net[net.index >= y20]),
                   "sharpe_gross": _sharpe(info["G"][sig][idx >= sf])}
    pair = {k: sum((info["G"][s] - info["C"][s]) for s in ks)[idx >= sf] for k, ks in (("index", ("SPY", "QQQ")), ("tech", ("XLK", "SOXX")))}
    ex = (g - c)[idx >= sf]
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "bps_side_used": bps, "sleeves": sl, "corr_index_vs_tech": round(float(pair["index"].corr(pair["tech"])), 3),
           "results": {}, "regimes": {}, "provenance": prov}
    k = SPEC["book"]
    book = rf + g - c
    r = book[book.index >= sf].dropna()
    sc = B19.score(r, rf, spy_ret, None, bar)
    a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
    sc.update({"from": str(r.index[0].date()), "alpha_t": a.get("alpha_t"), "beta": a.get("beta"), "dsr": q.get("dsr"),
               "sharpe_before_costs": _sharpe(g[idx >= sf])})
    stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
    sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(k, stt)
    sc["halves_sharpe_excess"] = {"2016_07_2020_12": _sharpe(ex[ex.index < hs]), "2021_01_2025_06": _sharpe(ex[ex.index >= hs])}
    ch = sc["checks"]
    sig_ok = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
    base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
    rs = sc["recent_wf_sharpe"] or -9
    sc["hindsight"] = "variant of batch 27/29/180/186's family"
    sc["tier_v33"] = ("passes" if base and sig_ok and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                      else "close to goal" if base and rs >= 0.8 else "below")
    res["results"][k] = sc
    res["regimes"][k] = regime_score(r, rf, spy_ret)
    book.dropna().rename("ret").to_csv(folder / f"batch190_{k}.csv", header=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch190", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 190: one day book on UPRO/TQQQ/TECL/SOXL at measured costs")
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_t", "beta", "dsr", "sharpe_before_costs", "halves_sharpe_excess",
            "checks", "tier_v33", "cost_text")
    print(json.dumps({x: res[x] for x in ("trials_after", "ledger_t_bar", "last_bar", "bps_side_used", "corr_index_vs_tech")}))
    print("SLEEVES " + json.dumps(sl))
    print(json.dumps({"name": k, **{x: sc.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({x: res["regimes"][k].get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Costs come from batch 188's direct medians and stop when missing; the book is the plain average of four sleeves,
    each batch 186's rule at its own cost."""
    import intraday_batch29 as B29
    assert bps_table({"costs_bps_side": {"TECL": {"direct": 1.5}, "SOXL": {"direct": 1.2}}}) == {"UPRO": 1.06, "TQQQ": 0.83, "TECL": 1.5, "SOXL": 1.2}
    try:
        bps_table({"costs_bps_side": {"TECL": {"direct": None}}})
        raise AssertionError("missing cost not refused")
    except ValueError:
        pass
    base = {s: B27._fake_bars(50 + i, 250, 0.0) for i, s in enumerate(SPEC["sleeves"])}
    mats = {s: B27.day_matrices(b) for s, b in base.items()}
    mats.update({x: B27.day_matrices(B29._lev_bars(base[s], 3.0)) for s, x in SPEC["sleeves"].items()})
    idx = mats["SPY"]["days"]
    bps = {"UPRO": 1.06, "TQQQ": 0.83, "TECL": 1.5, "SOXL": 1.2}
    g, c, info = build(mats, idx, bps)
    g1, c1, _, _ = B186.run_rule(mats["XLK"], mats["TECL"], 1.7, 0.5)
    assert np.allclose(info["C"]["XLK"], c1.reindex(idx).fillna(0.0)) and np.allclose(g, pd.DataFrame(info["G"]).mean(axis=1))
    print(json.dumps(info["sleeves"]))
    print("selftest ok")


if __name__ == "__main__":
    main()
