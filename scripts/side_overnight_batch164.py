"""Batch 164 (SIDE batch, published signal; Toluwani "yes all 3", Dec 8 2026): the third report signal, overnight-return
quarterly timing (Lou, Polk, Skouras, "A clientele perspective on the equity premium", June 2026 draft, LSE). One trial,
ledger 539 -> 540; step run. Known anomaly, labelled "published"; low power (about 11 quarters after the paper's sample).

Paper (as read from its text; Table VII details not available, so the weight rule is OUR READING):
  open  = SPY volume-weighted price over 9:30-10:00 ET; intraday = close / open - 1;
  overnight = (1 + close-to-close) / (1 + intraday) - 1.
  Monthly log overnight return ON_m; predictor S_m = lambda ON_m + (1 - lambda) S_(m-1), lambda = 1/121 (eq. 1).
  The quarter-end S forecasts the NEXT quarter's SPY excess return with a NEGATIVE sign (-3.36% per sd, t -5.44,
  1997Q1-2023Q4).
Book lps_z_timing: at each quarter end, z = (S - expanding median of past quarter-end S) / expanding sd, signed by the
expanding-window regression slope of next-quarter SPY excess return on S (pairs known by then); SPY weight for the next
quarter = clip(1 + sign x z, 0, 1.5), cash otherwise. First weight after a 4-year burn-in (16 quarter ends).
Confirmation written first: over quarter ends 2023-12-31 on, the slope of next-quarter SPY excess return on the
standardized S is NEGATIVE ("sign holds"); t reported, no t bar (too few quarters).
Deviations: minute-store bars (raw closes, no dividend adjustment in the overnight split) instead of TAQ/CRSP; history
starts where the store's SPY starts; book returns use SPY adjusted daily closes from research/side162 (2016 on);
costs 0.75 bp a side on weight changes.

  cd ~/abg-next && .venv/bin/python scripts/side_overnight_batch164.py fingerprint | run | selftest
Writes research/books/batch164.json and batch164_lps_z_timing.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch164", "protocol": "v3.3 scoring; side batch of a published signal", "sample_end": S26.SAMPLE_END,
    "open_window": ["09:30", "10:00"], "lambda": 1 / 121, "burn_in_quarters": 16, "w_cap": [0.0, 1.5], "bps": 0.75,
    "daily_close_store": "research/side162/close.pkl", "confirm_from": "2023-12-31", "paper_sign": -1,
    "paper": "Lou, Polk, Skouras (2026 draft), 1997Q1-2023Q4",
    "books": ["lps_z_timing"], "published": True, "hindsight": [], "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 539, "this_batch": 1, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 164 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def daily_parts(m: pd.DataFrame) -> pd.DataFrame:
    """Minute bars (ET index, open/high/low/close/volume) -> daily vwap30 open, close, intraday, overnight."""
    lo, hi = SPEC["open_window"]
    day = m.index.normalize()
    hm = m.index.strftime("%H:%M")
    win = m[(hm >= lo) & (hm < hi)]
    px = (win["high"] + win["low"] + win["close"]) / 3
    vw = (px * win["volume"]).groupby(win.index.normalize()).sum() / win["volume"].groupby(win.index.normalize()).sum()
    close = m["close"].groupby(day).last()
    d = pd.DataFrame({"open": vw, "close": close}).dropna()
    d.index = d.index.tz_localize(None)
    d["intra"] = d["close"] / d["open"] - 1
    d["cc"] = d["close"].pct_change()
    d["night"] = (1 + d["cc"]) / (1 + d["intra"]) - 1
    return d.dropna()


def predictor(night: pd.Series) -> pd.Series:
    """Quarter-end EWMA (lambda 1/121) of monthly log overnight returns."""
    on = np.log1p(night).resample("ME").sum()
    lam, s, out = SPEC["lambda"], None, {}
    for t, v in on.items():
        s = v if s is None else lam * v + (1 - lam) * s
        out[t] = s
    s = pd.Series(out)
    return s[s.index.month % 3 == 0]


def weights(S: pd.Series, nxt: pd.Series) -> pd.Series:
    """Quarter-end weight for the next quarter. nxt[q] = SPY excess return over the quarter after q (known at q+1)."""
    out = {}
    qs = list(S.index)
    for i, q in enumerate(qs):
        if i < SPEC["burn_in_quarters"]:
            continue
        past = S.iloc[: i + 1]
        known = [p for p in qs[:i] if p in nxt.index and not np.isnan(nxt[p])]      # outcome of quarter after p ends by q
        if len(known) < 8 or past.std() == 0:
            continue
        b = np.polyfit(S[known].values, nxt[known].values, 1)[0]
        z = (S[q] - past.median()) / past.std()
        out[q] = float(np.clip(1 + np.sign(b) * z, *SPEC["w_cap"]))
    return pd.Series(out, dtype=float)


def book(w: pd.Series, spy: pd.Series, rf: pd.Series) -> pd.Series:
    """Daily returns: weight set at quarter-end close, held through the next quarter; rest in T-bills."""
    wd = w.reindex(spy.index.union(w.index)).ffill().reindex(spy.index).shift(1)
    turn = wd.diff().abs().fillna(wd.abs())
    r = wd * spy + (1 - wd) * rf - turn * SPEC["bps"] / 1e4
    return r[wd.notna()]


def selftest() -> None:
    idx = pd.date_range("2024-01-02 09:30", periods=390, freq="1min", tz="America/New_York")
    m1 = pd.DataFrame({"open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 10.0}, index=idx)
    m2 = m1.copy()
    m2.index = m2.index + pd.Timedelta(days=1)
    m2[["high", "low", "close"]] = 102.0
    m2.loc[m2.index[-1], "close"] = 103.0
    d = daily_parts(pd.concat([m1, m2]))
    assert abs(d["open"].iloc[0] - 102) < 1e-9 and abs(d["intra"].iloc[0] - (103 / 102 - 1)) < 1e-12
    assert abs((1 + d["night"].iloc[0]) * (1 + d["intra"].iloc[0]) - 1.03) < 1e-12
    n = pd.Series(0.001, index=pd.bdate_range("2010-01-01", "2020-12-31"))
    S = predictor(n)
    assert (S.index.month % 3 == 0).all() and S.iloc[-1] > S.iloc[0] > 0
    q = pd.Series(np.arange(30, dtype=float), index=pd.date_range("2010-03-31", periods=30, freq="QE"))
    nx = -0.01 * (q - q.mean())                                                    # perfect negative relation
    w = weights(q, nx)
    assert len(w) and (w <= 1.5).all() and (w >= 0).all() and w.iloc[-1] == 0.0   # high S, negative slope -> out
    spy = pd.Series(0.01, index=pd.bdate_range("2017-01-02", "2017-06-30"))
    r = book(pd.Series({pd.Timestamp("2017-03-31"): 1.0}), spy, spy * 0)
    assert abs(r.iloc[0] - (0.01 - 0.75e-4)) < 1e-12 and abs(r.iloc[1] - 0.01) < 1e-12
    print("selftest ok")


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/side_overnight_batch164.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        selftest()
        return
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.minute.store import read_bars
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 164 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch164", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch164.json"
    if res_file.exists():
        sys.exit("batch 164 already ran; a rerun would be a new trial. Register a new batch instead")
    mroot = Path(os.environ.get("ABG_MINUTE_ROOT", "~/minute-data/store")).expanduser()
    need = [data / SPEC["daily_close_store"], data / "research" / "dtb3.csv"]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing: " + ", ".join(missing))
    end = pd.Timestamp(S26.SAMPLE_END)
    m = read_bars(mroot, "SPY", None, end, rth_only=True)
    if m.empty:
        sys.exit("SPY minute bars: not in data")
    prov = RG.provenance(Path(__file__), need, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    d = daily_parts(m)
    C = pd.read_pickle(data / SPEC["daily_close_store"]).sort_index()["SPY"].dropna()
    C = C[C.index <= end]
    spy = C.pct_change(fill_method=None).dropna()
    rf_all = tbill(data / "research" / "dtb3.csv")
    rf = rf_all.reindex(spy.index).ffill().fillna(0.0) / 252
    # next-quarter SPY excess return from the minute closes (longer history than the adjusted file)
    rfd = rf_all.reindex(d.index).ffill().fillna(0.0) / 252
    qret = ((1 + d["cc"]).resample("QE").prod() - 1) - ((1 + rfd).resample("QE").prod() - 1)
    S = predictor(d["night"])
    S = S[S.index <= qret.index[-1]]
    nxt = qret.shift(-1).reindex(S.index)
    w = weights(S, nxt)
    r = book(w, spy, rf).dropna()
    cf = pd.Timestamp(SPEC["confirm_from"])
    Z = (S - S.mean()) / S.std()
    pairs = pd.DataFrame({"z": Z, "next": nxt}).dropna()
    def slope(p: pd.DataFrame) -> dict:
        if len(p) < 4:
            return {"n": int(len(p)), "slope_pct_per_sd": None, "t": None}
        x, y = p["z"].values, p["next"].values
        b, a = np.polyfit(x, y, 1)
        e = y - (a + b * x)
        se = np.sqrt((e @ e) / (len(p) - 2) / ((x - x.mean()) @ (x - x.mean())))
        return {"n": int(len(p)), "slope_pct_per_sd": round(float(b) * 100, 2), "t": round(float(b / se), 2)}
    conf = {"minute_history_from": str(d.index[0].date()), "quarters": int(len(S)),
            "before_confirm": slope(pairs[pairs.index < cf]), "confirm_2023q4_on": slope(pairs[pairs.index >= cf])}
    sl = conf["confirm_2023q4_on"]["slope_pct_per_sd"]
    conf["sign_holds"] = bool(sl is not None and np.sign(sl) == SPEC["paper_sign"])
    conf["weights_last8"] = {str(k.date()): round(v, 2) for k, v in w.tail(8).items()}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    sc = B19.score(r, rf, spy, None, bar)
    a, q = ES.alpha_t_vs_spy(r, spy, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
    sc.update({"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"),
               "alpha_t": a.get("alpha_t"), "dsr": q.get("dsr")})
    ch = sc["checks"]
    sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
    base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"]
    rs = sc["recent_wf_sharpe"] or -9
    tier = "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below"
    sc["tier_v33"], sc["hindsight"], sc["published"] = tier + " (published signal)", False, True
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(spy.index[-1].date()),
           "published": True, "confirm": conf, "results": {"lps_z_timing": sc}, "regimes": {"lps_z_timing": regime_score(r, rf, spy)},
           "provenance": prov}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    r.rename("ret").to_csv(folder / "batch164_lps_z_timing.csv", header=True)
    row = RG.record(name="batch164", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=1, where="server", provenance=prov,
                    result_file=res_file, note="docs/29 batch 164: published side signal (overnight-return quarterly timing, LPS); sign check")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("CONFIRM " + json.dumps(conf, default=str))
    keys = ("from", "to", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "recent_max_dd",
            "full_wf_sharpe", "full_max_dd", "alpha_pa", "beta", "alpha_t", "dsr", "checks", "tier_v33")
    print(json.dumps({"name": "lps_z_timing", **{x: sc.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "robust")} for k, v in res["regimes"].items()}, default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
