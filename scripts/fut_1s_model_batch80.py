"""Batch 80 (docs/29, "Batch 80: a trained model on NQ 1-second data"), server runner, protocol v3.3.
Registered first. Asset futures, holding style intraday.

Toluwani (Dec 7 2026, after ten futures rounds with no pass): "also for futures train on seconds data". This batch trains
a model on the NQ 1-second windows (the files batch 52 reads: 09:30-11:30 and 15:00-16:00 New York, 2020-01-02 to
2026-03-31; the sealed exam folder is never read) and trades its calls, walk-forward: every model is fitted only on days
before the quarter it trades, so no trade is ever scored by a model that saw its day.

Model: logistic regression with an L2 penalty (numpy, Newton steps; no external library), eight features measured on
the first 30 minutes of a window, features standardised with the training rows' mean and spread. Label: the sign of the
return from the entry second's open to the window's last close. Refit at the start of each calendar quarter on every
earlier day (at least 250 training days, so trading starts in 2021; 2020 is training only and the book holds T-bills).

Features at the decision second (w = 1799, the 30th minute's last second):
  r_win     close / window open - 1                    r_5m      close / close 300 s earlier - 1
  rv        std of 1-second log returns so far         vol_late  volume of the last 300 s / volume so far
  vwap_gap  close / window VWAP so far - 1             range_pos (close - low) / (high - low) so far
  burst     net side of seconds with volume >= 8x the window's median second (sum of signs / count, 0 if none)
  effic     |close - open| / sum of |second-to-second change| (how straight the move was)
The afternoon model adds two: am_ret (the morning window's full return that day) and day_ret (15:00 open / 09:30 open - 1).

Trading (one decision a window, entry at the next second's open, batch 52's fill rules):
  p >= 0.55 long, p <= 0.45 short, else no trade. Stop as a fraction of entry (filled one tick worse; gap = that
  second's open); no target; time exit at the window's last close. 1x notional. Cost 1 NQ point a side (2x/3x stress).
Two counted trials:
  fut_1s_model_am   decision 10:00:00, exit by 11:29:59, stop 0.35%.
  fut_1s_model_pm   decision 15:30:00, exit by 15:59:59, stop 0.25%.
Control (report only; stricter reading): the same walk-forward fitted on shuffled labels, 200 runs (seed 80). A model
whose mean points a trade beat fewer than 95% of the shuffled runs has learned nothing the rules can use. Also
reported: out-of-sample hit rate, trades a year, points a trade (goal 30), average hold.

  cd ~/abg-next && .venv/bin/python scripts/fut_1s_model_batch80.py fetch | fingerprint | run
  python scripts/fut_1s_model_batch80.py selftest           # synthetic seconds, no data, no ledger
Writes research/books/batch80.json ("asset": "futures") and batch80_<name>.csv. Research, not advice.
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
import fut_search_batch48 as F  # noqa: E402  (daily series, statistics: unchanged)
import fut_scalp_batch52 as S  # noqa: E402  (1-second loader and fill simulator: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "batch": "batch80", "protocol": "v3.3", "asset": "futures", "hold_style": "intraday", "market": "NQ",
    "source": "Databento GLBX.MDP3 ohlcv-1s, NQ.v.0 continuous, per-day csv.gz under the 1-second futures root (batch 52's files)",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "score_from": "2020-01-06", "split": "futures re-split, his yes Dec 7 2026 (docs/29)",
    "min_sessions": 1500, "last_day_at_least": "2026-03-25",
    "model": {"kind": "logistic L2", "l2": 1.0, "newton_steps": 25, "refit": "calendar quarter", "min_train_days": 250,
              "features": ["r_win", "r_5m", "rv", "vol_late", "vwap_gap", "range_pos", "burst", "effic"],
              "pm_extra": ["am_ret", "day_ret"], "burst_mult": 8.0, "late_s": 300},
    "books": {
        "fut_1s_model_am": {"window": "am", "decide_w": 1799, "long_p": 0.55, "short_p": 0.45, "stop": 0.0035, "hold_style": "intraday"},
        "fut_1s_model_pm": {"window": "pm", "decide_w": 1799, "long_p": 0.55, "short_p": 0.45, "stop": 0.0025, "hold_style": "intraday"},
    },
    "notional": 1.0, "cost_pts_side": 1.0, "multiplier_usd": 20.0, "pts_goal": 30.0,
    "control": {"runs": 200, "seed": 80, "beat_share": 0.95},
    "min_days": 200, "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 421, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = S.TICK


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 80 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- features and labels

def features(a: dict, i: int) -> list[float]:
    m = SPEC["model"]
    o, c, h, lo, v = a["o"][: i + 1], a["c"][: i + 1], a["h"][: i + 1], a["l"][: i + 1], a["v"][: i + 1]
    lr = np.diff(np.log(np.r_[o[0], c]))
    vs = v.sum()
    vwap = float((c * v).sum() / vs) if vs > 0 else float(c[-1])
    hi, lw = float(h.max()), float(lo.min())
    med = float(np.median(v[v > 0])) if (v > 0).any() else 0.0
    big = (v >= m["burst_mult"] * med) & (v > 0) if med > 0 else np.zeros(len(v), bool)
    path = float(np.abs(np.diff(np.r_[o[0], c])).sum())
    return [c[-1] / o[0] - 1,
            c[-1] / c[max(i - m["late_s"], 0)] - 1,
            float(lr.std()),
            float(v[-m["late_s"]:].sum() / vs) if vs > 0 else 0.0,
            c[-1] / vwap - 1,
            (c[-1] - lw) / (hi - lw) if hi > lw else 0.5,
            float(np.sign(lr[big]).sum() / big.sum()) if big.any() else 0.0,
            abs(c[-1] - o[0]) / path if path > 0 else 0.0]


def dataset(wins: dict, name: str) -> pd.DataFrame:
    """One row a day: features at the decision second, label = sign(last close / next second's open - 1)."""
    p = SPEC["books"][name]
    rows = []
    for (day, tag), a in sorted(wins.items(), key=lambda kv: kv[0][0]):
        if tag != p["window"]:
            continue
        i = p["decide_w"]
        if i + 2 >= a["n"]:
            continue
        x = features(a, i)
        if tag == "pm":
            am = wins.get((day, "am"))
            if am is None:
                continue
            x += [am["c"][-1] / am["o"][0] - 1, a["o"][0] / am["o"][0] - 1]
        e = float(a["o"][i + 1])
        rows.append({"day": day, "x": np.array(x, float), "y": 1.0 if a["c"][-1] > e else 0.0})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- model (numpy logistic regression, walk-forward)

def fit(X: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1.0
    Z = np.c_[np.ones(len(X)), (X - mu) / sd]
    w = np.zeros(Z.shape[1])
    lam = SPEC["model"]["l2"] * np.r_[0.0, np.ones(Z.shape[1] - 1)]
    for _ in range(SPEC["model"]["newton_steps"]):
        pr = 1 / (1 + np.exp(-np.clip(Z @ w, -30, 30)))
        g = Z.T @ (pr - y) + lam * w
        H = (Z * (pr * (1 - pr))[:, None]).T @ Z + np.diag(lam) + 1e-9 * np.eye(len(w))
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return w, mu, sd


def predict(model, X: np.ndarray) -> np.ndarray:
    w, mu, sd = model
    return 1 / (1 + np.exp(-np.clip(np.c_[np.ones(len(X)), (X - mu) / sd] @ w, -30, 30)))


def walk_forward(ds: pd.DataFrame, y: np.ndarray | None = None) -> np.ndarray:
    """Out-of-sample probability for every row (NaN while training data is short)."""
    X = np.vstack(ds["x"].values) if len(ds) else np.zeros((0, 1))
    y = ds["y"].values if y is None else y
    q = pd.PeriodIndex(pd.DatetimeIndex(ds["day"]), freq="Q")
    out = np.full(len(ds), np.nan)
    for per in q.unique():
        test = np.asarray(q == per)
        train = np.asarray(q < per)
        if train.sum() < SPEC["model"]["min_train_days"]:
            continue
        out[test] = predict(fit(X[train], y[train]), X[test])
    return out


def trades_from(wins: dict, ds: pd.DataFrame, prob: np.ndarray, name: str) -> list[dict]:
    p = SPEC["books"][name]
    N, cs = SPEC["notional"], SPEC["cost_pts_side"]
    out = []
    for (day, pr) in zip(ds["day"], prob):
        if np.isnan(pr) or p["short_p"] < pr < p["long_p"]:
            continue
        side = 1 if pr >= p["long_p"] else -1
        a = wins[(day, p["window"])]
        i = p["decide_w"]
        e = float(a["o"][i + 1])
        t = S.simulate(a, i, side, e * (1 - side * p["stop"]), e * (1 + side * 0.5), a["n"])
        if t is None:
            continue
        t.update({"gross": N * side * (t["exit"] - t["entry"]) / t["entry"], "cost": N * 2 * cs / t["entry"], "notional": N,
                  "day": day, "window": p["window"], "book": name, "prob": round(float(pr), 4)})
        out.append(t)
    return out


def run_book(wins: dict, name: str) -> tuple[list[dict], dict]:
    ds = dataset(wins, name)
    prob = walk_forward(ds)
    tr = trades_from(wins, ds, prob, name)
    ok = ~np.isnan(prob)
    called = ok & ((prob >= SPEC["books"][name]["long_p"]) | (prob <= SPEC["books"][name]["short_p"]))
    hit = float(((prob[called] >= 0.5) == (ds["y"].values[called] == 1)).mean()) if called.any() else None
    info = {"rows": int(len(ds)), "scored_rows": int(ok.sum()), "calls": int(called.sum()), "oos_hit_rate_on_calls": None if hit is None else round(hit, 3),
            "up_share_scored": round(float(ds["y"].values[ok].mean()), 3) if ok.any() else None,
            "oos_hit_rate_all": round(float(((prob[ok] >= 0.5) == (ds["y"].values[ok] == 1)).mean()), 3) if ok.any() else None}
    if len(ds):                                                       # report only: the last model's weights, in feature order
        X = np.vstack(ds["x"].values)
        w, _, _ = fit(X, ds["y"].values)
        names = SPEC["model"]["features"] + (SPEC["model"]["pm_extra"] if SPEC["books"][name]["window"] == "pm" else [])
        info["last_fit_weights"] = {k: round(float(v), 4) for k, v in zip(["const"] + names, w)}
    return tr, info, ds


def shuffled_control(wins: dict, ds: pd.DataFrame, name: str, real: list[dict], rng) -> dict:
    if not real:
        return {"runs": 0}
    rp, means = float(np.mean([t["pts"] for t in real])), []
    for _ in range(SPEC["control"]["runs"]):
        prob = walk_forward(ds, rng.permutation(ds["y"].values))
        tr = trades_from(wins, ds, prob, name)
        if tr:
            means.append(float(np.mean([t["pts"] for t in tr])))
    return {"runs": len(means), "model_pts_gross": round(rp, 2), "shuffled_median_pts": round(float(np.median(means)), 2) if means else None,
            "shuffled_p95_pts": round(float(np.percentile(means, 95)), 2) if means else None,
            "beats_share": round(float(np.mean([rp > x for x in means])), 3) if means else None}


def stats_plus(trades: list[dict]) -> dict:
    st = S.scalp_stats(trades)
    if trades:
        net = st.get("nq_pts_per_contract_net")
        st["goal_30pts"] = bool(net is not None and net >= SPEC["pts_goal"])
        st["nq_abs_pts_mean"] = round(float(pd.DataFrame(trades)["pts"].abs().mean()), 1)
    return st


# ---------------------------------------------------------------- fetch / run

def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_1s_model_batch80.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    root = S.root_1s()
    if argv[0] == "fetch":                                       # nothing is downloaded: batch 52's files
        fs = sorted((root / "ohlcv-1s").glob("*/*.csv.gz"))
        days = sorted({f.name[:8] for f in fs})
        print(json.dumps({"files": len(fs), "days": len(days), "first": days[0] if days else None, "last": days[-1] if days else None}))
        if not days or days[-1] < SPEC["last_day_at_least"].replace("-", ""):
            sys.exit("1-second files do not reach the sample end: nothing run")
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
        sys.exit(f"not registered: write 'Batch 80 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch80", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch80.json"
    if res_file.exists():
        sys.exit("batch 80 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted((root / "ohlcv-1s").glob("*/*.csv.gz"))
    wins = S.load_windows(root)
    ndays = len({k[0] for k in wins})
    last = max(k[0] for k in wins) if wins else None
    if ndays < SPEC["min_sessions"] or last is None or last < pd.Timestamp(SPEC["last_day_at_least"]):
        sys.exit(f"only {ndays} days of 1-second windows (last {last}): not run, nothing recorded")
    man = hashlib.sha256("\n".join(f"{f.name}:{f.stat().st_size}" for f in files).encode()).hexdigest()
    mf = folder / "batch80_input_manifest.txt"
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
    res = {"batch": SPEC["batch"], "asset": "futures", "desk": "futures", "hold_style": "intraday", "fingerprint": fingerprint(), "trials_after": n_tr,
           "ledger_t_bar": bar, "last_bar": str(idx[-1].date()), "days": ndays, "windows": len(wins), "results": {}, "trade_stats": {},
           "model": {}, "regimes": {}, "yearly": {}, "corr": {}, "control": {}, "provenance": prov}
    others = {"spy": spy_ret[spy_ret.index >= sf]}
    nf = folder / "batch48_noise_ref.csv"
    if nf.exists():
        others["noise_ref"] = pd.read_csv(nf, index_col=0, parse_dates=True).iloc[:, 0]
    rng = np.random.default_rng(SPEC["control"]["seed"])
    b50 = folder / "batch50.json"
    bh = json.loads(b50.read_text())["results"].get("nq_buy_hold", {}) if b50.exists() else {}
    for name in NAMES:
        trades, info, ds = run_book(wins, name)
        g, c = F.daily_series(trades, idx)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ts_ = stats_plus(trades)
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe_before_costs": F._sharpe(g[g.index >= sf])})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(name, stt)
        res["control"][name] = shuffled_control(wins, ds, name, trades, rng)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        sc["tier_v33"] = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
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
                         "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"), "hold_style": "intraday",
                         "avg_hold_min": ts_.get("avg_hold_min"), "pts_goal": SPEC["pts_goal"], "goal_30pts": ts_.get("goal_30pts"),
                         "points_per_trade_gross": ts_.get("nq_pts_per_contract_gross"),
                         "benchmark": "NQ buy and hold", "benchmark_sharpe": bh.get("sharpe"), "benchmark_cagr": bh.get("cagr")}
        res["results"][name], res["trade_stats"][name], res["model"][name] = sc, ts_, info
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        book.dropna().rename("ret").to_csv(folder / f"batch80_{name}.csv", header=True)
        print(f"PROGRESS {NAMES.index(name) + 1}/{len(NAMES)}", flush=True)
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch80", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 80: walk-forward logistic model on NQ 1-second windows (10:00 and 15:30 calls; asset futures, intraday)")
    print(json.dumps({k: res[k] for k in ("asset", "hold_style", "trials_after", "ledger_t_bar", "last_bar", "days", "windows")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "near_stretch", "min_events_ok", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
        print("MODEL " + name + " " + json.dumps(res["model"][name], default=str))
        print("CONTROL " + name + " " + json.dumps(res["control"][name]))
        print("CORR " + name + " " + json.dumps(res["corr"][name]))
    for name, y in res["yearly"].items():
        print("YEARLY " + name + " " + json.dumps(y))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake(seed: int, ndays: int, plant: bool) -> dict:
    """Random seconds; plant=True: a straight, volume-heavy first half hour carries on (the model should find it)."""
    rng = np.random.default_rng(seed)
    out, px = {}, 20000.0
    for day in pd.bdate_range("2020-01-02", periods=ndays):
        for tag, n in (("am", 7200), ("pm", 3600)):
            r = rng.normal(0, 5e-5, n)
            drift = rng.normal(0, 4e-6)
            r[:1800] += drift
            if plant:
                r[1800:] += 1.2 * drift
            c = np.round(px * np.exp(np.cumsum(r)) / TICK) * TICK
            o = np.r_[px, c[:-1]]
            out[(day, tag)] = {"o": o, "h": np.maximum(o, c), "l": np.minimum(o, c), "c": c, "v": rng.integers(1, 40, n).astype(float), "n": n}
            px = float(c[-1])
    return out


def selftest() -> None:
    # features never read past the decision second
    w = _fake(1, 3, False)
    a = w[min(w)]
    b = {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in a.items()}
    b["c"][1800:] *= 1.5
    b["h"][1800:] *= 1.5
    b["v"][1800:] *= 100
    assert np.allclose(features(a, 1799), features(b, 1799))
    # logistic fit recovers a planted sign
    rng = np.random.default_rng(2)
    X = rng.normal(size=(2000, 3))
    y = (X[:, 0] + 0.3 * rng.normal(size=2000) > 0).astype(float)
    wts, _, _ = fit(X, y)
    assert wts[1] > 1 and abs(wts[2]) < 0.5
    # walk-forward never scores a quarter with its own rows: changing a quarter's labels leaves its own predictions alone
    wins = _fake(3, 700, True)
    ds = dataset(wins, "fut_1s_model_am")
    p1 = walk_forward(ds)
    y2 = ds["y"].values.copy()
    qs = pd.PeriodIndex(pd.DatetimeIndex(ds["day"]), freq="Q")
    last_q = qs.max()
    y2[np.asarray(qs == last_q)] = 1 - y2[np.asarray(qs == last_q)]
    p2 = walk_forward(ds, y2)
    assert np.allclose(p1[np.asarray(qs == last_q)], p2[np.asarray(qs == last_q)], equal_nan=True)
    res = {}
    for plant in (False, True):
        wins = _fake(4, 700, plant)
        idx = pd.DatetimeIndex(sorted({k[0] for k in wins}))
        row = {}
        for name in NAMES:
            tr, info, ds = run_book(wins, name)
            g, c = F.daily_series(tr, idx)
            want = sum(2 * SPEC["cost_pts_side"] / t["entry"] for t in tr)
            assert not tr or abs(c.sum() - want) / want < 1e-9
            assert all(t["day"] >= ds["day"].iloc[0] + pd.Timedelta(days=330) for t in tr)       # 250 training days first
            row[name] = {"trades": len(tr), "gross_sharpe": F._sharpe(g), "hit": info["oos_hit_rate_on_calls"]}
        tr, _, ds = run_book(wins, "fut_1s_model_am")
        runs = SPEC["control"]["runs"]
        SPEC["control"]["runs"] = 30
        try:
            row["control_am"] = shuffled_control(wins, ds, "fut_1s_model_am", tr, np.random.default_rng(5))
        finally:
            SPEC["control"]["runs"] = runs
        res[f"plant_{plant}"] = row
    print(json.dumps(res, indent=1, default=str))
    for n_ in NAMES:
        assert (res["plant_True"][n_]["gross_sharpe"] or 0) > (res["plant_False"][n_]["gross_sharpe"] or 0) + 0.8, f"{n_}: planted effect not found"
    assert res["plant_True"]["control_am"]["beats_share"] >= 0.95 and res["plant_False"]["control_am"]["beats_share"] < 0.95
    print("selftest ok")


if __name__ == "__main__":
    main()
