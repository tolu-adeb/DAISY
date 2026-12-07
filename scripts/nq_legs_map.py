"""NQ big-leg map (report only, 0 trials; Toluwani Dec 7 2026: "there's usually a 100+pt move in a direction over each
session, try timing it and which direction").

For every NQ regular session (09:30-15:59 New York, 1-minute closes, front month, 2020-01-02 to 2026-03-31; the spent exam
window and anything later are not read) it finds the session's biggest one-way leg: the largest rise from a low to a later
high, or fall from a high to a later low, whichever is bigger. It reports how often that leg is 100+ points, when it
starts and ends (30-minute bins), and how much of it is still ahead at 10:00. Then, for clues known before the leg
(at 09:30: gap, overnight direction and range, prior day's direction, release day; at 10:00: the first half hour's
direction and range), how often the clue's sign matches the leg's direction and the 10:00-to-close move.
A clue that matches the leg less than ~55% of the time cannot call it; matching the leg is not a trade (the leg is
known only afterwards), so the 10:00-to-close column is the one a rule could use. No book, no ledger row.

  cd ~/abg-next && .venv/bin/python scripts/nq_legs_map.py fingerprint | run
  python scripts/nq_legs_map.py selftest
Writes <data>/research/futures/nq_legs_map.json. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fut_search_batch48 as F  # noqa: E402  (loader)
import fut_hours_batch50 as H  # noqa: E402  (minute arrays)
import fut_inputs_batch74 as B74  # noqa: E402  (release-day definition)

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {"report": "nq_legs_map", "market": "NQ", "since": "2020-01-02", "until": "2026-04-01", "rth": ["09:30", "15:59"],
        "big_pts": 100.0, "bins_min": 30, "clue_times": ["09:30", "10:00"], "report_only": True, "trials_added": 0}
MIN = H.MIN
RTH0, RTHX, T10 = MIN("09:30"), MIN("15:59"), MIN("10:00")


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"NQ legs map fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def biggest_leg(c: np.ndarray) -> tuple[float, int, int]:
    """Signed size, start index, end index of the largest one-way move in c (start < end)."""
    best = (0.0, 0, 0)
    imin = imax = 0
    for j in range(1, len(c)):
        if c[j] - c[imin] > abs(best[0]):
            best = (float(c[j] - c[imin]), imin, j)
        if c[imax] - c[j] > abs(best[0]):
            best = (float(c[j] - c[imax]), imax, j)
        if c[j] < c[imin]:
            imin = j
        if c[j] > c[imax]:
            imax = j
    return best


def session_rows(days: dict, release: set) -> pd.DataFrame:
    keys = sorted(days)
    rows = []
    for k in range(1, len(keys)):
        a, p = days[keys[k]], days[keys[k - 1]]
        m = (a["mm"] >= RTH0) & (a["mm"] <= RTHX)
        if m.sum() < 300 or a["sym"] != p["sym"]:
            continue
        mm, c = a["mm"][m], a["c"][m]
        o = float(a["o"][m][0])
        pc = F.close_at(p, RTHX, lo=RTHX - 10)
        pm = (p["mm"] >= RTH0) & (p["mm"] <= RTHX)
        on = a["mm"] < RTH0
        if pc is None or on.sum() < 60 or pm.sum() < 300:
            continue
        size, i, j = biggest_leg(c)
        i10 = int(np.searchsorted(mm, T10, side="right")) - 1
        after, _, _ = biggest_leg(c[i10:])
        rows.append({"day": keys[k], "leg": size, "leg_pct": size / o * 100, "start": int(mm[i]), "end": int(mm[j]),
                     "leg_after_10": after, "o": o, "c10": float(c[i10]), "close": float(c[-1]),
                     "gap": o - pc, "on_move": float(a["c"][on][-1] - a["o"][on][0]),
                     "on_range": float(a["h"][on].max() - a["l"][on].min()),
                     "prior_day": float(p["c"][pm][-1] - p["o"][pm][0]), "release": keys[k].normalize() in release,
                     "first30": float(c[i10] - o), "first30_range": float(a["h"][m][: i10 + 1].max() - a["l"][m][: i10 + 1].min())})
    return pd.DataFrame(rows)


def report(df: pd.DataFrame) -> dict:
    big = SPEC["big_pts"]
    b = SPEC["bins_min"]
    sgn = np.sign(df["leg"])
    rest = np.sign(df["close"] - df["c10"])
    lab = lambda m: f"{m // 60:02d}:{m % 60:02d}"                     # noqa: E731
    out = {"sessions": int(len(df)), "first": str(df["day"].min().date()), "last": str(df["day"].max().date()),
           "median_leg_pts": round(float(df["leg"].abs().median()), 1), "median_leg_pct": round(float(df["leg_pct"].abs().median()), 2),
           "share_leg_100": round(float((df["leg"].abs() >= big).mean()), 3), "share_up": round(float((df["leg"] > 0).mean()), 3),
           "share_leg_after_10_100": round(float((df["leg_after_10"].abs() >= big).mean()), 3),
           "share_leg_starts_before_10": round(float((df["start"] < T10).mean()), 3),
           "by_year": {int(y): {"n": int(len(x)), "share_100": round(float((x["leg"].abs() >= big).mean()), 3),
                                "median_pts": round(float(x["leg"].abs().median()), 1), "median_pct": round(float(x["leg_pct"].abs().median()), 2)}
                       for y, x in df.groupby(df["day"].dt.year)},
           "start_bins": {lab(int(k)): int(n) for k, n in (RTH0 + (df["start"] - RTH0) // b * b).value_counts().sort_index().items()},
           "end_bins": {lab(int(k)): int(n) for k, n in (RTH0 + (df["end"] - RTH0) // b * b).value_counts().sort_index().items()},
           "clues": {}}
    clues = {"gap": df["gap"], "overnight_move": df["on_move"], "prior_day": df["prior_day"], "first30_at_10": df["first30"]}
    for name, x in clues.items():
        s = np.sign(x)
        ok = s != 0
        out["clues"][name] = {"n": int(ok.sum()), "matches_leg": round(float((s[ok] == sgn[ok]).mean()), 3),
                              "matches_10_to_close": round(float((s[ok] == rest[ok]).mean()), 3)}
    for name, x in {"overnight_range": df["on_range"], "first30_range": df["first30_range"]}.items():
        q = pd.qcut(x, 3, labels=["low", "mid", "high"])
        out["clues"][name] = {str(k): {"n": int(len(g)), "share_leg_100": round(float((g["leg"].abs() >= big).mean()), 3),
                                       "share_leg_after_10_100": round(float((g["leg_after_10"].abs() >= big).mean()), 3)}
                              for k, g in df.groupby(q, observed=True)}
    out["clues"]["release_day"] = {str(k): {"n": int(len(g)), "share_leg_100": round(float((g["leg"].abs() >= big).mean()), 3),
                                            "median_pts": round(float(g["leg"].abs().median()), 1)} for k, g in df.groupby("release")}
    return out


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/nq_legs_map.py fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "registered": registered(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    data = Path(Settings().data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'NQ legs map fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    root = F.fut_root()
    nf = root / "news_calendar.csv"
    release = B74.release_days(pd.read_csv(nf)) if nf.exists() else set()
    st, cut = pd.Timestamp(SPEC["since"]), pd.Timestamp(SPEC["until"])
    days = {k: v for k, v in H.day_arrays(F.load_fut(root, "NQ", SPEC["since"], SPEC["until"])).items() if st <= k < cut}
    df = session_rows(days, release)
    rep = {**report(df), "news_file": nf.exists(), "fingerprint": fingerprint()}
    out = data / "research" / "futures"
    out.mkdir(parents=True, exist_ok=True)
    (out / "nq_legs_map.json").write_text(json.dumps(rep, indent=1, default=str))
    print("LEGS " + json.dumps(rep, default=str))


def selftest() -> None:
    assert biggest_leg(np.array([5.0, 1, 4, 9, 3])) == (8.0, 1, 3)
    assert biggest_leg(np.array([1.0, 9, 2, 6, 0])) == (-9.0, 1, 4)
    rng = np.random.default_rng(1)
    for _ in range(200):                                                  # matches brute force
        c = np.cumsum(rng.normal(size=30))
        bf = max(((c[j] - c[i], i, j) for i in range(30) for j in range(i + 1, 30)), key=lambda t: abs(t[0]))
        assert abs(biggest_leg(c)[0] - bf[0]) < 1e-9
    days = {}
    for n, d in enumerate(pd.bdate_range("2021-01-04", periods=60)):
        mm = np.arange(-6 * 60, 17 * 60)
        c = 15000 + np.cumsum(rng.normal(0, 3, len(mm))) + np.where(mm >= 11 * 60, 150.0 * (1 if n % 2 else -1), 0.0)
        days[d] = {"mm": mm, "o": np.r_[c[0], c[:-1]], "h": c + 1, "l": c - 1, "c": c, "v": np.ones(len(mm)), "sym": "X"}
    df = session_rows(days, set())
    r = report(df)
    assert r["share_leg_100"] == 1.0, r
    assert sum(n for t, n in r["end_bins"].items() if t >= "11:00") == r["sessions"], r["end_bins"]   # the planted jump is at 11:00
    print(json.dumps({k: r[k] for k in ("sessions", "share_leg_100", "start_bins")}))
    print("selftest ok")


if __name__ == "__main__":
    main()
