"""Nightly internal paper record for the futures rules that beat NQ buy and hold (Sharpe 0.66, 2020 to Mar 2026).

Toluwani, Dec 7 2026: "i approve the nightly pull" (7:05 PM ET, the 10:30 rule) and "i would like to paper track it"
(7:18 PM ET, every version that beat holding NQ). Tier for all: close to goal or below, not a pass (docs/29). Internal
paper only: no broker order, no Alpaca account, the kill switch is not touched, and no search or batch may read these
bars (forward paper is the futures exam, docs/29).

Each rule is its registered batch function, unchanged (back-test Sharpe in brackets):
  fut_first60_follow    batch 84  10:30 follow the first hour, 2x                       (0.89)
  fut_first30_mix       batch 84  10:00 follow 1x + 0.5x NQ held long                    (0.83)
  fut_rates_calm_long   batch 75  long NQ 1x while the 10-year yield (FRED DGS10, 4-day lag) is under its 50-obs mean (0.81)
  fut_trend_50d         batch 68  long NQ 1x while above its 50-day average             (0.79)
  fut_trend_50d_es      batch 70  the same on ES                                          (0.71)
  fut_first30_breakeven batch 85  10:00 follow 2x, stop to entry after +0.4%             (0.70)
  fut_trend_100d        batch 70  100-day average on NQ                                   (0.69)
  fut_first15_follow    batch 84  09:45 follow 2x                                         (0.67)
  fut_bandbreak_cpr     batch 202 six-indicator handoff "rule P": 09:30 band break on the CPR side, 2x (hindsight candidate)
  fut_bandbreak         batch 202 the same without the CPR filter                         (hindsight candidate)
  fut_band_first60_trend_mix  batch 204 a third each of fut_bandbreak_cpr, fut_first60_follow and fut_trend_50d (1.20, kept, hindsight;
                        his card Dec 13 2026 "Add it to paper"), built from those three books' own paper series
  fut_trap_reversal     batch 250 failed-breakout reversal, 02:00-11:30 ET, up to three entries, 2x (0.17 after costs in
                        the back-test: below the bar; tracked from 2026-12-28 for information only, his word Dec 26 2026)
  fut_trap_context      batch 252 the same rule 09:30-11:30 and never on a high-impact release day (0.35; same terms)
  fut_yday_band_0700    batch 206 long NQ 07:00-07:29 after an upside band break the session before, 4x (1.88 in the
                        sample that found it; "found by scan", so only this paper record can confirm it)
The two batch 202 books (his card Dec 13 2026, "Gap checks plus forward paper") need the whole globex session for their
levels, so NQ is also pulled 18:00-17:00 from BAND_WARM_FROM into its own cache files; they are scored from BAND_FROM,
the first session neither the handoff nor batch 202 has seen.
Costs as registered (NQ 1 point a side, ES 0.5). Bars: {NQ,ES}.v.0 ohlcv-1m 09:30-16:00 ET from Databento through
paper_tb_validated.session_bars (cache ~/minute-data/futures_paper/, priced first, caps $1 a run and $3 a month shared
with that tracker). The trend books warm up on sessions from WARM_FROM; only days from TRACK_FROM are scored.
Writes <data>/research/paper/<book>.json and .csv (day,ret,nq_ret; ret 0 on a day with no position; nq_ret = NQ held
long close to close, the site's benchmark line, blank when not in data) for each book.

  python scripts/paper_fut_first60.py run        # from ~/abg-next after 16:20 ET (paper_track calls it)
  python scripts/paper_fut_first60.py check      # key present + free price quote for one session; buys nothing
  python scripts/paper_fut_first60.py selftest   # synthetic, no network
Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fut_first30v_batch84 as B84  # noqa: E402  (registered rules, unchanged)
import fut_first30x_batch85 as B85  # noqa: E402
import fut_macro_batch75 as B75  # noqa: E402
import fut_trend2_batch70 as B70  # noqa: E402
import fut_trend_batch68 as B68  # noqa: E402
import fut_es_mix_batch89 as B89  # noqa: E402  (10:30 rule + 50-day trend mix, unchanged; his Lab approve Dec 8 2026)
import fut_scale_in_batch109 as B109  # noqa: E402  (scale-in, unchanged; his card Dec 8 2026)
import fut_scale_out_batch111 as B111  # noqa: E402  (scale in + out, unchanged)
import fut_bandbreak_batch202 as B202  # noqa: E402  (handoff band break, unchanged; his card Dec 13 2026)
import fut_trap_ctx_batch252 as B252  # noqa: E402  (the same rule, New York morning and no release days, unchanged)
import fut_calls_batch250 as B250  # noqa: E402  (failed-breakout reversal, unchanged; tracked for information, Dec 26 2026)
import fut_yday_band_batch206 as B206  # noqa: E402  (07:00 half hour after an upside band break, unchanged; scan survivor Dec 13 2026)
import fut_combo_batch204 as B204  # noqa: E402  (three-part mix weights, unchanged; his card Dec 13 2026)
import paper_tb_validated as V  # noqa: E402  (Databento pull, cache and caps)

TRACK_FROM, WARM_FROM = "2026-12-07", "2026-07-01"          # >= 100 sessions of warm-up for the 100-day average
TIER = "close to goal, not a pass (docs/29); forward paper is its exam"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10"
COST = {"NQ": 1.0, "ES": 0.5}
BAND = ("fut_bandbreak_cpr", "fut_bandbreak")
BAND_FROM, BAND_WARM_FROM = "2026-12-14", "2026-11-02"       # > 20 full sessions before the first scored day
MIX204 = "fut_band_first60_trend_mix"
MIX204_PARTS = ("fut_bandbreak_cpr", "fut_first60_follow", "fut_trend_50d")       # the order of B204's "parts" weights
MIX204_TIER = "kept (hindsight), not a pass at the evidence bar (docs/29 batch 204); forward paper is its exam"
SCAN206 = "fut_yday_band_0700"
SCAN206_TIER = "found by scan, kept in the sample that found it (docs/29 batch 206); not confirmed: forward paper is its exam"
TRAP250 = "fut_trap_reversal"
TRAP252 = "fut_trap_context"
TRAP250_FROM = "2026-12-28"                                       # the first full session after his word (Dec 26 2026)
TRAP250_TIER = "below the bar (docs/29 batches 250 and 252: 0.17 to 0.35 after costs); tracked for information by his word, not a candidate"
BAND_TIER = "candidate from the six-indicator handoff (hindsight), not a pass (docs/29 batch 202); forward paper is its exam"


def arrays(b: pd.DataFrame, mkt: str = "NQ") -> dict:
    """session_bars frame (ET index) -> the minute-array dict the batch engines read; sym = Databento contract id (rolls)."""
    sym = str(int(b["instrument_id"].iloc[-1])) if "instrument_id" in b else f"{mkt}.v.0"
    m = (b.index.hour * 60 + b.index.minute).values
    return {"mm": np.where(m >= 18 * 60, m - 24 * 60, m), "o": b["open"].values.astype(float), "h": b["high"].values.astype(float),
            "l": b["low"].values.astype(float), "c": b["close"].values.astype(float), "v": np.ones(len(b)), "sym": sym}


def hold_ret(nq: dict) -> dict:
    """NQ held long, 15:59 close to 15:59 close of the same contract.
    shortcut: a roll day counts 0 (only the front contract's RTH bars are pulled); pull both contracts if the mix matters."""
    days = sorted(nq)
    marks = B68.marks_of(nq, days)
    adj = B68.adjusted(nq, days, marks)
    return {d: float(adj[k] / adj[k - 1] - 1) for k, d in enumerate(days) if k}


def books(mk: dict, dgs10: pd.Series | None, nq_full: dict | None = None) -> tuple[dict, dict]:
    """({book: {day: net return}}, {book: [round-trip trades]}) over every session in mk (scoring cut by the caller)."""
    nq = mk["NQ"]
    days = sorted(nq)
    out, trades = {}, {}

    def by_day(xs: list[dict]) -> dict:
        r = {d: 0.0 for d in days}
        for t in xs:
            r[pd.Timestamp(t["day"])] += float(t["gross"]) - float(t["cost"])
        return r

    def add(name: str, legs: list[dict], tr: list[dict]) -> None:
        out[name], trades[name] = by_day(legs), tr
    for n in ("fut_first60_follow", "fut_first15_follow", "fut_first30_mix"):
        t = B84.book_first30(nq, n)
        add(n, t, t)
    t = B85.book_first30(nq, "fut_first30_breakeven")
    add("fut_first30_breakeven", t, t)
    h, w = hold_ret(nq), B84.SPEC["books"]["fut_first30_mix"]["hold_weight"]
    out["fut_first30_mix"] = {d: out["fut_first30_mix"][d] + w * h.get(d, 0.0) for d in days}
    add("fut_trend_50d", *B68.book_trend(nq))
    for n in ("fut_trend_100d", "fut_trend_50d_es"):
        if B70.SPEC["books"][n]["mkt"] in mk:
            add(n, *B70.book_trend(mk, n))
    for mod, n in ((B109, "fut_morning_scale_in"), (B111, "fut_morning_scale_both"), (B89, "fut_first60_trend_mix")):
        g, c, tr = mod.book_series({"NQ": nq}, n, pd.DatetimeIndex(days))
        out[n] = {d: float(g[d] - c[d]) for d in days}
        p = mod.SPEC["books"][n]
        w = list(p.get("parts", {}).values())
        # piece share of its source trade: scale pieces of a 2x trade; the mix's two parts each carry their weight
        k = lambda t: w[0] if w else t.get("share", p.get("slice_notional", 2.0) / 2.0)
        trades[n] = [{**t, "notional": t["notional"] * k(t), "gross": t["gross"] * k(t), "cost": t["cost"] * k(t)} for t in tr]
    for n in BAND if nq_full else ():
        t = [{**x, "decide": f"{x['t_in'] // 60:02d}:{x['t_in'] % 60:02d}"} for x in B202.book_band(nq_full, n) if x["day"] in nq]
        add(n, t, t)
    if nq_full:
        t = [{**x, "decide": B206.SPEC["books"][SCAN206]["enter"], "exit_kind": "time0729"} for x in B206.book_0700(nq_full) if x["day"] in nq]
        add(SCAN206, t, t)
        t = [{**x, "decide": f"{(x['minute'] + 1) // 60:02d}:{(x['minute'] + 1) % 60:02d}"} for x in B250.book(nq_full, TRAP250) if x["day"] in nq]
        add(TRAP250, t, t)
        news_f = B252.F.fut_root() / "news_calendar.csv"
        if news_f.exists():                                           # without the calendar the context book is skipped, not guessed
            t = [{**x, "decide": f"{(x['minute'] + 1) // 60:02d}:{(x['minute'] + 1) % 60:02d}"}
                 for x in B252.book_context(nq_full, {"news": B252.B46.load_news(news_f)}) if x["day"] in nq]
            add(TRAP252, t, t)
        w = list(B204.SPEC["books"][MIX204]["parts"].values())
        out[MIX204] = {d: sum(k * out[n][d] for k, n in zip(w, MIX204_PARTS)) for d in days}
        trades[MIX204] = [{**t, "notional": t["notional"] * k, "gross": t["gross"] * k, "cost": t["cost"] * k}
                          for k, n in zip(w, MIX204_PARTS) for t in trades[n]]
    if dgs10 is not None:
        p = B75.SPEC["books"]["fut_rates_calm_long"]
        add("fut_rates_calm_long", *B75.book_filter(nq, B75.want_below_mean(dgs10, days, p["lag_days"], p["n_obs"]), "fut_rates_calm_long"))
    return out, trades


DECIDE = {"fut_first60_follow": "10:30", "fut_first15_follow": "09:45", "fut_first30_mix": "10:00", "fut_first30_breakeven": "10:00"}


def orders(book: str, trades: list[dict]) -> list[dict]:
    """Round trips as rows for the paper page's trade log (abg/research_bot/order_log.py reads research/paper/orders_<book>.json).
    One row per trade: the entry side and price, its size in contracts per $100,000, and the result after costs."""
    out = []
    for t in trades:
        mkt, day = t.get("mkt", "NQ"), str(pd.Timestamp(t["day"]).date())
        mult, cs = (50.0, COST["ES"]) if mkt == "ES" else (20.0, COST["NQ"])
        net = float(t["pts"]) - 2 * cs
        how = {"time": "closed at 15:59", "time0729": "closed at 07:29", "stop": "stopped out", "breakeven": "stopped at entry", "signal": "closed when the signal turned off",
               "roll": "closed at the contract roll", "end": "still open at the last close"}.get(t.get("exit_kind"), str(t.get("exit_kind")))
        at = t.get("decide") or DECIDE.get(t.get("book")) or DECIDE.get(book)
        when = f"entered {at} ET" + (f", target +{t['target']:.1%}" if t.get("target") else "") if at else "entered at the 09:30 open"
        out.append({"day": day, "for_session": day, "time": at or "09:30", "symbol": f"{mkt} front month",
                    "side": "buy" if t["side"] > 0 else "sell short", "shares": round(float(t["notional"]) * 100000 / (float(t["entry"]) * mult), 2),
                    "price": round(float(t["entry"]), 2), "notional": round(float(t["notional"]) * 100000, 2),
                    "reason": f"{when}; {how} at {float(t['exit']):.2f} (contracts per $100,000)",
                    "status": "open (paper)" if t.get("exit_kind") == "end" else f"{net:+.2f} {mkt} pts, {float(t['gross']) - float(t['cost']):+.2%} after costs"})
    return out


def main() -> dict:
    sys.path.insert(0, str(ROOT))
    import httpx

    from abg.config import Settings
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    now = pd.Timestamp.now(tz="America/New_York").tz_localize(None)
    last = now.normalize() if (now.hour, now.minute) >= (16, 20) else now.normalize() - pd.Timedelta(days=1)
    spent_f = V.BARS / "spent.json"
    spent = {**(json.loads(spent_f.read_text()) if spent_f.exists() else {}), "run": 0.0}
    key = V.KEY.read_text().strip() if V.KEY.exists() else ""
    mk, notes, dgs10, nq_full = {"NQ": {}, "ES": {}}, [], None, {}
    with httpx.Client(timeout=120.0) as cl:
        for mkt in mk:
            for d in (x.date() for x in pd.bdate_range(WARM_FROM, last)):
                try:
                    b = V.session_bars(d, cl, key, spent, mkt) if key else None
                except Exception as e:  # noqa: BLE001  (cap, network or not yet published: retried next night)
                    notes.append(f"{mkt} {d}: {type(e).__name__}: {str(e)[:120]}")
                    b = None
                if b is not None and len(b) >= 300:          # whole sessions only (holidays and half days skipped)
                    mk[mkt][pd.Timestamp(d)] = arrays(b, mkt)
        for d in (x.date() for x in pd.bdate_range(BAND_WARM_FROM, last)):
            try:
                b = V.session_bars(d, cl, key, spent, "NQ", full=True) if key else None
            except Exception as e:  # noqa: BLE001  (cap, network or not yet published: retried next night)
                notes.append(f"NQ full {d}: {type(e).__name__}: {str(e)[:120]}")
                b = None
            if b is not None and len(b) >= 1000:             # whole globex sessions only
                nq_full[pd.Timestamp(d)] = arrays(b)
        try:
            r = cl.get(FRED)
            r.raise_for_status()
            dgs10 = B75.load_fred(io.StringIO(r.text))
        except Exception as e:  # noqa: BLE001
            notes.append(f"FRED DGS10: {type(e).__name__}: {str(e)[:120]}")
    if spent["run"]:
        V.BARS.mkdir(parents=True, exist_ok=True)
        spent_f.write_text(json.dumps({k: round(v, 4) for k, v in spent.items() if k != "run"}))
    folder = data / "research" / "paper"
    folder.mkdir(parents=True, exist_ok=True)
    summary = {}
    rets, trs = books(mk, dgs10, nq_full) if mk["NQ"] else ({}, {})
    nqr = {str(d.date()): v for d, v in hold_ret(mk["NQ"]).items()} if mk["NQ"] else {}
    for book, r in rets.items():
        since, tier = (BAND_FROM, BAND_TIER) if book in BAND else (BAND_FROM, MIX204_TIER) if book == MIX204 else (BAND_FROM, SCAN206_TIER) if book == SCAN206 else (TRAP250_FROM, TRAP250_TIER) if book in (TRAP250, TRAP252) else (TRACK_FROM, TIER)
        ret = {str(d.date()): v for d, v in sorted(r.items()) if str(d.date()) >= since}
        od = orders(book, [t for t in trs.get(book, []) if str(pd.Timestamp(t["day"]).date()) >= since])
        (folder / f"orders_{book}.json").write_text(json.dumps({"book": book, "paper_only": True, "orders": od}, indent=1, default=str))
        rec = {"book": book, "track_from": since, "tier": tier, "paper_only": True, "sent_to_broker": False,
               "as_of": max(ret) if ret else None, "sessions": len(ret), "days_with_position": sum(v != 0 for v in ret.values()),
               "total_return": round(float(np.prod([1 + x for x in ret.values()]) - 1), 6) if ret else None,
               "bought_usd_this_run": round(spent["run"], 4), "note": "; ".join(notes[-3:]) or ("no Databento key" if not key else None)}
        (folder / f"{book}.json").write_text(json.dumps(rec, indent=1, default=str))
        nq_col = lambda k: "" if nqr.get(k) is None else f"{nqr[k]:.8f}"
        (folder / f"{book}.csv").write_text("day,ret,nq_ret\n" + "".join(f"{k},{v:.8f},{nq_col(k)}\n" for k, v in ret.items()))
        summary[book] = rec["total_return"]
    out = {"as_of": str(last.date()), "books": summary, "bought_usd_this_run": round(spent["run"], 4), "notes": notes[-3:]}
    print(json.dumps(out))
    return out


def check() -> None:
    """Key readable + a free price quote for the last weekday session; never buys or prints the key."""
    import httpx
    key = V.KEY.read_text().strip() if V.KEY.exists() else ""
    d = (pd.Timestamp.now(tz="America/New_York").normalize() - pd.offsets.BDay(1)).date()
    p = {"dataset": "GLBX.MDP3", "symbols": "NQ.v.0", "stype_in": "continuous", "schema": "ohlcv-1m",
         "start": pd.Timestamp(f"{d} 09:30", tz="America/New_York").tz_convert("UTC").isoformat(),
         "end": pd.Timestamp(f"{d} 16:00", tz="America/New_York").tz_convert("UTC").isoformat()}
    out = {"key_present": bool(key), "session": str(d)}
    if key:
        r = httpx.post(V.API + "metadata.get_cost", data=p, auth=(key, ""), timeout=60.0)
        out.update({"http": r.status_code, "quote_usd": float(r.json()) if r.status_code == 200 else None})
    print(json.dumps(out))


def selftest() -> None:
    re_time = lambda s: len(s) == 5 and s[2] == ":" and "09:45" <= s <= "13:00"  # noqa: E731
    def day(d, drift: float, base: float = 20000.0, iid: int = 1) -> pd.DataFrame:
        idx = pd.date_range(f"{d} 09:30", f"{d} 15:59", freq="min")
        c = base + drift * np.arange(len(idx))
        return pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c, "instrument_id": iid}, index=idx)
    b = {dt.date(2026, 12, 8): day("2026-12-08", 0.5), dt.date(2026, 12, 9): day("2026-12-09", -0.5)}
    t = B84.book_first30({pd.Timestamp(d): arrays(x) for d, x in b.items()}, "fut_first60_follow")
    assert [x["side"] for x in t] == [1, -1] and abs(t[0]["pts"] - 0.5 * 329) < 1e-9, t   # 10:30 open -> 15:59 close
    # 120 rising sessions: every book returns a series; trend books are long by the end and the mix carries the hold leg
    ds = pd.bdate_range("2026-06-01", periods=120)
    nq = {d: arrays(day(d.date(), 0.05, 15000.0 + 30 * k, 7 if k < 60 else 8)) for k, d in enumerate(ds)}   # a roll at k=60
    es = {d: arrays(day(d.date(), 0.01, 5000.0 + 5 * k), "ES") for k, d in enumerate(ds)}
    rates = pd.Series(np.linspace(5.0, 3.0, 300), index=pd.date_range("2026-03-01", periods=300, freq="D"))   # falling: below its mean
    r, trs = books({"NQ": nq, "ES": es}, rates)
    for n, xs in trs.items():                                         # every book's trade log rows read back as its returns
        od = orders(n, xs)
        assert len(od) == len(xs) and all(o["side"] in ("buy", "sell short") and o["shares"] > 0 for o in od), n
    o = orders("fut_first60_follow", t)[0]
    assert o["day"] == "2026-12-08" and o["side"] == "buy" and o["time"] == "10:30" and o["status"].startswith(f"{t[0]['pts'] - 2:+.2f} NQ pts")
    assert set(r) == {"fut_first60_follow", "fut_first15_follow", "fut_first30_breakeven", "fut_first30_mix", "fut_trend_50d",
                      "fut_trend_100d", "fut_trend_50d_es", "fut_rates_calm_long", "fut_morning_scale_in", "fut_morning_scale_both", "fut_first60_trend_mix"}, set(r)
    assert all(abs(r["fut_first60_trend_mix"][d] - 0.5 * r["fut_first60_follow"][d] - 0.5 * r["fut_trend_50d"][d]) < 1e-12 for d in r["fut_trend_50d"])
    for n in ("fut_morning_scale_in", "fut_morning_scale_both"):            # scaled pieces add up to the book's daily return
        per = {}
        for x in trs[n]:
            per[pd.Timestamp(x["day"])] = per.get(pd.Timestamp(x["day"]), 0.0) + x["gross"] - x["cost"]
        assert all(abs(per.get(d, 0.0) - v) < 1e-12 for d, v in r[n].items()), n
        assert max(sum(x["notional"] for x in trs[n] if x["day"] == d) for d in {x["day"] for x in trs[n]}) <= 2.0 + 1e-9, n
    # batch 202 books: full-session arrays (evening minutes negative), rows only on days the RTH pull also has, entry time on the order
    def full(d, k):
        idx = pd.date_range(f"{(d - pd.Timedelta(days=1)).date()} 18:00", f"{d.date()} 16:59", freq="min")
        c = 15000.0 + 30 * k + np.where((idx.hour * 60 + idx.minute >= 570) & (idx.hour < 17), 0.03 * (1 if k % 2 else -1) * (1 + k % 3) * (np.arange(len(idx)) - 930), 0.0)   # drift from 09:30, size varies by day
        return pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c, "instrument_id": 7}, index=idx)
    nqf = {d: arrays(full(d, k)) for k, d in enumerate(ds)}
    assert nqf[ds[0]]["mm"][0] == -360 and nqf[ds[0]]["mm"][-1] == 16 * 60 + 59
    r2, trs2 = books({"NQ": nq, "ES": es}, rates, nqf)
    assert all(abs(r2[MIX204][d] - 0.3333 * r2["fut_bandbreak_cpr"][d] - 0.3333 * r2["fut_first60_follow"][d] - 0.3334 * r2["fut_trend_50d"][d]) < 1e-12 for d in ds)
    assert len(orders(MIX204, trs2[MIX204])) == sum(len(trs2[n]) for n in MIX204_PARTS)
    o3 = orders(SCAN206, trs2[SCAN206])
    assert o3 and all(o["time"] == "07:00" and "closed at 07:29" in o["reason"] and o["side"] == "buy" for o in o3)
    assert set(r2) - {TRAP252} == set(r) | set(BAND) | {MIX204, SCAN206, TRAP250} and all(len(o["time"]) == 5 and ("stopped out" in o["reason"] or "15:59" in o["reason"]) for o in orders(TRAP250, trs2[TRAP250]))
    assert trs2["fut_bandbreak"] and all(t["day"] in nq for t in trs2["fut_bandbreak"])
    o2 = orders("fut_bandbreak", trs2["fut_bandbreak"])[0]
    assert re_time(o2["time"]) and "entered" in o2["reason"], o2
    last = ds[-1]
    for n in ("fut_trend_50d", "fut_trend_100d", "fut_trend_50d_es", "fut_rates_calm_long"):
        assert r[n][last] > 0, (n, r[n][last])
    h = hold_ret(nq)
    assert h[ds[60]] == 0.0 and h[ds[61]] > 0                        # roll day counts 0, the next day the new contract moves
    print("selftest ok")


if __name__ == "__main__":
    {"run": main, "check": check, "selftest": selftest}.get((sys.argv[1:] or ["run"])[0], lambda: sys.exit("usage: run | check | selftest"))()
