"""The ML layer in shadow (docs/27 R3/R5). Research, not a signal: it never changes a pitch, a rule or a post.

    cd ~/abg-next && .venv/bin/python scripts/ml_shadow.py          # the test copy only, outside the live pass

What it does, with settings fixed before any shadow result (pre-registered, Dec 3 2026):
- Model: the plain gradient-boosted ranker from scripts/ml_study.py (same 15 price and volume inputs, same
  hyperparameters, yearly-style anchored training on every month end since 1995, no market-state inputs, no
  recency weights). It was the most consistent variant in the Dec 3 study: IC 0.022 (t 2.81) since 2000, top
  quintile alpha +5.5%/yr (t 2.99), just under the 3.04 bar, and weaker after 2021.
- Target: each name's rank of its next-month return (bought at the next close, held 21 sessions).
- Training rows: only months whose forward window has fully closed before the scoring day (purged).
- Output: every core name's score and rank on the latest close, the top quintile, and the three inputs that move
  each top name's score most (the score's change when that input is set to the middle rank).
- Log: one line per run in ``<data>/stocks/ml_shadow/log.jsonl`` with the model version, so the desk can score
  the forecasts later against what happened. The shadow metric (fixed now): the top quintile's equal-weight
  return over the next 21 sessions against SPY, and the rank correlation (IC), month by month.

Also written each run, so the desk can do more with the same frozen model (no setting above changes):
- ``model.joblib`` and ``xsec.json``: the fitted model and the scoring day's cross-section of raw inputs, so the
  desk can score any other name on demand against the same cross-section (abg/stocks/ml_shadow.score_live). Such a
  name is outside the names the model learned on, so its reading is flagged out of sample.
- ``history.json`` (refreshed when older than 25 days, or with --history): the same recipe replayed walk-forward,
  refit on the first session of each year on closed months only, one row per month end with the rank correlation,
  the top fifth's next-21-session return, SPY's, and the five score groups' returns. Before costs: the after-cost
  figures in docs/26 stay the headline. It is the same model as the study's, not a new trial.

Survivorship: the panel is today's S&P members, so the history flatters the model. Research, not advice.
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import time
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alpha_study import rebal_days  # noqa: E402
from ml_study import H, MIN_TRAIN_YEARS, PANEL_START, SEED, make_models, stock_features, xs_rank  # noqa: E402

from abg.stocks.ml_shadow import LABELS  # noqa: E402  (the read side shows the same names)

MODEL = "gbm_rank_v1"
TOP = 0.2
MIN_PRICE, MIN_ADV = 5.0, 20e6
REASONS = 3


def git_rev() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              cwd=Path(__file__).resolve().parent, timeout=10).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def build_all(panel, bench: str, non: set) -> dict:
    """Every month-end row with its ranks, target and forward return; the scoring day's cross-section, ranked and
    raw; and SPY's forward return on the same timing."""
    stocks = [t for t in panel.close.columns if t not in non]
    C = panel.close[stocks]
    adv = (C * panel.volume[stocks]).rolling(20, min_periods=15).mean()
    elig = panel.eligible.reindex(index=C.index, columns=stocks).fillna(False).astype(bool)
    univ = elig & (C >= MIN_PRICE) & (adv >= MIN_ADV) & (C.rolling(252, min_periods=252).count() >= 252)
    dates = C.index
    last = dates[-1]
    raw = stock_features(panel, stocks, bench)
    F, raw_last = {}, {}
    for k in list(raw):
        r = raw.pop(k).where(univ)
        raw_last[k] = r.loc[last]
        F[k] = xs_rank(r).astype("float32")
    fwd = C.shift(-(H + 1)) / C.shift(-1) - 1
    tgt = xs_rank(fwd.where(univ))
    S = panel.close[bench]
    spy_fwd = S.shift(-(H + 1)) / S.shift(-1) - 1
    pos = {d: i for i, d in enumerate(dates)}
    rows = []
    for d in rebal_days(dates[dates >= dates[0] + pd.Timedelta(days=380)], "M"):
        if pos[d] + H + 1 >= pos[last]:                 # the forward month has not closed yet: not a training row
            continue
        m = univ.loc[d]
        if m.sum() < 20:
            continue
        x = pd.DataFrame({k: v.loc[d][m] for k, v in F.items()})
        x["y"], x["date"], x["ticker"], x["fwd"] = tgt.loc[d][m], d, x.index, fwd.loc[d][m]
        x["end_i"] = pos[d] + H + 1
        rows.append(x)
    D = pd.concat(rows, ignore_index=True)
    fcols = list(F)
    D[fcols] = D[fcols].fillna(0.0)
    m = univ.loc[last]
    now = pd.DataFrame({k: v.loc[last][m] for k, v in F.items()}).fillna(0.0)
    raw_now = pd.DataFrame({k: v[m] for k, v in raw_last.items()})
    return {"D": D[D["y"].notna()], "fcols": fcols, "now": now, "dates": dates, "raw_now": raw_now, "spy_fwd": spy_fwd,
            "pos": pos}


