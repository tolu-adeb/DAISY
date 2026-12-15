"""Options feasibility check (Dec 15 2026): is free Alpaca option data usable, and roughly what does the day rule's
signal earn when traded with SPY/QQQ options instead of UPRO/TQQQ? NOT a trial: no registration, no ledger credit,
no rule change, decides nothing about any book. Untested numbers stay labelled untested.

Toluwani (Dec 15): "could we run a mini backtest in the meantime to see that it's even possibly useful data".

  archive   counts the nightly chain archive (<data>/stocks/options/history/DAY/SYM.json.gz) and measures near-the-money
            bid-ask spreads by days-to-expiry (Alpaca indicative feed, 3:50 PM ET snapshots).
  legs      the live day rule's long and short legs on SPY / QQQ (noise_lev_both_short3x logic, batch 180: 14-day band,
            30-minute checks, fill at the next 5-minute bar's open, flat at the close), from 2024-02-01 (Alpaca option
            history starts Feb 2024). Note: Jul 2025 on is the day family's spent sealed window; reading it here selects
            nothing.
  options   each leg traded instead with the at-the-money call (long) or put (short), 0 days to expiry or ~7 days,
            priced from Alpaca 1-minute option bars (trade prints, free feed), paying half the measured archive spread
            on each side (2x spread stress too). Exits: the rule's own exit; +50% / -40% on premium or the rule's exit;
            60 minutes or the rule's exit.
  debit     (Dec 15, his "start the debit spread test") the same legs as debit vertical spreads, rule exit: buy the ATM
            option, sell the one $2 or $5 further out (0 days), $5 out (~7 days); both legs pay half the measured
            spread. Expectation written before the run: spreads lose less than single options (less time value paid)
            but stay below the UPRO/TQQQ trade's profit factor 1.16.

  cd ~/abg-next && .venv/bin/python scripts/options_feasibility.py run
  python scripts/options_feasibility.py selftest
Writes <data>/research/options_feas/{trades.csv,summary.json}. Research, not advice.
"""
from __future__ import annotations

import gzip
import json
import math
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import intraday_batch27 as B27  # noqa: E402
import noise_short_batch180 as B180  # noqa: E402

NB, CHECKS = B27.NBARS, B27.CHECKS
SIGNALS = ("SPY", "QQQ")
START = "2024-02-01"
URL = "https://data.alpaca.markets/v1beta1/options/bars"
TP, SL, TIME_MIN = 0.50, -0.40, 60
FEES_PER_SHARE = 0.0003                                  # ~$0.03 a contract regulatory fees (assumed; Alpaca charges no commission)
ASSUMED_HS = {0: 0.01, 7: 0.02}                          # used only when the archive has no spread for a bucket (labelled)
ETF_COST = 2 * 1.0 / 1e4                                 # UPRO/TQQQ round trip ~1 bp a side (batch 188/180 measured 0.83-1.06)


# ---------------------------------------------------------------- the day rule's legs (same logic as B180.noise_both)
def legs(sig: dict) -> list[dict]:
    """Each round trip of the long+short day rule on one signal ETF: day, side, entry/exit slot (exit slot NB = close)
    and the ETF's own entry/exit price. Unit weight (option sizing is per trade)."""
    n = B180.SPEC["noise"]
    O, C, H, L, V, pc = sig["open"], sig["close"], sig["high"], sig["low"], sig["volume"], sig["prev_close"]
    o0 = O[0]
    sigma = C.div(o0, axis=0).sub(1).abs().rolling(n["lookback"], min_periods=n["lookback"]).mean().shift(1)
    vol = (C[NB - 1] / pc - 1).rolling(n["lookback"], min_periods=n["lookback"]).std().shift(1)
    vwap = (((H + L + C) / 3) * V).cumsum(axis=1) / V.cumsum(axis=1).replace(0, np.nan)
    hi_ref, lo_ref = pd.concat([o0, pc], axis=1).max(axis=1), pd.concat([o0, pc], axis=1).min(axis=1)
    out = []
    for d in sig["days"]:
        v = vol.get(d)
        if not (v and np.isfinite(v)) or not np.isfinite(pc.get(d, np.nan)) or sigma.loc[d, CHECKS].isna().any():
            continue
        pos, k_in = 0, None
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
            if want != pos:
                if pos:
                    out.append({"day": d, "side": pos, "in_slot": k_in + 1, "out_slot": k + 1,
                                "s_in": O.at[d, k_in + 1], "s_out": O.at[d, k + 1]})
                k_in = k if want else None
                pos = want
        if pos:
            out.append({"day": d, "side": pos, "in_slot": k_in + 1, "out_slot": NB, "s_in": O.at[d, k_in + 1], "s_out": C.at[d, NB - 1]})
    return out


