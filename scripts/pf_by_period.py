"""Profit factor by period for the best books (report only, 0 trials; Toluwani's question, Dec 6 2026 10:57 AM ET).

For each series: (a) per-month PF = gross daily gains / gross daily losses INSIDE each calendar month, then the mean
(months with no losing day left out and counted), median and the share of months at or above 1x; (b) per-year PF = the
same inside each calendar year, listed by year, with mean and median; (c) the whole-period PF on monthly returns and on
daily returns (the v3.3 goal uses the monthly one). Window: 2020-01-01 to the last stored bar; SPY on the same days.
  cd ~/abg-next && .venv/bin/python scripts/pf_by_period.py fingerprint | run   (or the batch runner, 0 trials)
Writes <data>/research/books/pf_by_period.json and pf_by_period.csv. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import profit_factor_report as PF  # noqa: E402

SPEC = {"report": "pf_by_period", "since": "2020-01-01", "trials_added": 0,
        "series": {"formd20_short": "batch30_formd20_short.csv", "blend_v32_hindsight": "batch32_blend_v32.csv", "blend_v30": "batch30_blend_v30.csv",
                   "blend_v29_hindsight": "batch29_blend_v29.csv", "blend_v25a_hindsight": "batch25_blend_v25a.csv", "blend_v24": "batch24_blend_v24.csv",
                   "blend_v23": "batch23_blend_v23.csv", "unreg_sale20_short": "batch24_unreg_sale20_short.csv",
                   "late_filer20_short": "batch22_late_filer20_short.csv", "noise_lev_long": "batch29_noise_lev_long.csv"}}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def by_period(r: pd.Series, freq: str) -> dict:
    g = r.groupby(r.index.to_period(freq))
    vals = {str(k): PF.profit_factor(v) for k, v in g if len(v) >= 3}
    fin = [v for v in vals.values() if v is not None and v != float("inf")]
    inf = sum(1 for v in vals.values() if v == float("inf"))
    s = pd.Series(fin, dtype=float)
    return {"periods": len(vals), "no_losing_day_periods": inf, "mean": round(float(s.mean()), 3) if len(s) else None,
            "median": round(float(s.median()), 3) if len(s) else None, "share_at_or_above_1x": round(float(sum(1 for v in vals.values() if v is None or v >= 1) / len(vals)), 3) if vals else None,
            "values": {k: (round(v, 3) if v not in (None, float("inf")) else ("inf" if v == float("inf") else None)) for k, v in vals.items()}}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/pf_by_period.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "trials_added": 0}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().pct_change(fill_method=None).dropna()
    since = pd.Timestamp(SPEC["since"])
    out, rows, missing = {"report": SPEC["report"], "fingerprint": fingerprint(), "since": SPEC["since"], "series": {}}, [], []
    done_spy = False
    for name, f in SPEC["series"].items():
        p = folder / f
        if not p.exists():
            missing.append(f)
            continue
        r = pd.read_csv(p, index_col=0, parse_dates=True)["ret"].dropna()
        r = r[(r.index >= since) & r.index.isin(spy.index)]
        if len(r) < 252:
            missing.append(f"{f} (short)")
            continue
        series = {name: r}
        if not done_spy:
            series["SPY"] = spy[(spy.index >= since) & (spy.index <= r.index[-1])]
            done_spy = True
        for nm, x in series.items():
            m = PF.monthly(x)
            ent = {"from": str(x.index[0].date()), "to": str(x.index[-1].date()), "whole_period_pf_monthly": PF.profit_factor(m),
                   "whole_period_pf_daily": PF.profit_factor(x), "per_month": by_period(x, "M"), "per_year": by_period(x, "Y"),
                   "cagr": PF.cagr(x), "max_dd": PF.max_dd(x)}
            out["series"][nm] = ent
            rows.append({"series": nm, "from": ent["from"], "to": ent["to"], "pf_monthly_whole": ent["whole_period_pf_monthly"],
                         "pf_daily_whole": ent["whole_period_pf_daily"], "per_month_mean": ent["per_month"]["mean"], "per_month_median": ent["per_month"]["median"],
                         "months_at_or_above_1x": ent["per_month"]["share_at_or_above_1x"], "months_no_losing_day": ent["per_month"]["no_losing_day_periods"],
                         "per_year_mean": ent["per_year"]["mean"], "per_year_median": ent["per_year"]["median"], "worst_year_pf": min(
                             (v for v in ent["per_year"]["values"].values() if isinstance(v, float)), default=None),
                         **{f"y{k}": v for k, v in ent["per_year"]["values"].items()}, "cagr": ent["cagr"], "max_dd": ent["max_dd"]})
    out["missing"] = missing
    (folder / "pf_by_period.json").write_text(json.dumps(out, indent=1, default=str))
    pd.DataFrame(rows).to_csv(folder / "pf_by_period.csv", index=False)
    print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "missing": missing}))
    for row in rows:
        print("PF " + json.dumps(row, default=str))


if __name__ == "__main__":
    main()
