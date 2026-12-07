"""Batch 45: professional news (Alpaca's Benzinga feed) joined to the clean pool as 20-session event books.

Registered Dec 7 2026 (docs/29, batch 45). Protocol v3.3. Third free source from the Dec 6 decision (FINRA, then SEC
XBRL, then Alpaca/Benzinga news). The fetch fills the news archive (scripts/news_archive.py, <data>/research/news/
news.sqlite, rows written once and never changed) with every Benzinga story tagged with a pool name from 2018-01-01 to
2025-06-30, in chunks of pool symbols, resumable (progress table, keys pool45:<chunk>). The run reads only the archive.
A story's event date is its New York calendar day; the batch 22 engine enters at the close of the first session AFTER
that day, so a pre-open story costs one session of lag (conservative, same for every book). Five books, SPY-hedged,
10 bps stock / 0.75 bps SPY / 5%/yr borrow, the usual price and liquidity filters:

  news_burst20_short     a name's story count on one day is >= 5 and >= 4x its own mean daily count over the previous
                         60 calendar days (attention burst; one entry per name per 40 sessions): short 20 sessions.
  news_neg20_short       the day's headlines score <= -2 on the fixed word lists below (negative words minus positive
                         words, whole words, case folded; one entry per name per 20 sessions): short 20 sessions.
  news_pos20_long        the day's headlines score >= +2: long 20 sessions.
  offering_news20_short  a headline announces or prices an offering, placement or at-the-market programme (regex
                         below; one entry per name per 60 sessions): short 20 sessions. The news-time twin of the
                         8-K 3.02 / 424B5 / Form D dilution edges, days before the filing.
  downgrade_news20_short a headline says the name was downgraded (regex below; one per name per 40 sessions): short 20.

No blend. Fewer than MIN_EVENTS events used reads "not in data" and the trial still counts. Ledger 304 -> 309 (re-registered after the first Lab build took 303).

  cd ~/abg-next && .venv/bin/python scripts/news_batch45.py fetch         (Alpaca news, paper keys in .env; hours)
  cd ~/abg-next && .venv/bin/python scripts/news_batch45.py fingerprint | run

Writes research/books/batch45.json and batch45_<book>.csv, research/news/batch45_days.csv. Keys travel in headers only
and are never printed. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
import time
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import cost_stress as CS  # noqa: E402
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import news_archive as NA  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SHORT20 = {"hold": 20, "per_event": 0.02, "cap": 0.5, "side": -1}
LONG20 = {"hold": 20, "per_event": 0.02, "cap": 1.0, "side": 1}
MIN_EVENTS = 200
NEG = ["downgrade", "downgrades", "downgraded", "lawsuit", "lawsuits", "investigation", "investigates", "probe", "recall", "recalls",
       "misses", "miss", "cuts", "cut", "plunges", "plunge", "falls", "tumbles", "sinks", "slumps", "slump", "bankruptcy", "delisting",
       "delist", "default", "warning", "warns", "fraud", "halt", "halted", "weak", "loss", "losses", "layoffs", "suspends", "resigns",
       "dilution", "subpoena", "shortfall", "disappoints", "disappointing", "lowers", "lowered", "withdraws", "fails", "failed"]
POS = ["upgrade", "upgrades", "upgraded", "beats", "beat", "raises", "raise", "record", "surges", "surge", "jumps", "jump", "soars",
       "soar", "gains", "approval", "approves", "approved", "contract", "wins", "win", "buyback", "repurchase", "profit", "strong",
       "growth", "partnership", "expands", "exceeds", "tops", "outperform", "accelerates", "rallies", "higher"]
OFFERING_RE = (r"\b(prices?|pricing|priced|announces?|announced|proposed|launches?|commences?|closes?|closing of)\b.*\b(public offering|"
               r"direct offering|registered direct|private placement|at-the-market|atm (program|programme|offering)|underwritten offering|"
               r"secondary offering|offering of (common|ordinary) (stock|shares)|unit offering|convertible notes? offering)\b")
DOWNGRADE_RE = r"\bdowngrade[sd]?\b"
SPEC = {
    "batch": "batch45", "protocol": "v3.3", "base": "batch22 event book; Alpaca (Benzinga) news archive, event day = New York calendar day",
    "news": {"from": "2018-01-01", "to": "2025-06-30", "source": "alpaca", "chunk": 40, "archive": "research/news/news.sqlite"},
    "signal": {"burst_min_stories": 5, "burst_x": 4.0, "burst_baseline_days": 60, "burst_dedupe_sessions": 40,
               "score_neg_max": -2, "score_pos_min": 2, "score_dedupe_sessions": 20, "offering_dedupe_sessions": 60,
               "downgrade_dedupe_sessions": 40},
    "lexicon": {"neg": NEG, "pos": POS, "offering_re": OFFERING_RE, "downgrade_re": DOWNGRADE_RE},
    "books": {"news_burst20_short": {"events": "burst", "rule": SHORT20}, "news_neg20_short": {"events": "neg", "rule": SHORT20},
              "news_pos20_long": {"events": "pos", "rule": LONG20}, "offering_news20_short": {"events": "offering", "rule": SHORT20},
              "downgrade_news20_short": {"events": "downgrade", "rule": SHORT20}},
    "borrow_pa": 0.05, "min_events": MIN_EVENTS, "blends": {}, "hindsight": [],
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 304, "this_batch": 5, "alpha": 0.05},
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "b22": B22.fingerprint()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 45 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def pool_symbols(data: Path) -> list[str]:
    return sorted(json.loads((data / "research" / "wide_clean" / "_pool.json").read_text())["ever_eligible"])


def chunks(syms: list[str]) -> list[list[str]]:
    n = SPEC["news"]["chunk"]
    return [syms[i:i + n] for i in range(0, len(syms), n)]


def fetch(s, data: Path) -> dict:
    import httpx
    if not (s.alpaca_key_id and s.alpaca_secret_key):
        return {"error": "no Alpaca keys in .env (paper keys are enough for news)"}
    db = NA.open_db(data / SPEC["news"]["archive"])
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id, "APCA-API-SECRET-KEY": s.alpaca_secret_key}
    syms = pool_symbols(data)
    cs = chunks(syms)
    start, end = SPEC["news"]["from"] + "T00:00:00Z", SPEC["news"]["to"] + "T23:59:59Z"
    rep = {"pool_names": len(syms), "chunks": len(cs), "done_before": 0, "fetched_now": 0, "calls": 0, "added": 0, "errors": {}, "seconds": 0}
    t0 = time.time()
    with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
        for i, c in enumerate(cs):
            key = f"pool45:{i}"
            if db.execute("SELECT 1 FROM progress WHERE source='alpaca' AND key=?", (key,)).fetchone():
                rep["done_before"] += 1
                continue
            try:
                r = NA.alpaca_pull(cl, db, ah, start, end, "backfill", symbols=",".join(c))
            except Exception as e:
                rep["errors"][key] = str(e) if isinstance(e, RuntimeError) else type(e).__name__
                if len(rep["errors"]) >= 5:
                    break
                continue
            db.execute("INSERT OR REPLACE INTO progress VALUES ('alpaca', ?, ?)", (key, NA.now_utc()))
            db.commit()
            rep["fetched_now"] += 1
            rep["calls"] += r["calls"]
            rep["added"] += r["added"]
            print(f"PROGRESS {i + 1}/{len(cs)}", flush=True)
            if (i + 1) % 10 == 0:
                print(json.dumps({"chunk": i + 1, "of": len(cs), "calls": rep["calls"], "added": rep["added"], "seconds": round(time.time() - t0)}), flush=True)
    rep["seconds"] = round(time.time() - t0)
    rep["complete"] = rep["done_before"] + rep["fetched_now"] == len(cs)
    rep["archive"] = NA.status(db)
    return rep


def fetch_complete(data: Path) -> tuple[bool, int, int]:
    db = sqlite3.connect(data / SPEC["news"]["archive"])
    n = db.execute("SELECT COUNT(*) FROM progress WHERE source='alpaca' AND key LIKE 'pool45:%'").fetchone()[0]
    total = len(chunks(pool_symbols(data)))
    return n == total, n, total


def headline_score(h: str, neg: set[str], pos: set[str]) -> int:
    w = re.findall(r"[a-z']+", (h or "").lower())
    return sum(1 for x in w if x in pos) - sum(1 for x in w if x in neg)


def story_days(data: Path, pool: set[str]) -> tuple[pd.DataFrame, dict]:
    """One row per (symbol, New York day): stories, headline score, offering and downgrade flags; pool names only."""
    db = sqlite3.connect(data / SPEC["news"]["archive"])
    q = "SELECT source_id, published, symbols, headline FROM items WHERE source='alpaca' AND published >= ? AND published <= ?"
    rows = db.execute(q, (SPEC["news"]["from"], SPEC["news"]["to"] + "T23:59:59Z")).fetchall()
    neg, pos = set(NEG), set(POS)
    off_re, dn_re = re.compile(OFFERING_RE, re.I), re.compile(DOWNGRADE_RE, re.I)
    out = []
    for sid, pub, syms, h in rows:
        tagged = [x for x in (syms or "").split(",") if x in pool]
        if not tagged or not pub:
            continue
        sc, off, dn = headline_score(h, neg, pos), bool(off_re.search(h or "")), bool(dn_re.search(h or ""))
        for x in tagged:
            out.append((x, pub, sc, off, dn))
    df = pd.DataFrame(out, columns=["symbol", "published", "score", "offering", "downgrade"])
    rep = {"stories": len(rows), "pool_story_tags": int(len(df))}
    if df.empty:
        return pd.DataFrame(columns=["symbol", "date", "n", "score", "offering", "downgrade"]), rep
    t = pd.to_datetime(df["published"], utc=True, errors="coerce")
    df["date"] = t.dt.tz_convert("America/New_York").dt.normalize().dt.tz_localize(None)
    df = df.dropna(subset=["date"])
    g = df.groupby(["symbol", "date"]).agg(n=("score", "size"), score=("score", "sum"), offering=("offering", "max"), downgrade=("downgrade", "max")).reset_index()
    rep.update({"symbol_days": int(len(g)), "names": int(g["symbol"].nunique()), "first_day": str(g["date"].min().date()), "last_day": str(g["date"].max().date()),
                "median_stories_per_symbol_day": float(g["n"].median()), "offering_days": int(g["offering"].sum()), "downgrade_days": int(g["downgrade"].sum())})
    return g.sort_values(["symbol", "date"]).reset_index(drop=True), rep


def _dedupe(e: pd.DataFrame, idx: pd.DatetimeIndex, sessions: int) -> pd.DataFrame:
    """Keep one event per symbol per `sessions` trading sessions (counted on the price calendar)."""
    pos = np.searchsorted(idx.values, e["date"].values, side="right")
    e = e.assign(_i=pos).sort_values(["symbol", "date"])
    keep, last = [], {}
    for sym, i in zip(e["symbol"], e["_i"]):
        ok = sym not in last or i - last[sym] >= sessions
        keep.append(ok)
        if ok:
            last[sym] = i
    return e[keep][["symbol", "date"]].reset_index(drop=True)


def all_events(days: pd.DataFrame, idx: pd.DatetimeIndex) -> tuple[dict[str, pd.DataFrame], dict]:
    sg = SPEC["signal"]
    d = days.copy()
    # own baseline: mean stories per calendar day over the previous 60 days (days without stories count as zero)
    base = []
    for sym, g in d.groupby("symbol", sort=False):
        s = g.set_index("date")["n"].asfreq("D", fill_value=0)
        m = s.shift(1).rolling(sg["burst_baseline_days"], min_periods=sg["burst_baseline_days"]).mean()
        base.append(m.reindex(g["date"]).to_numpy())
    d["base"] = np.concatenate(base) if base else np.array([])
    sel = {
        "burst": (d["n"] >= sg["burst_min_stories"]) & d["base"].notna() & (d["n"] >= sg["burst_x"] * d["base"]) & (d["base"] > 0),
        "neg": d["score"] <= sg["score_neg_max"],
        "pos": d["score"] >= sg["score_pos_min"],
        "offering": d["offering"].astype(bool),
        "downgrade": d["downgrade"].astype(bool),
    }
    dd = {"burst": sg["burst_dedupe_sessions"], "neg": sg["score_dedupe_sessions"], "pos": sg["score_dedupe_sessions"],
          "offering": sg["offering_dedupe_sessions"], "downgrade": sg["downgrade_dedupe_sessions"]}
    ev, rep = {}, {}
    for k, m in sel.items():
        raw = d.loc[m.fillna(False), ["symbol", "date"]]
        e = _dedupe(raw, idx, dd[k]) if len(raw) else raw.reset_index(drop=True)
        ev[k] = e
        rep[k] = {"days_flagged": int(len(raw)), "events": int(len(e)), "names": int(e["symbol"].nunique()) if len(e) else 0}
    return ev, rep


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run"):
        sys.exit("usage: python scripts/news_batch45.py fetch | fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if argv[0] == "fetch":
        print(json.dumps(fetch(s, data)))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 45 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch45", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch45.json"
    if res_file.exists():
        sys.exit("batch 45 already ran; a rerun would be a new trial. Register a new batch instead")
    archive = data / SPEC["news"]["archive"]
    if not archive.exists():
        sys.exit("needs `fetch` first")
    done, n, total = fetch_complete(data)
    if not done:
        sys.exit(f"fetch incomplete: {n} of {total} symbol chunks stored; run `fetch` again (it resumes)")
    clean = data / "research" / "wide_clean"
    inputs = [clean / "close.pkl", clean / "volume.pkl", clean / "_pool.json", data / "research" / "dtb3.csv", archive]
    prov = RG.provenance(Path(__file__), inputs, base=data)
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    pool = set(pool_symbols(data))
    days, day_rep = story_days(data, pool)
    days.to_csv(data / "research" / "news" / "batch45_days.csv", index=False)
    ev, ev_rep = all_events(days, idx)
    ev_rep = {"data": day_rep, **ev_rep}
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    spy_ret = spy.pct_change(fill_method=None)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    books, books0, info, thin = {}, {}, {}, {}
    for k, b in SPEC["books"].items():
        e = ev[b["events"]]
        books[k], info[k] = B22.event_book(e, C, V, spy, rf, b["rule"], B22.SPEC["bps"], SPEC["borrow_pa"])
        books0[k], _ = B22.event_book(e, C, V, spy, rf, b["rule"], {"stock": 0.0, "SPY": 0.0}, SPEC["borrow_pa"])
        thin[k] = int(info[k].get("events_used") or 0) < MIN_EVENTS
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar, "last_bar": str(idx[-1].date()),
           "events": ev_rep, "info": info, "results": {}, "regimes": {}}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(SPEC["news"]["from"])].dropna()
        if len(r) < 252:
            res["results"][k] = {"tier_v33": "not in data", "why": f"{len(r)} sessions of returns", "hindsight": False}
            continue
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        rec = r[r.index >= pd.Timestamp(B19.SPEC["recent_from"])]
        yr = {}
        for y, g in rec.groupby(rec.index.year):
            up, dn = float(g[g > 0].sum()), float(-g[g < 0].sum())
            yr[int(y)] = round(up / dn, 3) if dn > 0 else None
        vals = [v for v in yr.values() if v is not None]
        sc["pf_by_year_recent"], sc["pf_year_mean"], sc["pf_year_worst"] = yr, (round(sum(vals) / len(vals), 3) if vals else None), (min(vals) if vals else None)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["hindsight"] = False
        sc["tier_v33"] = ("not in data" if thin.get(k) else "passes" if base and sig and rs >= 1.2 and ch.get("pf_rule")
                          else "kept" if base and rs >= 1.0 else "close to goal" if base and rs >= 0.8 else "below")
        if thin.get(k):
            sc["why"] = f"{info[k].get('events_used')} events used, under the {MIN_EVENTS} minimum fixed before the run"
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch45_{k}.csv", header=True)
    row = RG.record(name="batch45", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 45: Benzinga news on the clean pool (attention burst, headline score, offering and downgrade headlines)")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar")}))
    print("EVENTS " + json.dumps(ev_rep, default=str))
    print("INFO " + json.dumps(info))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "pf_year_mean", "pf_year_worst", "pf_by_year_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa",
            "beta", "alpha_t", "sharpe_diff_t", "dsr", "checks", "v32_significant", "tier_v33", "near_stretch", "stretch_2_0", "why", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print("STRETCH " + json.dumps({k: v.get("recent_wf_sharpe") for k, v in res["results"].items() if (v.get("recent_wf_sharpe") or 0) >= 1.8}))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