def slot_time(day: pd.Timestamp, slot: int) -> pd.Timestamp:
    return day + pd.Timedelta(minutes=570 + 5 * slot)    # slot NB = 16:00


# ---------------------------------------------------------------- contracts and fills
def occ(sym: str, expiry: date, kind: str, strike: float) -> str:
    return f"{sym}{expiry:%y%m%d}{'C' if kind == 'call' else 'P'}{int(round(strike * 1000)):08d}"


def expiry_for(day: date, dte: int) -> date:
    e = day + timedelta(days=dte)
    while e.weekday() >= 5:
        e += timedelta(days=1)
    return e


def fill_at(bars: pd.DataFrame, t: pd.Timestamp, close_exit: bool = False) -> tuple[float | None, float]:
    """Price at time t from 1-minute bars (index = bar start, NY): open of the first bar in [t, t+5m); for the close
    exit, the close of the last bar before 16:00. Falls back to the last close in the 10 minutes before t (stale,
    minutes reported). None = no print."""
    if bars is None or bars.empty:
        return None, math.nan
    if close_exit:
        b = bars[(bars.index < t) & (bars.index >= t - pd.Timedelta(minutes=10))]
        return (float(b["close"].iloc[-1]), float((t - b.index[-1]).total_seconds() / 60)) if len(b) else (None, math.nan)
    a = bars[(bars.index >= t) & (bars.index < t + pd.Timedelta(minutes=5))]
    if len(a):
        return float(a["open"].iloc[0]), float((a.index[0] - t).total_seconds() / 60)
    b = bars[(bars.index < t) & (bars.index >= t - pd.Timedelta(minutes=10))]
    return (float(b["close"].iloc[-1]), float((t - b.index[-1]).total_seconds() / 60)) if len(b) else (None, math.nan)


def path_exit(bars: pd.DataFrame, t_in: pd.Timestamp, t_out: pd.Timestamp, entry: float, tp: float | None, sl: float | None,
              close_exit: bool) -> tuple[float | None, str]:
    """Walk 1-minute bars after entry; stop checked before target in the same bar (conservative). Else the rule's exit."""
    if bars is not None and (tp is not None or sl is not None):
        for ts, b in bars[(bars.index > t_in) & (bars.index < t_out)].iterrows():
            if sl is not None and b["low"] <= entry * (1 + sl):
                return min(float(b["open"]), entry * (1 + sl)), "stop"
            if tp is not None and b["high"] >= entry * (1 + tp):
                return max(float(b["open"]), entry * (1 + tp)), "target"
    px, _ = fill_at(bars, t_out, close_exit)
    return px, "rule"


# ---------------------------------------------------------------- scoring
def pf(x) -> float | None:
    x = pd.Series(x, dtype=float).dropna()
    loss = -x[x < 0].sum()
    return round(float(x[x > 0].sum() / loss), 2) if loss > 0 else None


def summarize(r: pd.Series) -> dict:
    r = r.dropna()
    if r.empty:
        return {"trades": 0}
    return {"trades": int(len(r)), "win_pct": round(float((r > 0).mean() * 100), 1), "avg_pct": round(float(r.mean() * 100), 2),
            "median_pct": round(float(r.median() * 100), 2), "pf": pf(r)}


