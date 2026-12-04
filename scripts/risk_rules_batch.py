"""Risk rules batch (docs/29, "Risk rules batch"): five stock-testable rules taken from study notes on one trader's
risk method (Toluwani, Dec 4 2026), each tested alone against the desk's rules as they stand on `next`.

Registered before any run. Nothing here changes a rule: a variant that passes goes to Toluwani with its
before-and-after and out-of-sample numbers for a yes or no. Every switch lives in abg/tradebook/stocks/books.py
(SwingBook.risk_overlays) and is off unless a variant sets it, so the configured books are unchanged.

Applied to both swing books (trend pullback and mean reversion); one fixed setting each, no grid:
  dead_time       time stop: close a position that has not gained 0.5 ATR after 10 sessions (trend pullback) or
                  is not above its entry after 3 sessions (mean reversion)        "a dead range means close"
  tranche_exit    sell half the first time the close reaches 1x the initial risk; the rest runs on the rules
                                                                                  "partial sales at set levels"
  scale_in        buy half the size; add the other half once, after 2 sessions, only if the close is above the
                  entry                                                           "a starter piece, add on confirmation"
  run_lock        after a run of 2x the initial risk, raise the stop to lock 1x  "re-hedge after a big run" (stock
                  stand-in: puts cannot be tested without options history)
  skip_earnings   no new entry when an earnings release (SEC 8-K item 2.02) falls inside the book's maximum hold
                                                                                  "avoid earnings inside the window"
                  Needs the 8-K backfill (scripts/news_archive.py backfill). Without it the variant reads "not in data",
                  is not run and is not counted. The release dates are actual dates, used as a stand-in for the
                  announced calendar (companies announce them weeks ahead).
Not testable here (no options history, docs/27 R7): buy options only when IV is low, check the spread, roll 30
days before expiry, roll at equal dollars, strangles, put hedges. They stay on the cards as an untested checklist.

Method: the S&P core panel, 2015-07-01 to 2025-06-30 (ten years; the bars before are warm-up); costs as configured.
The holdout (from 2025-07-01) is sealed: no run reads it. A full run split at 2021, and the anchored walk-forward
with the study's own grid, test years 2021 to 2024. Today's index members, so survivorship flatters every row alike.

Pass (all three, set before the run), each against the baseline measured in the same run:
  1. walk-forward out-of-sample Sharpe higher by 0.05 or more
  2. walk-forward worst drawdown no more than 2 points deeper
  3. full-run Sharpe higher in both halves (before 2021 and from 2021)
Reported for every row: the standard Sharpe table (this year, last year, 5 and 10 years; 2026 sealed, 2025 the open
half only) against the goal of a whole-terminal Sharpe of 1.2, net of costs.

  cd ~/abg-next && .venv/bin/python scripts/risk_rules_batch.py fingerprint
  cd ~/abg-next && nohup nice -n 15 .venv/bin/python scripts/risk_rules_batch.py run > ~/risk_rules.log 2>&1 &

Writes <data>/research/books/risk_rules_1.json. Refuses the live data directory and a rerun. Research, not advice.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import sqlite3
import sys
import time
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "29-edge-search.md"
TP, MR = "books.trend_pullback", "books.mean_reversion"
SPEC = {"batch": "risk_rules_1", "start": "2015-07-01", "end": "2025-06-30", "holdout_from": "2025-07-01",
        "split_year": 2021, "last_test_year": 2024,
        "variants": {"dead_time": {f"{TP}.dead_exit_days": 10, f"{TP}.dead_exit_atr": 0.5,
                                   f"{MR}.dead_exit_days": 3, f"{MR}.dead_exit_atr": 0.0},
                     "tranche_exit": {f"{b}.{k}": v for b in (TP, MR) for k, v in (("tranche_exit_r", 1.0), ("tranche_exit_frac", 0.5))},
                     "scale_in": {f"{b}.{k}": v for b in (TP, MR) for k, v in (("scale_in_first", 0.5), ("scale_in_after", 2))},
                     "run_lock": {f"{b}.{k}": v for b in (TP, MR) for k, v in (("run_lock_r", 2.0), ("run_lock_to_r", 1.0))},
                     "skip_earnings": {f"{TP}.avoid_earnings": True, f"{MR}.avoid_earnings": True}},
        "needs_calendar": ["skip_earnings"], "calendar_min_names": 200,
        "pass": {"wf_sharpe_gain": 0.05, "wf_dd_slack": 0.02}, "trials": 5, "trials_before": 79, "goal_sharpe": 1.2}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered(doc: Path | None = None) -> str | None:
    doc = doc or DOC
    if not doc.exists():
        return None
    m = re.search(r"Risk rules batch fingerprint: `([0-9a-f]{16})`", doc.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def earnings_calendar(db_path: Path) -> dict[str, list[str]]:
    """{ticker: [ISO days of 8-K item 2.02 releases]} from the news archive, or {} when it is not there."""
    if not db_path.exists():
        return {}
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT symbols, published FROM items WHERE source='edgar' "
                           "AND extra LIKE '%\"earnings\": true%'").fetchall()
    except sqlite3.Error:
        return {}
    finally:
        con.close()
    out: dict[str, set] = {}
    for syms, pub in rows:
        if not pub:
            continue
        try:
            names = json.loads(syms) if str(syms).startswith("[") else [syms]
        except ValueError:
            names = [syms]
        for s in names:
            out.setdefault(str(s).upper(), set()).add(str(pub)[:10])
    return {k: sorted(v) for k, v in out.items()}


def measure(lab, walk_forward, grid, cfg: dict, sp: dict, registry: str) -> dict:
    """Full run and walk-forward, both ending before the holdout."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from rules_batch import _blk
    res = lab.run(cfg, cfg["start"], sp["end"])
    eq = res["equity"]["equity"]
    eq = eq[eq.index < pd.Timestamp(sp["holdout_from"])]
    tr = res["trades"]
    split = sp["split_year"]
    wf = walk_forward(_relab(lab, cfg), grid, first_test_year=split,
                      last_test_year=sp["last_test_year"], registry=registry)
    oos = wf.get("oos") or {}
    n = lambda v, k: None if v is None or v != v else round(float(v), k)                             # noqa: E731
    return {"all": _blk(eq), "is": _blk(eq, None, f"{split - 1}-12-31"), "oos": _blk(eq, f"{split}-01-01"),
            "wf": {"cagr": n(oos.get("cagr"), 4), "sharpe": n(oos.get("sharpe"), 3), "max_dd": n(oos.get("max_drawdown"), 4),
                   "test_years": wf.get("test_years"), "positive_years": wf.get("positive_years"), "skipped": wf.get("skipped")},
            "trades": int(len(tr)), "exits_by_reason": tr["reason"].value_counts().to_dict() if len(tr) and "reason" in tr else {},
            "_ret": eq.pct_change().dropna()}


