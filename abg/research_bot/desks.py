"""The Bots section's two views (docs/28 section 13): the Day desk and the Swing desk.

Both are read-only summaries of what already exists on disk: the paper tracker, the edge-search ledger and the
research books' result files. Nothing here trades, and a number that has not been measured reads None so the page
can say "not in data". No bot is armed until a strategy passes every bar and its paper weeks, so the loss limit and
the kill switch report "not armed" instead of pretending to guard something.
Research, not a signal. Research, not advice.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
GOAL_SHARPE = 1.2
# research books: file stem -> (name, desk, where the judged rows live, how to run). Registered in docs/29.
BOOKS = [("etf_trend_v1", "ETF trend book", "swing", "arms"),
         ("composite_v1", "Composite score on SEC records", "swing", "arms"),
         ("rules_batch_1", "Rules batch 1 (the desk's own rules)", "swing", "variants"),
         ("book_mix_v1", "Mix of books (diagnostic)", "swing", "blends")]


def _load(p: Path):
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except (OSError, ValueError):
        return None


def _num(x, n=3):
    """A rounded number, or None. A dict (some batches store {"sharpe": ..}) gives its "sharpe"; anything else that is
    not a number reads None (the page shows "not in data") instead of failing the whole page."""
    if isinstance(x, dict):
        x = x.get("sharpe")
    if x is None or isinstance(x, (bool, dict, list, tuple)):
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if x != x else round(x, n)


def book_rows(data_dir: Path) -> list[dict]:
    """One row per research book: not run yet, or each arm's verdict and Sharpe as stored by its own script."""
    out = []
    for stem, name, desk, key in BOOKS:
        d = _load(Path(data_dir) / "research" / "books" / f"{stem}.json")
        row = {"id": stem, "name": name, "desk": desk, "ran": d is not None, "arms": []}
        items = []
        for arm, v in ((d or {}).get(key) or {}).items():            # the mix stores one row per blend and weighting
            if isinstance(v, dict) and isinstance(v.get("schemes"), dict):
                items += [(f"{arm}, {k} weights", {"full": x, "verdict": "diagnostic"}) for k, x in v["schemes"].items() if isinstance(x, dict)]
            elif isinstance(v, dict):
                items.append((arm, v))
        for arm, v in items:
            full = v.get("full") or v.get("wf") or {}
            row["arms"].append({"arm": arm, "verdict": v.get("verdict"), "checks": v.get("checks") if isinstance(v.get("checks"), dict) else None,
                                "passed": v.get("passed"), "of": v.get("of"), "sharpe": _num(full.get("sharpe")),
                                "max_dd": _num(full.get("max_dd"), 4),
                                "gap_to_goal": None if _num(full.get("sharpe")) is None else _num(full["sharpe"] - GOAL_SHARPE)})
        row["passing"] = [a["arm"] for a in row["arms"] if a["verdict"] == "passes"]
        row["curves"] = {a["arm"]: c for a in row["arms"] if (c := growth_curve(Path(data_dir) / "research" / "books" / f"{stem}_{a['arm']}.csv"))}
        corr = next((v["corr"] for v in ((d or {}).get(key) or {}).values() if isinstance(v, dict) and isinstance(v.get("corr"), dict)), None)
        if corr:
            row["corr"] = corr
        out.append(row)
    return out