def archive_spreads(hist: Path) -> dict:
    """Near-the-money (strike within 1% of the reference price) half-spreads in $ and spread as % of mid, by symbol and
    days-to-expiry bucket (0, 5-9 ~ one week)."""
    days = sorted(p.name for p in hist.iterdir() if p.is_dir()) if hist.exists() else []
    rows, per_day = [], {}
    for dname in days:
        per_day[dname] = {}
        for sym in SIGNALS + ("IWM",):
            f = hist / dname / f"{sym}.json.gz"
            if not f.exists():
                continue
            j = json.loads(gzip.decompress(f.read_bytes()))
            per_day[dname][sym] = len(j.get("contracts") or [])
            ref, day = j.get("price_ref"), date.fromisoformat(j["day"])
            for c in j.get("contracts") or []:
                b, a = c.get("bid"), c.get("ask")
                if not (ref and b and a and a > b > 0) or abs(c["strike"] / ref - 1) > 0.01:
                    continue
                dte = (date.fromisoformat(c["expiry"]) - day).days
                bucket = 0 if dte == 0 else 7 if 5 <= dte <= 9 else None
                if bucket is not None:
                    rows.append({"sym": sym, "bucket": bucket, "hs": (a - b) / 2, "pct": (a - b) / ((a + b) / 2) * 100})
    df = pd.DataFrame(rows)
    sp = {}
    if len(df):
        for (s, bk), g in df.groupby(["sym", "bucket"]):
            sp[f"{s}_{bk}dte"] = {"n": int(len(g)), "half_spread_usd": round(float(g["hs"].median()), 3),
                                  "spread_pct_mid": round(float(g["pct"].median()), 2)}
    return {"days": len(days), "first": days[0] if days else None, "last": days[-1] if days else None,
            "contracts_last_day": per_day.get(days[-1]) if days else None, "near_money_spreads": sp or "not in data"}


def half_spread(spreads: dict, sym: str, bucket: int) -> tuple[float, str]:
    v = spreads.get(f"{sym}_{bucket}dte") if isinstance(spreads, dict) else None
    return (v["half_spread_usd"], "archive") if v else (ASSUMED_HS[bucket], "ASSUMED")


VARIANTS = {"0dte_rule_exit": (0, None, None, None, None), "0dte_target_stop": (0, TP, SL, None, None),
            "0dte_60min": (0, None, None, TIME_MIN, None), "7dte_rule_exit": (7, None, None, None, None),
            "0dte_debit2": (0, None, None, None, 2), "0dte_debit5": (0, None, None, None, 5), "7dte_debit5": (7, None, None, None, 5)}


def leg_codes(sym: str, day: date, side: int, s_in: float) -> set[str]:
    kind, K = ("call" if side > 0 else "put"), float(round(s_in))
    out = set()
    for dte, *_, width in VARIANTS.values():
        exp = expiry_for(day, dte)
        out.add(occ(sym, exp, kind, K))
        if width:
            out.add(occ(sym, exp, kind, K + side * width))
    return out