def _relab(lab, cfg):
    """The same panel and indicators under another config (walk_forward reads lab.cfg)."""
    other = copy.copy(lab)
    other.cfg = cfg
    return other


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/risk_rules_batch.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Risk rules batch fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "scripts"))
    from rules_batch import judge
    from sharpe_windows import as_text, window_table
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.config import build_config
    from abg.stocks.research import DEFAULT_GRID, Lab, walk_forward
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe
    from abg.tradebook.common.config import with_overrides
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    folder.mkdir(parents=True, exist_ok=True)
    out_file = folder / f"{SPEC['batch']}.json"
    if out_file.exists():
        sys.exit("this batch already ran; a rerun would be a new trial. Register a new batch instead")
    t0 = time.time()
    cal = earnings_calendar(data / "research" / "news" / "news.sqlite")
    cal_ok = sum(1 for v in cal.values() if len(v) >= 8) >= SPEC["calendar_min_names"]
    store = BarStore.from_settings(s)
    u = Universe.load(store)
    c = copy.deepcopy(build_config(s, u))
    c["non_stock_tickers"] = sorted(set(c.get("non_stock_tickers", [])) | set(u.non_stock()))
    c["start"] = SPEC["start"]
    rf = tbill(data / "research" / "dtb3.csv")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        panel = store.panel(u.core(), benchmark=c["benchmark"], start=c.get("panel_start"), min_bars=int(c.get("min_bars", 250)), warn=False)
        rf_daily = rf.reindex(panel.dates).ffill().fillna(0.0) / 252
        lab = Lab(c, panel)
        reg = str(folder / f"{SPEC['batch']}_wf_trials.csv")
        R = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "spec": SPEC, "window": [SPEC["start"], SPEC["end"]],
             "names": len(panel.tickers), "calendar_names": len(cal), "variants": {}, "not_run": {}}
        base = measure(lab, walk_forward, DEFAULT_GRID, c, SPEC, reg)
        spy = panel.close[c["benchmark"]].pct_change()
        spy = spy[(spy.index >= pd.Timestamp(SPEC["start"])) & (spy.index < pd.Timestamp(SPEC["holdout_from"]))]
        tables = {"SPY": window_table(spy, rf_daily, SPEC["holdout_from"]),
                  "baseline": window_table(base.pop("_ret"), rf_daily, SPEC["holdout_from"])}
        R["baseline"] = base
        print(json.dumps({"baseline": base["wf"], "seconds": round(time.time() - t0)}), flush=True)
        for key, ov in SPEC["variants"].items():
            if key in SPEC["needs_calendar"] and not cal_ok:
                R["not_run"][key] = (f"not in data: the 8-K earnings calendar covers {len(cal)} names "
                                     f"(needs {SPEC['calendar_min_names']}); run the news backfill first. Not counted.")
                continue
            cfg = with_overrides(c, ov)
            if key in SPEC["needs_calendar"]:
                cfg["earnings_calendar"] = cal
            m = measure(lab, walk_forward, DEFAULT_GRID, cfg, SPEC, reg)
            tables[key] = window_table(m.pop("_ret"), rf_daily, SPEC["holdout_from"])
            R["variants"][key] = {**m, "overrides": ov, **judge(R["baseline"], m, SPEC)}
            print(json.dumps({key: {k: R["variants"][key][k] for k in ("wf", "verdict", "checks")}, "seconds": round(time.time() - t0)}), flush=True)
            out_file.with_suffix(".partial.json").write_text(json.dumps({**R, "windows": tables}, default=str, indent=1))
    R["windows"] = tables
    R["found"] = [k for k, v in R["variants"].items() if v["verdict"] == "passes"]
    R["trials_counted"] = SPEC["trials_before"] + len(R["variants"])
    R["seconds"] = round(time.time() - t0)
    out_file.write_text(json.dumps(R, default=str, indent=1))
    out_file.with_suffix(".partial.json").unlink(missing_ok=True)
    slim = {k: {x: v.get(x) for x in ("all", "is", "oos", "wf", "verdict", "checks", "wf_sharpe_gain", "wf_dd_change", "trades")}
            for k, v in {"baseline": R["baseline"], **R["variants"]}.items()}
    print(json.dumps({"window": R["window"], "names": R["names"], "found": R["found"], "not_run": R["not_run"],
                      "trials_counted": R["trials_counted"], **slim, "seconds": R["seconds"]}, default=str))
    print(f"Goal: whole-terminal Sharpe {SPEC['goal_sharpe']} net of costs, out of sample.")
    print(as_text(tables))


if __name__ == "__main__":
    main()
