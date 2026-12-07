"""Batch 79 (docs/29, "Batch 79: rule fitted to the TB-ICT signal log (Lab request c4ddb74b2d)"), server runner,
protocol v3.3. Registered first. HINDSIGHT by construction: the rule is learned from a bot's posted signals.

Toluwani (Dec 7 2026, 5:07 PM ET): fit a strategy more closely to the TB-ICT trade logs, since those signals came from a
bot. His yes on the card (5:08 PM ET) opens DAISY's sealed futures exam window (2026-04-01 to 2026-10-22) for this fit,
so that window is spent for every futures rule from now on (forward paper becomes the futures exam). Nothing from
2026-10-23 on is loaded. Two counted trials.

  log          the signal log uploaded with the Lab request (read-only from the live uploads folder; never in git).
               Columns used: date, time, side, entry, stop, r, model. Only continuation-model rows (the model the bot
               still posts) dated 2026-05-04 to 2026-10-22. A row's time is the posting minute; its signal bar is the
               1-minute bar that starts one minute earlier (alignment is printed: our close there vs its posted entry).
  candidates   every 1-minute NQ bar starting 09:30-11:59 ET, once per side (long, short).
  features     (all from bars that have closed, signed by side so "up" means "with the trade"; vol unit = std of the
               last 60 one-minute log returns, sd60; day unit = 14-session mean regular-hours range / open, sig14)
               tod, ret1/sd60, ret5/(sd60*sqrt5), ret15, ret60 (same scaling), (close - session VWAP)/close/(sd60*sqrt30),
               (close/open 09:30 - 1)/sig14, (close/previous 15:59 close - 1)/sig14, pullback from the 15-minute extreme
               on the trade's side /(sd60*sqrt15), room to the prior day's high (long) or low (short) /sig14, room to
               the overnight (18:00-09:29) high or low /sig14, London read (London swept the Asia low: +1 for longs,
               swept the Asia high: -1; both or neither 0), 5-, 15- and 60-minute structure state (last body close
               beyond a confirmed 3-bar swing, regular hours), last bar's body / range, last body / 20-bar mean body,
               a 1-minute fair value gap the trade's way within the last 5 bars (0/1).
  model        L2 logistic regression (lambda 1.0 on standardised features, balanced classes, Newton steps), fitted on
               2026-05-04 to 2026-07-31; checked on 2026-08-01 to 2026-10-22 (report only: AUC, signals found within
               2 minutes). Minutes within 5 minutes of any posted signal (any model) are left out of the negatives.
                 tb_fit_all  positives = every continuation signal's bar and the bar before it.
                 tb_fit_won  positives = only continuation signals the bot scored as winners (r > 0), same bars.
  cutoff       on the fit months only: the score cutoff (200 quantiles of fit scores) whose count of new above-cutoff
               runs per day is closest to the bot's continuation signals per day. No return is used to pick it.
  trading      at a bar's close with score >= cutoff (higher-scoring side if both): entry at the next 1-second open
               (1-minute open when no 1-second file covers it). Stop 1 point beyond the nearest confirmed 1-minute swing
               (3 bars each side, last 60 bars) on the other side that is at least 20 points away; skip if none or if
               it is over 60 points. Half off at 1R, stop to the entry; the rest at 2R or the 15:58 open. One position
               at a time; at most 3 trades a day; no new trade after 3 losers or -120 points that day; no new trade
               the same way within 5 minutes of the last entry.
  fills        1-second bars inside the stored windows (09:30-11:30, 15:00-16:00), 1-minute bars elsewhere; a sub-bar
               touching stop and target counts as the stop; targets need a 1-tick trade-through; stops fill 1 tick
               worse (or at the open if it gaps through); the entry sub-bar is checked for the stop only.
  sizing/costs risk 0.5% of equity a trade (notional = 0.5% x entry / stop points); 1 NQ point a side; 2x, 3x shown.
  test         2020-01-06 to 2026-03-31 (the bot never traded then), scored v3.3; tier labelled hindsight.

Report only: alignment; check-month AUC and hit rates; the bot's own continuation entries replayed through these
exits on May-Oct 2026 (calibration of the exit engine against its posted R); both fitted rules traded on the check
months; feature weights; NQ buy and hold. Trials 2 (423 -> 425).

  cd ~/abg-next && .venv/bin/python scripts/tb_fit_batch79.py fetch | fingerprint | run
  python scripts/tb_fit_batch79.py selftest            # synthetic minutes, no data, no ledger
Writes research/books/batch79.json (books carry "asset": "futures") and batch79_<name>.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

DOC = ROOT / "docs" / "29-edge-search.md"
FEATURES = ["tod", "ret1", "ret5", "ret15", "ret60", "vwap", "open_pos", "prev_pos", "pullback15", "room_pd", "room_on",
            "london", "st5", "st15", "st60", "body_ratio", "body_rel", "fvg"]
SPEC = {
    "batch": "batch79", "protocol": "v3.3", "asset": "futures", "market": "NQ", "lab": "c4ddb74b2d", "hindsight": True,
    "log": {"sha16": "c67a5d99057d193d", "model": "CONT", "from": "2026-05-04", "to": "2026-10-22", "signal_bar_offset_min": -1},
    "fit": ["2026-05-04", "2026-07-31"], "check": ["2026-08-01", "2026-10-22"], "exam_opened": ["2026-04-01", "2026-10-22"],
    "never_from": "2026-10-23", "test": {"since": "2020-01-02", "until": "2026-04-01", "score_from": "2020-01-06"},
    "features": FEATURES, "swing_n": 3, "sd_window": 60, "sig_days": 14, "neg_gap_min": 5, "pos_bars": [-1, 0],
    "model": {"kind": "logistic L2", "lambda": 1.0, "balanced": True, "newton_steps": 25}, "cutoff_quantiles": 200,
    "books": {"tb_fit_all": {"positives": "all"}, "tb_fit_won": {"positives": "won"}},
    "entry_window": ["09:30", "11:59"], "trade": {"stop_min_pts": 20.0, "stop_max_pts": 60.0, "swing_lookback": 60, "stop_pad_pts": 1.0,
                                                  "t1_r": 1.0, "t1_share": 0.5, "t2_r": 2.0, "flat_at": "15:58", "max_trades": 3,
                                                  "max_losers": 3, "max_day_loss_pts": 120.0, "cooldown_min": 5, "risk": 0.005},
    "fills": {"1s_windows": {"am": ["09:30", 7200], "pm": ["15:00", 3600]}, "tick": 0.25, "stop_slip_ticks": 1, "target_through_ticks": 1},
    "cost_pts_side": 1.0, "multiplier_usd": 20.0, "hold_style": "intraday", "min_days": 200, "pts_goal": 30.0,
    "dsr_min": 0.95, "trial_sharpe_sd_pa": 0.219,
    "ledger": {"before": 423, "this_batch": 2, "alpha": 0.05},
}
NAMES = list(SPEC["books"])
TICK = SPEC["fills"]["tick"]
MIN = lambda hhmm: int(hhmm[:2]) * 60 + int(hhmm[3:])  # noqa: E731
OPEN, CLOSE = 570, 960


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 79 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def ledger_bar() -> float:
    lg = SPEC["ledger"]
    return NormalDist().inv_cdf(1 - lg["alpha"] / (2 * (lg["before"] + lg["this_batch"])))


def log_path() -> Path | None:
    env = os.environ.get("ABG_TB_LOG")
    if env:
        return Path(env).expanduser()
    fs = sorted(Path("~/abg-data/research_bot/lab_uploads").expanduser().glob(f"{SPEC['log']['sha16']}_*"))
    return fs[0] if fs else None


def roots_1s() -> list[Path]:
    return [Path(os.environ.get("ABG_FUTURES_1S_ROOT", "~/minute-data/futures_1s")).expanduser(),
            Path(os.environ.get("ABG_FUTURES_1S_EXAM", "~/minute-data/futures_1s_exam")).expanduser()]


# ---------------------------------------------------------------- the bot's log

def load_log(path: Path) -> pd.DataFrame:
    d = pd.read_csv(path, usecols=["date", "time", "side", "entry", "stop", "r", "model"])
    d["day"] = pd.to_datetime(d["date"])
    d["t"] = d["time"].map(MIN) + SPEC["log"]["signal_bar_offset_min"]
    d["s"] = np.where(d["side"].str.lower().str.startswith("l"), 1, -1)
    lg = SPEC["log"]
    return d[(d["day"] >= pd.Timestamp(lg["from"])) & (d["day"] <= pd.Timestamp(lg["to"]))].reset_index(drop=True)


# ---------------------------------------------------------------- per-day minute arrays and features

def struct_states(mm: np.ndarray, o, h, l_, c, k: int, n: int) -> np.ndarray:
    """State (+1/-1/0) after each k-minute bar (regular hours, bars anchored at 09:30), carried to every minute: the value
    at minute index i is the state after the last k-bar that ended at or before minute i's close."""
    keep = (mm >= OPEN) & (mm < CLOSE)
    out = np.zeros(len(mm))
    if keep.sum() < 2 * n + 1:
        return out
    idx = np.where(keep)[0]
    b = (mm[idx] - OPEN) // k
    ends, H, L, C = [], [], [], []
    for v in np.unique(b):
        s = idx[b == v]
        ends.append(s[-1]); H.append(h[s].max()); L.append(l_[s].min()); C.append(c[s][-1])
    H, L, C = np.array(H), np.array(L), np.array(C)
    st, cur_h, cur_l, states = 0, None, None, []
    for j in range(len(C)):
        if cur_h is not None and C[j] > cur_h:
            st, cur_h = 1, None
        elif cur_l is not None and C[j] < cur_l:
            st, cur_l = -1, None
        i = j - n
        if i >= n:
            if H[i] == H[i - n:i + n + 1].max() and H[i] > H[i - n:i].max():
                cur_h = H[i]
            if L[i] == L[i - n:i + n + 1].min() and L[i] < L[i - n:i].min():
                cur_l = L[i]
        states.append(st)
    for e, s_ in zip(ends, states):
        out[e:] = s_
    return out


