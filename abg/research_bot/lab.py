"""The Lab page (docs/28, "The Lab"): every registered test the server has a result file for, read as it was stored,
with a rating, a plain-words explanation, rough odds against goals the reader sets, and a queue of test ideas that
wait for an admin's yes. Nothing here runs a test or changes a pass bar:

  * the registered verdict of each test is shown exactly as its own script stored it;
  * the goals on the page (Sharpe, worst drop, beat SPY) only change the rating, the ranking and the colours;
  * a queued idea is a note. It runs only after it is approved, registered in docs/29 with a fingerprint and
    counted in the trial ledger, like every other test.

Every number is computed here in Python. Missing parts read None ("not in data" on the page).
Research, not a signal. Research, not advice.
"""
from __future__ import annotations

import csv as _csv
import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist

from .desks import GOAL_SHARPE, KEEP_FLOOR, KEPT, PF_NOTE, PF_RULE, PF_RULE_WORDS, WATCH_NAMES, _load, _num, fan, growth_curve, pf_goal, profit_factor, profit_x
from . import paper_desk as PD

DD_LIMIT = -0.35                      # the default worst-drop goal on the page (a view setting, not a pass bar)
HOLDOUT_PARTS = ("blend_v6", "tlt_month_end", "rebal_flow_ls", "resid_rev_weekly_x", "resid_mom_monthly_x")
WIDE_POOL_FILES = ("composite_wide", "stock_batch4", "stock_batch6", "stock_ls")     # result files built on the wide stock pool
POOL_CAVEAT = ("Its stock pool was registered as US common stock but also let in exchange-listed leveraged and single-stock ETFs "
               "(docs/29 correction, Dec 4 2026). The result stands as run; the size of the effect is not measured.")
# Futures and stocks are kept apart (his ask, Dec 7 2026). A result file says "asset": "futures" itself (at the top or on
# one book); the files below were futures ideas run before that key existed.
ASSET_BY_FILE = {"batch44": "A futures idea (NQ) tested on QQQ as a stand-in: futures prices were not on the server when it ran."}
FUT_KEYS = ("instrument", "contract_multiplier_usd", "points_per_trade", "usd_per_contract_per_trade", "cost_per_contract_usd", "trades",
            "sessions", "win_rate", "pf_per_trade", "benchmark", "benchmark_sharpe", "benchmark_cagr", "hold_style", "avg_hold_min")
HOLD_STYLES = ("scalp", "intraday", "overnight", "swing")
SCALP_MINUTES = 5.0              # his rule (Dec 7 2026): an average hold of about 5 minutes or less is a scalp


def hold_style(t: dict) -> dict | None:
    """A futures test's holding style: the measured average hold decides a scalp; otherwise the style its own result
    stored, else the one its family's explanation gives. None when nothing says."""
    f = t.get("futures") or {}
    avg = f.get("avg_hold_min") if isinstance(f.get("avg_hold_min"), (int, float)) else None
    said = f.get("hold_style") if f.get("hold_style") in HOLD_STYLES else (t.get("explained") or {}).get("hold_style")
    style = "scalp" if avg is not None and avg <= SCALP_MINUTES else said if said in HOLD_STYLES else None
    if style is None and avg is None:
        return None
    return {"style": style, "avg_hold_min": avg, "basis": "measured average hold" if avg is not None else "as its write-up labels it"}
FUT_UNITS = ["Futures are scored apart from stock books and never ranked against them.",
             "Units: points per contract and dollars per contract after costs charged per contract (commission, fees and slippage in ticks), counted by session.",
             "Benchmark: buy and hold of the same contract over the same sessions (its ETF where futures prices are not in data), named on each card.",
             "The pass bars are the same registered ones (protocol v3.3): Sharpe 1.2 beside the profit factor goal, the evidence bar at the ledger count, cost stress and regimes."]
EXPLAINED = Path(__file__).resolve().parents[2] / "docs" / "lab_explained.json"
EXPLAIN_PARTS = ("summary", "what", "why", "rules", "result", "watch", "lesson")


def explained() -> dict:
    """docs/lab_explained.json: one entry per strategy family, written by the thread that ran it (from docs/29).
    {"families": [{"key", "title", "matches": [test names, result files or batch names], "what", "why", "rules", "result",
    "watch", "lesson", "summary" (why it worked or did not, a few plain lines), "worked": bool, "variants": {test name: one line},
    "untested": bool, "by", "updated"}]}. Read only."""
    d = _load(EXPLAINED) if EXPLAINED.exists() else None
    fams = d.get("families") if isinstance(d, dict) else None
    return {"families": [f for f in fams if isinstance(f, dict) and f.get("key")] if isinstance(fams, list) else []}


def _explain_for(t: dict, fams: list[dict]) -> dict | None:
    keys = {str(t.get("name")), str(t.get("file")), str(t.get("batch"))}
    for f in fams:
        m = {str(x) for x in f.get("matches") or []} | {str(x) for x in (f.get("variants") or {})}
        if keys & m:
            out = {"key": f["key"], "title": str(f.get("title") or f["key"])[:120], "untested": bool(f.get("untested")),
                   "worked": f.get("worked") if isinstance(f.get("worked"), bool) else None,
                   "by": str(f.get("by") or "")[:60], "updated": str(f.get("updated") or "")[:10],
                   "variant": str((f.get("variants") or {}).get(t.get("name")) or "")[:400] or None,
                   "hold_style": (f.get("hold_style") or {}).get(t.get("name")) if isinstance(f.get("hold_style"), dict) else None}
            for k in EXPLAIN_PARTS:
                v = f.get(k)
                out[k] = [str(x)[:600] for x in v][:12] if isinstance(v, list) else (str(v)[:1500] if v else None)
            return out
    return None


def _futures_idea(r: dict) -> bool:
    text = json.dumps({k: r.get(k) for k in ("title", "idea", "source", "attachments", "card")}, default=str)
    return bool(re.search(r"\b(?:MNQ|NQ|MES|ES|RTY|M2K|YM|MYM)\b|\bfutures?\b", text))


# Owner vetoes: shown as a pass with hindsight by Toluwani's choice; the registered verdict, numbers and ledger stay as tested.
OWNER_VETO = {"fut_first60_follow": "passes (owner veto, hindsight)"}     # his veto Dec 7 2026 7:32 PM ET (docs/29 batch 84)
MIX_PARTS = {"blend_flow_long": ("tlt_month_end", "rebal_flow_ls")}      # mixes whose parts were inside the one holdout look
GRADES = ((85, "A"), (70, "B"), (55, "C"), (40, "D"), (0, "F"))
STAT_KEYS = ("full", "wf", "stats")
MAX_IDEA = 600


def _stats(v: dict) -> dict | None:
    """The dict that holds a test's own numbers: the entry itself, or its "full" / "wf" / "stats" part."""
    if _num(v.get("sharpe")) is not None:
        return v
    for k in STAT_KEYS:
        if isinstance(v.get(k), dict) and _num(v[k].get("sharpe")) is not None:
            return v[k]
    if _num(v.get("full_wf_sharpe")) is not None:      # protocol v3.1 scores (batch 19 on) store walk-forward keys only
        t = v.get("alpha_t") if _num(v.get("alpha_t")) is not None else v.get("full_t")     # v3.2: the gate is alpha t against SPY
        return {**v, "sharpe": v["full_wf_sharpe"], "max_dd": v.get("full_max_dd"), "cagr": v.get("recent_cagr"), "t": t}
    return None


TIER_VERDICT = {"passes": "passes", "kept": "candidate, not a pass", "close to goal": "candidate, not a pass", "below": "fails"}


def _hindsight_label(v: dict) -> str | None:
    """The registration's hindsight label. Scripts write a sentence, a bare True (batches 32 and 58) or only the tier
    text "passes (hindsight)"; any of the three marks the result hindsight, so it is never shown as proven."""
    h = v.get("hindsight")
    if isinstance(h, str) and h.strip():
        return h
    tier = next((v[k] for k in ("tier_v33", "tier_v32", "tier") if isinstance(v.get(k), str)), "")
    if "(reference" in tier:
        return "reference rerun of an earlier mix, no trial: it carries the earlier mix's own hindsight label and is never a new pass"
    if h is True or "(hindsight" in tier:
        return "labelled hindsight at registration: a part was picked after its result was known"
    return None


def _verdict(v: dict, checks: dict | None) -> str:
    """The registered verdict as stored. A v3.1/v3.2 score carries a tier instead: only the tier "passes" is a pass."""
    if isinstance(v.get("verdict"), str):
        return v["verdict"]
    tier = v.get("tier_v32") if isinstance(v.get("tier_v32"), str) else v.get("tier")
    if tier in TIER_VERDICT:
        if tier == "passes" and not isinstance(v.get("tier_v32"), str) and v.get("v32_significant") is False:
            return TIER_VERDICT["kept"]                # the v3.2 gate (alpha t, deflated Sharpe) overrides an older tier
        return TIER_VERDICT[tier]
    return ("fails" if checks and not all(checks.values()) else "passes" if checks else
            "candidate, not a pass" if v.get("candidate") else "not a candidate")


