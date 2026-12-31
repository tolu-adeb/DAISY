"""The paper trading tracker on the Lab page: which books are on paper, which of them are mirrored to the Alpaca PAPER
account, what Alpaca was sent and holds, and how each account is doing against SPY on the same days.

Read-only, except for the stop switch: an admin can stop a book's paper trading (and resume it) from the site, which
appends one line to <data>/research/paper/paper_stops.jsonl. A stopped account keeps its history and its value is
frozen at the last close before the stop; the Alpaca plan sets a stopped book's targets to zero. It reads the files the nightly paper scripts already write under <data>/research/paper
(scripts/paper_track.py, scripts/paper_orders.py, scripts/paper_alpaca.py) and SPY's closes from the local bar store,
opened read-only. Nothing is decided, ordered or written here. Research, not a signal. Research, not advice.
"""
from __future__ import annotations

import json
import math
import re
import statistics
from functools import lru_cache
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import paper_live as PL

ALPACA_BOOKS = ("tlt_month_end", "rebal_flow_ls", "blend_flow_long")    # scripts/paper_alpaca.py mirrors these three only
PLAIN = {"tlt_month_end": "Bonds at month end", "rebal_flow_ls": "Pension rebalancing flow", "blend_flow_long": "Flow mix (SPY + the two above)",
         "bond_me_ief_lqd": "Bond month end (IEF, LQD)", "cyc_def_spy": "Sector-led SPY timing (watch, below the goal)", "late_filer20_short": "Late filer short", "unreg_sale20_short": "Share-sale short",
         "dilution20_short": "Dilution short", "blend_v23": "Blend v23", "blend_v24": "Blend v24", "blend_v25a": "Blend v25a",
         "formd20_short": "Form D short", "blend_v32": "Blend v32", "formd_burn20_short": "Form D short, cash burners (variant, exam passed)", "formd_fastburn20_short": "Form D short, fast cash burners (variant, exam passed)",
         "hungry_union20_short_x15_hfit": "Union short 1.5x, all-history hedge (exam passed)",
         "crowd_guard63_short": "Crowding short with squeeze stand-aside (variant)", "blend_v58": "Blend v58: v32 parts + crowding short (hindsight)",
         "formd_fastburn20_short_x3_hfit": "Fast-burner Form D short 3x, all-history hedge (exam passed)",
         "formd_hungry20_short_x2_hfit": "Hungry Form D short 2x, all-history hedge (exam passed)",
         "hungry_union20_short_x15_pfit": "Union short 1.5x, hedge with warm-up prior (owner veto)", "hungry_union20_short_x2_pfit": "Union short 2x, hedge with warm-up prior (owner veto)",
         "mood_overlay": "Mood-sized blend v25a (Lab approval)",
         "unreg_repeat20_short": "Repeat share-sale short (variant, Lab approval)",
         "unreg_burn20_short": "Share-sale short, cash burners (variant, exam not passed)",
         "formd_hungry20_short": "Form D short, hungry issuers: cash burners or repeat raisers (variant, exam passed)",
         "hungry_union20_short": "Hungry-issuer short: Form D and late filings (exam passed)",
         "hungry_union20_short_x15_bfit": "Hungry-issuer short at 1.5x with beta hedge (kept, owner veto)",
         "hungry_union20_short_x15_ddfit": "Hungry-issuer short at 1.5x with falling-day hedge (owner veto)",
         "formd_fastburn20_short_x3_efit": "Fast-burner Form D short at 3x with falling-month hedge (owner veto)",
         "formd_hungry20_short_x2_efit": "Hungry Form D short at 2x with falling-month hedge (owner veto)",
         "hungry_union20_short_x15_efit": "Hungry-issuer short at 1.5x with all-history hedge (2.02)",
         "hungry_union20_short_x2_efit": "Hungry-issuer short at 2x with all-history hedge (owner veto)",
         "formd_fastburn20_short_x2": "Form D short, fast cash burners, 2x size",
         "blend_v6": "Blend v6", "blend_v6_clean": "Blend v6 (clean)", "resid_rev_weekly_x": "Weekly reversal (stocks)",
         "resid_mom_monthly_x": "Monthly momentum (stocks)", "resid_rev_weekly_x_clean": "Weekly reversal, real companies",
         "resid_mom_monthly_x_clean": "Monthly momentum, real companies",
         "tb_ict": "TB-ICT (on paper by Toluwani's choice; not tested)",
         "tb_validated": "TB-ICT validated signals (forward paper exam)",
         **{f"pitch_{k}": f"Pitch watch book: every {v} buy pitch, 10% each (untested forward paper, not a pass)"
            for k, v in (("trend_pullback", "trend pullback"), ("mean_reversion", "mean reversion"), ("xs_momentum", "12-1 momentum"), ("dual_momentum", "dual momentum"))},
         "fast_sleeve_r05": "Fast sleeve test: NQ 10:30 follow, the day rule and the bot's validated signals, each trade risking 0.5% of the account (untested forward paper, not a pass)",
         "tb_runaway": "The bot's runaway trade ideas (price already past its entry), entered at market when posted, posted stop, all out at Target 1. Untested.",
         "formd_fastburn20_short_x3": "Form D short, fast cash burners, 3x size", "formd_fastburn20_short_x3_bfit": "Form D short, fast burners 3x + rolling-beta hedge",
         "formd_fastburn20_short_x3_dfit": "Form D short, fast burners 3x + down-month hedge (36 months)",
         "hungry_union20_short_x15_dfit": "Hungry-issuer short 1.5x + down-month hedge (36 months)", "hungry_union20_short_x2_dfit": "Hungry-issuer short 2x + down-month hedge (36 months)",
         "mix_v112a": "Mix 112a: hungry short 1.5x + NQ morning rules (hindsight, owner's pick)", "mix_v112b": "Mix 112b: mix 112a + NQ 50-day trend (hindsight, owner's pick)", "mix_v114a": "Mix 114a: hungry short 1.5x + 0.25 NQ morning (hindsight, owner's pick)", "mix_v132a": "Mix 132a: exam-passed union short 1.5x + name-change short (hindsight, soft drop, owner's pick)", "mix_v132b": "Mix 132b: mix 120b + name-change short (hindsight, soft drop, owner's pick)", "hungry_union20_short_smallaud_x2_hfit": "Hungry short, small auditors, 2x hedged (exam passed)", "hungry_union20_short_smallaud_x3_hfit": "Hungry short, small auditors, 3x hedged (soft drop)", "hungry_union20_short_smallaud": "Hungry short, small auditors only (exam passed)", "namechg20_short": "Name-change short (part of mixes 132a/b)", "mix_v120b": "Mix 120b: exam-passed union short 1.5x + 0.25 NQ morning + 0.25 NQ trend (hindsight, owner's pick)", "mix_v154a": "Mix 154a: small-auditor short 2x + 0.25 NQ morning + 0.25 NQ trend (hindsight, owner's pick)", "mix_v154b": "Mix 154b: small-auditor short 3x + 0.25 NQ morning + 0.25 NQ trend (hindsight, soft drop, owner's pick)", "mix_v156a": "Mix 156a: mix 154a + 0.5 name-change short (hindsight, owner's pick)", "mix_v156b": "Mix 156b: mix 154a + 0.75 name-change short (hindsight, owner's pick)", "mix_v158b": "Mix 158b: mix 156a + 0.5 TLT month-end + 0.5 rebalancing flow (hindsight, owner's pick)", "mix_v114b": "Mix 114b: hungry short 1.5x + 0.25 NQ morning + 0.25 NQ trend (hindsight, owner's pick)",
         "noise_lev_long": "Day trade: noise-band breakout (UPRO/TQQQ), day leg of blend v29", "noise_lev_both_short3x": "Day trade, long and short: noise band both sides via UPRO/TQQQ (hindsight, dry-run orders)", "noise_lev_both_short3x_x2": "Day trade, long and short, 2x size (owner veto)", "noise_day4_both": "Day trade, long and short on four 3x ETFs (UPRO/TQQQ/TECL/SOXL; hindsight, dry-run orders)", "noise_day4_both_x2": "Four-ETF day trade at 2x size (hindsight)", "noise_day4_both_x3": "Four-ETF day trade at 3x size (hindsight; just past the drawdown rule)", "noise_lev_both_short3x_x3": "Day trade, long and short, 3x size (owner veto; below the drawdown rule)", "blend_v29": "Blend v29: v25a parts + the day trade (hindsight)",
         "fut_first60_follow": "NQ first-hour follow, 10:30 (passes by owner veto, hindsight; not a pass by the rules)",
         "fut_first30_mix": "NQ 10:00 follow + half NQ held (not a pass)", "fut_rates_calm_long": "NQ long while rates calm (not a pass)",
         "fut_trend_50d": "NQ long above its 50-day average (not a pass)", "fut_trend_50d_es": "ES long above its 50-day average (not a pass)",
         "fut_first30_breakeven": "NQ 10:00 follow, stop to entry (not a pass)", "fut_trend_100d": "NQ long above its 100-day average (not a pass)",
         "fut_first15_follow": "NQ first-15-minute follow, 09:45 (not a pass)",
         "fut_morning_scale_in": "NQ morning move, scale in at 10:30 / 11:30 / 12:00 (hindsight, not a pass)",
         "fut_morning_scale_both": "NQ morning move, scale in and take half off at +0.5% (hindsight, not a pass)",
         "fut_first60_trend_mix": "Half NQ 10:30 follow + half NQ 50-day trend (hindsight, not a pass)",
         "fut_bandbreak_cpr": "NQ morning band break on the CPR side, from the six-indicator handoff (hindsight candidate, not a pass)",
         "fut_bandbreak": "NQ morning band break, no CPR filter, from the six-indicator handoff (hindsight candidate, not a pass)",
         "fut_band_first60_trend_mix": "A third each: NQ band break, NQ 10:30 follow, NQ 50-day trend (kept, hindsight; not a pass at the evidence bar)",
         "fut_yday_band_0700": "NQ long 07:00 to 07:29 the morning after an upside band break (found by scan; not confirmed)",
         "fut_trap_reversal": "NQ failed-breakout reversal at prior-session highs and lows (below the bar; tracked for information only)",
         "fut_trap_context": "The same failed-breakout reversal, New York morning only and no big-release days (below the bar; tracked for information only)"}