def day_features(a: dict, prev: dict | None, sig14: float, carry: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Rows for minutes 09:30-11:59 x sides. Returns (X, minute, side) or None. carry holds yesterday's state arrays."""
    mm, o, h, l_, c, v = a["mm"], a["o"], a["h"], a["l"], a["c"], a["v"]
    rth = np.where((mm >= OPEN) & (mm < CLOSE))[0]
    if len(rth) < 200 or prev is None or not np.isfinite(sig14):
        return None
    i0 = rth[0]
    lr = np.r_[0.0, np.diff(np.log(c))]
    sd60 = pd.Series(lr).rolling(SPEC["sd_window"], min_periods=30).std().values
    tp = (h + l_ + c) / 3
    vv = np.where((mm >= OPEN), v, 0.0)
    vwap = np.cumsum(tp * vv) / np.maximum(np.cumsum(vv), 1e-9)
    open930, prev_close = o[i0], prev["close"]
    on = (mm < OPEN)
    on_h, on_l = (h[on].max(), l_[on].min()) if on.any() else (np.nan, np.nan)
    asia = (mm >= -360) & (mm < 180)
    lon = (mm >= 180) & (mm < 480)
    read = 0
    if asia.any() and lon.any():
        lo_sw, hi_sw = l_[lon].min() < l_[asia].min(), h[lon].max() > h[asia].max()
        read = 1 if (lo_sw and not hi_sw) else -1 if (hi_sw and not lo_sw) else 0
    hi15 = pd.Series(h).rolling(15, min_periods=1).max().values
    lo15 = pd.Series(l_).rolling(15, min_periods=1).min().values
    body = c - o
    rng = np.maximum(h - l_, 1e-9)
    mb20 = pd.Series(np.abs(body)).rolling(20, min_periods=5).mean().values
    sts = {k: struct_states(mm, o, h, l_, c, k, SPEC["swing_n"]) for k in (5, 15, 60)}
    # states carry over from earlier sessions until today's first change
    for k in sts:
        last = carry.get(k, 0)
        first_change = np.argmax(sts[k] != 0) if (sts[k] != 0).any() else len(sts[k])
        sts[k][:first_change] = last
        carry[k] = sts[k][-1]
    fvg_up = np.r_[False, False, l_[2:] > h[:-2]]
    fvg_dn = np.r_[False, False, h[2:] < l_[:-2]]
    fu = pd.Series(fvg_up.astype(float)).rolling(5, min_periods=1).max().values
    fd = pd.Series(fvg_dn.astype(float)).rolling(5, min_periods=1).max().values
    t0, t1 = MIN(SPEC["entry_window"][0]), MIN(SPEC["entry_window"][1])
    rows, mins, sides = [], [], []
    for i in rth:
        if not (t0 <= mm[i] <= t1) or i < 61 or not np.isfinite(sd60[i]) or sd60[i] <= 0:
            continue
        u = sd60[i]

        def ret(k):
            return (c[i] / c[i - k] - 1) / (u * math.sqrt(k))
        base = {"ret1": ret(1), "ret5": ret(5), "ret15": ret(15), "ret60": ret(60), "vwap": (c[i] - vwap[i]) / c[i] / (u * math.sqrt(30)),
                "open_pos": (c[i] / open930 - 1) / sig14, "prev_pos": (c[i] / prev_close - 1) / sig14}
        for s in (1, -1):
            f = {"tod": (mm[i] - OPEN) / 150.0, **{k: s * x for k, x in base.items()},
                 "pullback15": ((hi15[i] - c[i]) if s > 0 else (c[i] - lo15[i])) / c[i] / (u * math.sqrt(15)),
                 "room_pd": ((prev["high"] - c[i]) if s > 0 else (c[i] - prev["low"])) / c[i] / sig14,
                 "room_on": (((on_h - c[i]) if s > 0 else (c[i] - on_l)) / c[i] / sig14) if np.isfinite(on_h) else 0.0,
                 "london": s * read, "st5": s * sts[5][i], "st15": s * sts[15][i], "st60": s * sts[60][i],
                 "body_ratio": s * body[i] / rng[i], "body_rel": (abs(body[i]) / mb20[i]) if mb20[i] > 0 else 0.0,
                 "fvg": fu[i] if s > 0 else fd[i]}
            rows.append([f[k] for k in FEATURES])
            mins.append(mm[i])
            sides.append(s)
    if not rows:
        return None
    X = np.nan_to_num(np.array(rows, float), nan=0.0, posinf=0.0, neginf=0.0)
    return np.clip(X, -20, 20), np.array(mins), np.array(sides)


def build_rows(days: dict, lo: pd.Timestamp, hi: pd.Timestamp) -> pd.DataFrame:
    """Feature rows for every day in [lo, hi). Needs earlier days for prev/sig14 (pass a dict that starts earlier)."""
    keys = sorted(days)
    rngs, carry, out = [], {}, []
    prev = None
    for d in keys:
        a = days[d]
        rth = (a["mm"] >= OPEN) & (a["mm"] < CLOSE)
        sig14 = float(np.mean(rngs[-SPEC["sig_days"]:])) if len(rngs) >= 5 else float("nan")
        res = day_features(a, prev, sig14, carry) if lo <= d < hi else None
        if lo <= d < hi:
            pass
        else:                                                   # keep structure states warm on earlier days
            for k in (5, 15, 60):
                s_ = struct_states(a["mm"], a["o"], a["h"], a["l"], a["c"], k, SPEC["swing_n"])
                if (s_ != 0).any():
                    carry[k] = s_[-1]
        if res is not None:
            X, mins, sides = res
            df = pd.DataFrame(X, columns=FEATURES)
            df["day"], df["m"], df["s"] = d, mins, sides
            out.append(df)
        if rth.sum() >= 200:
            o930 = a["o"][rth][0]
            rngs.append((a["h"][rth].max() - a["l"][rth].min()) / o930)
            prev = {"high": a["h"][rth].max(), "low": a["l"][rth].min(), "close": a["c"][rth][-1]}
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=FEATURES + ["day", "m", "s"])


