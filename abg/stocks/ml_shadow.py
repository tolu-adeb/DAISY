"""The ML layer in shadow, read side (docs/27 R3/R5). Research, not a signal.

``scripts/ml_shadow.py`` writes ``<data>/stocks/ml_shadow/latest.json`` and appends ``log.jsonl``. This module
only reads them, and scores past runs against what happened on the stored bars. Nothing here changes a pitch,
a rule or a post.
"""
from __future__ import annotations

import json
from pathlib import Path

H = 21            # sessions: the forecast horizon the shadow model was trained on
TOP = 0.2


def folder(data_dir: Path) -> Path:
    return Path(data_dir) / "ml_shadow"


def latest(data_dir: Path) -> dict | None:
    p = folder(data_dir) / "latest.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except (OSError, ValueError):
        return None


def runs(data_dir: Path, keep: int = 36) -> list[dict]:
    """Logged runs, one per scoring day (the last run of a day wins), newest last."""
    p = folder(data_dir) / "log.jsonl"
    if not p.exists():
        return []
    by_day: dict[str, dict] = {}
    try:
        with p.open(encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("as_of") and r.get("scores"):
                    by_day[r["as_of"]] = r
    except OSError:
        return []
    return [by_day[k] for k in sorted(by_day)][-keep:]


def _fwd(px, day: str, h: int = H) -> float | None:
    """Close of the session after ``day`` to the close ``h`` sessions later: the trained target's timing."""
    if px is None or px.empty:
        return None
    after = px[px.index > day]
    if len(after) < h + 1:
        return None
    a, b = float(after["close"].iloc[0]), float(after["close"].iloc[h])
    return b / a - 1 if a > 0 else None


def record(data_dir: Path, frame, bench: str = "SPY") -> dict:
    """How the shadow forecasts did: per scored run, the top quintile's equal-weight return against SPY over
    the next 21 sessions and the rank correlation (IC) of score with return. Runs a month apart are independent;
    runs closer together overlap, so the summary uses one run per calendar month."""
    rows = []
    spy = frame(bench)
    for r in runs(data_dir):
        s_ret = _fwd(spy, r["as_of"])
        if s_ret is None:
            continue
        rets = {}
        for sym in r["scores"]:
            v = _fwd(frame(sym), r["as_of"])
            if v is not None:
                rets[sym] = v
        if len(rets) < 20:
            continue
        syms = sorted(rets)
        sc = [r["scores"][s] for s in syms]
        rt = [rets[s] for s in syms]
        top = [s for s in (r.get("top") or []) if s in rets] or sorted(syms, key=lambda s: -r["scores"][s])[:max(1, int(len(syms) * TOP))]
        top_ret = sum(rets[s] for s in top) / len(top)
        rows.append({"as_of": r["as_of"], "version": r.get("version"), "names": len(syms), "top_n": len(top),
                     "top_ret": round(top_ret, 5), "spy_ret": round(s_ret, 5), "excess": round(top_ret - s_ret, 5),
                     "ic": _spearman(sc, rt)})
    monthly: dict[str, dict] = {}
    for x in rows:
        monthly.setdefault(x["as_of"][:7], x)          # the first scored run of each month
    m = list(monthly.values())
    ex = [x["excess"] for x in m]
    ics = [x["ic"] for x in m if x["ic"] is not None]
    return {"scored_runs": rows[-24:], "months": len(m),
            "avg_excess": round(sum(ex) / len(ex), 5) if ex else None,
            "beat_spy": round(sum(1 for v in ex if v > 0) / len(ex), 4) if ex else None,
            "avg_ic": round(sum(ics) / len(ics), 4) if ics else None,
            "note": ("not in data yet: a forecast is scored 21 sessions after it is made" if not m else
                     "early: a few months prove nothing; the bar is the same as the study's"),
            "label": "research, not a signal"}


def _spearman(a: list[float], b: list[float]) -> float | None:
    if len(a) < 20:
        return None
    import pandas as pd
    v = pd.Series(a).rank().corr(pd.Series(b).rank())
    return None if v != v else round(float(v), 4)


def for_symbol(lat: dict | None, symbol: str) -> dict | None:
    if not lat:
        return None
    sym = symbol.strip().upper()
    v = (lat.get("scores") or {}).get(sym)
    if not v:
        return {"symbol": sym, "scored": False, "as_of": lat.get("as_of"),
                "why": "not in data: the shadow model scores the S&P core names that clear the price and liquidity floor"}
    top = next((t for t in lat.get("top") or [] if t["symbol"] == sym), None)
    return {"symbol": sym, "scored": True, "as_of": lat.get("as_of"), "score": v[0], "pct": v[1],
            "in_top": v[1] >= 1 - TOP, "reasons": (top or {}).get("reasons"), "version": (lat.get("version") or {}).get("id"),
            "label": lat.get("label")}