# books put on paper outside scripts/paper_track.py (an owner's choice; their own tracker writes the files)
EXTRA_BOOKS = ("mix_v112a", "mix_v112b", "mix_v114a", "mix_v114b", "mix_v120b", "mix_v132a", "mix_v132b", "mix_v154a", "mix_v154b", "mix_v156a", "mix_v156b", "mix_v158b", "tb_ict", "tb_validated", "tb_runaway", "fut_first60_follow", "fut_first30_mix", "fut_rates_calm_long", "fut_trend_50d", "fut_trend_50d_es",
               "fut_first30_breakeven", "fut_trend_100d", "fut_first15_follow", "fut_morning_scale_in", "fut_morning_scale_both", "fut_first60_trend_mix",
               "fut_bandbreak_cpr", "fut_bandbreak", "fut_band_first60_trend_mix", "fut_yday_band_0700", "fut_trap_reversal", "fut_trap_context", "fast_sleeve_r05",
               "pitch_trend_pullback", "pitch_mean_reversion", "pitch_xs_momentum", "pitch_dual_momentum")          # tb_ict: owner veto Dec 7 2026; fut_*: his yes Dec 7 2026, futures rules that beat NQ buy and hold (scripts/paper_fut_first60.py); fut_morning_*: his card Dec 8 2026; fut_first60_trend_mix: his Lab approve Dec 8 2026
NOTE = ("Every account starts at $100,000 of paper money. Internal accounts fill at the close inside DAISY. The three Alpaca books also "
        "go to Alpaca's paper account (paper money, never real) once sending is switched on; until then Alpaca shows a dry-run plan. "
        "SPY is the same days held from the same start.")


def tracked_books() -> list[str]:
    """Every book scripts/paper_track.py puts on paper, read from its source (the names it appends), so a book added
    there shows on the page before its first nightly run. Order kept; the v6 "_clean" copies included."""
    f = Path(__file__).resolve().parents[2] / "scripts" / "paper_track.py"
    try:
        src = f.read_text()
    except OSError:
        return []
    out: list[str] = []
    for m in re.finditer(r"names(?:\.append\(|\s*\+?=\s*\[)([^\n]*)", src):
        out += re.findall(r'"([a-z][a-z0-9_]+)"', m.group(1).split("]")[0] if "[" in m.group(0) else m.group(1))
    for v in set(re.findall(r"names\.append\((\w+)\)", src)):        # books appended from a loop: for en, ... in (("name", ...), ...)
        for m in re.finditer(rf"for {v}\b[^\n]*", src):
            out += re.findall(r'(?:\(\(|\), \()"([a-z][a-z0-9_]+)"', m.group(0))
    v6 = re.search(r"v6_names\s*=\s*\(([^)]*)\)", src)
    if v6:
        out += [f"{x}_clean" for x in re.findall(r'"([a-z][a-z0-9_]+)"', v6.group(1))]
    return list(dict.fromkeys(out + list(EXTRA_BOOKS)))


def _next_run() -> str:
    """When the nightly paper run next goes: 5:15 PM ET on weekdays."""
    now = datetime.now(NY)
    if now.weekday() < 5 and (now.hour, now.minute) < (17, 15):
        return "tonight's paper run (5:15 PM ET)"
    from datetime import timedelta
    d = now + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return f"the paper run on {d.strftime('%A')} at 5:15 PM ET"


SIGNAL_BOOKS = ("tb_validated", "tb_runaway")      # one csv row per signal, scored in R and NQ points (no daily account)


