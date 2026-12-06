"""The paper trading tracker on the Lab page: which books are on paper, which of them are mirrored to the Alpaca PAPER
account, what Alpaca was sent and holds, and how each account is doing against SPY on the same days.

Read-only. It reads the files the nightly paper scripts already write under <data>/research/paper
(scripts/paper_track.py, scripts/paper_orders.py, scripts/paper_alpaca.py) and SPY's closes from the local bar store,
opened read-only. Nothing is decided, ordered or written here. Research, not a signal. Research, not advice.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import paper_live as PL

ALPACA_BOOKS = ("tlt_month_end", "rebal_flow_ls", "blend_flow_long")    # scripts/paper_alpaca.py mirrors these three only
PLAIN = {"tlt_month_end": "Bonds at month end", "rebal_flow_ls": "Pension rebalancing flow", "blend_flow_long": "Flow mix (SPY + the two above)",
         "bond_me_ief_lqd": "Bond month end (IEF, LQD)", "late_filer20_short": "Late filer short", "unreg_sale20_short": "Share-sale short",
         "dilution20_short": "Dilution short", "blend_v23": "Blend v23", "blend_v24": "Blend v24", "blend_v25a": "Blend v25a",
         "blend_v6": "Blend v6", "blend_v6_clean": "Blend v6 (clean)", "resid_rev_weekly_x": "Weekly reversal (stocks)",
         "resid_mom_monthly_x": "Monthly momentum (stocks)"}
NOTE = ("Every account starts at $100,000 of paper money. Internal accounts fill at the close inside DAISY. The three Alpaca books also "
        "go to Alpaca's paper account (paper money, never real) once sending is switched on; until then Alpaca shows a dry-run plan. "
        "SPY is the same days held from the same start.")


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def _jsonl(p: Path) -> list[dict]:
    out = []
    try:
        for line in p.read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict):
                out.append(r)
    except OSError:
        pass
    return out


def spy_closes(data_dir: Path, start: str) -> dict[str, float]:
    """SPY's closes from the local bar store from ``start`` on, read-only; {} when there is no store."""
    db = Path(data_dir) / "stocks.sqlite3"
    if not db.exists():
        return {}
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5.0)
        try:
            rows = con.execute("SELECT day, close FROM bars WHERE symbol='SPY' AND day >= ? AND close IS NOT NULL ORDER BY day",
                               (start,)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return {}
    return {str(d)[:10]: float(c) for d, c in rows}


def _vs_spy(curve: list, spy: dict[str, float]) -> tuple[list, float | None]:
    """SPY's growth of the same $ start over the same days, anchored on the close before the first tracked day."""
    if not curve or not spy:
        return [], None
    days = sorted(spy)
    first = curve[0][0]
    before = [d for d in days if d < first]
    base_day = before[-1] if before else None
    start_eq = 100_000.0
    if base_day is None:
        return [], None
    base, out = spy[base_day], []
    for d, _ in curve:
        if d in spy:
            out.append([d, round(start_eq * spy[d] / base, 2)])
    if len(out) < len(curve):            # a day without a SPY close: no comparison rather than a wrong one
        return out, None
    return out, round(out[-1][1] / start_eq - 1, 5)


def alpaca(paper: Path) -> dict:
    plan = _load(paper / "alpaca_plan.json")
    live_slices, dry_slices = _load(paper / "alpaca_slices.json"), _load(paper / "alpaca_slices_dry.json")
    sent = _jsonl(paper / "alpaca_sent.jsonl")
    recon = _load(paper / "alpaca_reconcile.json")
    stop = (paper / "ALPACA_STOP").exists()
    mode = ("stopped" if stop else "sending" if (sent or live_slices) else "dry run" if plan else "not started")
    words = {"stopped": "Stopped: the kill switch file is on the server, so nothing is sent.",
             "sending": "Sending: the three books' close orders go to Alpaca's paper account (paper money).",
             "dry run": "Dry run: the plan below is what would be sent. Nothing has gone to Alpaca yet.",
             "not started": "Not started: no Alpaca plan has been written on this server yet."}[mode]
    slices = live_slices if live_slices else dry_slices or {}
    return {"mode": mode, "words": words, "books": list(ALPACA_BOOKS),
            "plan": {k: (plan or {}).get(k) for k in ("decided_on_close", "trade_close", "for_session", "scale", "orders", "flags", "books", "held_now")} if plan else None,
            "slices": slices, "slices_are": "sent" if live_slices else "dry run" if dry_slices else None,
            "sent": sent[-30:][::-1], "n_sent": len(sent), "reconcile": recon}


def view(data_dir: Path) -> dict:
    data_dir = Path(data_dir).expanduser()
    paper = data_dir / "research" / "paper"
    accts = PL.accounts(data_dir)
    starts = [a["curve"][0][0] for a in accts.values() if a.get("curve")]
    spy = spy_closes(data_dir, min(starts) if starts else "2026-11-01") if starts else {}
    if spy and starts:                                   # one close before the first tracked day for the anchor
        spy = {**spy_closes(data_dir, _day_before(min(starts))), **spy}
    al = alpaca(paper)
    books = []
    for bid, a in accts.items():
        curve = a.get("curve") or []
        spy_curve, spy_ret = _vs_spy(curve, spy)
        on_alpaca = bid in ALPACA_BOOKS
        books.append({
            "id": bid, "name": PLAIN.get(bid, bid.replace("_", " ")),
            "where": ("Alpaca paper" if al["mode"] == "sending" else "Alpaca paper (dry run)") if on_alpaca else "Inside DAISY only",
            "on_alpaca": on_alpaca, "tier": a.get("tier"), "as_of": a.get("as_of"), "track_from": a.get("track_from"),
            "equity": a.get("equity"), "pnl": a.get("pnl"), "total_return": a.get("total_return"), "sessions": len(curve),
            "spy_return": spy_ret, "vs_spy": None if spy_ret is None or a.get("total_return") is None else round(a["total_return"] - spy_ret, 5),
            "curve": curve, "spy_curve": spy_curve,
            "positions": a.get("positions"), "orders": (a.get("orders") or [])[-8:][::-1], "n_orders": len(a.get("orders") or []),
            "alpaca_slice": (al["slices"] or {}).get(bid) if on_alpaca else None,
            "alpaca_plan": ((al["plan"] or {}).get("books") or {}).get(bid) if on_alpaca and al["plan"] else None,
            "flags": a.get("flags") or []})
    books.sort(key=lambda b: (not b["on_alpaca"], -(b["total_return"] if b["total_return"] is not None else -9)))
    return {"label": "Research, not a signal. Research, not advice.", "note": NOTE, "available": bool(books),
            "why": None if books else "not in data yet: the paper accounts fill in after the next nightly paper run (10:40 PM ET on weekdays)",
            "books": books, "alpaca": al, "spy_in_data": bool(spy)}


def _day_before(day: str) -> str:
    from datetime import date, timedelta
    return (date.fromisoformat(day) - timedelta(days=10)).isoformat()
