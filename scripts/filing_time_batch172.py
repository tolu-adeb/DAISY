"""Batch 172 (docs/29, "Batch 172: acting on the filing time"), server runner. Registered first. 2 trials.

Asked by Toluwani (Dec 11 2026): let the paper books act during the day, like noise_lev_long, instead of only at
the close. The daily short books enter on the close of the first session AFTER the filing date. This batch tests
entering minutes after the filing becomes public, as an EARLY LEG added to the unchanged daily book:

  filing time   EDGAR's acceptance time (data.sec.gov submissions), earliest Form D / NT 10-K / NT 10-Q of the
                issuer on the event's filing date. The time zone of that field is settled from the data by EDGAR's own
                cut-off (a filing accepted after 17:30 ET gets the next business day's filing date); ambiguous = stop.
                Up to 1% of issuers or price requests may fail; more stops the run (the fetch resumes from its cache).
  entry         5 minutes after acceptance when that lands 09:35-15:55 ET of a session; otherwise 09:35 ET of the
                next session. Price = the open of the first 1-minute SIP bar at or after that instant (10-minute
                window; no bar = no early leg). Skipped when the entry session is after the daily book's entry close.
  filter        the daily book's price and dollar-volume filter, read on the close BEFORE the entry session.
  size          2% an event like the daily book, cut to the room left under the 50% cap after the daily book's
                gross that session and the early legs already open (taken in time order; no look-ahead).
  held          short the stock, long SPY the same weight, from entry to the daily book's entry close (session k);
                from there the daily book carries the position as it always has.
  costs         one extra estimated half-spread at entry (Abdi-Ranaldo, as the Dec 8 protocol grades short books),
                a second one at session k's close when the daily book does not take the event, SPY 0.75 bps each way,
                borrow 5% a year and the 1.5% a year short-spread charge on the days held.
Books (each = its daily book graded with estimated spreads + its early legs; events exactly as batch 136 builds them,
borrow_cost_report.events): hungry_union20_short_live, formd20_short_live.
Verdict fixed now: "acting at the filing time adds value" for a book only if its early-leg daily returns have
t >= 2.0 over the scored sample AND the live book's since-2020 Sharpe is above its daily book's. The live book also
gets the usual tier. Sample to SAMPLE_END (v3.4), scored from 2016-07-01. Untested until run.

  cd ~/abg-next && .venv/bin/python scripts/filing_time_batch172.py fetch | fingerprint | run | selftest
Writes <data>/research/filing_time/{accept,prices}.csv, research/books/batch172.json and batch172_<book>.csv.
Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
import sys
import time
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import borrow_cost_report as BCR  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import auditor_batch136 as B136  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch172", "protocol": "v3.3 rules, v3.4 sample, Dec 8 spread grading", "sample_end": S26.SAMPLE_END,
    "books": {"hungry_union20_short_live": "hungry_union20_short", "formd20_short_live": "formd20_short"},
    "forms": ["D", "NT 10-K", "NT 10-Q"],
    "entry": {"delay_min": 5, "first": "09:35", "last": "15:55", "bar_window_min": 10},
    "tz_rule": {"cutoff": "17:31", "eastern_below": 0.02, "utc_above": 0.20},
    "costs": {"extra_half_spreads_at_entry": 1, "exit_half_spreads_if_not_taken": 1, "spy_bps_side": 0.75, "borrow_pa": 0.05},
    "verdict": {"early_t_min": 2.0, "live_recent_sharpe_above_daily": True},
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219, "score_from": "2016-07-01", "max_failed_share": 0.01,
    "ledger": {"before": 562, "this_batch": 2, "alpha": 0.05},
}
RULE = B136.SHORT20


def fingerprint() -> str:
    deps = {"bcr": BCR.fingerprint(), "b22": B22.fingerprint(), "b136": B136.fingerprint()}
    return hashlib.sha256(json.dumps({**SPEC, **deps}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 172 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- pure parts (selftest covers these)

def tz_of(rows: pd.DataFrame) -> str:
    """'eastern' or 'utc' for the acceptance stamps, from EDGAR's 17:30 ET cut-off: stamps dated the filing date are
    almost never after 17:30 when they are Eastern, and often are when they are UTC. Anything between stops the run."""
    same = rows[rows["accepted"].str[:10] == rows["date"]]
    r = SPEC["tz_rule"]
    late = float((same["accepted"].str[11:16] >= r["cutoff"]).mean()) if len(same) else float("nan")
    if late < r["eastern_below"]:
        return "eastern"
    if late > r["utc_above"]:
        return "utc"
    raise SystemExit(f"acceptance time zone unclear: {late:.1%} of same-day stamps are after 17:30; nothing fetched")


def entry_time(t: pd.Timestamp, sessions: pd.DatetimeIndex) -> pd.Timestamp | None:
    """The entry instant (New York clock) for a filing accepted at ``t``; None when no session follows."""
    e = SPEC["entry"]
    x = t + pd.Timedelta(minutes=e["delay_min"])
    day, hm = x.normalize(), x.strftime("%H:%M")
    if day in sessions and hm <= e["last"]:
        return x if hm >= e["first"] else day + pd.Timedelta(e["first"] + ":00")
    k = sessions.searchsorted(day, side="right")
    return sessions[k] + pd.Timedelta(e["first"] + ":00") if k < len(sessions) else None


def daily_gross(ev: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame) -> tuple[np.ndarray, set]:
    """The daily book's short gross each session (after its cap) and the (symbol, date) events it takes: the same
    windows and filters as batch 22's event_book / borrow_cost_report.cost_book."""
    f, idx, n = B22.SPEC["filters"], C.index, len(C.index)
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    g, taken = np.zeros(n), set()
    for sym, d in zip(ev["symbol"], ev["date"]):
        if sym not in C.columns:
            continue
        k = idx.searchsorted(d, side="right")
        if k >= n - 1 or not (C[sym].iloc[k] >= f["min_price"]) or not (dv[sym].iloc[k] >= f["min_dollar_volume"]):
            continue
        g[k + 1:min(n, k + 1 + RULE["hold"])] += RULE["per_event"]
        taken.add((sym, pd.Timestamp(d)))
    return np.minimum(g, RULE["cap"]), taken


