"""Batch 252 (docs/29, "Batch 252: the failed-breakout rule with market context and a walk-forward forecast"), server
runner, protocol v3.3. Registered first. Asset futures, holding style intraday. HINDSIGHT: both books are built on
batch 250's fut_trap_reversal after its result was seen (0.17 after costs, 0.69 before, beat 98.5% of random entries).

Toluwani's ask (Dec 26 2026, after batch 250): the signal group's method clearly works for them, so the rules must be
missing something; add forecasting and context. What the group says it uses beyond the entry: it trades mainly the
New York morning, steps aside on big news days, and judges each setup before taking it. A rule cannot copy the
judgement, but it can (a) keep the stated context and (b) learn from past trades which setups paid, using only what
was known at the time. Two counted trials, NQ 1-minute bars, scored 2021-01-04 to 2026-03-31 (2020 is the forecast's
first training year, so both books start in 2021 to be comparable):
  fut_trap_context    batch 250's failed-breakout signal (scripts/fut_calls_batch250.sig_trap, unchanged), taken only
                      from 09:30 to 11:30 ET and never on a day with a high-impact scheduled release
                      (news_calendar.csv). Same fills, stop, three entries a session, 15:59 exit, 2x.
  fut_trap_forecast   the same signal 02:00 to 11:30, taken only when a forecast says the setup is in the best third.
                      Forecast = ridge regression of the trade's result after costs (basis points of price,
                      clipped at the 1st and 99th percentile of its training trades), refitted at the
                      start of each calendar year on every ungated trade of the years before it (walk-forward: no
                      trade is ever scored by a model that saw its own year). Inputs known at the signal minute:
                      batch 250's nine price features, New York session flag, log of the prior VIX close, news-day
                      flag, side against the 50-session trend, stop distance. Cut = 67th percentile of the score on
                      its training trades. No trades until 300 training trades exist.
Free reports: random-entry control per book (same sessions, counts and window; 0.10% stop; 200 runs); batch 250's
ungated rule over the same 2021-on days; each refit's coefficients and its training result overall and in the top third.

  cd ~/abg-next && .venv/bin/python scripts/fut_trap_ctx_batch252.py fetch | fingerprint | run
  python scripts/fut_trap_ctx_batch252.py selftest        # synthetic minutes, no data, no ledger
Writes research/books/batch252.json ("asset": "futures") and batch252_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fut_search_batch48 as F  # noqa: E402  (loader, trade record, statistics: unchanged)
import fut_hours_batch50 as H  # noqa: E402  (minute arrays, roll-aware buy and hold: unchanged)
import fut_es_mix_batch89 as B89  # noqa: E402  (stats_plus, synthetic minutes: unchanged)
import fut_fade_batch46 as B46  # noqa: E402  (VIX and news calendar loaders: unchanged)
import fut_calls_batch250 as B250  # noqa: E402  (failed-breakout signal, features, fills: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
_BOOK = {"mkt": "NQ", "notional": 2.0, "hold_style": "intraday"}
SPEC = {
    "batch": "batch252", "protocol": "v3.3", "asset": "futures", "markets": ["NQ"], "label": "hindsight (built on batch 250's result)",
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2021-01-04",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29); no clean exam window is left, forward paper is the exam", "tick": 0.25,
    "signal": "fut_calls_batch250.sig_trap and run_day, unchanged",
    "books": {"fut_trap_context": {**_BOOK, "window": ["09:30", "11:30"], "skip": "high-impact release days (news_calendar.csv)"},
              "fut_trap_forecast": {**_BOOK, "window": ["02:00", "11:30"], "target": "net basis points of price, clipped 1st/99th percentile of the training trades", "refit": "start of each calendar year, all earlier ungated trades",
                                    "inputs": ["batch250 nine features", "ny_session", "log_vix_prior_close", "news_day", "side_x_trend50", "stop_distance"],
                                    "ridge": 10.0, "cut_pct": 67, "min_train": 300, "trend_sessions": 50}},
    "vix_series": "FRED VIXCLS, last close before the trade date",
    "control": {"runs": 200, "seed": 252, "stop_pct": 0.0010},
    "monthly_goals": {"goal_10pct_month": 0.10, "stretch_1_2x_month": 0.20, "size": "2x notional, intraday"},
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 643, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
MIN = H.MIN
stats_plus = B89.stats_plus
FC = SPEC["books"]["fut_trap_forecast"]
INFO: dict = {}                                                            # the forecast's free report, filled by book_forecast


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 252 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- the rules

def load_ctx(data: Path, root: Path) -> dict:
    return {"vix": B46.load_vix(data / "research" / "vixcls.csv").sort_index(), "news": B46.load_news(root / "news_calendar.csv")}


def in_window(a: dict, s: np.ndarray, window: list[str]) -> np.ndarray:
    return np.where((a["mm"] >= MIN(window[0])) & (a["mm"] <= MIN(window[1])), s, 0)


def book_context(nq: dict, ctx: dict, name: str = "fut_trap_context") -> list[dict]:
    out, prev = [], None
    for day in sorted(nq):
        a = nq[day]
        if prev is not None and day.normalize() not in ctx["news"]:
            s, st = B250.sig_trap(a, prev)
            out += B250.run_day(a, in_window(a, s, SPEC["books"][name]["window"]), st, day, name)
        prev = a
    return out


def trend_sign(nq: dict) -> dict:
    """+1 / -1: the session before closed above / below its 50-session average close (0 until 50 sessions exist)."""
    c = pd.Series({d: float(a["c"][a["mm"] <= B250.FLAT][-1]) for d, a in nq.items() if (a["mm"] <= B250.FLAT).any()}).sort_index()
    return np.sign(c - c.rolling(FC["trend_sessions"]).mean()).shift(1).fillna(0.0).to_dict()


def inputs(a: dict, prev: dict, side: int, st: np.ndarray, day, ctx: dict, trend: dict) -> np.ndarray:
    """Forecast inputs at every minute's close for one side; every column is known at that minute."""
    c, mm = a["c"], a["mm"]
    u = max((prev["h"].max() - prev["l"].min()) / c[0], 1e-3)
    v = ctx["vix"][ctx["vix"].index < day.normalize()]
    one = np.ones(len(c))
    return np.c_[B250.features(a, prev, side), (mm >= MIN("09:30")) * 1.0, one * (np.log(float(v.iloc[-1])) if len(v) else np.log(20.0)),
                 one * float(day.normalize() in ctx["news"]), one * side * trend.get(day, 0.0), np.nan_to_num(np.abs(st - c) / c / u)]