def _entries(node, path=()):
    """Every dict under ``node`` that looks like one test result: it has a verdict and a Sharpe of its own."""
    if not isinstance(node, dict):
        return
    if (isinstance(node.get("verdict"), str) or isinstance(node.get("checks"), dict) or isinstance(node.get("candidate"), bool)) and _stats(node) is not None:
        yield path, node
        return
    for k, v in node.items():
        if isinstance(v, dict):
            yield from _entries(v, path + (str(k),))


def _years(st: dict) -> float | None:
    y = _num(st.get("years"), 2)
    if y:
        return y
    try:
        a, b = datetime.fromisoformat(str(st["from"])[:10]), datetime.fromisoformat(str(st.get("to") or "2025-06-30")[:10])
        return round((b - a).days / 365.25, 2)
    except (KeyError, ValueError):
        return None


# a sealed book that is close kin to one the final exam marked down: (the kin, their monthly correlation as docs/29 records it)
TWINS = {"ief_month_end": ("tlt_month_end", 0.91)}
RECENT_KEYS = ("recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "full_wf_sharpe")     # protocol v3.1 (docs/29), batch 19 on


def twin_caveat(data_dir: Path, name: str) -> str | None:
    """Plain words for a sealed book whose near twin already sat the final exam. Never changes a rating."""
    if name not in TWINS:
        return None
    kin, corr = TWINS[name]
    h = holdout_note(data_dir, kin) or {}
    sh = h.get("sharpe")
    return (f"Sealed, but close kin to {kin}: their monthly returns move together (correlation {corr:.2f}, docs/29), and {kin} "
            + (f"scored a Sharpe of {sh:.2f} on the final exam. " if isinstance(sh, (int, float)) else "has sat the final exam. ")
            + "Read this book's back-test as a second look at the same effect, not as a fresh one.")


def tests(data_dir: Path) -> list[dict]:
    """One row per stored test result, newest file first. Read only."""
    books = Path(data_dir) / "research" / "books"
    out = []
    files = sorted(books.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if books.exists() else []
    csvs = sorted(p.name for p in books.glob("*.csv")) if books.exists() else []     # listed once: a glob per row was half the page's time
    for f in files:
        d = _load(f)
        if not isinstance(d, dict) or f.stem.startswith(("holdout", "exam", "profit_factor")):      # exams and holdout looks are reports on a listed test, not tests
            continue
        spy_top = d.get("spy") if isinstance(d.get("spy"), dict) else None
        for path, v in _entries(d):
            st = _stats(v)
            name = path[-1] if path and path[-1] not in ("book", "result") else f.stem
            halves = st.get("halves_sharpe") if isinstance(st.get("halves_sharpe"), list) else v.get("halves_sharpe")
            halves = [_num(x) for x in halves] if isinstance(halves, list) and len(halves) == 2 else None
            spy = v.get("spy_same_window", st.get("spy_same_window"))
            if spy is None and spy_top is not None:
                spy = spy_top
            checks = v.get("checks") if isinstance(v.get("checks"), dict) else None
            csv = next((books / c for c in csvs if name in c[:-4]), None) if re.fullmatch(r"[\w.-]+", name) else None
            out.append({"id": f"{f.stem}:{'/'.join(path) or 'book'}", "file": f.stem, "name": name, "batch": d.get("batch") or f.stem,
                        "fingerprint": d.get("fingerprint"), "ran": datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).date().isoformat(),
                        "sharpe": _num(st.get("sharpe")), "cagr": _num(st.get("cagr"), 4), "max_dd": _num(st.get("max_dd"), 4),
                        "t": _num(st.get("t"), 2), "t_bar": _num(d.get("ledger_t_bar"), 2), "years": _years(st), "from": st.get("from"),
                        "halves": halves, "spy_sharpe": _num(spy), "spy_cagr": _num(v.get("spy_recent_cagr"), 4),
                        "spy_pf_monthly": _num(v.get("spy_pf_monthly_recent", st.get("spy_pf_monthly_recent")), 3),
                        "verdict": _verdict(v, checks), "rules_v2": _rules_v2(v, (d.get("regimes") or {}).get(name)),
                        "parts": [str(x) for x in v["books"]] if isinstance(v.get("books"), list) else list(MIX_PARTS.get(name, ())),
                        "trials_after": d.get("trials_after"), "pool_caveat": POOL_CAVEAT if f.stem.startswith(WIDE_POOL_FILES) else None,
                        "hindsight": _hindsight_label(v), "owner_veto": OWNER_VETO.get(name),
                        "checks": {k: bool(x) for k, x in checks.items()} if checks else None,
                        "recent": {k: _num(v.get(k, st.get(k))) for k in RECENT_KEYS}, "tier": next((v[k] for k in ("tier_v32", "tier") if isinstance(v.get(k), str)), None), "twin_caveat": twin_caveat(data_dir, name),
                        "holdout": "spent" if name in HOLDOUT_PARTS else "sealed", "_csv": csv,
                        "asset": "futures" if "futures" in (v.get("asset"), d.get("asset")) or f.stem in ASSET_BY_FILE else "stocks",
                        "asset_note": ASSET_BY_FILE.get(f.stem),
                        "futures": ({k: fu.get(k) for k in FUT_KEYS if fu.get(k) is not None} or None)
                        if isinstance((fu := v.get("futures") if isinstance(v.get("futures"), dict) else d.get("futures") if isinstance(d.get("futures"), dict)
                                       else (d.get("trade_stats") or {}).get(name) if isinstance(d.get("trade_stats"), dict) else None), dict) else None})   # batch 46 keeps its per-book trade figures under "trade_stats"
    return out


def holdout_note(data_dir: Path, name: str) -> dict | None:
    """What the one holdout look said about this book (blend_v6 and its parts only), as its script stored it."""
    if name not in HOLDOUT_PARTS:
        return None
    h = _load(Path(data_dir) / "research" / "books" / "holdout_v6.json")
    if not h:
        return {"ran": False}
    part = h.get("holdout") if name == "blend_v6" else next(
        (h[k][name] for k in ("parts_sharpe_holdout", "parts", "books") if isinstance(h.get(k), dict) and name in h[k]), None)
    return {"ran": True, "sharpe": _num((part or {}).get("sharpe")) if isinstance(part, dict) else _num(part),
            "spy_sharpe": _num((h.get("spy_holdout") or {}).get("sharpe")), "mix_verdict": h.get("verdict"),
            "from": (h.get("holdout") or {}).get("from"), "to": (h.get("holdout") or {}).get("to")}


def rate(t: dict, goal: float, dd_limit: float, beat_spy: bool) -> dict:
    """A 0-100 score and a letter for one test against the reader's goals. A reading aid, not a pass bar:

      40  Sharpe as a share of the goal
      20  steadiness: the weaker half of its history as a share of the whole
      15  significance: its t as a share of the trial ledger's bar today (the highest bar any stored test carries;
          2.0 when no file stores one)
      15  worst drop against the limit
      10  beat SPY's Sharpe over the same years

    A part that is not in data scores 0 and is listed. A book whose one holdout look failed, or a mix holding a part that
    was weak in that look, is capped at D, and an A
    is given only to a book that meets every goal the reader set (otherwise the best grade is B)."""
    s, parts, missing = t["sharpe"], [], []
    rec = t.get("recent") or {}
    recent = rec.get("recent_wf_sharpe")
    # protocol v3.1 (docs/29): the headline is the walk-forward Sharpe since 2020 where the test stores one;
    # otherwise the full-history Sharpe, labelled as such
    head = recent if recent is not None else s
    basis = "since 2020, walk-forward" if recent is not None else "full history (no walk-forward since 2020 in data)"
    spy_head = rec.get("spy_recent_sharpe") if recent is not None and rec.get("spy_recent_sharpe") is not None else t["spy_sharpe"]

    def clip(x):
        return max(0.0, min(1.0, x))
    parts.append((f"Sharpe against the goal ({'since 2020' if recent is not None else 'full history'})", 40, 40 * clip(head / goal) if goal > 0 else 0.0))
    if t["halves"] and None not in t["halves"]:
        parts.append(("Steady across both halves", 20, 20 * clip(min(t["halves"]) / s) if s > 0 else 0.0))
    else:
        parts.append(("Steady across both halves", 20, 0.0)); missing.append("the two halves")
    if t["t"] is not None:
        parts.append(("Unlikely to be luck", 15, 15 * clip(t["t"] / (t["t_bar"] or 2.0))))
    else:
        parts.append(("Unlikely to be luck", 15, 0.0)); missing.append("the t statistic")
    if t["max_dd"] is not None:
        parts.append(("Worst drop inside the limit", 15, 15.0 if t["max_dd"] >= dd_limit else 15 * clip(dd_limit / t["max_dd"])))
    else:
        parts.append(("Worst drop inside the limit", 15, 0.0)); missing.append("the worst drop")
    if spy_head is not None:
        parts.append(("Beat SPY over the same years", 10, 10.0 if head > spy_head else 0.0))
    else:
        parts.append(("Beat SPY over the same years", 10, 0.0)); missing.append("SPY over the same years")
    score = round(sum(p[2] for p in parts), 1)
    grade = next(g for cut, g in GRADES if score >= cut)
    capped = False
    ho = t.get("holdout_result")
    weak = [p_ for p_, r in (t.get("parts_holdout") or {}).items() if r and r.get("ran") and r.get("sharpe") is not None and r["sharpe"] < KEEP_FLOOR / 2]
    own = bool(ho and ho.get("ran") and ho.get("sharpe") is not None and ho["sharpe"] < KEEP_FLOOR / 2)
    if (own or weak) and grade in ("A", "B", "C"):
        grade, capped = "D", True
    capped_goal = False
    meets = {"sharpe": head >= goal, "max_dd": None if t["max_dd"] is None else t["max_dd"] >= dd_limit,
             "beat_spy": None if spy_head is None else head > spy_head}
    need = [meets["sharpe"], meets["max_dd"]] + ([meets["beat_spy"]] if beat_spy else [])
    if grade == "A" and not all(x is True for x in need):          # an A means it met every goal the reader set
        grade, capped_goal = "B", True
    return {"score": score, "grade": grade, "capped_by_holdout": capped, "weak_parts": weak, "capped_by_goals": capped_goal, "missing": missing,
            "parts": [{"what": w, "of": o, "points": round(p, 1)} for w, o, p in parts],
            "meets": meets, "meets_all": all(x is True for x in need), "basis": basis, "headline_sharpe": head}


def odds(t: dict, goal: float) -> dict | None:
    """Rough chance that the book's true Sharpe is at least the goal, from its own back-test alone: a normal curve
    around the measured Sharpe with standard error sqrt((1 + S^2 / 2) / years). It ignores that many ideas were
    tried, so it reads too high for the best of them; the page says so."""
    if t["sharpe"] is None or not t["years"] or t["years"] <= 0:
        return None
    se = math.sqrt((1 + t["sharpe"] ** 2 / 2) / t["years"])
    return {"std_error": round(se, 3), "range_95": [round(t["sharpe"] - 1.96 * se, 2), round(t["sharpe"] + 1.96 * se, 2)],
            "p_goal": round(1 - NormalDist(t["sharpe"], se).cdf(goal), 3), "p_positive": round(1 - NormalDist(t["sharpe"], se).cdf(0), 3)}


CHECK_WORDS = {"sharpe": "its Sharpe bar", "halves": "holding up in both halves of its history", "max_dd": "its worst-drop limit",
               "t": "the luck test (t against the trial ledger's bar)", "full_drawdown": "its full-history worst-drop limit",
               "beats_spy": "beating SPY", "beats_pool": "beating its own stock pool", "wf": "the walk-forward test"}


def explain(t: dict, goal: float) -> list[str]:
    """Why it worked or did not, in plain sentences built only from the stored numbers."""
    s, out = t["sharpe"], []
    span = f"over {t['years']:.1f} years" if t["years"] else "over its test window"
    vs = (f", against {t['spy_sharpe']:.2f} for SPY over the same years" if t["spy_sharpe"] is not None else "")
    out.append(f"It earned a Sharpe of {s:.2f} {span}{vs}. The goal is {goal:.1f}.")
    if t["checks"]:
        bad = [CHECK_WORDS.get(k, k.replace("_", " ")) for k, ok in t["checks"].items() if not ok]
        good = [CHECK_WORDS.get(k, k.replace("_", " ")) for k, ok in t["checks"].items() if ok]
        if bad:
            out.append("It did not pass: " + "; ".join(bad) + "." + (" It did pass: " + "; ".join(good) + "." if good else ""))
        else:
            out.append("It passed every bar set before the run: " + "; ".join(good) + ".")
    if t["halves"] and None not in t["halves"]:
        a, b = t["halves"]
        if b < a * 0.5 and a > 0.2:
            out.append(f"The edge faded: Sharpe {a:.2f} in the first half and {b:.2f} in the second. An idea that many people now trade often looks like this.")
        elif a > 0 and b > 0:
            out.append(f"It held up in both halves ({a:.2f} then {b:.2f}), which is what a real edge should do.")
        else:
            out.append(f"It lost in one half ({a:.2f} then {b:.2f}), so the full-period number hides a long bad stretch.")
    if t["t"] is not None:
        bar = t["t_bar"] or 2.0
        out.append(f"Its t is {t['t']:.2f} against a bar of {bar:.2f}" + (", so the result could easily be luck given how many ideas were tried." if t["t"] < bar
                                                                       else ", so luck alone is an unlikely explanation."))
    if t["max_dd"] is not None:
        out.append(f"Its worst drop was {t['max_dd']:.1%}.")
    ho = t.get("holdout_result")
    if ho and ho.get("ran"):
        out.append((f"Final exam on unseen data ({ho.get('from') or '2025-07-01'} to {ho.get('to') or '2026-11-30'}): Sharpe "
                    f"{ho['sharpe']:.2f}" if ho.get("sharpe") is not None else "Final exam on unseen data: this part's number is not in data")
                   + (f" against {ho['spy_sharpe']:.2f} for SPY" if ho.get("spy_sharpe") is not None else "")
                   + f". The five-book mix it belongs to: {ho.get('mix_verdict') or 'not in data'}. That look is spent and is never used to pick or reweight.")
    else:
        out.append("It has not been tested on the sealed final-exam data. Only a test that passes every bar earns that one look.")
    if t.get("parts"):
        out.append("It is a mix of: " + ", ".join(t["parts"]) + ".")
    if t.get("pool_caveat"):
        out.append(t["pool_caveat"])
    if t.get("twin_caveat"):
        out.append(t["twin_caveat"])
    for part, r in (t.get("parts_holdout") or {}).items():
        if r and r.get("ran") and r.get("sharpe") is not None:
            out.append(f"A warning: its part {part} was inside the one final-exam look and earned a Sharpe of only {r['sharpe']:.2f} there. "
                       f"That number is shown for honesty and is never used to pick or reweight.")
    return out


def ledger_files() -> list[Path]:
    """The trial ledger as committed: this checkout's docs/ledger.csv, and the test site's checkout (~/abg-next), which
    the ops timer pulls every 5 minutes, so the live site's count follows new ledger rows without a deploy."""
    here = Path(__file__).resolve().parents[2] / "docs" / "ledger.csv"
    return [p for p in dict.fromkeys([here, Path.home() / "abg-next" / "docs" / "ledger.csv"]) if p.exists()]


def family_trials() -> list[dict]:
    """Trials per idea family (docs/trial_families.json), counting only batches with a ledger row; display only."""
    f = Path(__file__).resolve().parents[2] / "docs" / "trial_families.json"
    if not f.exists():
        return []
    ran = {r.get("name") for r in _ledger_rows()}
    out = []
    for fam, per in json.loads(f.read_text()).get("families", {}).items():
        done = {b: n for b, n in per.items() if b in ran}
        out.append({"family": fam, "trials": sum(done.values()), "batches": len(done)})
    return out


def _rules_v2(v: dict, reg: dict | None) -> dict | None:
    """Bootstrap drawdown tier and size-neutral regime verdict a batch wrote itself (graded after Dec 12 2026)."""
    if not v.get("dd_tier") and (reg or {}).get("robust_old") is None:
        return None
    return {"dd_tier": v.get("dd_tier"), "dd_boot_median": _num(v.get("dd_boot_median"), 4), "dd_boot_p95": _num(v.get("dd_boot_p95"), 4),
            "regime": (reg or {}).get("robust"), "regime_old": (reg or {}).get("robust_old")}


def review_rules(f: Path) -> dict:
    """Older books, re-scored by review_rules_report (review changes 3 and 6, adopted Dec 12 2026): {csv name: rules_v2}.
    Display beside the old grade; the old grade is not rewritten."""
    out = {}
    try:
        with f.open(newline="") as fh:
            for r in _csv.DictReader(fh):
                if r.get("error"):
                    continue
                out[r["file"]] = {"dd_tier": r.get("dd_new"), "dd_tier_old": r.get("dd_old"), "dd_boot_median": _num(_float(r.get("dd_boot_median")), 4),
                                  "dd_boot_p95": _num(_float(r.get("dd_boot_p95")), 4), "regime": r.get("regime_new_1x") == "True",
                                  "regime_old": r.get("regime_old_1x") == "True"}
    except OSError:
        return {}
    return out


def _float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def ledger_count() -> int | None:
    """The highest trials_after in any ledger file found (read only); None when there is none."""
    import csv
    best = None
    for p in ledger_files():
        try:
            with p.open(newline="") as fh:
                rows = [r for r in csv.DictReader(fh) if str(r.get("trials_after") or "").strip().isdigit()]
            if rows:
                best = max(best or 0, int(rows[-1]["trials_after"]))
        except OSError:
            continue
    return best


# --------------------------------------------------------------------------- the queue of ideas (waits for a yes)
def _queue_file(data_dir: Path) -> Path:
    return Path(data_dir) / "research_bot" / "lab_requests.jsonl"


def queue(data_dir: Path) -> list[dict]:
    from .livemirror import lines as _mirror                    # live's requests show here at once (read-only)
    rows: dict[str, dict] = {}
    for line in _mirror(data_dir, _queue_file(data_dir)):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("id"):
            if "attach" in r:                                              # added files and notes pile up in order
                cur = rows.setdefault(r["id"], {"id": r["id"]})
                cur["attachments"] = cur.get("attachments", []) + [r["attach"]]
                continue
            rows[r["id"]] = {**rows.get(r["id"], {}), **r}                # later lines update a request's status
    led = _ledger_rows()
    for r in rows.values():
        row = next((x for x in led if f"lab:{r['id']}" in str(x.get("note") or "")), None)
        if row is not None:
            r["status"], r["ledger_row"] = "registered and run", {k: row.get(k) for k in ("name", "trials_added", "trials_after", "recorded_at")}
            r["note"] = f"Run as {row.get('name')}: {row.get('trials_added')} trials, ledger now {row.get('trials_after')}. Its result shows on the Strategies tab."
        elif r.get("status") == "approved" and not r.get("card", {}).get("buildable"):
            r["note"] = "Approved, and waiting for a person: its test has to be written by hand, registered and queued."
    try:
        from . import builder as BD
        bs = BD.builds(data_dir)
        for r in rows.values():        # an approved build whose file is not where the runner looks (approved on live before
            if r.get("status") != "approved" or not (r.get("card") or {}).get("buildable"):      # Dec 7 2026): put it there, once
                continue
            shared = BD.builds_dir(data_dir) / f"{r['id']}.json"
            if r["id"] not in bs:
                bs[r["id"]] = BD.save_build(data_dir, r["id"], r["card"], r.get("decided_by") or "admin")
            elif bs[r["id"]].get("status") == "approved" and not shared.exists():
                shared.write_text(json.dumps(bs[r["id"]], indent=1))
    except (OSError, ValueError):
        bs = {}
    for r in rows.values():
        if (r.get("card") or {}).get("buildable") and r.get("draft") and r["draft"].get("family") == "other":
            r["draft"] = {**r["draft"], "family_words": r["card"].get("kind_words") or r["draft"]["family_words"]}
        b = bs.get(r["id"])
        if b is None:
            continue
        r["build"] = {k: b.get(k) for k in ("status", "fingerprint", "result", "summary", "error", "ran_at")}
        if b.get("status") == "done" and r.get("status") != "registered and run":
            r["status"] = "built and run"
            r["note"] = "Built and run by the Lab's test engine (untested engine). Its card is on the Strategies tab as lab_" + r["id"] + "."
        elif b.get("status") == "failed":
            r["note"] = "The build failed: " + str(b.get("error") or "see the runner log")[:200]
        elif b.get("status") == "approved":
            r["note"] = "Approved. The batch runner on the test site builds and runs it ahead of the next research batch."
    linked = _linked_batches()
    names = {str(x.get("name")) for x in led}
    for r in rows.values():
        r["title"] = _title(r)
        b = (linked.get(r["id"]) or linked.get(r["title"].strip().lower())           # by id, by title, or by the title's hash
             or linked.get("t:" + hashlib.sha256(r["title"].strip().lower().encode()).hexdigest()[:12]))   # ("t:<12 hex>": keeps a private title out of the public repo)
        if b and r.get("status") == "approved":                # a research thread wrote its test and queued it as this batch
            r["batch"] = b
            if b in names:
                r["status"], r["note"] = "registered and run", f"Run as {b}. Its result shows on the Strategies tab."
        r["next"] = _next_step(r)
    return sorted(rows.values(), key=lambda r: r.get("at") or "", reverse=True)


def _ledger_rows() -> list[dict]:
    import csv
    out = []
    for p in ledger_files():
        try:
            with p.open(newline="") as fh:
                out += list(csv.DictReader(fh))
        except OSError:
            continue
    return out


def _append(data_dir: Path, row: dict) -> None:
    f = _queue_file(data_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a") as fh:
        fh.write(json.dumps(row) + "\n")


# "Ask the Lab" (QuantPad-style front door): an idea typed in plain words gets a draft read straight away: which family
# of tests it looks like, the data it needs (and what is not in data), how many trials it would add to the ledger and the
# evidence bar it would then have to clear. The draft is keyword matching, not a model, and it changes no rule: the idea
# still waits for an admin's yes, then a written rule, a fingerprint and a ledger row before anything runs.
FAMILIES = (
    ("calendar", ("month-end", "month end", "turn of the month", "holiday", "weekday", "seasonal", "january", "fomc", "calendar"),
     "Calendar timing (like the month-end bond trade)", "daily ETF closes: in data"),
    ("filings", ("8-k", "10-k", "10-q", "filing", "sec ", "edgar", "insider", "form 4", "dilution", "share sale", "late filer"),
     "SEC filing events (like the late-filer and share-sale shorts)", "EDGAR filing index and daily stock closes: in data"),
    ("intraday", ("intraday", "minute", "opening range", "gap", "first hour", "last hour", "vwap", "5-min", "5 min"),
     "Intraday (Day desk)", "5-minute bars for SPY, QQQ and IWM: in data; 1-minute stock bars: being downloaded"),
    ("momentum", ("momentum", "trend", "moving average", "200-day", "breakout", "relative strength", "best performing", "winners"),
     "Momentum or trend", "daily closes: in data"),
    ("reversal", ("reversal", "mean reversion", "oversold", "rsi", "losers", "pullback", "dip"),
     "Short-term reversal", "daily closes: in data"),
    ("sector", ("sector", "industry", "rotation", "xl"),
     "Sector or ETF rotation", "sector ETF closes: in data"),
    ("bonds", ("bond", "treasur", "tlt", "ief", "yield", "rates"),
     "Bonds and rates", "TLT, IEF and T-bill rates: in data"),
    ("earnings", ("earnings", "eps", "guidance", "surprise", "analyst"),
     "Earnings and analysts", "earnings dates: partly in data; analyst estimates: not in data"),
    ("sentiment", ("sentiment", "news", "mood", "twitter", "reddit", "headline"),
     "Sentiment and news", "the market mood engine: in data from Dec 2026 only; news history: not in data"),
    ("ml", ("machine learning", "ml ", "model", "neural", "random forest", "gradient", "xgboost", "predict"),
     "Machine-learning ranker", "daily closes and volumes: in data"),
)
NOT_IN_DATA = (("option", "options prices"), ("crypto", "crypto prices"), ("bitcoin", "crypto prices"), ("future", "futures prices"),
               ("forex", "currency prices"), ("fx ", "currency prices"), ("short interest", "short interest"), ("borrow", "borrow fees"))
MAX_VARIANTS = 12


def bar_at(trials: int, alpha: float = 0.05) -> float:
    """The two-sided Bonferroni t bar at a ledger count (the evidence bar every test must clear; docs/29)."""
    return round(NormalDist().inv_cdf(1 - alpha / (2 * max(1, int(trials)))), 3)


def draft(idea: str, variants: int = 1, ledger_now: int | None = None) -> dict:
    low = f" {str(idea or '').lower()} "
    hits = [(k, words, label, data) for k, keys, label, data in FAMILIES for words in [[w for w in keys if w in low]] if words]
    fam = max(hits, key=lambda h: len(h[1])) if hits else None
    from .builder import nq_es
    missing = sorted({what for w, what in NOT_IN_DATA if w in low and not (what == "futures prices" and nq_es(low))})
    v = max(1, min(MAX_VARIANTS, int(variants or 1)))
    n0 = ledger_now if ledger_now is not None else ledger_count()
    return {"family": fam[0] if fam else "other", "family_words": fam[2] if fam else "Not like any family tried so far: it will need a new test script",
            "data": fam[3] if fam else "to be checked when it is written up", "not_in_data": missing, "trials": v,
            "ledger_before": n0, "ledger_after": None if n0 is None else n0 + v,
            "bar_now": None if n0 is None else bar_at(n0), "bar_after": None if n0 is None else bar_at(n0 + v),
            "note": ("Each variant counts as one trial, and every trial raises the bar for all tests. "
                     "Fewer, sharper variants keep the bar lower.")}


def _title(r: dict) -> str:
    """A short name for a queued idea: the one given, else the first file's name, else the idea's first words."""
    if str(r.get("title") or "").strip():
        return " ".join(str(r["title"]).split())[:80]
    src = r.get("source") or {}
    name = next((f.get("file") for f in src.get("files") or [] if f.get("file")), None) or src.get("file")
    if name:
        stem = re.sub(r"^[0-9a-f]{16}_", "", str(name)).rsplit(".", 1)[0]
        return re.sub(r"[_\-]+", " ", stem).strip()[:80] or "Uploaded strategy"
    kw = str((r.get("card") or {}).get("kind_words") or "")
    if (r.get("card") or {}).get("buildable") and ":" in kw:
        return f"{kw.split(':')[0]} build"[:80]
    words = str(r.get("idea") or "").split()
    return (" ".join(words[:9]) + ("…" if len(words) > 9 else ""))[:80] or "Untitled idea"


def _linked_batches() -> dict:
    """docs/batch_queue.json entries may carry "lab": a queued idea's id, its exact title, or "t:" + the first 12 hex characters of
    sha256(title in lower case) when the title must not appear in the public repo. Maps each to the batch name."""
    try:
        q = json.loads((Path(__file__).resolve().parents[2] / "docs" / "batch_queue.json").read_text())
    except (OSError, ValueError):
        return {}
    return {str(e["lab"]).strip().lower() if len(str(e["lab"])) != 10 or " " in str(e["lab"]) else str(e["lab"]): str(e.get("name"))
            for e in q if isinstance(e, dict) and e.get("lab")} | {str(e["lab"]).strip().lower(): str(e.get("name")) for e in q if isinstance(e, dict) and e.get("lab")}


def _next_step(r: dict) -> dict:
    """Plain words for what happens to a queued idea next, and who does it: 'you', 'the Lab' (by itself) or 'a person'."""
    st, card = r.get("status"), r.get("card") or {}
    b = (r.get("build") or {}).get("status")
    if st == "waiting for approval":
        return {"who": "you", "words": "Waiting for your Approve or Deny. Nothing runs until then."}
    if st == "denied":
        return {"who": "nobody", "words": "Denied. It will not run."}
    if st in ("registered and run", "built and run") or b == "done":
        return {"who": "nobody", "words": "Done. Its result is on the Strategies tab."}
    if b == "failed":
        return {"who": "a person", "words": "The build failed. It needs a look before it can run again."}
    if r.get("batch"):
        return {"who": "the Lab", "words": f"Its test is written and registered as {r['batch']}. It runs by itself on the test site when its turn comes, "
                                           "and the result then shows here and on the Strategies tab. Nothing for you to do."}
    if card.get("buildable"):
        return {"who": "the Lab", "words": "On the test site it goes ahead of the next research batch, usually within the hour. "
                                           "The result then shows here and on the Strategies tab."}
    if card.get("intraday") or "intraday" in str((r.get("draft") or {}).get("family") or ""):
        return {"who": "a person", "words": "Will not run by itself. It trades inside the day, so a research thread has to write its test by hand on "
                                            "minute bars (QQQ, SPY and IWM are in data, and NQ and ES futures 1-minute bars from 2020; other futures are not). "
                                            "Once written and registered, the batch runner runs it."}
    return {"who": "a person", "words": "Will not run by itself. None of the Lab's five engines fits it, so a research thread has to write its test by hand, "
                                        "register it with a fingerprint and a ledger row, and queue it. The batch runner then runs it."}


def rename(data_dir: Path, rid: str, title: str = "", by: str = "") -> dict:
    """Give a queued idea a title and an author (one log line; the idea itself is unchanged)."""
    if not any(r["id"] == rid for r in queue(data_dir)):
        raise KeyError(rid)
    upd = {"id": rid}
    if " ".join(str(title or "").split()):
        upd["title"] = " ".join(str(title).split())[:80]
    if " ".join(str(by or "").split()):
        upd["by"] = " ".join(str(by).split())[:40]
    if len(upd) == 1:
        raise ValueError("Give a title or a name.")
    _append(data_dir, upd)
    return upd


def add_request(data_dir: Path, idea: str, by: str, goals: dict | None = None, variants: int = 1, parent: str | None = None,
                card: dict | None = None, source: dict | None = None, title: str | None = None) -> dict:
    """``card`` is a strategy card from the builder (read from a summary, a document or by hand). A buildable card is
    built by the general test engine after an admin's yes, with no hand-written script; one trial."""
    from . import builder as BD
    idea, by = " ".join(str(idea or "").split())[:MAX_IDEA], " ".join(str(by or "").split())[:40]
    if card and len(idea) < 12:
        idea = BD.describe({**BD.normalize(card)[0], "intraday": bool(card.get("intraday"))})[:MAX_IDEA]
    if len(idea) < 12:
        raise ValueError("Describe the idea in a sentence or two.")
    row = {"id": uuid.uuid4().hex[:10], "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "by": by or "not given",
           "idea": idea, "goals": goals or {}, "status": "waiting for approval",
           "parent": str(parent)[:200] if parent else None, "draft": draft(idea, variants),
           "note": "Not run. If approved it is registered in docs/29 with a fingerprint and counted as a trial before it runs."}
    if " ".join(str(title or "").split()):
        row["title"] = " ".join(str(title).split())[:80]
    if card:
        c = BD.finish(card)
        row["card"] = {k: c.get(k) for k in ("kind", "params", "words", "kind_words", "data", "buildable", "fingerprint", "not_in_data", "notes", "intraday", "why")}
        row["source"] = _source(source)
        if c["buildable"]:
            row["draft"] = {**row["draft"], "family": c["kind"], "family_words": c["kind_words"], "data": c["data"], "trials": 1, "ledger_after": None if row["draft"]["ledger_before"] is None else row["draft"]["ledger_before"] + 1,
                            "bar_after": None if row["draft"]["ledger_before"] is None else bar_at(row["draft"]["ledger_before"] + 1)}
            row["note"] = ("Not run. If approved, the Lab's test engine builds it from this card (one trial): it is registered with a "
                           "fingerprint, the ledger count and the bar before any return is computed. Untested engine.")
        else:
            row["note"] = "Not run. The Lab cannot build this kind by itself: if approved it needs a new test script, written and registered by hand."
    elif source:
        row["source"] = _source(source)
    _append(data_dir, row)
    return row


def _files(files) -> list[dict]:
    return [{k: str(f.get(k))[:200] for k in ("file", "sha", "kind", "summary", "could_not_read") if f.get(k) is not None}
            for f in (files or [])[:10] if isinstance(f, dict)]


def _source(source: dict | None) -> dict:
    """Where a strategy came from: one file, or several files plus notes (each file's kind and, for a log, its check)."""
    src = {k: str(v)[:200] for k, v in (source or {}).items() if k in ("file", "sha", "kind")}
    if isinstance((source or {}).get("files"), list):
        src["files"] = _files(source["files"])
    if (source or {}).get("notes"):
        src["notes"] = str(source["notes"])[:4000]
    return src


def attach(data_dir: Path, rid: str, files: list, notes: str = "", by: str = "") -> dict:
    """Add files and notes to a queued strategy: one log line; the queue keeps every attachment in order."""
    if not any(r["id"] == rid for r in queue(data_dir)):
        raise KeyError(rid)
    fs, notes = _files(files), str(notes or "").strip()[:4000]
    if not fs and not notes:
        raise ValueError("Add a file or a note.")
    att = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "by": " ".join(str(by or "").split())[:40] or "not given",
           "files": fs, "notes": notes}
    _append(data_dir, {"id": rid, "attach": att})
    return {"id": rid, "attached": att}


def decide(data_dir: Path, rid: str, decision: str, by: str = "") -> dict:
    if decision not in ("approved", "denied"):
        raise ValueError("decision must be approved or denied")
    cur = next((r for r in queue(data_dir) if r["id"] == rid), None)
    if cur is None:
        raise KeyError(rid)
    if cur["status"] != "waiting for approval":
        raise ValueError(f"already {cur['status']}")
    upd = {"id": rid, "status": decision, "decided_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "decided_by": " ".join(str(by or "").split())[:40] or "admin",
           "note": ("Approved to be written up and registered. It still has not run." if decision == "approved" else "Denied. It will not run.")}
    if decision == "approved" and (cur.get("card") or {}).get("buildable"):
        from . import builder as BD
        BD.save_build(data_dir, rid, cur["card"], upd["decided_by"])
        upd["note"] = "Approved. The batch runner on the test site builds and runs it when its turn comes (one trial). It still has not run."
    _append(data_dir, upd)
    return {**cur, **upd}


# --------------------------------------------------------------------------- cards: plain names, groups, why not a pass
PLAIN = {**WATCH_NAMES, **{k[0]: k[1] for k in KEPT}, "blend_v22": "Kept mix + late-filer short (first version)",
         "ief_month_end": "Medium-term Treasuries at month end", "crisis_off": "Desk rules with crisis mode off"}
PAPER_ALIAS = {"batch21:tests/stock6/own_verdict/blend": "blend_v6_clean"}       # a result stored under a short key that the paper tracker follows by another id
GROUP_WORDS = {"proven": "Proven on the back-test", "hindsight": "Passed, but picked with hindsight",
               "promising": "Promising, not passing", "failed": "Failed"}
GROUP_WORDS_HIDDEN = "Hidden by you"
GROUP_MEANING = {"hidden": "Taken off the lists above by an admin. The record and verdict are unchanged; show one again from its page.","proven": "Cleared every bar set before it ran, at both goals, with no warning. Paper trading is still its final exam.",
                 "hindsight": "Cleared the bars, but part of it was chosen after its result was known, so the pass is not counted. Paper trading decides.",
                 "promising": "Good enough to keep watching (a Sharpe of 1.0 or better, or on paper), but short of a bar. Each card says which.",
                 "failed": "Failed its own bars, fell short of the keeping floor, or was marked down by a final exam."}
ALPACA_BOOKS = ("tlt_month_end", "rebal_flow_ls", "blend_flow_long")     # scripts/paper_alpaca.py mirrors these three only
PAPER_START = 100_000.0


def _paper_id(t: dict) -> str:
    return PAPER_ALIAS.get(t["id"], t["name"])


def paper_record(data_dir: Path, bid: str) -> dict | None:
    """What the nightly paper tracker has stored for this book (research/paper/<id>.json), as stored. None when it follows no such book."""
    if not re.fullmatch(r"[\w.-]+", bid):
        return None
    rec = _load(Path(data_dir) / "research" / "paper" / f"{bid}.json")
    if not isinstance(rec, dict) or "track_from" not in rec:
        return None
    return {k: rec.get(k) for k in ("track_from", "as_of", "sessions", "total_return")}


def _paper_file(data_dir: Path) -> Path:
    return Path(data_dir) / "research_bot" / "lab_paper.jsonl"


def paper_approvals(data_dir: Path) -> dict:
    """The under-test paper accounts an admin started from the Lab: an append-only, hash-chained log, one line per book.
    Returns {"books": {book id: line}, "chain_ok": bool}. Nothing here places an order."""
    from .livemirror import twin
    f, books, prev, ok = _paper_file(data_dir), {}, "", True

    def chain(lines: list[str], from_live: bool) -> tuple[str, bool]:
        p, good = "", True
        for line in lines:
            try:
                r = json.loads(line)
            except ValueError:
                good = False
                continue
            body = {k: v for k, v in r.items() if k != "hash"}
            if r.get("prev") != p or r.get("hash") != hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]:
                good = False
            p = r.get("hash") or p
            if r.get("book") and r["book"] not in books:
                books[r["book"]] = {**r, "from_live": True} if from_live else r
        return p, good

    prev, ok = chain(f.read_text().splitlines() if f.exists() else [], False)      # this site's own chain (new lines go on it)
    lv = twin(data_dir, f)
    if lv is not None:                                                             # live's chain, checked on its own
        try:
            ok = chain(lv.read_text().splitlines(), True)[1] and ok
        except OSError:
            pass
    return {"books": books, "chain_ok": ok, "head": prev or None}


