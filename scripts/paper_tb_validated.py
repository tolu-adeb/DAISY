"""Forward paper record of TB-ICT's validated signals (lab request c4ddb74b2d), the futures exam for that line.

Toluwani, Dec 7 2026 6:55 PM ET (card "Paper the validated signals"): stop back-test rounds on TB-ICT and let forward
paper decide; "bet" to pulling NQ 1-minute bars from the club's Databento credit for paper scoring only. Internal paper:
no broker order, no Alpaca account, the kill switch is not touched, and no search or batch may read these bars.

Rule (fixed Dec 7 2026 before any later signal was seen; from docs/29 "TB-ICT at signal validated"):
  entry  = open of the first NQ minute after the "SIGNAL VALIDATED" post (about the validation minute's close)
  stop   = the posted stop; skipped if price is already past it at entry
  exit   = all out at the posted Target 1 (1R from entry if none) on a 1-tick trade-through; stop first when a minute
           touches both; anything open is closed at the 15:58 open
  cost   = 1 NQ point a side; result in R (points / |entry - stop|) and in NQ points a contract

Signals come from the bot's Discord exports uploaded to the Lab (DiscordChatExporter JSON, or JSON Lines with
ts_utc/embeds) in <data>/research_bot/lab_uploads (and live's, read-only). Only signals from 2026-10-23 on are tracked
(earlier ones were used to design the rule). Bars come from Databento (GLBX.MDP3, NQ.v.0, ohlcv-1m, 09:30-16:00 ET) with
the key in ~/.databento_key (never printed); every pull is priced first and refused past $1 a run or $3 a month.
Bars are cached in ~/minute-data/futures_paper/. Writes <data>/research/paper/tb_validated.json and .csv.

Took or skipped (his yes, Dec 23 2026; report only): when his own fill log is among the Lab uploads (a CSV whose header
starts date,time,ticker,side), each signal inside the log's dates is marked "took" (a fill on the same side within 6
minutes of the post) or "skipped", and the summary scores the two groups apart. Every signal is still scored by the
same rule above, never by his fills, so the split asks one thing: does his choice of signals pick the better ones.
The window and the rule were fixed before any split was read on forward signals.

  python scripts/paper_tb_validated.py run        # from ~/abg-next after 16:20 ET (paper_track calls it)
  python scripts/paper_tb_validated.py selftest   # synthetic, no network
Research, not advice.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
BOOK, TRACK_FROM, RULE_FIXED = "tb_validated", "2026-10-23", "2026-12-08"
TIER = "forward paper exam (lab request c4ddb74b2d); back-test rounds found no edge at validation (docs/29)"
# Second book (Toluwani, card "All three", Dec 8 2026 12:29 PM ET): the bot's runaway trade ideas, chased at market when
# posted ("price is already N pts past the entry, don't chase"). Same exits and costs. Never back-tested: untested.
BOOKS = {
    BOOK: {"kind": "validated", "track_from": TRACK_FROM, "rule_fixed": RULE_FIXED, "name": "TB-ICT validated signals", "tier": TIER},
    "tb_runaway": {"kind": "runaway", "track_from": "2026-10-16", "rule_fixed": "2026-12-09", "name": "TB-ICT runaway ideas, chased",
                   "tier": "untested forward paper (lab request c4ddb74b2d): market entry when the bot posts a trade idea that is "
                           "already past its entry; never back-tested"},
}
TICK, COST = 0.25, 1.0
FILLS_HEAD, TOOK_MIN = "date,time,ticker,side", 6
RUN_CAP, MONTH_CAP = 1.0, 3.0
BARS = Path("~/minute-data/futures_paper").expanduser()
KEY = Path("~/.databento_key").expanduser()
API = "https://hist.databento.com/v0/"


# --------------------------------------------------------------------------- signals
def _num(s: str) -> float:
    return float(s.replace(",", ""))


def parse_embed(title: str, d: str, kind: str = "validated") -> dict | None:
    """One signal embed -> {side, stop, t1}; None when it is not one or lacks a stop.
    kind "validated": SIGNAL VALIDATED cards. kind "runaway": TRADE IDEA cards (not RISKY) whose text says price is already
    N pts past the entry; the side follows the stop (stop below the entry = long). The message time is the idea's post time:
    later edits (cancelled, resolved, expired) change the card, not the time."""
    t = (title or "").upper()
    st = re.search(r"Stop(?: loss)?:\*\*\s*([\d,\.]+)", d) or re.search(r"\*\*Stop\*\*\s*([\d,\.]+)", d)
    t1 = re.search(r"Target 1[^:]*:\*\*\s*([\d,\.]+)", d) or re.search(r"\*\*Target 1\*\*\s*([\d,\.]+)", d)
    if kind == "runaway":
        en = re.search(r"\*\*Entry\*\*\s*([\d,\.]+)", d)
        if "TRADE IDEA" not in t or "RISKY" in t or not re.search(r"pts past the entry", d) or not (st and en):
            return None
        side = 1 if _num(st.group(1)) < _num(en.group(1)) else -1
    else:
        if "SIGNAL VALIDATED" not in t:
            return None
        side = 1 if "LONG" in t else -1 if "SHORT" in t else 0
    if not side or not st:
        return None
    return {"side": side, "stop": _num(st.group(1)), "t1": _num(t1.group(1)) if t1 else None}


def messages(text: str) -> list[tuple[str, list]]:
    """(utc timestamp, embeds) from a DiscordChatExporter JSON file or JSON Lines with ts_utc/embeds."""
    try:
        j = json.loads(text)
        return [(m.get("timestamp") or m.get("ts_utc"), m.get("embeds") or []) for m in j.get("messages", [])]
    except (json.JSONDecodeError, AttributeError):
        out = []
        for line in text.splitlines():
            try:
                m = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(m, dict):
                out.append((m.get("ts_utc") or m.get("timestamp"), m.get("embeds") or []))
        return out


def signals(texts: list[str], kind: str = "validated") -> pd.DataFrame:
    rows = []
    for text in texts:
        for ts, embeds in messages(text):
            for e in embeds:
                s = parse_embed(e.get("title") or "", e.get("description") or "", kind)
                if s and ts:
                    rows.append({"ts": ts, **s})
    if not rows:
        return pd.DataFrame({"ts": pd.Series(dtype="datetime64[ns]"), "side": [], "stop": [], "t1": []})   # typed, so .dt works on none
    x = pd.DataFrame(rows)
    x["ts"] = pd.to_datetime(x["ts"], utc=True, format="ISO8601").dt.tz_convert("America/New_York").dt.tz_localize(None)
    x = x.sort_values("ts").reset_index(drop=True)
    keep, recent = [], []                       # the same signal posted in two channels: same side and stop within 5 min
    for i, r in x.iterrows():
        recent = [q for q in recent if (r["ts"] - q["ts"]).total_seconds() <= 300]
        if not any(r["side"] == q["side"] and abs(r["stop"] - q["stop"]) <= 0.5 for q in recent):
            keep.append(i)
        recent.append(r)
    return x.loc[keep].reset_index(drop=True)


def fills(texts: list[str]) -> pd.DataFrame:
    """His own fill logs (date,time,ticker,side,...; ET; one row per signal per route): when and which side."""
    import csv
    rows = []
    for text in texts:
        for r in csv.DictReader(text.lstrip("\ufeff").splitlines()):
            ts = pd.to_datetime(f"{r.get('date')} {r.get('time')}", errors="coerce")
            side = {"long": 1, "buy": 1, "short": -1, "sell": -1}.get(str(r.get("side") or "").strip().lower())
            if pd.notna(ts) and side:
                rows.append({"ts": ts, "side": side})
    return pd.DataFrame(rows, columns=["ts", "side"])


def mark_took(sig: pd.DataFrame, f: pd.DataFrame) -> pd.DataFrame:
    """Adds "took": "took" / "skipped" for signals on days the fill log covers (its first to its last day), else ""."""
    sig = sig.copy()
    if f.empty or sig.empty:
        return sig.assign(took="")
    lo, hi, w = f["ts"].min().normalize(), f["ts"].max().normalize() + pd.Timedelta(days=1), pd.Timedelta(minutes=TOOK_MIN)
    sig["took"] = ["" if not lo <= r["ts"] < hi else
                   "took" if ((f["side"] == r["side"]) & ((f["ts"] - r["ts"].floor("min")).abs() <= w)).any() else "skipped"
                   for _, r in sig.iterrows()]
    return sig


# --------------------------------------------------------------------------- scoring
def score(sig: pd.Series, b: pd.DataFrame, rule_fixed: str = RULE_FIXED) -> dict:
    """b: one session's 1-minute bars (index = ET minute start, open/high/low/close), 09:30-15:59."""
    rec = {"ts": str(sig["ts"]), "day": str(sig["ts"].date()), "side": int(sig["side"]), "stop": sig["stop"], "t1": sig["t1"], "took": sig.get("took", "")}
    k0 = b.index.searchsorted(sig["ts"].floor("min") + pd.Timedelta(minutes=1))
    if len(b) < 300 or k0 >= len(b):
        return {**rec, "status": "no bars"}
    s, e, stop = int(sig["side"]), float(b["open"].iat[k0]), float(sig["stop"])
    R = abs(e - stop)
    if (stop - e) * s >= 0:
        return {**rec, "entry": e, "status": "stop already passed"}
    t1 = float(sig["t1"]) if pd.notna(sig["t1"]) else e + s * R
    flat = b.index[0].normalize() + pd.Timedelta(hours=15, minutes=58)
    px, how = float(b["close"].iat[-1]), "end"
    for k in range(k0, len(b)):
        op, hi, lo = b["open"].iat[k], b["high"].iat[k], b["low"].iat[k]
        if b.index[k] >= flat:
            px, how = op, "flat"
            break
        if (lo <= stop) if s > 0 else (hi >= stop):
            px, how = (op if (k > k0 and ((op < stop) if s > 0 else (op > stop))) else stop - s * TICK), "stop"
            break
        if k > k0 and ((hi >= t1 + TICK) if s > 0 else (lo <= t1 - TICK)):
            px, how = t1, "t1"
            break
    pts = s * (px - e) - 2 * COST
    return {**rec, "entry": e, "exit": float(px), "how": how, "R_pts": R, "pts_net": round(pts, 2), "r_net": round(pts / R, 4),
            "status": "ok", "after_rule_fixed": str(sig["ts"].date()) >= rule_fixed}


