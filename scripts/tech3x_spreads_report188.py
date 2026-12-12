"""Batch 188 (docs/29, "Batch 188: measured spreads for TECL and SOXL"), server runner, REPORT ONLY, 0 trials.
Registered first.

Toluwani's ten-batch run (Dec 12 2026), batch 5 of 10. Batch 186's tech day book (noise_tech3x_both, 1.45 since 2020,
1.61 full) rests on an ASSUMED 2.0 bps a side for TECL and SOXL. Before anything else is built on it, measure them:

  fetch   Alpaca SIP quotes for TECL, SOXL and UPRO (UPRO as the calibration: its full-day fill median is known,
          1.06 bps), 1 day a month 2020-01 to 2025-06, the 09:30-10:00 and 15:30-16:00 windows only (scripts/
          fetch_quotes.py, --hours edges), into ~/minute-data/quotes_tech3x (research store, never the repo).
  run     half-spread at the fill bars the rule can use inside those windows (10:00 and 15:30), median and p90 per
          ticker and year; then batch 186's book re-scored at measured costs, two ways, both written before reading:
            direct    each ETF's own measured median + 0.2 fees + 0.5 bp locate per short
            scaled    UPRO's known full-day median 1.06 x (ETF's window median / UPRO's window median) + 0.2 + 0.5,
                      because the edge windows are wider than mid-day and most fills are mid-day
          plus the 50/50 mix with batch 180's index book at its measured costs. Report only: no tier changes, nothing
          selected; batch 186's grade stays as recorded, the measured-cost numbers are shown beside it.

  cd ~/abg-next && .venv/bin/python scripts/tech3x_spreads_report188.py fingerprint | fetch | run
  python scripts/tech3x_spreads_report188.py selftest
Writes research/books/batch188.json. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import intraday_batch27 as B27  # noqa: E402
import noise_short_batch180 as B180  # noqa: E402
import noise_tech3x_batch186 as B186  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
NY = "America/New_York"
SPEC = {
    "batch": "batch188", "report_only": True, "trials_added": 0, "of": "batch186 (09d0662d6cd1e3d9)",
    "tickers": ["TECL", "SOXL", "UPRO"], "calibration": {"ticker": "UPRO", "full_day_median_bps": 1.06},
    "quotes": {"store": "~/minute-data/quotes_tech3x", "start": "2020-01-01", "end": "2025-06-30", "days_per_month": 1, "hours": "edges"},
    "fill_minutes": [600, 930],                       # 10:00 and 15:30 ET, the rule's checks inside the windows
    "fees_bps": 0.2, "locate_bps_per_short": 0.5, "score_from": "2016-07-01", "ledger_before": 578,
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Batch 188 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def half_spreads(root: Path, ticker: str) -> pd.Series:
    """Half-spread in bps at the fill minutes, indexed by ET time, from the staged per-day quote files."""
    files = sorted((root / "_qstaging" / ticker).glob("*.parquet"))
    parts = [f for f in (pd.read_parquet(p) for p in files) if len(f)]
    if not parts:
        return pd.Series(dtype=float)
    q = pd.concat(parts, ignore_index=True)
    et = pd.to_datetime(q["ts"], utc=True).dt.tz_convert(NY)
    m = et.dt.hour * 60 + et.dt.minute
    pick = m.isin(SPEC["fill_minutes"]).to_numpy()
    return pd.Series((q.loc[pick, "spread_bps_twa"] / 2).to_numpy(), index=pd.DatetimeIndex(et[pick]))


def summary(h: pd.Series) -> dict:
    if h.empty:
        return {"fills": 0, "median": None, "p90": None, "by_year": {}}
    return {"fills": int(len(h)), "median": round(float(h.median()), 3), "p90": round(float(h.quantile(.9)), 3),
            "by_year": {int(y): round(float(g.median()), 3) for y, g in h.groupby(h.index.year)}}


def costs(meds: dict) -> dict:
    """bps a side per ETF, direct and scaled to UPRO's full-day level (both before fees)."""
    cal = SPEC["calibration"]
    u = meds.get(cal["ticker"])
    out = {}
    for t in ("TECL", "SOXL"):
        m = meds.get(t)
        out[t] = {"direct": m, "scaled": round(cal["full_day_median_bps"] * m / u, 3) if (m and u) else None}
    return out


