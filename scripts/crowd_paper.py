"""Paper engine for batch 57's crowd_guard63_short (rules frozen; used by scripts/paper_track.py for blend_v58).

Same rules as scripts/squeeze_guard_batch57.py's base book: supply events (Form D, 8-K 3.02, NT late filings) plus 2x
FINRA short-volume bursts (batch 42's sv_spike rule) counted over 126 sessions, names with score >= 2 among eligible
pool names ($5, $2m median dollar volume over 63 sessions), short weights by score, long SPY, monthly rebalance,
batch 53's engine (10% vol target over 63 sessions, gross cap 2, stocks 10 bps + 5%/yr borrow, ETF 3 bps); flat for the
coming month when the pool's 63-session equal-weight return beats SPY's by more than 15% at the rebalance.

Paper differences, stated: only the last `sessions` sessions are rebuilt (enough for every window), and the FINRA daily
files after the stored archive are fetched here (cdn.finra.org, pool rows only, a .missing marker on a failed day).
Untested on live data until the first paper run. Research, not advice.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import finra_shvol_batch42 as B42  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import squeeze_guard_batch57 as B57  # noqa: E402
from etf_books_batch import period_end  # noqa: E402
from supply_rank_batch54 import book_returns, event_counts  # noqa: E402

SESSIONS = 750


def fetch_recent(s, data: Path, keep: set[str], last: pd.Timestamp, days_back: int = 45) -> dict:
    """FINRA CNMSshvol files for business days in the last `days_back` calendar days up to `last` not yet cached."""
    import httpx
    from abg.stocks.feeds import EDGAR_UA
    out = data / "research" / "finra_shvol"
    out.mkdir(parents=True, exist_ok=True)
    rep = {"fetched": 0, "cached": 0, "missing": 0}
    sh = {"User-Agent": getattr(s, "stocks_edgar_user_agent", None) or EDGAR_UA}
    with httpx.Client(timeout=60.0, follow_redirects=True) as cl:
        for d in pd.bdate_range(last - pd.Timedelta(days=days_back), last):
            ymd = d.strftime("%Y%m%d")
            f, miss = out / f"CNMSshvol{ymd}.csv", out / f"CNMSshvol{ymd}.missing"
            if f.exists():
                rep["cached"] += 1
                continue
            if miss.exists() and d < last - pd.Timedelta(days=5):      # recent misses are retried (file may be late)
                rep["missing"] += 1
                continue
            try:
                r = cl.get(B42.SPEC["finra"]["url"].format(ymd=ymd), headers=sh)
            except Exception:  # noqa: BLE001
                r = None
            if r is None or r.status_code != 200 or "|" not in r.text[:200]:
                miss.write_text(str(r.status_code if r is not None else "error"))
                rep["missing"] += 1
                continue
            B42.parse_shvol(r.text, keep).to_csv(f, index=False)
            rep["fetched"] += 1
    return rep


def load_recent(data: Path, C: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    files = [f for f in sorted((data / "research" / "finra_shvol").glob("CNMSshvol*.csv")) if f.stem[-8:] >= C.index[0].strftime("%Y%m%d")]
    parts = [p for p in (pd.read_csv(f, dtype={"symbol": str}) for f in files) if len(p)]
    df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["date", "symbol", "short", "total"])
    df["date"] = pd.to_datetime(df["date"])
    df = df[df["symbol"].isin(C.columns)]
    S = df.pivot_table(index="date", columns="symbol", values="short", aggfunc="sum").reindex(index=C.index, columns=C.columns)
    T = df.pivot_table(index="date", columns="symbol", values="total", aggfunc="sum").reindex(index=C.index, columns=C.columns)
    have = C.index.isin(pd.DatetimeIndex(sorted(set(df["date"]))))
    S.loc[have], T.loc[have] = S.loc[have].fillna(0.0), T.loc[have].fillna(0.0)
    return S, T


def book(C: pd.DataFrame, V: pd.DataFrame, spy: pd.Series, rf: pd.Series, supply: pd.DataFrame, S: pd.DataFrame, T: pd.DataFrame) -> tuple[pd.Series, dict]:
    """crowd_guard63_short on C's calendar. supply: frame with symbol, date. Returns (net daily return, info)."""
    f, en, base, mk = B57.SPEC["filters"], B57.SPEC["engine"], B57.SPEC["base"], B57.SPEC["markers"]["ew63x"]
    idx = C.index
    spy = spy.reindex(idx).ffill()
    bev, _ = B42.all_events(S, T, C, V)
    bursts = bev["sv_spike"][["symbol", "date"]]
    sup = supply[["symbol", "date"]].assign(date=lambda d: pd.to_datetime(d["date"])).drop_duplicates(["symbol", "date"])
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    elig_stock = (B22.quoted_frame(C) >= f["min_price"]) & (dv >= f["min_dollar_volume"])
    cols = C.columns.append(pd.Index(["SPY"]))
    elig = elig_stock.reindex(columns=cols).fillna(False)
    R = pd.concat([C, spy.rename("SPY")], axis=1).pct_change(fill_method=None)
    bps_col = pd.Series({c: (en["bps"]["etf"] if c == "SPY" else en["bps"]["stock"]) for c in cols})
    borrow_col = pd.Series({c: (0.0 if c == "SPY" else en["borrow_pa"]) for c in cols})
    reb = period_end(idx, en["rebalance"])
    ew = C.pct_change(fill_method=None).where(elig_stock.shift(1).fillna(False)).mean(axis=1).fillna(0.0)
    cum = (1 + ew).rolling(mk["window"]).apply(np.prod, raw=True) - 1 - (spy / spy.shift(mk["window"]) - 1)
    aside = (cum > mk["threshold"]).fillna(False)
    s126 = event_counts(sup, idx, C.columns, base["window"]).reindex(columns=cols).fillna(0.0)
    b126 = event_counts(bursts, idx, C.columns, base["window"]).reindex(columns=cols).fillna(0.0)
    score = base["supply_w"] * s126 + base["burst_w"] * b126
    W, inf = B57.weights(score, elig & (score >= base["min_score"]), reb, base["weight"], cols, aside)
    net, _ = book_returns(W, R, rf.reindex(idx).fillna(0.0), bps_col, borrow_col, en["vol_target_pa"], en["vol_window"], en["gross_cap"])
    last = W.dropna(how="all")
    inf.update({"stand_aside_now": bool(aside.iloc[-1]), "pool_minus_spy_63": round(float(cum.iloc[-1]), 4) if pd.notna(cum.iloc[-1]) else None,
                "short_names_now": int((last.iloc[-1] < 0).sum()) if len(last) else 0, "bursts": int(len(bursts)), "supply_events": int(len(sup))})
    return net, inf


def selftest() -> None:
    import inspect
    src = inspect.getsource(B57.main)
    for frag in ("markers[b[\"guard\"]]", "base[\"supply_w\"] * sup126 + base[\"burst_w\"] * bur126", "book_returns(W, R, rf, bps_col, borrow_col"):
        assert frag in src, f"batch 57 changed: {frag}"
    assert B57.SPEC["books"]["crowd_guard63_short"] == {"kind": "base", "guard": "ew63x"}
    print("selftest ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["selftest"]:
        selftest()
    else:
        sys.exit("usage: python scripts/crowd_paper.py selftest (used by paper_track)")