# ---------------------------------------------------------------- model

def fit_logistic(X: np.ndarray, y: np.ndarray, lam: float, steps: int) -> dict:
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1.0
    Z = np.c_[np.ones(len(X)), (X - mu) / sd]
    w_pos = 0.5 / max(y.mean(), 1e-9)
    w_neg = 0.5 / max(1 - y.mean(), 1e-9)
    sw = np.where(y > 0, w_pos, w_neg)
    b = np.zeros(Z.shape[1])
    R = lam * np.eye(Z.shape[1])
    R[0, 0] = 0.0
    for _ in range(steps):
        p = 1 / (1 + np.exp(-np.clip(Z @ b, -30, 30)))
        g = Z.T @ (sw * (p - y)) + R @ b
        Hs = (Z * (sw * p * (1 - p))[:, None]).T @ Z + R
        step = np.linalg.solve(Hs, g)
        b -= step
        if np.abs(step).max() < 1e-8:
            break
    return {"b": b, "mu": mu, "sd": sd}


def score(model: dict, X: np.ndarray) -> np.ndarray:
    Z = np.c_[np.ones(len(X)), (X - model["mu"]) / model["sd"]]
    return 1 / (1 + np.exp(-np.clip(Z @ model["b"], -30, 30)))


def auc(p: np.ndarray, y: np.ndarray) -> float | None:
    pos, neg = p[y > 0], p[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return None
    r = pd.Series(np.r_[pos, neg]).rank().values
    return round(float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))), 4)


