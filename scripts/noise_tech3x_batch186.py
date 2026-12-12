"""Batch 186 (docs/29, "Batch 186: the long-and-short day rule on tech through 3x ETFs"), server runner, v3.3. Registered first.

Toluwani's ten-batch run (Dec 12 2026), batch 4 of 10. Lessons so far: the day rule's edge lives in SPY, QQQ and XLK
(batch 178: XLK 1.13 before costs; other ETFs ~0); a plain intraday short keeps the short side (batch 180); and what
decides survival is cost per unit of exposure, so the rule only works through 3x ETFs (batch 182). This batch takes
the one other place the edge showed up, tech, and trades it the cheap way: signal on the 1x ETF, trades in its 3x ETF,
long above the upper band, short (sell the 3x ETF short) below the lower band, flat at the close; everything else is
batch 180's noise_lev_both_short3x unchanged.

  sleeves      XLK -> TECL (3x tech), SOXX -> SOXL (3x semiconductors)
  trial        noise_tech3x_both = plain average of the two sleeves
  report only  each sleeve; correlation with batch 180's index book (re-built here); the 50/50 mix's Sharpe

Costs: 2.0 bps a side + 0.2 fees + 0.5 bp locate per short, ASSUMED (TECL / SOXL spreads not measured; about twice
UPRO's 1.06 to be cautious); 2x / 3x reported. Alpaca SIP 5-minute bars 2016-01-04 to 2025-06-30 (later sealed), scored
from 2016-07-01, full sessions only. Usual tier. Limits: SOXL's index changed in 2021 (signal stays SOXX); 3x ETFs
were thinner in 2016-17. Expectation, written first: positive and highly correlated with the QQQ half of the index
book, so the mix gains little. A pass is a "hindsight variant" (tech picked after batch 178). Trials 1.

  cd ~/abg-next && .venv/bin/python scripts/noise_tech3x_batch186.py fingerprint | fetch | run
  python scripts/noise_tech3x_batch186.py selftest
Writes research/books/batch186.json ("desk": "day") and batch186_<name>.csv. Research, not advice.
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
import noise_short_batch180 as B180  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NB = B27.NBARS
SPEC = {
    "batch": "batch186", "protocol": "v3.3", "desk": "day", "base": "batch180 noise_lev_both_short3x (26abc23039e866ea), rule unchanged",
    "sleeves": {"XLK": "TECL", "SOXX": "SOXL"}, "bps_side": 2.0, "fees_bps": 0.2, "locate_bps_per_short": 0.5,
    "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01", "half_split": "2021-01-01",
    "book": "noise_tech3x_both", "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 577, "this_batch": 1, "alpha": 0.05},
}
NAMES = [SPEC["book"]]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 186 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def run_rule(sig: dict, ex: dict, bps: float, locate: float):
    """batch 180's short3x rule with this batch's costs; batch 180's SPEC is restored afterwards."""
    loc0 = B180.SPEC["locate_bps_per_short"]
    B180.SPEC["locate_bps_per_short"] = locate
    try:
        return B180.noise_both(sig, ex, None, bps, bps, "short3x")
    finally:
        B180.SPEC["locate_bps_per_short"] = loc0


def build(mats: dict, idx: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series, dict]:
    b = SPEC["bps_side"] + SPEC["fees_bps"]
    G, C, info = {}, {}, {}
    for sig, ex in SPEC["sleeves"].items():
        g, c, tl, ts = run_rule(mats[sig], mats[ex], b, SPEC["locate_bps_per_short"])
        G[sig], C[sig] = g.reindex(idx).fillna(0.0), c.reindex(idx).fillna(0.0)
        info[sig] = {"exec": ex, "long_trips": int(tl.sum()), "short_trips": int(ts.sum())}
    return pd.DataFrame(G).mean(axis=1), pd.DataFrame(C).mean(axis=1), {"sleeves": info, "G": G, "C": C}


def index_book(mats: dict, idx: pd.DatetimeIndex) -> pd.Series:
    """batch 180's noise_lev_both_short3x net of costs (excess of T-bills), re-built for correlation and the mix."""
    lg, lc = [], []
    for s in B180.SPEC["signals"]:
        x = B180.SPEC["long"][s]
        b = B180.SPEC["bps_side"][x] + B180.SPEC["fees_bps"]
        g, c, _, _ = B180.noise_both(mats[s], mats[x], None, b, b, "short3x")
        lg.append(g), lc.append(c)
    return (pd.concat(lg, axis=1).fillna(0.0).sum(axis=1) - pd.concat(lc, axis=1).fillna(0.0).sum(axis=1)).reindex(idx).fillna(0.0) / len(lg)


