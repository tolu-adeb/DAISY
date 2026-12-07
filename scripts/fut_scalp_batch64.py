"""Batch 64 (docs/29, "Batch 64: third round of NQ scalps, closing flow and opening range"), server runner, protocol v3.3.
Registered first. Asset futures, holding style scalp (trades last 5 minutes or less).

Rounds 1 and 2 (batches 52, 60) found no NQ scalp that clears the protocol's 2-point round trip; the only edges before
costs were time-of-day pushes (opening minute, 15:00 minute). This round tests two more fixed clock moments with a
known reason for order flow, each with targets of roughly 15 to 60 points. Engine, data, windows, fills, costs (1 point
a side, stress 2x/3x), scalp extras (300 trades, beat 95% of 200 random-entry runs) and the sealed exam from 2026-04-01
are batch 52's, unchanged (imported from scripts/fut_scalp_batch52.py). No rule change.

Two counted trials ("w" = seconds since the window opened):
  scalp_moc_flow       Afternoon window. 15:50 is when the exchanges publish closing-auction imbalances. r = close at
                       15:50:09 / close at 15:49:50 - 1. If |r| >= 0.04%: follow it. Stop 0.08%, target 0.16%, hold
                       limit 240 s. One trade a day.
  scalp_or15_break     Morning window. Range = high and low of 09:30:00-09:44:59. From 09:45:00, the first second that
                       closes one tick or more beyond the range: follow it. Stop at the range's midpoint, clipped to
                       0.08%-0.20% of price; target 2x the stop distance; hold limit 300 s. One trade a day. (Not the
                       closed ORB book: that held to the close on 5-minute bars; this is a 5-minute scalp.)
Random runs for scalp_or15_break use a fixed 0.12% stop and 0.24% target; seed 64.

  cd ~/abg-next && .venv/bin/python scripts/fut_scalp_batch64.py fetch | fingerprint | run
  python scripts/fut_scalp_batch64.py selftest           # synthetic seconds, no data, no ledger
Writes research/books/batch64.json ("asset": "futures") and batch64_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fut_search_batch48 as F  # noqa: E402  (daily series, statistics: unchanged)
import fut_scalp_batch52 as S  # noqa: E402  (1-second engine and fill rules: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch64", "protocol": "v3.3", "asset": "futures", "hold_style": "scalp", "market": "NQ",
    "engine": "scripts/fut_scalp_batch52.py (fills, windows, sample, costs unchanged)",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "score_from": "2020-01-06",
    "min_sessions": 1500, "last_day_at_least": "2026-03-25",
    "books": {
        "scalp_moc_flow": {"windows": ["pm"], "ref_w": 2990, "at_w": 3010, "min_move": 0.0004, "stop": 0.0008, "target": 0.0016,
                           "hold_s": 240, "max_trades": 1, "cooldown_s": 0},
        "scalp_or15_break": {"windows": ["am"], "from_w": 900, "stop_min": 0.0008, "stop_max": 0.0020, "target_r": 2.0,
                             "hold_s": 300, "max_trades": 1, "cooldown_s": 0, "random_stop": 0.0012},
    },
    "cost_pts_side": 1.0, "multiplier_usd": 20.0,
    "scalp_extra": {"min_trades": 300, "random_runs": 200, "seed": 64, "beat_share": 0.95},
    "min_days": 200, "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 363, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = S.TICK


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 64 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def root_1s() -> Path:
    return S.root_1s()


# ---------------------------------------------------------------- signals (engine: batch 64)

def sig_drive(a: dict, p: dict) -> list[tuple]:
    """Move from the open of second ref_w (or the close of ref_w when ref_w > 0) to the close of second at_w - 1."""
    i = p["at_w"] - 1
    base = a["o"][0] if p["ref_w"] == 0 else a["c"][p["ref_w"]]
    r = a["c"][i] / base - 1
    return [(i, 1 if r > 0 else -1, None, None)] if abs(r) >= p["min_move"] else []


def sig_or15_break(a: dict, p: dict) -> list[tuple]:
    c, n, F0 = a["c"], a["n"], p["from_w"]
    hi, lo = float(a["h"][:F0].max()), float(a["l"][:F0].min())
    mid = (hi + lo) / 2
    up, dn = c >= hi + TICK, c <= lo - TICK
    up[:F0] = dn[:F0] = False
    hits = np.flatnonzero(up | dn)
    if not len(hits) or hits[0] + 1 >= n:
        return []
    i = int(hits[0])
    side = 1 if up[i] else -1
    e = float(a["o"][i + 1])
    dist = min(max(abs(e - mid), p["stop_min"] * e), p["stop_max"] * e)
    return [(i, side, float(e - side * dist), float(e + side * p["target_r"] * dist))]


SIGNALS = {"scalp_moc_flow": sig_drive, "scalp_or15_break": sig_or15_break}


def run_book(wins: dict, name: str) -> list[dict]:
    p = SPEC["books"][name]
    out = []
    for (day, tag), a in wins.items():
        if tag not in p["windows"]:
            continue
        for t in S.run_candidates(a, SIGNALS[name](a, p), p):
            out.append({**t, "day": day, "window": tag, "book": name})
    return out


def random_book(wins: dict, name: str, counts: dict, rng) -> list[dict]:
    """Same windows and entry counts, random second and side, the book's own stop/target/hold."""
    p = dict(SPEC["books"][name])
    if "random_stop" in p:
        p["stop"], p["target"] = p["random_stop"], p["random_stop"] * p["target_r"]
    lo = p.get("from_w", p.get("at_w", 60))
    out = []
    for key, k in counts.items():
        a = wins[key]
        pick = np.sort(rng.integers(lo, a["n"] - S.SPEC["no_entry_last_s"], size=k))
        cand = [(int(i), int(rng.choice([-1, 1])), None, None) for i in pick]
        for t in S.run_candidates(a, cand, {**p, "cooldown_s": 0}):
            out.append({**t, "day": key[0], "window": key[1], "book": name})
    return out