def under_test_value(data_dir: Path, bid: str, approved_at: str, spans: list | None = None) -> dict:
    """The under-test account's value: $100,000 grown by the tracker's daily returns for sessions after the approval day.
    Computed from research/paper/<id>.csv; "not in data" (None) until the tracker stores a session after that day."""
    out = {"start_equity": PAPER_START, "since": approved_at[:10], "sessions": 0, "value": None, "total_return": None, "as_of": None}
    f = Path(data_dir) / "research" / "paper" / f"{bid}.csv"
    if not re.fullmatch(r"[\w.-]+", bid) or not f.exists():
        return out
    v = 1.0
    with f.open() as fh:
        for row in _csv.reader(fh):
            if len(row) < 2 or row[0][:10] <= approved_at[:10] or (spans and PD.sat_out(row[0][:10], spans)):
                continue
            try:
                v *= 1.0 + float(row[1])
            except ValueError:
                continue
            out["sessions"] += 1
            out["as_of"] = row[0][:10]
    if out["sessions"]:
        out["value"], out["total_return"] = round(PAPER_START * v, 2), round(v - 1.0, 6)
    return out


def approve_paper(data_dir: Path, test_id: str, by: str = "") -> dict:
    """Start an under-test paper account for one listed test. Paper only: it writes one log line and never an order."""
    t = next((x for x in view(data_dir)["tests"] if x["id"] == test_id), None)
    if t is None:
        raise KeyError(test_id)
    bid, cur = t["card"]["paper_id"], paper_approvals(data_dir)
    if bid in cur["books"]:
        raise ValueError("This book already has an under-test paper account.")
    if not t["card"]["can_approve"]:
        raise ValueError("Only a test in the close-to-the-goal group is started from here.")
    row = {"book": bid, "test_id": test_id, "name": PLAIN.get(bid, t["name"].replace("_", " ")), "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "by": " ".join(str(by or "").split())[:40] or "admin", "start_equity": PAPER_START, "label": "under test", "paper_only": True,
           "sent_to_broker": False, "tracked": paper_record(data_dir, bid) is not None or bid in WATCH_NAMES, "prev": cur["head"] or ""}
    row["hash"] = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()[:16]
    f = _paper_file(data_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a") as fh:
        fh.write(json.dumps(row) + "\n")
    return row


def _hidden_file(data_dir: Path) -> Path:
    return Path(data_dir) / "research_bot" / "lab_hidden.jsonl"


def hidden(data_dir: Path) -> dict:
    """Tests an admin hid from the Lab's lists, {test id: the hide line}. Hiding is a view choice: the record, the
    verdict and the trial count are untouched, and a hidden test can be shown again."""
    from .livemirror import lines as _mirror
    out: dict = {}
    rows = []
    for line in _mirror(data_dir, _hidden_file(data_dir)):       # live's hide/show lines count here too, in time order
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            rows.append(r)
    for r in sorted(rows, key=lambda r: str(r.get("at") or "")):
        if r.get("id") and r.get("action") == "hide":
            out[r["id"]] = r
        elif r.get("id") and r.get("action") == "show":
            out.pop(r["id"], None)
    return out


def set_hidden(data_dir: Path, test_id: str, hide: bool, by: str = "") -> dict:
    if test_id not in {t["id"] for t in tests(data_dir)}:
        raise KeyError(test_id)
    if (test_id in hidden(data_dir)) == hide:
        raise ValueError("This test is already hidden." if hide else "This test is not hidden.")
    row = {"id": test_id, "action": "hide" if hide else "show", "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "by": " ".join(str(by or "").split())[:40] or "admin"}
    f = _hidden_file(data_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open("a") as fh:
        fh.write(json.dumps(row) + "\n")
    return row


def stop_paper(data_dir: Path, test_id: str, stop: bool, by: str = "") -> dict:
    """Stop or resume the paper trading of the book behind one listed test. History is kept; nothing is ordered."""
    t = next((x for x in view(data_dir)["tests"] if x["id"] == test_id), None)
    if t is None:
        raise KeyError(test_id)
    c = t["card"]
    if c["paper_status"] == "none":
        raise ValueError("This test has no paper account to stop.")
    return PD.set_stop(data_dir, c["paper_id"], stop, by)


PF_PART_WORDS = {"monthly_at_least_2": "monthly profit factor under 2.0", "above_spy_profit_factor": "profit factor not above SPY's",
                 "return_above_spy": "return a year not above SPY's", "drop_within_20": "worst drop deeper than 20%"}


def _why_not(t: dict, goal: float) -> str:
    """One plain line on why this is not a pass (or that it is), from the stored numbers only."""
    r, head = t["rating"], t["headline"]
    if r["capped_by_holdout"]:
        return ("Its part" + ("s " if len(r["weak_parts"]) > 1 else " ") + ", ".join(r["weak_parts"]) + " did badly on unseen data." if r["weak_parts"]
                else "It failed its one final exam on unseen data.")
    if t.get("owner_veto"):
        miss = ([f"Sharpe {head:.2f} under the {goal:.1f} goal"] if head is not None and head < goal else []) + (
            [f"alpha t {t['t']:.2f} under the bar {t['t_bar']:.2f}"] if t["t"] is not None and t["t_bar"] and t["t"] < t["t_bar"] else []) + (
            [f"worst drop {t['max_dd']:.0%} past {DD_LIMIT:.0%}"] if t.get("max_dd") is not None and t["max_dd"] < DD_LIMIT else [])
        return ("Shown as a pass by owner veto (Toluwani), with hindsight. By the rules it is not a pass"
                + (": " + "; ".join(miss) if miss else "") + ". Forward paper is its exam.")
    if t["verdict"] == "passes" and t.get("hindsight"):
        return ("Cleared the back-test bars, but its own registration labels it hindsight: a part was picked after its result was known. "
                "Unverified; paper trading is its exam.")
    if t["verdict"] == "passes" and head is not None and head >= goal and not t["pf_goal"]["meets"]:
        g = t["pf_goal"]
        return ("Passed the bars set before it ran, but not the profit factor goal: "
                + "; ".join([PF_PART_WORDS[k] for k in g["fails"]] + [PF_PART_WORDS[k] + " is not in data" for k in g["not_in_data"]]) + ".")
    if t["verdict"] == "passes":
        return ("Passed every bar set before it ran." if head is not None and head >= goal
                else f"Passed its own bars, but its Sharpe of {head:.2f} is under the {goal:.1f} goal." if head is not None else "Passed its own bars.")
    if head is not None and head < KEEP_FLOOR and t["verdict"] != "candidate, not a pass":
        return f"Its Sharpe of {head:.2f} is under the keeping floor of {KEEP_FLOOR:.1f}."
    if t["t"] is not None and t["t_bar"] and t["t"] < t["t_bar"]:
        return (f"Evidence score {t['t']:.2f} is under the bar of {t['t_bar']:.2f}"
                + (f" that {t['ledger']} trials set" if t.get("ledger") else "") + ", so luck is not ruled out.")
    if head is not None and head < goal:
        return f"Its Sharpe of {head:.2f} is under the {goal:.1f} goal."
    bad = [CHECK_WORDS.get(k, k.replace("_", " ")) for k, ok in (t["checks"] or {}).items() if not ok]
    return ("It did not pass: " + "; ".join(bad[:2]) + ".") if bad else "It did not pass its own bars."


_FAN_CACHE: dict = {}
LIGHTS = {"proven": ("green", "Passed every bar set before it ran"), "hindsight": ("amber", "Passed, but picked with hindsight"),
          "promising": ("amber", "Promising: short of a bar, see why"), "failed": ("red", "Failed its registered bars")}


def card_fan(csv: Path | None) -> dict | None:
    """One-year Monte Carlo band for a card: 5th, 50th and 95th percentile growth of $1 by month, and the share of
    one-year paths that lose money. 500 paths in 21-day blocks from the book's own back-test days (desks.fan)."""
    if csv is None:
        return None
    try:
        key = (str(csv), csv.stat().st_mtime)
    except OSError:
        return None
    if key not in _FAN_CACHE:
        f = fan(csv, paths=500)
        _FAN_CACHE[key] = None if f is None else {k: f[k] for k in ("p5", "p50", "p95", "losing_year", "paths")}
    return _FAN_CACHE[key]


def _card(data_dir: Path, t: dict, goal: float, approved: dict, stops: dict | None = None, hid: dict | None = None) -> dict:
    bid = _paper_id(t)
    stops, hid = stops or {}, hid or {}
    spans = PD.paused_spans(stops.get(bid, []))
    halted = bool(spans) and spans[-1][1] is None
    rec, r = paper_record(data_dir, bid), t["rating"]
    head = t["headline"]
    ok = t["verdict"] in ("passes", "candidate, not a pass") and not r["capped_by_holdout"]
    old = ("close" if ok and head is not None and head >= KEEP_FLOOR else
           "kept" if rec is not None or bid in approved or t["verdict"] == "passes" else "closed")
    badge = ("pass" if t["verdict"] == "passes" and not t.get("hindsight") and not r["capped_by_holdout"] and head is not None and head >= goal
             and t["pf_goal"]["meets"] else
             "closed" if old == "closed" else "candidate")
    # four plain sections (Toluwani's yes, Dec 5 evening): wording and grouping only, the verdicts are unchanged
    group = ("proven" if badge == "pass" else "hindsight" if (t["verdict"] == "passes" and t.get("hindsight")) or t.get("owner_veto") else
             "failed" if old == "closed" else "promising")
    ap = approved.get(bid)
    paper = ("alpaca" if bid in ALPACA_BOOKS else "internal") if (rec is not None or ap is not None) else "none"
    return {"paper_id": bid, "plain_name": PLAIN.get(bid, t["name"].replace("_", " ")), "group": group, "badge": badge,
            "why_not": _why_not(t, goal), "paper": rec,
            "under_test": None if ap is None else {**{k: ap.get(k) for k in ("at", "by", "label", "tracked")}, **under_test_value(data_dir, bid, ap["at"], spans)},
            "paper_status": paper, "paper_words": ("Paper stopped" if halted and paper != "none" else
                                                   {"alpaca": "On paper: Alpaca and DAISY", "internal": "On paper: inside DAISY", "none": "Not on paper"}[paper]),
            "paper_stopped": None if not (halted and paper != "none") else {"at": stops[bid][-1]["at"], "by": stops[bid][-1].get("by"), "last_session_in": spans[-1][0]},
            "can_stop": paper != "none" and not halted, "can_resume": paper != "none" and halted,
            "hidden": None if t["id"] not in hid else {"at": hid[t["id"]].get("at"), "by": hid[t["id"]].get("by")},
            "can_approve": old == "close" and ap is None,
            "light": {"color": LIGHTS[group][0], "words": LIGHTS[group][1]}, "fan_1y": card_fan(t.get("_csv"))}


# --------------------------------------------------------------------------- the page
def _with_spy(data_dir: Path, csv: Path, fan_: dict | None, futures: bool = False) -> dict:
    """SPY over the same history as the picked test (growth of 1 by month, read-only from the local bar store), and
    the projection's realistic and SPY lines. Missing SPY bars read not in data."""
    from .desks import fan_extras
    from .paper_desk import spy_closes
    out: dict = {"spy_curve": None, "nq_curve": None}
    try:
        import pandas as pd
        r = pd.read_csv(csv, index_col=0, parse_dates=True)["ret"].dropna()
    except Exception:
        return out
    px = spy_closes(Path(data_dir), str(r.index[0].date()))
    spy_r = None
    if px:
        s = pd.Series(px, dtype=float)
        s.index = pd.to_datetime(s.index)
        spy_r = s.pct_change().reindex(r.index).dropna()
        if len(spy_r) >= 0.9 * len(r):
            g = (1 + spy_r).cumprod().groupby(spy_r.index.to_period("M")).last()
            step = max(1, len(g) // 240)
            out["spy_curve"] = [[str(k), round(float(v), 4)] for k, v in list(g.items())[::step]]
        else:
            spy_r = None
    if futures:                                          # futures: NQ buy and hold is the main comparison (his ask, Dec 8 2026)
        nq = PD.nq_returns(Path(data_dir).joinpath(*PD.NQ_FILE))
        q = pd.Series({pd.Timestamp(k): v for k, v in nq.items()}, dtype=float).reindex(r.index).dropna() if nq else None
        if q is not None and len(q) >= 0.9 * len(r):
            g = (1 + q).cumprod().groupby(q.index.to_period("M")).last()
            out["nq_curve"] = [[str(k), round(float(v), 4)] for k, v in list(g.items())[::max(1, len(g) // 240)]]
    if fan_:
        fan_.update(fan_extras(r.to_numpy(), None if spy_r is None else spy_r.to_numpy()))
    return out


def view(data_dir: Path, goal: float = GOAL_SHARPE, dd_limit: float = DD_LIMIT, beat_spy: bool = True, detail: str | None = None) -> dict:
    goal, dd_limit = max(0.1, min(5.0, float(goal))), max(-0.95, min(-0.01, float(dd_limit)))
    rows = tests(data_dir)
    fams = explained()["families"]
    soft = {(m.get("batch"), m.get("book")): m.get("tier_soft") for m in (_load(Path(data_dir) / "research" / "books" / "drop_tier_report.json") or {}).get("moved") or []}
    anchors = (_load(Path(data_dir) / "research" / "books" / "borrow_cost_report.json") or {}).get("anchors") or {}
    requoted = (_load(Path(data_dir) / "research" / "books" / "regraded" / "grades.json") or {}).get("books") or {}
    rv2 = review_rules(Path(data_dir) / "research" / "books" / "review_rules_report.csv")
    for t in rows:
        es = ((anchors.get(t["name"]) or {}).get("variants") or {}).get("est_spread") or {}
        t["spread"] = {"recent": _num(es.get("recent_wf_sharpe")), "full": _num(es.get("full_wf_sharpe"))} if es else None   # per-stock spreads (his card, Dec 8)
        t["rules_v2"] = t.get("rules_v2") or rv2.get(f"{t['file']}_{t['name']}.csv")
        t["requoted"] = requoted.get(f"{t['file']}_{t['name']}")        # old and new grade with the price filter on that day's quoted price (his yes, Dec 25 2026)
        t["soft_drop"] = soft.get((t["file"], t["name"]))         # "passes (soft drop)": every mark but a -20% to -25% drop (his yes, Dec 8 2026)
        t["explained"] = _explain_for(t, fams)
        t["hold"] = hold_style(t) if t["asset"] == "futures" else None
    ledger_bar = max((t["t_bar"] for t in rows if t["t_bar"]), default=None)     # the trial ledger's bar today applies to every test
    for t in rows:
        t["t_bar_own"], t["t_bar"] = t["t_bar"], ledger_bar or t["t_bar"]
        t["holdout_result"] = holdout_note(data_dir, t["name"])
        t["parts_holdout"] = {p_: holdout_note(data_dir, p_) for p_ in t["parts"] if p_ in HOLDOUT_PARTS and p_ != t["name"]} or None
        if t["parts_holdout"] and t["holdout"] == "sealed":
            t["holdout"] = "parts spent"
        t["rating"] = rate(t, goal, dd_limit, beat_spy)
        t["odds"] = odds(t, goal)
        t["gap_to_goal"] = _num(t["sharpe"] - goal)
        t["has_series"] = t["_csv"] is not None
        t["pf"] = profit_factor(t["_csv"])
        if t["pf"] is not None and t["pf"].get("spy_monthly") is None and t.get("spy_pf_monthly") is not None:
            t["pf"] = {**t["pf"], "spy_monthly": t["spy_pf_monthly"], "spy_basis": "SPY's monthly profit factor stored by the run itself"}
        t["pf_goal"] = pf_goal(t["pf"], t["cagr"], t["spy_cagr"], t["max_dd"])
        t["profit_x"] = profit_x((t["pf"] or {}).get("avg_month"), t["cagr"])
    rows.sort(key=lambda t: ("ABCDF".index(t["rating"]["grade"]), -t["rating"]["score"], -(t["sharpe"] or -9)))
    ledger = max((t["trials_after"] for t in rows if isinstance(t.get("trials_after"), int)), default=None)   # the count the stored bars were set at
    ledger_now = max([x for x in (ledger, ledger_count()) if x], default=None)                                  # the ledger as committed now
    approved = paper_approvals(data_dir)
    stops, hid = PD.stop_log(data_dir), hidden(data_dir)
    for i, t in enumerate(rows, 1):
        t["rank"] = i
        rec_s = (t.get("recent") or {}).get("recent_wf_sharpe")
        t["headline"], t["ledger"] = (rec_s if rec_s is not None else t["sharpe"]), ledger
        t["card"] = _card(data_dir, t, goal, approved["books"], stops, hid)
    order = {"proven": 0, "hindsight": 1, "promising": 2, "failed": 3}
    cards = sorted(rows, key=lambda t: (order[t["card"]["group"]], -(t["headline"] if t["headline"] is not None else -9)))
    every = rows                                              # stocks and futures: the page needs both, the counts below are stocks only
    fut = [t for t in cards if t["asset"] == "futures"]
    cards = [t for t in cards if t["asset"] != "futures"]
    rows = [t for t in rows if t["asset"] != "futures"]
    q = queue(data_dir)
    fut_ideas = [{k: r.get(k) for k in ("id", "title", "status", "at", "batch", "next")} for r in q if _futures_idea(r)]
    futures = {"tests": [t["id"] for t in fut], "groups": {g: [t["id"] for t in fut if t["card"]["group"] == g and not t["card"]["hidden"]] for g in order},
               "ideas": fut_ideas, "units": FUT_UNITS, "scalp_minutes": SCALP_MINUTES,
               "styles": {(s or "not labelled"): sum(1 for t in fut if (t["hold"] or {}).get("style") == s) for s in (*HOLD_STYLES, None)}, "with_units": sum(1 for t in fut if t["futures"]),
               "line": (f"{len(fut)} futures result{'' if len(fut) == 1 else 's'} listed, {sum(1 for t in fut if t['card']['badge'] == 'pass')} passed every bar. "
                        f"{len(fut_ideas)} futures idea{'' if len(fut_ideas) == 1 else 's'} in the Lab's queue.")}
    futures["groups"]["hidden"] = [t["id"] for t in fut if t["card"]["hidden"]]
    groups = {g: [t["id"] for t in cards if t["card"]["group"] == g and not t["card"]["hidden"]] for g in order}
    groups["hidden"] = [t["id"] for t in cards if t["card"]["hidden"]]
    lead = next((t for t in cards if t["card"]["group"] != "failed" and not t["card"]["hidden"]), None)
    at_goal = sum(1 for t in rows if t["card"]["badge"] == "pass")
    one = None
    if detail:
        t = next((x for x in every if x["id"] == detail), None)
        if t is not None:
            one = {"id": t["id"], "why": explain(t, goal), "curve": growth_curve(t["_csv"]) if t["_csv"] else None,
                   "fan": fan(t["_csv"]) if t["_csv"] else None}
            if one["fan"] or one["curve"]:
                one.update(_with_spy(data_dir, t["_csv"], one["fan"], t.get("asset") == "futures"))
    for t in every:
        t.pop("_csv")
    n = len(rows)
    # regrade by profit factor (display only): every result with a stored series, ranked by its daily profit factor since 2020
    # (whole history when the series starts later or the recent part is too short), beside its rank by Sharpe
    def _pf(t):                                           # the rule's measure: by month, since 2020 when the series reaches back
        return t["pf_goal"]["monthly"]
    # a "<book>_same_days" row is an earlier book re-scored over another batch's days for comparison: listed, never counted twice
    both = [t for t in rows if t["pf_goal"]["meets"] and t["headline"] is not None and t["headline"] >= goal and not t["name"].endswith("_same_days")]
    by_sh = {t["id"]: i for i, t in enumerate(sorted((t for t in rows if _pf(t) is not None), key=lambda t: -(t["headline"] if t["headline"] is not None else -9)), 1)}
    by_pf = sorted((t for t in rows if _pf(t) is not None), key=lambda t: -_pf(t))
    for i, t in enumerate(by_pf, 1):
        t["pf_rank"], t["sharpe_rank"] = i, by_sh[t["id"]]
    vals = sorted(_pf(t) for t in by_pf)
    regrade = {"note": PF_NOTE, "rule": PF_RULE, "rule_words": PF_RULE_WORDS, "basis": "by month",
               "meets": [t["id"] for t in by_pf if t["pf_goal"]["meets"]], "meets_with_sharpe_goal": [t["id"] for t in both], "with_series": len(by_pf), "without_series": n - len(by_pf),
               "above_1": sum(1 for v in vals if v > 1.0), "median": vals[len(vals) // 2] if vals else None,
               "order": [t["id"] for t in by_pf],
               "biggest_moves": [{"id": t["id"], "name": t["card"]["plain_name"], "pf_rank": t["pf_rank"], "sharpe_rank": t["sharpe_rank"]}
                                 for t in sorted(by_pf, key=lambda t: -abs(t["pf_rank"] - t["sharpe_rank"]))[:5]]}
    # the Futures tab's own "At a glance": the stock page's figures, counted over the futures results only
    fg, f_both = futures["groups"], [t for t in fut if t["pf_goal"]["meets"] and t["headline"] is not None and t["headline"] >= goal and not t["name"].endswith("_same_days")]
    f_lead, f_goal = next((t for t in fut if t["card"]["group"] != "failed" and not t["card"]["hidden"]), None), sum(1 for t in fut if t["card"]["badge"] == "pass")
    futures["plain"] = {"line": (f"{len(fut)} futures result{'' if len(fut) == 1 else 's'} listed. {f_goal} passed every bar at both goals (Sharpe {goal:.1f} and the profit factor goal). "
                                 f"{len(f_both)} reach both goal lines on the back-test but still need the evidence bar or carry a warning. "
                                 f"{len(fg['proven'])} proven, {len(fg['hindsight'])} passed with hindsight, {len(fg['promising'])} promising, {len(fg['failed'])} failed"
                                 + (f", {len(fg['hidden'])} hidden by you." if fg["hidden"] else ".")),
                        "passed_at_goal": f_goal, "reach_both_goals": [t["card"]["plain_name"] for t in f_both], "pf_goal_words": PF_RULE_WORDS, "goal": goal,
                        "best": None if f_lead is None else {"id": f_lead["id"], "name": f_lead["card"]["plain_name"], "sharpe": f_lead["headline"], "basis": f_lead["rating"]["basis"],
                                                             "spy": (f_lead.get("recent") or {}).get("spy_recent_sharpe") if (f_lead.get("recent") or {}).get("recent_wf_sharpe") is not None else f_lead["spy_sharpe"]}}
    futures["summary"] = {"tests": len(fut), "ledger_trials": ledger_now, "passed_registered": sum(1 for t in fut if t["verdict"] == "passes"),
                          "meet_goals": sum(1 for t in fut if t["rating"]["meets_all"]), "close": sum(1 for t in fut if (t["sharpe"] or 0) >= 0.8 and not t["rating"]["meets_all"])}
    return {"label": "Research, not a signal. Research, not advice.", "goals": {"sharpe": goal, "max_dd": dd_limit, "beat_spy": bool(beat_spy)},
            "defaults": {"sharpe": GOAL_SHARPE, "max_dd": DD_LIMIT, "beat_spy": True, "keep_floor": KEEP_FLOOR},
            "tests": every, "futures": futures, "detail": one, "pf_regrade": regrade, "queue": q, "groups": groups, "group_words": {**GROUP_WORDS, "hidden": GROUP_WORDS_HIDDEN}, "group_meaning": GROUP_MEANING,
            "paper_log": {"chain_ok": approved["chain_ok"], "accounts": len(approved["books"]), "start_equity": PAPER_START},
            "plain": {"line": (f"{ledger_now if ledger_now else n} trials counted, {n} results listed. {at_goal} passed every bar at both goals (Sharpe {goal:.1f} and the profit factor goal). "
                               f"{len(both)} reach both goal lines on the back-test but still need the evidence bar or carry a warning. "
                               f"{len(groups['proven'])} proven, {len(groups['hindsight'])} passed with hindsight, {len(groups['promising'])} promising, {len(groups['failed'])} failed"
                               + (f", {len(groups['hidden'])} hidden by you." if groups["hidden"] else ".")),
                      "passed_at_goal": at_goal, "reach_both_goals": [t["card"]["plain_name"] for t in both], "pf_goal_words": PF_RULE_WORDS,
                      "best": None if lead is None else {"id": lead["id"], "name": lead["card"]["plain_name"], "sharpe": lead["headline"],
                                                           "basis": lead["rating"]["basis"], "spy": (lead.get("recent") or {}).get("spy_recent_sharpe") if (lead.get("recent") or {}).get("recent_wf_sharpe") is not None else lead["spy_sharpe"]},
                      "goal": goal},
            "summary": {"tests": n, "ledger_trials": ledger_now, "ledger_trials_in_results": ledger, "passed_registered": sum(1 for t in rows if t["verdict"] == "passes"),
                        "meet_goals": sum(1 for t in rows if t["rating"]["meets_all"]),
                        "close": sum(1 for t in rows if (t["sharpe"] or 0) >= 0.8 and not t["rating"]["meets_all"]),
                        "best": next(({"name": t["name"], "sharpe": t["sharpe"], "grade": t["rating"]["grade"]} for t in rows
                                      if not t["rating"]["capped_by_holdout"]), None)},      # never a test its final exam marked down
            "notes": ["Goals on this page change the rating, the order and the colours only. Each test's registered verdict is shown as its own script stored it.",
                      "The rating is a reading aid and has not been tested as a predictor of anything.",
                      "The odds use one book's own back-test and ignore how many ideas were tried, so they read too high for the best ones.",
                      (f"Coverage: {n} results are listed, against {ledger_now} trials counted in the committed ledger (docs/ledger.csv, read every minute). " if ledger_now else f"Coverage: {n} results are listed. ")
                      + "Missing here: tests run on the laptop (until their result files are copied to this server), the day-desk batches (on the Day desk tab) "
                        "and any test whose file stores no Sharpe. docs/29 is the full record."]}
