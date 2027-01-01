"""The pitch book (docs/22.1). The desk pitches ideas; it does not run a portfolio.

Every pitch is one row with a lifecycle:

    new      pitched at the close; the tested entry is the next open
    active   the entry session has happened
    closed   at a target, the stop, the time limit or a rule exit

Every status change is kept in ``history``. Returns are measured from the tested entry (the next open
after the signal) to the close price of the pitch, or to the latest close while it is still open, and
compared with SPY and with the name's sector ETF over the same days. Nothing here is a position: there is
no equity, no P&L in dollars and no holdings.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from .deskdb import DeskDB, now_iso

OPEN = ("new", "active")
LEGACY_HOLD = 21            # sessions a migrated pitch with no recorded plan stays open
NO_STOP_HOLD = 252          # books with no stop close on a rule exit; this is the backstop

SECTOR_ETF = {
    "technology": "XLK", "information technology": "XLK", "financial services": "XLF", "financials": "XLF",
    "financial": "XLF", "healthcare": "XLV", "health care": "XLV", "consumer cyclical": "XLY",
    "consumer discretionary": "XLY", "consumer defensive": "XLP", "consumer staples": "XLP",
    "industrials": "XLI", "energy": "XLE", "utilities": "XLU", "basic materials": "XLB", "materials": "XLB",
    "real estate": "XLRE", "communication services": "XLC", "communications": "XLC",
}


def sector_etf(sector: str | None) -> str | None:
    return SECTOR_ETF.get((sector or "").strip().lower())


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _r(x, d=5):
    return None if x is None else round(float(x), d)


# --------------------------------------------------------------------------- lifecycle (pure)
def resolve(row: dict, px: pd.DataFrame, mark: dict | None = None) -> dict:
    """Where a pitch stands, from its bars: ``{"status", "reason", "closed_at", "close_price", "entry_open",
    "entry_date", "close_basis"}``. The earliest of stop / target / time / rule exit closes it; a day that
    touches the stop and something else counts as the stop."""
    out = {"status": "new", "reason": None, "closed_at": None, "close_price": None, "close_basis": None,
           "entry_open": None, "entry_date": None}
    if px is None or px.empty:
        return out
    after = px[px.index > pd.Timestamp(row["as_of"])]
    if after.empty:
        return out
    entry = _f(after["open"].iloc[0]) or _f(after["close"].iloc[0])
    out.update({"status": "active", "entry_open": _r(entry, 4), "entry_date": str(after.index[0].date())})
    plan = row.get("plan") or {}
    stop, t1, t2 = _f(plan.get("stop")), _f(plan.get("t1")), _f(plan.get("t2"))
    hold = int(plan.get("max_hold") or 0) or (0 if plan else LEGACY_HOLD)
    ends: list[tuple[str, int, str, float | None, str]] = []      # (day, order, reason, price, basis)
    m = mark or {}
    if m.get("stop_hit"):
        ends.append((m["stop_hit"], 0, "stop", stop, "the stop level"))
    if m.get("t2_hit"):
        ends.append((m["t2_hit"], 1, "target", t2, "T2"))
    elif m.get("t1_hit") and not t2:
        ends.append((m["t1_hit"], 1, "target", t1, "T1"))
    limit = hold or (NO_STOP_HOLD if not stop else 0)
    if limit and len(after) >= limit:
        bar = after.iloc[limit - 1]
        ends.append((str(after.index[limit - 1].date()), 2, "time", _f(bar["close"]),
                     f"the close after {limit} sessions"))
    ex = row.get("exit_signal")
    if ex and ex.get("as_of") and ex["as_of"] > row["as_of"]:
        nxt = px[px.index > pd.Timestamp(ex["as_of"])]
        if len(nxt):
            ends.append((str(nxt.index[0].date()), 3, "rule exit", _f(nxt["open"].iloc[0]) or _f(nxt["close"].iloc[0]),
                         "the open after the rule's exit"))
        elif _f(ex.get("price")):          # no price (the name had no bar that day): stay open until its next bar
            ends.append((ex["as_of"], 3, "rule exit", _f(ex["price"]),
                         "the close on the exit signal; the tested exit is the next open"))
    if ends:
        day, _, reason, price, basis = min(ends, key=lambda e: (e[0], e[1]))
        out.update({"status": "closed", "reason": reason, "closed_at": day, "close_price": _r(price, 4),
                    "close_basis": basis})
    return out


def span_return(px: pd.DataFrame, start: str, end: str | None = None) -> float | None:
    """Open on ``start`` (or the first session after it) to the close on ``end`` (default: the latest)."""
    if px is None or px.empty or not start:
        return None
    seg = px[px.index >= pd.Timestamp(start)]
    if seg.empty:
        return None
    a = _f(seg["open"].iloc[0]) or _f(seg["close"].iloc[0])
    if end:
        seg = seg[seg.index <= pd.Timestamp(end)]
        if seg.empty:
            return None
    b = _f(seg["close"].iloc[-1])
    return _r(b / a - 1) if a and b else None


def track(row: dict, res: dict, px: pd.DataFrame, spy: pd.DataFrame | None, sec: pd.DataFrame | None,
          etf: str | None) -> dict | None:
    """The pitch's return from the tested entry, and the same days for SPY and the sector ETF."""
    entry = res.get("entry_open")
    if not entry:
        return None
    end = res.get("closed_at")
    last = res.get("close_price") if res["status"] == "closed" else _f(px["close"].iloc[-1])
    if not last:
        return None
    ret = _r(last / entry - 1)
    s = span_return(spy, res["entry_date"], end) if spy is not None else None
    e = span_return(sec, res["entry_date"], end) if sec is not None else None
    stop = _f((row.get("plan") or {}).get("stop"))
    return {"ret": ret, "spy": s, "sector": e, "sector_etf": etf if e is not None else None,
            "excess_spy": _r(ret - s) if s is not None else None,
            "excess_sector": _r(ret - e) if e is not None else None,
            "r": _r((last - entry) / (entry - stop), 3) if stop and entry > stop else None,
            "to": end or str(px.index[-1].date()), "open": res["status"] != "closed"}