def score_legs(L: pd.DataFrame, bars: dict, spreads: dict) -> tuple[pd.DataFrame, dict]:
    """Per leg and variant: option return on premium after half-spreads (1x and 2x), delta-equivalent stock $ and the
    3x ETF leg return (approx = 3 x the signal ETF's move, minus ~1 bp a side)."""
    from abg.analysis.options import greeks, implied_vol
    rows = []
    for _, lg in L.iterrows():
        day = lg["day"]
        t_in, t_out = slot_time(day, lg["in_slot"]), slot_time(day, lg["out_slot"])
        close_exit = lg["out_slot"] == NB
        kind = "call" if lg["side"] > 0 else "put"
        u = lg["side"] * (lg["s_out"] / lg["s_in"] - 1)
        base = {"day": day.date(), "sym": lg["sym"], "side": int(lg["side"]), "t_in": t_in.strftime("%H:%M"), "t_out": t_out.strftime("%H:%M"),
                "under_ret": u, "etf3x_ret": 3 * u - ETF_COST}
        for vname, (dte, tp, sl, tmin, width) in VARIANTS.items():
            exp = expiry_for(day.date(), dte)
            K = float(round(lg["s_in"]))
            code = occ(lg["sym"], exp, kind, K)
            b = bars.get(code)
            ein, stale = fill_at(b, t_in)
            row = {**base, "variant": vname, "occ": code}
            if width:                                                         # debit vertical, rule exit only
                b2 = bars.get(occ(lg["sym"], exp, kind, K + lg["side"] * width))
                s_in2, _ = fill_at(b2, t_in)
                lo_out, _ = fill_at(b, t_out, close_exit)
                sh_out, _ = fill_at(b2, t_out, close_exit)
                if None in (ein, s_in2, lo_out, sh_out):
                    rows.append({**row, "status": "no print"})
                    continue
                hs, src = half_spread(spreads, lg["sym"], dte)
                net_in = min(max(ein - s_in2, 0.0), width)
                net_out = min(max(lo_out - sh_out, 0.0), width)
                if net_in <= 0:
                    rows.append({**row, "status": "no print"})
                    continue
                for m in (1, 2):
                    paid, got = net_in + 2 * m * hs + 2 * FEES_PER_SHARE, max(net_out - 2 * m * hs - 2 * FEES_PER_SHARE, 0.0)
                    row[f"opt_ret_{m}x"], row[f"opt_usd_{m}x"] = got / paid - 1, got - paid
                rows.append({**row, "status": "ok", "exit_why": "rule", "entry_px": net_in, "exit_px": net_out, "entry_stale_min": stale,
                             "half_spread": 2 * hs, "spread_src": src, "delta0": math.nan, "delta_usd": math.nan})
                continue
            if ein is None or ein <= 0:
                rows.append({**row, "status": "no print"})
                continue
            t_end, cx = t_out, close_exit
            if tmin is not None and t_in + pd.Timedelta(minutes=tmin) < t_out:
                t_end, cx = t_in + pd.Timedelta(minutes=tmin), False
            eout, why = path_exit(b, t_in, t_end, ein, tp, sl, cx)
            if eout is None:
                rows.append({**row, "status": "no exit print"})
                continue
            hs, src = half_spread(spreads, lg["sym"], dte)
            T = max((datetime.combine(exp, datetime.min.time()) + timedelta(hours=16) - t_in.to_pydatetime().replace(tzinfo=None)).total_seconds(), 60) / (365 * 86400)
            iv = implied_vol(ein, lg["s_in"], K, T, 0.04, kind=kind)
            dl = float(greeks(lg["s_in"], K, T, 0.04, float(iv), kind=kind)["delta"]) if np.isfinite(iv) else math.nan
            for m in (1, 2):
                paid, got = ein + m * hs + FEES_PER_SHARE, max(eout - m * hs - FEES_PER_SHARE, 0.0)
                row[f"opt_ret_{m}x"] = got / paid - 1
                row[f"opt_usd_{m}x"] = got - paid
            rows.append({**row, "status": "ok", "exit_why": why, "entry_px": ein, "exit_px": eout, "entry_stale_min": stale,
                         "half_spread": hs, "spread_src": src, "delta0": dl, "delta_usd": dl * (lg["s_out"] - lg["s_in"])})
    T_ = pd.DataFrame(rows)
    out = {}
    for vname in VARIANTS:
        v = T_[T_["variant"] == vname]
        ok = v[v["status"] == "ok"]
        rec = {"legs": int(len(v)), "priced_pct": round(float(len(ok) / max(len(v), 1) * 100), 1),
               "spread_src": sorted(ok["spread_src"].unique().tolist()) if len(ok) else None,
               "options_1x_spread": summarize(ok.get("opt_ret_1x", pd.Series(dtype=float))),
               "options_2x_spread": summarize(ok.get("opt_ret_2x", pd.Series(dtype=float)))}
        if len(ok):
            rec["exits"] = ok["exit_why"].value_counts().to_dict()
            rec["median_entry_px"] = round(float(ok["entry_px"].median()), 2)
            rec["median_spread_pct_of_entry"] = round(float((2 * ok["half_spread"] / ok["entry_px"]).median() * 100), 1)
            dsum = float(ok["delta_usd"].sum(min_count=1)) if ok["delta_usd"].notna().any() else math.nan
            rec["edge_kept_vs_delta_stock"] = round(float(ok["opt_usd_1x"].sum()) / dsum, 2) if dsum > 0 else "n/a"
            rec["by_year_1x"] = {str(y): summarize(g["opt_ret_1x"]) for y, g in ok.groupby(pd.to_datetime(ok["day"]).dt.year)}
            rec["calls_vs_puts_1x"] = {("calls" if s > 0 else "puts"): summarize(g["opt_ret_1x"]) for s, g in ok.groupby("side")}
        out[vname] = rec
    same = T_[(T_["variant"] == "0dte_rule_exit") & (T_["status"] == "ok")]
    out["same_legs_etf3x"] = summarize(same["etf3x_ret"]) if len(same) else {"trades": 0}
    out["same_legs_underlying"] = summarize(same["under_ret"]) if len(same) else {"trades": 0}
    return T_, out


