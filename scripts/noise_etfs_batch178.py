"""Batch 178 (docs/29, "Batch 178: the live day rule on eight more ETFs"), server runner, protocol v3.3. Registered first.

Toluwani (Dec 12 2026): "keep looking for something that works". The one intraday rule that holds up is the live day
leg, batch 29's noise_lev_long (noise band on SPY / QQQ 5-minute bars, 30-minute checks, long only, flat at the close;
1.49 since 2020 at measured spreads, batch 174). The three tests that made daily books act intraday all failed
(batches 172, 174, 176), so this batch spends trials on the rule that has intraday information instead: the same rule,
unchanged, on eight more liquid ETFs from other parts of the market, traded in the ETF itself. The list is fixed by
liquidity and asset class before any return is read: IWM (small caps), DIA (Dow), TLT (Treasuries), GLD (gold),
EEM (emerging markets), XLF (banks), XLE (energy), XLK (tech).

Sizing per ETF = the live rule's: exposure min(2% / trailing 14-day daily vol, 3) of the ETF (the live rule holds
up to 3 x 1.0 of a 3x ETF), so a sleeve is the live rule with the 3x ETF replaced by 3x notional in the 1x ETF. The
book is the plain average of the eight sleeves (days a sleeve has no full session count as flat). Two trials:

  noise_etf8_long        the average of the eight sleeves
  noise_etf8_plus_live   half noise_etf8_long, half the live rule (the reference below), rebalanced daily
  noise_lev_long_ref     the live rule at measured spreads (UPRO 1.06, TQQQ 0.83 bps + 0.2 fees): report only, not a trial

Costs for the 1x ETFs: 1.0 bp a side + 0.2 fees, an ASSUMPTION (SPY's measured half-spread is 0.18 bp; these ETFs
were not measured); 2x and 3x reported, plus the cost multiple at which each book's Sharpe halves. Data: Alpaca SIP
5-minute bars, 2016-01-04 to 2025-06-30 (later sealed), scored from 2016-07-01; full sessions only. Judged by the usual
tier; also reported: each sleeve's Sharpe, the correlation of noise_etf8_long with the live rule, and both halves.
Prior evidence: intraday momentum is published on SPY (Gao, Han, Li, Zhou 2018; Zarattini, Aziz, Barbon 2024) and
reported in other markets; batch 27 found IWM's noise band lost to 2 bps costs. Expectation, written first: equity
ETFs positive before costs and weaker than SPY/QQQ; TLT and GLD near zero; noise_etf8_long below on its own, the mix
possibly above the live rule because the sleeves are only partly correlated. Variants of batch 27/29's family: a pass
is labelled "hindsight variant". Trials 2.

  cd ~/abg-next && .venv/bin/python scripts/noise_etfs_batch178.py fingerprint | fetch | run
  python scripts/noise_etfs_batch178.py selftest
Writes research/books/batch178.json ("desk": "day") and batch178_<name>.csv. Research, not advice.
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
import noise_filters_batch174 as B174  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NB = B27.NBARS
SPEC = {
    "batch": "batch178", "protocol": "v3.3", "desk": "day", "base": "batch29 noise_lev_long (58ef1a8473e453a6), rule unchanged",
    "etfs": ["IWM", "DIA", "TLT", "GLD", "EEM", "XLF", "XLE", "XLK"], "notional_mult": 3.0,
    "live": {"signals": ["SPY", "QQQ"], "exec": {"SPY": "UPRO", "QQQ": "TQQQ"}, "bps_side": {"UPRO": 1.06, "TQQQ": 0.83}},
    "bps_side_1x": 1.0, "fees_bps": 0.2, "mix": {"noise_etf8_long": 0.5, "noise_lev_long_ref": 0.5},
    "since": "2016-01-04", "holdout_from": "2025-07-01", "score_from": "2016-07-01", "half_split": "2021-01-01",
    "books": ["noise_etf8_long", "noise_etf8_plus_live", "noise_lev_long_ref"], "reference": "noise_lev_long_ref",
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 571, "this_batch": 2, "alpha": 0.05},
}
NAMES = SPEC["books"]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 178 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def sleeve(m: dict, bps: float) -> tuple[pd.Series, pd.Series, pd.Series]:
    """The live rule traded in the 1x ETF at notional_mult x the 3x-ETF weight: gross, cost, round trips per day."""
    g, c, t, _ = B174.noise_filtered(m, m, bps, "none")
    k = SPEC["notional_mult"]
    return g * k, c * k, t


def build(mats: dict, idx: pd.DatetimeIndex) -> tuple[dict, dict, dict]:
    """Daily gross and cost (as return fractions) for each book on idx, plus sleeve detail."""
    bps1 = SPEC["bps_side_1x"] + SPEC["fees_bps"]
    G, C, info = {}, {}, {"sleeves": {}}
    for sym in SPEC["etfs"]:
        g, c, t = sleeve(mats[sym], bps1)
        G[sym], C[sym] = g.reindex(idx).fillna(0.0), c.reindex(idx).fillna(0.0)
        info["sleeves"][sym] = {"full_sessions": int(len(mats[sym]["days"])), "round_trips": int(t.sum()), "traded_days": int((t > 0).sum())}
    gross = {"noise_etf8_long": pd.DataFrame(G).mean(axis=1)}
    cost = {"noise_etf8_long": pd.DataFrame(C).mean(axis=1)}
    lg, lc = [], []
    for s in SPEC["live"]["signals"]:
        x = SPEC["live"]["exec"][s]
        g, c, _, _ = B174.noise_filtered(mats[s], mats[x], SPEC["live"]["bps_side"][x] + SPEC["fees_bps"], "none")
        lg.append(g), lc.append(c)
    gross["noise_lev_long_ref"] = pd.concat(lg, axis=1).fillna(0.0).sum(axis=1).reindex(idx).fillna(0.0) / len(lg)
    cost["noise_lev_long_ref"] = pd.concat(lc, axis=1).fillna(0.0).sum(axis=1).reindex(idx).fillna(0.0) / len(lc)
    mw = SPEC["mix"]
    gross["noise_etf8_plus_live"] = sum(w * gross[k] for k, w in mw.items())
    cost["noise_etf8_plus_live"] = sum(w * cost[k] for k, w in mw.items())
    info["sleeve_gross"], info["sleeve_cost"] = G, C
    return gross, cost, info


def fetch(s, data: Path) -> dict:
    from abg.research_bot.intraday import MinuteStore, backfill
    st = MinuteStore.for_data_dir(data)
    syms = tuple(SPEC["etfs"] + SPEC["live"]["signals"] + list(SPEC["live"]["exec"].values()))
    out = backfill(st, s.alpaca_key_id, s.alpaca_secret_key, syms, SPEC["since"])
    cov = {}
    for sym in syms:
        df = st.frame(sym, SPEC["since"], SPEC["holdout_from"])
        n = df.groupby(df.index.normalize()).size() if len(df) else pd.Series(dtype=int)
        cov[sym] = {"sessions": int(len(n)), "full_sessions": int((n == NB).sum())} if len(n) else "not in data"
    st.close()
    return {"errors": {k: v for k, v in out["by_symbol"].items() if v.get("error")} or None, "coverage": cov}


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/noise_etfs_batch178.py fetch | fingerprint | run | selftest")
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
        sys.exit(f"not registered: write 'Batch 178 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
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
    RG.assert_not_run(name="batch178", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch178.json"
    if res_file.exists():
        sys.exit("batch 178 already ran; a rerun would be a new trial")
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv"], base=data)
    st = MinuteStore(mdb)
    mats = {}
    for sym in SPEC["etfs"] + SPEC["live"]["signals"] + list(SPEC["live"]["exec"].values()):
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
    gross, cost, info = build(mats, idx)
    bar, n_tr = ledger_bar(), SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    sf, hs = pd.Timestamp(SPEC["score_from"]), pd.Timestamp(SPEC["half_split"])
    sl = {}
    for sym in SPEC["etfs"]:
        g, c = info["sleeve_gross"][sym], info["sleeve_cost"][sym]
        net = (g - c)[idx >= sf]
        sl[sym] = {**info["sleeves"][sym], "sharpe_net": _sharpe(net), "sharpe_net_since_2020": _sharpe(net[net.index >= pd.Timestamp("2020-01-01")]),
                   "sharpe_gross": _sharpe(g[idx >= sf]), "net_pa": round(float(net.mean() * 252), 4)}
    ex = {k: (gross[k] - cost[k])[idx >= sf] for k in NAMES}
    res = {"batch": SPEC["batch"], "desk": "day", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "sleeves": sl, "corr_etf8_vs_live": round(float(ex["noise_etf8_long"].corr(ex["noise_lev_long_ref"])), 3),
           "results": {}, "regimes": {}, "provenance": prov}
    for k in NAMES:
        book = rf + gross[k] - cost[k]
        r = book[book.index >= sf].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_t": a.get("alpha_t"), "beta": a.get("beta"), "dsr": q.get("dsr"),
                   "sharpe_before_costs": _sharpe(gross[k][idx >= sf])})
        stt = CS.stress(r, cost[k].reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(k, stt)
        e = ex[k]
        sc["halves_sharpe_excess"] = {"2016_07_2020_12": _sharpe(e[e.index < hs]), "2021_01_2025_06": _sharpe(e[e.index >= hs])}
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["hindsight"] = "variant of batch 27/29's family"
        sc["role"] = "reference (live rule), not a trial" if k == SPEC["reference"] else "trial"
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
        book.dropna().rename("ret").to_csv(folder / f"batch178_{k}.csv", header=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch178", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 178: the live day rule on eight more ETFs")
    keys = ("role", "from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "recent_max_dd", "full_wf_sharpe", "full_max_dd", "alpha_t", "beta", "dsr", "sharpe_before_costs", "halves_sharpe_excess",
            "checks", "tier_v33", "cost_text")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "corr_etf8_vs_live")}))
    print("SLEEVES " + json.dumps(sl))
    for k in NAMES:
        print(json.dumps({"name": k, **{x: res["results"][k].get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Synthetic bars: a sleeve is exactly 3 x the live rule's weight on the same ETF; the mix is the 50/50 average;
    a planted intraday trend lifts the sleeve's gross; costs scale with notional."""
    import intraday_batch29 as B29
    syms = SPEC["etfs"] + SPEC["live"]["signals"]
    mats = {s: B27.day_matrices(B27._fake_bars(10 + i, 300, 0.0)) for i, s in enumerate(syms)}
    for s, x in SPEC["live"]["exec"].items():
        mats[x] = B27.day_matrices(B29._lev_bars(B27._fake_bars(10 + syms.index(s), 300, 0.0), 3.0))
    idx = mats["SPY"]["days"]
    gross, cost, info = build(mats, idx)
    g1, c1, _, _ = B174.noise_filtered(mats["IWM"], mats["IWM"], 1.2, "none")
    assert np.allclose(info["sleeve_gross"]["IWM"], 3 * g1.reindex(idx).fillna(0.0)) and np.allclose(info["sleeve_cost"]["IWM"], 3 * c1.reindex(idx).fillna(0.0))
    mix = 0.5 * (gross["noise_etf8_long"] + gross["noise_lev_long_ref"])
    assert np.allclose(gross["noise_etf8_plus_live"], mix) and np.allclose(cost["noise_etf8_plus_live"], 0.5 * (cost["noise_etf8_long"] + cost["noise_lev_long_ref"]))
    assert (cost["noise_etf8_long"] >= 0).all() and cost["noise_etf8_long"].sum() > 0
    m0 = B27.day_matrices(B27._fake_bars(3, 300, 0.0))
    mp = B27.day_matrices(B27._fake_bars(3, 300, 0.0008))
    g0, _, _ = sleeve(m0, 0.0)
    gp, _, _ = sleeve(mp, 0.0)
    out = {"flat_gross_pa": round(float(g0.mean() * 252), 4), "planted_gross_pa": round(float(gp.mean() * 252), 4),
           "trips": {s: v["round_trips"] for s, v in info["sleeves"].items()}}
    print(json.dumps(out))
    assert gp.mean() > g0.mean(), "a planted late trend did not lift the sleeve"
    print("selftest ok")


if __name__ == "__main__":
    main()
