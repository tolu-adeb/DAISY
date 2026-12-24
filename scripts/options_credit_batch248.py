"""Batch 248 (docs/29, "Batch 248: selling credit spreads on the RSI(2) dip signal"), server runner. Registered first.

Toluwani (Dec 24 2026, "go" to the search thread's proposal, after asking "could we use this code [Sriram's Eurodesk] to
run a quick mini test on making/developing option signals?"). Buying options lost in every Dec 15 test (time value,
four half-spreads); the RSI(2) stock signal was the strongest (stock PF 1.30, t 2.47, batch 208). So this batch SELLS
premium on that signal. One counted trial:

  opt_rsi2_credit   RSI(2) < 5 above the 200-day average -> bull put credit spread (sell the at-the-money put, buy the
                    put about 5% lower); RSI(2) > 95 below the 200-day average -> bear call credit spread (sell the
                    at-the-money call, buy the call about 5% higher). Monthly expiry at least 25 days out. Close when the
                    spread can be bought back for half the credit (target) or for twice the credit (stop), else after 5
                    sessions. Return is measured on the most the trade can lose (width - credit). Same 57 names as 208.

Two parts, both written here before any run:
  1. SCREEN, model prices, untested (report, decides nothing on its own): 2016-01 to the last close, every leg priced with
     Black-Scholes (the same formulas as Sriram's Eurodesk pricer, eurodesk/pricing.py, written for the fund's quant team;
     DAISY's abg/analysis/options.py implements them) at the stock's 20-day realized volatility on the entry day, 4% rate,
     marked on daily closes at that same volatility; each leg pays 3% of its value a side (ASSUMED), 2x stress too. It
     cannot see real implied volatility (usually above realized, which favours the seller) or real spreads.
  2. REAL PRICES (the trial): Feb 2024 on, Alpaca daily option VWAPs (trade prints), batch 208's machinery, each leg
     paying half its name's in-session archive spread (median where a name has none, labelled), 2x stress.

How it will be read: the real-price part decides. Mark = per-trade PF >= 1.3 at 1x spread and >= 1.0 at 2x, mean
trade t >= 2.0, book Sharpe (1% of the book at risk per trade) above SPY's on the same days, PF above the same events'
stock trades -> "promising (options)" (2.8 years of option history cannot clear the evidence bar). Otherwise his
auto-keep rule (docs/lessons-options.md) decides whether it goes to the forward options log as "kept below bar". Monthly
multiple shown against his options goals (main 1.5x, stretch 2x a month). Expectation: the screen is positive before
costs (sellers collect time value; the signal leans the right way), the real-price result is near break-even because
four half-spreads on ~$1-2 credits are large. Trials 1.

  cd ~/abg-next && .venv/bin/python scripts/options_credit_batch248.py fingerprint | preflight | fetch | run
  python scripts/options_credit_batch248.py selftest
Writes research/books/batch248.json ("desk": "options"), research/options_wide/{bars_248.pkl,trades_248.csv}. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import pickle
import re
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import options_feasibility as OF  # noqa: E402
import options_wide_batch208 as B208  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch248", "desk": "options", "names": B208.SPEC["names"], "signal": "opt_rsi2_spread (batch 208's RSI(2) rule)",
    "screen_since": "2016-01-04", "real_since": "2024-02-01", "hold": 5,
    "spread": {"otm": 0.05, "min_days": 25, "take": 0.50, "stop": 2.0, "risk_per_trade": 0.01},
    "model": {"vol_days": 20, "rate": 0.04, "leg_cost_pct": 0.03},
    "costs": {"fees_per_share": 0.0003, "stock_bps_side": 2.0, "spreads_from": "in-session archive snapshots"},
    "mark": B208.SPEC["mark"],
    "ledger": {"before": 639, "this_batch": 1},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 248 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def rsi_events(closes: pd.DataFrame, spy: pd.Series, since: str) -> pd.DataFrame:
    sig = {"opt_rsi2_spread": B208.signals(closes, spy)["opt_rsi2_spread"]}
    E = B208.events(sig, closes, since)
    return E.reset_index(drop=True)


# ---------------------------------------------------------------- one credit spread, from leg values
def credit_trade(path: list[tuple], width: float, cost_pct: float, fee: float) -> dict:
    """path = [(day, short_leg_value, long_leg_value), ...] from entry to the hold's end. Sell the short leg at value x
    (1 - cost), buy the long leg at value x (1 + cost); buy back at the reverse. Return on the most it can lose."""
    d0, s0, l0 = path[0]
    credit = s0 * (1 - cost_pct) - l0 * (1 + cost_pct) - 2 * fee
    if not (0 < credit < width):
        return {"status": "no credit"}
    risk = width - credit
    why, d_x, close = "time", path[-1][0], None
    for d, s, l in path[1:]:
        c = min(max(s * (1 + cost_pct) - l * (1 - cost_pct) + 2 * fee, 0.0), width)
        close = c
        if c <= credit * SPEC["spread"]["take"]:
            why, d_x = "target", d
            break
        if c >= credit * SPEC["spread"]["stop"]:
            why, d_x = "stop", d
            break
    if close is None:
        return {"status": "no exit"}
    return {"status": "ok", "credit": credit, "close": close, "pnl": credit - close, "ret": (credit - close) / risk,
            "exit_why": why, "exit_on": d_x}


# ---------------------------------------------------------------- part 1: model-price screen
def screen(E: pd.DataFrame, closes: pd.DataFrame, cost_pct: float) -> pd.DataFrame:
    from abg.analysis.options import bs_price
    m = SPEC["model"]
    vol = np.log(closes).diff().rolling(m["vol_days"]).std() * math.sqrt(252)
    rows = []
    for _, e in E.iterrows():
        sym, side = e["sym"], e["side"]
        kind = "put" if side > 0 else "call"
        S0, K = e["s_in"], e["s_in"]
        K2 = S0 * (1 - SPEC["spread"]["otm"]) if side > 0 else S0 * (1 + SPEC["spread"]["otm"])
        exp = pd.Timestamp(B208.monthly_expiry(e["entry_day"].date(), SPEC["spread"]["min_days"]))
        sig_vol = vol.at[e["sig_day"], sym]
        if not (np.isfinite(sig_vol) and sig_vol > 0):
            rows.append({"status": "no vol"})
            continue
        days = closes.index[(closes.index >= e["entry_day"]) & (closes.index <= e["exit_day"])]
        path = []
        for d in days:
            S, T = closes.at[d, sym], max((exp - d).days, 1) / 365
            path.append((d, float(bs_price(S, K, T, m["rate"], sig_vol, kind=kind)), float(bs_price(S, K2, T, m["rate"], sig_vol, kind=kind))))
        rows.append(credit_trade(path, abs(K - K2), cost_pct, SPEC["costs"]["fees_per_share"]))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- part 2: real prices
def codes(e) -> tuple[list[str], list[str]]:
    kind = "put" if e["side"] > 0 else "call"
    exp = B208.monthly_expiry(e["entry_day"].date(), SPEC["spread"]["min_days"])
    far = e["s_in"] * (1 - SPEC["spread"]["otm"]) if e["side"] > 0 else e["s_in"] * (1 + SPEC["spread"]["otm"])
    return ([OF.occ(e["sym"], exp, kind, k) for k in B208.strike_candidates(e["s_in"])],
            [OF.occ(e["sym"], exp, kind, k) for k in B208.strike_candidates(far)])


def real_trade(e, bars: dict, hs_pct: float, m: int) -> dict:
    shorts, longs = codes(e)
    sc = B208.pick(shorts, e["s_in"], bars, e["entry_day"])
    far = e["s_in"] * (1 - SPEC["spread"]["otm"]) if e["side"] > 0 else e["s_in"] * (1 + SPEC["spread"]["otm"])
    lc = B208.pick(longs, far, bars, e["entry_day"])
    if not sc or not lc or sc == lc:
        return {"status": "no print"}
    S, L = bars[sc], bars[lc]
    days = S.index.intersection(L.index)
    days = days[(days >= e["entry_day"]) & (days <= e["exit_day"])]
    if not len(days) or days[0] != e["entry_day"]:
        return {"status": "no print"}
    width = abs(int(sc[-8:]) - int(lc[-8:])) / 1000
    path = [(d, float(S.at[d, "vw"]), float(L.at[d, "vw"])) for d in days]
    return {**credit_trade(path, width, m * hs_pct, SPEC["costs"]["fees_per_share"]), "short": sc, "long": lc, "width": width}


def summarize(T: pd.DataFrame, col: str, days: pd.DatetimeIndex) -> dict:
    ok = T[T["status"] == "ok"] if "status" in T else T
    st = B208.stats(ok[col]) if len(ok) else {"trades": 0}
    if len(ok):
        b = B208.book(ok.assign(ret=ok[col], exit_on=ok["exit_on"]), days)
        mon = (1 + b).groupby(b.index.to_period("M")).prod()
        st.update({"book_sharpe": B208.sharpe(b), "max_dd_pct": B208.max_dd(b), "cagr_pct": round(float((1 + b).prod() ** (252 / len(b)) - 1) * 100, 1),
                   "monthly_multiple": round(float(mon.prod() ** (1 / len(mon))), 4), "exits": ok["exit_why"].value_counts().to_dict()})
    return st


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "preflight", "run", "selftest"):
        sys.exit("usage: python scripts/options_credit_batch248.py fingerprint | preflight | fetch | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 248 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    st = BarStore.from_settings(s)
    spy = st.frame("SPY", "2015-01-01")["close"]
    cols = {n: st.frame(n, "2015-01-01")["close"] for n in SPEC["names"]}
    closes = pd.DataFrame({k: v for k, v in cols.items() if len(v) >= 260}).reindex(spy.index)
    folder = data / "research" / "options_wide"
    folder.mkdir(parents=True, exist_ok=True)
    Er = rsi_events(closes, spy, SPEC["real_since"])
    want: dict = {}
    for _, e in Er.iterrows():
        a, b = codes(e)
        want.setdefault(e["entry_day"], set()).update(a + b)
    if argv[0] == "preflight":
        print(json.dumps({"calls": sum(math.ceil(len(v) / 100) for v in want.values()), "per_minute": 150}))
        return
    if argv[0] == "fetch":
        import httpx
        h = {"APCA-API-KEY-ID": s.alpaca_key_id, "APCA-API-SECRET-KEY": s.alpaca_secret_key}
        raw, errs = {}, {}
        with httpx.Client(timeout=30.0) as client:
            for d, cs in want.items():
                got, err = B208.fetch_daily(client, h, sorted(cs), d.date(), (d + timedelta(days=int(SPEC["hold"] * 1.6) + 5)).date())
                if err:
                    errs[err] = errs.get(err, 0) + 1
                for k, v in got.items():
                    raw.setdefault(k, []).extend(v)
        bars = B208.to_frames(raw)
        (folder / "bars_248.pkl").write_bytes(pickle.dumps(bars))
        print("FETCH " + json.dumps({"events_real": len(Er), "request_days": len(want), "contracts_with_bars": len(bars), "errors": errs or None,
                                     "names": int(closes.shape[1]), "first_close": str(closes.index[0].date()), "last_close": str(closes.index[-1].date())}))
        return
    RG.require_clean()
    RG.assert_not_run(name="batch248", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    res_file = data / "research" / "books" / "batch248.json"
    if res_file.exists():
        sys.exit("batch 248 already ran; a rerun would be a new trial")
    bars = pickle.loads((folder / "bars_248.pkl").read_bytes())
    prov = RG.provenance(Path(__file__), [folder / "bars_248.pkl"], base=data)
    stock = lambda E: E["side"] * (E["s_out"] / E["s_in"] - 1) - 2 * SPEC["costs"]["stock_bps_side"] / 1e4  # noqa: E731
    # part 1: model-price screen
    Es = rsi_events(closes, spy, SPEC["screen_since"])
    days_s = spy.index[spy.index >= pd.Timestamp(SPEC["screen_since"])]
    cp = SPEC["model"]["leg_cost_pct"]
    S0, S1, S2 = (screen(Es, closes, k * cp).assign(sig_day=Es["sig_day"].values) for k in (0, 1, 2))
    by_year = {str(y): B208.stats(g["ret"]) for y, g in S1[S1["status"] == "ok"].groupby(pd.to_datetime(S1.loc[S1["status"] == "ok", "sig_day"]).dt.year)}
    scr = {"label": "model prices, untested (Black-Scholes at 20-day realized vol; formulas as in Sriram's Eurodesk pricer)",
           "events": len(Es), "before_costs": summarize(S0, "ret", days_s), "cost_3pct_leg": summarize(S1, "ret", days_s),
           "cost_6pct_leg": summarize(S2, "ret", days_s), "stock_same_events": B208.stats(stock(Es)), "by_year_3pct": by_year,
           "bull": B208.stats(S1[(S1["status"] == "ok").values & (Es["side"] > 0).values]["ret"]),
           "bear": B208.stats(S1[(S1["status"] == "ok").values & (Es["side"] < 0).values]["ret"])}
    # part 2: real prices
    hs = B208.spreads_by_name(data / "stocks" / "options" / "history", session_only=True)
    med = float(np.median(list(hs.values()))) if hs else None
    if med is None:
        sys.exit("no in-session archive snapshot: real-price part cannot be costed")
    rows = []
    for _, e in Er.iterrows():
        h_ = hs.get(e["sym"], med)
        t1, t0, t2 = real_trade(e, bars, h_, 1), real_trade(e, bars, h_, 0), real_trade(e, bars, h_, 2)
        rows.append({**e.to_dict(), "half_spread_pct": h_, "spread_src": "archive" if e["sym"] in hs else "median (ASSUMED)",
                     "stock_ret": float(stock(pd.DataFrame([e])).iloc[0]), **t1, "ret_0x": t0.get("ret"), "ret_2x": t2.get("ret")})
    T = pd.DataFrame(rows)
    T.to_csv(folder / "trades_248.csv", index=False)
    days_r = spy.index[spy.index >= pd.Timestamp(SPEC["real_since"])]
    spy_r = spy.pct_change(fill_method=None).reindex(days_r).fillna(0.0)
    ok = T[T["status"] == "ok"]
    real = {"events": len(T), "priced_pct": round(float(len(ok) / max(len(T), 1) * 100), 1),
            "spread_1x": summarize(T, "ret", days_r), "spread_0x": summarize(T.assign(ret=T["ret_0x"]), "ret", days_r),
            "spread_2x": summarize(T.assign(ret=T["ret_2x"]), "ret", days_r), "stock_priced_events": B208.stats(ok["stock_ret"]),
            "half_spread_median_pct": round(med * 100, 2), "names_with_measured_spread": len(hs),
            "by_year_1x": {str(y): B208.stats(g["ret"]) for y, g in ok.groupby(pd.to_datetime(ok["entry_day"]).dt.year)},
            "bull": B208.stats(ok[ok["side"] > 0]["ret"]), "bear": B208.stats(ok[ok["side"] < 0]["ret"])}
    mk = SPEC["mark"]
    r1, r2 = real["spread_1x"], real["spread_2x"]
    spy_sh = B208.sharpe(spy_r)
    meets = bool((r1.get("pf") or 0) >= mk["pf_1x"] and (r2.get("pf") or 0) >= mk["pf_2x"] and (r1.get("t") or -9) >= mk["t"]
                 and (r1.get("book_sharpe") or -9) > (spy_sh or 9) and (r1.get("pf") or 0) > (real["stock_priced_events"].get("pf") or 9))
    keep = bool(not meets and (r1.get("pf") or 0) >= 1.10 and (r2.get("pf") or 0) >= 1.00 and (r1.get("t") or -9) >= 1.0 and r1.get("trades", 0) >= 100
                and (r1.get("pf") or 0) > (real["stock_priced_events"].get("pf") or 9) and (r1.get("book_sharpe") or -9) > 0 and (r1.get("max_dd_pct") or -100) >= -30)
    mm = r1.get("monthly_multiple") or 0
    res = {"batch": "batch248", "desk": "options", "fingerprint": fingerprint(), "screen": scr, "real": real, "spy_sharpe_same_days": spy_sh,
           "tier": "promising (options)" if meets else "kept below bar (his auto-keep rule)" if keep else "fails",
           "goals": {"monthly_multiple": mm, "main_1_5x": mm >= 1.5, "stretch_2x": mm >= 2.0},
           "credit": "Black-Scholes formulas as in Sriram's Eurodesk (eurodesk/pricing.py, written for the fund's quant team)"}
    res_file.parent.mkdir(parents=True, exist_ok=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch248", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 248: RSI(2) dip signal as credit spreads, model screen + real prices (asset options)")
    print("RESULT " + json.dumps(res, default=str))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    d = pd.bdate_range("2024-03-01", periods=6)
    # credit 1.0 - 0.4 = 0.6 at no cost; buy back 0.30 on day 2 -> target (<= 0.30)
    t = credit_trade([(d[0], 1.0, 0.4), (d[1], 0.6, 0.3), (d[2], 0.4, 0.15)], 5.0, 0.0, 0.0)
    assert t["exit_why"] == "target" and abs(t["pnl"] - 0.30) < 1e-9 and abs(t["ret"] - 0.30 / 4.4) < 1e-9, t
    t = credit_trade([(d[0], 1.0, 0.4), (d[1], 2.0, 0.6)], 5.0, 0.0, 0.0)
    assert t["exit_why"] == "stop" and abs(t["pnl"] + 0.8) < 1e-9
    t = credit_trade([(d[0], 1.0, 0.4), (d[1], 0.9, 0.35)], 5.0, 0.0, 0.0)
    assert t["exit_why"] == "time" and abs(t["pnl"] - 0.05) < 1e-9
    assert credit_trade([(d[0], 0.4, 0.5), (d[1], 0.4, 0.5)], 5.0, 0.0, 0.0)["status"] == "no credit"
    # model screen on a synthetic up-drifting stock: bull put spreads should earn before costs
    idx = pd.bdate_range("2015-01-02", periods=900)
    rng = np.random.default_rng(3)
    closes = pd.DataFrame({s: 100 * np.exp(np.cumsum(rng.normal(0.0008, 0.015, len(idx)))) for s in ("AAA", "BBB")}, index=idx)
    spy = pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, len(idx)))), index=idx)
    E = rsi_events(closes, spy, "2016-01-04")
    S0 = screen(E, closes, 0.0)
    assert len(E) and (S0["status"] == "ok").mean() > 0.9
    e = E.iloc[0]
    sh, lo = codes(e)
    assert all(("P" if e["side"] > 0 else "C") in c[-9] for c in sh + lo)
    print(json.dumps({"selftest": "ok", "events": len(E), "screen_before_costs": B208.stats(S0["ret"]), "fingerprint": fingerprint()}))


if __name__ == "__main__":
    main()
