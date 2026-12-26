"""Batch 256 (docs/29, "Batch 256: the failed-breakout rule sized by semiconductor agreement"), server runner, protocol
v3.3. Registered first. Asset futures, holding style intraday. HINDSIGHT: built on batch 254's result (chips agreeing
is worth about 6 points a trade before costs, but as an on/off gate it removes too many trades).

One counted trial, NQ 1-minute bars with NVDA, AMD and AVGO 1-minute regular-hours bars, scored 2020-03-02 to
2026-03-31:
  fut_trap_chips_size  every failed-breakout trade of batch 250's rule from 09:35 to 11:30 ET is taken (same fills,
                       stop, three entries a session, 15:59 exit). Size is 3x notional when at least two of the three
                       chip stocks are on the trade's side of their own VWAP at the signal (batch 254's reading,
                       unchanged, one minute lagged), and 1x otherwise. Cost 1 point a side, stress 2x/3x.
Free reports: agree-only, disagree-only and the flat 2x rule on the same sessions (batch 254's numbers again), the
size-weighted points a trade, and a random-entry control.

  cd ~/abg-next && .venv/bin/python scripts/fut_trap_chips_batch256.py fetch | fingerprint | run
  python scripts/fut_trap_chips_batch256.py selftest        # synthetic minutes, no data, no ledger
Writes research/books/batch256.json ("asset": "futures") and batch256_<name>.csv. Research, not advice.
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
import fut_search_batch48 as F  # noqa: E402  (loader, trade record, statistics: unchanged)
import fut_hours_batch50 as H  # noqa: E402  (minute arrays, roll-aware buy and hold: unchanged)
import fut_es_mix_batch89 as B89  # noqa: E402  (stats_plus, synthetic minutes: unchanged)
import fut_calls_batch250 as B250  # noqa: E402  (failed-breakout signal and fills: unchanged)
import fut_trap_ctx_batch252 as B252  # noqa: E402  (window helper: unchanged)

DOC = ROOT / "docs" / "29-edge-search.md"
_BOOK = {"mkt": "NQ", "notional": 2.0, "hold_style": "intraday"}
SPEC = {
    "batch": "batch256", "protocol": "v3.3", "asset": "futures", "markets": ["NQ"], "label": "hindsight (built on batches 250, 252 and 254)",
    "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume, spreads dropped",
    "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-03-02",
    "split": "futures re-split, his yes Dec 7 2026 (docs/29); no clean exam window is left, forward paper is the exam", "tick": 0.25,
    "signal": "fut_calls_batch250.sig_trap and run_day, unchanged",
    "semis": {"tickers": ["NVDA", "AMD", "AVGO"], "store": "abg.minute read_bars, regular hours, ABG_MINUTE_ROOT (default ~/minute-data/store)",
              "state": "sign of close minus the stock's own VWAP since 09:30", "lag_min": 1, "need": 2},
    "books": {"fut_trap_chips_size": {**_BOOK, "window": ["09:35", "11:30"], "take": "all", "size": {"agree": 3.0, "other": 1.0}}},
    "reports": {"agree": "flat 2x", "disagree": "flat 2x", "ungated": "flat 2x", "weighted_pts": "size-weighted points a trade"},
    "control": {"runs": 200, "seed": 256, "stop_pct": 0.0010},
    "monthly_goals": {"goal_10pct_month": 0.10, "stretch_1_2x_month": 0.20, "size": "2x notional, intraday"},
    "references": {"nq_buy_hold": {"close": "15:59", "check": "QQQ"}, "noise_ref": "batch48_noise_ref.csv"},
    "pts_goal": 30.0,
    "cost_pts_side": {"NQ": 1.0, "ES": 0.5}, "multiplier_usd": {"NQ": 20.0, "ES": 50.0}, "min_days": 200,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 646, "this_batch": 1, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
MIN = H.MIN
stats_plus = B89.stats_plus
SM = SPEC["semis"]
WIN = SPEC["books"]["fut_trap_chips_size"]["window"]
SIZE = SPEC["books"]["fut_trap_chips_size"]["size"]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 256 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def minute_root() -> Path:
    return Path(os.environ.get("ABG_MINUTE_ROOT", "~/minute-data/store")).expanduser()


# ---------------------------------------------------------------- the rule

def stock_state(b: pd.DataFrame) -> dict:
    """{session day: (bar-start minutes, +1/-1 close against the VWAP since 09:30)} from one stock's regular-hours bars."""
    out = {}
    idx = b.index.tz_localize(None) if b.index.tz is not None else b.index
    b = b.set_axis(idx)
    for day, g in b.groupby(b.index.normalize()):
        v = g["volume"].clip(lower=0).values.astype(float)
        vw = np.cumsum((g["high"].values + g["low"].values + g["close"].values) / 3 * v) / np.maximum(np.cumsum(v), 1)
        out[day] = ((g.index.hour * 60 + g.index.minute).values, np.sign(g["close"].values - vw))
    return out