def signal_trades(paper: Path, bid: str) -> list[dict]:
    """The signal books' trade log, newest first, from research/paper/<id>.csv as paper_tb_validated.py writes it."""
    import csv as _csv
    f, out = paper / f"{bid}.csv", []
    if bid not in SIGNAL_BOOKS or not f.exists():
        return out
    fl = lambda x: None if x in (None, "") else float(x)
    with f.open() as fh:
        for r in _csv.DictReader(fh):
            try:
                rn, pn = fl(r.get("r_net")), fl(r.get("pts_net"))
            except ValueError:
                rn = pn = None
            out.append({"book": bid, "day": r.get("day") or str(r.get("ts") or "")[:10], "time": str(r.get("ts") or "")[11:16] or None,
                        "symbol": "NQ front month", "side": "buy" if str(r.get("side")).lower() in ("long", "buy", "1") else "sell short",
                        "shares": None, "price": fl(r.get("entry")), "notional": None,
                        "reason": f"signal posted; stop {r.get('stop') or 'not in data'}, target 1 {r.get('t1') or 'not in data'}; exit {r.get('how') or 'not in data'} at {r.get('exit') or 'not in data'}",
                        "status": (r.get("status") or "") + (f", {rn:+.2f}R" if rn is not None else "") + (f", {pn:+.2f} pts net" if pn is not None else "")
                                  + ("" if str(r.get("after_rule_fixed")).lower() in ("true", "1", "") else " (before the rule was fixed)"),
                        "r_net": rn, "pts_net": pn, "took": r.get("took") or None})
    return out[::-1]


def _waiting(paper: Path, bid: str) -> dict:
    """A book on paper with no account to show yet, and why, in plain words."""
    rec = _load(paper / f"{bid}.json")
    if bid in SIGNAL_BOOKS and isinstance(rec, dict) and isinstance(rec.get("all"), dict):
        a, n = rec["all"], rec.get("signals")
        why = (f"Scored per signal, not as a daily account: {n if n is not None else 'not in data'} signals, {rec.get('scored', 'not in data')} scored. "
               f"All trades: {a.get('trades', 'not in data')}, average {a.get('avg_r_net', 'not in data')}R after costs, win rate {a.get('win_rate', 'not in data')}, "
               f"profit factor {a.get('pf', 'not in data')}.")
        return {**_waiting_base(bid, rec), "waiting": why, "waiting_pill": "per-signal score"}
    if not isinstance(rec, dict):
        why, pill = f"Added to paper. It starts with {_next_run()}.", "starts tonight" if "tonight" in _next_run() else "starts next run"
    elif rec.get("status") == "data fetch failed":
        why, pill = "On paper, but the last nightly run could not fetch its data, so it has no account value yet. It retries at the next run.", "waiting for data"
    else:
        why, pill = f"On paper from {rec.get('track_from') or 'its start'}: its first tracked session is still to come ({_next_run()}).", "first session to come"
    return {**_waiting_base(bid, rec), "waiting": why, "waiting_pill": pill}


def _waiting_base(bid: str, rec) -> dict:
    return {"id": bid, "name": PLAIN.get(bid, bid.replace("_", " ")), "where": "Inside DAISY only", "on_alpaca": False,
            "tier": rec.get("tier") if isinstance(rec, dict) else None, "as_of": None,
            "track_from": rec.get("track_from") if isinstance(rec, dict) else None, "equity": None, "pnl": None, "total_return": None,
            "sessions": 0, "spy_return": None, "vs_spy": None, "curve": [], "spy_curve": [], "positions": None, "orders": [], "n_orders": 0,
            "alpaca_slice": None, "alpaca_plan": None, "flags": [], "stopped": None, "sat_out": []}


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


NY = ZoneInfo("America/New_York")
STOPS = "paper_stops.jsonl"


def _cut_day(at: str) -> str:
    """The last session a stop (or resume) at time ``at`` leaves in: that day's close once it is past 16:00 ET, else the
    day before (an unfinished session never counts)."""
    t = datetime.fromisoformat(at).astimezone(NY)
    d = t.date()
    if t.hour < 16:
        from datetime import timedelta
        d = d - timedelta(days=1)
    return d.isoformat()


def stop_log(data_dir: Path) -> dict[str, list[dict]]:
    """Every stop and resume line per book, oldest first."""
    out: dict[str, list[dict]] = {}
    from .livemirror import twin                                # stops pressed on live count here too (read-only)
    own = Path(data_dir) / "research" / "paper" / STOPS
    lv = twin(data_dir, own)
    rows = sorted(_jsonl(own) + (_jsonl(lv) if lv else []), key=lambda r: str(r.get("at") or ""))
    for r in rows:
        if r.get("book") and r.get("action") in ("stop", "resume") and r.get("at"):
            out.setdefault(r["book"], []).append(r)
    return out


def stopped(data_dir: Path) -> dict[str, dict]:
    """Books whose latest line is a stop: {book: that line}."""
    return {b: rs[-1] for b, rs in stop_log(data_dir).items() if rs[-1]["action"] == "stop"}


def paused_spans(lines: list[dict]) -> list[tuple[str, str | None]]:
    """(after this session, up to and including this session or None for still stopped): the sessions a book sat out."""
    spans, start = [], None
    for r in lines:
        if r["action"] == "stop" and start is None:
            start = _cut_day(r["at"])
        elif r["action"] == "resume" and start is not None:
            spans.append((start, _cut_day(r["at"])))
            start = None
    if start is not None:
        spans.append((start, None))
    return spans


def sat_out(day: str, spans: list[tuple[str, str | None]]) -> bool:
    return any(day > a and (b is None or day <= b) for a, b in spans)


def set_stop(data_dir: Path, book: str, stop: bool, by: str = "", known: set | None = None) -> dict:
    """Stop (or resume) one book's paper trading. Paper only: one log line, never an order. History is kept."""
    if not re.fullmatch(r"[\w.-]{1,80}", book or ""):
        raise ValueError("not a book name")
    if known is not None and book not in known:
        raise KeyError(book)
    now_stopped = book in stopped(data_dir)
    if stop == now_stopped:
        raise ValueError("This book's paper trading is already stopped." if stop else "This book's paper trading is not stopped.")
    row = {"book": book, "action": "stop" if stop else "resume", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "by": " ".join(str(by or "").split())[:40] or "admin", "paper_only": True}
    row["last_session_in" if stop else "back_from_after"] = _cut_day(row["at"])
    f = Path(data_dir) / "research" / "paper" / STOPS
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a") as fh:
        fh.write(json.dumps(row) + "\n")
    return row


def regrow(curve: list, spans: list, start: float = 100_000.0) -> list:
    """The $ curve with the sessions a book sat out taken out: it holds cash then, so its value stays flat."""
    if not spans or not curve:
        return curve
    out, prev_raw, eq = [], start, start
    for d, v in curve:
        r = v / prev_raw if prev_raw else 1.0
        prev_raw = v
        if not sat_out(d, spans):
            eq *= r
        out.append([d, round(eq, 2)])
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


NQ_FILE = ("research", "books", "nq_buy_hold.csv")      # the futures thread's roll-aware NQ buy and hold, day,ret