def early_leg(E: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame, spy: pd.Series, gross: np.ndarray, taken: set) -> tuple[pd.Series, pd.DataFrame]:
    """Daily returns of the early legs (to ADD to the daily book) and one row per leg. ``E`` rows: symbol, date,
    te (entry instant), p, c (entry price, that session's close, same adjusted source), sp, sc (SPY the same), half."""
    f, idx, n, k_ = B22.SPEC["filters"], C.index, len(C.index), SPEC["costs"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    R, rspy = C.pct_change(fill_method=None), spy.reindex(idx).pct_change(fill_method=None).fillna(0.0).to_numpy()
    out, used, legs = np.zeros(n), np.zeros(n), []
    carry = (k_["borrow_pa"] + B22.SPEC["spread_pa"]) / 252
    for r in E.sort_values("te").itertuples():
        if r.symbol not in C.columns or not all(np.isfinite([r.p, r.c, r.sp, r.sc])) or min(r.p, r.c, r.sp, r.sc) <= 0:
            continue
        e, k = idx.searchsorted(r.te.normalize()), idx.searchsorted(r.date, side="right")
        if e >= n or idx[e] != r.te.normalize() or e > k or k >= n or e < 1:
            continue
        if not (C[r.symbol].iloc[e - 1] >= f["min_price"]) or not (dv[r.symbol].iloc[e - 1] >= f["min_dollar_volume"]):
            continue
        w = min(RULE["per_event"], RULE["cap"] - gross[e:k + 1].max() - used[e:k + 1].max())
        if w <= 1e-6:
            continue
        used[e:k + 1] += w
        net = RULE["side"] * ((r.c / r.p - 1) - (r.sc / r.sp - 1))
        cost = r.half * k_["extra_half_spreads_at_entry"] + 2 * k_["spy_bps_side"] / 1e4 + carry
        out[e] += w * (net - cost)
        tot = net - cost
        for j in range(e + 1, k + 1):
            x = R[r.symbol].iloc[j]
            d_ = RULE["side"] * ((0.0 if not np.isfinite(x) else x) - rspy[j]) - carry
            out[j] += w * d_
            tot += d_
        if (r.symbol, pd.Timestamp(r.date)) not in taken:
            out[k] -= w * r.half * k_["exit_half_spreads_if_not_taken"]
            tot -= r.half * k_["exit_half_spreads_if_not_taken"]
        legs.append({"symbol": r.symbol, "date": r.date, "te": r.te, "w": w, "sessions": k - e + 1, "net": tot,
                     "group": "in session" if r.te.strftime("%H:%M") != SPEC["entry"]["first"] else "at the open"})
    return pd.Series(out, index=idx), pd.DataFrame(legs)


def t_stat(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(len(x))), 3) if len(x) > 30 and x.std() > 0 else None


