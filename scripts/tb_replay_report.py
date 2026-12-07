"""TB-ICT replay report (docs/29, "TB-ICT replay at posted prices"), report only, 0 trials. Server runner.

Toluwani (Dec 7 2026, 5:43 PM ET): keep going until we find out WHY the TB-ICT bot works, and try to beat it. Round 1
asks what the posted record is made of. Every posted signal dated 2026-05-04 to 2026-10-22 (all models; the futures
exam window is already spent by his yes, nothing from 2026-10-23 is loaded) is replayed on NQ bars, 1-second where
stored (09:30-11:30, 15:00-16:00) and 1-minute elsewhere, with batch 79's fill helpers:

  limit      the posted entry as a limit from the start of the posting minute, live for 20 minutes; it fills when a
             sub-bar trades 1 tick through it (or opens beyond it: fill at that open). Counted: filled, touched only
             (traded at the price, never through), never reached.
  outcome    from the fill: posted stop vs posted exit (entry +/- the posted points, only for rows with points > 0),
             whichever a sub-bar reaches first; a sub-bar touching both counts as the stop; the fill sub-bar checks the
             stop only; targets need 1 tick through; out at the 15:58 open otherwise. R = result / posted stop distance.
  market     the same stop and exit from the first sub-bar's open of the posting minute (a market-order follower).
  paths      for filled rows: largest move against (MAE) and for (MFE) in R before the stop, the exit or 15:58;
             minutes to the outcome; distance from the market at posting to the limit (points).

Groups: model, month, posted result. Costs 1 NQ point a side shown beside gross. Nothing is selected or fitted.

  cd ~/abg-next && .venv/bin/python scripts/tb_replay_report.py fingerprint | run
Writes research/books/tb_replay_report.json and tb_replay_rows.csv under the data folder (never in git; the log of
the run prints aggregates only). Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import tb_fit_batch79 as B  # noqa: E402  (log path, bars, 1-second windows, sub-bars: unchanged)

SPEC = {"report": "tb_replay_report", "trials_added": 0, "round": "1b: bot management", "t1_r": 1.0, "t1_share": 0.5, "window": ["2026-05-04", "2026-10-22"], "limit_live_min": 20,
        "flat_at": "15:58", "tick": 0.25, "cost_pts_side": 1.0, "log_sha16": B.SPEC["log"]["sha16"]}
TICK = SPEC["tick"]


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def load_rows(path: Path) -> pd.DataFrame:
    d = pd.read_csv(path, usecols=["date", "time", "side", "entry", "stop", "points", "result", "r", "model"])
    d["day"] = pd.to_datetime(d["date"])
    d["t"] = d["time"].map(B.MIN)
    d["s"] = np.where(d["side"].str.lower().str.startswith("l"), 1, -1)
    lo, hi = (pd.Timestamp(x) for x in SPEC["window"])
    return d[(d["day"] >= lo) & (d["day"] <= hi)].reset_index(drop=True)


def walk(sb: dict, k0: int, s: int, e: float, stop: float, tgt: float | None, manage: bool = False) -> dict:
    """From fill sub-bar k0: first of stop / target / flat. Also MAE/MFE in R until then. manage=True follows the bot's
    stated management: half off at 1R (1 tick through) and the stop moves to the entry; the rest to the posted exit."""
    R = abs(e - stop)
    got, left, t1 = 0.0, 1.0, e + s * SPEC["t1_r"] * R
    if not manage or (tgt is not None and (tgt - t1) * s <= 0):
        t1 = None
    flat = B.MIN(SPEC["flat_at"]) * 60
    mae = mfe = 0.0
    for k in range(k0, len(sb["t"])):
        if sb["t"][k] >= flat:
            return {"out": "flat", "r": got + left * s * (sb["o"][k] - e) / R, "mae": mae, "mfe": mfe, "min": (sb["t"][k] - sb["t"][k0]) / 60}
        lo, hi, op = sb["l"][k], sb["h"][k], sb["o"][k]
        adv, fav = ((e - lo) if s > 0 else (hi - e)) / R, ((hi - e) if s > 0 else (e - lo)) / R
        if (lo <= stop) if s > 0 else (hi >= stop):
            gap = (op < stop) if s > 0 else (op > stop)
            px = op if (gap and k > k0) else stop - s * TICK
            return {"out": "stop" if left == 1.0 else "t1+be", "r": got + left * s * (px - e) / R, "mae": max(mae, adv), "mfe": mfe,
                    "min": (sb["t"][k] - sb["t"][k0]) / 60}
        mae = max(mae, adv)
        if k > k0:
            mfe = max(mfe, fav)
            if t1 is not None and left == 1.0 and ((hi >= t1 + TICK) if s > 0 else (lo <= t1 - TICK)):
                got, left, stop = SPEC["t1_share"] * s * (t1 - e) / R, 1 - SPEC["t1_share"], e
            if tgt is not None and ((hi >= tgt + TICK) if s > 0 else (lo <= tgt - TICK)):
                return {"out": "target", "r": got + left * s * (tgt - e) / R, "mae": mae, "mfe": mfe, "min": (sb["t"][k] - sb["t"][k0]) / 60}
    k = len(sb["t"]) - 1
    return {"out": "end", "r": got + left * s * (sb["c"][k] - e) / R, "mae": mae, "mfe": mfe, "min": (sb["t"][k] - sb["t"][k0]) / 60}


def replay_row(sb: dict, r: pd.Series) -> dict:
    s, e, stop = int(r["s"]), float(r["entry"]), float(r["stop"])
    R = abs(e - stop)
    out = {"R_pts": R, "valid": R > 0 and (stop - e) * s < 0}
    if not out["valid"]:
        return out
    tgt = e + s * float(r["points"]) if float(r["points"]) > 0 else None
    t0 = int(r["t"]) * 60
    k0 = int(np.searchsorted(sb["t"], t0))
    if k0 >= len(sb["t"]):
        out["valid"] = False
        return out
    out["dist_pts"] = s * (sb["o"][k0] - e)                    # > 0: market is beyond the limit (must pull back to fill)
    mo = float(sb["o"][k0])
    if (stop - mo) * s >= 0:
        m = {"out": "stop_already", "r": None}
    elif tgt is not None and (tgt - mo) * s <= 0:
        m = {"out": "target_already", "r": None}
    else:
        m = walk(sb, k0, s, mo, stop, tgt, manage=True)
    out["mkt_out"], out["mkt_r_pts"] = m["out"], (None if m.get("r") is None else m["r"] * abs(sb["o"][k0] - stop))
    end = t0 + SPEC["limit_live_min"] * 60
    fill, touched = None, False
    for k in range(k0, len(sb["t"])):
        if sb["t"][k] >= end:
            break
        lo, hi, op = sb["l"][k], sb["h"][k], sb["o"][k]
        if (op <= e) if s > 0 else (op >= e):
            fill = k
            break
        if (lo <= e - TICK) if s > 0 else (hi >= e + TICK):
            fill = k
            break
        touched |= (lo <= e) if s > 0 else (hi >= e)
    out["fill"] = "filled" if fill is not None else ("touched" if touched else "not reached")
    if fill is not None:
        w = walk(sb, fill, s, e, stop, tgt)
        wm = walk(sb, fill, s, e, stop, tgt, manage=True)
        out.update({"out_managed": wm["out"], "r_managed": wm["r"]})
        out.update({"out": w["out"], "r_gross": w["r"], "mae": w["mae"], "mfe": w["mfe"], "minutes": w["min"],
                    "fill_wait_min": (sb["t"][fill] - t0) / 60})
    return out


def summ(x: pd.DataFrame) -> dict:
    f = x[x["fill"] == "filled"]
    cost_r = 2 * SPEC["cost_pts_side"] / f["R_pts"] if len(f) else pd.Series(dtype=float)
    mk = x["mkt_r_pts"].dropna()
    return {"n": int(len(x)), "posted_avg_r": round(float(x["r"].mean()), 3),
            "fill_share": round(float((x["fill"] == "filled").mean()), 3), "touched_only": int((x["fill"] == "touched").sum()),
            "not_reached": int((x["fill"] == "not reached").sum()),
            "filled_avg_r_gross": round(float(f["r_gross"].mean()), 3) if len(f) else None,
            "filled_avg_r_net": round(float((f["r_gross"] - cost_r).mean()), 3) if len(f) else None,
            "filled_posted_avg_r": round(float(f["r"].mean()), 3) if len(f) else None,
            "outcomes": {k: int(v) for k, v in f["out"].value_counts().items()} if len(f) else {},
            "filled_managed_avg_r_gross": round(float(f["r_managed"].mean()), 3) if len(f) else None,
            "filled_managed_avg_r_net": round(float((f["r_managed"] - cost_r).mean()), 3) if len(f) else None,
            "managed_outcomes": {k: int(v) for k, v in f["out_managed"].value_counts().items()} if len(f) else {},
            "all_signals_avg_r_if_unfilled_zero": round(float(x["r_gross"].fillna(0).mean()), 3),
            "market_avg_pts_gross": round(float(mk.mean()), 2) if len(mk) else None, "posted_avg_pts": round(float(x["points"].mean()), 2),
            "median_stop_pts": round(float(x["R_pts"].median()), 2), "median_dist_pts": round(float(x["dist_pts"].median()), 2),
            "median_mae_r": round(float(f["mae"].median()), 2) if len(f) else None, "median_mfe_r": round(float(f["mfe"].median()), 2) if len(f) else None,
            "share_mae_over_half_r": round(float((f["mae"] > 0.5).mean()), 3) if len(f) else None,
            "median_minutes": round(float(f["minutes"].median()), 1) if len(f) else None}


def agreement(x: pd.DataFrame) -> dict:
    f = x[x["fill"] == "filled"]
    return {str(k): {str(a): int(b) for a, b in g["out_managed"].value_counts().items()} for k, g in f.groupby("result")}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/tb_replay_report.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "trials_added": 0}))
        return
    sys.path.insert(0, str(ROOT))
    import fut_search_batch48 as F
    from abg.config import Settings
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to write into the live data directory ({data}); run from ~/abg-next")
    lp = B.log_path()
    if lp is None or not lp.exists():
        sys.exit("signal log not found")
    rows = load_rows(lp)
    lo, hi = pd.Timestamp(SPEC["window"][0]), pd.Timestamp(SPEC["window"][1]) + pd.Timedelta(days=1)
    days = B.load_days(F.fut_root(), "2026-04-20", str(hi.date()))
    w1s = B.load_1s(lo, hi)
    print("PROGRESS 1/2 " + json.dumps({"rows": int(len(rows)), "days": len(days), "windows_1s": len(w1s)}))
    recs, cache = [], {}
    for _, r in rows.iterrows():
        a = days.get(r["day"])
        if a is None:
            recs.append({"valid": False})
            continue
        if r["day"] not in cache:
            cache = {r["day"]: B.sub_bars(a, r["day"], w1s)}
        recs.append(replay_row(cache[r["day"]], r))
    x = pd.concat([rows, pd.DataFrame(recs)], axis=1)
    x = x[x["valid"].fillna(False)]
    out = {"report": SPEC["report"], "fingerprint": fingerprint(), "valid_rows": int(len(x)), "all": summ(x),
           "by_model": {str(k): summ(g) for k, g in x.groupby("model")}, "by_month": {str(k): summ(g) for k, g in x.groupby(x["day"].dt.to_period("M"))},
           "by_posted_result": {str(k): summ(g) for k, g in x.groupby("result")}, "posted_vs_replayed": agreement(x)}
    folder = data / "research" / "books"
    (folder / "tb_replay_report.json").write_text(json.dumps(out, default=str, indent=1))
    x.drop(columns=["era"], errors="ignore").to_csv(folder / "tb_replay_rows.csv", index=False)
    print("PROGRESS 2/2 done")
    print("ALL " + json.dumps(out["all"], default=str))
    for k in ("by_model", "by_posted_result", "by_month"):
        for g, v in out[k].items():
            print(f"{k.upper()} {g} " + json.dumps(v, default=str))
    print("AGREEMENT " + json.dumps(out["posted_vs_replayed"]))


def selftest() -> None:
    """Hand-made days: limit fills on a pullback, target before stop; a second limit is never reached."""
    t = np.arange(570 * 60, 960 * 60, 60)
    n = len(t)
    c = np.full(n, 100.0)
    c[5:10] = [101, 100.5, 99.8, 100.5, 102]           # pulls back to 99.8 at minute 7, then runs
    c[10:] = 103
    sb = {"t": t, "o": np.r_[100.0, c[:-1]], "h": np.maximum(np.r_[100.0, c[:-1]], c), "l": np.minimum(np.r_[100.0, c[:-1]], c), "c": c}
    r = pd.Series({"s": 1, "entry": 100.0, "stop": 99.0, "points": 2.5, "t": 575})
    a = replay_row(sb, r)
    assert a["fill"] == "filled" and a["out"] == "target" and abs(a["r_gross"] - 2.5) < 1e-9, a
    r2 = pd.Series({"s": 1, "entry": 95.0, "stop": 94.0, "points": 2.0, "t": 575})
    b = replay_row(sb, r2)
    assert b["fill"] == "not reached", b
    r3 = pd.Series({"s": -1, "entry": 100.0, "stop": 101.0, "points": 1.0, "t": 571})     # short: stop hit first at 101
    c3 = replay_row(sb, r3)
    assert c3["fill"] == "filled" and c3["out"] == "stop", c3
    c4 = np.full(n, 100.0)
    c4[5:12] = [100.5, 101.4, 100.6, 100.0, 99.6, 99.0, 98.8]   # +1R then back through the entry: half at 1R, rest at entry
    sb4 = {"t": t, "o": np.r_[100.0, c4[:-1]], "h": np.maximum(np.r_[100.0, c4[:-1]], c4), "l": np.minimum(np.r_[100.0, c4[:-1]], c4), "c": c4}
    d4 = walk(sb4, 5, 1, 100.0, 99.0, 103.0, manage=True)
    assert d4["out"] == "t1+be" and abs(d4["r"] - (0.5 - 0.5 * 0.25)) < 1e-9, d4       # rest stopped at entry minus 1 tick
    print(json.dumps({"filled_target": a, "not_reached": b, "short_stop": c3, "managed": d4}, default=str))
    print("selftest ok")


if __name__ == "__main__":
    main()