def semis_votes(states: list[dict], day, mm: np.ndarray) -> np.ndarray | None:
    """Sum of the stocks' states at each NQ minute, read from the stock minute that started lag_min earlier or
    before (never later). None when any stock has no bars that session."""
    tot = np.zeros(len(mm))
    for st in states:
        if day not in st:
            return None
        m, s = st[day]
        k = np.searchsorted(m, mm - SM["lag_min"], side="right") - 1
        tot += np.where(k >= 0, s[np.clip(k, 0, len(s) - 1)], 0.0)
    return tot


def gated(a: dict, prev: dict, votes: np.ndarray, take: str) -> tuple[np.ndarray, np.ndarray]:
    s, st = B250.sig_trap(a, prev)
    s = B252.in_window(a, s, WIN)
    ok = (s * votes >= SM["need"] * 2 - len(SM["tickers"])) if take == "agree" else (s * votes <= -(SM["need"] * 2 - len(SM["tickers"]))) if take == "disagree" else (s != 0)
    return np.where(ok, s, 0), st


def book(nq: dict, states: list[dict], take: str = "agree", name: str = "report") -> list[dict]:
    out, prev = [], None
    for day in sorted(nq):
        a = nq[day]
        votes = semis_votes(states, day.normalize(), a["mm"]) if prev is not None else None
        if votes is not None:
            s, st = gated(a, prev, votes, take)
            out += B250.run_day(a, s, st, day, name)
        prev = a
    return out


def sized(nq: dict, states: list[dict], name: str) -> list[dict]:
    """Every failed-break trade in the window, resized by the chip reading at its signal minute."""
    out = []
    for t in book(nq, states, "all", name):
        a = nq[t["day"]]
        v = semis_votes(states, t["day"].normalize(), a["mm"])[int(np.searchsorted(a["mm"], t["minute"]))]
        w = SIZE["agree"] if t["side"] * v >= SM["need"] * 2 - len(SM["tickers"]) else SIZE["other"]
        k = w / t["notional"]
        out.append({**t, "notional": w, "gross": t["gross"] * k, "cost": t["cost"] * k})
    return out


def weighted_pts(tr: list[dict]) -> dict:
    t = [x for x in tr if x["day"] >= pd.Timestamp(SPEC["score_from"])]
    w = np.array([x["notional"] for x in t])
    p = np.array([x["pts"] for x in t])
    return {"trades": len(t), "share_at_agree_size": round(float((w == SIZE["agree"]).mean()), 3), "mean_size": round(float(w.mean()), 3),
            "pts_gross_weighted": round(float((w * p).sum() / w.sum()), 2), "pts_net_weighted": round(float((w * p).sum() / w.sum()) - 2 * SPEC["cost_pts_side"]["NQ"], 2)}


def book_series(days: dict, name: str, idx: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series, list[dict]]:
    tr = sized(days["NQ"], days["semis"], name)
    g, c = F.daily_series(tr, idx)
    return g, c, tr