def label(rows: pd.DataFrame, log: pd.DataFrame, which: str) -> tuple[np.ndarray, np.ndarray]:
    """(y, keep): y=1 on positive bars; keep drops negatives within neg_gap_min of any posted signal (same day)."""
    y = np.zeros(len(rows))
    near = np.zeros(len(rows), bool)
    key = rows["day"].values
    for _, r in log.iterrows():
        same = key == np.datetime64(r["day"])
        near |= same & (np.abs(rows["m"].values - r["t"]) <= SPEC["neg_gap_min"])
        if r["model"] != SPEC["log"]["model"] or (which == "won" and not r["r"] > 0):
            continue
        for off in SPEC["pos_bars"]:
            y[same & (rows["m"].values == r["t"] + off) & (rows["s"].values == r["s"])] = 1
    keep = (y > 0) | ~near
    return y, keep


def runs_per_day(rows: pd.DataFrame, p: np.ndarray, cut: float) -> float:
    on = p >= cut
    df = pd.DataFrame({"day": rows["day"].values, "m": rows["m"].values, "s": rows["s"].values, "on": on}).sort_values(["day", "s", "m"])
    prev_on = df.groupby(["day", "s"])["on"].shift(1, fill_value=False)
    new = df["on"] & ~prev_on
    return float(new.sum() / max(df["day"].nunique(), 1))


def pick_cutoff(rows: pd.DataFrame, p: np.ndarray, target: float) -> float:
    qs = np.quantile(p, np.linspace(0.5, 0.9995, SPEC["cutoff_quantiles"]))
    best = min(qs, key=lambda q: abs(runs_per_day(rows, p, q) - target))
    return float(best)


# ---------------------------------------------------------------- fills and trades

def sub_bars(a: dict, day: pd.Timestamp, w1s: dict) -> dict:
    """Regular-hours timeline: 1-second bars where a stored window covers the minute, else the 1-minute bar.
    Keys: t (seconds from midnight at the sub-bar start), o, h, l, c, and minute index map."""
    mm = a["mm"]
    rth = np.where((mm >= OPEN) & (mm < CLOSE))[0]
    T, O, H, L, C = [], [], [], [], []
    cover = {}
    for tag, (start, n) in SPEC["fills"]["1s_windows"].items():
        x = w1s.get((day, tag))
        if x is not None:
            cover[tag] = (MIN(start) * 60, n, x)
    for i in rth:
        t = int(mm[i]) * 60
        hit = None
        for s0, n, x in cover.values():
            if s0 <= t < s0 + n and t + 60 <= s0 + n:
                hit = (t - s0, x)
        if hit:
            k, x = hit
            T.extend(range(t, t + 60)); O.extend(x["o"][k:k + 60]); H.extend(x["h"][k:k + 60]); L.extend(x["l"][k:k + 60]); C.extend(x["c"][k:k + 60])
        else:
            T.append(t); O.append(a["o"][i]); H.append(a["h"][i]); L.append(a["l"][i]); C.append(a["c"][i])
    return {"t": np.array(T), "o": np.array(O, float), "h": np.array(H, float), "l": np.array(L, float), "c": np.array(C, float)}


def swing_stop(a: dict, i: int, side: int, entry: float) -> float | None:
    p = SPEC["trade"]
    n = SPEC["swing_n"]
    h, l_ = a["h"], a["l"]
    for j in range(i - n, max(i - p["swing_lookback"], n) - 1, -1):     # confirmed: j + n <= i
        if side > 0 and l_[j] == l_[j - n:j + n + 1].min() and entry - l_[j] >= p["stop_min_pts"]:
            return l_[j] - p["stop_pad_pts"]
        if side < 0 and h[j] == h[j - n:j + n + 1].max() and h[j] - entry >= p["stop_min_pts"]:
            return h[j] + p["stop_pad_pts"]
    return None


def manage(sb: dict, k0: int, side: int, entry: float, stop: float) -> tuple[float, str, int]:
    """From sub-bar k0 (the entry sub-bar). Returns (gross R, exit kind, last sub-bar index)."""
    p = SPEC["trade"]
    R = abs(entry - stop)
    t1, t2 = entry + side * p["t1_r"] * R, entry + side * p["t2_r"] * R
    flat = MIN(p["flat_at"]) * 60
    left, got, stage, stp = 1.0, 0.0, 0, stop
    slip = SPEC["fills"]["stop_slip_ticks"] * TICK
    thr = SPEC["fills"]["target_through_ticks"] * TICK
    for k in range(k0, len(sb["t"])):
        if sb["t"][k] >= flat:
            return got + left * side * (sb["o"][k] - entry) / R, ("flat" if stage == 0 else "t1+flat"), k
        lo, hi, op = sb["l"][k], sb["h"][k], sb["o"][k]
        hit = (lo <= stp) if side > 0 else (hi >= stp)
        if hit:
            gap = (op < stp) if side > 0 else (op > stp)
            px = op if (gap and k > k0) else stp - side * slip
            return got + left * side * (px - entry) / R, ("stop" if stage == 0 else "t1+be"), k
        if k == k0:
            continue
        thru = (lambda t: hi >= t + thr) if side > 0 else (lambda t: lo <= t - thr)
        if stage == 0 and thru(t1):
            got += p["t1_share"] * side * (t1 - entry) / R
            left, stage, stp = 1 - p["t1_share"], 1, entry
        if stage == 1 and thru(t2):
            return got + left * side * (t2 - entry) / R, "t1+t2", k
    k = len(sb["t"]) - 1
    return got + left * side * (sb["c"][k] - entry) / R, "end", k