def build(panel, bench: str, non: set) -> tuple[pd.DataFrame, list[str], pd.DataFrame, pd.DatetimeIndex]:
    """Month-end training rows (purged) and the latest day's cross-section."""
    b = build_all(panel, bench, non)
    return b["D"], b["fcols"], b["now"], b["dates"]


def history(b: dict, make) -> dict:
    """The frozen recipe replayed walk-forward: refit on the first session of each year, on months whose forward
    window had closed by then; each month end of that year is then scored and compared with what happened."""
    D, fcols, dates, pos, spy_fwd = b["D"], b["fcols"], b["dates"], b["pos"], b["spy_fwd"]
    years = sorted({d.year for d in D["date"]})
    first = years[0] + MIN_TRAIN_YEARS
    out = []
    for y in [v for v in years if v >= first]:
        f = dates[dates.year == y][0]
        tr = D[D["end_i"] < pos[f]]
        te = D[D["date"].dt.year == y]
        if len(tr) < 1000 or te.empty:
            continue
        mdl = make().fit(tr[fcols].to_numpy(), tr["y"].to_numpy())
        te = te.assign(p=mdl.predict(te[fcols].to_numpy()))
        for d, g in te.groupby("date"):
            g = g[g["fwd"].notna()]
            s = spy_fwd.get(d)
            if len(g) < 20 or s is None or s != s:
                continue
            ic = g["p"].rank().corr(g["fwd"].rank())
            q = pd.qcut(g["p"].rank(method="first"), 5, labels=False)
            qm = g["fwd"].groupby(q).mean()
            n_top = max(int(len(g) * TOP), 1)
            top = g.nlargest(n_top, "p")["fwd"].mean()
            out.append({"d": str(d.date()), "n": int(len(g)), "ic": round(float(ic), 4), "top": round(float(top), 5),
                        "univ": round(float(g["fwd"].mean()), 5), "spy": round(float(s), 5),
                        "q": [round(float(qm.get(i, float("nan"))), 5) for i in range(5)]})
    return {"made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "first_test_year": int(first),
            "horizon_sessions": H, "top_share": TOP, "months": out,
            "method": "walk-forward: refit on the first session of each year on closed months only; one row per month "
                      "end; returns from the next close over 21 sessions, equal weight, before costs",
            "caveat": "survivorship: today's S&P members only, which flatters the history; before costs"}


def importance(mdl, now: pd.DataFrame, fcols: list[str]) -> list[dict]:
    """How much each input moves the scores on the scoring day: the average absolute change in a name's score when
    that input is set to the middle rank."""
    base = mdl.predict(now[fcols].to_numpy())
    out = []
    for f in fcols:
        x = now[fcols].copy()
        x[f] = 0.0
        out.append({"input": f, "label": LABELS.get(f, f), "effect": round(float(np.abs(base - mdl.predict(x.to_numpy())).mean()), 5)})
    return sorted(out, key=lambda z: -z["effect"])


def xsec(raw_now: pd.DataFrame, score: pd.Series, fcols: list[str], last: str, version_id: str) -> dict:
    """The scoring day's cross-section, kept so another name can be ranked against it later."""
    return {"as_of": last, "version": version_id, "features": fcols, "names": int(len(score)),
            "raw": {f: sorted(float(v) for v in raw_now[f].dropna()) for f in fcols},
            "scores": sorted(float(v) for v in score), "symbols": sorted(score.index),
            "floor": {"min_price": MIN_PRICE, "min_adv": MIN_ADV, "min_sessions": 252}}


def reasons(mdl, row: pd.Series, fcols: list[str]) -> list[dict]:
    base = float(mdl.predict(row[fcols].to_numpy()[None, :])[0])
    out = []
    for f in fcols:
        x = row[fcols].copy()
        x[f] = 0.0
        delta = base - float(mdl.predict(x.to_numpy()[None, :])[0])
        out.append({"input": f, "label": LABELS.get(f, f), "rank": round(float(row[f]) + 0.5, 3), "effect": round(delta, 5)})
    return sorted(out, key=lambda z: -abs(z["effect"]))[:REASONS]


