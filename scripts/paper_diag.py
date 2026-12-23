"""Check on the paper record's two stock books (Dec 4 2026): resid_rev_weekly_x +4.2% and resid_mom_monthly_x +4.1% after
three sessions looked too large for long-short books. Reads the cached stock bars paper_track.py wrote (no stock fetch;
ETF bars are fetched as paper_track does), rebuilds both books' targets with their frozen rules, and prints for each
tracked session: the book's return, gross long/short, and the ten names that moved it most (weight held, the name's
return that day, its closes around the day), plus any name in the pool whose close moved more than 25% in one day.
Writes nothing. Run from ~/abg-next:  .venv/bin/python scripts/paper_diag.py
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import paper_track as PT  # noqa: E402


def main() -> None:
    import httpx
    import stock_ls_batch as S4
    import stock_ls_batch6 as S6
    from abg.config import Settings
    from etf_books_batch import SECTORS
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit("refusing to run against the live data directory")
    cache = data / "research" / "paper"
    C, V = pd.read_pickle(cache / "stock_close_v2.pkl"), pd.read_pickle(cache / "stock_volume_v2.pkl")
    ah = {"APCA-API-KEY-ID": s.alpaca_key_id or "", "APCA-API-SECRET-KEY": s.alpaca_secret_key or ""}
    with httpx.Client(timeout=60.0) as cl:
        px = PT.bars(cl, ah, ["SPY", "TLT"] + SECTORS, PT.SIZE_FROM)
    today = pd.Timestamp(dt.date.today())
    C = C[C.index < today]
    V = V.reindex_like(C)
    E, spy = px[SECTORS].reindex(C.index), px["SPY"].reindex(C.index)
    s4 = copy.deepcopy(S4.SPEC)
    s4["books"] = copy.deepcopy(S6.SPEC["batch4_books"])
    tg, _ = S4.build_books(C, V, E, spy, s4)
    R = C[next(iter(tg.values())).columns].pct_change(fill_method=None)
    track = R.index[R.index >= pd.Timestamp(PT.TRACK_FROM)]
    print(json.dumps({"cache_rows": int(len(C)), "cache_last": str(C.index[-1].date()), "symbols": int(C.shape[1]),
                      "tracked_sessions": [str(d.date()) for d in track]}))
    big = R.loc[track].stack()
    big = big[big.abs() > 0.25]
    print("POOL_MOVES_OVER_25PCT " + json.dumps({f"{d.date()} {n}": round(float(v), 4) for (d, n), v in big.items()}))
    for new, old in S6.SPEC["books_from_batch4"].items():
        lag = s4["books"][old]["lag"]
        held = tg[old].ffill().shift(lag + 1)        # decided on a close, traded `lag` sessions later, earns the session after
        print(f"== {new} (lag {lag}); decision rows in the last 30 sessions: "
              f"{[str(d.date()) for d in tg[old].dropna(how='all').index[-6:]]}")
        for d in track:
            w = held.loc[d].dropna()
            w = w[w != 0]
            r = R.loc[d, w.index]
            c = (w * r).dropna()
            top = c.abs().sort_values(ascending=False).index[:10]
            i = C.index.get_loc(d)
            print(json.dumps({"day": str(d.date()), "approx_book_ret_ex_costs": round(float(c.sum()), 5),
                              "long": round(float(w[w > 0].sum()), 3), "short": round(float(w[w < 0].sum()), 3),
                              "names_held": int(len(w)), "names_no_return": int(r.isna().sum()),
                              "top": [{"sym": n, "w": round(float(w[n]), 4), "ret": round(float(R.loc[d, n]), 4),
                                       "contrib": round(float(c[n]), 5),
                                       "closes": [round(float(x), 2) for x in C[n].iloc[max(0, i - 2):i + 2]]} for n in top]}))


if __name__ == "__main__":
    main()
