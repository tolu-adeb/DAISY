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
from ml_study import H, PANEL_START, SEED, make_models, stock_features, xs_rank  # noqa: E402

MODEL = "gbm_rank_v1"
TOP = 0.2
MIN_PRICE, MIN_ADV = 5.0, 20e6
REASONS = 3
LABELS = {"r5d": "last week's return", "r1m": "last month's return", "r3m": "3-month return", "r6m": "6-month return",
          "r12_1": "12-1 momentum", "vol1m": "1-month volatility", "vol12m": "12-month volatility",
          "hi52": "distance to its 52-week high", "lo52": "distance above its 52-week low",
          "sma200": "distance from its 200-day average", "rsi14": "14-day RSI", "adv_trend": "trading volume trend",
          "size_adv": "dollar volume (size)", "beta": "beta to SPY", "maxret1m": "biggest one-day gain this month"}


def git_rev() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              cwd=Path(__file__).resolve().parent, timeout=10).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def build(panel, bench: str, non: set) -> tuple[pd.DataFrame, list[str], pd.DataFrame, pd.DatetimeIndex]:
    """Month-end training rows (purged) and the latest day's cross-section."""
    stocks = [t for t in panel.close.columns if t not in non]
    C = panel.close[stocks]
    adv = (C * panel.volume[stocks]).rolling(20, min_periods=15).mean()
    elig = panel.eligible.reindex(index=C.index, columns=stocks).fillna(False).astype(bool)
    univ = elig & (C >= MIN_PRICE) & (adv >= MIN_ADV) & (C.rolling(252, min_periods=252).count() >= 252)
    raw = stock_features(panel, stocks, bench)
    F = {}
    for k in list(raw):
        F[k] = xs_rank(raw.pop(k).where(univ)).astype("float32")
    fwd = C.shift(-(H + 1)) / C.shift(-1) - 1
    tgt = xs_rank(fwd.where(univ))
    dates = C.index
    last = dates[-1]
    pos = {d: i for i, d in enumerate(dates)}
    rows = []
    for d in rebal_days(dates[dates >= dates[0] + pd.Timedelta(days=380)], "M"):
        if pos[d] + H + 1 >= pos[last]:                 # the forward month has not closed yet: not a training row
            continue
        m = univ.loc[d]
        if m.sum() < 20:
            continue
        x = pd.DataFrame({k: v.loc[d][m] for k, v in F.items()})
        x["y"], x["date"] = tgt.loc[d][m], d
        rows.append(x)
    D = pd.concat(rows, ignore_index=True)
    fcols = list(F)
    D[fcols] = D[fcols].fillna(0.0)
    m = univ.loc[last]
    now = pd.DataFrame({k: v.loc[last][m] for k, v in F.items()}).fillna(0.0)
    return D[D["y"].notna()], fcols, now, dates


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
    D, fcols, now, dates = build(panel, c["benchmark"], non)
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
           "evidence": {"study": "docs/26-alpha-study.md (Dec 3 2026)", "ic": 0.0219, "ic_t": 2.81, "ic_after_2021": 0.0096,
                        "top_quintile_alpha": 0.0549, "alpha_t": 2.99, "bar_t": 3.04, "alpha_t_after_2021": 0.75,
                        "verdict": "promising, not proven: under the multiple-testing bar, and weaker after 2021"},
           "seconds": round(time.time() - t0, 1)}
    d = data / "stocks" / "ml_shadow"
    d.mkdir(parents=True, exist_ok=True)
    (d / "latest.json").write_text(json.dumps(out, indent=1))
    with (d / "log.jsonl").open("a") as f:
        f.write(json.dumps({"as_of": last, "made_at": out["made_at"], "version": version["id"], "top": top,
                            "scores": {t: v[0] for t, v in out["scores"].items()}}) + "\n")
    print(f"ml_shadow {version['id']} as of {last}: {len(score)} names scored, top {n_top}, "
          f"{len(D)} training rows, {out['seconds']}s. Top 10: {', '.join(top[:10])}")


if __name__ == "__main__":
    main()