def selftest() -> None:
    ses = pd.bdate_range("2024-01-01", periods=80)
    assert entry_time(pd.Timestamp("2024-01-03 11:00"), ses) == pd.Timestamp("2024-01-03 11:05")
    assert entry_time(pd.Timestamp("2024-01-03 09:20"), ses) == pd.Timestamp("2024-01-03 09:35")
    assert entry_time(pd.Timestamp("2024-01-03 15:52"), ses) == pd.Timestamp("2024-01-04 09:35")       # 15:57 is past the last entry
    assert entry_time(pd.Timestamp("2024-01-05 18:00"), ses) == pd.Timestamp("2024-01-08 09:35")       # Friday evening -> Monday
    east = pd.DataFrame({"date": ["2024-01-03"] * 50, "accepted": ["2024-01-03T16:10:00"] * 50})
    utc = pd.DataFrame({"date": ["2024-01-03"] * 50, "accepted": ["2024-01-03T20:10:00"] * 30 + ["2024-01-03T15:00:00"] * 20})
    assert tz_of(east) == "eastern" and tz_of(utc) == "utc"
    C = pd.DataFrame({"AAA": 10.0, "BBB": 10.0}, index=ses)
    C.loc[ses[40]:, "AAA"] = 9.0                                    # AAA falls 10% on the close of session 40, flat otherwise
    V = pd.DataFrame(1e6, index=ses, columns=C.columns)
    spy = pd.Series(100.0, index=ses)
    ev = pd.DataFrame({"symbol": ["AAA"], "date": [ses[40]]})        # filed in session 40: the daily book enters on close 41
    g, taken = daily_gross(ev, C, V)
    assert taken == {("AAA", ses[40])} and g[42] == RULE["per_event"] and g[41] == 0
    E = pd.DataFrame({"symbol": ["AAA"], "date": [ses[40]], "te": [ses[40] + pd.Timedelta("11:05:00")], "p": [10.0], "c": [9.0],
                      "sp": [100.0], "sc": [100.0], "half": [0.002]})
    r, legs = early_leg(E, C, V, spy, g, taken)
    carry = (0.05 + B22.SPEC["spread_pa"]) / 252
    want = RULE["per_event"] * (0.10 - 0.002 - 1.5e-4 - carry)
    assert abs(r.iloc[40] - want) < 1e-12 and abs(r.iloc[41] + RULE["per_event"] * carry) < 1e-12 and r.iloc[42:].abs().sum() == 0
    assert len(legs) == 1 and legs["group"].iloc[0] == "in session" and legs["sessions"].iloc[0] == 2
    r2, legs2 = early_leg(E, C, V, spy, g, set())                    # the daily book passes: the leg pays to get out
    assert abs((r.sum() - r2.sum()) - RULE["per_event"] * 0.002) < 1e-12
    full = np.full(len(ses), RULE["cap"])
    assert early_leg(E, C, V, spy, full, taken)[1].empty             # no room under the cap: no leg
    print("selftest ok")


# ---------------------------------------------------------------- data

