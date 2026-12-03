"""The edge search: pre-registered batches of day-strategy variants, every trial counted, a held-out period kept
untouched (docs/29).

Rules, fixed before the first run:

  1. A batch is written here and its fingerprint (SHA-256 of the spec) is recorded in docs/29 and committed BEFORE it
     runs. `run` refuses a batch whose spec no longer matches its recorded fingerprint.
  2. Every variant runs through the same tester and the same eight pass bars (tester.BARS), on the SEARCH window
     only (SEARCH_FROM to HOLDOUT_FROM). Every grid point tried, in every batch, goes into the ledger, and each
     variant's deflated Sharpe corrects for all trials so far, not only its own grid.
  3. The HOLDOUT window (HOLDOUT_FROM to the latest bar) is never read during the search. A variant that passes all
     eight bars in the search gets exactly one holdout run, at its last chosen parameters, with no changes. It
     counts as found only if the holdout also passes HOLDOUT_BARS.
  4. At most MAX_BATCHES batches. If none passes, the answer is "no edge found in this search", said plainly, with
     every result shown. Later batches may use what earlier ones showed, but they are registered before they run
     and their trials are counted too.

  5. A later batch may bring data no earlier batch read (new names, or earlier years of the old names). It names
     that data in its spec, so the fingerprint covers it, and it never reads a name inside a window an earlier batch
     already searched. The holdout stays the same for every name.

  cd ~/abg-next && .venv/bin/python -m abg.research_bot.search fingerprint 1
  cd ~/abg-next && .venv/bin/python -m abg.research_bot.search run 1          # refuses the live data directory
  cd ~/abg-next && .venv/bin/python -m abg.research_bot.search holdout <variant>
Research, not a signal.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

SEARCH_FROM = "2020-01-01"
HOLDOUT_FROM = "2025-07-01"
MAX_BATCHES = 3
HOLDOUT_BARS = {"min_trades": 50, "t_stat": 2.0, "keeps_edge": 0.5, "beats_random": 0.95}
DOC = Path(__file__).resolve().parents[2] / "docs" / "29-edge-search.md"

BATCHES = {
    1: {
        "why": "ORB lost after costs (-0.03R) on a thin pre-cost edge (+0.03R). Test the two fixes named before any "
               "run: a limit entry at the range high, and fewer setups with a reason behind them.",
        "variants": {
            "orb_base": {"name": "ORB, plain (rerun on the search window, the baseline)", "fixed": {"entry": "market"}},
            "orb_retest": {"name": "ORB, limit entry at the range high", "fixed": {"entry": "retest", "limit_bars": 6}},
            "orb_gap": {"name": "ORB, gap days only (open +1% or more)", "fixed": {"entry": "market", "gap_min": 0.01}},
            "orb_rvol": {"name": "ORB, heavy opening volume only (2x)", "fixed": {"entry": "market", "rvol_min": 2.0}},
            "orb_quality": {"name": "ORB, volume 1.5x and SPY agreeing", "fixed": {"entry": "market", "rvol_min": 1.5,
                                                                                    "spy_agree": True}},
            "orb_quality_retest": {"name": "ORB, volume 1.5x, SPY agreeing, limit entry",
                                   "fixed": {"entry": "retest", "limit_bars": 6, "rvol_min": 1.5, "spy_agree": True}},
            "orb_gap_quality_retest": {"name": "ORB, gap +1%, volume 1.5x, SPY agreeing, limit entry",
                                       "fixed": {"entry": "retest", "limit_bars": 6, "gap_min": 0.01, "rvol_min": 1.5,
                                                 "spy_agree": True}},
        },
        "grid_targets": [2.0, None],
    },
    2: {
        "why": "Batch 1's best variants were short of the bars on 560 to 6,900 trades. Batch 2 changes no rule: it runs "
               "the three variants that kept an edge after costs on data batch 1 never saw, to tell a real edge from "
               "luck. Unseen names: 60 S&P names picked evenly across the alphabet from the desk's built-in list, "
               "2016-01-04 to the holdout. Unseen years: batch 1's 20 names before 2020 only. SPY is read for the "
               "market filter and not traded.",
        "search_from": "2016-01-04",
        "seen": {"symbols": ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "AMD", "AVGO", "JPM",
                             "XOM", "UNH", "LLY", "COST", "NFLX", "BA", "CRM", "WMT"], "before": "2020-01-01"},
        "symbols": ["ABBV", "ACN", "ADP", "AIG", "AMGN", "AON", "AXP", "BDX", "BLK", "BSX", "CB", "CI", "CME", "COP", "CSX",
                    "D", "DIS", "EA", "ELV", "EQIX", "EXC", "FI", "GE", "GM", "HCA", "HUM", "IDXX", "ISRG", "KDP", "KMB",
                    "LIN", "LRCX", "MAR", "MCK", "MET", "MNST", "MRK", "MSI", "NKE", "NSC", "OKE", "OXY", "PCAR", "PG",
                    "PLD", "PSX", "REGN", "RTX", "SHW", "SO", "SRE", "SYY", "TEL", "TJX", "TRV", "UBER", "URI", "VLO",
                    "WDAY", "WM"],
        "reference": ["SPY"],
        "variants": {
            "orb_retest_b2": {"name": "ORB, limit entry at the range high (unseen names and years)",
                              "fixed": {"entry": "retest", "limit_bars": 6}},
            "orb_quality_b2": {"name": "ORB, volume 1.5x and SPY agreeing (unseen names and years)",
                               "fixed": {"entry": "market", "rvol_min": 1.5, "spy_agree": True}},
            "orb_quality_retest_b2": {"name": "ORB, volume 1.5x, SPY agreeing, limit entry (unseen names and years)",
                                      "fixed": {"entry": "retest", "limit_bars": 6, "rvol_min": 1.5, "spy_agree": True}},
        },
        "grid_targets": [2.0, None],
    },
}


def spec_hash(batch: int) -> str:
    spec = {"batch": batch, "spec": BATCHES[batch], "search_from": SEARCH_FROM, "holdout_from": HOLDOUT_FROM,
            "holdout_bars": HOLDOUT_BARS}
    return hashlib.sha256(json.dumps(spec, sort_keys=True, default=str).encode()).hexdigest()[:16]


def registered(batch: int, doc: Path | None = None) -> str | None:
    """The fingerprint written in docs/29 for this batch, or None."""
    doc = doc or DOC
    if not doc.exists():
        return None
    m = re.search(rf"Batch {batch} fingerprint: `([0-9a-f]{{16}})`", doc.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def families(batch: int) -> dict:
    from .families.orb_plus import variant
    b = BATCHES[batch]
    return {vid: variant(vid, v["name"], v["fixed"], tuple(b["grid_targets"])) for vid, v in b["variants"].items()}


def window_for(batch: int, sym: str, holdout: bool = False) -> tuple | None:
    """(first day, the day it stops before) that a batch may read of one name, or None if the name is not in it.
    In the search, a name an earlier batch saw is cut at the day that batch began. A batch that lists no names takes
    whatever names it is given."""
    b = BATCHES[batch]
    seen, names, ref = b.get("seen") or {}, b.get("symbols"), b.get("reference") or []
    if names is not None and sym not in names and sym not in ref and sym not in (seen.get("symbols") or []):
        return None
    if holdout:
        return (HOLDOUT_FROM, None)
    lo = b.get("search_from", SEARCH_FROM)
    if sym in (seen.get("symbols") or []) and sym not in ref:
        return (lo, seen["before"])
    return (lo, HOLDOUT_FROM)


def windows(batch: int, holdout: bool = False) -> dict:
    """{symbol: window} for every name the batch reads, for loading."""
    from .intraday import LIQUID
    b = BATCHES[batch]
    names = list(b.get("symbols") or LIQUID) + list((b.get("seen") or {}).get("symbols") or []) + list(b.get("reference") or [])
    return {x: window_for(batch, x, holdout) for x in dict.fromkeys(names)}


def _cut(batch: int, bars: dict, holdout: bool = False) -> tuple[dict, dict]:
    """(the bars this batch may trade, the reference bars its filters may read), each cut to its window."""
    ref_names = set(BATCHES[batch].get("reference") or [])
    out, ref = {}, {}
    for sym, b in bars.items():
        w = window_for(batch, sym, holdout)
        if w is None or b is None:
            continue
        m = b.index >= pd.Timestamp(w[0])
        if w[1]:
            m &= b.index < pd.Timestamp(w[1])
        (ref if sym in ref_names else out)[sym] = b if m.all() else b[m]      # no copy when nothing is cut
    return out, ref


def _folder(data_dir: Path) -> Path:
    p = Path(data_dir) / "research_bot" / "search"
    p.mkdir(parents=True, exist_ok=True)
    return p


def ledger(data_dir: Path) -> dict:
    f = _folder(data_dir) / "ledger.json"
    return json.loads(f.read_text()) if f.exists() else {"trials": [], "batches": {}, "holdout_used": {}}


def _save_ledger(data_dir: Path, led: dict) -> None:
    (_folder(data_dir) / "ledger.json").write_text(json.dumps(led, indent=1, default=str))


def summary_row(vid: str, res: dict) -> dict:
    st, idl = res["realistic"], res["ideal"]
    f = res["funnel"]
    return {"variant": vid, "passed": res["passed"], "of": res["of"], "trades": st["n"], "mean_r": st["mean_r"],
            "t": st["t"], "win_rate": st["win_rate"], "ideal_mean_r": idl["mean_r"], "signals": f["signals"],
            "filled": f["filled"], "fill_rate": round(f["filled"] / f["signals"], 3) if f["signals"] else None,
            "trials_counted": res["trials"], "params_last": (res["walk_forward"] or [{}])[-1].get("params"),
            "fails": [g["bar"] for g in res["gate_rail"] if not g["pass"]]}


def run_batch(batch: int, bars: dict, data_dir: Path, draws: int = 40, shuffles: int = 10, regime=None,
              check_registration: bool = True) -> dict:
    from . import report as RP
    from . import tester as T
    from .costs import CostModel
    if batch not in BATCHES:
        raise ValueError(f"no batch {batch}")
    if len(BATCHES) > MAX_BATCHES:
        raise ValueError(f"more than {MAX_BATCHES} batches: the search is over")
    h = spec_hash(batch)
    if check_registration and registered(batch) != h:
        raise ValueError(f"batch {batch} is not registered: write 'Batch {batch} fingerprint: `{h}`' in docs/29 and "
                         "commit it before running")
    led = ledger(data_dir)
    if str(batch) in led["batches"]:
        raise ValueError(f"batch {batch} already ran; a rerun would double-count its trials")
    from .families import orb_plus as OP
    sbars, ref = _cut(batch, bars)
    sbars = {s: b for s, b in sbars.items() if len(b) > 1000}
    cost = CostModel()
    rows, t0 = [], time.time()
    out_dir = _folder(data_dir)
    OP.REF.clear()
    OP.REF.update(ref)
    try:
        for vid, fam in families(batch).items():
            prior = [x["sharpe"] for x in led["trials"]]
            res = T.test(fam, sbars, cost, draws=draws, shuffles=shuffles, regime=regime, prior_trials=prior)
            led["trials"] += [{"batch": batch, "variant": vid, "sharpe": s} for s in res["trial_sharpes"]]
            row = summary_row(vid, res)
            rows.append(row)
            card = RP.card(fam, res, sample=None)
            (out_dir / f"{vid}.json").write_text(json.dumps({**card, "variant": vid, "batch": batch}, default=str))
            _save_ledger(data_dir, led)                   # after each variant, so a crash never loses a counted trial
            print(json.dumps({k: row[k] for k in ("variant", "passed", "trades", "mean_r", "t", "ideal_mean_r", "fill_rate")},
                             default=str), flush=True)
    finally:
        OP.REF.clear()
    lo = BATCHES[batch].get("search_from", SEARCH_FROM)
    led["batches"][str(batch)] = {"fingerprint": h, "rows": rows, "seconds": round(time.time() - t0, 1),
                                  "names": len(sbars), "bars": int(sum(len(b) for b in sbars.values())),
                                  "window": f"{lo} to {HOLDOUT_FROM} (holdout untouched)"}
    _save_ledger(data_dir, led)
    passing = [r["variant"] for r in rows if r["passed"] == r["of"]]
    return {"batch": batch, "fingerprint": h, "rows": rows, "passing": passing, "trials_total": len(led["trials"]),
            "next": ("holdout run for " + ", ".join(passing)) if passing else
                    (f"nothing passed; batch {batch + 1} may be registered" if batch < MAX_BATCHES else
                     "nothing passed in any batch: no edge found in this search")}


def holdout(vid: str, bars: dict, data_dir: Path, draws: int = 200) -> dict:
    """One run on the untouched window, at the variant's last chosen parameters. Allowed once, and only for a variant
    that passed every bar in the search."""
    from . import tester as T
    from .costs import CostModel
    from .paper import fill_all, trades_frame
    led = ledger(data_dir)
    row = next((r for b in led["batches"].values() for r in b["rows"] if r["variant"] == vid), None)
    if row is None:
        raise ValueError(f"{vid} has not run in the search")
    if row["passed"] != row["of"]:
        raise ValueError(f"{vid} passed {row['passed']} of {row['of']} bars in the search: no holdout run")
    if vid in led["holdout_used"]:
        raise ValueError(f"{vid} already used its one holdout run")
    batch = next(int(k) for k, b in led["batches"].items() if any(r["variant"] == vid for r in b["rows"]))
    from .families import orb_plus as OP
    fam = families(batch)[vid]
    hb, ref = _cut(batch, bars, holdout=True)
    cost = CostModel()
    OP.REF.clear()
    OP.REF.update(ref)
    try:
        sigs = fam.run(hb, row["params_last"])
    finally:
        OP.REF.clear()
    fills = fill_all(sigs, hb, cost)
    real, ideal = trades_frame(fills, "realistic"), trades_frame(fills, "ideal")
    st, si = T.basic(real["r"]), T.basic(ideal["r"])
    rand = [float(trades_frame(fill_all(b, hb, cost))["r"].mean() or 0) for b in T.random_entries(sigs, hb, draws, 11)]
    beat = float(np.mean([st["mean_r"] > x for x in rand])) if st["mean_r"] is not None and rand else None
    checks = {"min_trades": st["n"] >= HOLDOUT_BARS["min_trades"], "t_stat": (st["t"] or 0) >= HOLDOUT_BARS["t_stat"],
              "keeps_edge": bool(st["mean_r"] and si["mean_r"] and si["mean_r"] > 0
                                 and st["mean_r"] >= HOLDOUT_BARS["keeps_edge"] * si["mean_r"]),
              "beats_random": (beat or 0) >= HOLDOUT_BARS["beats_random"]}
    out = {"variant": vid, "params": row["params_last"], "window": f"{HOLDOUT_FROM} on", "realistic": st, "ideal": si,
           "beats_random": beat, "checks": checks, "found": all(checks.values())}
    led["holdout_used"][vid] = out
    _save_ledger(data_dir, led)
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "holdout", "status"):
        sys.exit("usage: python -m abg.research_bot.search fingerprint N | run N | holdout <variant> | status")
    if argv[0] == "fingerprint":
        n = int(argv[1])
        print(json.dumps({"batch": n, "fingerprint": spec_hash(n), "registered": registered(n)}))
        return
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if argv[0] == "status":
        led = ledger(data)
        print(json.dumps({"trials": len(led["trials"]), "batches": {k: v["rows"] for k, v in led["batches"].items()},
                          "holdout_used": led["holdout_used"]}, default=str, indent=1))
        return
    from .intraday import MinuteStore
    from .run import spy_regime
    from abg.stocks.store import BarStore
    if argv[0] == "run":
        batch, hold = int(argv[1]), False
    else:                                                 # the holdout reads only its own window, for the variant's batch
        led = ledger(data)
        batch = next((int(k) for k, b in led["batches"].items() if any(r["variant"] == argv[1] for r in b["rows"])), None)
        if batch is None:
            sys.exit(f"{argv[1]} has not run in the search")
        hold = True
    ms = MinuteStore.for_data_dir(data)
    try:                                                  # each name is read only inside the window the batch may see
        bars = {x: ms.frame(x, start=lo, end=hi) for x, (lo, hi) in windows(batch, hold).items()}
    finally:
        ms.close()
    if argv[0] == "run":
        short = sorted(x for x, b in bars.items() if len(b) <= 1000)
        if short:
            print(json.dumps({"no_bars_or_too_few": short}), flush=True)
        res = run_batch(batch, bars, data, regime=spy_regime(BarStore.from_settings(s)))
    else:
        res = holdout(argv[1], bars, data)
    print(json.dumps(res, default=str))


if __name__ == "__main__":
    main()
