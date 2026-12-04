"""Close-to-goal watchlist: forward paper record (Toluwani, Dec 4 2026: "close to goal performers", Sharpe 0.8 or more
in back-test after costs; paper only, labelled untested, no money, no desk change). Runs on the laptop data route.

Tiers (docs/29): goal 1.2 (pass bars + holdout), kept 1.0, close to goal 0.8 (watch and learn; t at least 2).
Watched here, each frozen exactly as its batch tested it, scored only from TRACK_FROM:
  blend_v10        batch 10: vol_managed_spy + auction_cycle_tlt + fomc_drift_spy + fomc_cycle_spy + vix_term_spy,
                   batch 3's blend rule (back-test 0.858 after batch 15's flat-book fix; 0.812 before)
  bond_me_ief_lqd  batch 5: IEF and LQD half each over the last five sessions of each month (back-test 0.828, t 2.55;
                   a sibling of tlt_month_end, which did not hold up on the holdout)
Bars before TRACK_FROM are read only to size the blend and set signals; none of those days is scored.

  python scripts/laptop_paper.py          (DAISY_RESEARCH_DATA as for the batches; refreshes the bars)
Writes <DAISY_RESEARCH_DATA>/paper/<book>.json and .csv. Research, not advice.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from etf_books_batch import blend, month_pos  # noqa: E402
from flow_batch5 import SPEC as B5, held_book  # noqa: E402
import laptop_data as LD  # noqa: E402
import laptop_batch9 as B9  # noqa: E402
import laptop_batch10 as B10  # noqa: E402

TRACK_FROM = "2026-12-01"
BACKTEST = {"blend_v10": 0.858, "bond_me_ief_lqd": 0.828, "fixed_halfB_v10": 0.998, "allocator_halfB_v10": 1.047}   # blend_v10: batch 15 corrected rerun (was 0.812)
LABEL = "close to goal (Sharpe 0.8 or more in back-test, under the 1.0 kept floor and the 1.2 goal); paper only, untested forward"


def score(r: pd.Series, rf: pd.Series, name: str) -> dict:
    r = r.dropna()
    if r.empty:
        return {"sessions": 0, "note": "no sessions yet"}
    ex = r - rf.reindex(r.index).fillna(0.0)
    eq = (1 + r).cumprod()
    sh = float(ex.mean() / ex.std() * math.sqrt(252)) if len(r) > 20 and ex.std() > 0 else None
    return {"sessions": int(len(r)), "from": str(r.index[0].date()), "to": str(r.index[-1].date()),
            "total_return": round(float(eq.iloc[-1] - 1), 5), "sharpe_so_far": None if sh is None else round(sh, 2),
            "max_drawdown": round(float((eq / eq.cummax().clip(lower=1.0) - 1).min()), 4), "backtest_sharpe": BACKTEST[name],
            "note": "a Sharpe over a few months says almost nothing"}


def main() -> None:
    syms = sorted(set(B9.SPEC["symbols"] + B10.SPEC["symbols"] + ["LQD"]))
    close = LD.closes(syms, refresh=True)
    close = close[close["SPY"].notna()]
    import datetime as dt
    from zoneinfo import ZoneInfo
    now = dt.datetime.now(ZoneInfo("America/New_York"))
    if len(close) and close.index[-1].date() >= now.date() and now.time() < dt.time(16, 15):
        close = close.iloc[:-1]                 # today's bar is a live intraday price until the close: score finished sessions only
    tb = LD.tbill(refresh=True)
    rf = tb.reindex(close.index).ffill().fillna(0.0) / 252
    b9, _ = B9.build(close[B9.SPEC["symbols"]], rf, B9.auctions(refresh=True), B9.fomc(refresh=True), B9.SPEC)
    b10, _ = B10.build(close[B10.SPEC["symbols"]], rf, B9.fomc(), B10.SPEC)
    parts = pd.concat([b9[["vol_managed_spy", "auction_cycle_tlt", "fomc_drift_spy"]], b10[["fomc_cycle_spy", "vix_term_spy"]]], axis=1)
    bl = blend(parts, rf, B10.SPEC["blend"])
    ret = close[["IEF", "LQD"]].pct_change(fill_method=None)
    b = B5["books"]["bond_me_ief_lqd"]
    _, e_pos = month_pos(close.index)
    W = pd.DataFrame({c: np.where(e_pos < b["hold_last"], b["assets"][c], 0.0) for c in b["assets"]}, index=close.index)
    bond = held_book(ret, W, rf, B5["bps"], B5["borrow_pa"])
    halfb = {}
    try:                                    # batch 18's half-B mixes (8 non-SPY books); pass v3.2 significance, report only
        import hashlib
        import laptop_batch18 as B18
        import laptop_recheck as RC
        cl2 = LD.closes(sorted(set(RC.B9.SPEC["symbols"] + RC.B10.SPEC["symbols"] + RC.B12.SPEC["symbols"] + ["SPY", "TLT", "IEF", "LQD"])), refresh=True)
        cl2 = cl2[cl2["SPY"].notna() & (cl2.index <= close.index[-1])]     # same finished sessions as above
        rf2 = tb.reindex(cl2.index).ffill().fillna(0.0) / 252
        bks = RC.all_books(cl2, rf2)
        cols = [b for b in bks.columns if int(hashlib.sha256(b.encode()).hexdigest()[-1], 16) % 2 == 1]
        v = B18.SPEC["risk_levels"]["v10"]
        halfb["fixed_halfB_v10"] = B18.scaled_mix(bks[cols], rf2, None, v["target_vol"], v["gross_cap"])["ret"]
        halfb["allocator_halfB_v10"] = B18.scaled_mix(bks[cols], rf2, B18.allocator_weights(bks[cols], rf2, B18.states(cl2)),
                                                      v["target_vol"], v["gross_cap"])["ret"]
        halfb_parts = cols
    except Exception as e:
        print(json.dumps({"half_b": "failed", "error": f"{type(e).__name__}: {str(e)[:200]}"}))
        halfb_parts = []
    out = LD.DATA / "paper"
    out.mkdir(parents=True, exist_ok=True)
    cut = pd.Timestamp(TRACK_FROM)
    summary = {}
    for name, r, extra in (("blend_v10", bl["ret"], {"parts": list(parts.columns), "gross_now": round(float(bl["gross"].iloc[-1]), 3)}),
                           ("bond_me_ief_lqd", bond, {"assets": b["assets"]}),
                           *((k, r_, {"parts": halfb_parts, "tier": "passes v3.2 significance (report only); watch",
                                      "label": "8 non-SPY books, batch 18; 2024-on 0.77 vs SPY 0.81, so it misses the SPY floor; paper only"})
                             for k, r_ in halfb.items())):
        tr = r[r.index >= cut]
        rec = {"book": name, "tier": "close_to_goal", "label": LABEL, "paper_only": True, "track_from": TRACK_FROM,
               "last_bar": str(close.index[-1].date()), **score(tr, rf.reindex(tr.index).fillna(0.0) if len(tr) else rf, name), **extra}
        (out / f"{name}.json").write_text(json.dumps(rec, indent=1, default=str))
        tr.dropna().rename("ret").to_csv(out / f"{name}.csv", header=True)
        summary[name] = {k: rec.get(k) for k in ("sessions", "total_return", "sharpe_so_far", "max_drawdown")}
    print(json.dumps({"last_bar": str(close.index[-1].date()), "books": summary}, default=str))


if __name__ == "__main__":
    main()
