"""Profit factor beside Sharpe for the strategies found so far: report only, zero trials, nothing selected.

Toluwani asked Dec 5 2026 whether profit factor (gross gains / gross losses, target 1x-2x) should replace Sharpe as the
standard, and to run the earlier strategies on it. This re-scores the STORED return series (research/books/*.csv, the
same files the batches wrote; SPY from the bar store) and the saved ORB card; it fetches nothing new, changes no rule
and adds no trial. Profit factor is computed three ways where the data allows: on daily returns, on calendar-month
returns, and per trade (ORB only: the day books trade once a day, so daily = per trade for them). Windows: full stored
history and 2020-on. Beside each: Sharpe (excess over T-bills), return a year, worst drawdown, and SPY on the same days.

  cd ~/abg-next && .venv/bin/python scripts/profit_factor_report.py fingerprint | run   (or the batch runner)
Writes <data>/research/books/profit_factor_report.json, profit_factor_report.csv and profit_factor_regrade.csv (every stored series). Research, not advice.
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

SPEC = {
    "report": "profit_factor_report", "trials_added": 0, "recent_from": "2020-01-01",
    "pf_rule_to_compare": {"daily_min": 1.5, "monthly_min": 1.5, "why": "Toluwani's '1x to 2x' ask, read at its middle"},
    "rule_grid": {"pf_daily": [1.1, 1.2, 1.3, 1.5], "pf_monthly": [1.5, 1.75, 2.0, 2.5], "dd_guard": -0.20, "beat_spy_pf": True},
    "regrade_globs": ["etf3_book_*.csv", "flow5_book_*.csv", "batch*_*.csv", "exam_*_*.csv"],
    # name -> file patterns under research/books, first match wins
    "series": {
        "blend_v25a": ["batch25_blend_v25a.csv"], "blend_v24": ["batch24_blend_v24.csv"], "blend_v23": ["batch23_blend_v23.csv"],
        "blend_flow_long": ["*blend_flow_long*.csv"], "blend_v6_clean": ["*blend_v6_clean*.csv", "batch21_blend_v6*.csv"],
        "unreg_sale20_short": ["batch24_unreg_sale20_short.csv"], "late_filer20_short": ["batch22_late_filer20_short.csv"],
        "dilution20_short": ["batch24_dilution20_short.csv"],
        "tlt_month_end": ["etf3_book_tlt_month_end.csv"], "rebal_flow_ls": ["flow5_book_rebal_flow_ls.csv"],
        "bond_me_ief_lqd": ["*bond_me_ief_lqd*.csv"],
        "ens_ls (batch 26)": ["batch26_ens_ls.csv"], "blend_v26": ["batch26_blend_v26.csv"],
        "lasthalf_rod (batch 27)": ["batch27_lasthalf_rod.csv"], "lasthalf_fh (batch 27)": ["batch27_lasthalf_fh.csv"],
        "noise_long (batch 27)": ["batch27_noise_long.csv"], "noise_both (batch 27)": ["batch27_noise_both.csv"],
        "gap_fade (batch 27)": ["batch27_gap_fade.csv"], "blend_v27": ["batch27_blend_v27.csv"],
    },
    "per_trade": ["lasthalf_rod (batch 27)", "lasthalf_fh (batch 27)", "noise_long (batch 27)", "noise_both (batch 27)", "gap_fade (batch 27)"],
    "orb_card": "research_bot/search/orb_quality_retest.json",
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def profit_factor(r: pd.Series) -> float | None:
    r = r.dropna()
    g, l = float(r[r > 0].sum()), float(-r[r < 0].sum())
    if len(r) == 0 or (g == 0 and l == 0):
        return None
    return round(g / l, 3) if l > 0 else float("inf")


def monthly(r: pd.Series) -> pd.Series:
    return (1 + r.dropna()).groupby(r.dropna().index.to_period("M")).prod() - 1


def sharpe(ex: pd.Series, periods: int = 252) -> float | None:
    ex = ex.dropna()
    if len(ex) < 20 or ex.std() == 0:
        return None
    return round(float(ex.mean() / ex.std() * np.sqrt(periods)), 3)


def cagr(r: pd.Series) -> float | None:
    r = r.dropna()
    if len(r) < 20:
        return None
    yrs = (r.index[-1] - r.index[0]).days / 365.25
    return round(float((1 + r).prod() ** (1 / yrs) - 1), 4) if yrs > 0 else None


def max_dd(r: pd.Series) -> float | None:
    r = r.dropna()
    if len(r) == 0:
        return None
    eq = (1 + r).cumprod()
    return round(float((eq / eq.cummax() - 1).min()), 4)


def block(r: pd.Series, spy: pd.Series, rf: pd.Series) -> dict:
    """One window's numbers for a daily return series and SPY on the same days."""
    r = r.dropna()
    s = spy.reindex(r.index)
    f = rf.reindex(r.index).fillna(0.0)
    m, ms = monthly(r), monthly(s)
    return {"from": str(r.index[0].date()), "to": str(r.index[-1].date()), "days": int(len(r)),
            "pf_daily": profit_factor(r), "pf_monthly": profit_factor(m), "sharpe": sharpe(r - f), "cagr": cagr(r), "max_dd": max_dd(r),
            "win_days": round(float((r > 0).mean()), 3), "win_months": round(float((m > 0).mean()), 3) if len(m) else None,
            "spy": {"pf_daily": profit_factor(s), "pf_monthly": profit_factor(ms), "sharpe": sharpe(s - f), "cagr": cagr(s), "max_dd": max_dd(s)}}