def agg(rows: list[dict]) -> dict:
    tr = [r["track"] for r in rows if r.get("track") and r["track"].get("ret") is not None]
    closed = [r for r in rows if r.get("status") == "closed"]

    def mean(key):
        xs = [t[key] for t in tr if t.get(key) is not None]
        return _r(sum(xs) / len(xs)) if xs else None
    vs = [t["excess_spy"] for t in tr if t.get("excess_spy") is not None]
    why = {}
    for r in closed:
        why[r.get("close_reason") or "?"] = why.get(r.get("close_reason") or "?", 0) + 1
    return {"n": len(rows), "open": sum(1 for r in rows if r.get("status") in OPEN), "closed": len(closed),
            "marked": len(tr), "avg_ret": mean("ret"), "avg_excess_spy": mean("excess_spy"),
            "avg_excess_sector": mean("excess_sector"), "avg_r": mean("r"),
            "beat_spy": _r(sum(1 for v in vs if v > 0) / len(vs), 4) if vs else None,
            "win_rate": _r(sum(1 for t in tr if t["ret"] > 0) / len(tr), 4) if tr else None,
            "closed_by": why}


EXIT_RATINGS = ("SELL", "TRIM")


def is_exit(row: dict) -> bool:
    """A SELL or TRIM pitch says "get out": scoring it as if it were bought turns a good call into a loss."""
    return str(row.get("rating") or "").upper() in EXIT_RATINGS


def exit_record(rows: list[dict]) -> dict:
    """SELL and TRIM pitches, scored as exits: the name's move from the tested exit (the next open) against
    SPY over the same days. An exit was right when the name then lagged SPY."""
    tr = [r["track"] for r in rows if r.get("track") and r["track"].get("ret") is not None]
    vs = [t["excess_spy"] for t in tr if t.get("excess_spy") is not None]
    return {"n": len(rows), "marked": len(tr),
            "avg_ret_after": _r(sum(t["ret"] for t in tr) / len(tr)) if tr else None,
            "avg_excess_spy_after": _r(sum(vs) / len(vs)) if vs else None,
            "right_rate": _r(sum(1 for v in vs if v < 0) / len(vs), 4) if vs else None,
            "by_rating": {k: sum(1 for r in rows if str(r.get("rating") or "").upper() == k) for k in EXIT_RATINGS},
            "by_book": {b: sum(1 for r in rows if r.get("book") == b) for b in sorted({r.get("book") for r in rows})},
            "label": "a SELL or TRIM was right when the name lagged SPY after the next open"}


