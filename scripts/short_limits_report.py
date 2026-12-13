"""Short-side limits report for the long-and-short day books (docs/29, "Short-side limits report"), server runner.
Registered first; report only, 0 trials; search window only (2016-07-01 to 2025-06-30; the sealed window is left to
exam_day4).

Change 5 of the adopted day-desk review (Toluwani "adopt all", Dec 12 2026). The back-tests short UPRO / TQQQ / TECL /
SOXL with a 0.5 bp assumed locate and no other limit. Three things can bite in real trading:

  1. SEC Rule 201 (short-sale restriction): once a stock or ETF trades 10% or more below its prior close, short sales
     may only be made above the national best bid for the rest of that day and all of the next. A 3x ETF hits 10% on a
     ~3.3% index drop, which is when the short side earns most. Scored here the strict way: a short entry is skipped
     when the restriction is on (triggered earlier today by the 5-minute lows, or yesterday); covers are unaffected.
  2. Locate failures: the broker has no shares to lend. Scored as a share of short entries skipped at random
     (10% and 25%, 20 seeds each, mean and range reported).
  3. Size: each fill's share of its 5-minute bar's dollar volume, for accounts of $100k, $1M and $10M at 1x / 2x / 3x
     (median and 90th percentile), and an impact estimate of 1 x the bar's high-low range x sqrt(share), labelled
     assumed (no impact model has been fitted here).

Books: batch 190's noise_day4_both (four sleeves) and batch 180's noise_lev_both_short3x (index), costs as tested.
Every number reported beside the unlimited book; nothing is a pass or fail, and no rule changes without his yes.

  cd ~/abg-next && .venv/bin/python scripts/short_limits_report.py fingerprint | run
  python scripts/short_limits_report.py selftest
Writes research/books/short_limits_report.json. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import intraday_batch27 as B27  # noqa: E402
import noise_day4_batch190 as B190  # noqa: E402
import noise_short_batch180 as B180  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "report": "short_limits_report", "since": "2016-01-04", "end_before": "2025-07-01", "score_from": "2016-07-01",
    "ssr_drop": 0.10, "locate_miss": [0.10, 0.25], "seeds": 20, "accounts_usd": [100_000, 1_000_000, 10_000_000],
    "sizes": [1, 2, 3], "impact_k": 1.0, "trials": 0,
    "books": {"noise_day4_both": {"SPY": "UPRO", "QQQ": "TQQQ", "XLK": "TECL", "SOXX": "SOXL"}, "noise_lev_both_short3x": {"SPY": "UPRO", "QQQ": "TQQQ"}},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Short limits report fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ssr_state(lx: dict, drop: float) -> tuple[pd.DataFrame, pd.Series]:
    """Per day x bar: True once today's 5-minute low has been 10% under the prior close; per day: on from yesterday."""
    lim = lx["prev_close"] * (1 - drop)
    hit = lx["low"].cummin(axis=1).le(lim, axis=0)
    carried = hit[B27.NBARS - 1].shift(1, fill_value=False).astype(bool)
    return hit, carried