def nq_returns(f: Path, col: str = "ret") -> dict[str, float]:
    """{day: NQ buy-and-hold daily return} from a day,<col> csv; {} when the file or column is missing (not in data)."""
    import csv
    try:
        with Path(f).open() as fh:
            out = {}
            for r in csv.DictReader(fh):
                try:
                    out[str(r.get("day") or r.get("") or next(iter(r.values())))[:10]] = float(r[col])
                except (KeyError, TypeError, ValueError):
                    continue
            return out
    except OSError:
        return {}


def _vs_nq(curve: list, nq: dict[str, float]) -> list:
    """$100,000 in NQ buy and hold over the same tracked days; [] unless every day has an NQ return."""
    if not curve or any(d not in nq for d, _ in curve):
        return []
    eq, out = 100_000.0, []
    for d, _ in curve:
        eq *= 1 + nq[d]
        out.append([d, round(eq, 2)])
    return out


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
    from .guard import kill_state, LIMITS as GUARD_LIMITS
    nightly = _load(paper / "reconcile.json")
    mode = ("stopped" if stop else "sending" if (sent or live_slices) else "dry run" if plan else "not started")
    words = {"stopped": "Stopped: the kill switch file is on the server, so nothing is sent.",
             "sending": "Sending: the three books' close orders go to Alpaca's paper account (paper money).",
             "dry run": "Dry run: the plan below is what would be sent. Nothing has gone to Alpaca yet.",
             "not started": "Not started: no Alpaca plan has been written on this server yet."}[mode]
    slices = live_slices if live_slices else dry_slices or {}
    return {"mode": mode, "words": words, "books": list(ALPACA_BOOKS),
            "plan": {k: (plan or {}).get(k) for k in ("decided_on_close", "trade_close", "for_session", "scale", "orders", "flags", "books", "held_now")} if plan else None,
            "slices": slices, "slices_are": "sent" if live_slices else "dry run" if dry_slices else None,
            "sent": sent[-30:][::-1], "n_sent": len(sent), "reconcile": recon,
            "kill": kill_state(paper), "nightly_reconcile": nightly, "guard_limits": GUARD_LIMITS,
            "v25a": _load(paper / "alpaca_v25a_plan.json")}


def view(data_dir: Path) -> dict:
    data_dir = Path(data_dir).expanduser()
    paper = data_dir / "research" / "paper"
    accts = PL.accounts(data_dir)
    starts = [a["curve"][0][0] for a in accts.values() if a.get("curve")]
    spy = spy_closes(data_dir, min(starts) if starts else "2026-11-01") if starts else {}
    if spy and starts:                                   # one close before the first tracked day for the anchor
        spy = {**spy_closes(data_dir, _day_before(min(starts))), **spy}
    al = alpaca(paper)
    books, log = [], stop_log(data_dir)
    for bid, a in accts.items():
        spans = paused_spans(log.get(bid, []))
        curve = regrow(a.get("curve") or [], spans)
        if spans and curve:
            a = {**a, "equity": curve[-1][1], "pnl": round(curve[-1][1] - 100_000.0, 2), "total_return": round(curve[-1][1] / 100_000.0 - 1, 5)}
        spy_curve, spy_ret = _vs_spy(curve, spy)
        on_alpaca = bid in ALPACA_BOOKS
        books.append({
            "id": bid, "name": PLAIN.get(bid, bid.replace("_", " ")),
            "where": ("Alpaca paper" if al["mode"] == "sending" else "Alpaca paper (dry run)") if on_alpaca else "Inside DAISY only",
            "on_alpaca": on_alpaca, "tier": a.get("tier"), "as_of": a.get("as_of"), "track_from": a.get("track_from"),
            "equity": a.get("equity"), "pnl": a.get("pnl"), "total_return": a.get("total_return"), "sessions": len(curve),
            "profit_x": None if a.get("total_return") is None else round(1 + a["total_return"], 4),   # profit x so far: account now over its start (his ask Dec 7)
            "spy_return": spy_ret, "vs_spy": None if spy_ret is None or a.get("total_return") is None else round(a["total_return"] - spy_ret, 5),
            "curve": curve, "spy_curve": spy_curve,
            "nq_curve": _vs_nq(curve, nq_returns(paper / f"{bid}.csv", "nq_ret")) if bid.startswith("fut_") else None,
            "positions": a.get("positions"), "orders": (a.get("orders") or [])[-8:][::-1], "n_orders": len(a.get("orders") or []),
            "alpaca_slice": (al["slices"] or {}).get(bid) if on_alpaca else None,
            "alpaca_plan": ((al["plan"] or {}).get("books") or {}).get(bid) if on_alpaca and al["plan"] else None,
            "flags": a.get("flags") or [],
            "stopped": None if not spans or spans[-1][1] is not None else {"at": log[bid][-1]["at"], "by": log[bid][-1].get("by"), "last_session_in": spans[-1][0]},
            "sat_out": [list(x) for x in spans]})
    books.sort(key=lambda b: (not b["on_alpaca"], -(b["total_return"] if b["total_return"] is not None else -9)))
    running, have = bool(books), {b["id"] for b in books}
    books += [_waiting(paper, bid) for bid in tracked_books() if bid not in have]      # on paper, no account yet: listed, marked
    _about_and_trades(data_dir, paper, books)
    lessons = paper_lessons(data_dir, books, al["mode"])
    return {"lessons": lessons, "per_trade": per_trade(data_dir, books), "label": "Research, not a signal. Research, not advice.", "note": NOTE, "available": bool(books),
            "why": None if running else "not in data yet: the paper accounts fill in after the next nightly paper run (5:15 PM ET on weekdays)",
            "books": books, "alpaca": al, "spy_in_data": bool(spy)}