def gaps(rows: list[dict]) -> dict:
    """Why a column of the record is empty, in words, so the page says "not in data" and the reason
    instead of a bare dash."""
    n = len(rows)
    tr = [r.get("track") or {} for r in rows]
    out = {}
    if n and not any(t.get("excess_sector") is not None for t in tr):
        no_sec = sum(1 for r in rows if not sector_etf(r.get("sector")))
        out["avg_excess_sector"] = (f"not in data: {no_sec} of {n} pitches have no sector on file, so there is no "
                                    "sector ETF to compare with" if no_sec else
                                    "not in data: the sector ETFs have no bars for these days")
    if n and not any(t.get("r") is not None for t in tr):
        stops = sum(1 for r in rows if _f((r.get("plan") or {}).get("stop")))
        out["avg_r"] = (f"not in data: {stops} of {n} pitches carry a stop, and R is measured in stop distances "
                        "(the momentum books have no stop)")
    return out


def track_record(rows: list[dict]) -> dict:
    """The scorecard: how the desk's pitches have done, cut every way the team asks about."""
    def by(key):
        keys = sorted({str(key(r)) for r in rows if key(r) is not None})
        return {k: agg([r for r in rows if str(key(r)) == k]) for k in keys}
    return {"all": agg(rows), "by_book": by(lambda r: r.get("book")),
            "by_bucket": by(lambda r: (r.get("plan") or {}).get("bucket")),
            "by_rank": by(lambda r: r.get("drank")), "by_sector": by(lambda r: r.get("sector")),
            # untested: pitches by the name's news sentiment when it was pitched, kept apart so the team can
            # see whether a sentiment gate would have helped before anyone proposes one
            "by_sentiment": by(lambda r: r.get("sent_bucket")),
            # a person's idea and a rule's signal are different things: scored apart, so each can be judged
            "by_kind": by(lambda r: "analyst" if r.get("book") == "analyst" else "rule")}


def spread(rows: list[dict], top: int = 3) -> dict:
    """How much of the average rests on a few names: the middle pitch, and the average without the best `top`.
    An average of a few dozen pitches can be carried by two or three of them, and the page should say so."""
    rs = sorted(((r["symbol"], (r.get("track") or {}).get("ret"), (r.get("track") or {}).get("excess_spy")) for r in rows
                 if (r.get("track") or {}).get("ret") is not None), key=lambda x: -x[1])
    if len(rs) <= top:
        return {"n": len(rs), "available": False}
    days: dict = {}                      # pitches made on one day share that day's market: closer to one bet than many
    for r in rows:
        if (r.get("track") or {}).get("ret") is not None:
            days[r.get("as_of")] = days.get(r.get("as_of"), 0) + 1
    big = max(days.items(), key=lambda kv: (kv[1], str(kv[0])))
    rets = sorted(x[1] for x in rs)
    exs = sorted(x[2] for x in rs if x[2] is not None)

    def med(v):
        return None if not v else round((v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2), 5)
    total, best = sum(rets), rs[:top]
    rest = [x[1] for x in rs[top:]]
    return {"n": len(rs), "available": True, "avg_ret": round(total / len(rs), 5), "median_ret": med(rets), "median_excess_spy": med(exs),
            "top": [{"symbol": x[0], "ret": round(x[1], 5)} for x in best],
            "avg_ret_without_top": round(sum(rest) / len(rest), 5),
            "top_share_of_avg": round(sum(x[1] for x in best) / total, 4) if total > 0 else None,
            "days": len(days), "top_day": {"day": big[0], "n": big[1]}}


COST_SIDE = 0.0005               # assumed: 5 hundredths of a percent each way, the same as the pitch watch books
MIN_SPLIT = 100                  # scored pitches a side before a split by a context tag is worth reading