def _get(cl, url, params, headers, pause):
    import httpx
    for wait in (0, 2, 5, 15):
        time.sleep(wait + pause)
        try:
            r = cl.get(url, params=params, headers=headers)
        except httpx.HTTPError:
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code == 404:
            return {}                                               # nothing there: an answer, not a failure
    return None


def fetch(s, data: Path) -> dict:
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "filing_time"
    out.mkdir(parents=True, exist_ok=True)
    clean = data / "research" / S26.POOL
    sic = json.loads((clean / "sic.json").read_text())
    ses = pd.read_pickle(clean / "close.pkl").index
    ses = ses[ses <= pd.Timestamp(S26.SAMPLE_END)]
    ev = pd.concat(list(BCR.events(s, data)[0][b] for b in SPEC["books"].values()), ignore_index=True).drop_duplicates(["symbol", "date"])
    ev = ev[ev["date"] >= pd.Timestamp("2016-01-15")]
    ev["cik"] = ev["symbol"].map(lambda x: int((sic.get(x) or {}).get("cik") or 0))
    rep = {"events": int(len(ev)), "issuers": int(ev["cik"].nunique())}
    # 1. acceptance times, one cached file of rows per issuer
    acc_f = out / "accept.csv"
    acc = pd.read_csv(acc_f, dtype=str) if acc_f.exists() else pd.DataFrame(columns=["cik", "form", "date", "accepted"])
    done = set(acc["cik"])
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA, "Accept-Encoding": "gzip, deflate"}
    forms, rows, failed = set(SPEC["forms"]), [], 0
    with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
        for n_, cik in enumerate(sorted(set(ev["cik"]) - {0})):
            if str(cik) in done:
                continue
            j = _get(cl, f"https://data.sec.gov/submissions/CIK{cik:010d}.json", None, sh, 0.12)
            if j is None:
                failed += 1
                continue
            parts = [(j.get("filings") or {}).get("recent") or {}]
            for f in (j.get("filings") or {}).get("files") or []:
                p = _get(cl, f"https://data.sec.gov/submissions/{f['name']}", None, sh, 0.12)
                parts.append(p or {})
            got = [(str(cik), a, b, str(c)[:19]) for p in parts for a, b, c in zip(p.get("form", []), p.get("filingDate", []), p.get("acceptanceDateTime", [])) if a in forms]
            rows += got or [(str(cik), "", "", "")]
            if n_ % 200 == 199:
                acc = pd.concat([acc, pd.DataFrame(rows, columns=acc.columns)], ignore_index=True)
                acc.to_csv(acc_f, index=False)
                rows = []
    acc = pd.concat([acc, pd.DataFrame(rows, columns=acc.columns)], ignore_index=True)
    acc.to_csv(acc_f, index=False)
    rep["edgar"] = {"issuers_failed": failed, "rows": int((acc["form"].fillna("") != "").sum())}
    a = acc[acc["form"].fillna("") != ""].copy()
    tz = tz_of(a)
    rep["time_zone"] = tz
    t = pd.to_datetime(a["accepted"])
    a["t"] = t if tz == "eastern" else t.dt.tz_localize("UTC").dt.tz_convert("America/New_York").dt.tz_localize(None)
    first = a.assign(cik=a["cik"].astype(int), date=pd.to_datetime(a["date"])).groupby(["cik", "date"])["t"].min().reset_index()
    ev = ev.merge(first, on=["cik", "date"], how="left")
    rep["events_with_time"] = int(ev["t"].notna().sum())
    ev = ev[ev["t"].notna()].copy()
    ev["te"] = [entry_time(x, ses) for x in ev["t"]]
    ev = ev[ev["te"].notna()]
    hm = ev["te"].dt.strftime("%H:%M")
    rep["entries"] = {"in session": int((hm != SPEC["entry"]["first"]).sum()), "at the open": int((hm == SPEC["entry"]["first"]).sum())}
    # 2. entry prices and that session's close, stock and SPY, one request per entry instant and one per entry date
    px_f = out / "prices.csv"
    px = pd.read_csv(px_f, parse_dates=["te"]) if px_f.exists() else pd.DataFrame(columns=["symbol", "te", "p", "c", "sp", "sc"])
    have = set(zip(px["symbol"], px["te"]))
    todo = ev[[k not in have for k in zip(ev["symbol"], ev["te"])]]
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    url, ny, new, fails = "https://data.alpaca.markets/v2/stocks/bars", "America/New_York", [], 0

    def iso(x: pd.Timestamp) -> str:
        return x.tz_localize(ny).isoformat()
    with httpx.Client(timeout=60.0) as cl:
        for day, grp in todo.groupby(todo["te"].dt.normalize()):
            syms = sorted(set(grp["symbol"]) | {"SPY"})
            base = {"feed": "sip", "adjustment": "all", "limit": 10000}
            jd = _get(cl, url, {**base, "symbols": ",".join(syms), "timeframe": "1Day", "start": iso(day), "end": iso(day + pd.Timedelta("23:59:00"))}, ah, 0.31)
            if jd is None:
                fails += 1
                continue
            close = {k: v[0]["c"] for k, v in (jd.get("bars") or {}).items() if v}
            for te, g2 in grp.groupby("te"):
                s2 = sorted(set(g2["symbol"]) | {"SPY"})
                jm = _get(cl, url, {**base, "symbols": ",".join(s2), "timeframe": "1Min", "start": iso(te),
                                    "end": iso(te + pd.Timedelta(minutes=SPEC["entry"]["bar_window_min"]))}, ah, 0.31)
                if jm is None:
                    fails += 1
                    continue
                op = {k: v[0]["o"] for k, v in (jm.get("bars") or {}).items() if v}
                new += [(x, te, op.get(x), close.get(x), op.get("SPY"), close.get("SPY")) for x in g2["symbol"]]
            if len(new) > 500:
                px = pd.concat([px, pd.DataFrame(new, columns=px.columns)], ignore_index=True)
                px.to_csv(px_f, index=False)
                new = []
    px = pd.concat([px, pd.DataFrame(new, columns=px.columns)], ignore_index=True)
    px.to_csv(px_f, index=False)
    ev[["symbol", "date", "t", "te"]].to_csv(out / "entries.csv", index=False)
    rep["prices"] = {"rows": int(len(px)), "with_entry_price": int(px["p"].notna().sum()), "failed_requests": fails}
    if failed > SPEC["max_failed_share"] * max(rep["issuers"], 1) or fails > SPEC["max_failed_share"] * max(len(px), 1):
        raise SystemExit("fetch incomplete (it resumes from its cache): " + json.dumps(rep))
    return rep