def _about_and_trades(data_dir: Path, paper: Path, books: list[dict]) -> None:
    """Each book's plain explanation (its Lab family write-up, else the kept-book words, else the tracker's label) and its
    paper trade log (the Order log tab's rows for that book). Missing reads "not in data" on the page."""
    from . import order_log as OL
    from .desks import KEPT
    from .lab import _explain_for, explained
    fams, kept = explained()["families"], {k[0]: k[2] for k in KEPT}
    try:
        rows = OL.view(data_dir)["rows"]
    except Exception:                      # noqa: BLE001  the log is display only; the accounts still show
        rows = []
    dec = decisions(paper)
    for b in books:
        b["decisions"] = dec.get(b["id"], [])
        e = _explain_for({"name": b["id"]}, fams) or _explain_for({"name": b["id"].removesuffix("_clean")}, fams) or {}
        rec = _load(paper / f"{b['id']}.json")
        b["about"] = {"what": kept.get(b["id"]) or e.get("what") or (rec.get("rule") if isinstance(rec, dict) else None),
                      "summary": e.get("summary"), "title": e.get("title")}
        eq = {str(d)[:10]: v for d, v in (b.get("curve") or [])}            # account value at each close
        days = sorted(eq)
        def bal(day, eq=eq, days=days):
            prior = [d for d in days if d <= str(day or "")[:10]]
            if not prior:
                return {"balance": None, "balance_change": None, "balance_change_pct": None}
            v, v0 = eq[prior[-1]], eq[prior[-2]] if len(prior) > 1 else 100_000.0     # that close against the close before
            return {"balance": round(v, 2), "balance_change": round(v - v0, 2), "balance_change_pct": round(v / v0 - 1, 5) if v0 else None}
        b["trades"] = [{**r, **({"balance": None, "balance_change": None, "balance_change_pct": None} if r.get("planned") else bal(r.get("day")))}
                       for r in rows if r.get("book") == b["id"]] or [{**r, "balance": None, "balance_change": None, "balance_change_pct": None} for r in signal_trades(paper, b["id"])]
        parts = rec.get("parts") if isinstance(rec, dict) else None
        b["trades_note"] = None if b["trades"] else (
            "A mix: it holds its parts on the same capital and trades no names of its own. Its trades are the parts' trades: "
            + ", ".join(f"{PLAIN.get(k, k)} ({float(v):g}x)" for k, v in parts.items()) + "." if isinstance(parts, dict) and parts
            else "Trade log: not in data yet. This book's nightly run keeps its daily return but has not logged daily holdings, so no single trades exist to show.")


def decisions(paper: Path, n: int = 15) -> dict[str, list[dict]]:
    """Each book's daily decisions, newest first: what it chose to hold for the session after next (decided_<book>_<day>.json,
    written by the nightly run before the trade) and how that differs from the decision before it (names added, dropped,
    resized by 0.5% of the account or more). The hash-chained decisions.jsonl line adds when it was logged and whether late.
    Why a single name was picked (its filing or signal) is not stored: "not in data"."""
    logged, lines = {}, []
    for line in (paper / "decisions.jsonl").read_text().splitlines() if (paper / "decisions.jsonl").exists() else []:
        try:
            lines.append(json.loads(line))
        except ValueError:
            continue
    gone = {r.get("voids_hash") for r in lines if r.get("void")}          # a revised decision: the line that stands is shown
    for r in lines:
        if not r.get("void") and r.get("hash") not in gone:
            logged.setdefault((r.get("book"), r.get("for_session")), r)
    files: dict[str, list[tuple[str, Path]]] = {}
    for f in paper.glob("decided_*_*.json"):
        m = re.fullmatch(r"decided_(.+)_(\d{4}-\d{2}-\d{2})\.json", f.name)
        if m:
            files.setdefault(m.group(1), []).append((m.group(2), f))
    out = {}
    for book, fs in files.items():
        rows, prev = [], {}
        for day, f in sorted(fs)[-(n + 1):]:
            w = {k: float(v) for k, v in ((_load(f) or {}).get("weights") or {}).items()}
            add = sorted((k for k in w if k not in prev), key=lambda k: -abs(w[k]))
            drop = sorted(k for k in prev if k not in w)
            size = sorted((k for k in w if k in prev and abs(w[k] - prev[k]) >= 0.005), key=lambda k: -abs(w[k] - prev[k]))
            lg = logged.get((book, day)) or {}
            rows.append({"for_session": day, "decided_on_close": (_load(f) or {}).get("decided_on_close"), "names": len(w),
                         "gross": round(sum(abs(x) for x in w.values()), 4), "long": round(sum(x for x in w.values() if x > 0), 4),
                         "short": round(sum(x for x in w.values() if x < 0), 4), "first": not prev,
                         "added": [{"symbol": k, "weight": round(w[k], 4)} for k in add], "dropped": drop,
                         "resized": [{"symbol": k, "from": round(prev[k], 4), "to": round(w[k], 4)} for k in size],
                         "logged_at": lg.get("ts"), "late": lg.get("late"), "hash": (lg.get("hash") or "")[:12] or None})
            prev = w
        out[book] = rows[-n:][::-1]
    return out


DOCS = Path(__file__).resolve().parents[2] / "docs"


def records(bid: str, docs: Path = DOCS, cap: int = 20) -> dict:
    """What was done, from the stored research records only: every docs/29 section that names the book (oldest first,
    text as written there) and every ledger row whose name or note names it. Nothing is written freehand here."""
    import csv as _csv
    rx = re.compile(rf"(?<![\w]){re.escape(bid.removesuffix('_clean'))}(?![\w])")
    secs, cur = [], None
    f = docs / "29-edge-search.md"
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines() if f.exists() else []:
        if line.startswith("## "):
            cur = {"title": line[3:].strip(), "lines": []}
            secs.append(cur)
        elif cur is not None:
            cur["lines"].append(line)
    hits = []
    for x in secs:
        text = "\n".join(x["lines"]).strip()
        if rx.search(x["title"]) or rx.search(text):
            paras = [p.strip() for p in text.split("\n\n") if rx.search(p)]
            hits.append({"title": x["title"], "text": "\n\n".join(paras)[:2400]})
    batches = {f"batch{m}" for h in hits for m in re.findall(r"\bBatch (\d+)", h["title"])}      # the batches whose write-ups name it
    led = []
    lf = docs / "ledger.csv"
    if lf.exists():
        with lf.open(encoding="utf-8", errors="replace") as fh:
            for r in _csv.DictReader(fh):
                if rx.search(str(r.get("name") or "")) or rx.search(str(r.get("note") or "")) or str(r.get("name") or "") in batches:
                    led.append({k: r.get(k) for k in ("name", "trials_added", "trials_after", "ran_at", "note")})
    return {"sections": hits[:3] + hits[3:][-(cap - 3):] if len(hits) > cap else hits, "sections_total": len(hits), "ledger": led,
            "source": "docs/29-edge-search.md and docs/ledger.csv, as written there"}


def sparkle(b: dict, approval: dict | None) -> dict:
    """A short summary at the top of a book's page, filled from the book's stored numbers only (a template, not AI)."""
    t = (b.get("tier") or "").lower()
    chip = ("owner veto" if "veto" in t or "owner" in t else "hindsight" if "hindsight" in t else "fitted variant" if "fit" in t
            else "passes" if "pass" in t else "untested" if "untested" in t else "kept" if "kept" in t else "on paper")
    pc = lambda x: "not in data" if x is None else f"{x * 100:+.2f}%"
    trs = b.get("trades") or []
    pnl = [r["pnl"] for r in trs if isinstance(r.get("pnl"), (int, float))]
    s1 = (f"{b['name']} has been on paper since {b.get('track_from') or 'not in data'}"
          + (f": {b['sessions']} session{'' if b['sessions'] == 1 else 's'}, {pc(b.get('total_return'))} against SPY's {pc(b.get('spy_return'))} on the same days." if b.get("sessions") else ", with no scored session yet."))
    s2 = (f"It has made {len(trs)} paper trade{'' if len(trs) == 1 else 's'}" + (f", with {sum(pnl):+,.0f} USD realised on the ones closed so far." if pnl else ".")
          if trs else (b.get("trades_note") or "Its trade log is not in data yet."))
    watch = "; ".join(b.get("flags") or []) or ("its first sessions" if not b.get("sessions") else
             "the sample: a few weeks of paper say little; the loss test is the check that matters")
    s3 = f"Watch: {watch}." + (f" Put on paper by {approval.get('by') or 'not given'} on {str(approval.get('at'))[:10]}." if approval else "")
    return {"chip": chip, "text": " ".join([s1, s2, s3]), "made_by": "template from stored numbers (not AI)"}