def honest(rows: list[dict], frame) -> dict:
    """The buy record with two things the plain record leaves out: a stop that was gapped through is booked at that
    day's open (the plain record books it at the stop level, which no order could have got), and an assumed cost
    each way. Computed beside the record; no stored pitch changes. ``frame`` gives a symbol's daily bars."""
    n = gapped = 0
    plain = gap = ex = 0.0
    n_ex = 0
    for r in rows:
        t = r.get("track") or {}
        if t.get("ret") is None:
            continue
        ret = t["ret"]
        entry, stop = _f(r.get("entry_open")), _f((r.get("plan") or {}).get("stop"))
        if r.get("status") == "closed" and r.get("close_reason") == "stop" and entry and stop:
            try:
                px = frame(r["symbol"])
                o = _f(px.loc[pd.Timestamp(r["closed_at"]), "open"])
            except Exception:
                o = None
            if o and o < stop:
                ret, gapped = o / entry - 1, gapped + 1
        n, plain, gap = n + 1, plain + t["ret"], gap + ret
        if t.get("spy") is not None:
            n_ex, ex = n_ex + 1, ex + ret - 2 * COST_SIDE - t["spy"]
    if not n:
        return {"n": 0, "available": False}
    out = {"n": n, "available": True, "gapped": gapped, "cost_side": COST_SIDE, "avg_ret": _r(plain / n),
           "avg_ret_gap": _r(gap / n), "avg_ret_net": _r(gap / n - 2 * COST_SIDE),
           "avg_excess_net": _r(ex / n_ex) if n_ex else None}
    out["words"] = (f"Stricter count of the same {n} buys: {gapped} opened below the stop and "
                    f"{'is' if gapped == 1 else 'are'} booked at that open, and {COST_SIDE:.2%} a side is taken off as an "
                    f"assumed cost. That gives {out['avg_ret_net']:+.1%} on average"
                    + (f", {out['avg_excess_net']:+.1%} against SPY" if out["avg_excess_net"] is not None else "")
                    + f" (plain record {out['avg_ret']:+.1%}). Against SPY here always means from the entry's open to the "
                      "exit or latest close, SPY over the same days.")
    return out


LUCK_MIN = 10                    # scored pitches on each side before a split enters the luck check
LUCK_SHUFFLES = 1000


def _t(x, m):
    a, b = x[m], x[~m]
    v = a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b)
    return float((a.mean() - b.mean()) / v ** 0.5) if v > 0 else 0.0


def tag_luck(splits: dict, x, days=None, shuffles: int = LUCK_SHUFFLES, seed: int = 20261230) -> dict | None:
    """One luck check for ALL the splits at once. With many tags, one will look good by chance: so the largest gap
    among them is compared with the largest gap in the same pitches with their results shuffled. ``p_family`` is how
    often shuffled results beat it; small (under 0.05) means the best split is unlikely to be luck alone.
    With ``days`` (each pitch's signal day) results are shuffled only among pitches of the same day: pitches made on
    one day rise and fall together, and a tag that is common on one good day must not get the credit for that day."""
    import numpy as np
    if not splits:
        return None
    rng = np.random.default_rng(seed)
    groups = [np.flatnonzero(np.asarray(days) == d) for d in sorted(set(days))] if days is not None else None

    def shuffled():
        if groups is None:
            return rng.permutation(x)
        xs = x.copy()
        for g in groups:
            xs[g] = x[rng.permutation(g)]
        return xs
    obs = {k: _t(x, m) for k, m in splits.items()}
    top = max(obs, key=lambda k: abs(obs[k]))
    beat = sum(max(abs(_t(xs, m)) for m in splits.values()) >= abs(obs[top]) for xs in (shuffled() for _ in range(shuffles)))
    return {"splits": len(splits), "largest": top, "t": round(obs[top], 2), "p_family": round((beat + 1) / (shuffles + 1), 4),
            "shuffles": shuffles, "within_day": groups is not None}


TAG_ON = (True, "bad news", "miss", "downgrade", "both", "target")     # the values that mean "this happened"


def together(rows: list[dict], top: int = 10, min_both: int = 3) -> list[dict]:
    """Which tags fire on the same pitches. Two tags that mostly arrive together are one situation, not two findings,
    and the first to appear is an early sign of the other. ``share`` = pitches with both over pitches with the rarer."""
    on: dict = {}
    for i, r in enumerate(rows):
        for k, v in (r.get("tags") or {}).items():
            if any(v is o or (isinstance(o, str) and v == o) for o in TAG_ON):
                on.setdefault(k, set()).add(i)
    out = []
    keys = sorted(on)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            both = len(on[a] & on[b])
            if both >= min_both:
                out.append({"a": a, "b": b, "both": both, "a_n": len(on[a]), "b_n": len(on[b]),
                            "share": round(both / min(len(on[a]), len(on[b])), 3)})
    return sorted(out, key=lambda o: (-o["share"], -o["both"]))[:top]