def sleeve(sig: dict, lx: dict, bps: float, ssr: bool = False, miss: float = 0.0, rng=None, fills: list | None = None):
    """batch 180's short3x rule; ssr / miss skip short entries; fills collects (day, bar, side, weight, price) for sizing."""
    n, NB, CHECKS = B180.SPEC["noise"], B27.NBARS, B27.CHECKS
    loc = B180.SPEC["locate_bps_per_short"]
    O, C, H, L, V, pc = sig["open"], sig["close"], sig["high"], sig["low"], sig["volume"], sig["prev_close"]
    o0 = O[0]
    sigma = C.div(o0, axis=0).sub(1).abs().rolling(n["lookback"], min_periods=n["lookback"]).mean().shift(1)
    vol = (C[NB - 1] / pc - 1).rolling(n["lookback"], min_periods=n["lookback"]).std().shift(1)
    w_all = (n["vol_target_day"] / vol / B180.SPEC["lev_factor"]).clip(upper=n["max_w"])
    vwap = (((H + L + C) / 3) * V).cumsum(axis=1) / V.cumsum(axis=1).replace(0, np.nan)
    hi_ref, lo_ref = pd.concat([o0, pc], axis=1).max(axis=1), pd.concat([o0, pc], axis=1).min(axis=1)
    hit, carried = ssr_state(lx, SPEC["ssr_drop"])
    g, c, blocked = (pd.Series(0.0, sig["days"]) for _ in range(3))
    for d in sig["days"].intersection(lx["days"]):
        w = w_all.get(d)
        if not (w and np.isfinite(w)) or not np.isfinite(pc.get(d, np.nan)) or sigma.loc[d, CHECKS].isna().any():
            continue
        pos, entry, pnl, cost, nb = 0, 0.0, 0.0, 0.0, 0
        for k in CHECKS:
            p = C.at[d, k]
            ub, lb = hi_ref[d] * (1 + sigma.at[d, k]), lo_ref[d] * (1 - sigma.at[d, k])
            want = pos
            if pos > 0 and p < max(ub, vwap.at[d, k]):
                want = 0
            elif pos < 0 and p > min(lb, vwap.at[d, k]):
                want = 0
            if want == 0:
                if p > ub:
                    want = 1
                elif p < lb:
                    want = -1
                    if (ssr and (bool(carried.get(d, False)) or bool(hit.at[d, k]))) or (miss and rng.random() < miss):
                        want, nb = 0, nb + 1
            if want != pos:
                px = lx["open"].at[d, k + 1]
                if pos:
                    pnl += pos * (px / entry - 1)
                    cost += bps / 1e4
                if want:
                    entry = px
                    cost += (bps + (loc if want < 0 else 0.0)) / 1e4
                    if fills is not None:
                        fills.append((d, k + 1, want, w, px))
                pos = want
        if pos:
            pnl += pos * (lx["close"].at[d, NB - 1] / entry - 1)
            cost += bps / 1e4
        g[d], c[d], blocked[d] = w * pnl, w * cost, nb
    return g, c, blocked


def book(mats, idx, sleeves: dict, bps: dict, **kw):
    G, C, B = [], [], []
    for s, x in sleeves.items():
        g, c, b = sleeve(mats[s], mats[x], bps[x] + B180.SPEC["fees_bps"], **kw)
        G.append(g.reindex(idx).fillna(0.0)), C.append(c.reindex(idx).fillna(0.0)), B.append(b.reindex(idx).fillna(0.0))
    return sum(G) / len(G) - sum(C) / len(C), float(sum(b.sum() for b in B))