def rescore(mats: dict, idx: pd.DatetimeIndex, bps: dict) -> pd.Series:
    """Batch 186's book (excess of T-bills, net) at per-ETF bps a side (before fees)."""
    G = []
    for sig, ex in B186.SPEC["sleeves"].items():
        g, c, _, _ = B186.run_rule(mats[sig], mats[ex], bps[ex] + SPEC["fees_bps"], SPEC["locate_bps_per_short"])
        G.append((g - c).reindex(idx).fillna(0.0))
    return pd.concat(G, axis=1).mean(axis=1)


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fetch", "fingerprint", "run", "selftest"):
        sys.exit("usage: python scripts/tech3x_spreads_report188.py fetch | fingerprint | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"batch": SPEC["batch"], "fingerprint": fingerprint(), "registered": registered(), "report_only": True,
                          "ledger_trials_now": RG.trials()}))
        return
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Batch 188 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    q = SPEC["quotes"]
    root = Path(q["store"]).expanduser()
    if argv[0] == "fetch":
        import fetch_quotes as FQ
        rc = FQ.main(["--source", "alpaca", "--out", str(root), "--tickers", ",".join(SPEC["tickers"]), "--start", q["start"],
                      "--end", q["end"], "--days-per-month", str(q["days_per_month"]), "--hours", q["hours"], "--workers", "2", "--rate", "180", "--no-etfs"])
        print("FETCH " + json.dumps({"rc": rc, "staged_days": {t: len(list((root / "_qstaging" / t).glob("*.parquet"))) for t in SPEC["tickers"]}}))
        return
    import laptop_batch19 as B19  # noqa: F401
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore  # noqa: F401
    from overlay_test import tbill
    RG.require_clean()
    RG.assert_not_run(name="batch188", spec_fingerprint=fingerprint())
    if RG.trials() != SPEC["ledger_before"]:
        sys.exit(f"ledger has {RG.trials()} trials, SPEC expects {SPEC['ledger_before']}: register again")
    folder = data / "research" / "books"
    res_file = folder / "batch188.json"
    if res_file.exists():
        sys.exit("batch 188 already ran")
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv"], base=data)
    spreads = {t: summary(half_spreads(root, t)) for t in SPEC["tickers"]}
    meds = {t: v["median"] for t, v in spreads.items()}
    if not all(meds.values()):
        sys.exit("not in data: no quotes staged for " + ", ".join(t for t, v in meds.items() if not v) + " (run fetch first)")
    cst = costs(meds)
    st = MinuteStore(mdb)
    mats = {}
    for sym in list(B186.SPEC["sleeves"]) + list(B186.SPEC["sleeves"].values()) + B180.SPEC["signals"] + list(B180.SPEC["long"].values()):
        mats[sym] = B27.day_matrices(st.frame(sym, B186.SPEC["since"], B186.SPEC["holdout_from"]))
    st.close()
    idx = mats["SPY"]["days"]
    sf, y20 = pd.Timestamp(SPEC["score_from"]), pd.Timestamp("2020-01-01")
    ix = B186.index_book(mats, idx)
    out = {}
    for way in ("assumed_2bps", "direct", "scaled"):
        bps = {"TECL": 2.0, "SOXL": 2.0} if way == "assumed_2bps" else {t: cst[t][way] for t in ("TECL", "SOXL")}
        b = rescore(mats, idx, bps)
        b, ixs = b[idx >= sf], ix[idx >= sf]
        mix = 0.5 * b + 0.5 * ixs
        out[way] = {"bps_side": bps, "tech_sharpe_full": _sharpe(b), "tech_sharpe_since_2020": _sharpe(b[b.index >= y20]),
                    "tech_return_pa_since_2020": round(float(b[b.index >= y20].mean() * 252), 4),
                    "mix_sharpe_full": _sharpe(mix), "mix_sharpe_since_2020": _sharpe(mix[mix.index >= y20]),
                    "mix_return_pa_since_2020": round(float(mix[mix.index >= y20].mean() * 252), 4)}
    res = {"batch": SPEC["batch"], "fingerprint": fingerprint(), "report_only": True, "spreads": spreads, "costs_bps_side": cst,
           "rescore": out, "note": "excess-of-T-bill Sharpe on the stored rule; batch 186's grade unchanged", "provenance": prov}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="batch188", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=0, where="server",
                    provenance=prov, result_file=res_file, note="docs/29 batch 188: measured TECL/SOXL spreads, batch 186 re-scored (report only)")
    print("SPREADS " + json.dumps(spreads))
    print("COSTS " + json.dumps(cst))
    print("RESCORE " + json.dumps(out))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """Fake staged quotes: only 10:00 and 15:30 bars are read; medians and the UPRO-scaled cost come out as built;
    re-scoring at higher costs lowers the book."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for t, sp in (("TECL", 6.0), ("SOXL", 4.0), ("UPRO", 2.0)):
            (root / "_qstaging" / t).mkdir(parents=True)
            ts = pd.date_range("2024-03-01 09:30", "2024-03-01 16:00", freq="1min", tz=NY).tz_convert("UTC")
            et = ts.tz_convert(NY)
            sp_col = np.where(np.isin(et.hour * 60 + et.minute, SPEC["fill_minutes"]), sp, 99.0)   # only fill bars carry it
            pd.DataFrame({"ts": ts, "spread_bps_twa": sp_col}).to_parquet(root / "_qstaging" / t / "2024-03-01.parquet")
        meds = {t: summary(half_spreads(root, t))["median"] for t in ("TECL", "SOXL", "UPRO")}
        assert meds == {"TECL": 3.0, "SOXL": 2.0, "UPRO": 1.0}, meds
        h = half_spreads(root, "TECL")
        assert len(h) == 2 and set(h.index.strftime("%H:%M")) == {"10:00", "15:30"}, h
    c = costs({"TECL": 3.0, "SOXL": 2.0, "UPRO": 2.0})
    assert c["TECL"] == {"direct": 3.0, "scaled": 1.59} and c["SOXL"]["scaled"] == 1.06, c
    import intraday_batch29 as B29
    base = {s: B27._fake_bars(40 + i, 250, 0.0) for i, s in enumerate(B186.SPEC["sleeves"])}
    mats = {s: B27.day_matrices(b) for s, b in base.items()}
    mats.update({x: B27.day_matrices(B29._lev_bars(base[s], 3.0)) for s, x in B186.SPEC["sleeves"].items()})
    idx = mats["XLK"]["days"]
    lo, hi = rescore(mats, idx, {"TECL": 1.0, "SOXL": 1.0}), rescore(mats, idx, {"TECL": 5.0, "SOXL": 5.0})
    assert lo.sum() > hi.sum()
    print(json.dumps({"costs": c}))
    print("selftest ok")


if __name__ == "__main__":
    main()