def by_tag(rows: list[dict], expect: dict | None = None) -> dict:
    """The buy record split by each zero-weight context tag stored with the pitch, with what each tag was expected to
    do (written down before any result) and one luck check across all the splits. A reading, not a test: no split
    means anything until both sides have about ``MIN_SPLIT`` scored pitches."""
    import numpy as np
    if expect is None:
        from .news import TAG_EXPECT as expect
    tagged = [r for r in rows if r.get("tags")]
    scored = [r for r in tagged if (r.get("track") or {}).get("excess_spy") is not None]
    x = np.array([r["track"]["excess_spy"] for r in scored], dtype=float)
    out, splits = {}, {}
    for key in expect:
        g: dict = {}
        for r in tagged:
            v = r["tags"].get(key)
            if v is None:
                continue
            a = g.setdefault(str(v), {"n": 0, "marked": 0, "sum": 0.0})
            a["n"] += 1
            e = (r.get("track") or {}).get("excess_spy")
            if e is not None:
                a["marked"], a["sum"] = a["marked"] + 1, a["sum"] + e
        if not g:
            continue
        out[key] = {"expected": expect[key][0], "basis": expect[key][1],
                    "groups": {k: {"n": a["n"], "marked": a["marked"],
                                   "avg_excess_spy": _r(a["sum"] / a["marked"]) if a["marked"] else None} for k, a in sorted(g.items())}}
        for val in g:
            m = np.array([str(r["tags"].get(key)) == val for r in scored], dtype=bool)
            if LUCK_MIN <= m.sum() <= len(m) - LUCK_MIN and f"{key}={val}" not in splits and not (len(g) == 2 and any(k.startswith(key + "=") for k in splits)):
                splits[f"{key}={val}"] = m
    luck = tag_luck(splits, x, [r.get("as_of") for r in scored])
    words = (f"{len(tagged)} buy pitches carry context tags so far. A split is not worth reading until each side has "
             f"about {MIN_SPLIT} scored pitches; the tags carry no weight in any call.")
    if luck:
        words += (f" Luck check across all {luck['splits']} splits: the largest gap ({luck['largest']}) would be matched by "
                  f"results shuffled within each day {luck['p_family']:.0%} of the time.")
    pairs = together(tagged)
    if pairs:
        words += " Tags that arrive together: " + "; ".join(f"{o['a']} with {o['b']} ({o['both']} pitches)" for o in pairs[:3]) + "."
    return {"tags": out, "tagged": len(tagged), "min_split": MIN_SPLIT, "luck": luck, "together": pairs, "words": words}


def first_per_name(rows: list[dict]) -> list[dict]:
    """The earliest row per symbol: a rule that says SELL on three days running made one call, not three."""
    out: dict = {}
    for r in sorted(rows, key=lambda r: str(r.get("as_of"))):
        out.setdefault(r.get("symbol"), r)
    return list(out.values())