def main() -> None:
    from abg.config import Settings
    from abg.stocks.config import build_config
    from abg.stocks.store import BarStore
    from abg.stocks.universe import Universe

    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    models = make_models("reg")
    if not models:
        sys.exit("scikit-learn is not installed; the shadow model needs it")
    t0 = time.time()
    np.random.seed(SEED)
    store = BarStore.from_settings(s)
    u = Universe.load(store)
    c = copy.deepcopy(build_config(s, u))
    non = set(c.get("non_stock_tickers", [])) | set(u.non_stock()) | {c["benchmark"]}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        panel = store.panel(u.core(), benchmark=c["benchmark"], start=PANEL_START,
                            min_bars=int(c.get("min_bars", 250)), warn=False)
    b = build_all(panel, c["benchmark"], non)
    D, fcols, now, dates = b["D"], b["fcols"], b["now"], b["dates"]
    mdl = models["gbm"]().fit(D[fcols].to_numpy(), D["y"].to_numpy())
    score = pd.Series(mdl.predict(now[fcols].to_numpy()), index=now.index).sort_values(ascending=False)
    pct = score.rank(pct=True)
    n_top = max(int(len(score) * TOP), 1)
    top = list(score.index[:n_top])
    last = str(dates[-1].date())
    version = {"model": MODEL, "code": git_rev(), "train_rows": int(len(D)), "train_from": PANEL_START,
               "features": fcols, "horizon_sessions": H, "top_share": TOP,
               "params": "HistGradientBoostingRegressor(max_iter=200, lr=0.05, leaves=15, min_leaf=200, l2=1.0, seed=0)"}
    version["id"] = hashlib.sha1(json.dumps({k: version[k] for k in ("model", "code", "train_rows", "features")},
                                            sort_keys=True).encode()).hexdigest()[:10]
    out = {"as_of": last, "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "version": version,
           "label": "research, not a signal: the ML layer in shadow; it does not change any pitch or rule",
           "universe": int(len(score)), "top_n": n_top,
           "top": [{"symbol": t, "score": round(float(score[t]), 5), "pct": round(float(pct[t]), 4),
                    "reasons": reasons(mdl, now.loc[t], fcols)} for t in top[:25]],
           "scores": {t: [round(float(score[t]), 5), round(float(pct[t]), 4)] for t in score.index},
           "importance": importance(mdl, now, fcols),
           "evidence": {"study": "docs/26-alpha-study.md (Dec 3 2026)", "ic": 0.0219, "ic_t": 2.81, "ic_after_2021": 0.0096,
                        "top_quintile_alpha": 0.0549, "alpha_t": 2.99, "bar_t": 3.04, "alpha_t_after_2021": 0.75,
                        "verdict": "promising, not proven: under the multiple-testing bar, and weaker after 2021"},
           "seconds": round(time.time() - t0, 1)}
    d = data / "stocks" / "ml_shadow"
    d.mkdir(parents=True, exist_ok=True)
    (d / "latest.json").write_text(json.dumps(out, indent=1))
    (d / "xsec.json").write_text(json.dumps(xsec(b["raw_now"], score, fcols, last, version["id"])))
    try:                                                   # the fitted model, for on-demand scoring of other names
        import joblib
        joblib.dump(mdl, d / "model.joblib")
    except Exception as e:
        print(f"ml_shadow: the model file was not written ({type(e).__name__}); live scoring stays off")
    hf = d / "history.json"
    if "--history" in sys.argv or not hf.exists() or time.time() - hf.stat().st_mtime > 25 * 86400:
        hist = history(b, models["gbm"])
        hist["version"] = version["id"]
        hf.write_text(json.dumps(hist))
        print(f"ml_shadow history: {len(hist['months'])} months from {hist['first_test_year']}, {round(time.time() - t0, 1)}s in all")
    with (d / "log.jsonl").open("a") as f:
        f.write(json.dumps({"as_of": last, "made_at": out["made_at"], "version": version["id"], "top": top,
                            "scores": {t: v[0] for t, v in out["scores"].items()}}) + "\n")
    print(f"ml_shadow {version['id']} as of {last}: {len(score)} names scored, top {n_top}, "
          f"{len(D)} training rows, {out['seconds']}s. Top 10: {', '.join(top[:10])}")


if __name__ == "__main__":
    main()