def halves(e: pd.DataFrame, O: dict) -> pd.Series:
    """Estimated half-spread per event, as borrow_cost_report's run computes it (median where it cannot be estimated)."""
    Hh, Ll, Cc = (O[k].sort_index() for k in ("high", "low", "close"))
    for X in (Hh, Ll, Cc):
        X.index = pd.to_datetime(X.index)
    w, out = BCR.SPEC["spread"]["window"], []
    for sym, d in zip(e["symbol"], e["date"]):
        if sym not in Cc.columns:
            out.append(np.nan)
            continue
        hh, ll, cc = (X[sym].loc[:d].dropna().tail(w + 1) for X in (Hh, Ll, Cc))
        out.append(BCR.ar_spread(hh, ll, cc) / 2 if len(cc) > 5 else np.nan)
    h = pd.Series(out, index=e.index)
    return h.fillna(float(h.median()))


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/filing_time_batch172.py fetch | fingerprint | run | selftest")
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
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 172 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    if argv[0] == "fetch":
        print("FETCH " + json.dumps(fetch(s, data), default=str))
        return
    RG.require_clean()
    RG.assert_not_run(name="batch172", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder, ft = data / "research" / "books", data / "research" / "filing_time"
    res_file = folder / "batch172.json"
    if res_file.exists():
        sys.exit("batch 172 already ran; a rerun would be a new trial. Register a new batch instead")
    clean, etf_file = data / "research" / S26.POOL, data / "research" / S26.ETF / "alp_close.pkl"
    need = [clean / "close.pkl", clean / "volume.pkl", etf_file, data / "research" / "dtb3.csv", data / "research" / "borrow" / "ohlc_events.pkl",
            ft / "entries.csv", ft / "prices.csv"]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit("missing (run fetch first): " + ", ".join(missing))
    prov = RG.provenance(Path(__file__), need, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    end = pd.Timestamp(S26.SAMPLE_END)
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    idx = C.index
    spy = pd.read_pickle(etf_file).sort_index().reindex(idx).ffill()["SPY"]
    spy_ret = spy.pct_change(fill_method=None)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    O = pd.read_pickle(need[4])
    ent = pd.read_csv(ft / "entries.csv", parse_dates=["date", "t", "te"]).merge(
        pd.read_csv(ft / "prices.csv", parse_dates=["te"]).drop_duplicates(["symbol", "te"]), on=["symbol", "te"], how="left")
    evs, _ = BCR.events(s, data)
    bar, n_tr = ledger_bar(), SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    start = pd.Timestamp(SPEC["score_from"])
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "results": {}, "daily": {}, "early": {}, "regimes": {}}
    books = {}
    for name, parent in SPEC["books"].items():
        e = evs[parent].copy()
        e["half"] = halves(e, O)
        daily, info = BCR.cost_book(e.assign(borrow=SPEC["costs"]["borrow_pa"])[["symbol", "date", "half", "borrow"]], C, V, spy, rf, RULE)
        gross, taken = daily_gross(e, C, V)
        E = e.merge(ent, on=["symbol", "date"], how="inner")
        leg, legs = early_leg(E, C, V, spy, gross, taken)
        live = (daily + leg)[idx >= start].dropna()
        d0, l0 = daily[idx >= start].dropna(), leg[idx >= start]
        sc = B19.score(live, rf, spy_ret, None, bar)
        a, q = ES.alpha_t_vs_spy(live, spy_ret, rf), ES.deflated_sharpe(live, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"alpha_t": a.get("alpha_t"), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "dsr": q.get("dsr")})
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        sd = B19.score(d0, rf, spy_ret, None, bar)
        keep = ("recent_wf_sharpe", "recent_cagr", "full_wf_sharpe", "pf_monthly_recent", "recent_max_dd")
        res["daily"][parent] = {**info, **{k: sd.get(k) for k in keep}}
        lg = legs[legs["te"] >= start] if len(legs) else legs
        by = {g: {"legs": int(len(x)), "mean_net_pct": round(float(x["net"].mean()) * 100, 3), "t": t_stat(x["net"]),
                  "win_share": round(float((x["net"] > 0).mean()), 3)} for g, x in (lg.groupby("group") if len(lg) else [])}
        et = t_stat(l0) if (l0 != 0).sum() > 30 else None
        adds = bool(et is not None and et >= SPEC["verdict"]["early_t_min"] and (sc["recent_wf_sharpe"] or -9) > (sd.get("recent_wf_sharpe") or 9))
        res["early"][name] = {"events": int(len(e)), "events_with_entry": int(len(E)), "legs": int(len(lg)), "by_group": by,
                              "avg_sessions_early": round(float(lg["sessions"].mean()), 2) if len(lg) else None,
                              "early_pa": round(float(l0.mean() * 252), 4), "early_t": et, "adds_value": adds}
        sc["adds_value"] = adds
        res["results"][name] = sc
        res["regimes"][name] = regime_score(live, rf, spy_ret)
        books[name] = live
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.rename("ret").to_csv(folder / f"batch172_{k}.csv", header=True)
    row = RG.record(name="batch172", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 172: filing shorts entered minutes after EDGAR acceptance (early leg on the daily book); sample to 2026-11")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    keys = ("recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "recent_max_dd",
            "full_wf_sharpe", "full_max_dd", "alpha_t", "dsr", "checks", "tier_v33", "adds_value")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    for k, v in res["daily"].items():
        print("DAILY " + json.dumps({"name": k, **v}, default=str))
    for k, v in res["early"].items():
        print("EARLY " + json.dumps({"name": k, **v}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
