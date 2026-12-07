"""Batch 49 (docs/29, "Batch 49: NQ fade, once a day, wide stop, exit at VWAP"), server runner, protocol v3.3.
Registered first. One counted trial, the follow-up Toluwani approved (Dec 7) after batch 46.

Batch 46's base entry beat 98.5% of random entries but lost after costs: the breakeven stop scratched most trades and
~630 trades a year cost more than the gross edge. This keeps batch 46's entry exactly (scripts/fut_fade_batch46.py
signals(): 09:45-11:30 ET, 15-minute move of 0.10%+ against the trade, within 0.04% of the session extreme, on the
stretched side of session VWAP) and changes only trade count and exits:

  fade_ny_once   first signal of the day only; enter at the next minute's open; stop 0.12% from entry (30 NQ points
                 at 25,000), never moved; exit the whole position at session VWAP as it stood at the signal minute (a
                 limit, filled when price trades one tick through), else at 12:59's close. A minute touching the stop
                 and the target counts as the stop; the entry minute is checked for the stop only. 4x notional,
                 T-bills otherwise; cost 1 NQ point a side, stress 2x/3x. NQ 2020-01-02 to 2025-06-30.

Report only: random-entry control (same days, one entry at a random minute in the window, random side, same exits;
200 runs, seed 49); per-trade statistics; years; regimes.

  cd ~/abg-next && .venv/bin/python scripts/fut_fade_batch49.py fingerprint | run
  python scripts/fut_fade_batch49.py selftest
Writes research/books/batch49.json ("desk": "day", "asset": "futures") and batch49_fade_ny_once.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fut_fade_batch46 as B46  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch49", "protocol": "v3.3", "desk": "day", "asset": "futures", "market": "NQ",
    "entry": "fut_fade_batch46.signals with batch 46 base parameters", "entry_params": {k: B46.BASE[k] for k in ("m15_pct", "ext_pct")},
    "since": "2020-01-02", "holdout_from": "2025-07-01", "score_from": "2020-01-06",
    "entries_per_day": 1, "stop_pct": 0.0012, "move_stop": False, "target": "session VWAP at the signal minute",
    "notional": 4.0, "cost_pts_side": 1.0, "control": {"runs": 200, "seed": 49},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 316, "this_batch": 1, "alpha": 0.05},
}
NAME = "fade_ny_once"


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 49 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def trade_once(a: dict, i: int, side: int, day) -> dict | None:
    o, h, lo, c, mm = a["o"], a["h"], a["l"], a["c"], a["mm"]
    n, tick, flat = len(o), B46.SPEC["tick"], B46.MIN(B46.SPEC["flat_at"])
    j0 = i + 1
    if j0 >= n or mm[j0] > flat:
        return None
    e = float(o[j0])
    stop = e - side * SPEC["stop_pct"] * e
    tgt = float(a["vwap"][i])
    j, px, why = j0, None, None
    while j < n:
        if (lo[j] <= stop) if side > 0 else (h[j] >= stop):
            px = stop if j == j0 else (min(o[j], stop) if side > 0 else max(o[j], stop))
            why = "stop"
            break
        if j > j0 and side * (tgt - e) > 0 and ((h[j] >= tgt + tick) if side > 0 else (lo[j] <= tgt - tick)):
            px, why = tgt, "vwap"
            break
        if mm[j] >= flat:
            px, why = float(c[j]), "flat_1pm"
            break
        j += 1
    if px is None:
        j = n - 1
        px, why = float(c[j]), "flat_1pm"
    return {"day": day, "side": side, "entry": e, "gross": side * (px - e) / e, "cost": 2 * SPEC["cost_pts_side"] / e,
            "hold_min": int(mm[j] - mm[j0]) + 1, "exit": why}


def run_book(days: dict) -> list[dict]:
    p = {**B46.BASE}
    out = []
    for day, a in days.items():
        s = B46.signals(a, p)
        k = np.flatnonzero(s)
        if len(k):
            t = trade_once(a, int(k[0]), int(s[k[0]]), day)
            if t:
                out.append(t)
    return out


def random_book(days: dict, which: list, rng) -> list[dict]:
    out = []
    for day in which:
        a = days[day]
        win = np.flatnonzero((a["mm"] >= B46.MIN(B46.SPEC["window"][0])) & (a["mm"] <= B46.MIN(B46.SPEC["window"][1])))
        t = trade_once(a, int(rng.choice(win)), int(rng.choice([-1, 1])), day)
        if t:
            out.append(t)
    return out


def daily(trades, idx, mult=1.0):
    g, c = pd.Series(0.0, idx), pd.Series(0.0, idx)
    if trades:
        t = pd.DataFrame(trades)
        g = g.add((t.groupby("day")["gross"].sum() * SPEC["notional"]).reindex(idx).fillna(0.0), fill_value=0.0)
        c = c.add((t.groupby("day")["cost"].sum() * SPEC["notional"] * mult).reindex(idx).fillna(0.0), fill_value=0.0)
    return g, c


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_fade_batch49.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.config import Settings
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 49 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch49", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch49.json"
    if res_file.exists():
        sys.exit("batch 49 already ran; a rerun would be a new trial")
    root = B46.fut_root()
    files = sorted(root.glob("NQ_*.csv.gz"))
    if not files:
        sys.exit(f"no NQ files under {root} (nothing recorded)")
    prov = RG.provenance(Path(__file__), files + [Path(B46.__file__), data / "research" / "dtb3.csv"], base=root.parent)
    nq = B46.day_arrays(B46.load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"]), SPEC["since"])
    if len(nq) < 1200:
        sys.exit(f"only {len(nq)} NQ days: not run, nothing recorded")
    cut = pd.Timestamp(SPEC["holdout_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    trades = run_book(nq)
    g, c = daily(trades, idx)
    book = rf + g - c
    r = book[book.index >= pd.Timestamp(SPEC["score_from"])].dropna()
    sc = B19.score(r, rf, spy_ret, None, bar)
    a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
    sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
               "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe_before_costs": B46._sharpe(g[g.index >= pd.Timestamp(SPEC["score_from"])])})
    stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
    sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(NAME, stt)
    ch = sc["checks"]
    sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
    base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
    rs = sc["recent_wf_sharpe"] or -9
    sc["v32_significant"] = sig
    sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                      else "close to goal" if base and rs >= 0.8 else "below")
    sc["stretch_2_0"], sc["near_stretch"] = rs >= 2.0, rs >= 1.8
    days = sorted({t["day"] for t in trades})
    rng = np.random.default_rng(SPEC["control"]["seed"])
    real = B46._sharpe(g - c) or 0.0
    sh = []
    for _ in range(SPEC["control"]["runs"]):
        gg, cc = daily(random_book(nq, days, rng), idx)
        sh.append(B46._sharpe(gg - cc) or 0.0)
    res = {"batch": SPEC["batch"], "desk": "day", "asset": "futures", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "nq_days": len(nq), "results": {NAME: sc}, "trade_stats": {NAME: B46.trade_stats(trades)},
           "control_random_entries": {"runs": len(sh), "median_sharpe": float(np.median(sh)), "p95_sharpe": float(np.percentile(sh, 95)),
                                      "book_sharpe_excess_of_rf": real, "book_beats_share": round(float(np.mean([real > x for x in sh])), 3)},
           "regimes": {NAME: regime_score(r, rf, spy_ret)}, "provenance": prov}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    book.dropna().rename("ret").to_csv(folder / f"batch49_{NAME}.csv", header=True)
    row = RG.record(name="batch49", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 49: NQ fade once a day, wide stop, exit at VWAP")
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "near_stretch", "cost_text")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "nq_days")}))
    print(json.dumps({"name": NAME, **{x: sc.get(x) for x in keys}}, default=str))
    print("TRADES " + json.dumps(res["trade_stats"][NAME], default=str))
    print("CONTROL " + json.dumps(res["control_random_entries"]))
    print("REGIMES " + json.dumps({x: res["regimes"][NAME].get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")}))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    out = {}
    for rev in (False, True):
        days = B46.day_arrays(B46._fake(5, 200, rev), "2021-01-04")
        idx = pd.DatetimeIndex(sorted(days))
        tr = run_book(days)
        g, c = daily(tr, idx)
        out[f"revert_{rev}"] = {"gross_sharpe": B46._sharpe(g), "net_sharpe": B46._sharpe(g - c),
                                **{k: v for k, v in B46.trade_stats(tr).items() if k in ("trades", "win_rate", "pf_per_trade", "exits")}}
    print(json.dumps(out, indent=1))
    a, b = out["revert_False"], out["revert_True"]
    assert a["trades"] > 50 and b["trades"] > 50, "too few trades"
    assert all(v <= 1 for v in pd.Series([t["day"] for t in tr]).value_counts()), "more than one trade a day"
    assert (a["gross_sharpe"] or 0) < 1.0, "random walk shows an edge"
    assert (b["gross_sharpe"] or 0) > (a["gross_sharpe"] or 0) + 1.0, "planted reversion not found"
    print("selftest ok")


if __name__ == "__main__":
    main()