def side_report(nq: dict, states: list[dict], take: str, idx: pd.DatetimeIndex) -> dict:
    tr = book(nq, states, take, take)
    g, c = F.daily_series(tr, idx)
    sf = idx >= pd.Timestamp(SPEC["score_from"])
    pts = np.array([t["pts"] for t in tr if t["day"] >= pd.Timestamp(SPEC["score_from"])])
    return {"trades": int(len(pts)), "net_sharpe": F._sharpe((g - c)[sf]), "gross_sharpe": F._sharpe(g[sf]),
            "pts_gross": round(float(pts.mean()), 2) if len(pts) else None, "win_rate": round(float((pts > 2).mean()), 3) if len(pts) else None}


def load_semis(end: str) -> list[dict]:
    sys.path.insert(0, str(ROOT))
    from abg.minute.store import read_bars
    out = []
    for t in SM["tickers"]:
        b = read_bars(minute_root(), t, SPEC["since"], pd.Timestamp(end) - pd.Timedelta(days=1), rth_only=True)
        if b.empty:
            sys.exit(f"{t} minute bars: not in data")
        out.append(stock_state(b))
    return out


def control(nq: dict, kept: dict, idx: pd.DatetimeIndex) -> dict:
    """Random minute and side in the window, as many per session as the book took, fixed stop, same exits
    (batch 252's control with this batch's window, seed and scoring start)."""
    cs, out = SPEC["control"], {}
    sf = idx >= pd.Timestamp(SPEC["score_from"])
    for name, (trades, g, c) in kept.items():
        counts = pd.Series([t["day"] for t in trades]).value_counts().to_dict() if trades else {}
        real = F._sharpe((g - c)[sf]) or 0.0
        rng, sh = np.random.default_rng(cs["seed"]), []
        for _ in range(cs["runs"] if counts else 0):
            tr = []
            for day, n in counts.items():
                a = nq[day]
                s = np.zeros(len(a["c"]), int)
                pick = rng.choice(np.flatnonzero((a["mm"] >= MIN(WIN[0])) & (a["mm"] <= MIN(WIN[1]))), size=n, replace=False)
                s[pick] = rng.choice([-1, 1], size=n)
                tr += B250.run_day(a, s, None, day, "control", cs["stop_pct"])
            gg, cc = F.daily_series(tr, idx)
            sh.append(F._sharpe((gg - cc)[sf]) or 0.0)
        out[name] = {"runs": len(sh), "book_net_sharpe": real, "control_median": round(float(np.median(sh)), 3) if sh else None,
                     "beats_share": round(float(np.mean(np.array(sh) < real)), 3) if sh else None}
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/fut_trap_chips_batch256.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    root = F.fut_root()
    if argv[0] == "fetch":                                       # nothing to download: check the futures files and the three stocks
        out = {"semis_sessions": [len(x) for x in load_semis(SPEC["holdout_from"])]}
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
        sys.exit(f"not registered: write 'Batch 256 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch256", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch256.json"
    if res_file.exists():
        sys.exit("batch 256 already ran; a rerun would be a new trial. Register a new batch instead")
    files = sorted(root.glob("NQ_*.csv.gz"))
    prov = RG.provenance(Path(__file__), files + [Path(B250.__file__), Path(B252.__file__), data / "research" / "dtb3.csv"], base=root.parent)
    cut, st, sf = pd.Timestamp(SPEC["holdout_from"]), pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["score_from"])
    nq = {k: v for k, v in H.day_arrays(F.load_fut(root, "NQ", SPEC["since"], SPEC["holdout_from"])).items() if st <= k < cut}
    if len(nq) < 1500 or max(nq) < pd.Timestamp("2026-03-25"):
        sys.exit(f"only {len(nq)} NQ days: not run, nothing recorded")
    days = {"NQ": nq, "semis": load_semis(SPEC["holdout_from"])}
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
        book.dropna().rename("ret").to_csv(folder / f"batch256_{name}.csv", header=True)
    res["reports"] = {"random_entry_control": control(nq, kept, idx), "semis_disagree": side_report(nq, days["semis"], "disagree", idx),
                      "ungated_same_window": side_report(nq, days["semis"], "all", idx), "semis_agree": side_report(nq, days["semis"], "agree", idx),
                      "weighted_pts": weighted_pts(kept[NAMES[0]][0])}
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch256", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 256: failed-breakout rule sized 3x/1x by semiconductor agreement (hindsight on batches 250/252/254; asset futures)")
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

