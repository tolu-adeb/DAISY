"""The ML layer in shadow, read side (docs/27 R3/R5). Research, not a signal.

``scripts/ml_shadow.py`` writes ``<data>/stocks/ml_shadow/latest.json`` and appends ``log.jsonl``. This module
reads them and scores past runs against what happened on the stored bars. Nothing here changes a pitch, a rule or
a post.

Names outside the S&P core (docs/28 section 10). The shadow run scores only the names the model learned on. Any
other name is scored on demand (``score_live``): its 15 inputs are computed from its own stored bars, each is ranked
against the scoring day's cross-section of the trained names (``xsec.json``), and the same fitted model
(``model.joblib``) gives the score. The reading is cached for the day, logged once (``live_log.jsonl``) so it can be
judged later, tagged with the model version, and always flagged out of sample: the model never saw such a name.

The ML page (``page``) puts the model, its walk-forward history (``history.json``), the live shadow record and the
latest scores in one payload. Every number is computed here, not in the browser.
"""
from __future__ import annotations

import json
import math
import threading
from bisect import bisect_left, bisect_right
from pathlib import Path

H = 21            # sessions: the forecast horizon the shadow model was trained on
TOP = 0.2
SPLIT = 2021      # the study's own split year: "since 2021" is the stretch the model was weakest in
LIVE_MIN_BARS = 126
LABELS = {"r5d": "last week's return", "r1m": "last month's return", "r3m": "3-month return", "r6m": "6-month return",
          "r12_1": "12-1 momentum", "vol1m": "1-month volatility", "vol12m": "12-month volatility",
          "hi52": "distance to its 52-week high", "lo52": "distance above its 52-week low",
          "sma200": "distance from its 200-day average", "rsi14": "14-day RSI", "adv_trend": "trading volume trend",
          "size_adv": "dollar volume (size)", "beta": "beta to SPY", "maxret1m": "biggest one-day gain this month"}
LIVE_LABEL = ("research, not a signal: scored live and out of sample, because the model never learned on this name; "
              "it changes no pitch and no rule")
_LOCK = threading.RLock()
_MODEL: dict = {}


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


# ------------------------------------------------------------------ scoring a name the shadow run does not cover
def features_one(close, volume, bench_close) -> dict:
    """One name's 15 raw inputs on its last bar: the same definitions as scripts/ml_study.stock_features
    (tests/test_ml_live.py holds the two together). NaN where the history is too short for an input."""
    import numpy as np
    C, V = close.astype(float), volume.astype(float)
    r = C.pct_change()
    spy = bench_close.reindex(C.index).astype(float).pct_change()
    adv20 = (C * V).rolling(20, min_periods=15).mean()
    adv252 = (C * V).rolling(252, min_periods=200).mean()
    up = r.clip(lower=0).rolling(14, min_periods=14).mean()
    dn = (-r.clip(upper=0)).rolling(14, min_periods=14).mean()
    beta = r.rolling(252, min_periods=200).cov(spy) / spy.rolling(252, min_periods=200).var()
    f = {"r5d": C / C.shift(5) - 1, "r1m": C / C.shift(21) - 1, "r3m": C / C.shift(63) - 1,
         "r6m": C / C.shift(126) - 1, "r12_1": C.shift(21) / C.shift(252) - 1,
         "vol1m": r.rolling(21, min_periods=15).std(), "vol12m": r.rolling(252, min_periods=200).std(),
         "hi52": C / C.rolling(252, min_periods=200).max(), "lo52": C / C.rolling(252, min_periods=200).min(),
         "sma200": C / C.rolling(200, min_periods=200).mean() - 1, "rsi14": up / (up + dn),
         "adv_trend": adv20 / adv252, "size_adv": np.log(adv20.where(adv20 > 0)),
         "beta": beta, "maxret1m": r.rolling(21, min_periods=15).max()}
    out = {k: float(v.iloc[-1]) for k, v in f.items()}
    out["_adv20"] = float(adv20.iloc[-1])
    return {k: (None if v != v or v in (float("inf"), float("-inf")) else v) for k, v in out.items()}


def rank_in(sorted_vals: list[float], x: float | None) -> float:
    """Where ``x`` would rank if it joined the cross-section, on the trained scale [-0.5, 0.5]; ties share the
    average rank; a missing input sits in the middle, as it does in training."""
    if x is None or not sorted_vals:
        return 0.0
    lo, hi = bisect_left(sorted_vals, x), bisect_right(sorted_vals, x)
    return ((lo + hi) / 2 + 1) / (len(sorted_vals) + 1) - 0.5