# ---------------------------------------------------------------- fetch / run

def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_scalp_batch64.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    root = root_1s()
    if argv[0] == "fetch":                                       # nothing is downloaded here: the files are bought by hand
        fs = sorted((root / "ohlcv-1s").glob("*/*.csv.gz"))
        log = (root / "fetch.log").read_text().strip().splitlines()[-1] if (root / "fetch.log").exists() else "no log"
        days = sorted({f.name[:8] for f in fs})
        print(json.dumps({"files": len(fs), "days": len(days), "first": days[0] if days else None, "last": days[-1] if days else None,
                          "trades_files": len(list((root / "trades").glob("*/*.csv.gz"))), "download_log_last_line": log[:120]}))
        if not log.startswith("DONE"):
            sys.exit("the 1-second download has not finished (log does not end in DONE): nothing run")
        if not days or days[-1] < SPEC["last_day_at_least"].replace("-", ""):
            sys.exit("the Jul 2025 to Mar 2026 files are not in the search folder yet: nothing run")
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    import cost_stress as CS
    import edge_stats as ES
    import laptop_batch19 as B19
    from abg.stocks.store import BarStore
    from laptop_regimes import regime_score
    from overlay_test import tbill
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 64 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch64", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch64.json"
    if res_file.exists():
        sys.exit("batch 64 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted((root / "ohlcv-1s").glob("*/*.csv.gz"))
    wins = S.load_windows(root)
    ndays = len({k[0] for k in wins})
    last = max(k[0] for k in wins) if wins else None
    if ndays < SPEC["min_sessions"] or last is None or last < pd.Timestamp(SPEC["last_day_at_least"]):
        sys.exit(f"only {ndays} days of 1-second windows (last {last}): the Jul 2025-Mar 2026 files must be moved in first; not run, nothing recorded")
    man = hashlib.sha256("\n".join(f"{f.name}:{f.stat().st_size}" for f in files).encode()).hexdigest()
    mf = folder / "batch64_input_manifest.txt"
    mf.write_text(f"{len(files)} files sha256(name:size list) {man}\n")
    prov = RG.provenance(Path(__file__), [mf, data / "research" / "dtb3.csv"], base=folder)
    cut, st, sf = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["score_from"])
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= st]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    X = SPEC["scalp_extra"]
    res = {"batch": SPEC["batch"], "asset": "futures", "desk": "futures", "hold_style": "scalp", "fingerprint": fingerprint(), "trials_after": n_tr,
           "ledger_t_bar": bar, "last_bar": str(idx[-1].date()), "days": ndays, "windows": len(wins), "results": {}, "trade_stats": {},
           "regimes": {}, "yearly": {}, "corr": {}, "control": {}, "spread_check": S.spread_check(root), "provenance": prov}
    others = {"spy": spy_ret[spy_ret.index >= sf]}
    nf = folder / "batch48_noise_ref.csv"
    if nf.exists():
        others["noise_ref"] = pd.read_csv(nf, index_col=0, parse_dates=True).iloc[:, 0]
    rng = np.random.default_rng(X["seed"])
    for name in NAMES:
        trades = run_book(wins, name)
        g, c = F.daily_series(trades, idx)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ts_ = S.scalp_stats(trades)
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe_before_costs": F._sharpe(g[g.index >= sf])})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(name, stt)
        cnt = pd.Series([(t["day"], t["window"]) for t in trades]).value_counts().to_dict() if trades else {}
        real = F._sharpe((g - c)[idx >= sf]) or 0.0
        sh = []
        for _ in range(X["random_runs"]):
            rg, rc = F.daily_series(random_book(wins, name, cnt, rng), idx)
            sh.append(F._sharpe((rg - rc)[idx >= sf]) or 0.0)
        beat = float(np.mean([real > x for x in sh])) if sh else 0.0
        res["control"][name] = {"runs": len(sh), "median_sharpe": float(np.median(sh)) if sh else None, "p95_sharpe": float(np.percentile(sh, 95)) if sh else None,
                                "book_sharpe_excess_of_rf": real, "beats_share": round(beat, 3)}
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        extra = ts_.get("trades", 0) >= X["min_trades"] and beat >= X["beat_share"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"], sc["scalp_extra_ok"] = sig, bool(extra)
        sc["tier_v33"] = ("passes" if base and sig and extra and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and extra and rs >= 1.0
                          else "close to goal" if base and rs >= 0.8 else "below")
        sc["stretch_2_0"], sc["near_stretch"] = rs >= 2.0, rs >= 1.8
        sc["min_events_ok"] = ts_.get("days_traded", 0) >= SPEC["min_days"]
        if not sc["min_events_ok"]:
            sc["tier_v33"] = "not in data"
        res["corr"][name] = {k: round(float(r.corr(v.reindex(r.index))), 3) for k, v in others.items()}
        pts, mult = ts_.get("nq_pts_per_contract_net"), SPEC["multiplier_usd"]
        sc["asset"] = "futures"
        sc["futures"] = {"instrument": "NQ (E-mini Nasdaq-100), front month", "contract_multiplier_usd": mult, "points_per_trade": pts,
                         "usd_per_contract_per_trade": None if pts is None else round(pts * mult, 2),
                         "cost_per_contract_usd": 2 * SPEC["cost_pts_side"] * mult, "trades": ts_.get("trades"), "sessions": ndays,
                         "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"), "hold_style": "scalp",
                         "avg_hold_min": ts_.get("avg_hold_min"), "benchmark": "NQ buy and hold", "benchmark_sharpe": None, "benchmark_cagr": None}
        res["results"][name], res["trade_stats"][name] = sc, ts_
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        book.dropna().rename("ret").to_csv(folder / f"batch64_{name}.csv", header=True)
        print(f"PROGRESS {NAMES.index(name) + 1}/{len(NAMES)}", flush=True)
    b50 = folder / "batch50.json"
    if b50.exists():
        bh = json.loads(b50.read_text())["results"].get("nq_buy_hold", {})
        for name in NAMES:
            res["results"][name]["futures"].update({"benchmark_sharpe": bh.get("sharpe"), "benchmark_cagr": bh.get("cagr")})
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch64", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 64: NQ scalps round 3, closing flow and opening range (asset futures, scalp)")
    print(json.dumps({k: res[k] for k in ("asset", "hold_style", "trials_after", "ledger_t_bar", "last_bar", "days", "windows")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "scalp_extra_ok", "tier_v33", "near_stretch", "min_events_ok", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
        print("CONTROL " + name + " " + json.dumps(res["control"][name]))
        print("CORR " + name + " " + json.dumps(res["corr"][name]))
    print("SPREAD " + json.dumps(res["spread_check"]))
    for name, y in res["yearly"].items():
        print("YEARLY " + name + " " + json.dumps(y))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake(seed: int, ndays: int, plant: str | None) -> dict:
    rng = np.random.default_rng(seed)
    out, px = {}, 20000.0
    for day in pd.bdate_range("2021-01-04", periods=ndays):
        for tag, n in (("am", 7200), ("pm", 3600)):
            r = rng.normal(0, 6e-5, n)
            j = rng.choice([-1, 1])
            if plant == "drive" and tag == "am":
                r[:60] += j * 4e-5
                r[60:360] += j * 1.2e-5
            if plant == "or" and tag == "am":
                r[:900] *= 0.4                                          # quiet opening range ...
                r[900:1300] += j * 1.5e-5                               # ... then a run out of it
            if plant == "moc" and tag == "pm":
                r[2991:3010] += j * 3e-5                                # 15:50 imbalance push ...
                r[3010:3250] += j * 1.2e-5                              # ... that carries on
            if plant == "squeeze":
                r[1200:1800] *= 0.3                                     # quiet ten minutes ...
                r[1800:2100] += j * 1.5e-5                              # ... then a run
            c = px * np.exp(np.cumsum(r))
            c = np.round(c / TICK) * TICK
            o = np.r_[px, c[:-1]]
            out[(day, tag)] = {"o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": rng.integers(1, 40, n).astype(float), "n": n}
            px = float(c[-1])
    return out


def selftest() -> None:
    out = {}
    for plant in (None, "drive", "squeeze"):
        wins = _fake(64, 120, plant)
        idx = pd.DatetimeIndex(sorted({k[0] for k in wins}))
        row = {}
        for name in NAMES:
            tr = run_book(wins, name)
            g, c = F.daily_series(tr, idx)
            row[name] = {"trades": len(tr), "gross_sharpe": F._sharpe(g), "avg_hold_min": S.scalp_stats(tr).get("avg_hold_min")}
            for t in tr:
                assert t["hold_s"] <= SPEC["books"][name]["hold_s"] + 1 and t["exit_kind"] in ("stop", "target", "time")
                assert t["window"] in SPEC["books"][name]["windows"]
            assert len({t["day"] for t in tr if t["window"] == SPEC["books"][name]["windows"][0]}) == len(tr), "one trade a day"
        out[str(plant)] = row
    print(json.dumps(out, indent=1))
    # opening-range: planted quiet first 15 minutes then a run -> breaks pay
    wins = _fake(64, 120, "or")
    idx = pd.DatetimeIndex(sorted({k[0] for k in wins}))
    g, _ = F.daily_series(run_book(wins, "scalp_or15_break"), idx)
    assert (F._sharpe(g) or 0) > (out["None"]["scalp_or15_break"]["gross_sharpe"] or 0) + 2.0, "planted range break not found"
    wins = _fake(64, 120, "moc")
    g, _ = F.daily_series(run_book(wins, "scalp_moc_flow"), idx)
    assert (F._sharpe(g) or 0) > (out["None"]["scalp_moc_flow"]["gross_sharpe"] or 0) + 2.0, "planted 15:50 push not found"
    rb = random_book(wins, "scalp_or15_break", {k: 1 for k in list(wins)[:40] if k[1] == "am"}, np.random.default_rng(1))
    assert 10 <= len(rb) <= 20
    print("selftest ok")


if __name__ == "__main__":
    main()
