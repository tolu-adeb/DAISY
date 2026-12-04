"""Rules batch 1 (docs/29, "Rules batch"): four changes to the desk's own rules that the Dec 3 audit named as the
likely drags, each tested alone against the rules as they stand on `next` (F3 already applied).

Registered before any run. Nothing here changes a rule: a variant that passes goes to Toluwani with its
before-and-after for a yes or no.

  crisis_off            no crisis mode at all (stress.enabled false). Audit: full-period only, never walked forward (F4)
  crisis_short          crisis mode keeps its triggers but its minimum stay falls from 10 sessions to 3
  hold_through_regime   trend pullback and mean reversion no longer sell everything when the regime turns risk-off or
                        crisis; their own exits and stops still apply, and no new entries are made while it lasts
  weekly_momentum       the 12-1 momentum book rebalances on each week's last session, not only at month end
                        (same 1% minimum change, so most weeks trade little)
Not in this batch: entries on live prices. Daily bars cannot test them (stops already fill inside the day in the
engine), so they stay untested until the Signals live look has collected enough days.

Method, the same as the F3 test in docs/25: the S&P core panel, the last 10 years plus a year of warm-up, costs as
configured; a full run split at 2021 (before = in sample, from 2021 = out of sample) and the anchored walk-forward
with the study's own grid, first test year 2021. Today's index members, so survivorship flatters every row alike.
There is no untouched holdout for the desk's rules: docs/25 and docs/26 already read this window.

Pass (all three, set before the run), each against the baseline measured in the same run:
  1. walk-forward out-of-sample Sharpe higher by 0.05 or more
  2. walk-forward worst drawdown no more than 2 points deeper
  3. full-run Sharpe higher in both halves (before 2021 and from 2021)
4 trials, all counted.

  cd ~/abg-next && .venv/bin/python scripts/rules_batch.py fingerprint
  cd ~/abg-next && nohup nice -n 15 .venv/bin/python scripts/rules_batch.py run > ~/rules_batch.log 2>&1 &

Writes <data>/research/books/rules_batch_1.json. Refuses the live data directory and a rerun. Research, not advice.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import sys
import time
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "29-edge-search.md"
SWING = ("trend_pullback", "mean_reversion")
SPEC = {"batch": "rules_batch_1", "split_year": 2021, "years": 10,
        "variants": {"crisis_off": {"stress.enabled": False},
                     "crisis_short": {"stress.min_days": 3},
                     "hold_through_regime": {f"books.{b}.exit_on_regime": False for b in SWING},
                     "weekly_momentum": {"books.xs_momentum.clock": "week"}},
        "pass": {"wf_sharpe_gain": 0.05, "wf_dd_slack": 0.02}, "trials": 4}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def LABEL() -> str:
    return f"Rules batch {SPEC['batch'].rsplit('_', 1)[-1]} fingerprint"


def registered(doc: Path | None = None) -> str | None:
    doc = doc or DOC
    if not doc.exists():
        return None
    m = re.search(LABEL() + r": `([0-9a-f]{16})`", doc.read_text(encoding="utf-8"))
    return m.group(1) if m else None


def judge(base: dict, var: dict, sp: dict | None = None) -> dict:
    """``base`` and ``var``: {"wf": {sharpe, max_dd}, "is": {sharpe}, "oos": {sharpe}}. A missing number fails."""
    p = (sp or SPEC)["pass"]

    def g(d, a, b):
        v = (d.get(a) or {}).get(b)
        return None if v is None or v != v else float(v)
    bw, vw, bd, vd = g(base, "wf", "sharpe"), g(var, "wf", "sharpe"), g(base, "wf", "max_dd"), g(var, "wf", "max_dd")
    halves = [(g(base, k, "sharpe"), g(var, k, "sharpe")) for k in ("is", "oos")]
    checks = {"wf_sharpe": None not in (bw, vw) and vw - bw >= p["wf_sharpe_gain"] - 1e-12,
              "wf_drawdown": None not in (bd, vd) and vd >= bd - p["wf_dd_slack"] - 1e-12,
              "both_halves": all(a is not None and b is not None and b > a for a, b in halves)}
    if "full_dd_slack" in p:                                   # later batches: the whole run's worst drop, crash years included
        ba, va = g(base, "all", "max_dd"), g(var, "all", "max_dd")
        checks["full_drawdown"] = None not in (ba, va) and va >= ba - p["full_dd_slack"] - 1e-12
    return {"wf_sharpe_gain": None if None in (bw, vw) else round(vw - bw, 3),
            "wf_dd_change": None if None in (bd, vd) else round(vd - bd, 4), "checks": checks,
            "passed": sum(checks.values()), "of": len(checks), "verdict": "passes" if all(checks.values()) else "fails"}


def _blk(eq: pd.Series, a=None, b=None) -> dict:
    from abg.tradebook.common.metrics import equity_stats
    e = eq[(eq.index >= pd.Timestamp(a)) if a else slice(None)]
    e = e[e.index <= pd.Timestamp(b)] if b else e
    s = equity_stats(e) if len(e) > 2 else {}
    r = lambda k, n: None if s.get(k) is None or s.get(k) != s.get(k) else round(float(s[k]), n)   # noqa: E731
    return {"cagr": r("cagr", 4), "sharpe": r("sharpe", 3), "max_dd": r("max_drawdown", 4)}


def measure(lab_cls, walk_forward, grid, cfg: dict, panel, split: int, registry: str, wf_first: int | None = -1) -> dict:
    lab = lab_cls(cfg, panel)
    res = lab.run()
    eq = res["equity"]["equity"]
    tr = res["trades"]
    wf = walk_forward(lab_cls(cfg, panel), grid, first_test_year=split if wf_first == -1 else wf_first, registry=registry)
    oos = wf.get("oos") or {}
    n = lambda v, k: None if v is None or v != v else round(float(v), k)                             # noqa: E731
    return {"all": _blk(eq), "is": _blk(eq, None, f"{split - 1}-12-31"), "oos": _blk(eq, f"{split}-01-01"),
            "wf": {"cagr": n(oos.get("cagr"), 4), "sharpe": n(oos.get("sharpe"), 3), "max_dd": n(oos.get("max_drawdown"), 4),
                   "test_years": wf.get("test_years"), "positive_years": wf.get("positive_years"), "skipped": wf.get("skipped")},
            "trades": int(len(tr)), "exits_by_reason": tr["reason"].value_counts().to_dict() if len(tr) and "reason" in tr else {}}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/rules_batch.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered()}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write '{LABEL()}: `{fingerprint()}`' in docs/29 and commit it first")
    sys.path.insert(0, str(ROOT))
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
    store = BarStore.from_settings(s)
    u = Universe.load(store)
    c = copy.deepcopy(build_config(s, u))
    c["non_stock_tickers"] = sorted(set(c.get("non_stock_tickers", [])) | set(u.non_stock()))
    if SPEC.get("panel_start"):                               # later batches may ask for a longer history than the desk's own
        c["panel_start"], c["start"] = SPEC["panel_start"], None
    wf_first = SPEC["wf_first_year"] if "wf_first_year" in SPEC else -1
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        panel = store.panel(u.core(), benchmark=c["benchmark"], start=c.get("panel_start"), min_bars=int(c.get("min_bars", 250)), warn=False)
        last = panel.dates[-1]
        c["start"] = str(max(last - pd.DateOffset(years=SPEC["years"]), pd.Timestamp(c.get("start") or panel.dates[0]),
                             panel.dates[0] + pd.DateOffset(years=1)).date())
        reg = str(folder / f"{SPEC['batch']}_wf_trials.csv")
        R = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "spec": SPEC, "window": [c["start"], str(last.date())],
             "names": len(panel.tickers), "vol_high_pct": (c.get("regime") or {}).get("vol_high_pct"), "variants": {}}
        R["baseline"] = measure(Lab, walk_forward, DEFAULT_GRID, c, panel, SPEC["split_year"], reg, wf_first)
        print(json.dumps({"baseline": R["baseline"]["wf"], "seconds": round(time.time() - t0)}), flush=True)
        for key, ov in SPEC["variants"].items():
            m = measure(Lab, walk_forward, DEFAULT_GRID, with_overrides(c, ov), panel, SPEC["split_year"], reg, wf_first)
            R["variants"][key] = {**m, "overrides": ov, **judge(R["baseline"], m, SPEC)}
            print(json.dumps({key: {k: R["variants"][key][k] for k in ("wf", "verdict", "checks")}, "seconds": round(time.time() - t0)}), flush=True)
            out_file.with_suffix(".partial.json").write_text(json.dumps(R, default=str, indent=1))
    R["found"] = [k for k, v in R["variants"].items() if v["verdict"] == "passes"]
    R["seconds"] = round(time.time() - t0)
    out_file.write_text(json.dumps(R, default=str, indent=1))
    out_file.with_suffix(".partial.json").unlink(missing_ok=True)
    slim = {k: {x: v.get(x) for x in ("all", "is", "oos", "wf", "verdict", "checks", "wf_sharpe_gain", "wf_dd_change", "trades")}
            for k, v in {"baseline": R["baseline"], **R["variants"]}.items()}
    print(json.dumps({"window": R["window"], "names": R["names"], "found": R["found"], **slim, "seconds": R["seconds"]}, default=str))


if __name__ == "__main__":
    main()