def orb_block(card: dict) -> dict | None:
    """Per-trade and per-month profit factor of the saved ORB card (R multiples), when its trades or months are stored."""
    full = card.get("7_full") or card
    trades = full.get("trades") or card.get("trades") or []
    rs = [float(t.get("real_r", t.get("r"))) for t in trades if isinstance(t, dict) and (t.get("real_r") is not None or t.get("r") is not None)]
    by = ((full.get("splits") or {}).get("by_month")) or {}
    out = {"trades": len(rs), "months": len(by)}
    if rs:
        x = pd.Series(rs)
        out["pf_per_trade"] = profit_factor(x)
        out["win_rate"] = round(float((x > 0).mean()), 3)
        out["avg_r"] = round(float(x.mean()), 3)
    if by:
        mm = pd.Series({k: float((v or {}).get("sum_r", 0.0)) for k, v in by.items()}).sort_index()
        out["pf_monthly_r"] = profit_factor(mm)
        rec = mm[mm.index >= "2020-01"]
        out["pf_monthly_r_2020on"] = profit_factor(rec) if len(rec) else None
    return out if (rs or by) else None


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/profit_factor_report.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "trials_added": 0}))
        return
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy_ret = spy.pct_change(fill_method=None).dropna()
    rf = tbill(data / "research" / "dtb3.csv").reindex(spy_ret.index).ffill().fillna(0.0) / 252
    rec_from = pd.Timestamp(SPEC["recent_from"])
    res = {"report": SPEC["report"], "fingerprint": fingerprint(), "trials_added": 0, "as_of": str(pd.Timestamp.today().date()), "series": {}, "missing": []}
    rows = []
    for name, pats in SPEC["series"].items():
        f = next((m for p in pats for m in sorted(folder.glob(p))), None)
        if f is None:
            res["missing"].append(name)
            continue
        r = pd.read_csv(f, index_col=0, parse_dates=True).iloc[:, 0].astype(float).dropna()
        r = r[r.index.isin(spy_ret.index)]
        ent = {"file": f.name, "full": block(r, spy_ret, rf), "recent": block(r[r.index >= rec_from], spy_ret, rf) if (r.index >= rec_from).sum() > 20 else None}
        if name in SPEC["per_trade"]:
            ent["per_trade_note"] = "one trade a day: the daily profit factor is the per-trade profit factor"
        res["series"][name] = ent
        for w in ("full", "recent"):
            b = ent.get(w)
            if b:
                rows.append({"series": name, "window": w, **{k: b[k] for k in ("from", "to", "pf_daily", "pf_monthly", "sharpe", "cagr", "max_dd", "win_months")},
                             **{f"spy_{k}": b["spy"][k] for k in ("pf_daily", "pf_monthly", "sharpe", "cagr")}})
    spy_full = block(spy_ret, spy_ret, rf)
    res["series"]["SPY"] = {"file": "bar store", "full": spy_full, "recent": block(spy_ret[spy_ret.index >= rec_from], spy_ret, rf)}
    for w in ("full", "recent"):
        b = res["series"]["SPY"][w]
        rows.append({"series": "SPY", "window": w, **{k: b[k] for k in ("from", "to", "pf_daily", "pf_monthly", "sharpe", "cagr", "max_dd", "win_months")}})
    card_f = data / SPEC["orb_card"]
    res["orb"] = orb_block(json.loads(card_f.read_text())) if card_f.exists() else None
    if res["orb"] is None:
        res["orb"] = "not in data"
    # before/after: who clears a profit-factor rule at 1.5 (daily and monthly, 2020-on) beside the Sharpe tiers
    cmp = {}
    for name, ent in res["series"].items():
        b = ent.get("recent") or ent.get("full")
        if b:
            cmp[name] = {"pf_daily": b["pf_daily"], "pf_monthly": b["pf_monthly"], "sharpe": b["sharpe"],
                         "pf_daily_ge_1_5": None if b["pf_daily"] is None else bool(b["pf_daily"] >= SPEC["pf_rule_to_compare"]["daily_min"]),
                         "pf_monthly_ge_1_5": None if b["pf_monthly"] is None else bool(b["pf_monthly"] >= SPEC["pf_rule_to_compare"]["monthly_min"]),
                         "sharpe_ge_1_2": None if b["sharpe"] is None else bool(b["sharpe"] >= 1.2), "sharpe_ge_1_0": None if b["sharpe"] is None else bool(b["sharpe"] >= 1.0)}
    res["rule_compare_2020on"] = cmp
    # regrade of every stored series (one row per file): profit factor beside Sharpe, 2020-on and full, plus the rule grid
    seen, regrade = set(), {}
    for g in SPEC["regrade_globs"]:
        for f in sorted(folder.glob(g)):
            if f.name in seen or f.name.endswith("_monthly.csv"):
                continue
            seen.add(f.name)
            try:
                r = pd.read_csv(f, index_col=0, parse_dates=True).iloc[:, 0].astype(float).dropna()
            except Exception as e:  # not a return series
                continue
            r = r[r.index.isin(spy_ret.index)]
            if len(r) < 252 or r.abs().max() > 0.5:
                continue
            full_b = block(r, spy_ret, rf)
            rec_b = block(r[r.index >= rec_from], spy_ret, rf) if (r.index >= rec_from).sum() > 252 else None
            b = rec_b or full_b
            grid = {f"pf_daily>={x:g}": bool((b["pf_daily"] or 0) >= x) for x in SPEC["rule_grid"]["pf_daily"]}
            grid.update({f"pf_monthly>={x:g}": bool((b["pf_monthly"] or 0) >= x) for x in SPEC["rule_grid"]["pf_monthly"]})
            grid["beats_spy_pf_monthly"] = bool((b["pf_monthly"] or 0) > (b["spy"]["pf_monthly"] or 0))
            grid["dd_guard"] = bool((b["max_dd"] or -1) >= SPEC["rule_grid"]["dd_guard"])
            regrade[f.stem] = {"window_used": "recent" if rec_b else "full", "full": full_b, "recent": rec_b, "rule_grid": grid}
    res["regrade"] = regrade
    reg_rows = [{"series": k, "window": v["window_used"], **{x: (v["recent"] or v["full"])[x] for x in ("from", "to", "pf_daily", "pf_monthly", "sharpe", "cagr", "max_dd")},
                 "spy_pf_monthly": (v["recent"] or v["full"])["spy"]["pf_monthly"], "spy_sharpe": (v["recent"] or v["full"])["spy"]["sharpe"],
                 "spy_cagr": (v["recent"] or v["full"])["spy"]["cagr"], **v["rule_grid"]} for k, v in regrade.items()]
    pd.DataFrame(reg_rows).to_csv(folder / "profit_factor_regrade.csv", index=False)
    (folder / "profit_factor_report.json").write_text(json.dumps(res, indent=1, default=str))
    pd.DataFrame(rows).to_csv(folder / "profit_factor_report.csv", index=False)
    print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "missing": res["missing"], "orb": res["orb"]}, default=str))
    for row in rows:
        print(json.dumps(row, default=str))
    print("RULE_COMPARE " + json.dumps(cmp, default=str))
    print("REGRADE_COUNT " + json.dumps({"series": len(regrade), "files_seen": len(seen)}))
    for row in reg_rows:
        print("REGRADE " + json.dumps(row, default=str))


if __name__ == "__main__":
    main()