# --------------------------------------------------------------------------- storage
class PitchBook:
    def __init__(self, db: DeskDB, data_dir=None):
        self.db = db
        self.data_dir = data_dir                   # set on a site that mirrors live's analyst pitches (the test site)
        self._pulled = 0.0

    def pull_live(self, force: bool = False) -> list[str]:
        """On the test site: copy analyst pitches filed on the live site into this book, once each, with their memo
        files, so they show here at once. Reads live's folder only (never writes there). At most every 15 seconds."""
        import shutil
        import time
        if self.data_dir is None or (not force and time.monotonic() - self._pulled < 15):
            return []
        self._pulled = time.monotonic()
        from abg.research_bot.livemirror import live_dir, ro_rows
        rows = ro_rows(self.data_dir, "stocks/desk.sqlite3", "SELECT * FROM pitch WHERE book='analyst'")
        took = []
        for r in rows:
            if self.db.q("SELECT 1 FROM pitch WHERE id=?", (r["id"],)):
                continue
            row = {**self._row(r), "from_live": True}
            self.save(row)
            self.db.log("pitch", row["id"], row["status"], "filed on the live site (copied to the test site)", at=row.get("opened_at") or now_iso())
            took.append(row["id"])
            live, own = live_dir(self.data_dir), Path(self.data_dir) / "stocks" / "memos"
            src = live / "stocks" / "memos" if live else None
            if src is not None and src.is_dir() and re.fullmatch(r"[\w.^-]+", row["id"]):
                own.mkdir(parents=True, exist_ok=True)
                for f in src.glob(f"{row['id']}*"):
                    if f.is_file() and f.suffix in (".md", ".json", ".png") and not (own / f.name).exists():
                        shutil.copyfile(f, own / f.name)
        return took

    def _row(self, r) -> dict:
        d = json.loads(r["data"])
        d.update({"id": r["id"], "symbol": r["symbol"], "book": r["book"], "as_of": r["as_of"],
                  "status": r["status"], "rating": r["rating"] or d.get("rating"),
                  "closed_at": r["closed_at"], "close_reason": r["close_reason"]})
        return d

    def rows(self, status: tuple | None = None, limit: int = 2000) -> list[dict]:
        self.pull_live()
        sql, args = "SELECT * FROM pitch", ()
        if status:
            sql += f" WHERE status IN ({','.join('?' * len(status))})"
            args = tuple(status)
        return [self._row(r) for r in self.db.q(sql + " ORDER BY as_of, id LIMIT ?", args + (limit,))]

    def get(self, pid: str) -> dict | None:
        self.pull_live()
        r = self.db.q("SELECT * FROM pitch WHERE id=?", (pid,))
        return self._row(r[0]) if r else None

    def has(self, as_of: str, book: str, symbol: str) -> bool:
        return bool(self.db.q("SELECT 1 FROM pitch WHERE as_of=? AND book=? AND symbol=?", (as_of, book, symbol)))

    def save(self, row: dict) -> None:
        self.db.x(
            "INSERT INTO pitch(id, symbol, book, as_of, status, rating, closed_at, close_reason, data) "
            "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET as_of=excluded.as_of, status=excluded.status, rating=excluded.rating, "
            "closed_at=excluded.closed_at, close_reason=excluded.close_reason, data=excluded.data",
            (row["id"], row["symbol"], row["book"], row["as_of"], row.get("status") or "new", row.get("rating"),
             row.get("closed_at"), row.get("close_reason"), json.dumps(row, default=str)))

    def add(self, row: dict, note: str = "pitched at the close") -> bool:
        if self.get(row["id"]) or self.has(row["as_of"], row["book"], row["symbol"]):
            return False
        row = {**row, "status": row.get("status") or "new", "opened_at": row.get("opened_at") or now_iso()}
        self.save(row)
        self.db.log("pitch", row["id"], row["status"], note, at=row["opened_at"])
        return True

    def set_status(self, row: dict, status: str, note: str | None = None) -> None:
        if row.get("status") == status:
            return
        row["status"] = status
        self.save(row)
        self.db.log("pitch", row["id"], status, note)

    def history(self, pid: str) -> list[dict]:
        return self.db.history("pitch", pid)

    def open_by_symbol(self) -> dict[str, dict[str, dict]]:
        out: dict[str, dict[str, dict]] = {}
        for r in self.rows(OPEN):
            out.setdefault(r["symbol"], {})[r["book"]] = r
        return out

    def exit_signal(self, symbol: str, book: str, as_of: str, price: float | None, reason: str) -> dict | None:
        """A rule exit on an open pitch: remember it; ``resolve`` closes the pitch at the next open."""
        row = self.open_by_symbol().get(symbol, {}).get(book)
        if not row or row.get("exit_signal") or as_of <= row["as_of"]:
            return None
        row["exit_signal"] = {"as_of": as_of, "price": price, "reason": reason}
        self.save(row)
        self.db.log("pitch", row["id"], row["status"], f"rule exit signalled: {reason.replace('_', ' ')}")
        return row

    def counts(self, as_of: str | None = None) -> dict:
        rows = self.db.q("SELECT status, COUNT(*) n FROM pitch GROUP BY status")
        c = {r["status"]: r["n"] for r in rows}
        out = {"new": c.get("new", 0), "active": c.get("active", 0), "closed": c.get("closed", 0)}
        if as_of:
            out["closed_today"] = self.db.q("SELECT COUNT(*) n FROM pitch WHERE closed_at=?", (as_of,))[0]["n"]
        return out

    def migrate(self, rows: list[dict]) -> int:
        """Carry the old ``pitches.json`` rows over, once. Nothing is dropped: every row becomes a pitch
        with its marks, and the history says where it came from."""
        n = 0
        for r in rows or []:
            if not r.get("symbol") or not r.get("as_of") or not r.get("book"):
                continue
            rid = r.get("id") or f"{r['as_of']}-{r['book']}-{r['symbol']}"
            row = {**r, "id": rid, "status": "new", "rating": (r.get("plan") or {}).get("rating") or "BUY",
                   "migrated": True, "opened_at": r["as_of"]}
            if self.add(row, note="carried over from pitches.json"):
                n += 1
        return n