def summary(rows: list[dict]) -> dict:
    ok = [r for r in rows if r.get("status") == "ok"]
    out = {"signals": len(rows), "scored": len(ok)}
    for label, xs in (("all", ok), ("after_rule_fixed", [r for r in ok if r["after_rule_fixed"]]),
                      ("took", [r for r in ok if r.get("took") == "took"]), ("skipped", [r for r in ok if r.get("took") == "skipped"])):
        if xs:
            r = pd.Series([x["r_net"] for x in xs])
            out[label] = {"trades": len(xs), "avg_r_net": round(float(r.mean()), 3), "win_rate": round(float((r > 0).mean()), 3),
                          "pf": round(float(r[r > 0].sum() / -r[r < 0].sum()), 2) if (r < 0).any() else None,
                          "t": round(float(r.mean() / r.std(ddof=1) * len(r) ** 0.5), 2) if len(r) > 2 else None,
                          "pts_net_avg": round(float(pd.Series([x["pts_net"] for x in xs]).mean()), 2)}
    return out


# --------------------------------------------------------------------------- bars (Databento, priced first)
def session_bars(day: dt.date, cl, key: str, spent: dict, mkt: str = "NQ", full: bool = False) -> pd.DataFrame | None:
    """One session's 1-minute bars, bought once and cached. full=True is the whole globex day (18:00 ET the evening
    before to 17:00), kept in its own file, for rules whose levels use the overnight range."""
    f = BARS / f"{mkt}_1m_{'full_' if full else ''}{day:%Y%m%d}.csv"
    if not f.exists():
        t0, t1 = (f"{day - dt.timedelta(days=1)} 18:00", f"{day} 17:00") if full else (f"{day} 09:30", f"{day} 16:00")
        start = pd.Timestamp(t0, tz="America/New_York").tz_convert("UTC").isoformat()
        end = pd.Timestamp(t1, tz="America/New_York").tz_convert("UTC").isoformat()
        p = {"dataset": "GLBX.MDP3", "symbols": f"{mkt}.v.0", "stype_in": "continuous", "schema": "ohlcv-1m", "start": start, "end": end}
        c = cl.post(API + "metadata.get_cost", data=p, auth=(key, ""))
        c.raise_for_status()
        cost, month = float(c.json()), pd.Timestamp.now(tz="America/New_York").strftime("%Y-%m")
        if spent["run"] + cost > RUN_CAP or spent.get(month, 0.0) + cost > MONTH_CAP:
            raise RuntimeError(f"Databento cap reached (run ${spent['run']:.2f}, month ${spent.get(month, 0.0):.2f}); nothing bought")
        r = cl.post(API + "timeseries.get_range", data={**p, "encoding": "csv", "compression": "none", "pretty_px": "true", "pretty_ts": "true",
                                                         "map_symbols": "true"}, auth=(key, ""))
        r.raise_for_status()
        spent["run"] += cost
        spent[month] = spent.get(month, 0.0) + cost
        BARS.mkdir(parents=True, exist_ok=True)
        f.write_text(r.text)
    d = pd.read_csv(f)
    if d.empty:
        return None
    d["ts"] = pd.to_datetime(d["ts_event"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
    return d.drop_duplicates("ts").set_index("ts").sort_index()[["open", "high", "low", "close"] + [c for c in ("instrument_id",) if c in d]]


def main() -> dict:
    sys.path.insert(0, str(ROOT))
    import httpx

    from abg.config import Settings
    from abg.research_bot.livemirror import live_dir
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    texts, logs = [], []
    for folder in dict.fromkeys([data / "research_bot" / "lab_uploads", (live_dir(data) or data) / "research_bot" / "lab_uploads"]):
        for p in sorted(folder.glob("*.json*")) if folder.is_dir() else []:
            t = p.read_text(encoding="utf-8", errors="replace")
            if "SIGNAL VALIDATED" in t.upper():
                texts.append(t)
        for p in sorted(folder.glob("*.csv")) if folder.is_dir() else []:
            t = p.read_text(encoding="utf-8", errors="replace")
            if t.lstrip("\ufeff").lower().startswith(FILLS_HEAD):
                logs.append(t)
    mine = fills(logs)
    now = pd.Timestamp.now(tz="America/New_York").tz_localize(None)
    last = now.normalize() if (now.hour, now.minute) >= (16, 20) else now.normalize() - pd.Timedelta(days=1)
    spent_f = BARS / "spent.json"
    spent = {**(json.loads(spent_f.read_text()) if spent_f.exists() else {}), "run": 0.0}
    key = KEY.read_text().strip() if KEY.exists() else ""
    folder = data / "research" / "paper"
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    with httpx.Client(timeout=120.0) as cl:
        for book, cfg in BOOKS.items():
            sig = signals(texts, cfg["kind"])
            sig = mark_took(sig[(sig["ts"] >= cfg["track_from"]) & (sig["ts"].dt.normalize() <= last)], mine)
            rows, note = [], None
            for day, g in sig.groupby(sig["ts"].dt.date):
                try:
                    b = session_bars(day, cl, key, spent) if key else None
                except Exception as e:  # noqa: BLE001  (cap or network: keep what is scored, say why)
                    note = f"{type(e).__name__}: {str(e)[:160]}"
                    b = None
                rows += [score(r, b, cfg["rule_fixed"]) if b is not None else {"ts": str(r["ts"]), "day": str(day), "took": r["took"], "status": "no bars"}
                         for _, r in g.iterrows()]
            rec = {"book": book, "name": cfg["name"], "track_from": cfg["track_from"], "rule_fixed": cfg["rule_fixed"], "tier": cfg["tier"],
                   "paper_only": True, "sent_to_broker": False, "as_of": str(last.date()), "uploads_read": len(texts), "fill_logs_read": len(logs),
                   "note": note or ("no Databento key" if not key else None), **summary(rows)}
            (folder / f"{book}.json").write_text(json.dumps(rec, indent=1, default=str))
            pd.DataFrame(rows).to_csv(folder / f"{book}.csv", index=False)
            out[book] = {k: rec.get(k) for k in ("as_of", "uploads_read", "signals", "scored", "all", "note")}
    if spent["run"]:
        BARS.mkdir(parents=True, exist_ok=True)
        spent_f.write_text(json.dumps({k: round(v, 4) for k, v in spent.items() if k != "run"}))
    print(json.dumps({**out, "bought_usd_this_run": round(spent["run"], 4)}))
    return out


# --------------------------------------------------------------------------- self-check
def selftest() -> None:
    idx = pd.date_range("2026-11-02 09:30", "2026-11-02 15:59", freq="min")
    flat = pd.DataFrame({"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0}, index=idx)
    emb = {"title": "✅ SIGNAL VALIDATED — 🟢 LONG · B", "description": "**Stop:** 90\n**Target 1 (1R):** 110\n**Final target:** 130"}
    exp = json.dumps({"messages": [{"timestamp": "2026-11-02T15:00:30+00:00", "embeds": [emb]}]})   # 10:00:30 ET
    dup = json.dumps({"ts_utc": "2026-11-02T15:01:00+00:00", "embeds": [emb]})                       # other channel, same signal
    s = signals([exp, dup])
    assert len(s) == 1 and s["side"].iat[0] == 1 and s["stop"].iat[0] == 90 and s["t1"].iat[0] == 110, s
    up = flat.copy()
    up.loc["2026-11-02 10:30", ["high"]] = 110.25                     # trades through T1 by one tick
    r = score(s.iloc[0], up)
    assert r["entry"] == 100.0 and r["how"] == "t1" and abs(r["r_net"] - (10 - 2) / 10) < 1e-9, r
    both = flat.copy()
    both.loc["2026-11-02 10:30", ["high", "low"]] = [111.0, 89.0]     # touches stop and target in one minute: stop first
    r = score(s.iloc[0], both)
    assert r["how"] == "stop" and r["r_net"] < -1, r
    r = score(s.iloc[0], flat)                                        # nothing hit: out at the 15:58 open
    assert r["how"] == "flat" and r["pts_net"] == -2.0, r
    gone = flat.copy()
    gone.loc["2026-11-02 10:01":, ["open", "high", "low", "close"]] = 85.0
    assert score(s.iloc[0], gone)["status"] == "stop already passed"
    assert summary([score(s.iloc[0], up), score(s.iloc[0], both)])["scored"] == 2
    idea = {"title": "⚪ TRADE IDEA #2 CANCELLED", "description": "**The setup confirmed, but price is already 30 pts past the entry.**\n"
            "**Entry**  95  ·  zone 94 – 95\n**Stop**  105  ·  10 pts\n**Target 1**  85  ·  1.00R"}
    risky = {"title": "⚠️ RISKY TRADE IDEA — possible SELL", "description": idea["description"]}
    ru = signals([json.dumps({"messages": [{"timestamp": "2026-11-02T15:00:30+00:00", "embeds": [idea, risky, emb]}]})], "runaway")
    assert len(ru) == 1 and ru["side"].iat[0] == -1 and ru["stop"].iat[0] == 105 and ru["t1"].iat[0] == 85, ru
    assert len(signals([json.dumps({"messages": [{"timestamp": "2026-11-02T15:00:30+00:00", "embeds": [idea]}]})])) == 0
    log = "date,time,ticker,side,entry,exit,points,stop_points,r,route\n2026-11-02,10:03,NQ,long,100,108,8,10,0.8,market\n2026-11-02,10:03,NQ,long,100,108,8,10,0.8,limit\n"
    two = pd.DataFrame({"ts": pd.to_datetime(["2026-11-02 10:00:30", "2026-11-02 11:00:00", "2026-11-03 10:00:00"]), "side": [1, 1, 1]})
    assert list(mark_took(two, fills([log]))["took"]) == ["took", "skipped", ""], mark_took(two, fills([log]))       # in 6 min; too late; day not covered
    assert list(mark_took(two, fills([]))["took"]) == ["", "", ""] and len(fills(["date,time,ticker,side\nbad,bad,NQ,long\n"])) == 0
    sm = summary([{**score(mark_took(s, fills([log])).iloc[0], up)}, {**score(s.iloc[0], both), "took": "skipped"}])
    assert sm["took"]["trades"] == 1 and sm["skipped"]["trades"] == 1 and sm["took"]["avg_r_net"] == 0.8, sm
    print("selftest ok")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "selftest":
        selftest()
    elif cmd == "run":
        main()
    else:
        sys.exit("usage: python scripts/paper_tb_validated.py run | selftest")