# ---------------------------------------------------------------- data
def fetch_bars(client, h: dict, day: date, codes: list[str]) -> tuple[dict, str | None]:
    params = {"symbols": ",".join(codes), "timeframe": "1Min", "limit": 10000,
              "start": f"{day}T13:00:00Z", "end": f"{day}T21:30:00Z"}
    got: dict[str, list] = {}
    for _ in range(50):
        time.sleep(0.35)
        try:
            r = client.get(URL, params=params, headers=h)
            if r.status_code == 429:
                time.sleep(5)
                r = client.get(URL, params=params, headers=h)
        except Exception as e:
            return {}, type(e).__name__
        if r.status_code != 200:
            return {}, f"http {r.status_code}"
        j = r.json()
        for k, v in (j.get("bars") or {}).items():
            got.setdefault(k, []).extend(v or [])
        if not j.get("next_page_token"):
            break
        params["page_token"] = j["next_page_token"]
    out = {}
    for k, v in got.items():
        df = pd.DataFrame(v)
        if df.empty:
            continue
        df.index = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
        out[k] = df.rename(columns={"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})[["open", "high", "low", "close", "volume"]]
    return out, None


def run() -> None:
    import httpx
    from abg.config import Settings
    from abg.research_bot.intraday import MinuteStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if not (s.alpaca_key_id and s.alpaca_secret_key):
        sys.exit("Alpaca keys missing in .env")
    arch = archive_spreads(data / "stocks" / "options" / "history")
    print("ARCHIVE " + json.dumps(arch, default=str))
    st = MinuteStore(data / "research_bot" / "minute.sqlite3")
    rows = []
    for sym in SIGNALS:
        df = st.frame(sym, "2023-12-01")                     # 14-day warm-up before START
        if df.empty:
            sys.exit(f"{sym}: not in data (minute store)")
        for lg in legs(B27.day_matrices(df)):
            if lg["day"] >= pd.Timestamp(START):
                rows.append({**lg, "sym": sym})
    st.close()
    L = pd.DataFrame(rows)
    print("LEGS " + json.dumps({"n": len(L), "first": str(L["day"].min().date()), "last": str(L["day"].max().date())}))
    h = {"APCA-API-KEY-ID": s.alpaca_key_id, "APCA-API-SECRET-KEY": s.alpaca_secret_key}
    bars, errs = {}, {}
    with httpx.Client(timeout=30.0) as client:
        for day, g in L.groupby("day"):
            codes = sorted(set().union(*(leg_codes(r["sym"], day.date(), r["side"], r["s_in"]) for _, r in g.iterrows())))
            got, err = fetch_bars(client, h, day.date(), codes)
            if err:
                errs[err] = errs.get(err, 0) + 1
                if err in ("http 401", "http 403") and not bars:
                    sys.exit(f"Alpaca option bars refused ({err}): free plan may not include option history")
            bars.update(got)
    T_, summ = score_legs(L, bars, arch["near_money_spreads"])
    summ = {"label": "feasibility check, not a trial; untested; decides nothing", "window": [str(L["day"].min().date()), str(L["day"].max().date())],
            "fetch_errors": errs or None, "archive": arch, **summ}
    folder = data / "research" / "options_feas"
    folder.mkdir(parents=True, exist_ok=True)
    T_.to_csv(folder / "trades.csv", index=False)
    (folder / "summary.json").write_text(json.dumps(summ, indent=1, default=str))
    print("SUMMARY " + json.dumps(summ, default=str))


# ---------------------------------------------------------------- self-check
def selftest() -> None:
    # 1) legs() matches B180.noise_both's gross (unit weight, no costs, signal ETF as its own vehicle)
    m = B27.day_matrices(B27._fake_bars(3, 300, 0.0006))
    lg = pd.DataFrame(legs(m))
    mine = (lg["side"] * (lg["s_out"] / lg["s_in"] - 1)).groupby(lg["day"]).sum()
    g, _, tl, ts = B180.noise_both(m, m, None, 0.0, 0.0, "short3x")
    vol = (m["close"][NB - 1] / m["prev_close"] - 1).rolling(14, min_periods=14).std().shift(1)
    w = (0.02 / vol / 3).clip(upper=1.0)
    ref = (g / w).replace([np.inf, -np.inf], np.nan).dropna()
    ref = ref[ref != 0]
    gap = float((mine.reindex(ref.index).fillna(0) - ref).abs().max())
    assert len(lg) == int(tl.sum() + ts.sum()), (len(lg), tl.sum() + ts.sum())
    assert gap < 1e-9, gap
    # 2) path exits: stop before target in the same bar; target; rule exit
    idx = pd.date_range("2024-03-01 10:00", periods=5, freq="1min")
    b = pd.DataFrame({"open": [1.0, 1.0, 1.0, 1.2, 1.6], "high": [1.0, 1.1, 1.6, 1.3, 1.7], "low": [1.0, 0.9, 0.5, 1.1, 1.5],
                      "close": [1.0, 1.0, 1.2, 1.2, 1.6], "volume": 1}, index=idx)
    assert path_exit(b, idx[0], idx[-1] + pd.Timedelta(minutes=1), 1.0, 0.5, -0.4, False) == (0.6, "stop")
    assert path_exit(b, idx[0], idx[-1] + pd.Timedelta(minutes=1), 1.0, 0.5, None, False) == (1.5, "target")
    assert path_exit(b, idx[0], idx[3], 1.0, None, None, False)[1] == "rule"
    assert occ("SPY", date(2024, 3, 1), "put", 512.0) == "SPY240301P00512000"
    assert expiry_for(date(2024, 3, 1), 7) == date(2024, 3, 8) and expiry_for(date(2024, 3, 2), 0) == date(2024, 3, 4)
    assert leg_codes("SPY", date(2024, 3, 1), -1, 512.2) >= {"SPY240301P00512000", "SPY240301P00510000", "SPY240301P00507000", "SPY240308P00507000"}
    print(json.dumps({"selftest": "ok", "legs": len(lg), "max_gap_vs_batch180": gap}))


if __name__ == "__main__":
    {"run": run, "selftest": selftest}.get((sys.argv[1:] or ["?"])[0], lambda: sys.exit("usage: options_feasibility.py run | selftest"))()