def page(data_dir: Path, bid: str) -> dict | None:
    """One paper book on its own page: the tracker's row (account, chart, holdings, trades, decisions), its Lab approval,
    a summary from its numbers, and what was done from the research records."""
    from .lab import paper_approvals
    if not re.fullmatch(r"[\w.-]+", bid):
        return None
    v = view(data_dir)
    b = next((x for x in v["books"] if x["id"] == bid), None)
    if b is None:
        return None
    ap = paper_approvals(Path(data_dir).expanduser())["books"].get(bid)
    rec = _load(Path(data_dir).expanduser() / "research" / "paper" / f"{bid}.json")
    return {"book": b, "approval": ap, "sparkle": sparkle(b, ap), "records": records(bid), "label": v["label"], "alpaca": v["alpaca"],
            "stored": {k: rec.get(k) for k in ("tier", "words", "parts", "sharpe_so_far", "sharpe_std_error", "max_drawdown", "backtest_10y_sharpe", "status", "note", "error")
                       if k in rec} if isinstance(rec, dict) else {}}


CASH_BOOKS = ("fast_sleeve_r05", "tlt_month_end", "rebal_flow_ls", "bond_me_ief_lqd", "cyc_def_spy", "noise_lev_long", "noise_lev_both_short3x", "noise_lev_both_short3x_x2", "noise_lev_both_short3x_x3", "noise_day4_both", "noise_day4_both_x2", "noise_day4_both_x3", "tb_ict", "tb_validated", "tb_runaway")
JUDGE_SESSIONS = 63          # about three months: below it the section says plainly that it is too early to judge


def family(bid: str) -> str:
    if bid.startswith("fut_"):
        return "Futures"
    if bid.startswith("mix_"):
        return "Cross-desk mixes"
    if bid.startswith("pitch_"):
        return "Pitch watch books"
    if bid.startswith(("resid_", "blend_v6")):
        return "Old residual books (failed holdout)"
    if bid in CASH_BOOKS:
        return "ETF timing and day trades"
    if bid.startswith(("blend", "mood_")):
        return "Blends"
    return "Filing-event shorts"


@lru_cache(maxsize=512)
def _bt_stats(f: str, mtime: float) -> tuple[float, float, float | None] | None:
    """Mean, standard deviation and average losing day (None under 20 losing days) of a back-test's daily return from
    2020 on (day,ret csv); None under 60 days."""
    import csv
    xs = []
    with open(f) as fh:
        for r in csv.reader(fh):
            if len(r) > 1 and r[0][:10] >= "2020-01-01":
                try:
                    xs.append(float(r[1]))
                except ValueError:
                    continue
    neg = [x for x in xs if x < 0]
    return (statistics.mean(xs), statistics.stdev(xs), statistics.mean(neg) if len(neg) >= 20 else None) if len(xs) >= 60 else None


def backtest_stats(data_dir: Path, bid: str) -> tuple[float, float, float | None] | None:
    """The book's own back-test record under research/books (<batch>_<book>.csv); holdout-only files are a last resort."""
    books = Path(data_dir) / "research" / "books"
    fs = sorted(books.glob(f"*_{bid}.csv")) + sorted(books.glob(f"{bid}.csv"))
    fs = [f for f in fs if not f.name.startswith("holdout_")] or fs
    fs = sorted((books / "regraded").glob(f"*_{bid}.csv")) or fs      # the price-filter regrade (Dec 25 2026): paper runs this filter too
    try:
        return _bt_stats(str(fs[-1]), fs[-1].stat().st_mtime) if fs else None
    except OSError:
        return None


def _csv_rets(f: Path) -> dict[str, float]:
    import csv
    try:
        with f.open() as fh:
            out = {}
            for r in list(csv.reader(fh))[1:]:
                try:
                    out[r[0][:10]] = float(r[1])
                except (IndexError, ValueError):
                    continue
            return out
    except OSError:
        return {}


MIN_BETA_SESSIONS = 5


def market_adjusted(rets: list[float], bench_curve: list) -> tuple[float | None, float | None]:
    """Beta to the benchmark on the same days (SPY; NQ for futures books) and the return left after taking out
    beta x the benchmark's daily move, summed over the record. (None, None) under MIN_BETA_SESSIONS days or without a
    benchmark close for every day. A few weeks of beta is itself noisy: display only (his ask, Dec 14 2026)."""
    if len(rets) < MIN_BETA_SESSIONS or len(bench_curve) != len(rets):
        return None, None
    eq = [100_000.0] + [float(v) for _, v in bench_curve]
    m = [eq[i] / eq[i - 1] - 1 for i in range(1, len(eq))]
    mm, mr = statistics.mean(m), statistics.mean(rets)
    var = sum((x - mm) ** 2 for x in m)
    if var <= 0:
        return None, None
    beta = sum((x - mm) * (y - mr) for x, y in zip(m, rets)) / var
    return round(beta, 2), round(sum(y - beta * x for x, y in zip(m, rets)), 5)


DATA_NOTES = (     # the Dec 23 2026 paper review, shown under the lessons; add a line when a fault is found or fixed
    "Dec 23: a share split was read as a loss of about 24% in the name-change short, and mixes 132a, 132b, 156a, 156b and 158b hold that book. Prices are now rescaled when a stock splits; the first nightly run after the fix reloads all price history, so past days move slightly.",
    "Dec 23: a mix now ends on the last day all its parts have. Before, a futures day that had not arrived counted as 0%.",
    "Dec 23: futures prices reach us about 8 hours late, so a futures day shows the next morning at the earliest.",
    "Dec 23: the weekly reversal and monthly momentum stock books logged their new picks one session after the close their score trades at. From the Dec 24 run the picks are logged the night they are set. Their scores do not change.",
    "Dec 23 read, 17 sessions: no family's market-adjusted gain stood out from luck, and the day-trade books' whole gain came from Dec 10, 17 and 18.",
    "Dec 23: the filing shorts' decisions were logged one session late, because the SEC's list for a day is only out late that evening. An overnight pass now reads it and revises the logged decision before its close; a revised line is kept, marked void, in the log. Their scores do not change.",
    "Dec 23: on half days the live day-trade loop kept checking after the 1 PM close and logged entries nobody could trade. Fixed.",
    "Dec 23: the filing shorts' paper returns are too kind. They charge 0.10% a side and 5% a year to borrow. Real closing quotes and borrow fees since Dec 8 were higher on average for six of these books, enough to wipe out the average back-test trade. The typical stock is cheap to borrow; a minority is very expensive.",
    "Dec 24: the filing shorts' back-tests are overrated. Their $2 filter read prices restated for later reverse splits, so penny stocks slipped in. With the price quoted that day, Sharpe since 2020 falls from 1.79 to 1.37 (hungry), 1.84 to 1.33 (small auditors), 1.52 to 1.34 (Form D), 1.33 to 1.22 (unregistered sale), 1.07 to 0.74 (dilution) and 1.04 to 0.56 (late filer).",
    "Dec 24: all price history was reloaded after the split fix. Past days moved: the hungry and late-filer shorts gained about 1.1 points at 1x, the dilution short 2.4. The day-trade books do not score half days, so Dec 24 counts as flat.",
    "Dec 25: the stock books now test the price quoted that day, so penny stocks no longer slip in. Past days can move once when the first run loads those prices. Every stock book was regraded the same day: half lose 0.19 of Sharpe or more, and the small-auditor and unregistered-sale shorts drop from passes to kept. The Lab shows old and new side by side, and the pace shown here uses the new ones.",
    "Dec 31: on the evening before a month's last session (Dec 30 this time) no next-close decision was logged and no Alpaca dry plan was made, because the calendar stopped at the month's end. Fixed from the Jan 4 run. Scores do not change.",
)