def trade_day(a: dict, day: pd.Timestamp, sb: dict, sigs: list[tuple], rules: bool = True) -> list[dict]:
    """sigs: (minute, side) in time order, already filtered by the model. Applies the day rules (rules=False: every
    signal is taken on its own, for the calibration replay of the bot's entries)."""
    p = SPEC["trade"]
    mm = a["mm"]
    out, busy_until, losers, day_pts, last_entry = [], -1, 0, 0.0, {1: -99, -1: -99}
    for m, s in sigs:
        if rules and (len(out) >= p["max_trades"] or losers >= p["max_losers"] or day_pts <= -p["max_day_loss_pts"]):
            break
        t_close = (m + 1) * 60
        if rules and (t_close <= busy_until or m - last_entry[s] < p["cooldown_min"]):
            continue
        k0 = int(np.searchsorted(sb["t"], t_close))
        if k0 >= len(sb["t"]):
            continue
        i = int(np.searchsorted(mm, m))
        if i >= len(mm) or mm[i] != m:
            continue
        entry = float(sb["o"][k0])
        stop = swing_stop(a, i, s, entry)
        if stop is None or abs(entry - stop) > p["stop_max_pts"]:
            continue
        R = abs(entry - stop)
        g_r, kind, k_end = manage(sb, k0, s, entry, stop)
        cost_r = 2 * SPEC["cost_pts_side"] / R
        pts = g_r * R
        out.append({"day": day, "m": int(m), "side": s, "entry": entry, "stop_pts": R, "gross_r": g_r, "cost_r": cost_r,
                    "pts_gross": pts, "pts_cost": 2 * SPEC["cost_pts_side"], "gross": p["risk"] * g_r, "cost": p["risk"] * cost_r,
                    "exit": kind, "hold_min": round((sb["t"][k_end] - t_close) / 60, 1), "notional": p["risk"] * entry / R})
        busy_until = int(sb["t"][k_end])
        last_entry[s] = m
        losers += (g_r - cost_r) < 0
        day_pts += pts - 2 * SPEC["cost_pts_side"]
    return out


def signals_from(rows: pd.DataFrame, p: np.ndarray, cut: float) -> dict:
    df = pd.DataFrame({"day": rows["day"].values, "m": rows["m"].values, "s": rows["s"].values, "p": p})
    df = df[df["p"] >= cut].sort_values(["day", "m", "p"], ascending=[True, True, False]).drop_duplicates(["day", "m"])
    return {d: list(zip(g["m"].astype(int), g["s"].astype(int))) for d, g in df.groupby("day")}


def run_trades(days: dict, sigs: dict, w1s: dict, rules: bool = True) -> list[dict]:
    out = []
    for d, ss in sigs.items():
        if d in days:
            out += trade_day(days[d], d, sub_bars(days[d], d, w1s), ss, rules)
    return out


def trade_stats(t: list[dict]) -> dict:
    if not t:
        return {"trades": 0, "days_traded": 0}
    x = pd.DataFrame(t)
    net = x["gross_r"] - x["cost_r"]
    w, l_ = net[net > 0].sum(), -net[net < 0].sum()
    netp = x["pts_gross"] - x["pts_cost"]
    return {"trades": int(len(x)), "days_traded": int(x["day"].nunique()), "win_rate": round(float((net > 0).mean()), 3),
            "avg_r_gross": round(float(x["gross_r"].mean()), 3), "avg_r_net": round(float(net.mean()), 3),
            "pf_per_trade": round(float(w / l_), 3) if l_ > 0 else None, "avg_hold_min": round(float(x["hold_min"].mean()), 1),
            "long_share": round(float((x["side"] > 0).mean()), 3), "median_stop_pts": round(float(x["stop_pts"].median()), 2),
            "nq_pts_per_contract_gross": round(float(x["pts_gross"].mean()), 2), "nq_pts_per_contract_net": round(float(netp.mean()), 2),
            "goal_30pts": bool(netp.mean() >= SPEC["pts_goal"]), "trades_per_year": round(float(len(x) / max(x["day"].dt.year.nunique(), 1)), 1),
            "exits": {k: int(v) for k, v in x["exit"].value_counts().items()},
            "by_year_avg_r_net": {int(y): round(float((g["gross_r"] - g["cost_r"]).mean()), 3) for y, g in x.groupby(x["day"].dt.year)},
            "by_year_trades": {int(y): int(len(g)) for y, g in x.groupby(x["day"].dt.year)}}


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


# ---------------------------------------------------------------- data

def load_days(root: Path, since: str, until: str) -> dict:
    import fut_hours_batch50 as H
    import fut_search_batch48 as F
    end = min(pd.Timestamp(until), pd.Timestamp(SPEC["never_from"]))
    arr = H.day_arrays(F.load_fut(root, "NQ", since, str(end.date())))
    return {d: a for d, a in arr.items() if pd.Timestamp(since) <= d < end}


