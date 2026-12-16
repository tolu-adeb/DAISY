"""Batch 208 (docs/29, "Batch 208: three daily stock signals traded as option debit spreads across 57 names"), server
runner. Registered first.

Toluwani (Dec 15 2026): "could we also search and test with finding new signals across the market and a variety of
stocks, not just limited to 2-3 ... to give more diversity and action with spread risk", then "archive and test tonight
then continue running testing everyday". The day-signal check (scripts/options_feasibility.py) showed single options
lose to time value on intraday holds, so this batch holds for days and buys debit spreads (time value mostly offset by
the sold leg). Three signals, fixed before any return is read, on the 57 names archived nightly (options_chains.WIDE):

  opt_brk20_spread    close above the prior 20-day high and above the 50-day average -> bull call spread; close below
                      the prior 20-day low and below the 50-day average -> bear put spread. Hold 10 sessions.
  opt_rsi2_spread     RSI(2) < 5 and close above the 200-day average -> bull call spread; RSI(2) > 95 and below the
                      200-day average -> bear put spread (Connors). Hold 5 sessions.
  opt_xsmom_spread    every Friday: the 5 names with the best 20-day return relative to SPY -> bull call spreads, the 5
                      worst -> bear put spreads. Hold 5 sessions.

Expression (all three): enter at the next session's option VWAP (Alpaca daily option bars, free feed: trade prints, not
quotes), buy the at-the-money strike, sell the strike nearest 5% further out, monthly expiry (third Friday) at least 25
days away. Exit at the session VWAP when the spread is worth +50% or -50% of its cost on a session close, else at the
hold's end. Each leg pays half its name's measured bid-ask spread (nightly archive, 20-60 days, strikes within 3%;
names not measured pay the median, labelled) on entry and exit; 2x spread stress too. Book: each trade puts 1% of the
book into its spread's cost; P&L counted on the exit day. References (not trials): the same signals as stock trades
(close to close, 2 bps a side) and as single at-the-money options.

Written first, how it will be read: Alpaca option history starts Feb 2024, so about 2.8 years; nothing can clear the
evidence bar on that, so the best verdict is "promising (options)": per-trade PF >= 1.3 at 1x spread, still >= 1.0 at
2x, mean trade t >= 2.0, book Sharpe above SPY's on the same days, and above the same signal's stock-trade PF. Expect:
brk20 and xsmom near zero (momentum is weak in 2024-26 large caps), rsi2 bull side positive, bear sides negative.
Anything that meets the mark goes to the nightly forward options log, not to money. Trials 3.

  cd ~/abg-next && .venv/bin/python scripts/options_wide_batch208.py fingerprint | preflight | fetch | run
  python scripts/options_wide_batch208.py selftest
Writes research/books/batch208.json ("desk": "options"), research/options_wide/{bars.pkl,trades_208.csv}. Research, not advice.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import pickle
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import options_chains as OC  # noqa: E402
import options_feasibility as OF  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch208", "desk": "options", "names": list(OC.WIDE), "since": "2024-02-01",
    "signals": {"opt_brk20_spread": {"hold": 10}, "opt_rsi2_spread": {"hold": 5}, "opt_xsmom_spread": {"hold": 5, "top": 5}},
    "spread": {"otm": 0.05, "min_days": 25, "tp": 0.50, "sl": -0.50, "risk_per_trade": 0.01},
    "costs": {"archive_dte": [20, 60], "near_money": 0.03, "fees_per_share": 0.0003, "stock_bps_side": 2.0},
    "mark": {"pf_1x": 1.3, "pf_2x": 1.0, "t": 2.0, "beats_spy_sharpe": True, "beats_stock_pf": True},
    "ledger": {"before": 600, "this_batch": 3},
}
NAMES = list(SPEC["signals"])
URL = OF.URL


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 208 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


# ---------------------------------------------------------------- signals (daily closes; +1 bull, -1 bear)
def rsi2(c: pd.Series) -> pd.Series:
    d = c.diff()
    up, dn = d.clip(lower=0).ewm(alpha=0.5, adjust=False).mean(), (-d.clip(upper=0)).ewm(alpha=0.5, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def signals(closes: pd.DataFrame, spy: pd.Series) -> dict[str, pd.DataFrame]:
    """days x names, values +1 / -1 / 0 on the signal day (trade enters the next session)."""
    hi20, lo20 = closes.rolling(20).max().shift(1), closes.rolling(20).min().shift(1)
    m50, m200 = closes.rolling(50).mean(), closes.rolling(200).mean()
    brk = ((closes > hi20) & (closes > m50)).astype(int) - ((closes < lo20) & (closes < m50)).astype(int)
    r = closes.apply(rsi2)
    rsi = ((r < 5) & (closes > m200)).astype(int) - ((r > 95) & (closes < m200)).astype(int)
    rel = closes.pct_change(20, fill_method=None).sub(spy.reindex(closes.index).pct_change(20, fill_method=None), axis=0)
    xs = pd.DataFrame(0, index=closes.index, columns=closes.columns)
    k = SPEC["signals"]["opt_xsmom_spread"]["top"]
    for d in closes.index[closes.index.dayofweek == 4]:
        row = rel.loc[d].dropna()
        if len(row) >= 4 * k:
            xs.loc[d, row.nlargest(k).index] = 1
            xs.loc[d, row.nsmallest(k).index] = -1
    return {"opt_brk20_spread": brk, "opt_rsi2_spread": rsi, "opt_xsmom_spread": xs}


def events(sig: dict, closes: pd.DataFrame, since: str) -> pd.DataFrame:
    days = closes.index
    rows = []
    for name, m in sig.items():
        hold = SPEC["signals"][name]["hold"]
        for sym in m.columns:
            s = m[sym]
            busy_until = -1
            for i in np.flatnonzero(s.to_numpy() != 0):
                if days[i] < pd.Timestamp(since) or i + 1 + hold >= len(days) or i + 1 <= busy_until:
                    continue                                                   # one open trade per name and signal
                busy_until = i + 1 + hold
                rows.append({"signal": name, "sym": sym, "side": int(s.iloc[i]), "sig_day": days[i], "entry_day": days[i + 1],
                             "exit_day": days[i + 1 + hold], "s_in": float(closes[sym].iloc[i + 1]), "s_out": float(closes[sym].iloc[i + 1 + hold])})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- contracts
def monthly_expiry(day: date, min_days: int) -> date:
    y, m = day.year, day.month
    while True:
        d = date(y, m, 15)
        d += timedelta(days=(4 - d.weekday()) % 7)
        if (d - day).days >= min_days:
            return d
        m += 1
        if m > 12:
            y, m = y + 1, 1


def strike_candidates(x: float) -> list[float]:
    out = set()
    for st in (0.5, 1.0, 2.5, 5.0, 10.0):
        k = round(x / st) * st
        out.update({k - st, k, k + st})
    return sorted(k for k in out if k > 0 and abs(k / x - 1) <= 0.03 + 10 / max(x, 1))


def ev_codes(e) -> tuple[date, list[str], list[str]]:
    kind = "call" if e["side"] > 0 else "put"
    exp = monthly_expiry(e["entry_day"].date(), SPEC["spread"]["min_days"])
    longs = [OF.occ(e["sym"], exp, kind, k) for k in strike_candidates(e["s_in"])]
    shorts = [OF.occ(e["sym"], exp, kind, k) for k in strike_candidates(e["s_in"] * (1 + e["side"] * SPEC["spread"]["otm"]))]
    return exp, longs, shorts


def pick(cands: list[str], target: float, bars: dict, day: pd.Timestamp) -> str | None:
    have = [c for c in cands if c in bars and day in bars[c].index]
    return min(have, key=lambda c: abs(int(c[-8:]) / 1000 - target)) if have else None


# ---------------------------------------------------------------- scoring
def trade(e, bars: dict, hs_pct: float, m: int) -> dict:
    """One spread trade. Leg values = daily VWAP of trade prints; costs = m x half-spread (% of each leg's value)."""
    exp, longs, shorts = ev_codes(e)
    lc = pick(longs, e["s_in"], bars, e["entry_day"])
    sc = pick(shorts, e["s_in"] * (1 + e["side"] * SPEC["spread"]["otm"]), bars, e["entry_day"])
    if not lc or not sc or lc == sc:
        return {"status": "no print"}
    L, S = bars[lc], bars[sc]
    days = L.index.intersection(S.index)
    days = days[(days >= e["entry_day"]) & (days <= e["exit_day"])]
    if not len(days) or days[0] != e["entry_day"]:
        return {"status": "no print"}
    fee = SPEC["costs"]["fees_per_share"]
    lv, sv = float(L.at[days[0], "vw"]), float(S.at[days[0], "vw"])
    cost = lv * (1 + m * hs_pct) - sv * (1 - m * hs_pct) + 2 * fee
    if not (cost > 0):
        return {"status": "no print"}
    single_cost = lv * (1 + m * hs_pct) + fee
    why, ex_day = "time", days[-1]
    for d in days[1:]:
        val = float(L.at[d, "vw"]) - float(S.at[d, "vw"])
        if val >= cost * (1 + SPEC["spread"]["tp"]):
            why, ex_day = "target", d
            break
        if val <= cost * (1 + SPEC["spread"]["sl"]):
            why, ex_day = "stop", d
            break
    lx, sx = float(L.at[ex_day, "vw"]), float(S.at[ex_day, "vw"])
    got = max(lx * (1 - m * hs_pct) - sx * (1 + m * hs_pct) - 2 * fee, 0.0)
    ls = float(L.at[days[-1], "vw"])
    return {"status": "ok", "long": lc, "short": sc, "cost": cost, "value_out": got, "ret": got / cost - 1, "exit_why": why,
            "exit_on": ex_day.date(),
            "single_ret": max(ls * (1 - m * hs_pct) - fee, 0.0) / single_cost - 1}


def stats(r: pd.Series) -> dict:
    r = r.dropna()
    if len(r) < 2:
        return {"trades": int(len(r))}
    t = float(r.mean() / (r.std(ddof=1) / math.sqrt(len(r)))) if r.std(ddof=1) > 0 else None
    return {"trades": int(len(r)), "win_pct": round(float((r > 0).mean() * 100), 1), "avg_pct": round(float(r.mean() * 100), 2),
            "pf": OF.pf(r), "t": round(t, 2) if t is not None else None}


def book(T: pd.DataFrame, days: pd.DatetimeIndex) -> pd.Series:
    """Daily book return: each trade risks 1% of the book in spread cost, P&L on the exit day."""
    pnl = (T["ret"] * SPEC["spread"]["risk_per_trade"]).groupby(pd.to_datetime(T["exit_on"])).sum()
    return pnl.reindex(days).fillna(0.0)


def sharpe(x: pd.Series) -> float | None:
    return round(float(x.mean() / x.std() * math.sqrt(252)), 2) if x.std() > 0 else None


def max_dd(x: pd.Series) -> float:
    eq = (1 + x).cumprod()
    return round(float((eq / eq.cummax() - 1).min() * 100), 1)


def in_session(at: str | None) -> bool:
    """A snapshot taken 09:35-15:59 New York time (the 'at' field is NY local)."""
    hm = str(at or "")[11:16]
    return "09:35" <= hm <= "15:59"


def spreads_by_name(hist: Path, session_only: bool = False) -> dict:
    lo, hi = SPEC["costs"]["archive_dte"]
    rows = []
    for dd in sorted(p for p in hist.iterdir() if p.is_dir()) if hist.exists() else []:
        for f in dd.glob("*.json.gz"):
            j = json.loads(gzip.decompress(f.read_bytes()))
            if session_only and not in_session(j.get("at")):
                continue
            ref, day = j.get("price_ref"), date.fromisoformat(j["day"])
            for c in j.get("contracts") or []:
                b, a = c.get("bid"), c.get("ask")
                if ref and b and a and a > b > 0 and abs(c["strike"] / ref - 1) <= SPEC["costs"]["near_money"] \
                        and lo <= (date.fromisoformat(c["expiry"]) - day).days <= hi:
                    rows.append((j["symbol"], (a - b) / (a + b)))           # half-spread as a share of mid
    df = pd.DataFrame(rows, columns=["sym", "hs"])
    return {s: float(g.median()) for s, g in df.groupby("sym")["hs"]} if len(df) else {}


# ---------------------------------------------------------------- steps
def load_daily(s) -> tuple[pd.DataFrame, pd.Series, dict]:
    from abg.stocks.store import BarStore
    st = BarStore.from_settings(s)
    cols, miss = {}, []
    for sym in SPEC["names"]:
        df = st.frame(sym, "2023-01-01")
        if len(df) < 260:
            miss.append(sym)
            continue
        cols[sym] = df["close"]
    spy = st.frame("SPY", "2023-01-01")["close"]
    closes = pd.DataFrame(cols).reindex(spy.index)
    return closes, spy, {"names_used": len(cols), "not_in_data": miss, "last_day": str(spy.index[-1].date())}


def plan(E: pd.DataFrame) -> dict[pd.Timestamp, list[str]]:
    want: dict = {}
    for _, e in E.iterrows():
        _, longs, shorts = ev_codes(e)
        want.setdefault(e["entry_day"], set()).update(longs + shorts)
    return {d: sorted(v) for d, v in want.items()}


def fetch_daily(client, h: dict, codes: list[str], start: date, end: date) -> tuple[dict, str | None]:
    out: dict[str, list] = {}
    for i in range(0, len(codes), 100):
        params = {"symbols": ",".join(codes[i:i + 100]), "timeframe": "1Day", "limit": 10000, "start": str(start), "end": str(end)}
        for _ in range(50):
            time.sleep(0.35)
            try:
                r = client.get(URL, params=params, headers=h)
                if r.status_code == 429:
                    time.sleep(5)
                    r = client.get(URL, params=params, headers=h)
            except Exception as ex:
                return out, type(ex).__name__
            if r.status_code != 200:
                return out, f"http {r.status_code}"
            j = r.json()
            for k, v in (j.get("bars") or {}).items():
                out.setdefault(k, []).extend(v or [])
            if not j.get("next_page_token"):
                break
            params["page_token"] = j["next_page_token"]
    return out, None


def to_frames(raw: dict) -> dict[str, pd.DataFrame]:
    bars = {}
    for k, v in raw.items():
        df = pd.DataFrame(v)
        if df.empty:
            continue
        df.index = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None).dt.normalize()
        bars[k] = df.rename(columns={"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})[["open", "high", "low", "close", "volume", "vw"]]
        bars[k] = bars[k][~bars[k].index.duplicated(keep="last")]
    return bars


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "preflight", "run", "costs", "selftest"):
        sys.exit("usage: python scripts/options_wide_batch208.py fingerprint | preflight | fetch | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "costs":
        return costs_report()
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 208 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    closes, spy, cov = load_daily(s)
    E = events(signals(closes, spy), closes, SPEC["since"])
    folder = data / "research" / "options_wide"
    folder.mkdir(parents=True, exist_ok=True)
    P = plan(E)
    if argv[0] == "preflight":
        print(json.dumps({"calls": sum(math.ceil(len(v) / 100) for v in P.values()), "per_minute": 150}))
        return
    if argv[0] == "fetch":
        import httpx
        h = {"APCA-API-KEY-ID": s.alpaca_key_id, "APCA-API-SECRET-KEY": s.alpaca_secret_key}
        raw, errs = {}, {}
        hold_max = max(v["hold"] for v in SPEC["signals"].values())
        with httpx.Client(timeout=30.0) as client:
            for d, codes in P.items():
                got, err = fetch_daily(client, h, codes, d.date(), (d + pd.Timedelta(days=int(hold_max * 1.6) + 5)).date())
                if err:
                    errs[err] = errs.get(err, 0) + 1
                    if err in ("http 401", "http 403") and not raw:
                        sys.exit(f"Alpaca option bars refused ({err})")
                for k, v in got.items():
                    raw.setdefault(k, []).extend(v)
        bars = to_frames(raw)
        (folder / "bars.pkl").write_bytes(pickle.dumps(bars))
        print("FETCH " + json.dumps({"events": len(E), "request_days": len(P), "contracts_with_bars": len(bars), "errors": errs or None, **cov}))
        return
    RG.require_clean()
    RG.assert_not_run(name="batch208", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    res_file = data / "research" / "books" / "batch208.json"
    if res_file.exists():
        sys.exit("batch 208 already ran; a rerun would be a new trial")
    bars = pickle.loads((folder / "bars.pkl").read_bytes())
    hist = data / "stocks" / "options" / "history"
    hs = spreads_by_name(hist)
    hs_med = float(np.median(list(hs.values()))) if hs else 0.02
    prov = RG.provenance(Path(__file__), [folder / "bars.pkl"], base=data)
    rows = []
    for _, e in E.iterrows():
        h_ = hs.get(e["sym"], hs_med)
        t1, t2 = trade(e, bars, h_, 1), trade(e, bars, h_, 2)
        stock = e["side"] * (e["s_out"] / e["s_in"] - 1) - 2 * SPEC["costs"]["stock_bps_side"] / 1e4
        rows.append({**e.to_dict(), "spread_src": "archive" if e["sym"] in hs else "median (ASSUMED)", "half_spread_pct": h_,
                     "stock_ret": stock, **{k: v for k, v in t1.items()}, "ret_2x": t2.get("ret"), "single_ret_2x": t2.get("single_ret")})
    T = pd.DataFrame(rows)
    T.to_csv(folder / "trades_208.csv", index=False)
    ok = T[T["status"] == "ok"]
    days = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_r = spy.pct_change(fill_method=None).reindex(days).fillna(0.0)
    res = {"batch": "batch208", "desk": "options", "fingerprint": fingerprint(), "coverage": cov,
           "label": "promising at most (2.8 years of option history); per-trade, option prints not quotes; untested live",
           "spreads_measured_names": len(hs), "half_spread_median_pct": round(hs_med * 100, 2), "spy_sharpe_same_days": sharpe(spy_r),
           "results": {}}
    mk = SPEC["mark"]
    for name in NAMES:
        a, all_ = ok[ok["signal"] == name], T[T["signal"] == name]
        b1, b2 = book(a.assign(ret=a["ret"]), days), book(a.assign(ret=a["ret_2x"]), days)
        st1, st2, sto = stats(a["ret"]), stats(a["ret_2x"]), stats(all_["stock_ret"])
        r = {"events": int(len(all_)), "priced_pct": round(float(len(a) / max(len(all_), 1) * 100), 1),
             "spread_1x": st1, "spread_2x": st2, "stock_same_events": sto, "stock_priced_events": stats(a["stock_ret"]),
             "single_option_1x": stats(a["single_ret"]), "bull": stats(a[a["side"] > 0]["ret"]), "bear": stats(a[a["side"] < 0]["ret"]),
             "exits": a["exit_why"].value_counts().to_dict() if len(a) else {},
             "book_1pct_risk": {"sharpe": sharpe(b1), "sharpe_2x": sharpe(b2), "cagr_pct": round(float((1 + b1).prod() ** (252 / len(b1)) - 1) * 100, 1),
                                "max_dd_pct": max_dd(b1)},
             "by_year": {str(y): stats(g["ret"]) for y, g in a.groupby(pd.to_datetime(a["entry_day"]).dt.year)},
             "names_traded": int(a["sym"].nunique()) if len(a) else 0}
        pf1, pf2, t = st1.get("pf") or 0, st2.get("pf") or 0, st1.get("t") or -9
        r["meets_mark"] = bool(pf1 >= mk["pf_1x"] and pf2 >= mk["pf_2x"] and t >= mk["t"] and (r["book_1pct_risk"]["sharpe"] or -9) > (res["spy_sharpe_same_days"] or 9)
                               and pf1 > (r["stock_priced_events"].get("pf") or 9))
        r["tier"] = "promising (options)" if r["meets_mark"] else "fails"
        res["results"][name] = r
    res_file.parent.mkdir(parents=True, exist_ok=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch208", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 208: three daily stock signals as option debit spreads across 57 names (asset options)")
    print("RESULT " + json.dumps(res, default=str))
    print(json.dumps({"ledger_row": row}))


def costs_report() -> None:
    """Report only, after the run (no trial, verdict unchanged): the same trades re-priced at 0x, 0.25x, 0.5x and 1x of
    the archive spreads measured NOW, to show how much of the loss is the spread assumption. Dec 15 2026: the run's only
    spread snapshot was taken after hours on the free indicative feed (median half-spread 7.2% of mid)."""
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit("refusing to run against the live data directory")
    closes, spy, _ = load_daily(s)
    E = events(signals(closes, spy), closes, SPEC["since"])
    E = E[E["entry_day"] <= pd.Timestamp("2026-12-15")]                # the run's events only
    bars = pickle.loads((data / "research" / "options_wide" / "bars.pkl").read_bytes())
    hist = data / "stocks" / "options" / "history"
    hs = spreads_by_name(hist, session_only=True)                          # in-session snapshots only (Dec 15's was after hours)
    if not hs:
        sys.exit("no in-session archive snapshot yet (the timer runs 3:50 PM ET weekdays)")
    med = float(np.median(list(hs.values())))
    out = {"archive_days": len([p for p in hist.iterdir() if p.is_dir()]), "half_spread_median_pct": round(med * 100, 2),
           "half_spread_by_name_pct": {k: round(v * 100, 1) for k, v in sorted(hs.items())}, "signals": {}}
    for name in NAMES:
        e_ = E[E["signal"] == name]
        row = {}
        for k in (0.0, 0.25, 0.5, 1.0):
            r = pd.Series([trade(e, bars, hs.get(e["sym"], med) * k, 1).get("ret") for _, e in e_.iterrows()], dtype=float)
            row[f"x{k}"] = stats(r)
        out["signals"][name] = row
    print("COSTS " + json.dumps(out, default=str))


# ---------------------------------------------------------------- self-check
def selftest() -> None:
    assert monthly_expiry(date(2024, 2, 1), 25) == date(2024, 3, 15)
    assert monthly_expiry(date(2024, 2, 19), 25) == date(2024, 3, 15) and monthly_expiry(date(2024, 2, 20), 25) == date(2024, 4, 19)
    assert 185.0 in strike_candidates(184.7) and 182.5 in strike_candidates(184.7)
    idx = pd.bdate_range("2023-01-02", periods=400)
    rng = np.random.default_rng(1)
    closes = pd.DataFrame({s: 100 * np.exp(np.cumsum(rng.normal(0, 0.015, len(idx)))) for s in ("AAA", "BBB", "CCC")}, index=idx)
    spy = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(idx)))), index=idx)
    sig = signals(closes, spy)
    E = events(sig, closes, "2023-12-01")
    assert len(E) and set(E["side"]) <= {1, -1}
    assert (E["entry_day"] > E["sig_day"]).all()
    for (n, s), g in E.groupby(["signal", "sym"]):                       # no overlapping trades per name and signal
        assert (g["entry_day"].iloc[1:].to_numpy() > g["exit_day"].iloc[:-1].to_numpy()).all() or len(g) == 1
    # one synthetic spread trade: long value 2.0 -> 3.2, short 1.0 -> 1.4; cost 1.0 +fees; target at +50%
    e = {"sym": "AAA", "side": 1, "entry_day": pd.Timestamp("2024-03-01"), "exit_day": pd.Timestamp("2024-03-15"), "s_in": 100.0}
    exp, longs, shorts = ev_codes(e)
    d = pd.bdate_range("2024-03-01", "2024-03-15")
    lc, sc = OF.occ("AAA", exp, "call", 100.0), OF.occ("AAA", exp, "call", 105.0)
    assert lc in longs and sc in shorts
    bars = {lc: pd.DataFrame({"vw": np.linspace(2.0, 3.2, len(d))}, index=d), sc: pd.DataFrame({"vw": np.linspace(1.0, 1.4, len(d))}, index=d)}
    t = trade(e, bars, 0.0, 1)
    assert t["status"] == "ok" and t["exit_why"] == "target" and 0.5 <= t["ret"] < 0.6, t
    assert in_session("2026-12-16T15:50:12-05:00") and not in_session("2026-12-15T17:44:03-05:00")
    print(json.dumps({"selftest": "ok", "events": len(E), "by_signal": E["signal"].value_counts().to_dict(), "fingerprint": fingerprint()}))


if __name__ == "__main__":
    main()