def replay_check(data_dir: Path) -> str | None:
    """One line on scripts/replay_check.py's file: did the live day loop take the entries a replay of the same day takes?"""
    days = (_load(data_dir / "research" / "paper" / "replay_check.json", None) or {}).get("days") or {}
    if not days:
        return None
    day = max(days)
    tot = lambda rec, k: sum(b.get(k, 0) for b in rec.values() if isinstance(b, dict))  # noqa: E731
    off = lambda rec: [n for n, b in rec.items() if isinstance(b, dict) and (b.get("only_live") or b.get("only_replay"))]  # noqa: E731
    now = days[day]
    if "skipped" in now:
        return f"Replay check, {day}: not in data ({now['skipped']})."
    bad = [(d, off(r)) for d, r in sorted(days.items()) if "skipped" not in r and off(r)]
    line = (f"Replay check, {day}: the day's prices were fed minute by minute through the live day-trade code. It took {tot(now, 'replay')} "
            f"entries, the live loop logged {tot(now, 'live')}, and {tot(now, 'same')} are the same ETF, check time and side. ")
    line += (f"Over the last {len(days)} checked sessions, {len(bad)} had a difference; the latest was {bad[-1][0]} in {', '.join(bad[-1][1])}."
             if bad else f"No difference in the last {len(days)} checked sessions.")
    return line + " A difference is a thing to look at, not a verdict."


def real_costs(data_dir: Path) -> dict | None:
    """The filing shorts at assumed costs, at real costs and holding only easy-to-borrow stocks (scripts/short_real_costs.py)."""
    d = _load(data_dir / "research" / "paper" / "short_real_costs.json", None)
    if not d or not d.get("rows"):
        return None
    return {**d, "rows": [{**{k: v for k, v in r.items() if k != "daily"}, "name": PLAIN.get(r["id"], r["id"].replace("_", " "))} for r in d["rows"]]}


def paper_lessons(data_dir: Path, books: list[dict], alpaca_mode: str) -> dict:
    """What paper is showing so far (his ask, Dec 9 2026; recomputed on every load from the nightly files): each book's
    paper return against its back-test pace over the same number of sessions, the usual range (one standard deviation
    of that many back-test days), and SPY over the same days. Display only: no book is retuned from its own paper."""
    rows, seen = [], {}
    first = _load(Path(data_dir) / "research" / "paper" / "snapshots" / "first_seen.json", {}) or {}   # scripts/paper_track.snapshot
    for b in books:
        c = b.get("curve") or []
        if b.get("stopped"):                               # a stopped book is judged on the days it ran, not on its frozen ones
            last = str(b["stopped"]["last_session_in"])
            cut = lambda xs: [x for x in xs or [] if str(x[0])[:10] <= last]      # noqa: E731
            c, sc = cut(c), cut(b.get("spy_curve"))
            b = {**b, "spy_curve": sc, "nq_curve": cut(b.get("nq_curve")) or None, "spy_return": round(sc[-1][1] / 100_000.0 - 1, 5) if sc else None}
        if b.get("waiting") or not c:
            continue
        eq = [100_000.0] + [float(v) for _, v in c]
        rets = [eq[i] / eq[i - 1] - 1 for i in range(1, len(eq))]
        n, st = len(rets), backtest_stats(data_dir, b["id"])
        key = tuple(round(x, 5) for x in rets)
        same = seen.setdefault(key, b["id"])
        pace = rng = z = None
        if st:
            m, sd = st[:2]
            pace, rng = (1 + m) ** n - 1, sd * math.sqrt(n)
            z = (sum(rets) - n * m) / rng if rng > 0 else None
        verdict = ("not in data: no back-test file" if z is None else "inside its usual range" if abs(z) <= 2
                   else "ahead of its usual range" if z > 0 else "behind its usual range: worth a look, never a retune")
        if b.get("stopped"):
            verdict = f"stopped from the site after {last}: judged on the days it ran"
        bench = "NQ" if b.get("nq_curve") else "SPY"
        beta, adj = market_adjusted(rets, b.get("nq_curve") or b.get("spy_curve") or [])
        f0 = first.get(b["id"]) or {}
        cur = _csv_rets(Path(data_dir) / "research" / "paper" / f"{b['id']}.csv") if f0 else {}      # the file, not the stop-adjusted curve
        moved = {d: cur[d] - f0[d] for d in cur if d in f0 and abs(cur[d] - f0[d]) > 1e-5}
        rows.append({"revised_days": len(moved), "revised_by": round(sum(moved.values()), 5) if moved else 0.0,
                     "id": b["id"], "name": b["name"], "family": family(b["id"]), "sessions": n, "paper": b.get("total_return"),
                     "pace": None if pace is None else round(pace, 5), "range": None if rng is None else round(rng, 5),
                     "z": None if z is None else round(z, 2), "verdict": verdict, "spy": b.get("spy_return"),
                     "beta": beta, "adjusted": adj, "beta_vs": bench if beta is not None else None,
                     "same_as": None if same == b["id"] else same})
    med = lambda xs: None if not xs else round(statistics.median(xs), 5)      # noqa: E731
    fams = []
    for f in dict.fromkeys(r["family"] for r in rows):
        u = [r for r in rows if r["family"] == f and not r["same_as"]]
        vs = [r for r in u if r["paper"] is not None and r["spy"] is not None]
        fams.append({"family": f, "books": sum(r["family"] == f for r in rows), "distinct": len(u),
                     "sessions": max(r["sessions"] for r in rows if r["family"] == f), "paper": med([r["paper"] for r in u if r["paper"] is not None]),
                     "pace": med([r["pace"] for r in u if r["pace"] is not None]), "range": med([r["range"] for r in u if r["range"] is not None]),
                     "spy": med([r["spy"] for r in vs]), "beat_spy": sum(r["paper"] > r["spy"] for r in vs), "vs_spy_n": len(vs),
                     "outside": sum(r["z"] is not None and abs(r["z"]) > 2 for r in u),
                     "adjusted": med([r["adjusted"] for r in u if r["adjusted"] is not None]), "beta": med([r["beta"] for r in u if r["beta"] is not None])})
    if not rows:
        return {"available": False, "why": "not in data yet: no paper sessions"}
    u = [r for r in rows if not r["same_as"]]
    n = max(r["sessions"] for r in rows)
    se = math.sqrt((1 + 2.0 ** 2 / 2) / (n / 252))          # standard error of a Sharpe-2 book's Sharpe over n sessions
    vs = [r for r in u if r["paper"] is not None and r["spy"] is not None]
    return {"available": True, "sessions": n, "too_early": n < JUDGE_SESSIONS, "sharpe_se": round(se, 1),
            "headline": (f"{sum(r['z'] is not None and abs(r['z']) > 2 for r in u)} of {len(u)} distinct books are outside their usual range; "
                         f"{sum(r['paper'] > r['spy'] for r in vs)} of {len(vs)} beat SPY over the same days."),
            "revisions": (f"{sum(r['revised_days'] > 0 for r in rows)} book{'s' if sum(r['revised_days'] > 0 for r in rows) != 1 else ''} had past days rewritten since first recorded (late data, usually filings)."
                          if first else "Past-day rewrites: not in data yet. The first nightly snapshot is taken at the next paper run."),
            "honest": (f"{n} session{'s' if n != 1 else ''} so far, so a Sharpe-2 book's paper Sharpe is still uncertain by about ±{se:.1f}. "
                       + ("Too early to judge any book: this needs about three months to say much and about a year to tell a 2.0 book from a zero one. " if n < JUDGE_SESSIONS else "")
                       + f"{len(rows)} books, {len(u)} different return streams: books with identical returns so far are counted once."),
            "fills": ("Alpaca paper fills exist for the three ETF books: the reconciliation below compares them with the books."
                      if alpaca_mode == "sending" else
                      "Real costs and slippage: not measurable yet. Nothing has been sent to Alpaca, so every paper return is a model fill at the close with the back-test's own costs."),
            "notes": list(DATA_NOTES),
            "real_costs": real_costs(Path(data_dir)), "replay_check": replay_check(Path(data_dir)),
            "rule": "No book is retuned from its own paper results (standing rule): paper only steers which families get new trials.",
            "families": fams, "books": rows}