def load_1s(lo: pd.Timestamp, hi: pd.Timestamp) -> dict:
    import fut_scalp_batch52 as S
    out = {}
    for r in roots_1s():
        for f in sorted((r / "ohlcv-1s").glob("*/*.csv.gz")):
            day, tag = pd.Timestamp(f.name[:8]), f.name[9:11]
            if not (lo <= day < hi) or tag not in SPEC["fills"]["1s_windows"] or (day, tag) in out or day >= pd.Timestamp(SPEC["never_from"]):
                continue
            x = S.dense(pd.read_csv(f, usecols=["ts_event", "open", "high", "low", "close", "volume"]), day, *SPEC["fills"]["1s_windows"][tag])
            if x is not None:
                out[(day, tag)] = x
    return out


# ---------------------------------------------------------------- fetch / run

def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/tb_fit_batch79.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "ledger_t_bar": ledger_bar(),
                          "ledger_trials_now": RG.trials()}))
        return
    import fut_search_batch48 as F
    root = F.fut_root()
    lp = log_path()
    if argv[0] == "fetch":                                       # nothing to download: check the inputs
        if lp is None or not lp.exists():
            sys.exit("signal log not found in the live uploads folder (or ABG_TB_LOG)")
        log = load_log(lp)
        n1 = {str(r): len(list((r / "ohlcv-1s").glob("*/*.csv.gz"))) for r in roots_1s()}
        print(json.dumps({"log_rows_in_window": int(len(log)), "cont_rows": int((log["model"] == SPEC["log"]["model"]).sum()),
                          "by_month": {str(k): int(v) for k, v in log.groupby(log["day"].dt.to_period("M")).size().items()}, "files_1s": n1}))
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
        sys.exit(f"not registered: write 'Batch 79 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    RG.require_clean()
    RG.assert_not_run(name="batch79", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger"]["before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger']['before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch79.json"
    if res_file.exists():
        sys.exit("batch 79 already ran; a rerun would be a new trial. Register a new batch instead")
    if lp is None or not lp.exists():
        sys.exit("signal log not found: not run, nothing recorded")
    log = load_log(lp)
    files = sorted(root.glob("NQ_*.csv.gz"))
    prov = RG.provenance(Path(__file__), files + [lp, data / "research" / "dtb3.csv"], base=Path("~").expanduser())
    fit_lo, fit_hi = pd.Timestamp(SPEC["fit"][0]), pd.Timestamp(SPEC["fit"][1]) + pd.Timedelta(days=1)
    chk_lo, chk_hi = pd.Timestamp(SPEC["check"][0]), pd.Timestamp(SPEC["check"][1]) + pd.Timedelta(days=1)
    tst = SPEC["test"]
    t_lo, t_hi, sf = pd.Timestamp(tst["since"]), pd.Timestamp(tst["until"]), pd.Timestamp(tst["score_from"])
    days_all = load_days(root, "2019-12-01", SPEC["never_from"])
    print("PROGRESS 1/6 bars " + json.dumps({"days": len(days_all), "first": str(min(days_all).date()), "last": str(max(days_all).date())}))
    # alignment: our close at the signal bar vs the posted entry
    al = []
    for _, r in log.iterrows():
        a = days_all.get(r["day"])
        if a is None:
            continue
        i = np.where(a["mm"] == r["t"])[0]
        if len(i):
            al.append(abs(a["c"][i[0]] - r["entry"]))
    align = {"rows": int(len(log)), "matched": len(al), "median_abs_pts": round(float(np.median(al)), 2) if al else None,
             "share_within_10pts": round(float(np.mean(np.array(al) <= 10)), 3) if al else None}
    print("ALIGN " + json.dumps(align))
    rows_fc = build_rows(days_all, fit_lo, chk_hi)
    fit_m = (rows_fc["day"] < fit_hi).values
    chk_m = (rows_fc["day"] >= chk_lo).values
    cont = log[log["model"] == SPEC["log"]["model"]]
    target = float(len(cont[cont["day"] < fit_hi]) / max(rows_fc.loc[fit_m, "day"].nunique(), 1))
    print("PROGRESS 2/6 features " + json.dumps({"rows_fit": int(fit_m.sum()), "rows_check": int(chk_m.sum()), "bot_cont_per_day_fit": round(target, 2)}))
    w1s_ex = load_1s(pd.Timestamp(SPEC["log"]["from"]), chk_hi)
    res = {"batch": SPEC["batch"], "asset": "futures", "desk": "futures", "lab": SPEC["lab"], "hindsight": True, "fingerprint": fingerprint(),
           "alignment": align, "fit": {}, "check": {}, "calibration": {}, "results": {}, "trade_stats": {}, "regimes": {}, "yearly": {},
           "provenance": prov}
    # calibration: the bot's own continuation entries through these exits (report only)
    cal_sigs = {}
    for _, r in cont.iterrows():
        cal_sigs.setdefault(r["day"], []).append((int(r["t"]), int(r["s"])))
    cal_tr = run_trades(days_all, {d: sorted(v) for d, v in cal_sigs.items()}, w1s_ex, rules=False)
    posted = cont["r"].astype(float)
    res["calibration"] = {"bot_posted_avg_r": round(float(posted.mean()), 3), "bot_posted_n": int(len(posted)),
                          "replayed": {k: v for k, v in trade_stats(cal_tr).items() if k not in ("by_year_avg_r_net", "by_year_trades")}}
    print("CALIBRATION " + json.dumps(res["calibration"], default=str))
    Xfc = rows_fc[FEATURES].values
    models, cuts = {}, {}
    for name in NAMES:
        y, keep = label(rows_fc, log, SPEC["books"][name]["positives"])
        mfit = fit_m & keep
        mdl = fit_logistic(Xfc[mfit], y[mfit], SPEC["model"]["lambda"], SPEC["model"]["newton_steps"])
        p = score(mdl, Xfc)
        tgt = target if SPEC["books"][name]["positives"] == "all" else target * float((cont[cont["day"] < fit_hi]["r"] > 0).mean())
        cut = pick_cutoff(rows_fc[fit_m], p[fit_m], tgt)
        models[name], cuts[name] = mdl, cut
        sig_chk = signals_from(rows_fc[chk_m], p[chk_m], cut)
        chk_tr = run_trades(days_all, sig_chk, w1s_ex)
        pos_chk = cont[(cont["day"] >= chk_lo)]
        if SPEC["books"][name]["positives"] == "won":
            pos_chk = pos_chk[pos_chk["r"] > 0]
        found = 0
        for _, r in pos_chk.iterrows():
            found += any(abs(m - r["t"]) <= 2 and s_ == r["s"] for m, s_ in sig_chk.get(r["day"], []))
        res["fit"][name] = {"positives": int(y[mfit].sum()), "rows": int(mfit.sum()), "auc_fit": auc(p[mfit], y[mfit]), "cutoff": round(cut, 5),
                            "target_runs_per_day": round(tgt, 2), "weights": {f: round(float(w), 3) for f, w in zip(FEATURES, mdl["b"][1:])}}
        res["check"][name] = {"auc_check": auc(p[chk_m & keep], y[chk_m & keep]), "bot_signals": int(len(pos_chk)), "found_within_2min": int(found),
                              "minutes_above_cutoff_per_day": round(float(sum(len(v) for v in sig_chk.values()) / max(rows_fc.loc[chk_m, "day"].nunique(), 1)), 2),
                              "trades": {k: v for k, v in trade_stats(chk_tr).items() if k not in ("by_year_avg_r_net", "by_year_trades")}}
        print(f"PROGRESS 3/6 fitted {name} " + json.dumps({"fit": res["fit"][name], "check": res["check"][name]}, default=str))
    del rows_fc, w1s_ex
    rows_t = build_rows(days_all, t_lo, t_hi)
    w1s = load_1s(t_lo, t_hi)
    print("PROGRESS 4/6 test features " + json.dumps({"rows": int(len(rows_t)), "days": int(rows_t["day"].nunique()), "windows_1s": len(w1s)}))
    store = BarStore.from_settings(s)
    spy = store.frame("SPY")["close"].sort_index()
    spy = spy[spy.index < t_hi]
    idx = spy.index[spy.index >= t_lo]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    bar = ledger_bar()
    n_tr = SPEC["ledger"]["before"] + SPEC["ledger"]["this_batch"]
    bh_raw = H.buy_hold(H.load_all(root, tst["since"], tst["until"]), idx)
    bhs = F.simple_stats((rf + bh_raw.fillna(0.0))[idx >= sf], rf)
    res["results"]["nq_buy_hold"] = {**bhs, "reference": True}
    Xt = rows_t[FEATURES].values
    for name in NAMES:
        p = score(models[name], Xt)
        trades = run_trades(days_all, signals_from(rows_t, p, cuts[name]), w1s)
        print(f"PROGRESS 5/6 {name} trades {len(trades)}")
        g, c = daily_series(trades, idx)
        book = rf + g - c
        r = book[book.index >= sf].dropna()
        ts_ = trade_stats(trades)
        sc = B19.score(r, rf, spy_ret, None, bar)
        a, d, q = ES.alpha_t_vs_spy(r, spy_ret, rf), ES.sharpe_diff_t(r, spy_ret, rf), ES.deflated_sharpe(r, rf, n_tr, SPEC["trial_sharpe_sd_pa"])
        sc.update({"from": str(r.index[0].date()), "last": str(r.index[-1].date()), "alpha_pa": a.get("alpha_pa"), "beta": a.get("beta"),
                   "alpha_t": a.get("alpha_t"), "sharpe_diff_t": d.get("sharpe_diff_t"), "dsr": q.get("dsr"),
                   "sharpe_before_costs": _sharpe(g[g.index >= sf])})
        stt = CS.stress(r, c.reindex(r.index).fillna(0.0), rf, spy_ret)
        sc["cost_stress"], sc["cost_text"] = stt, CS.as_text(name, stt)
        ch = sc["checks"]
        sig = bool(sc["alpha_t"] is not None and sc["alpha_t"] >= bar and (sc["dsr"] or 0) >= SPEC["dsr_min"])
        base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
        rs = sc["recent_wf_sharpe"] or -9
        sc["v32_significant"] = sig
        tier = ("passes" if base and sig and rs >= 1.2 and ch.get("pf_rule") else "kept" if base and rs >= 1.0
                else "close to goal" if base and rs >= 0.8 else "below")
        sc["min_events_ok"] = ts_.get("days_traded", 0) >= SPEC["min_days"]
        sc["tier_v33"] = ("not in data" if not sc["min_events_ok"] else tier + (" (hindsight)" if tier != "below" else ""))
        sc["stretch_2_0"], sc["near_stretch"] = rs >= 2.0, rs >= 1.8
        sc["hindsight"] = True
        pts, mult = ts_.get("nq_pts_per_contract_net"), SPEC["multiplier_usd"]
        sc["asset"] = "futures"
        sc["futures"] = {"instrument": "NQ (E-mini Nasdaq-100), front month", "contract_multiplier_usd": mult, "points_per_trade": pts,
                         "usd_per_contract_per_trade": None if pts is None else round(pts * mult, 2), "cost_per_contract_usd": 2 * SPEC["cost_pts_side"] * mult,
                         "trades": ts_.get("trades"), "sessions": int(rows_t["day"].nunique()), "win_rate": ts_.get("win_rate"),
                         "pf_per_trade": ts_.get("pf_per_trade"), "benchmark": "NQ buy and hold", "benchmark_sharpe": bhs["sharpe"],
                         "benchmark_cagr": bhs["cagr"], "hold_style": SPEC["hold_style"], "avg_hold_min": ts_.get("avg_hold_min"),
                         "pts_goal": SPEC["pts_goal"], "goal_30pts": ts_.get("goal_30pts"), "points_per_trade_gross": ts_.get("nq_pts_per_contract_gross")}
        res["results"][name], res["trade_stats"][name] = sc, ts_
        res["regimes"][name] = regime_score(r, rf, spy_ret)
        res["yearly"][name] = F.yearly(r)
        book.dropna().rename("ret").to_csv(folder / f"batch79_{name}.csv", header=True)
    res["results"]["spy_same_days"] = {**F.simple_stats(spy_ret[spy_ret.index >= sf].fillna(0.0), rf), "reference": True}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch79", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=SPEC["ledger"]["this_batch"],
                    where="server", provenance=prov, result_file=res_file,
                    note="docs/29 batch 79: rule fitted to the TB-ICT signal log, tested 2020-2026Q1 (hindsight; futures exam window opened, his yes)")
    print("PROGRESS 6/6 scored")
    keys = ("from", "last", "recent_wf_sharpe", "recent_wf_se", "spy_recent_sharpe", "recent_cagr", "spy_recent_cagr", "pf_monthly_recent",
            "spy_pf_monthly_recent", "recent_max_dd", "full_wf_sharpe", "alpha_t", "sharpe_diff_t", "dsr", "sharpe_before_costs", "checks",
            "tier_v33", "min_events_ok", "cost_text")
    for name in NAMES:
        print(json.dumps({"name": name, **{x: res["results"][name].get(x) for x in keys}}, default=str))
        print("TRADES " + name + " " + json.dumps(res["trade_stats"][name], default=str))
    for name in ("nq_buy_hold", "spy_same_days"):
        print("REFERENCE " + name + " " + json.dumps(res["results"][name], default=str))
    for name in NAMES:
        print("YEARLY " + name + " " + json.dumps(res["yearly"][name]))
    print("REGIMES " + json.dumps({k: {x: v.get(x) for x in ("pos_share", "stress_pos_share", "worst_window", "robust")} for k, v in res["regimes"].items()}))
    print(json.dumps({"ledger_row": row}))


# ---------------------------------------------------------------- synthetic check (no data, no ledger)

def _fake(seed: int, ndays: int, edge: bool) -> dict:
    """Globex-day minute arrays (18:00 -> 16:00), random walk; edge=True makes a 1-minute body >= 3 sd with the price
    above the 09:30 open continue (a planted pattern for both the label and the trades)."""
    rng = np.random.default_rng(seed)
    out, px = {}, 20000.0
    mm = np.r_[np.arange(-360, 0), np.arange(0, 960)]
    for d in pd.bdate_range("2025-01-06", periods=ndays):
        o, c, h, l_ = (np.empty(len(mm)) for _ in range(4))
        drift_left, o930 = 0, None
        for k, m in enumerate(mm):
            o[k] = px
            mu = 0.0
            if edge and drift_left > 0:
                mu, drift_left = 0.0006 * np.sign(px - o930), drift_left - 1
            px = px * (1 + rng.normal(mu, 0.0004))
            c[k] = px
            if m == OPEN:
                o930 = o[k]
            if edge and o930 is not None and OPEN < m < 720 and abs(c[k] / o[k] - 1) > 0.0011 and np.sign(c[k] - o[k]) == np.sign(c[k] - o930):
                drift_left = 20
        h[:] = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 5e-5, len(mm))))
        l_[:] = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 5e-5, len(mm))))
        out[d] = {"mm": mm.copy(), "o": o, "h": h, "l": l_, "c": c, "v": np.full(len(mm), 100.0)}
    return out