def _stats(ex: pd.Series, rf: pd.Series) -> dict:
    y20 = ex.index >= pd.Timestamp("2020-01-01")
    r = rf + ex
    eq = (1 + r.fillna(0.0)).cumprod()
    sd = lambda x: round(float(x.mean() / x.std() * math.sqrt(252)), 3) if x.std() > 0 else None  # noqa: E731
    return {"sharpe_since_2020": sd(ex[y20]), "sharpe_full": sd(ex), "return_pa_since_2020": round(float(r[y20].mean() * 252), 4),
            "max_dd": round(float((eq / eq.cummax() - 1).min()), 4)}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/short_limits_report.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered(), "report_only": True, "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore
    from overlay_test import tbill
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Short limits report fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="short_limits_report", spec_fingerprint=fingerprint())
    folder = data / "research" / "books"
    f188 = folder / "batch188.json"
    if not f188.exists():
        sys.exit("not in data: research/books/batch188.json")
    bps = B190.bps_table(json.loads(f188.read_text()))
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv", f188], base=data)
    cut = pd.Timestamp(SPEC["end_before"])
    st = MinuteStore(mdb)
    mats = {}
    for sym in list(B190.SPEC["sleeves"]) + list(B190.SPEC["sleeves"].values()):
        df = st.frame(sym, SPEC["since"], SPEC["end_before"])
        if df.empty:
            sys.exit(f"{sym}: not in data")
        mats[sym] = B27.day_matrices(df)
    st.close()
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    idx = spy.index[(spy.index >= pd.Timestamp(SPEC["since"])) & (spy.index < cut)]
    sf = idx >= pd.Timestamp(SPEC["score_from"])
    rf = (tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252)[sf]
    res = {"report": SPEC["report"], "fingerprint": fingerprint(), "bps_side_used": bps, "books": {}, "provenance": prov}
    for name, sl in SPEC["books"].items():
        ex0, _ = book(mats, idx, sl, bps)
        ex1, nb = book(mats, idx, sl, bps, ssr=True)
        out = {"unlimited": _stats(ex0[sf], rf), "ssr_strict": {**_stats(ex1[sf], rf), "short_entries_skipped": nb}}
        for m in SPEC["locate_miss"]:
            runs = [book(mats, idx, sl, bps, ssr=True, miss=m, rng=np.random.default_rng(i))[0][sf] for i in range(SPEC["seeds"])]
            sh = [_stats(x, rf)["sharpe_since_2020"] for x in runs]
            out[f"ssr_plus_locate_miss_{int(m * 100)}pct"] = {**_stats(sum(runs) / len(runs), rf), "sharpe_since_2020_range": [min(sh), max(sh)]}
        # participation per fill: the fill's dollars vs its bar's dollar volume, per sleeve
        part = {}
        for s_, x in sl.items():
            f2: list = []
            sleeve(mats[s_], mats[x], bps[x] + B180.SPEC["fees_bps"], fills=f2)
            for acct in SPEC["accounts_usd"]:
                for k in SPEC["sizes"]:
                    p, im = [], []
                    for d, b, side, w, px in f2:
                        dv = mats[x]["volume"].at[d, b] * px
                        if not (dv and np.isfinite(dv)):
                            continue
                        q = acct * k * w / len(sl)
                        p.append(q / dv)
                        rng_ = (mats[x]["high"].at[d, b] - mats[x]["low"].at[d, b]) / px
                        im.append(SPEC["impact_k"] * rng_ * math.sqrt(q / dv) * 1e4)
                    part.setdefault(f"${acct:,} at {k}x", {})[x] = {
                        "share_of_bar_median": round(float(np.median(p)), 5) if p else None, "share_of_bar_p90": round(float(np.percentile(p, 90)), 5) if p else None,
                        "impact_bps_median_assumed": round(float(np.median(im)), 3) if im else None}
        out["size"] = part
        res["books"][name] = out
    res_file = folder / "short_limits_report.json"
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="short_limits_report", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=0, where="server",
                    provenance=prov, result_file=res_file, note="docs/29 short-side limits report (SSR, locate, size; report only)")
    for name, out in res["books"].items():
        print(name + " " + json.dumps({k: v for k, v in out.items() if k != "size"}))
        print(name + " SIZE " + json.dumps(out["size"]))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """The restriction turns on after a 10% fall and carries to the next day; with no limits the sleeve equals batch
    180's short3x rule; strict SSR and locate misses only ever remove short entries."""
    import intraday_batch29 as B29
    base = {s: B27._fake_bars(70 + i, 260, 0.0) for i, s in enumerate(["SPY", "QQQ"])}
    mats = {s: B27.day_matrices(b) for s, b in base.items()}
    mats.update({B180.SPEC["long"][s]: B27.day_matrices(B29._lev_bars(base[s], 3.0)) for s in base})
    lx = mats["UPRO"]
    d0 = lx["days"][20]
    lx2 = {**lx, "low": lx["low"].copy()}
    lx2["low"].loc[d0, 30] = lx["prev_close"][d0] * 0.85
    hit, carried = ssr_state(lx2, 0.10)
    assert not hit.at[d0, 29] and hit.at[d0, 30] and hit.at[d0, 77] and carried[lx["days"][21]]
    idx = mats["SPY"]["days"]
    sl = {"SPY": "UPRO", "QQQ": "TQQQ"}
    bps = {"UPRO": 1.06, "TQQQ": 0.83}
    ex0, _ = book(mats, idx, sl, bps)
    G = []
    for s, x in sl.items():
        b = bps[x] + B180.SPEC["fees_bps"]
        g, c, _, _ = B180.noise_both(mats[s], mats[x], None, b, b, "short3x")
        G.append((g - c).reindex(idx).fillna(0.0))
    assert np.allclose(ex0, sum(G) / 2), "unlimited sleeve differs from batch 180"
    _, nb = book(mats, idx, sl, bps, miss=1.0, rng=np.random.default_rng(0))
    f_all, f_none = [], []
    sleeve(mats["SPY"], mats["UPRO"], 1.26, fills=f_all)
    sleeve(mats["SPY"], mats["UPRO"], 1.26, miss=1.0, rng=np.random.default_rng(0), fills=f_none)
    assert nb > 0 and all(f[2] > 0 for f in f_none) and sum(f[2] < 0 for f in f_all) > 0
    print(json.dumps({"shorts_skipped_at_100pct_miss": nb}))
    print("selftest ok")


if __name__ == "__main__":
    main()