def _fake_stock(nq: dict, seed: int, follow: float) -> dict:
    """A stock state per NQ session: minute m's state is NQ's own move since 09:30 with noise (follow = share that copies NQ)."""
    rng, out = np.random.default_rng(seed), {}
    for day, a in nq.items():
        r = (a["mm"] >= MIN("09:30")) & (a["mm"] < MIN("16:00"))
        base = np.sign(a["c"][r] - a["c"][r][0] + 1e-9)
        out[day.normalize()] = (a["mm"][r], np.where(rng.random(r.sum()) < follow, base, -base))
    return out


def selftest() -> None:
    nq = B89._fake(254, 300, False)
    d = sorted(nq)
    states = [_fake_stock(nq, k, 0.8) for k in (1, 2, 3)]
    ag, dis, un = book(nq, states, "agree"), book(nq, states, "disagree", "x"), book(nq, states, "all", "u")
    sz = sized(nq, states, "s")
    assert len(sz) == len(un) and {t["notional"] for t in sz} == {1.0, 3.0}
    for t, u in zip(sz, un):                                               # same trades, only the size differs; size follows the lagged vote
        a = nq[t["day"]]
        v = semis_votes(states, t["day"].normalize(), a["mm"])[int(np.searchsorted(a["mm"], t["minute"]))]
        assert t["pts"] == u["pts"] and t["notional"] == (3.0 if t["side"] * v >= 1 else 1.0) and abs(t["gross"] - u["gross"] * t["notional"] / 2) < 1e-12
        assert abs(t["cost"] - u["cost"] * t["notional"] / 2) < 1e-12
    assert ag and dis and len(un) >= max(len(ag), len(dis)) and all(MIN("09:35") <= t["minute"] <= MIN("11:30") for t in ag + dis)
    for t in ag[:200]:                                                    # each taken trade: two or more stocks on its side, read a minute earlier
        a = nq[t["day"]]
        i = int(np.searchsorted(a["mm"], t["minute"]))
        v = sum(st[t["day"].normalize()][1][int(np.searchsorted(st[t["day"].normalize()][0], t["minute"] - 1))] for st in states)
        assert t["side"] * v >= 1 and semis_votes(states, t["day"].normalize(), a["mm"])[i] == v
    # no look-ahead: flipping every stock state from the signal minute on leaves the vote at that minute unchanged
    k = ag[0]["day"]
    m0 = ag[0]["minute"]
    flip = [{**st, k.normalize(): (st[k.normalize()][0], np.where(st[k.normalize()][0] >= m0, -st[k.normalize()][1], st[k.normalize()][1]))} for st in states]
    i = int(np.searchsorted(nq[k]["mm"], m0))
    assert semis_votes(flip, k.normalize(), nq[k]["mm"])[i] == semis_votes(states, k.normalize(), nq[k]["mm"])[i]
    # a session where one stock has no bars is skipped
    miss = [states[0], states[1], {x: y for x, y in states[2].items() if x != k.normalize()}]
    assert not [t for t in book(nq, miss) if t["day"] == k]
    # stock_state: above VWAP reads +1, below -1
    ix = pd.date_range("2024-01-02 09:30", periods=5, freq="min", tz="America/New_York")
    b = pd.DataFrame({"open": 10.0, "high": [10, 11, 12, 9, 8], "low": [10, 11, 12, 9, 8], "close": [10, 11, 12, 9, 8], "volume": 100.0}, index=ix)
    m, s = stock_state(b)[pd.Timestamp("2024-01-02")]
    assert list(m) == [570, 571, 572, 573, 574] and list(s) == [0, 1, 1, -1, -1]
    idx = pd.DatetimeIndex(d)
    print(json.dumps({"agree": len(ag), "disagree": len(dis), "ungated": len(un), "agree_report": side_report(nq, states, "agree", idx)}))
    print("selftest ok")


if __name__ == "__main__":
    main()