def fetch(s, data: Path) -> dict:
    from abg.research_bot.intraday import MinuteStore, backfill
    st = MinuteStore.for_data_dir(data)
    syms = tuple(list(SPEC["sleeves"]) + list(SPEC["sleeves"].values()))
    out = backfill(st, s.alpaca_key_id, s.alpaca_secret_key, syms, SPEC["since"])
    cov = {}
    for sym in syms:
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        n = df.groupby(df.index.normalize()).size() if len(df) else pd.Series(dtype=int)
        cov[sym] = {"sessions": int(len(n)), "full_sessions": int((n == NB).sum()), "full_by_year": {int(y): int(v) for y, v in (n == NB).groupby(n.index.year).sum().items()}} if len(n) else "not in data"
    st.close()
    return {"errors": {k: v for k, v in out["by_symbol"].items() if v.get("error")} or None, "coverage": cov}


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/noise_tech3x_batch186.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 186 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    if argv[0] == "fetch":
        print("FETCH " + json.dumps(fetch(s, data), default=str))
        return
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    RG.require_clean()
    RG.assert_not_run(name="batch186", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch186.json"
    if res_file.exists():
        sys.exit("batch 186 already ran; a rerun would be a new trial")
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv"], base=data)
    st = MinuteStore(mdb)
    mats = {}
    for sym in list(SPEC["sleeves"]) + list(SPEC["sleeves"].values()) + B180.SPEC["signals"] + list(B180.SPEC["long"].values()):
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        if df.empty:
            sys.exit(f"{sym}: not in data (run fetch first)")
        mats[sym] = B27.day_matrices(df)
    st.close()
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    g, c, info = build(mats, idx)
    ix = index_book(mats, idx)
    bar, n_tr = ledger_bar(), SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    sf, hs, y20 = pd.Timestamp(SPEC["score_from"]), pd.Timestamp(SPEC["half_split"]), pd.Timestamp("2020-01-01")
    sl = {}
    for sig in SPEC["sleeves"]:
        net = (info["G"][sig] - info["C"][sig])[idx >= sf]
        sl[sig] = {**info["sleeves"][sig], "sharpe_net": _sharpe(net), "sharpe_net_since_2020": _sharpe(net[net.index >= y20]),
                   "sharpe_gross": _sharpe(info["G"][sig][idx >= sf]), "net_pa": round(float(net.mean() * 252), 4)}
    ex = (g - c)[idx >= sf]
    ixs = ix[idx >= sf]
    mix = 0.5 * ex + 0.5 * ixs
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "sleeves": sl, "corr_vs_index_short3x": round(float(ex.corr(ixs)), 3),
           "report_only": {"index_sharpe": _sharpe(ixs), "index_sharpe_since_2020": _sharpe(ixs[ixs.index >= y20]),
                           "mix_50_50_sharpe": _sharpe(mix), "mix_50_50_sharpe_since_2020": _sharpe(mix[mix.index >= y20]),
                           "mix_50_50_return_pa_since_2020": round(float(mix[mix.index >= y20].mean() * 252), 4)},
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
    sc["hindsight"] = "variant of batch 27/29/180's family; tech picked after batch 178"
    sc["tier_v33"] = ("passes" if base and sig_ok and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                      else "close to goal" if base and rs >= 0.8 else "below")
    res["results"][k] = sc
    res["regimes"][k] = regime_score(r, rf, spy_ret)
    book.dropna().rename("ret").to_csv(folder / f"batch186_{k}.csv", header=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch186", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 186: long-and-short day rule on tech via TECL / SOXL")
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_t", "beta", "dsr", "sharpe_before_costs", "halves_sharpe_excess",
            "checks", "tier_v33", "cost_text")
    print(json.dumps({x: res[x] for x in ("trials_after", "ledger_t_bar", "last_bar", "corr_vs_index_short3x", "report_only")}))
    print("SLEEVES " + json.dumps(sl))
    print(json.dumps({"name": k, **{x: sc.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({x: res["regimes"][k].get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Synthetic bars: a sleeve is exactly batch 180's short3x rule at this batch's costs; batch 180's SPEC is restored;
    the book is the plain average of the two sleeves."""
    import intraday_batch29 as B29
    base = {s: B27._fake_bars(30 + i, 300, 0.0) for i, s in enumerate(SPEC["sleeves"])}
    mats = {s: B27.day_matrices(b) for s, b in base.items()}
    mats.update({x: B27.day_matrices(B29._lev_bars(base[s], 3.0)) for s, x in SPEC["sleeves"].items()})
    idx = mats["XLK"]["days"]
    loc0 = B180.SPEC["locate_bps_per_short"]
    g, c, info = build(mats, idx)
    assert B180.SPEC["locate_bps_per_short"] == loc0, "batch 180's SPEC was not restored"
    B180.SPEC["locate_bps_per_short"] = 0.5
    g1, c1, _, ts = B180.noise_both(mats["SOXX"], mats["SOXL"], None, 2.2, 2.2, "short3x")
    B180.SPEC["locate_bps_per_short"] = loc0
    assert np.allclose(info["G"]["SOXX"], g1.reindex(idx).fillna(0.0)) and np.allclose(info["C"]["SOXX"], c1.reindex(idx).fillna(0.0))
    assert np.allclose(g, pd.DataFrame(info["G"]).mean(axis=1)) and ts.sum() > 0
    print(json.dumps(info["sleeves"]))
    print("selftest ok")


if __name__ == "__main__":
    main()