SLEEVE = "fast_sleeve_r05"       # scripts/paper_fast_sleeve.py: its trades are in research/paper/<id>_trades.csv (day,part,r)


def is_fast(bid: str) -> bool:
    """Books that open and close inside one session: the signal books, the day rules, the sleeve, and the futures rules
    that are flat by the close (the trend, rates and mix books hold overnight)."""
    return (bid in SIGNAL_BOOKS or bid == SLEEVE or bid.startswith("noise_")
            or (bid.startswith("fut_") and not any(k in bid for k in ("trend", "mix", "rates"))))


def trade_stats(rs: list[float]) -> dict:
    """Per-trade numbers from results in R, oldest first. "need" is how many trades a t of 2 takes at this average and
    spread ((2 x standard deviation / average) squared); None while the average is not above zero or under 3 trades."""
    n = len(rs)
    if not n:
        return {"trades": 0, "avg_r": None, "win_rate": None, "worst_run": None, "t": None, "need": None, "more": None}
    m, sd = statistics.mean(rs), statistics.stdev(rs) if n > 2 else None
    run = worst = 0
    for x in rs:
        run = run + 1 if x < 0 else 0
        worst = max(worst, run)
    need = math.ceil((2 * sd / m) ** 2) if sd and m > 0 else None
    return {"trades": n, "avg_r": round(m, 3), "win_rate": round(sum(x > 0 for x in rs) / n, 3), "worst_run": worst,
            "t": round(m / sd * math.sqrt(n), 2) if sd else None, "need": need, "more": None if need is None else max(0, need - n)}


def per_trade(data_dir: Path, books: list[dict]) -> dict:
    """The fast books scored by the trade, not by the day (his yes, Dec 23 2026; display only, no rule or tier reads it).
    1R is what the trade risked: the posted stop (signal books), the rule's exit level at entry (day rules, as the live
    watcher logs it) or, for futures rules that carry no stop, the average losing day of the book's own back-test."""
    import csv
    paper, rows = Path(data_dir) / "research" / "paper", []

    def row(b, label, rs, unit, why=None):
        rows.append({"id": b["id"], "name": b["name"] + label, **trade_stats(rs), "unit": unit, "why": why if not rs else None})
    for b in books:
        bid = b["id"]
        if not is_fast(bid):
            continue
        trs = (b.get("trades") or [])[::-1]                                # the page lists newest first
        if bid in SIGNAL_BOOKS:
            got = [t for t in trs if t.get("r_net") is not None]
            row(b, "", [t["r_net"] for t in got], "the posted stop", "no scored signal yet: the bot's export has not been uploaded in the Lab")
            for k, label in (("took", " (signals you took)"), ("skipped", " (signals you skipped)")):
                if any(t.get("took") == k for t in got):
                    row(b, label, [t["r_net"] for t in got if t.get("took") == k], "the posted stop")
        elif bid == SLEEVE:
            f, rs = paper / f"{bid}_trades.csv", []
            if f.exists():
                with f.open() as fh:
                    for r in csv.DictReader(fh):
                        try:
                            rs.append(float(r["r"]))
                        except (KeyError, TypeError, ValueError):
                            continue
            row(b, "", rs, "0.5% of the account a trade", "not in data yet: no trade since it started")
        elif bid.startswith("fut_"):
            st = backtest_stats(data_dir, bid)
            eq = [100_000.0] + [float(v) for _, v in b.get("curve") or []]
            rets = [x for x in (eq[i] / eq[i - 1] - 1 for i in range(1, len(eq))) if abs(x) > 1e-9]     # 0 on a day with no position
            if st and st[2]:
                row(b, "", [x / -st[2] for x in rets], f"its back-test's average losing day ({st[2]:.2%})", "not in data yet: no trade day")
            else:
                row(b, "", [], None, "not in data: no back-test file to set 1R from")
        else:
            row(b, "", [t["r"] for t in trs if isinstance(t.get("r"), (int, float))], "the rule's exit level at entry",
                "not in data: the live watcher logs no trades for this book")
    return {"available": bool(rows), "rows": rows,
            "note": ("One line per fast book. R is the result divided by what the trade risked; the last column says what 1R is for "
                     "that book. \"Trades still needed\" is how many more it takes, at this average and spread, before the result "
                     "is clearly not luck (t of 2); a dash means the average is not above zero. Display only: no rule reads it.")}


def _day_before(day: str) -> str:
    from datetime import date, timedelta
    return (date.fromisoformat(day) - timedelta(days=10)).isoformat()
