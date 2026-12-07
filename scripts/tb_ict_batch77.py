"""Batch 77 (docs/29, "Batch 77: TB-ICT continuation rule (Lab request c4ddb74b2d)"), server runner, protocol v3.3.
Registered first.

The submitter's own rule (4_rule_to_test.txt of Lab request c4ddb74b2d, "TB-ICT"), a mechanical reading of an ICT-style
NQ continuation model, written for QQQ 5-minute bars. Fixed here before any return is read. Two counted trials: the rule
exactly as written on QQQ, and the same rule on NQ futures (the model is an NQ model; ticks and costs in NQ terms).

  bars         5-minute bars built from 1-minute regular-hours bars (09:30-16:00 ET); 15- and 60-minute bars the same
               way, anchored at 09:30 (the last 60-minute bar is 15:30-16:00).
  swing        a bar whose high (low) is the highest (lowest) of 3 bars on each side, first bar of a tie; confirmed when
               the 3rd bar after it closes. Swings run across sessions on the regular-hours bars.
  bias         at 09:35, for the 60- and 15-minute charts: up if the last body close beyond a confirmed, not yet broken
               swing was a close above a swing high, down if below a swing low (bars of earlier sessions only, since
               neither chart has a finished bar of today by 09:35). Trade only when both agree, only that way.
  setup        a 5-minute bar starting 09:35 or later closes above the most recent confirmed, unbroken swing high (a
               swing counts once) and the next bar's low is above the high of the bar before the break (a fair value
               gap). After that next bar closes (by 12:00, so it starts by 11:55), a limit buy goes at the gap's
               midpoint, rounded to the tick; it is cancelled if not filled within 4 bars. Short is the mirror.
  stop         1 tick beyond the most recent confirmed swing low (long) / high (short) as of the break bar's close.
               Skip if the stop is closer than 0.07% or farther than 0.21% of the entry, or on the wrong side.
  exits        half at 1R (limit), stop to the entry for the rest; the rest at 2.2R (limit) or at 15:55 (the 15:55
               bar's open). A bar that touches the stop and a target counts as the stop. The fill bar is checked for
               the stop only; the bar that fills 1R checks 2.2R too, the break-even stop applies from the next bar.
               A stop fills at the stop, or at the bar's open if the bar opens beyond it.
  fills        a limit (entry or target) fills only when a bar trades 1 tick through it (QQQ 1 cent, NQ 0.25).
  limits       one position or pending order at a time; at most 3 filled trades a day; no new order after 2 losing
               trades that day (a trade loses if its net result is below zero).
  sizing       risk 0.5% of equity per trade: notional = 0.5% / (stop distance / entry). T-bills on the cash.
  costs 1x     QQQ 1 bp a side of notional (as written); NQ 1 point a side per contract (protocol for NQ). 2x, 3x shown.

Windows: QQQ 2011-04-01 to 2025-06-30 (the stock holdout from 2025-07-01 stays sealed); NQ 2020-01-02 to 2026-03-31
(the futures exam 2026-04-01 to 2026-10-22 stays sealed; nothing from 2026-10-23 on is loaded). The submitter's trade
logs (May to Nov 2026) fall inside the sealed windows and are not replayed here.

Report only (not trials): per-trade statistics (trades, win rate, average R gross and net, per-trade profit factor,
hold, exits, years, NQ points per contract), the 1/2/3 bp cost table on QQQ, NQ buy and hold. Scoring v3.3.
Trials 2 (415 -> 417).

  cd ~/abg-next && .venv/bin/python scripts/tb_ict_batch77.py fetch | fingerprint | run
  python scripts/tb_ict_batch77.py selftest           # synthetic minutes, no data, no ledger
Writes research/books/batch77.json (the NQ book carries "asset": "futures") and batch77_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

DOC = ROOT / "docs" / "29-edge-search.md"
RULE = {"swing_n": 3, "bias_tfs": [60, 15], "bias_at": "09:35", "setup_from": "09:35", "place_by": "12:00", "expire_bars": 4,
        "stop_min_pct": 0.0007, "stop_max_pct": 0.0021, "t1_r": 1.0, "t1_share": 0.5, "t2_r": 2.2, "flat_at": "15:55",
        "max_trades": 3, "max_losses": 2, "risk": 0.005}
SPEC = {
    "batch": "batch77", "protocol": "v3.3", "desk": "day", "lab": "c4ddb74b2d", "rule": RULE,
    "books": {
        "tb_ict_qqq": {"symbol": "QQQ", "source": "minute archive bars/QQQ.parquet, session 1", "since": "2011-04-01",
                       "holdout_from": "2025-07-01", "score_from": "2011-07-01", "tick": 0.01, "cost": {"bps_side": 1.0}},
        "tb_ict_nq": {"symbol": "NQ", "source": "Databento OHLCV-1m csv.gz under the futures root, front month by globex-day volume",
                      "since": "2020-01-02", "holdout_from": "2026-04-01", "never_from": "2026-10-23", "score_from": "2020-01-06",
                      "tick": 0.25, "cost": {"pts_side": 1.0}, "multiplier_usd": 20.0, "asset": "futures", "hold_style": "intraday"},
    },
    "report_only": {"qqq_bps_table": [1.0, 2.0, 3.0]}, "min_days": 200, "pts_goal": 30.0,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 415, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
MIN = lambda hhmm: int(hhmm[:2]) * 60 + int(hhmm[3:])  # noqa: E731
OPEN, CLOSE = 570, 960


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 77 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


# ---------------------------------------------------------------- bars

def bars_from_minutes(days: dict, k: int) -> dict:
    """days: {day: (mm, o, h, l, c)} regular-hours minutes -> continuous k-minute bar arrays (day, start, o, h, l, c)."""
    out = {x: [] for x in ("day", "start", "o", "h", "l", "c")}
    for d in sorted(days):
        mm, o, h, l_, c = days[d]
        keep = (mm >= OPEN) & (mm < CLOSE)
        if not keep.any():
            continue
        mm, o, h, l_, c = mm[keep], o[keep], h[keep], l_[keep], c[keep]
        b = (mm - OPEN) // k
        for v in np.unique(b):
            s = b == v
            out["day"].append(d)
            out["start"].append(OPEN + int(v) * k)
            out["o"].append(o[s][0])
            out["h"].append(h[s].max())
            out["l"].append(l_[s].min())
            out["c"].append(c[s][-1])
    return {k_: (np.array(v) if k_ != "day" else v) for k_, v in out.items()}


def swing_flags(h: np.ndarray, l_: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    m = len(h)
    sh, sl = np.zeros(m, bool), np.zeros(m, bool)
    for i in range(n, m - n):
        wh, wl = h[i - n:i + n + 1], l_[i - n:i + n + 1]
        sh[i] = h[i] == wh.max() and h[i] > h[i - n:i].max()
        sl[i] = l_[i] == wl.min() and l_[i] < l_[i - n:i].min()
    return sh, sl


def bias_by_day(b: dict, n: int) -> dict:
    """{day: state after the last bar of the PREVIOUS session} (+1 up, -1 down, 0 none)."""
    sh, sl = swing_flags(b["h"], b["l"], n)
    cur_h = cur_l = None
    state, out, prev_day = 0, {}, None
    for j in range(len(b["c"])):
        d = b["day"][j]
        if d != prev_day:
            out[d] = state
            prev_day = d
        if cur_h is not None and b["c"][j] > cur_h:
            state, cur_h = 1, None
        elif cur_l is not None and b["c"][j] < cur_l:
            state, cur_l = -1, None
        i = j - n                                   # swing at i is confirmed by this close
        if i >= 0 and sh[i]:
            cur_h = b["h"][i]
        if i >= 0 and sl[i]:
            cur_l = b["l"][i]
    return out


# ---------------------------------------------------------------- the rule

def run_rule(days: dict, tick: float, cost_side_frac, rule: dict = RULE) -> list[dict]:
    """cost_side_frac(price) -> cost of one side as a fraction of notional. Returns one record per filled trade."""
    n = rule["swing_n"]
    b5 = bars_from_minutes(days, 5)
    bias = {tf: bias_by_day(bars_from_minutes(days, tf), n) for tf in rule["bias_tfs"]}
    sh, sl = swing_flags(b5["h"], b5["l"], n)
    H, L, C, O, S, D = b5["h"], b5["l"], b5["c"], b5["o"], b5["start"], b5["day"]
    t_setup, t_place, t_flat = MIN(rule["setup_from"]), MIN(rule["place_by"]), MIN(rule["flat_at"])
    cur_h = cur_l = None            # latest confirmed, unbroken swing levels (for breaks)
    last_h = last_l = None          # latest confirmed swing levels (for stops)
    brk = {}                        # bar index -> (side, stop level) for break bars
    trades, pend, pos = [], None, None
    day, n_tr, n_loss = None, 0, 0
    rnd = lambda x: round(round(x / tick) * tick, 10)  # noqa: E731

    def close_pos(p, j):
        net_r = p["gross_r"] - p["cost_r"]
        rec = {"day": p["day"], "side": p["side"], "entry": p["entry"], "stop": p["stop0"], "risk_pts": p["R"],
               "stop_pct": p["R"] / p["entry"], "notional": rule["risk"] * p["entry"] / p["R"], "gross_r": p["gross_r"],
               "cost_r": p["cost_r"], "gross": rule["risk"] * p["gross_r"], "cost": rule["risk"] * p["cost_r"],
               "pts_gross": p["gross_r"] * p["R"], "pts_cost": p["cost_r"] * p["R"], "exit": p["how"],
               "hold_min": int(S[j] + 5 - p["t_in"]) if p["how"] != "flat" else int(S[j] - p["t_in"])}
        trades.append(rec)
        return net_r

    for j in range(len(C)):
        if D[j] != day:
            day, n_tr, n_loss, pend = D[j], 0, 0, None
            agree = all(bias[tf].get(day, 0) == bias[rule["bias_tfs"][0]].get(day, 0) for tf in rule["bias_tfs"])
            day_bias = bias[rule["bias_tfs"][0]].get(day, 0) if agree else 0
        # 1) open position: exits on this bar
        if pos is not None:
            s, e, R = pos["side"], pos["entry"], pos["R"]
            if S[j] >= t_flat:
                px = O[j]
                pos["gross_r"] += pos["left"] * s * (px - e) / R
                pos["cost_r"] += pos["left"] * pos["cside"] / R
                pos["how"] = "flat" if pos["how"] is None else pos["how"] + "+flat"
                net = close_pos(pos, j)
                n_loss += net < 0
                pos = None
            else:
                adverse = L[j] if s > 0 else H[j]
                fav = H[j] if s > 0 else L[j]
                stop = pos["stop"]
                hit_stop = (adverse <= stop) if s > 0 else (adverse >= stop)
                if hit_stop:
                    px = (min(O[j], stop) if s > 0 else max(O[j], stop))
                    pos["gross_r"] += pos["left"] * s * (px - e) / R
                    pos["cost_r"] += pos["left"] * pos["cside"] / R
                    pos["how"] = ("stop" if pos["stage"] == 0 else "t1+be") if pos["how"] is None else pos["how"]
                    if pos["stage"] == 1:
                        pos["how"] = "t1+be"
                    net = close_pos(pos, j)
                    n_loss += net < 0
                    pos = None
                elif not pos["fill_bar"] == j:
                    t1, t2 = pos["t1"], pos["t2"]
                    through = lambda t: (fav >= t + tick) if s > 0 else (fav <= t - tick)  # noqa: E731
                    if pos["stage"] == 0 and through(t1):
                        sh_ = rule["t1_share"]
                        pos["gross_r"] += sh_ * s * (t1 - e) / R
                        pos["cost_r"] += sh_ * pos["cside"] / R
                        pos["left"], pos["stage"], pos["stop"] = 1 - sh_, 1, e
                    if pos["stage"] == 1 and through(t2):
                        pos["gross_r"] += pos["left"] * s * (t2 - e) / R
                        pos["cost_r"] += pos["left"] * pos["cside"] / R
                        pos["how"] = "t1+t2"
                        net = close_pos(pos, j)
                        n_loss += net < 0
                        pos = None
        # 2) pending limit: fill or expire
        if pend is not None and pos is None:
            if j > pend["expires"]:
                pend = None
            else:
                s, lim = pend["side"], pend["limit"]
                if (L[j] <= lim - tick) if s > 0 else (H[j] >= lim + tick):
                    R = abs(lim - pend["stop"])
                    cs = cost_side_frac(lim) * lim
                    pos = {"day": D[j], "side": s, "entry": lim, "stop": pend["stop"], "stop0": pend["stop"], "R": R, "stage": 0, "left": 1.0,
                           "t1": rnd(lim + s * rule["t1_r"] * R), "t2": rnd(lim + s * rule["t2_r"] * R), "gross_r": 0.0, "cost_r": cs / R,
                           "cside": cs, "how": None, "fill_bar": j, "t_in": int(S[j])}
                    pend = None
                    n_tr += 1
                    stop = pos["stop"]
                    if (L[j] <= stop) if s > 0 else (H[j] >= stop):      # fill bar: stop only
                        pos["gross_r"] += s * (stop - lim) / R
                        pos["cost_r"] += cs / R
                        pos["how"] = "stop"
                        net = close_pos(pos, j)
                        n_loss += net < 0
                        pos = None
        # 3) this bar's close: breaks, then setups from the previous bar's break, then swing confirmations
        side_now = 0
        if cur_h is not None and C[j] > cur_h:
            side_now, cur_h = 1, None
        elif cur_l is not None and C[j] < cur_l:
            side_now, cur_l = -1, None
        if side_now:
            brk[j] = (side_now, last_l if side_now > 0 else last_h)
        k = j - 1
        if k >= 0 and k in brk and D[k] == D[j] and S[k] >= t_setup and S[j] + 5 <= t_place:
            s, ref = brk.pop(k)
            gap = (L[j] > H[k - 1]) if s > 0 else (H[j] < L[k - 1])
            if (gap and D[k - 1] == D[j] and ref is not None and pos is None and pend is None and day_bias == s
                    and n_tr < rule["max_trades"] and n_loss < rule["max_losses"]):
                lim = rnd((L[j] + H[k - 1]) / 2 if s > 0 else (H[j] + L[k - 1]) / 2)
                stp = rnd(ref - tick if s > 0 else ref + tick)
                dist = (lim - stp) * s
                if dist > 0 and rule["stop_min_pct"] <= dist / lim <= rule["stop_max_pct"]:
                    pend = {"side": s, "limit": lim, "stop": stp, "expires": j + rule["expire_bars"]}
        brk.pop(k, None)
        i = j - n
        if i >= 0 and sh[i]:
            cur_h = last_h = H[i]
        if i >= 0 and sl[i]:
            cur_l = last_l = L[i]
    return trades


def daily_series(trades: list[dict], idx: pd.DatetimeIndex, mult: float = 1.0) -> tuple[pd.Series, pd.Series]:
    g, c = pd.Series(0.0, idx), pd.Series(0.0, idx)
    if trades:
        t = pd.DataFrame(trades)
        g = g.add(t.groupby("day")["gross"].sum().reindex(idx).fillna(0.0), fill_value=0.0)
        c = c.add((t.groupby("day")["cost"].sum() * mult).reindex(idx).fillna(0.0), fill_value=0.0)
    return g, c


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def trade_stats(trades: list[dict], futures: bool) -> dict:
    if not trades:
        return {"trades": 0, "days_traded": 0}
    t = pd.DataFrame(trades)
    net = t["gross_r"] - t["cost_r"]
    w, l_ = net[net > 0].sum(), -net[net < 0].sum()
    out = {"trades": int(len(t)), "days_traded": int(t["day"].nunique()), "win_rate": round(float((net > 0).mean()), 3),
           "avg_r_gross": round(float(t["gross_r"].mean()), 3), "avg_r_net": round(float(net.mean()), 3),
           "pf_per_trade": round(float(w / l_), 3) if l_ > 0 else None, "avg_hold_min": round(float(t["hold_min"].mean()), 1),
           "long_share": round(float((t["side"] > 0).mean()), 3), "median_stop_pct": round(float(t["stop_pct"].median()), 5),
           "median_notional": round(float(t["notional"].median()), 2), "max_notional": round(float(t["notional"].max()), 2),
           "trades_per_year": round(float(len(t) / max(t["day"].dt.year.nunique(), 1)), 1),
           "exits": {k: int(v) for k, v in t["exit"].value_counts().items()},
           "by_year_avg_r_net": {int(y): round(float((x["gross_r"] - x["cost_r"]).mean()), 3) for y, x in t.groupby(t["day"].dt.year)},
           "by_year_trades": {int(y): int(len(x)) for y, x in t.groupby(t["day"].dt.year)}}
    if futures:
        out.update({"median_stop_pts": round(float(t["risk_pts"].median()), 2), "nq_pts_per_contract_gross": round(float(t["pts_gross"].mean()), 2),
                    "nq_pts_per_contract_net": round(float((t["pts_gross"] - t["pts_cost"]).mean()), 2)})
        out["goal_30pts"] = bool(out["nq_pts_per_contract_net"] >= SPEC["pts_goal"])
    return out


# ---------------------------------------------------------------- data

def qqq_days(src: Path, p: dict) -> tuple[dict, dict]:
    import level_reject_batch44 as B44
    df = B44.load_minutes(src, p["since"], p["holdout_from"])
    bc = B44.bar_check(df)
    frames = B44.day_frames(df)
    out = {}
    for d, g in frames.items():
        mm = (g.index.hour * 60 + g.index.minute).values
        out[d] = (mm, g["open"].values.astype(float), g["high"].values.astype(float), g["low"].values.astype(float), g["close"].values.astype(float))
    return out, bc


def nq_days(root: Path, p: dict) -> dict:
    import fut_hours_batch50 as H
    import fut_search_batch48 as F
    st, cut = pd.Timestamp(p["since"]), pd.Timestamp(p["holdout_from"])
    arr = H.day_arrays(F.load_fut(root, "NQ", p["since"], p["holdout_from"]))
    out = {}
    for d, a in arr.items():
        if not (st <= d < cut):
            continue
        k = (a["mm"] >= OPEN) & (a["mm"] < CLOSE)
        if k.sum() >= 200:
            out[d] = (a["mm"][k], a["o"][k], a["h"][k], a["l"][k], a["c"][k])
    return out


def cost_fn(p: dict, mult: float = 1.0):
    c = p["cost"]
    if "bps_side" in c:
        return lambda px: c["bps_side"] * 1e-4 * mult
    return lambda px: c["pts_side"] * mult / px


# ---------------------------------------------------------------- fetch / run

def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/tb_ict_batch77.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    import fut_search_batch48 as F
    import level_reject_batch44 as B44
    pq, pn = SPEC["books"]["tb_ict_qqq"], SPEC["books"]["tb_ict_nq"]
    src = B44.minute_root() / "bars" / "QQQ.parquet"
    root = F.fut_root()
    if argv[0] == "fetch":                                   # no network: check both inputs and print coverage
        if not src.exists():
            sys.exit(f"{src} not found: set ABG_MINUTE_ROOT")
        q, bc = qqq_days(src, pq)
        nq = nq_days(root, pn)
        print(json.dumps({"QQQ": {"sessions": len(q), "first": str(min(q).date()), "last": str(max(q).date()), **bc},
                          "NQ": {"sessions": len(nq), "first": str(min(nq).date()), "last": str(max(nq).date())}}))
        return
    sys.path.insert(0, str(ROOT))
    import cost_stress as CS
    import edge_stats as ES
    import fut_hours_batch50 as H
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
        sys.exit(f"not registered: write 'Batch 77 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch77", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch77.json"
    if res_file.exists():
        sys.exit("batch 77 already ran; a rerun would be a new trial. Register a new batch instead")
    if not src.exists():
        sys.exit(f"{src} not found: set ABG_MINUTE_ROOT")
    files = sorted(root.glob("NQ_*.csv.gz"))
    prov = RG.provenance(Path(__file__), [src] + files + [data / "research" / "dtb3.csv"], base=Path("~").expanduser())
    q, bc = qqq_days(src, pq)
    print("BARS QQQ " + json.dumps(bc))
    if bc["share_under_200"] > 0.02:
        sys.exit(f"QQQ minute file has {bc['under_200']} sessions under 200 bars: not run, no trial counted")
    nq = nq_days(root, pn)
    print("BARS NQ " + json.dumps({"sessions": len(nq), "last": str(max(nq).date())}))
    if len(nq) < 1500 or max(nq) < pd.Timestamp("2026-03-25"):
        sys.exit(f"only {len(nq)} NQ sessions: not run, nothing recorded")
    store = BarStore.from_settings(s)
    spy_all = store.frame("SPY")["close"].sort_index()
    rf_all = tbill(data / "research" / "dtb3.csv")
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    res = {"batch": SPEC["batch"], "desk": "day", "lab": SPEC["lab"], "fingerprint": fingerprint(), "trials_after": n_tr, "ledger_t_bar": bar,
           "bar_check": bc, "nq_sessions": len(nq), "results": {}, "trade_stats": {}, "regimes": {}, "yearly": {}, "report": {}, "provenance": prov}
    days_by = {"tb_ict_qqq": q, "tb_ict_nq": nq}
    for name in NAMES:
        p = SPEC["books"][name]
        st, cut, sf = pd.Timestamp(p["since"]), pd.Timestamp(p["holdout_from"]), pd.Timestamp(p["score_from"])
        spy = spy_all[spy_all.index < cut]
        idx = spy.index[spy.index >= st]
        spy_ret = spy.pct_change(fill_method=None).reindex(idx)
        rf = rf_all.reindex(idx).ffill().fillna(0.0) / 252
        trades = run_rule(days_by[name], p["tick"], cost_fn(p))
        print(f"PROGRESS {NAMES.index(name) + 1}/{len(NAMES)} {name} trades {len(trades)}")
        g, c = daily_series(trades, idx)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ts_ = trade_stats(trades, "asset" in p)
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, qd = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "last": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"),
                   "alpha_t": a.get("alpha_t"), "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": qd.get("dsr"),
                   "sharpe_before_costs": _sharpe(g[g.index >= sf])})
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
        if p.get("asset") == "futures":
            bh_raw = H.buy_hold(H.load_all(root, p["since"], p["holdout_from"]), idx)
            bhs = F.simple_stats((rf + bh_raw.fillna(0.0))[idx >= sf], rf)
            res["results"]["nq_buy_hold"] = {**bhs, "reference": True}
            pts, mult = ts_.get("nq_pts_per_contract_net"), p["multiplier_usd"]
            sc["asset"] = "futures"
            sc["futures"] = {"instrument": "NQ (E-mini Nasdaq-100), front month", "contract_multiplier_usd": mult, "points_per_trade": pts,
                             "usd_per_contract_per_trade": None if pts is None else round(pts * mult, 2),
                             "cost_per_contract_usd": 2 * p["cost"]["pts_side"] * mult, "trades": ts_.get("trades"), "sessions": len(nq),
                             "win_rate": ts_.get("win_rate"), "pf_per_trade": ts_.get("pf_per_trade"), "benchmark": "NQ buy and hold",
                             "benchmark_sharpe": bhs["sharpe"], "benchmark_cagr": bhs["cagr"], "hold_style": p["hold_style"],
                             "avg_hold_min": ts_.get("avg_hold_min"), "pts_goal": SPEC["pts_goal"], "goal_30pts": ts_.get("goal_30pts"),
                             "points_per_trade_gross": ts_.get("nq_pts_per_contract_gross")}
        else:
            tab = {}
            for bps in SPEC["report_only"]["qqq_bps_table"]:
                g2, c2 = daily_series(run_rule(q, p["tick"], cost_fn(p, bps / p["cost"]["bps_side"])), idx)
                x = (rf + g2 - c2)[idx >= sf]
                tab[f"{bps:g}bp"] = {"sharpe_full": _sharpe(x - rf.reindex(x.index)), "sharpe_2020on": _sharpe((x - rf.reindex(x.index))[x.index >= pd.Timestamp("2020-01-01")])}
            res["report"]["qqq_cost_table"] = tab
        res["results"][name], res["trade_stats"][name] = sc, ts_
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        book.dropna().rename("ret").to_csv(folder / f"batch77_{name}.csv", header=True)
        res["results"][f"spy_same_days_{name}"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch77", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file, note="docs/29 batch 77: TB-ICT continuation rule on QQQ and NQ (lab c4ddb74b2d)")
    print(json.dumps({k: res[k] for k in ("trials_after", "ledger_t_bar", "nq_sessions")}))
    keys = ("from", "last", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "spy_pf_monthly_recent", "pf_daily_recent", "recent_max_dd", "full_wf_sharpe", "full_max_dd", "crash_dd", "alpha_pa", "beta", "alpha_t",
            "sharpe_diff_t", "dsr", "sharpe_before_costs", "checks", "v32_significant", "tier_v33", "near_stretch", "min_events_ok", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
    print("REPORT " + json.dumps(res["report"], default=str))
    for name in [k for k in res["results"] if res["results"][k].get("reference")]:
        print("REFERENCE " + name + " " + json.dumps(res["results"][name], default=str))
    for name, y in res["yearly"].items():
        print("YEARLY " + name + " " + json.dumps(y))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake(seed: int, ndays: int, trend: bool) -> dict:
    """Random-walk regular-hours minutes; with trend=True each 20-day block drifts one way (planted continuation)."""
    rng = np.random.default_rng(seed)
    out, px = {}, 400.0
    mm = np.arange(OPEN, CLOSE)
    for i, d in enumerate(pd.bdate_range("2015-01-05", periods=ndays)):
        drift = (0.00004 * (1 if (i // 20) % 2 == 0 else -1)) if trend else 0.0
        o = np.empty(len(mm))
        c = np.empty(len(mm))
        for m in range(len(mm)):
            o[m] = px
            px = px * (1 + rng.normal(drift, 0.00025))
            c[m] = px
        h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 1e-4, len(mm))))
        l_ = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 1e-4, len(mm))))
        out[d] = (mm, o, h, l_, c)
    return out


def selftest() -> None:
    out = {}
    for trend in (False, True):
        days = _fake(5, 1500, trend)
        idx = pd.DatetimeIndex(sorted(days))
        tr = run_rule(days, 0.01, lambda px: 1e-4)
        g, c = daily_series(tr, idx)
        st_ = trade_stats(tr, False)
        out[f"trend_{trend}"] = {"gross_sharpe": _sharpe(g), "net_sharpe": _sharpe(g - c),
                                 **{k: st_.get(k) for k in ("trades", "win_rate", "avg_r_gross", "avg_r_net", "pf_per_trade", "avg_hold_min", "exits", "long_share")}}
        if tr:
            t = pd.DataFrame(tr)
            assert (t.groupby("day").size() <= RULE["max_trades"]).all(), "day cap broken"
            assert t["stop_pct"].between(RULE["stop_min_pct"] - 1e-9, RULE["stop_max_pct"] + 1e-9).all(), "stop band broken"
            assert (t["gross_r"] >= -1.0 - 0.6).all(), "loss beyond the stop by more than a gap"
            cap = RULE["t1_share"] * RULE["t1_r"] + (1 - RULE["t1_share"]) * RULE["t2_r"] + 0.01 / t["risk_pts"]  # targets round to the tick
            assert (t["gross_r"] <= cap + 1e-9).all(), "win beyond the targets"
    print(json.dumps(out, indent=1))
    a, b = out["trend_False"], out["trend_True"]
    assert a["trades"] > 100, "too few trades on the random walk"
    assert abs(a["gross_sharpe"] or 0) < 1.5, "random walk shows an edge"
    assert (b["avg_r_gross"] or 0) > (a["avg_r_gross"] or 0), "planted trend not found"
    print("selftest ok")


if __name__ == "__main__":
    main()