def fit(x: np.ndarray, y: np.ndarray) -> tuple:
    """Ridge regression on standardised inputs, target clipped at its 1st and 99th percentile.
    Returns (mean, sd, coefficients with the intercept first)."""
    m, sd = x.mean(0), x.std(0) + 1e-9
    z = np.c_[np.ones(len(y)), (x - m) / sd]
    pen = FC["ridge"] * np.eye(z.shape[1])
    pen[0, 0] = 0.0                                                         # the intercept is not shrunk
    return m, sd, np.linalg.solve(z.T @ z + pen, z.T @ np.clip(y, *np.percentile(y, [1, 99])))


def score(model: tuple, x: np.ndarray) -> np.ndarray:
    m, sd, b = model
    return b[0] + ((x - m) / sd) @ b[1:]


def book_forecast(nq: dict, ctx: dict, name: str = "fut_trap_forecast") -> list[dict]:
    trend, days = trend_sign(nq), sorted(nq)
    sig, rows = {}, []                                                     # per day: (signal, stops, inputs by side); ungated trades
    for k, day in enumerate(days[1:], 1):
        a, prev = nq[day], nq[days[k - 1]]
        s, st = B250.sig_trap(a, prev)
        s = in_window(a, s, FC["window"])
        xs = {side: inputs(a, prev, side, st, day, ctx, trend) for side in (1, -1)}
        sig[day] = (s, st, xs)
        for t in B250.run_day(a, s, st, day, "ungated"):
            i = int(np.searchsorted(a["mm"], t["minute"]))
            rows.append((day, xs[t["side"]][i], (t["gross"] - t["cost"]) / t["notional"] * 1e4))
    out, model, year = [], None, None
    for day in days[1:]:
        if day.year != year:                                               # refit on every ungated trade of earlier years
            year = day.year
            tr = [r for r in rows if r[0].year < year]
            model = None
            if len(tr) >= FC["min_train"]:
                x, y = np.array([r[1] for r in tr]), np.array([r[2] for r in tr])
                model = fit(x, y)
                sc = score(model, x)
                cut = float(np.percentile(sc, FC["cut_pct"]))
                top = sc >= cut
                INFO[str(year)] = {"train_trades": len(tr), "train_net_bps": round(float(y.mean()), 2), "train_net_bps_top_third": round(float(y[top].mean()), 2),
                                   "coef": [round(float(b), 3) for b in model[2]]}
        if model is None:
            continue
        s, st, xs = sig[day]
        ok = np.where(s > 0, score(model, xs[1]) >= cut, score(model, xs[-1]) >= cut)
        out += B250.run_day(nq[day], np.where(ok, s, 0), st, day, name)
    return out