def selftest() -> None:
    out = {}
    for edge in (False, True):
        days = _fake(7, 160, edge)
        keys = sorted(days)
        rows = build_rows(days, keys[20], keys[-1] + pd.Timedelta(days=1))
        # planted "bot": signal where the planted pattern fired (big body the open's way)
        y = ((rows["body_ratio"] > 0.6) & (rows["body_rel"] > 2.5) & (rows["open_pos"] > 0)).astype(float).values
        half = rows["day"] < keys[90]
        mdl = fit_logistic(rows.loc[half, FEATURES].values, y[half.values], 1.0, 25)
        p = score(mdl, rows[FEATURES].values)
        cut = pick_cutoff(rows[half], p[half.values], 1.0)
        tr = run_trades(days, signals_from(rows[~half], p[~half.values], cut), {})
        st_ = trade_stats(tr)
        out[f"edge_{edge}"] = {"auc_check": auc(p[~half.values], y[~half.values]), "trades": st_.get("trades"), "avg_r_gross": st_.get("avg_r_gross"),
                               "win_rate": st_.get("win_rate"), "exits": st_.get("exits")}
        if tr:
            x = pd.DataFrame(tr)
            assert (x.groupby("day").size() <= SPEC["trade"]["max_trades"]).all(), "day cap broken"
            assert x["stop_pts"].between(SPEC["trade"]["stop_min_pts"], SPEC["trade"]["stop_max_pts"] + 2).all(), "stop band broken"
            assert (x["gross_r"] >= -1.6).all() and (x["gross_r"] <= 1.6).all(), "result outside stop/targets"
    print(json.dumps(out, indent=1))
    a, b = out["edge_False"], out["edge_True"]
    assert (b["auc_check"] or 0) > 0.8, "planted signal pattern not learned"
    assert (a["trades"] or 0) > 30, "too few trades on the random walk"
    assert abs(a["avg_r_gross"] or 0) < 0.3, "random walk shows an edge"
    assert (b["avg_r_gross"] or 0) > (a["avg_r_gross"] or 0), "planted continuation not found"
    print("selftest ok")


if __name__ == "__main__":
    main()