def growth_curve(csv: Path, max_points: int = 240) -> list | None:
    """Growth of 1 at each month end from a book's stored daily returns ([[month, value], ...]); None if not stored."""
    if not csv.exists():
        return None
    try:
        import pandas as pd
        r = pd.read_csv(csv, index_col=0, parse_dates=True)["ret"].dropna()
        g = (1 + r).cumprod().groupby(r.index.to_period("M")).last()
    except Exception:
        return None
    step = max(1, len(g) // max_points)
    return [[str(k), round(float(v), 4)] for k, v in list(g.items())[::step]] or None


_PF_CACHE: dict = {}
PF_SINCE = "2020-01-01"
PF_NOTE = ("Profit factor: the sum of a book's winning days divided by the sum of its losing days, from its stored daily returns after costs. "
           "Above 1.0 it made more than it lost. Shown beside Sharpe, never as a pass rule. A profit factor from daily returns sits close to 1 for any book.")


# Profit factor goal (Toluwani's yes, Dec 5 2026, 11:46 AM ET, to the rule proposed in docs/29): monthly profit factor at least 2.0
# and above SPY's on the same days, return a year above SPY's, worst drop no worse than 20%. The evidence bar, deflated Sharpe,
# cost stress, regime rule and exam rules are unchanged.
PF_RULE = {"monthly_min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "max_dd": -0.20}
PF_RULE_WORDS = "monthly profit factor of at least 2.0 and above SPY's, return a year above SPY's, worst drop within 20%"


def pf_goal(pf: dict | None, cagr, spy_cagr, max_dd) -> dict:
    """The profit factor goal for one result, from stored numbers only. A missing number reads None and is never a pass."""
    m = None if not pf else (pf.get("monthly_recent") if pf.get("monthly_recent") is not None else pf.get("monthly_full"))
    spy = None if not pf else pf.get("spy_monthly")
    parts = {"monthly_at_least_2": None if m is None else bool(m >= PF_RULE["monthly_min"]),
             "above_spy_profit_factor": None if m is None or spy is None else bool(m > spy),
             "return_above_spy": None if cagr is None or spy_cagr is None else bool(cagr > spy_cagr),
             "drop_within_20": None if max_dd is None else bool(max_dd >= PF_RULE["max_dd"])}
    miss = [k for k, v in parts.items() if v is None]
    fail = [k for k, v in parts.items() if v is False]
    return {"monthly": m, "spy_monthly": spy, "parts": parts, "not_in_data": miss, "fails": fail, "meets": not miss and not fail}


def profit_factor(csv: Path | None) -> dict | None:
    """Daily profit factor from a book's stored daily returns: gains / losses, whole history and since 2020, plus the same by
    calendar month and the share of winning days. Display only (Toluwani, Dec 5 2026: "the main goal is profit factor"); it is
    never a pass rule. None when the series is not stored; a part with no losing day reads None ("not in data")."""
    if csv is None or not Path(csv).exists():
        return None
    csv = Path(csv)
    rp = csv.parent / "profit_factor_report.json"
    key = (str(csv), csv.stat().st_mtime_ns, rp.stat().st_mtime_ns if rp.exists() else 0)
    hit = _PF_CACHE.get(key, _PF_CACHE)                    # one lookup: the page is built on worker threads, which may clear it meanwhile
    if hit is not _PF_CACHE:
        return hit
    try:
        import pandas as pd
        r = pd.read_csv(csv, index_col=0, parse_dates=True)["ret"].dropna()

        def pf(x):
            up, dn = float(x[x > 0].sum()), float(-x[x < 0].sum())
            return round(up / dn, 3) if dn > 0 and len(x) >= 20 else None
        rec = r[r.index >= PF_SINCE]
        m = (1 + r).groupby(r.index.to_period("M")).prod() - 1
        mr = m[m.index >= pd.Period(PF_SINCE, "M")]
        act = r[r != 0]
        out = {"full": pf(r), "recent": pf(rec), "monthly_full": pf(m) if len(m) >= 24 else None, "monthly_recent": pf(mr) if len(mr) >= 24 else None,
               "avg_month": round(float(mr.mean()), 5) if len(mr) >= 12 else None,
               "win_days": round(float((act > 0).mean()), 3) if len(act) >= 20 else None, "days": int(len(r)), "from": str(r.index[0].date()) if len(r) else None,
               "basis": "daily returns after costs, as stored by the test"}
    except Exception:
        out = None
    if out is not None:                                   # SPY over the same days, when the report (scripts/profit_factor_report.py) has this file
        rep = _load(csv.parent / "profit_factor_report.json") or {}
        ent = (rep.get("regrade") or {}).get(csv.stem) if isinstance(rep.get("regrade"), dict) else None
        blk = ((ent.get("recent") or ent.get("full")) if isinstance(ent, dict) else None) or {}
        spy = blk.get("spy") if isinstance(blk.get("spy"), dict) else {}
        out["spy_daily"], out["spy_monthly"] = _num(spy.get("pf_daily")), _num(spy.get("pf_monthly"))
        out["spy_window"] = (ent or {}).get("window_used") if isinstance(ent, dict) else None
    if len(_PF_CACHE) > 600:
        _PF_CACHE.clear()
    _PF_CACHE[key] = out
    return out


PROFIT_X_LINES = {"realistic": 1.10, "stretch": 1.2}      # Toluwani: realistic 10%/mo (Dec 7 2026 7:01 PM ET, was 1.015): "profit x" a month; not PF and never a pass rule


def profit_x(avg_month: float | None, cagr: float | None) -> dict | None:
    """Growth multiple: a month = 1 + the average monthly return since 2020 (from the stored series), else the yearly
    return compounded down to a month; a year = 1 + the yearly return. None when neither is stored ("not in data")."""
    if avg_month is None and cagr is None:
        return None
    m = 1 + avg_month if avg_month is not None else (1 + cagr) ** (1 / 12)
    return {"monthly": round(m, 4), "yearly": _num(1 + cagr, 3) if cagr is not None else None,
            "basis": "average month since 2020" if avg_month is not None else "yearly return, compounded to a month",
            "meets_realistic": m >= PROFIT_X_LINES["realistic"], "meets_stretch": m >= PROFIT_X_LINES["stretch"]}


KEEP_FLOOR = 1.0     # Toluwani, Dec 4 2026: the floor for keeping a new book on paper (1.0 at first, 1.1 from 12:47 AM ET, back to 1.0 at 1:27 AM ET); 1.2 is the goal, not a ceiling
KEPT_UNDER = {"blend_flow_long": 1.0, "tlt_month_end": 1.0, "rebal_flow_ls": 1.0}     # the floor in force when each was kept
# kept paper books (scripts/paper_track.py): id -> (name, what it does in plain words, back-test file, key path, csv prefix)
KEPT = [("blend_v6", "Five-book mix", "SPY, the two month-end books below, and two stock long-short books (weekly reversal and monthly momentum, "
         "each measured after taking out the sector's move).", "stock_batch6", ("blends", "blend_v6"), "stock6"),
        ("blend_flow_long", "Month-end flow mix", "SPY, plus Treasuries held for the last 5 trading days of each month, plus a month-end "
         "rebalancing trade that buys whichever of stocks or bonds lagged that month.", "flow_batch5", ("blends", "blend_flow_long"), "flow5"),
        ("tlt_month_end", "Treasuries at month end", "Holds long-term Treasuries (TLT) for the last 5 trading days of each month, cash otherwise.",
         "etf_batch3", ("books", "tlt_month_end"), "etf3"),
        ("rebal_flow_ls", "Month-end rebalancing trade", "Late each month, buys whichever of SPY or TLT lagged and sells the other, for 5 days.",
         "flow_batch5", ("books", "rebal_flow_ls"), "flow5")]


REALISTIC_KEEP = 0.47      # share of back-tested Sharpe expected to survive live: the outlook's calibration on our own
                           # out-of-sample record (research/outlook/oos_record.json, prior + 3 records: 0.466 +/- 0.19)


def _paths(r, rng_seed: int, paths: int, block: int, days: int):
    import numpy as np
    rng = np.random.default_rng(rng_seed)
    starts = rng.integers(0, len(r) - block, size=(paths, days // block))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(paths, -1)
    g = np.cumprod(1 + r[idx], axis=1)[:, block - 1::block]
    return np.concatenate([np.ones((paths, 1)), g], axis=1)


def fan_extras(r_book, r_spy=None, paths: int = 2000, block: int = 21, days: int = 252, seed: int = 7) -> dict:
    """Beside the fan: a "realistic" middle path, from the same resampled days with the excess return over T-bills cut to
    REALISTIC_KEEP of itself (risk unchanged, so the Sharpe keeps that share), and SPY's own middle path and 90% band from
    its daily returns over the same days. Estimates from the past, not forecasts."""
    import numpy as np
    r = np.asarray(r_book, dtype=float)
    rf = 0.035 / 252
    real = r - (1 - REALISTIC_KEEP) * (float(r.mean()) - rf)          # same day-to-day swings, a smaller average gain
    out = {"realistic_p50": [round(float(v), 4) for v in np.percentile(_paths(real, seed, paths, block, days), 50, axis=0)],
           "realistic_keep": REALISTIC_KEEP}
    if r_spy is not None and len(r_spy) >= 500:
        g = _paths(np.asarray(r_spy, dtype=float), seed + 1, paths, block, days)
        out.update({f"spy_p{k}": [round(float(v), 4) for v in np.percentile(g, k, axis=0)] for k in (5, 50, 95)})
    return out


def fan(csv: Path, paths: int = 2000, block: int = 21, days: int = 252, seed: int = 7) -> dict | None:
    """Monte Carlo fan for one year ahead: ``paths`` one-year paths drawn from the book's own back-test days in blocks
    of ``block`` sessions. Growth of 1 at each month, as percentiles. An estimate from the past, not a forecast."""
    if not csv.exists():
        return None
    try:
        import numpy as np
        import pandas as pd
        r = pd.read_csv(csv, index_col=0, parse_dates=True)["ret"].dropna().to_numpy()
    except Exception:
        return None
    if len(r) < 500:
        return None
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, len(r) - block, size=(paths, days // block))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(paths, -1)
    g = np.cumprod(1 + r[idx], axis=1)[:, block - 1::block]                     # growth at each month end
    g = np.concatenate([np.ones((paths, 1)), g], axis=1)
    q = {f"p{k}": [round(float(v), 4) for v in np.percentile(g, k, axis=0)] for k in (5, 25, 50, 75, 95)}
    return {**q, "months": g.shape[1] - 1, "paths": paths, "block_days": block, "from_days": int(len(r)),
            "losing_year": round(float((g[:, -1] < 1).mean()), 3)}


def holdout_row(books: Path) -> dict:
    """The one holdout run for blend_v6 as its script stored it, or that it has not run."""
    h = _load(books / "holdout_v6.json")
    if h is None:
        return {"ran": False, "verdict": "not run yet"}
    hs, spy = h.get("holdout") or {}, h.get("spy_holdout") or {}
    return {"ran": True, "verdict": h.get("verdict"), "sharpe": _num(hs.get("sharpe")), "max_dd": _num(hs.get("max_dd"), 4),
            "from": hs.get("from"), "to": hs.get("to"), "spy_sharpe": _num(spy.get("sharpe")), "checks": h.get("checks")}


# what the one holdout look (blend_v6, 2025-07 on) already showed about the other kept books: they were inside it as parts
SEEN_PARTS = {"tlt_month_end": ("tlt_month_end",), "rebal_flow_ls": ("rebal_flow_ls",), "blend_flow_long": ("tlt_month_end", "rebal_flow_ls")}
SEEN_LABEL = {"tlt_month_end": "Kept on paper. Seen in the final exam as a part of the five-book mix. No orders are placed.",
              "rebal_flow_ls": "Kept on paper. Seen in the final exam as a part of the five-book mix. No orders are placed.",
              "blend_flow_long": "Kept on paper. Not examined as a mix, but two of its three parts were seen in the final exam. No orders are placed."}


# Toluwani, Dec 4 2026 11:20 AM ET: "I also would like to keep this one" (after batch 21 on the clean pool)
V6_LABEL = ("Kept on paper by Toluwani's choice (Dec 4). Passed its back-test bars on the first run; on the clean stock pool its t of 3.61 "
            "is just under today's bar of 3.65. It failed its one final exam on unseen data. No orders are placed.")


def seen_in_holdout(books: Path, bid: str) -> dict | None:
    """For a kept book that sat inside the blend_v6 holdout look as a part (or is built from such parts): each part's
    Sharpe in that look beside SPY's, as the holdout script stored them. Shown, never used to pick or size anything."""
    if bid not in SEEN_PARTS:
        return None
    h = _load(books / "holdout_v6.json")
    if h is None:
        return {"ran": False, "parts": {p_: None for p_ in SEEN_PARTS[bid]}}
    ph = h.get("parts_sharpe_holdout") if isinstance(h.get("parts_sharpe_holdout"), dict) else {}
    hs = h.get("holdout") or {}
    return {"ran": True, "own": bid in SEEN_PARTS[bid], "parts": {p_: _num(ph.get(p_)) for p_ in SEEN_PARTS[bid]},
            "spy_sharpe": _num((h.get("spy_holdout") or {}).get("sharpe")), "from": hs.get("from"), "to": hs.get("to"),
            "words": "Seen once, inside the five-book mix's final exam. About 17 months: a warning, not proof either way."}


WATCH_NAMES = {"blend_v6_clean": "Five-part mix, real companies", "resid_rev_weekly_x_clean": "Stock reversal, real companies",
               "resid_mom_monthly_x_clean": "Stock momentum, real companies", "resid_rev_weekly_x": "Stock reversal", "resid_mom_monthly_x": "Stock momentum",
               "bond_me_ief_lqd": "Bond month-end (IEF + LQD)", "cyc_def_spy": "Sector-led SPY timing (watch)", "late_filer20_short": "Short late filers (20 days)", "blend_v23": "Kept mix + late-filer short",
               "unreg_sale20_short": "Short private share sales (20 days)", "dilution20_short": "Short share dilution (20 days)",
               "blend_v24": "Kept mix + late-filer and dilution shorts",
               "blend_v25a": "Kept mix + late-filer and share-sale shorts (hindsight, unverified)"}


def kept_books(data_dir: Path) -> list[dict]:
    """Books Toluwani chose to keep on paper. Each row: the back-test that earned it, the forward paper record since
    tracking began, the next trade window, a growth curve and a one-year Monte Carlo fan. Missing parts read None."""
    books, paper, out = Path(data_dir) / "research" / "books", Path(data_dir) / "research" / "paper", []
    for bid, name, words, stem, path, pre in KEPT:
        rec, res = _load(paper / f"{bid}.json"), _load(books / f"{stem}.json") or {}
        bt = res
        for k in path:
            bt = (bt or {}).get(k) if isinstance(bt, dict) else None
        bt = bt if isinstance(bt, dict) else {}
        csv = next((c for c in (books / f"{pre}_{bid}.csv", books / f"{pre}_book_{bid}.csv") if c.exists()), books / f"{pre}_{bid}.csv")
        win = next((w for w in ((rec or {}).get("windows") or []) if isinstance(w, dict) and w.get("status") != "done"), None)
        sh = _num(bt.get("sharpe"))
        out.append({"id": bid, "name": name, "words": words, "label": SEEN_LABEL.get(bid, "Kept on paper. No orders are placed.") if bid != "blend_v6" else
                    V6_LABEL, "holdout": holdout_row(books) if bid == "blend_v6" else None,
                    "backtest": {"sharpe": sh, "cagr": _num(bt.get("cagr"), 4), "max_dd": _num(bt.get("max_dd"), 4), "from": bt.get("from"),
                                 "halves_sharpe": bt.get("halves_sharpe"), "t": _num(bt.get("t"), 2), "verdict": bt.get("verdict"),
                                 "spy_same_window": _num(bt.get("spy_same_window") if bt.get("spy_same_window") is not None else res.get("spy_same_window")), "above_floor": None if sh is None else sh >= KEEP_FLOOR,
                                 "kept_under_floor": KEPT_UNDER.get(bid, KEEP_FLOOR),
                                 "gap_to_goal": None if sh is None else _num(sh - GOAL_SHARPE)},
                    "paper": None if rec is None else {k: rec.get(k) for k in ("track_from", "as_of", "sessions", "total_return", "sharpe_so_far",
                                                                                 "sharpe_std_error", "max_drawdown", "status", "flags")},
                    "next_window": win, "curve": growth_curve(csv), "fan": fan(csv), "pf": profit_factor(csv), "seen_in_holdout": seen_in_holdout(books, bid), "orders": paper_account(paper / f"orders_{bid}.json")})
    known = {k[0] for k in KEPT}
    for f in sorted(paper.glob("*.json")) if paper.exists() else []:     # every other book the tracker follows: a watch row, built from its record
        rec = _load(f)
        if f.stem in known or f.stem.startswith(("orders_", "holdings_")) or not isinstance(rec, dict) or "track_from" not in rec:
            continue
        sh = _num(rec.get("backtest_10y_sharpe"))
        out.append({"id": f.stem, "name": WATCH_NAMES.get(f.stem, f.stem.replace("_", " ")), "words": str(rec.get("words") or rec.get("backtest_note") or "A book the paper tracker follows."),
                    "label": f"{rec.get('tier') or 'Watched on paper'}. {rec.get('holdout') or 'Not examined on unseen data.'} No orders are placed.", "holdout": None,
                    "backtest": {"sharpe": sh, "cagr": None, "max_dd": None, "from": None, "halves_sharpe": None, "t": None, "verdict": None, "spy_same_window": None,
                                 "above_floor": None if sh is None else sh >= KEEP_FLOOR, "kept_under_floor": KEEP_FLOOR, "gap_to_goal": None if sh is None else _num(sh - GOAL_SHARPE)},
                    "paper": {k: rec.get(k) for k in ("track_from", "as_of", "sessions", "total_return", "sharpe_so_far", "sharpe_std_error", "max_drawdown", "status", "flags")},
                    "next_window": None, "curve": None, "fan": None, "seen_in_holdout": None, "watch": True,
                    "pf": profit_factor(next(iter(sorted(books.glob(f"*_{f.stem}.csv"), reverse=True)), None)) if re.fullmatch(r"[\w.-]+", f.stem) else None, "orders": paper_account(paper / f"orders_{f.stem}.json")})
    return out


def paper_account(path: Path, last: int = 12) -> dict | None:
    """The internal paper account scripts/paper_orders.py keeps for a kept book: value, positions and the latest orders.
    Nothing here was sent to a broker. None when the file is missing or was not written by that script."""
    o = _load(path)
    if o is None:                                                      # no order book: the account that follows the tracked return, if any
        from . import paper_live as PL
        o = PL.follow_account(path.parent, path.stem[len("orders_"):])
    if not isinstance(o, dict) or o.get("sent_to_broker") is not False or not isinstance(o.get("orders"), list):
        return None
    return {**{k: o.get(k) for k in ("as_of", "track_from", "start_equity", "equity", "pnl", "total_return", "cash", "positions", "min_order_pct", "note", "log", "loss_test", "flags", "kind", "tier")},
            "n_orders": len(o["orders"]), "orders": o["orders"][-last:][::-1], "sent_to_broker": False}


def paper_plan(data_dir: Path) -> list[dict]:
    """The kept books' month-end windows that are upcoming or in progress, as plain rows for the Signals page.
    Paper only; the rebalancing side is unknown until its signal close and reads "not set yet" until then."""
    rec = _load(Path(data_dir) / "research" / "paper" / "tlt_month_end.json") or _load(Path(data_dir) / "research" / "paper" / "rebal_flow_ls.json") or {}
    out = []
    for w in rec.get("windows") or []:
        if not isinstance(w, dict) or w.get("status") == "done":
            continue
        base = {"month": w.get("month"), "signal_close": w.get("signal_close"), "entry_close": w.get("entry_close"), "exit_close": w.get("exit_close"),
                "status": w.get("status"), "label": "paper only, not tested on the holdout"}
        out.append({**base, "book": "Treasuries at month end", "trade": "Buy TLT"})
        out.append({**base, "book": "Month-end rebalancing trade", "trade": w.get("rebal_flow_side") or "not set yet"})
    return out


def lab_status(data_dir: Path) -> dict:
    """The edge-search ledger: batches run, variants passing, trials counted there (the total is kept in docs/29)."""
    led = _load(Path(data_dir) / "research_bot" / "search" / "ledger.json") or {}
    batches = []
    for k, b in sorted((led.get("batches") or {}).items(), key=lambda kv: str(kv[0])):
        rows = b.get("rows") or []
        best = max(rows, key=lambda r: (r.get("passed") or 0, r.get("mean_r") or -9), default=None)
        batches.append({"batch": k, "variants": len(rows), "passing": [r["variant"] for r in rows if r.get("passed") == r.get("of")],
                        "rows": [{x: r.get(x) for x in ("variant", "passed", "of", "mean_r", "t", "signals", "filled", "trades")} for r in rows],
                        "best": None if best is None else {x: best.get(x) for x in ("variant", "passed", "of", "mean_r", "t", "trades")}})
    return {"batches": batches, "ledger_trials": len(led.get("trials") or []), "holdout_used": sorted((led.get("holdout_used") or {}).keys())}


def paper_today(tracker, style: str, today: str) -> dict:
    """Paper signals of one style dated today, and the R of those that closed today (after costs)."""
    ids = [(s["id"], s["version"]) for s in tracker.strategies() if (s.get("style") or "") == style]
    sig = closed = 0
    r_sum = 0.0
    for sid, ver in ids:
        rows = tracker.q("SELECT s.ts, f.real_exit_ts, f.real_r FROM signal s LEFT JOIN paper_fill f ON f.signal_id = s.id "
                         "WHERE s.owner_kind='strategy' AND s.owner_id=? AND s.owner_version=?", (sid, ver))
        for r in rows:
            if str(r["ts"])[:10] == today:
                sig += 1
            if r.get("real_exit_ts") and str(r["real_exit_ts"])[:10] == today and r.get("real_r") is not None:
                closed += 1
                r_sum += float(r["real_r"])
    return {"day": today, "signals": sig, "closed": closed, "r": round(r_sum, 3) if closed else None}


def desk_tests(data_dir: Path, desk: str) -> list[dict]:
    """Registered batches whose result file names this desk ("desk": "day"): one row per book, as its script stored it.
    Read-only. A tier other than "passes" is not a pass."""
    books, out = Path(data_dir) / "research" / "books", []
    for f in sorted(books.glob("*.json")) if books.exists() else []:
        d = _load(f)
        if not isinstance(d, dict) or d.get("desk") != desk or not isinstance(d.get("results"), dict):
            continue
        for name, v in d["results"].items():
            if not isinstance(v, dict):
                continue
            out.append({"batch": str(d.get("batch") or f.stem), "name": str(name), "from": v.get("from"),
                        "recent_wf_sharpe": _num(v.get("recent_wf_sharpe")), "spy_recent_sharpe": _num(v.get("spy_recent_sharpe")),
                        "recent_cagr": _num(v.get("recent_cagr"), 4), "spy_recent_cagr": _num(v.get("spy_recent_cagr"), 4),
                        "full_wf_sharpe": _num(v.get("full_wf_sharpe")), "max_dd": _num(v.get("full_max_dd"), 4),
                        "alpha_t": _num(v.get("alpha_t"), 2), "t_bar": _num(d.get("ledger_t_bar"), 2),
                        "tier": v.get("tier_v32") if isinstance(v.get("tier_v32"), str) else v.get("tier") if isinstance(v.get("tier"), str) else None,
                        "cost_text": v.get("cost_text") if isinstance(v.get("cost_text"), str) else None,
                        "pf": profit_factor(books / f"{f.stem}_{name}.csv") if re.fullmatch(r"[\w.-]+", str(name)) else None,
                        "trials_after": d.get("trials_after") if isinstance(d.get("trials_after"), int) else None})
    return sorted(out, key=lambda r: -(r["recent_wf_sharpe"] if r["recent_wf_sharpe"] is not None else -9))


HOW = {
    "swing": ["The Swing desk is for strategies that hold positions for days to weeks, such as shorting a stock for 20 sessions after a filing or holding Treasuries over month end.",
              "Every strategy starts as a written rule that is registered before it runs, so nobody can adjust it after seeing the result.",
              "The Lab back-tests the rule after trading costs and grades it: Sharpe of 1.2 or better since 2020, a monthly profit factor of 2.0 or better, ahead of SPY, a worst drop within 20%, and evidence strong enough for the number of ideas tried.",
              "A strategy that looks good goes on paper: each night after the close it is marked with that day's prices in a $100,000 pretend account, beside SPY over the same days.",
              "Nothing is armed, and no order is placed, until a strategy has passed every bar and two to three clean months on paper."],
    "day": ["The Day desk is for strategies that open and close inside one trading day, so nothing is held overnight.",
            "Every strategy starts as a written rule that is registered before it runs, so nobody can adjust it after seeing the result.",
            "The Lab back-tests the rule on intraday prices after trading costs, which matter most here because day trades are small and frequent, and grades it against the same bars as every other strategy.",
            "A strategy that looks good goes on paper: its signals are recorded during the day and its $100,000 pretend account is marked each night, beside SPY over the same days.",
            "Nothing is armed, and no order is placed, until a strategy has passed every bar and two to three clean months on paper."]}
WORDS = {"On paper": "A pretend $100,000 account that follows the strategy's rules with real prices. No order is placed.",
         "Armed": "Allowed to act on its signals. Nothing is armed until a strategy passes every bar and its paper months.",
         "Bar": "A test a strategy must pass, written down before it ran: for example Sharpe 1.2 or a worst drop within 20%.",
         "Book": "One strategy's portfolio: what it would hold and how its value moved.",
         "Mix": "Several strategies run together as one portfolio.",
         "Hindsight": "A part was chosen after its result was already known, so the pass counts for less until paper trading agrees.",
         "Kill switch": "One switch that stops every paper order at once.",
         "Sharpe": "Return above cash for each unit of risk. SPY is about 0.5 to 0.7 over long periods; the goal here is 1.2.",
         "Profit factor": "What the winning months made divided by what the losing months lost. Above 1.0 it made more than it lost."}


def _pc(x) -> str:
    return "not in data" if x is None else f"{x * 100:+.2f}%"


def board(data_dir: Path, desk: str, lab_view: dict, paper_view: dict, day_files: set, kept: list | None = None) -> dict:
    """What a desk page leads with: the Lab's own results of this style (cards are drawn from the Lab's data by id), the
    paper accounts of this style against SPY, one plain status line with a light, and what happens next. It reads what
    the Lab and the paper tracker already computed and applies no rule of its own. Futures are on the Lab's Futures tab."""
    tests = [t for t in lab_view["tests"] if t.get("asset") != "futures" and (t.get("file") in day_files) == (desk == "day")]
    style = {t["card"]["paper_id"]: ("day" if t.get("file") in day_files else "swing") for t in lab_view["tests"] if t.get("asset") != "futures"}
    shown = [t for t in tests if not t["card"]["hidden"]]
    ids = {g: [t["id"] for t in shown if t["card"]["group"] == g] for g in ("proven", "hindsight", "promising", "failed")}
    ids["paper"] = [t["id"] for t in shown if t["card"]["paper_status"] != "none"]
    paper = []
    for b in paper_view.get("books") or []:
        if style.get(b["id"], "swing") != desk or b.get("waiting"):      # listed on the paper page until its first run
            continue
        c = b.get("curve") or []
        paper.append({**{k: b.get(k) for k in ("id", "name", "where", "track_from", "as_of", "sessions", "equity", "total_return", "spy_return", "vs_spy", "curve", "spy_curve")},
                      "stopped": bool(b.get("stopped")), "last_day_change": round(c[-1][1] / c[-2][1] - 1, 5) if len(c) > 1 and c[-2][1] else None})
    live = [b for b in paper if not b["stopped"]]
    ahead = [b for b in live if b["vs_spy"] is not None and b["vs_spy"] > 0]
    best = max((b for b in live if b["total_return"] is not None), key=lambda b: b["total_return"], default=None)
    counts = {**{g: len(v) for g, v in ids.items()}, "tested": len(shown), "paper_accounts": len(paper), "paper_ahead_of_spy": len(ahead)}
    n = len(live)
    tally = (f"Of {counts['tested']} {desk} results in the Lab: {counts['proven']} proven, {counts['hindsight']} passed with a hindsight warning, "
             f"{counts['promising']} promising, {counts['failed']} failed.")
    if best is None:
        light, line = "none", (f"Nothing is on paper on this desk yet. {tally}" if counts["tested"] else "Nothing has been tested or put on paper on this desk yet.")
    else:
        light = "pass" if ahead else "watch"
        line = (f"{n} paper account{'' if n == 1 else 's'} running, {len(ahead)} ahead of SPY. Best so far: {best['name']} at {_pc(best['total_return'])} "
                f"against SPY {_pc(best['spy_return'])} over {best['sessions']} session{'' if best['sessions'] == 1 else 's'}. Not armed: no order is placed. {tally}")
    nxt = ["Every weekday at 5:15 PM ET the paper accounts are marked with that day's closing prices."]
    plan = (paper_view.get("alpaca") or {}).get("plan") if desk == "swing" else None
    if plan and plan.get("trade_close"):
        nxt.append(f"Alpaca paper plan: decided on the {plan.get('decided_on_close') or 'not in data'} close, trades at the {plan['trade_close']} close"
                   f" ({len(plan.get('orders') or [])} order{'' if len(plan.get('orders') or []) == 1 else 's'} planned; {(paper_view.get('alpaca') or {}).get('words') or 'mode not in data'}).")
    w = next((k["next_window"] for k in (kept or []) if k.get("next_window")), None) if desk == "swing" else None
    if w:
        nxt.append(f"Month-end books, next window ({w.get('month') or 'not in data'}): signal at the {w.get('signal_close') or 'not in data'} close, "
                   f"in at the {w.get('entry_close') or 'not in data'} close, out at the {w.get('exit_close') or 'not in data'} close.")
    if desk == "day":
        nxt.append("When a day strategy's watcher is switched on, it checks prices during market hours (9:30 AM to 4:00 PM ET) and every trade is closed by the end of the session.")
    short = len(paper) and min(b["sessions"] or 0 for b in paper) < 40
    return {"how": HOW[desk], "words": WORDS, "ids": ids, "counts": counts, "paper": paper, "light": light, "line": line, "next": nxt,
            "caution": "A paper record of a few weeks says almost nothing yet; two to three months is the bar." if short else None}


def desks(data_dir: Path, tracker, now: datetime | None = None) -> dict:
    today = (now or datetime.now(NY)).astimezone(NY).date().isoformat()
    strat = [{"id": s["id"], "version": s["version"], "name": s["name"], "style": s.get("style"), "status": s["status"]}
             for s in tracker.strategies()]
    books = book_rows(data_dir)
    lab = lab_status(data_dir)
    out = {"label": "Research, not a signal. Research, not advice.", "goal_sharpe": GOAL_SHARPE, "keep_floor": KEEP_FLOOR, "lab": lab,
           "kept": kept_books(data_dir)}
    for desk in ("day", "swing"):
        mine = [s for s in strat if s["style"] == desk]
        approved = [s for s in mine if s["status"] not in ("research", "retired")]
        passing = [f"{b['name']}: {a}" for b in books if b["desk"] == desk for a in b["passing"]]
        if desk == "day":
            passing += [v for b in lab["batches"] for v in b["passing"]]
        armed = bool(approved)
        out[desk] = {"strategies": mine, "paper_today": paper_today(tracker, desk, today),
                     "books": [b for b in books if b["desk"] == desk], "passing_tests": passing, "tests": desk_tests(data_dir, desk),
                     "armed": armed, "loss_limit": None, "kill_switch": "not armed" if not armed else "off",
                     "state": ("A strategy is past research: check its tracker." if armed else
                               "No strategy has passed every bar and its paper weeks, so this desk only watches and records.")}
    from . import lab as LB                               # here, not at the top: lab.py imports this module
    from . import paper_desk as PD
    books_dir = Path(data_dir) / "research" / "books"
    day_files = {f.stem for f in (sorted(books_dir.glob("*.json")) if books_dir.exists() else []) if isinstance(_load(f), dict) and _load(f).get("desk") == "day"}
    lv, pv = LB.view(Path(data_dir)), PD.view(Path(data_dir))
    for desk in ("day", "swing"):
        out[desk]["board"] = board(Path(data_dir), desk, lv, pv, day_files, out["kept"])
    return out


def book_signals(tracker, today: str, days: int = 7, skip: tuple = ("signals_log",), limit: int = 200) -> list[dict]:
    """Paper signals the bots' strategies made in the last ``days`` days, newest first, for the Signals page. Each
    row names its book and carries the strategy's status, so a research strategy reads as untested."""
    from datetime import date, timedelta
    since = (date.fromisoformat(today) - timedelta(days=days)).isoformat()
    out = []
    for s in tracker.strategies():
        if s["id"] in skip:
            continue
        rows = tracker.q("SELECT ts, symbol, side, price, stop, target, max_bars, session_exit, reason FROM signal WHERE owner_kind='strategy' AND owner_id=? "
                         "AND owner_version=? AND substr(ts, 1, 10) >= ? AND substr(ts, 1, 10) <= ?", (s["id"], s["version"], since, today))
        for r in rows:
            out.append({"ts": r["ts"], "day": str(r["ts"])[:10], "symbol": r["symbol"], "side": r["side"], "price": r["price"],
                        "stop": r["stop"], "target": r["target"], "why": r["reason"],
                        "time_limit": ("out by the session's close" if r.get("session_exit") else
                                       f"{r['max_bars']} bars" if r.get("max_bars") else None), "book": s["name"], "book_id": s["id"],
                        "version": s["version"], "desk": s.get("style"), "status": s["status"],
                        "untested": s["status"] in ("research", "retired")})
    out.sort(key=lambda r: str(r["ts"]), reverse=True)
    return out[:limit]
