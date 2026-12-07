"""Batch 48 (docs/29, "Batch 48: first futures strategy search on NQ and ES"), server runner, protocol v3.3.
Registered first. Tagged "desk": "futures" so the site shows it apart from stock books.

NQ and ES front-month 1-minute bars (Databento OHLCV-1m files copied from Cervo's development data with KH's and
Toluwani's agreement, research only, never in this repo). Sample 2020-01-02 to 2025-06-30; 2025-07-01 to 2026-10-22 is
DAISY's sealed futures holdout (one look, his yes); Cervo's own holdout (trade dates from 2026-10-26) is never read and
nothing from 2026-10-23 on is loaded. Three counted trials. Times are New York; "close at T" is the close of the last
bar that starts at or before T in the window given; "open at T" is the open of the first bar that starts at or after T.

  fut_macro_follow   Scheduled high-impact US releases (news calendar file): the 08:30 releases (CPI, jobs, PPI,
                     retail sales, PCE, GDP; one event per morning) and the 14:00 FOMC statement. Reaction = close at
                     T+4 vs close at T-1 (bars T-5..T-1 and T..T+4). Trade NQ in the reaction's direction from the open
                     at T+5 (must start by T+10) to the close at 09:29 (08:30 events) or 14:29 (FOMC, before the press
                     conference). No trade if the reaction is exactly 0. 2x notional.
  fut_pair_revert    NQ against ES, market neutral. d = ln(NQ/NQ open at 09:30) - ln(ES/ES open at 09:30) at each
                     minute close 10:00-15:00. sigma = standard deviation of d at the 15:59 close over the previous 20
                     sessions (at least 15). First minute with |d| >= 1.0 sigma: short the leader, long the laggard,
                     3x notional each leg, both at the next minute's opens. Out at the first minute close where d is
                     back to 0 or past it, else at the 15:59 close. One entry a day.
  fut_lasthalf       Intraday momentum on futures (Gao, Han, Li & Zhou 2018; the ETF version closed in batches 27/29
                     on costs, so this is labelled "(futures re-test, variant)"). r1 = close at 09:59 vs the previous
                     session's close at 15:59. Trade NQ in r1's direction from the open at 15:30 to the close at
                     15:59. 4x notional. Every session with both closes.
  costs              NQ 1 point a side per contract (Cervo's 2 points round trip); ES 0.5 points a side (2 ticks,
                     stated assumption); stress 2x/3x. T-bills on the cash.

References (0 trials, report only): nq_buy_hold (1x NQ held, roll-aware daily close-to-close at 15:59, plus T-bills);
noise_ref (a noise-band breakout approximating Cervo's MOMENTUM model: band = max/min(open 09:30, previous 15:59 close)
x (1 +/- 14-session mean of |close at t / open - 1|), checked at 10:00, 10:30 ... 15:30, long above / short below /
flat inside, out at 15:59, 1x, same costs) for the overlap check; daily correlations of every book with SPY, NQ,
noise_ref and, if stored, blend_v32. Per trade: NQ points per contract gross and net, win rate, per-trade profit factor.

  cd ~/abg-next && .venv/bin/python scripts/fut_search_batch48.py fetch | fingerprint | run
  python scripts/fut_search_batch48.py selftest          # synthetic minutes, no data, no ledger
Writes research/books/batch48.json ("desk": "futures") and batch48_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch48", "protocol": "v3.3", "desk": "futures", "markets": ["NQ", "ES"],
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2025-07-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
    "books": {
        "fut_macro_follow": {"events": {"08:30": "09:29", "14:00": "14:29"}, "fomc_event": "FOMC Statement",
                             "react_min": 5, "entry_by": 10, "notional": 2.0},
        "fut_pair_revert": {"from": "10:00", "to": "15:00", "close": "15:59", "z": 1.0, "lookback": 20, "min_lookback": 15,
                            "notional_leg": 3.0},
        "fut_lasthalf": {"r1_at": "09:59", "enter": "15:30", "exit": "15:59", "notional": 4.0},
    },
    "references": {"nq_buy_hold": {"close": "15:59"},
                   "noise_ref": {"checks": ["10:00", "10:30", "11:00", "11:30", "12:00", "12:30", "13:00", "13:30", "14:00",
                                            "14:30", "15:00", "15:30"], "lookback": 14, "notional": 1.0}},
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "rth_open": "09:30",
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 313, "this_batch": 3, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
MIN = lambda hhmm: int(hhmm[:2]) * 60 + int(hhmm[3:])  # noqa: E731


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 48 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def fut_root() -> Path:
    return Path(os.environ.get("ABG_FUTURES_ROOT", "~/minute-data/futures")).expanduser()


# ---------------------------------------------------------------- data

def load_fut(root: Path, mkt: str, start: str, end: str) -> pd.DataFrame:
    fs = sorted(root.glob(f"{mkt}_*.csv.gz"))
    if not fs:
        sys.exit(f"no {mkt}_*.csv.gz under {root}: set ABG_FUTURES_ROOT")
    end = min(pd.Timestamp(end), pd.Timestamp(SPEC["never_from"]))
    d = pd.concat([pd.read_csv(f, usecols=["ts_event", "open", "high", "low", "close", "volume", "symbol"]) for f in fs])
    d = d[d["symbol"].astype(str).str.fullmatch(rf"{mkt}[FGHJKMNQUVXZ]\d")]
    ts = pd.to_datetime(d["ts_event"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    d = d.drop(columns="ts_event").assign(ts=ts.values)
    d = d[(d.ts >= pd.Timestamp(start) - pd.Timedelta(days=5)) & (d.ts < end - pd.Timedelta(hours=6))]
    return front_month(d)


def front_month(d: pd.DataFrame) -> pd.DataFrame:
    d = d.copy()
    d["gday"] = (d.ts + pd.Timedelta(hours=6)).dt.normalize()           # 18:00 ET opens the next globex day
    vol = d.groupby(["gday", "symbol"])["volume"].sum().reset_index()
    front = vol.loc[vol.groupby("gday")["volume"].idxmax()].set_index("gday")["symbol"]
    d = d[d["symbol"].values == front.reindex(d["gday"]).values]
    return d.drop_duplicates("ts").sort_values("ts").set_index("ts")


def day_arrays(d: pd.DataFrame) -> dict:
    """Per weekday globex day: minute arrays (minutes from midnight of the day; the evening before is negative)."""
    out = {}
    for gday, g in d.groupby("gday"):
        if gday.weekday() >= 5:
            continue
        m = (g.index.hour * 60 + g.index.minute).values
        mm = np.where(m >= 18 * 60, m - 24 * 60, m)
        out[gday] = {"mm": mm, "o": g["open"].values.astype(float), "c": g["close"].values.astype(float), "sym": str(g["symbol"].iloc[-1])}
    return out


def close_at(a: dict, t: int, lo: int | None = None) -> float | None:
    """Close of the last bar starting at or before t (and at or after lo)."""
    i = int(np.searchsorted(a["mm"], t, side="right")) - 1
    if i < 0 or (lo is not None and a["mm"][i] < lo):
        return None
    return float(a["c"][i])


def open_at(a: dict, t: int, hi: int | None = None) -> tuple[float | None, int | None]:
    i = int(np.searchsorted(a["mm"], t, side="left"))
    if i >= len(a["mm"]) or (hi is not None and a["mm"][i] > hi):
        return None, None
    return float(a["o"][i]), int(a["mm"][i])


def _trade(day, mkt: str, side: int, e: float, x: float, notional: float, book: str) -> dict:
    cost_side = SPEC["cost_pts_side"][mkt]
    return {"day": day, "mkt": mkt, "side": side, "entry": e, "exit": x, "pts": side * (x - e), "notional": notional,
            "gross": notional * side * (x - e) / e, "cost": notional * 2 * cost_side / e, "book": book}


# ---------------------------------------------------------------- books

def events(news: pd.DataFrame) -> dict:
    """{date: [event minute, ...]} from the news calendar (high impact, 08:30 any event; 14:00 FOMC statement only)."""
    p = SPEC["books"]["fut_macro_follow"]
    n = news[news["impact"].astype(str).str.lower() == "high"].copy()
    n["date"] = pd.to_datetime(n["date"]).dt.normalize()
    am = n[n["time_et"] == "08:30"]
    fomc = n[(n["time_et"] == "14:00") & (n["event"].astype(str) == p["fomc_event"])]
    ev: dict = {}
    for _, r in pd.concat([am, fomc]).iterrows():
        ev.setdefault(r["date"], set()).add(r["time_et"])
    return {k: sorted(v) for k, v in ev.items()}


def book_macro(nq: dict, ev: dict) -> list[dict]:
    p = SPEC["books"]["fut_macro_follow"]
    out = []
    for day, times in ev.items():
        a = nq.get(day)
        if a is None:
            continue
        for hhmm in times:
            T = MIN(hhmm)
            ref = close_at(a, T - 1, lo=T - 5)
            rea = close_at(a, T + p["react_min"] - 1, lo=T)
            if ref is None or rea is None or rea == ref:
                continue
            side = 1 if rea > ref else -1
            e, _ = open_at(a, T + p["react_min"], hi=T + p["entry_by"])
            x = close_at(a, MIN(p["events"][hhmm]), lo=T + p["react_min"])
            if e is None or x is None:
                continue
            out.append({**_trade(day, "NQ", side, e, x, p["notional"], "fut_macro_follow"), "event": hhmm})
    return out


def book_lasthalf(nq: dict) -> list[dict]:
    p = SPEC["books"]["fut_lasthalf"]
    out, days = [], sorted(nq)
    for k in range(1, len(days)):
        a, b = nq[days[k]], nq[days[k - 1]]
        prev = close_at(b, MIN(p["exit"]), lo=MIN(p["exit"]) - 5)
        r1c = close_at(a, MIN(p["r1_at"]), lo=MIN(p["r1_at"]) - 5)
        if prev is None or r1c is None or r1c == prev or a["sym"] != b["sym"]:   # no signal across a roll (price step)
            continue
        e, _ = open_at(a, MIN(p["enter"]), hi=MIN(p["enter"]) + 5)
        x = close_at(a, MIN(p["exit"]), lo=MIN(p["enter"]))
        if e is None or x is None:
            continue
        out.append(_trade(days[k], "NQ", 1 if r1c > prev else -1, e, x, p["notional"], "fut_lasthalf"))
    return out


def book_pair(nq: dict, es: dict) -> list[dict]:
    p = SPEC["books"]["fut_pair_revert"]
    o930, t0, t1, tc = MIN(SPEC["rth_open"]), MIN(p["from"]), MIN(p["to"]), MIN(p["close"])
    out, hist = [], []
    for day in sorted(set(nq) & set(es)):
        a, b = nq[day], es[day]
        no, _ = open_at(a, o930, hi=o930 + 5)
        eo, _ = open_at(b, o930, hi=o930 + 5)
        nc, ec = close_at(a, tc, lo=tc - 10), close_at(b, tc, lo=tc - 10)
        if no is None or eo is None or nc is None or ec is None:
            continue
        sig = float(np.std(hist[-p["lookback"]:], ddof=1)) if len(hist) >= p["min_lookback"] else None
        hist.append(math.log(nc / no) - math.log(ec / eo))
        if not sig:
            continue
        grid = np.arange(t0, tc + 1)
        ia = np.searchsorted(a["mm"], grid, side="right") - 1
        ib = np.searchsorted(b["mm"], grid, side="right") - 1
        ok = (ia >= 0) & (ib >= 0)
        if not ok.all():
            continue
        dd = np.log(a["c"][ia] / no) - np.log(b["c"][ib] / eo)
        hit = np.flatnonzero((np.abs(dd) >= p["z"] * sig) & (grid <= t1))
        if not len(hit):
            continue
        k = int(hit[0])
        lead = 1 if dd[k] > 0 else -1                                    # +1: NQ led, short NQ / long ES
        ea, ma = open_at(a, int(grid[k]) + 1, hi=int(grid[k]) + 5)
        eb, mb = open_at(b, int(grid[k]) + 1, hi=int(grid[k]) + 5)
        if ea is None or eb is None:
            continue
        back = np.flatnonzero((np.arange(len(grid)) > k) & (lead * dd <= 0))
        j = int(back[0]) if len(back) else len(grid) - 1
        xa, xb = float(a["c"][ia[j]]), float(b["c"][ib[j]])
        n = p["notional_leg"]
        out.append(_trade(day, "NQ", -lead, ea, xa, n, "fut_pair_revert"))
        out.append(_trade(day, "ES", lead, eb, xb, n, "fut_pair_revert"))
    return out


def ref_noise(nq: dict) -> list[dict]:
    p = SPEC["references"]["noise_ref"]
    o930, tc = MIN(SPEC["rth_open"]), MIN(SPEC["references"]["nq_buy_hold"]["close"])
    chk = [MIN(x) for x in p["checks"]]
    out, hist, days = [], [], sorted(nq)
    for k, day in enumerate(days):
        a = nq[day]
        o, _ = open_at(a, o930, hi=o930 + 5)
        if o is None:
            continue
        mv = [close_at(a, t, lo=t - 10) for t in chk]
        if any(v is None for v in mv):
            continue
        mv = np.array(mv)
        prev = close_at(nq[days[k - 1]], tc, lo=tc - 10) if k > 0 and nq[days[k - 1]]["sym"] == a["sym"] else None
        if len(hist) >= p["lookback"] and prev is not None:
            sig = np.mean(hist[-p["lookback"]:], axis=0)
            up, dn = max(o, prev) * (1 + sig), min(o, prev) * (1 - sig)
            pos = 0
            xc = close_at(a, tc, lo=tc - 10)
            for i, t in enumerate(chk):
                want = 1 if mv[i] > up[i] else -1 if mv[i] < dn[i] else 0
                if want != pos:
                    if pos != 0:
                        out.append(_trade(day, "NQ", pos, ent, mv[i], p["notional"], "noise_ref"))
                    pos, ent = want, mv[i]
            if pos != 0 and xc is not None:
                out.append(_trade(day, "NQ", pos, ent, xc, p["notional"], "noise_ref"))
        hist.append(np.abs(mv / o - 1))
    return out


def buy_hold(nq_raw: pd.DataFrame, idx: pd.DatetimeIndex) -> pd.Series:
    """Daily return of 1x NQ: front contract's 15:59 close vs the same contract's previous 15:59 close."""
    tc = MIN(SPEC["references"]["nq_buy_hold"]["close"])
    d = nq_raw[(nq_raw.index.hour * 60 + nq_raw.index.minute) <= tc].copy()
    d = d[(d.index.hour * 60 + d.index.minute) >= tc - 10]
    last = d.groupby(["gday", "symbol"])["close"].last().unstack()
    r = last.pct_change(fill_method=None)
    front = d.groupby("gday")["symbol"].last()
    ret = pd.Series({g: r.at[g, s] for g, s in front.items() if g in r.index and s in r.columns})
    return ret.reindex(idx).fillna(0.0)


# ---------------------------------------------------------------- series and stats

def daily_series(trades: list[dict], idx: pd.DatetimeIndex, mult: float = 1.0) -> tuple[pd.Series, pd.Series]:
    g, c = pd.Series(0.0, idx), pd.Series(0.0, idx)
    if trades:
        t = pd.DataFrame(trades)
        g = g.add(t.groupby("day")["gross"].sum().reindex(idx).fillna(0.0), fill_value=0.0)
        c = c.add((t.groupby("day")["cost"].sum() * mult).reindex(idx).fillna(0.0), fill_value=0.0)
    return g, c


def trade_stats(trades: list[dict]) -> dict:
    if not trades:
        return {"trades": 0}
    t = pd.DataFrame(trades)
    per = t.groupby(["day"]).agg(gross=("gross", "sum"), cost=("cost", "sum")).reset_index() if t["book"].iloc[0] == "fut_pair_revert" else t
    net = per["gross"] - per["cost"]
    w, l_ = net[net > 0], net[net <= 0]
    out = {"trades": int(len(per)), "trades_a_year": round(len(per) / max((t["day"].max() - t["day"].min()).days / 365.25, 1e-9), 1),
           "days_traded": int(t["day"].nunique()), "win_rate": round(float((net > 0).mean()), 3),
           "pf_per_trade": round(float(w.sum() / -l_.sum()), 3) if len(l_) and l_.sum() < 0 else None,
           "top10_share_of_net": round(float(net.nlargest(10).sum() / net.sum()), 3) if net.sum() > 0 else None,
           "long_share": round(float((t["side"] > 0).mean()), 3),
           "by_year_net_pct": {int(y): round(float(x.sum() * 100), 2) for y, x in net.groupby(pd.to_datetime(per["day"]).dt.year)}}
    nq = t[t["mkt"] == "NQ"]
    if len(nq):
        cs = SPEC["cost_pts_side"]["NQ"]
        out.update({"nq_pts_per_contract_gross": round(float(nq["pts"].mean()), 2), "nq_pts_per_contract_net": round(float(nq["pts"].mean() - 2 * cs), 2),
                    "nq_pts_median_gross": round(float(nq["pts"].median()), 2)})
    if "event" in t:
        out["by_event"] = {k: {"n": int(len(x)), "net_pct": round(float((x["gross"] - x["cost"]).sum() * 100), 2)} for k, x in t.groupby("event")}
    return out


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def pf(x: pd.Series) -> float | None:
    w, l_ = x[x > 0].sum(), -x[x < 0].sum()
    return round(float(w / l_), 3) if l_ > 0 else None


def yearly(r: pd.Series) -> dict:
    return {int(y): {"ret_pct": round(float(((1 + x).prod() - 1) * 100), 2), "pf_daily": pf(x),
                     "pf_monthly": pf((1 + x).groupby(x.index.to_period("M")).prod() - 1)} for y, x in r.groupby(r.index.year)}


def simple_stats(r: pd.Series, rf: pd.Series) -> dict:
    ex = r - rf.reindex(r.index).fillna(0.0)
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    m = (1 + r).groupby(r.index.to_period("M")).prod() - 1
    return {"sharpe": _sharpe(ex), "cagr": round(float(eq.iloc[-1] ** (1 / yrs) - 1), 4), "max_dd": round(float((eq / eq.cummax() - 1).min()), 4),
            "pf_monthly": pf(m), "pf_daily": pf(r)}


# ---------------------------------------------------------------- fetch / run

def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_search_batch48.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    root = fut_root()
    news_f = root / "news_calendar.csv"
    if argv[0] == "fetch":                                       # nothing to download: check the copied files only
        out = {"news_file": news_f.exists(), "events": sum(len(v) for v in events(pd.read_csv(news_f)).values()) if news_f.exists() else 0}
        for mkt in SPEC["markets"]:
            d = load_fut(root, mkt, SPEC["since"], SPEC["holdout_from"])
            n = d.groupby("gday").size()
            out[mkt] = {"first": str(d.index[0]), "last": str(d.index[-1]), "globex_days": int(len(n)), "under_1000_bars": int((n < 1000).sum()),
                        "contracts": int(d["symbol"].nunique())}
        print(json.dumps(out))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 48 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch48", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch48.json"
    if res_file.exists():
        sys.exit("batch 48 already ran; a rerun would be a new trial. Register a new batch instead")
    if not news_f.exists():
        sys.exit(f"{news_f} missing: copy the news calendar first (nothing recorded)")
    files = sorted(root.glob("NQ_*.csv.gz")) + sorted(root.glob("ES_*.csv.gz"))
    prov = RG.provenance(Path(__file__), files + [news_f, data / "research" / "dtb3.csv"], base=root.parent)
    nq_raw = load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"])
    es_raw = load_fut(root, "ES", SPEC["since"], SPEC["holdout_from"])
    nq, es = day_arrays(nq_raw), day_arrays(es_raw)
    if len(nq) < 1200 or len(es) < 1200:
        sys.exit(f"only {len(nq)} NQ / {len(es)} ES days: not run, nothing recorded")
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    nq = {k: v for k, v in nq.items() if pd.Timestamp(SPEC["since"]) <= k < cut}
    es = {k: v for k, v in es.items() if pd.Timestamp(SPEC["since"]) <= k < cut}
    ev = {k: v for k, v in events(pd.read_csv(news_f)).items() if pd.Timestamp(SPEC["since"]) <= k < cut}
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    sf = pd.Timestamp(SPEC["score_from"])
    trades = {"fut_macro_follow": book_macro(nq, ev), "fut_pair_revert": book_pair(nq, es), "fut_lasthalf": book_lasthalf(nq),
              "noise_ref": ref_noise(nq)}
    nq_bh = rf + buy_hold(nq_raw, idx)
    res = {"batch": SPEC["batch"], "desk": "futures", "asset": "futures", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "nq_days": len(nq), "es_days": len(es), "event_days": len(ev), "results": {}, "trade_stats": {},
           "regimes": {}, "yearly": {}, "corr": {}, "monthly": {}, "provenance": prov}
    nets = {}
    for name in NAMES + ["noise_ref"]:
        g, c = daily_series(trades[name], idx)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        nets[name] = r
        res["trade_stats"][name] = trade_stats(trades[name])
        res["yearly"][name] = yearly(r)
        res["monthly"][name] = {str(k): round(float(v), 5) for k, v in ((1 + r).groupby(r.index.to_period("M")).prod() - 1).items()}
        book.dropna().rename("ret").to_csv(folder / f"batch48_{name}.csv", header=True)
        if name == "noise_ref":
            res["results"][name] = {**simple_stats(r, rf), "sharpe_before_costs": _sharpe(g[g.index >= sf]), "reference": True}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe_before_costs": _sharpe(g[g.index >= sf])})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(name, stt)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        sc["stretch_2_0"], sc["near_stretch"] = rs >= 2.0, rs >= 1.8
        sc["min_events_ok"] = res["trade_stats"][name].get("days_traded", 0) >= 200
        if not sc["min_events_ok"]:
            sc["tier_v33"] = "not in data"
        res["results"][name] = sc
        res["regimes"][name] = regime_score(r, rf, spy_ret)
    bhs = simple_stats(nq_bh[nq_bh.index >= sf], rf)
    for name in NAMES:
        ts_ = res["trade_stats"][name]
        pair = name == "fut_pair_revert"
        pts = None if pair else ts_.get("nq_pts_per_contract_net")
        res["results"][name]["asset"] = "futures"
        res["results"][name]["futures"] = {
            "instrument": "NQ short / ES long pair (equal notional)" if pair else "NQ (E-mini Nasdaq-100), front month",
            "contract_multiplier_usd": None if pair else SPEC["multiplier_usd"]["NQ"], "points_per_trade": pts,
            "usd_per_contract_per_trade": None if pts is None else round(pts * SPEC["multiplier_usd"]["NQ"], 2),
            "cost_per_contract_usd": None if pair else 2 * SPEC["cost_pts_side"]["NQ"] * SPEC["multiplier_usd"]["NQ"],
            "trades": ts_.get("trades"), "sessions": len(nq), "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"),
            "benchmark": "NQ buy and hold", "benchmark_sharpe": bhs["sharpe"], "benchmark_cagr": bhs["cagr"]}
    bh = nq_bh[nq_bh.index >= sf]
    res["results"]["nq_buy_hold"] = {**simple_stats(bh, rf), "reference": True}
    res["results"]["spy_same_days"] = {**simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res["yearly"]["nq_buy_hold"] = yearly(bh)
    res["monthly"]["nq_buy_hold"] = {str(k): round(float(v), 5) for k, v in ((1 + bh).groupby(bh.index.to_period("M")).prod() - 1).items()}
    others = {"spy": spy_ret[spy_ret.index >= sf], "nq": bh, "noise_ref": nets["noise_ref"]}
    v32 = folder / "batch32_blend_v32.csv"
    if v32.exists():
        others["blend_v32"] = pd.read_csv(v32, index_col=0, parse_dates=True).iloc[:, 0]
    for name in NAMES:
        res["corr"][name] = {k: round(float(nets[name].corr(v.reindex(nets[name].index))), 3) for k, v in others.items()}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch48", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 48: first futures search on NQ/ES (desk futures)")
    print(json.dumps({k: res[k] for k in ("desk", "trials_after", "ledger_t_bar", "last_bar", "nq_days", "es_days", "event_days")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "near_stretch", "min_events_ok", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
        print("CORR " + name + " " + json.dumps(res["corr"][name]))
    for name in ("noise_ref", "nq_buy_hold", "spy_same_days"):
        print("REFERENCE " + name + " " + json.dumps(res["results"][name], default=str))
    print("TRADES noise_ref " + json.dumps(res["trade_stats"]["noise_ref"], default=str))
    for name, y in res["yearly"].items():
        print("YEARLY " + name + " " + json.dumps(y))
    for name, m in res["monthly"].items():
        print("MONTHLY " + name + " " + json.dumps(m))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake(seed: int, ndays: int, plant: bool) -> tuple[dict, dict, dict]:
    """Random-walk NQ/ES minutes 18:00-16:59 sharing a common factor. plant=True adds: drift after 08:30 in the
    direction of the first 5 minutes, a 10:30 NQ-only jump taken back within the hour, and a 15:30-16:00 drift in r1's direction."""
    rng = np.random.default_rng(seed)
    nq, es, ev = {}, {}, {}
    pn, pe = 20000.0, 5000.0
    for gday in pd.bdate_range("2021-01-04", periods=ndays):
        mm = np.arange(-6 * 60, 17 * 60)
        f = rng.normal(0, 2e-4, len(mm))
        idn = rng.normal(0, 1.2e-4, len(mm))
        rn, re_ = f + idn, f.copy()
        if gday.day % 4 == 0:
            ev[gday] = ["08:30"]
        if plant:
            if gday in ev:
                k = int(np.searchsorted(mm, 510))
                rn[k:k + 5] += rng.choice([-1, 1]) * 8e-4
                rn[k + 5:k + 59] += np.sign(rn[k:k + 5].sum()) * 1.5e-4
            k = int(np.searchsorted(mm, 630))                           # a lone NQ jump at 10:30, taken back over an hour
            jump = rng.choice([-1, 1]) * 6e-3
            rn[k] += jump
            rn[k + 1:k + 61] -= jump / 60
            r1 = rn[(mm >= 570) & (mm < 600)].sum()
            rn[(mm >= 930) & (mm <= 959)] += np.sign(r1) * 1.5e-4
        cn, ce = pn * np.exp(np.cumsum(rn)), pe * np.exp(np.cumsum(re_))
        on, oe = np.r_[pn, cn[:-1]], np.r_[pe, ce[:-1]]
        nq[gday] = {"mm": mm, "o": on, "c": cn, "sym": "NQH1"}
        es[gday] = {"mm": mm, "o": oe, "c": ce, "sym": "ESH1"}
        pn, pe = cn[-1], ce[-1]
    return nq, es, ev


def selftest() -> None:
    out = {}
    for plant in (False, True):
        nq, es, ev = _fake(48, 300, plant)
        idx = pd.DatetimeIndex(sorted(nq))
        row = {}
        for name, tr in (("macro", book_macro(nq, ev)), ("pair", book_pair(nq, es)), ("lasthalf", book_lasthalf(nq)), ("noise", ref_noise(nq))):
            g, c = daily_series(tr, idx)
            row[name] = {"trades": len(tr), "gross_sharpe": _sharpe(g), "net_sharpe": _sharpe(g - c)}
        out[f"plant_{plant}"] = row
    print(json.dumps(out, indent=1))
    a, b = out["plant_False"], out["plant_True"]
    for k in ("macro", "pair", "lasthalf"):
        assert a[k]["trades"] > 50 and b[k]["trades"] > 50, f"{k}: too few trades"
        assert abs(a[k]["gross_sharpe"] or 0) < 1.5, f"{k}: random walk shows an edge"
        assert (b[k]["gross_sharpe"] or 0) > (a[k]["gross_sharpe"] or 0) + 1.0, f"{k}: planted effect not found"
    assert fingerprint() == hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]
    print("selftest ok")


if __name__ == "__main__":
    main()