def _load(data_dir: Path):
    """(model, cross-section) for live scoring, or (None, why). Read once per file version."""
    d = folder(data_dir)
    mf, xf = d / "model.joblib", d / "xsec.json"
    if not mf.exists() or not xf.exists():
        return None, "not in data: live scoring starts after the next shadow run writes the model file"
    key = (str(mf), mf.stat().st_mtime, xf.stat().st_mtime)
    with _LOCK:
        if _MODEL.get("key") != key:
            try:
                import joblib
                _MODEL.update(key=key, mdl=joblib.load(mf), xs=json.loads(xf.read_text(encoding="utf-8")))
            except Exception as e:                       # a missing library or a file from another version
                return None, f"not in data: the model file could not be read ({type(e).__name__})"
        return _MODEL["mdl"], _MODEL["xs"]


def _live_file(data_dir: Path, xs: dict) -> Path:
    return folder(data_dir) / "live" / f"{xs['as_of']}_{xs['version']}.json"


def score_live(data_dir: Path, frame, symbol: str, bench: str = "SPY", non_stock=()) -> dict:
    """Score one name the shadow run does not cover, against the scoring day's cross-section. Cached per name per
    scoring day and model version; logged once so the reading can be judged later. ``non_stock``: the ETFs and
    gauges, which get their own flag because the model was built for single stocks."""
    import numpy as np
    sym = symbol.strip().upper()
    mdl, xs = _load(data_dir)
    if mdl is None:
        return {"symbol": sym, "scored": False, "why": xs}
    as_of, base = xs["as_of"], {"symbol": sym, "as_of": xs["as_of"], "version": xs["version"]}
    cf = _live_file(data_dir, xs)
    with _LOCK:
        try:
            cache = json.loads(cf.read_text(encoding="utf-8")) if cf.exists() else {}
        except (OSError, ValueError):
            cache = {}
    if sym in cache:
        return cache[sym]

    def no(why):
        return {**base, "scored": False, "why": why}
    try:
        df, sp = frame(sym), frame(bench)
    except Exception:
        df = sp = None
    if df is None or len(df) == 0 or "close" not in df:
        return no("not in data: no stored bars for this name")
    df = df[df["close"].notna() & (df.index <= as_of)]
    sessions = len(df)
    if len(df) < LIVE_MIN_BARS:
        return no(f"not in data: the model needs at least {LIVE_MIN_BARS} sessions of bars; this name has {len(df)}")
    if str(df.index[-1].date()) != as_of:
        return no(f"not in data: this name's last bar ({df.index[-1].date()}) is not the scoring day ({as_of})")
    if sp is None or len(sp) == 0:
        return no(f"not in data: no {bench} bars to measure beta against")
    df = df.iloc[-300:]
    vol = df["volume"] if "volume" in df else df["close"] * float("nan")
    raw = features_one(df["close"], vol, sp["close"])
    fcols = xs["features"]
    ranks = {f: rank_in(xs["raw"].get(f) or [], raw.get(f)) for f in fcols}
    row = np.array([[ranks[f] for f in fcols]])
    score = float(mdl.predict(row)[0])
    sc = xs["scores"]
    pct = ((bisect_left(sc, score) + bisect_right(sc, score)) / 2 + 1) / (len(sc) + 1)
    effects = []
    for i, f in enumerate(fcols):
        x = row.copy()
        x[0, i] = 0.0
        effects.append({"input": f, "label": LABELS.get(f, f), "rank": round(ranks[f] + 0.5, 3),
                        "effect": round(score - float(mdl.predict(x)[0]), 5)})
    px, adv, fl = float(df["close"].iloc[-1]), raw.get("_adv20"), xs.get("floor") or {}
    missing = [LABELS.get(f, f) for f in fcols if raw.get(f) is None]
    flags = ["outside the names the model learned on (it trained on S&P core stocks only)"]
    if sym in set(non_stock):
        flags.append("an ETF or index, not a single stock: the model was not built for it, so read nothing into this")
    if px < fl.get("min_price", 5):
        flags.append(f"price ${px:,.2f} is under the model's ${fl.get('min_price', 5):g} floor")
    if adv is None or adv < fl.get("min_adv", 20e6):
        flags.append("trades less than the model's $20M-a-day floor" if adv is not None else "dollar volume: not in data")
    if sessions < fl.get("min_sessions", 252) or missing:
        flags.append(f"short history: {len(missing)} of {len(fcols)} inputs are missing and sit at the middle rank"
                     if missing else "under 252 sessions of history")
    out = {**base, "scored": True, "live": True, "out_of_sample": True, "score": round(score, 5), "pct": round(pct, 4),
           "in_top": pct >= 1 - TOP, "reasons": sorted(effects, key=lambda z: -abs(z["effect"]))[:3], "flags": flags,
           "price": round(px, 4), "universe": len(sc), "label": LIVE_LABEL}
    with _LOCK:
        try:
            cf.parent.mkdir(parents=True, exist_ok=True)
            cache = json.loads(cf.read_text(encoding="utf-8")) if cf.exists() else {}
            if sym not in cache:
                cache[sym] = out
                cf.write_text(json.dumps(cache))
                with (folder(data_dir) / "live_log.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps({k: out[k] for k in ("symbol", "as_of", "version", "score", "pct", "flags")}) + "\n")
        except OSError:
            pass
    return out


def for_any(data_dir: Path, frame, symbol: str, bench: str = "SPY", non_stock=()) -> dict | None:
    """One name's reading: the run's own score when it covers the name, else a live, out-of-sample score."""
    lat = latest(data_dir)
    v = for_symbol(lat, symbol)
    if v and v.get("scored"):
        return {**v, "live": False, "out_of_sample": False}
    live = score_live(data_dir, frame, symbol, bench, non_stock)
    if live.get("scored"):
        return live
    if v is None and "live scoring starts" in (live.get("why") or ""):
        return None                                       # the shadow model has never run here
    return {**(v or {}), **live}


def live_names(data_dir: Path, frame, keep: int = 60) -> list[dict]:
    """Names scored live, newest first, each with what it did over the next 21 sessions once that is known."""
    p = folder(data_dir) / "live_log.jsonl"
    if not p.exists():
        return []
    rows = []
    try:
        for line in p.read_text(encoding="utf-8").splitlines()[-keep * 3:]:
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        return []
    out = []
    for r in rows[::-1][:keep]:
        try:
            v = _fwd(frame(r["symbol"]), r["as_of"])
        except Exception:
            v = None
        out.append({**r, "fwd": None if v is None else round(v, 5)})
    return out


# ------------------------------------------------------------------ the ML page
def _mean(a):
    a = [x for x in a if x is not None and x == x]
    return sum(a) / len(a) if a else None


def _t(a):
    a = [x for x in a if x is not None and x == x]
    if len(a) < 3:
        return None
    m = sum(a) / len(a)
    sd = math.sqrt(sum((x - m) ** 2 for x in a) / (len(a) - 1))
    return m / (sd / math.sqrt(len(a))) if sd > 0 else None


def _r(x, d=4):
    return None if x is None or x != x else round(float(x), d)


def _period(rows: list[dict]) -> dict:
    if not rows:
        return {"months": 0, "note": "not in data"}
    ex = [m["top"] - m["spy"] for m in rows]
    xu = [m["top"] - m["univ"] for m in rows]            # against the average scored name: the fairer comparison
    ic = [m["ic"] for m in rows]
    top, spy = 1.0, 1.0
    for m in rows:
        top, spy = top * (1 + m["top"]), spy * (1 + m["spy"])
    yrs = len(rows) / 12
    return {"months": len(rows), "from": rows[0]["d"], "to": rows[-1]["d"], "names_avg": round(_mean([m["n"] for m in rows])),
            "ic": _r(_mean(ic)), "ic_t": _r(_t(ic), 2), "ic_hit": _r(sum(1 for v in ic if v > 0) / len(ic), 3),
            "excess_month": _r(_mean(ex), 5), "excess_t": _r(_t(ex), 2), "beat_spy": _r(sum(1 for v in ex if v > 0) / len(ex), 3),
            "vs_names_month": _r(_mean(xu), 5), "vs_names_t": _r(_t(xu), 2), "beat_names": _r(sum(1 for v in xu if v > 0) / len(xu), 3),
            "top_ann": _r(top ** (1 / yrs) - 1 if yrs > 0 and top > 0 else None), "spy_ann": _r(spy ** (1 / yrs) - 1 if yrs > 0 and spy > 0 else None),
            "groups": [_r(_mean([m["q"][i] - m["univ"] for m in rows if len(m.get("q") or []) == 5]), 5) for i in range(5)]}


def backtest(data_dir: Path, roll: int = 12) -> dict | None:
    """The walk-forward history as the page shows it: per month, rolling, by year, by period, and by score group."""
    p = folder(data_dir) / "history.json"
    try:
        h = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except (OSError, ValueError):
        h = None
    if not h or not h.get("months"):
        return None
    ms = h["months"]
    top = spy = 1.0
    rows = []
    for i, m in enumerate(ms):
        top, spy = top * (1 + m["top"]), spy * (1 + m["spy"])
        w = ms[max(0, i - roll + 1): i + 1]
        full = len(w) == roll
        rows.append({"d": m["d"], "n": m["n"], "ic": m["ic"], "top": m["top"], "spy": m["spy"], "excess": _r(m["top"] - m["spy"], 5),
                     "univ": m["univ"], "vs_names": _r(m["top"] - m["univ"], 5),
                     "top_cum": _r(top), "spy_cum": _r(spy),
                     "ic_roll": _r(_mean([x["ic"] for x in w])) if full else None,
                     "hit_roll": _r(sum(1 for x in w if x["top"] > x["spy"]) / roll, 3) if full else None})
    years = []
    for y in sorted({m["d"][:4] for m in ms}):
        g = [m for m in ms if m["d"][:4] == y]
        years.append({"year": int(y), **{k: v for k, v in _period(g).items() if k in ("months", "ic", "excess_month", "beat_spy", "beat_names")},
                      "top": _r(math.prod(1 + m["top"] for m in g) - 1), "spy": _r(math.prod(1 + m["spy"] for m in g) - 1),
                      "names": _r(math.prod(1 + m["univ"] for m in g) - 1)})
    for y in years:
        y["excess"] = _r(y["top"] - y["spy"])
        y["vs_names"] = _r(y["top"] - y["names"])
    return {"made_at": h.get("made_at"), "version": h.get("version"), "method": h.get("method"), "caveat": h.get("caveat"),
            "first_test_year": h.get("first_test_year"), "roll": roll, "months": rows, "years": years,
            "periods": {"all": _period(ms), "before_split": _period([m for m in ms if int(m["d"][:4]) < SPLIT]),
                        "since_split": _period([m for m in ms if int(m["d"][:4]) >= SPLIT])},
            "split_year": SPLIT, "label": "back-test, not the live record: research, not a signal",
            "fair_note": "The gap to SPY is flattered twice: the history holds only today's S&P members, and the top fifth is "
                         "equal-weighted while SPY is not. The fairer test is the top fifth against the average scored name.",
            "year_note": "A year is the year the forecast was made. Each month's return runs over the next 21 sessions, so "
                         "December's reaches into January and the figures do not match calendar-year returns."}


def page(data_dir: Path, frame, bench: str = "SPY") -> dict:
    """Everything the ML page shows."""
    lat = latest(data_dir)
    try:
        rec = record(data_dir, frame, bench)
    except Exception:
        rec = {"note": "not in data: the record could not be read this time", "label": "research, not a signal"}
    scores, dist = [], None
    if lat and lat.get("scores"):
        top = {t["symbol"]: t for t in lat.get("top") or []}
        scores = [{"symbol": s, "score": v[0], "pct": v[1], "in_top": v[1] >= 1 - TOP,
                   "why": ", ".join(f"{r['label']} ({'helps' if r['effect'] > 0 else 'hurts'})" for r in (top.get(s) or {}).get("reasons") or [])}
                  for s, v in sorted(lat["scores"].items(), key=lambda kv: -kv[1][0])]
        vals = [x["score"] for x in scores]
        lo, hi, bins = min(vals), max(vals), 20
        w = (hi - lo) / bins or 1.0
        counts = [0] * bins
        for v in vals:
            counts[min(bins - 1, int((v - lo) / w))] += 1
        cut = sorted(vals)[int(len(vals) * (1 - TOP))] if vals else None
        dist = {"lo": _r(lo, 5), "hi": _r(hi, 5), "step": _r(w, 5), "counts": counts, "top_cut": _r(cut, 5)}
    live_ok = (folder(data_dir) / "model.joblib").exists() and (folder(data_dir) / "xsec.json").exists()
    return {"label": "research, not a signal: the ML layer runs in shadow and changes no pitch, rule or post",
            "latest": {k: v for k, v in lat.items() if k != "scores"} if lat else None,
            "inputs": [{"input": k, "label": v} for k, v in LABELS.items()],
            "scores": scores, "distribution": dist, "record": rec, "backtest": backtest(data_dir),
            "live": {"ready": live_ok, "names": live_names(data_dir, frame) if live_ok else [],
                     "how": "A name outside the S&P core is scored when someone opens it: its inputs are ranked against the "
                            "trained names on the scoring day and the same model scores it. It is cached for the day and "
                            "always flagged out of sample.",
                     "note": None if live_ok else "not in data: live scoring starts after the next shadow run writes the model file"},
            "empty": None if lat else "not in data yet: the shadow model has not run on this server (scripts/ml_shadow.py)"}