BOOKS = {"fut_trap_context": book_context, "fut_trap_forecast": book_forecast}


def book_series(days: dict, name: str, idx: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series, list[dict]]:
    tr = BOOKS[name](days["NQ"], days["ctx"])
    g, c = F.daily_series(tr, idx)
    return g, c, tr


def control(nq: dict, kept: dict, idx: pd.DatetimeIndex) -> dict:
    """Random minute and side in each book's own window, as many per session as the book took, fixed stop, same exits."""
    cs, out = SPEC["control"], {}
    sf = pd.Timestamp(SPEC["score_from"])
    for name, (trades, g, c) in kept.items():
        w = SPEC["books"][name]["window"]
        counts = pd.Series([t["day"] for t in trades]).value_counts().to_dict() if trades else {}
        real = F._sharpe((g - c)[idx >= sf]) or 0.0
        rng, sh = np.random.default_rng(cs["seed"]), []
        for _ in range(cs["runs"] if counts else 0):
            tr = []
            for day, n in counts.items():
                a = nq[day]
                s = np.zeros(len(a["c"]), int)
                pick = rng.choice(np.flatnonzero((a["mm"] >= MIN(w[0])) & (a["mm"] <= MIN(w[1]))), size=n, replace=False)
                s[pick] = rng.choice([-1, 1], size=n)
                tr += B250.run_day(a, s, None, day, "control", cs["stop_pct"])
            gg, cc = F.daily_series(tr, idx)
            sh.append(F._sharpe((gg - cc)[idx >= sf]) or 0.0)
        out[name] = {"runs": len(sh), "book_net_sharpe": real, "control_median": round(float(np.median(sh)), 3) if sh else None,
                     "beats_share": round(float(np.mean(np.array(sh) < real)), 3) if sh else None}
    return out


