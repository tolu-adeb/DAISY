"""Batch 31 (docs/29, "Batch 31: market mood engine"), server, protocol v3.3. Registered first.

Does the six-layer market mood score (scripts/market_mood.py; Toluwani's yes Dec 5 2026, 7:10 PM ET: "register the 3
tests") help any decision? Three arms, rules fixed before any return is read, all counted:
  mood_overlay      blend_v25a (batch 25's stored series, itself labelled hindsight) at half size while the mood score
                    is under 10 and below its value 5 sessions earlier; full size otherwise. The unused half earns T-bills.
  mood_contrarian   SPY for 20 sessions after the score closes at 5 or below (a new signal restarts the 20); T-bills otherwise.
  mood_split        SPY, except T-bills while credit <= -1 and breadth <= -1 and fear >= 0 (bonds and stocks fearful while
                    the VIX still looks calm: the "crowds disagree" case).
Timing: decided on the close of day t, traded on the close of t+1, so a decision first earns the return of t+2.
Costs: 0.75 bps a side on SPY switches and 12 bps per unit traded on the overlay (docs/29 overlay rule); T-bills from dtb3.
Mood score: <data>/research/mood/mood.csv as built by scripts/market_mood.py (its source hash is in the fingerprint, so an
engine change forces a new registration). Bars before 2025-07-01 (batch 22's holdout cut). Scored from 2006-01-01 for the
SPY arms and from the blend's own start (2016-07-01 on) for the overlay. Every-regime test on all three (report only).
Trials 3. Known limits: breadth leans to surviving names; CFTC release delays are not modelled.

  cd ~/abg-next && .venv/bin/python scripts/mood_batch31.py fingerprint | run   (or the batch runner)
Writes <data>/research/books/batch31.json and batch31_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from statistics import NormalDist

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import edge_stats as ES  # noqa: E402
import run_guard as RG  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
ENGINE = ROOT / "scripts" / "market_mood.py"
SPEC = {
    "batch": "batch31", "protocol": "v3.3", "holdout_from": "2025-07-01", "score_from": "2006-01-01", "lag_sessions": 2,
    "arms": {
        "mood_overlay": {"base": "batch25_blend_v25a.csv", "low": 10.0, "falling_vs": 5, "scale": 0.5, "bps_per_unit": 12.0},
        "mood_contrarian": {"max_score": 5.0, "hold": 20, "bps_side": 0.75},
        "mood_split": {"credit_max": -1.0, "breadth_max": -1.0, "fear_min": 0.0, "bps_side": 0.75},
    },
    "pf_rule": {"unit": "monthly", "min": 2.0, "beat_spy_pf": True, "beat_spy_return": True, "recent_max_dd_min": -0.20},
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 245, "this_batch": 3, "alpha": 0.05},
}


def engine_hash() -> str:
    return hashlib.sha256(ENGINE.read_bytes()).hexdigest()[:16]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps({**SPEC, "engine": engine_hash()}, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 31 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def positions(mood: pd.DataFrame) -> dict[str, pd.Series]:
    """Target weight decided at each close (before the trading lag)."""
    o, c, s = SPEC["arms"]["mood_overlay"], SPEC["arms"]["mood_contrarian"], SPEC["arms"]["mood_split"]
    sc = mood["score"]
    low = (sc < o["low"]) & (sc < sc.shift(o["falling_vs"]))
    w_over = pd.Series(1.0, index=mood.index).where(~low, o["scale"])
    trig = (sc <= c["max_score"]).astype(int)
    held = trig.rolling(c["hold"], min_periods=1).max().astype(float)          # any signal in the last 20 closes
    off = (mood["credit"] <= s["credit_max"]) & (mood["breadth"] <= s["breadth_max"]) & (mood["fear"] >= s["fear_min"])
    w_split = pd.Series(1.0, index=mood.index).where(~off, 0.0)
    return {"mood_overlay": w_over, "mood_contrarian": held, "mood_split": w_split}


def apply(w: pd.Series, r: pd.Series, rf: pd.Series, bps: float) -> tuple[pd.Series, pd.Series, dict]:
    """Return with weight w applied after the lag, rest in T-bills, cost on each change. Also the cost-free series."""
    idx = r.index
    pos = w.reindex(idx).ffill().shift(SPEC["lag_sessions"]).fillna(w.dropna().iloc[0] if w.notna().any() else 1.0)
    cash = rf.reindex(idx).fillna(0.0)
    gross = pos * r + (1 - pos) * cash
    turn = pos.diff().abs().fillna(0.0)
    net = gross - turn * bps / 1e4
    info = {"switches": int((turn > 0).sum()), "avg_weight": round(float(pos.mean()), 4),
            "share_reduced": round(float((pos < 1).mean()), 4)}
    return net, gross, info


def daily_overlay(data_dir: str | Path, end_date=None, refresh: bool = True) -> pd.DataFrame:
    """mood_overlay's frozen rule for forward paper tracking (Toluwani's Lab approval, Dec 7 2026). Run after the close,
    e.g. by the 22:40 ET cron from ~/abg-next. With ``refresh`` it first fetches the Cboe and CFTC files and rebuilds
    <data>/research/mood/mood.csv with scripts/market_mood.py (same engine the batch scored, checked by hash); if the
    fetch fails it rebuilds from the files already on disk and says so in ``.attrs["stale"]``.
    Returns one row per session up to ``end_date``: score, low (the half-size condition), decided (weight chosen at that
    close) and applied (weight in force for that session's return: decided two sessions earlier, as in the batch).
    The rest of the money sits in T-bills; switches cost 12 bps per unit traded. Untested until its first forward run."""
    import contextlib
    import io as _io
    import market_mood as MM
    data = Path(data_dir).expanduser().resolve()
    stale, warn = False, []
    if engine_hash() != "82197ae3f229f4d0":
        warn.append(f"engine changed since batch 31 ({engine_hash()}): the rule is not the one scored")
    if refresh:
        try:
            with contextlib.redirect_stdout(_io.StringIO()):
                MM.fetch(data / "research" / "mood" / "raw")
        except Exception as e:                                          # noqa: BLE001
            stale = True
            warn.append(f"fetch failed ({type(e).__name__}); rebuilt from files on disk")
        with contextlib.redirect_stdout(_io.StringIO()):
            MM.build(data)
    mood = pd.read_csv(data / "research" / "mood" / "mood.csv", index_col=0, parse_dates=True)
    if end_date is not None:
        mood = mood[mood.index <= pd.Timestamp(end_date)]
    o = SPEC["arms"]["mood_overlay"]
    w = positions(mood)["mood_overlay"]
    sc = mood["score"]
    out = pd.DataFrame({"score": sc, "low": (sc < o["low"]) & (sc < sc.shift(o["falling_vs"])), "decided": w,
                        "applied": w.shift(SPEC["lag_sessions"]).fillna(1.0)})
    out.attrs.update({"stale": stale, "warnings": warn, "last_mood_day": str(mood.index[-1].date()) if len(mood) else None,
                      "bps_per_unit": o["bps_per_unit"], "engine": engine_hash()})
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/mood_batch31.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    import cost_stress as CS
    import laptop_batch19 as B19
    from laptop_regimes import regime_score
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 31 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch31", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch31.json"
    if res_file.exists():
        sys.exit("batch 31 already ran; a rerun would be a new trial. Register a new batch instead")
    mood_f = data / "research" / "mood" / "mood.csv"
    base_f = folder / SPEC["arms"]["mood_overlay"]["base"]
    if not mood_f.exists() or not base_f.exists():
        sys.exit("needs research/mood/mood.csv (scripts/market_mood.py build) and batch 25's blend_v25a series")
    prov = RG.provenance(Path(__file__), [mood_f, base_f, data / "research" / "dtb3.csv", ENGINE], base=data)
    cut = pd.Timestamp(SPEC["holdout_from"])
    mood = pd.read_csv(mood_f, index_col=0, parse_dates=True)
    mood = mood[mood.index < cut]
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    spy_ret = spy.pct_change(fill_method=None).dropna()
    rf = tbill(data / "research" / "dtb3.csv").reindex(spy_ret.index).ffill().fillna(0.0) / 252
    v25a = pd.read_csv(base_f, index_col=0, parse_dates=True)["ret"]
    v25a = v25a[v25a.index < cut].dropna()
    W = positions(mood)
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    arms = SPEC["arms"]
    books, books0, info = {}, {}, {}
    books["mood_overlay"], books0["mood_overlay"], info["mood_overlay"] = apply(W["mood_overlay"], v25a, rf, arms["mood_overlay"]["bps_per_unit"])
    for k in ("mood_contrarian", "mood_split"):
        r = spy_ret[spy_ret.index >= mood.index[0]]
        books[k], books0[k], info[k] = apply(W[k], r, rf, arms[k]["bps_side"])
    ref = {"blend_v25a_as_is": v25a, "SPY": spy_ret}
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "engine": engine_hash(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(spy_ret.index[-1].date()), "mood_first": str(mood.index[0].date()), "info": info, "results": {}, "regimes": {},
           "reference": {}, "hindsight": {"mood_overlay": "built on blend_v25a, whose share-sale leg was chosen after batch 24"}}
    for k, r in books.items():
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr")})
        sc["cost_text"] = CS.as_text(k, CS.stress(r, CS.cost_from_rerun(r, books0[k].reindex(r.index)), rf, spy_ret))
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        res["results"][k] = sc
        res["regimes"][k] = regime_score(r, rf, spy_ret)
    for k, r in ref.items():                                           # the same scorer on what each arm changes, for comparison
        r = r[r.index >= pd.Timestamp(SPEC["score_from"])].dropna()
        sc = B19.score(r, rf, spy_ret, None, bar)
        res["reference"][k] = {x: sc.get(x) for x in ("recent_wf_sharpe", "recent_cagr", "pf_monthly_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd")}
    res["provenance"] = prov
    res_file.write_text(json.dumps(res, default=str, indent=1))
    for k, v in books.items():
        v.dropna().rename("ret").to_csv(folder / f"batch31_{k}.csv", header=True)
    row = RG.record(name="batch31", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 31: market mood engine (overlay, buy fear, crowds disagree)")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "last_bar", "mood_first", "engine")}))
    print("INFO " + json.dumps(info))
    print("REFERENCE " + json.dumps(res["reference"], default=str))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "checks", "v32_significant", "tier_v33", "cost_text")
    for k, v in res["results"].items():
        print(json.dumps({"name": k, **{x: v.get(x) for x in keys}}, default=str))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "down_beta", "worst_window", "worst_excess", "robust")}
                                   for k, v in res["regimes"].items()}, default=str))
    print(json.dumps({"ledger_row": row}))


if __name__ == "__main__":
    main()
