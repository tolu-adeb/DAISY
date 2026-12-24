"""Filing shorts at real costs, and copies that hold only stocks Alpaca lists as easy to borrow (Toluwani's yes, Dec 23 2026).

Runs at the end of the nightly paper_track run. For each 1x filing short it replays the weights in the decision log
(decided_<book>_<session>.json) three ways over the same sessions:
  assumed     10 bps a side and 5% a year to borrow, as the books' own scores charge
  real        the quoted half-spread at each order's close (Alpaca SIP, last 5 minutes) and IBKR's fee that day
  borrowable  real costs, and a stock is shorted only if Alpaca listed it easy to borrow on the evening before the trade.
              Skipped weight stays in cash; a stock already held is kept until the book closes it.
No book, score or rule changes. Rules fixed Dec 23 2026: the borrowable copies count as forward paper from FORWARD_FROM;
earlier sessions are rebuilt. Before cash interest. Positions already open on the first session pay no entry cost.
Writes research/paper/short_real_costs.json; quotes are cached in research/paper/short_quotes.json.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

import trade_score_report as T

BOOKS = ("hungry_union20_short", "hungry_union20_short_smallaud", "formd20_short", "formd_burn20_short", "formd_fastburn20_short",
         "formd_hungry20_short", "late_filer20_short", "unreg_sale20_short", "unreg_burn20_short", "unreg_repeat20_short", "dilution20_short")
FORWARD_FROM = "2026-12-24"
A, SPY_BPS = T.SPEC["assumed"], 0.75


def _before(arch: dict, day: pd.Timestamp, k: int) -> dict:
    """{symbol: value} from the newest archive day before ``day`` that has field k (0 fee, 1 easy to borrow), else the first one."""
    days = [d for d in sorted(arch) if any(v[k] is not None for v in arch[d].values())]
    if not days:
        return {}
    return {s: v[k] for s, v in arch[([d for d in days if d < day] or days[:1])[-1]].items()}


def borrowable(W: pd.DataFrame, trade_close: dict, arch: dict) -> pd.DataFrame:
    """W without the positions whose stock was not easy to borrow when they were opened."""
    out = W.copy()
    easy = {s: _before(arch, trade_close[s], 1) for s in W.index}
    for c in W.columns:
        ok = False
        for i, s in enumerate(W.index):
            if abs(W[c].iat[i]) < 1e-9:
                continue
            if i == 0 or abs(W[c].iat[i - 1]) < 1e-9:       # opened here (or already open when the log starts)
                ok = bool(easy[s].get(c))
            if not ok:
                out.iloc[i, out.columns.get_loc(c)] = 0.0
    return out


def replay(W: pd.DataFrame, trade_close: dict, R: pd.DataFrame, spy: pd.Series, half, fee) -> tuple[pd.Series, float, float]:
    """Daily returns of the hedged short after costs, plus the total spread and borrow cost. half(sym, session), fee(sym, session)."""
    out, spread, borrow, prev = {}, 0.0, 0.0, None
    for s in W.index:
        w = W.loc[s]
        gross = float((w * R.loc[s].reindex(w.index).fillna(0.0)).sum() - w.sum() * spy.get(s, 0.0))
        sp = 0.0
        if prev is not None:
            ch = (w - prev).abs()
            sp = sum(float(x) * half(c, s) for c, x in ch.items() if x > 1e-9) / 1e4 + abs(w.sum() - prev.sum()) * SPY_BPS / 1e4
        bo = sum(-float(x) * (fee(c, s) + A["funding_pa"]) for c, x in w.items() if x < 0) / 252
        out[s], spread, borrow, prev = gross - sp - bo, spread + sp, borrow + bo, w
    return pd.Series(out), spread, borrow


def table(logs: dict, C: pd.DataFrame, spy: pd.Series, quotes: dict, arch: dict) -> list[dict]:
    R, rs, rows = C.pct_change(fill_method=None), spy.pct_change(fill_method=None), []
    for b, (W, tc) in logs.items():
        W = W[W.index.isin(C.index) & W.index.isin(rs.dropna().index)]
        if len(W) < 2:
            continue
        qs = [quotes[k] for s in W.index for c in W.columns if (k := f"{c}|{tc[s].date()}") in quotes and math.isfinite(quotes[k])]
        mid = float(np.median(qs)) if qs else A["bps_side"]
        miss = set()

        def half(c, s):
            x = quotes.get(f"{c}|{tc[s].date()}", float("nan"))
            if math.isfinite(x):
                return x
            miss.add((c, s))
            return mid
        fees = {s: _before(arch, s, 0) for s in W.index}

        def fee(c, s):
            x = fees[s].get(c)
            return A["borrow_pa"] if x is None else x / 100
        flat = replay(W, tc, R, rs, lambda c, s: A["bps_side"], lambda c, s: A["borrow_pa"])
        real = replay(W, tc, R, rs, half, fee)
        B = borrowable(W, tc, arch)
        can = replay(B, tc, R, rs, half, fee)
        tot = lambda r: round(float((1 + r).prod() - 1), 5)      # noqa: E731
        fwd = can[0][can[0].index >= pd.Timestamp(FORWARD_FROM)]
        rows.append({"id": b, "sessions": len(W), "from": str(W.index[0].date()), "as_of": str(W.index[-1].date()),
                     "assumed": tot(flat[0]), "real": tot(real[0]), "borrowable": tot(can[0]),
                     "borrowable_forward": tot(fwd) if len(fwd) else None, "forward_sessions": int(len(fwd)),
                     "spread_cost": round(real[1], 5), "borrow_cost": round(real[2], 5),
                     "borrowable_share": round(float(B.abs().to_numpy().sum() / W.abs().to_numpy().sum()), 3) if W.abs().to_numpy().sum() else None,
                     "quotes_missing": len(miss),
                     "daily": [[str(d.date()), round(float(x), 6), round(float(y), 6), round(float(z), 6)] for d, x, y, z in zip(W.index, flat[0], real[0], can[0])]})
    return rows


def update(s, data: Path, C: pd.DataFrame | None, spy: pd.Series) -> dict:
    """Fetch the quotes not cached yet, then rebuild the table."""
    import httpx
    if C is None or not len(C):
        return {"short_real_costs": "not in data (no pool bars this run)"}
    paper = data / "research" / "paper"
    logs = {b: (W, tc) for b in BOOKS for W, tc in [T.weights(paper, b)] if len(W)}
    cache = paper / "short_quotes.json"
    quotes = json.loads(cache.read_text()) if cache.exists() else {}
    if not quotes and (data / "research" / "trade_score" / "fetch.pkl").exists():      # the Dec 23 report's quotes
        old = pd.read_pickle(data / "research" / "trade_score" / "fetch.pkl")["quotes"]
        quotes = {f"{c}|{d}": float(v) for (c, d), v in old.items() if math.isfinite(v)}
    now, want = pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=16), set()
    for W, tc in logs.values():
        ch = W.diff().abs()
        want |= {(c, tc[x]) for x in W.index[1:] for c in W.columns if ch.at[x, c] > 1e-9}
    early = {"2026-12-24", "2027-11-26"}                     # 1:00 PM closes
    todo = [(c, d, pd.Timestamp(f"{d.date()} {'13' if str(d.date()) in early else '16'}:00", tz=T.NY).tz_convert("UTC")) for c, d in sorted(want) if f"{c}|{d.date()}" not in quotes]
    todo = [x for x in todo if x[2] <= now]
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    got = 0
    with httpx.Client(timeout=60.0) as cl:
        for c, d, end in todo:
            r = T._get(cl, f"https://data.alpaca.markets/v2/stocks/{c}/quotes",
                       {"start": (end - pd.Timedelta(minutes=T.SPEC["quote_minutes"])).isoformat(), "end": end.isoformat(), "limit": 10000, "feed": "sip"}, ah)
            h = T.half_bps(r.json().get("quotes") or []) if r is not None and r.status_code == 200 else float("nan")
            if math.isfinite(h):
                quotes[f"{c}|{d.date()}"], got = round(h, 3), got + 1
    cache.write_text(json.dumps(quotes, separators=(",", ":")))
    arch = T.borrow_days(data)
    rows = table(logs, C, spy, quotes, arch)
    out = {"forward_from": FORWARD_FROM, "borrow_days": len(arch), "rows": rows}
    (paper / "short_real_costs.json").write_text(json.dumps(out, indent=1))
    return {"quotes_new": got, "quotes_not_found": len(todo) - got, "borrow_days": len(arch),
            "books": {r["id"]: {k: r[k] for k in ("sessions", "assumed", "real", "borrowable", "borrowable_share", "quotes_missing")} for r in rows}}