def ungated_report(nq: dict, idx: pd.DatetimeIndex) -> dict:
    """Batch 250's rule as it ran, over this batch's scoring days only (a reference, not a trial)."""
    tr = [t for t in B250.book(nq, "fut_trap_reversal") if t["day"] >= pd.Timestamp(SPEC["score_from"])]
    g, c = F.daily_series(tr, idx)
    sf = idx >= pd.Timestamp(SPEC["score_from"])
    return {"trades": len(tr), "net_sharpe": F._sharpe((g - c)[sf]), "gross_sharpe": F._sharpe(g[sf]),
            "pts_gross": round(float(np.mean([t["pts"] for t in tr])), 2) if tr else None}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_trap_ctx_batch252.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    root = F.fut_root()
    if argv[0] == "fetch":                                       # VIX from FRED (as batch 46); the futures files are only checked
        sys.path.insert(0, str(ROOT))
        from abg.config import Settings as _S
        vix_f = Path(_S().data_dir).expanduser().resolve() / "research" / "vixcls.csv"
        r = subprocess.run(["curl", "-sSfL", "-m", "60", "-o", str(vix_f), "https://fred.stlouisfed.org/graph/fredgraph.csv?id=VIXCLS"], capture_output=True, text=True)
        if r.returncode != 0 and not vix_f.exists():
            sys.exit(f"VIX download failed and no earlier copy exists: {r.stderr[-300:]}")
        out = {"vix_last": str(B46.load_vix(vix_f).index[-1].date()), "news_days": len(B46.load_news(root / "news_calendar.csv"))}
        for mkt in SPEC["markets"]:
            d = F.load_fut(root, mkt, SPEC["since"], SPEC["holdout_from"])
            d = d[d.index < pd.Timestamp(SPEC["holdout_from"])]
            out[mkt] = {"first": str(d.index[0]), "last": str(d.index[-1]), "globex_days": int(d.groupby("gday").ngroups), "contracts": int(d["symbol"].nunique())}
        print(json.dumps(out))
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
        sys.exit(f"not registered: write 'Batch 252 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch252", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch252.json"
    if res_file.exists():
        sys.exit("batch 252 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted(root.glob("NQ_*.csv.gz"))
    prov = RG.provenance(Path(__file__), files + [root / "news_calendar.csv", Path(B250.__file__), data / "research" / "vixcls.csv", data / "research" / "dtb3.csv"], base=root.parent)
    cut, st, sf = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["score_from"])
    nq = {k: v for k, v in H.day_arrays(F.load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"])).items() if st <= k < cut}
    if len(nq) < 1500 or max(nq) < pd.Timestamp("2026-03-25"):
        sys.exit(f"only {len(nq)} NQ days: not run, nothing recorded")
    days = {"NQ": nq, "ctx": load_ctx(data, root)}
    store = BarStore.from_settings(s)
    spy = store.frame("SPY")["close"].sort_index()
    spy = spy[spy.index < cut]
    idx = spy.index[spy.index >= st]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "asset": "futures", "desk": "futures", "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "last_bar": str(idx[-1].date()), "nq_days": len(nq), "results": {}, "trade_stats": {}, "regimes": {}, "yearly": {}, "corr": {},
           "monthly": {}, "provenance": prov}
    bh_raw = H.buy_hold(H.load_all(root, SPEC["since"], SPEC["holdout_from"]), idx)
    bh = (rf + bh_raw.fillna(0.0))[idx >= sf]
    bhs = F.simple_stats(bh, rf)
    ref = {"missing_days": int(bh_raw[idx >= sf].isna().sum())}
    try:
        qqq = store.frame("QQQ")["close"].sort_index().pct_change(fill_method=None).reindex(bh.index)
        ref.update({"qqq_corr": round(float(bh.corr(qqq)), 3), "qqq": F.simple_stats(qqq.fillna(0.0), rf),
                    "yearly_gap_pct": {int(y): round(float((((1 + x).prod() - (1 + qqq[x.index].fillna(0.0)).prod())) * 100), 2) for y, x in bh.groupby(bh.index.year)}})
    except Exception as e:  # noqa: BLE001
        ref["qqq"] = f"not in data ({type(e).__name__})"
    res["results"]["nq_buy_hold"] = {**bhs, "reference": True, "check": ref}
    res["yearly"]["nq_buy_hold"] = F.yearly(bh)
    others = {"spy": spy_ret[spy_ret.index >= sf], "nq": bh}
    nf = folder / SPEC["references"]["noise_ref"]
    if nf.exists():
        others["noise_ref"] = pd.read_csv(nf, index_col=0, parse_dates=True).iloc[:, 0]
    kept = {}
    for name in NAMES:
        g, c, trades = book_series(days, name, idx)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ts_ = stats_plus(trades)
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"), "alpha_t": a.get("alpha_t"),
                   "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"), "sharpe_before_costs": F._sharpe(g[g.index >= sf])})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(name, stt)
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
        pts = ts_.get("nq_pts_per_contract_net")
        mkt = SPEC["books"][name]["mkt"]
        mult = SPEC["multiplier_usd"][mkt]
        if mkt == "ES":
            pts = ts_.get("es_pts_per_contract_net")
        sc["asset"] = "futures"
        sc["futures"] = {"instrument": "ES (E-mini S&P 500), front month" if mkt == "ES" else "NQ (E-mini Nasdaq-100), front month",
                         "contract_multiplier_usd": mult, "points_per_trade": pts,
                         "usd_per_contract_per_trade": ts_.get("usd_per_contract_net"),
                         "cost_per_contract_usd": 2 * SPEC["cost_pts_side"][mkt] * mult, "trades": ts_.get("trades"), "sessions": len(nq),
                         "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"), "benchmark": "NQ buy and hold",
                         "benchmark_sharpe": bhs["sharpe"], "benchmark_cagr": bhs["cagr"],
                         "hold_style": SPEC["books"][name]["hold_style"], "pts_goal": SPEC["pts_goal"], "goal_30pts": ts_.get("goal_30pts"),
                         "points_per_trade_gross": ts_.get("es_pts_per_contract_gross" if mkt == "ES" else "nq_pts_per_contract_gross")}
        mon = (1 + r).groupby(r.index.to_period("M")).prod() - 1
        gm = float((1 + mon).prod() ** (1 / max(len(mon), 1)) - 1)
        G = SPEC["monthly_goals"]
        sc["futures"].update({"avg_month_pct": round(gm * 100, 2), "size": G["size"], "goal_10pct_month": gm >= G["goal_10pct_month"],
                              "stretch_1_2x_month": gm >= G["stretch_1_2x_month"]})
        res["results"][name], res["trade_stats"][name] = sc, ts_
        kept[name] = (trades, g, c)
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        res["monthly"][name] = {str(k): round(float(v), 5) for k, v in ((1 + r).groupby(r.index.to_period("M")).prod() - 1).items()}
        book.dropna().rename("ret").to_csv(folder / f"batch252_{name}.csv", header=True)
    res["reports"] = {"random_entry_control": control(nq, kept, idx), "batch250_ungated_same_days": ungated_report(nq, idx), "forecast": INFO}
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch252", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 252: failed-breakout rule with context and a walk-forward forecast (hindsight on batch 250; asset futures)")
    print(json.dumps({k: res[k] for k in ("asset", "trials_after", "ledger_t_bar", "last_bar", "nq_days")}))
    keys = ("from", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent", "spy_pf_monthly_recent",
            "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t", "sharpe_diff_t", "dsr",
            "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "near_stretch", "min_events_ok", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
        print("CORR " + name + " " + json.dumps(res["corr"][name]))
    for name in ("nq_buy_hold", "spy_same_days"):
        print("REFERENCE " + name + " " + json.dumps(res["results"][name], default=str))
    for name, y in res["yearly"].items():
        print("YEARLY " + name + " " + json.dumps(y))
    print("REPORTS " + json.dumps(res["reports"]))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def selftest() -> None:
    nq = B89._fake(252, 700, False)
    d = sorted(nq)
    rng = np.random.default_rng(252)
    ctx = {"vix": pd.Series(18 + rng.normal(0, 3, len(d)).cumsum() * 0.1, index=pd.DatetimeIndex(d)).clip(lower=10),
           "news": {x.normalize() for x in d[::9]}}
    tc = book_context(nq, ctx)
    assert tc and all(MIN("09:30") <= t["minute"] <= MIN("11:30") and t["day"].normalize() not in ctx["news"] for t in tc)
    INFO.clear()
    tf = book_forecast(nq, ctx)
    sigs = {day: B250.sig_trap(nq[day], nq[d[k - 1]])[0] for k, day in enumerate(d[1:], 1)}
    assert tf and min(t["day"] for t in tf).year > d[0].year, "no trade in the first (training-only) year"
    for t in tf:                                                          # every forecast trade sits on a real signal of the same side
        a = nq[t["day"]]
        assert sigs[t["day"]][int(np.searchsorted(a["mm"], t["minute"]))] == t["side"]
    ung = [t for t in B250.book(nq, "fut_trap_reversal") if t["day"].year > d[0].year]
    assert len(tf) < 0.7 * len(ung), "the gate must drop most setups"
    # walk-forward: changing every bar of the last year leaves all earlier years' trades unchanged
    last = d[-1].year
    nq2 = {k: ({**v, "h": v["h"] * 1.01} if k.year == last else v) for k, v in nq.items()}
    t1 = [(t["day"], t["minute"], t["pts"]) for t in tf if t["day"].year < last]
    t2 = [(t["day"], t["minute"], t["pts"]) for t in book_forecast(nq2, ctx) if t["day"].year < last]
    assert t1 == t2 and t1
    # the fit finds a planted input
    x = rng.normal(size=(4000, 3))
    b = fit(x, 1.5 * x[:, 1] + rng.normal(size=4000))[2]
    assert 1.2 < b[2] < 1.6 and abs(b[1]) < 0.1 and abs(b[3]) < 0.1
    idx = pd.DatetimeIndex(d)
    g, c = F.daily_series(tc, idx)
    ctl = control(nq, {"fut_trap_context": (tc[-40:], g, c)}, idx)
    print(json.dumps({"context_trades": len(tc), "forecast_trades": len(tf), "ungated_after_year_1": len(ung), "info_years": sorted(INFO), "control": ctl}))
    print("selftest ok")


if __name__ == "__main__":
    main()
