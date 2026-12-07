"""Example trades of formd20_short (report only, 0 trials): one event per half-year, chosen by a fixed rule, no selection.

    cd ~/abg-next && .venv/bin/python scripts/formd_examples.py fingerprint | run

For each half-year from 2016H2 to 2025H1 it takes the Form D event of batch 30 whose 20-session median dollar volume is
the median among that half-year's eligible events (the most ordinary trade, not the best or the worst), and prints the
ticker, filing date, entry session (close of the first session after the filing), the stock's return over the 20-session
hold, SPY's return over the same sessions, and the hedged result (short stock, long SPY). Also prints the ten largest
gains and losses by event for context. Reads the stored event index and bars only; nothing new is tested.
Writes <data>/research/books/formd_examples.json. Research, not advice.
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
import run_guard as RG  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402
import sec_supply_batch30 as B30  # noqa: E402

SPEC = {"report": "formd_examples", "of": "formd20_short", "rule": "median dollar-volume event per half-year", "hold": 20, "trials_added": 0}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/formd_examples.py fingerprint | run")
    if argv[0] == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint(), "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    from abg.stocks.store import BarStore
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    clean = data / "research" / "wide_clean"
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    cut = pd.Timestamp(B22.SPEC["holdout_from"])
    C, V = C[C.index < cut], V[V.index < cut]
    idx = C.index
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"])
    ev, _ = B30.all_events(data, sic, kept)
    e = ev["form_d"]
    e = e[e["date"] < cut]
    f = B22.SPEC["filters"]
    dv = (C * V).rolling(f["dv_window"], min_periods=f["dv_window"]).median()
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index().reindex(idx).ffill()
    h = SPEC["hold"]
    rows = []
    for sym, d in zip(e["symbol"], e["date"]):
        if sym not in C.columns:
            continue
        k = idx.searchsorted(d, side="right")
        if k >= len(idx) or k + h >= len(idx):
            continue
        p0, p1 = C[sym].iloc[k], C[sym].iloc[k + h]
        if not (pd.notna(p0) and pd.notna(p1) and p0 >= f["min_price"] and pd.notna(dv[sym].iloc[k]) and dv[sym].iloc[k] >= f["min_dollar_volume"]):
            continue
        s0, s1 = spy.iloc[k], spy.iloc[k + h]
        rows.append({"symbol": sym, "filed": str(d.date()), "entry": str(idx[k].date()), "exit": str(idx[k + h].date()),
                     "dollar_volume_m": round(float(dv[sym].iloc[k]) / 1e6, 2), "entry_price": round(float(p0), 2),
                     "stock_return": round(float(p1 / p0 - 1), 4), "spy_return": round(float(s1 / s0 - 1), 4),
                     "hedged_short_result": round(float(-(p1 / p0 - 1) + (s1 / s0 - 1)), 4), "sector": (sic.get(sym) or {}).get("sic_desc") or (sic.get(sym) or {}).get("sic")})
    T = pd.DataFrame(rows)
    T["half"] = pd.to_datetime(T["entry"]).dt.year.astype(str) + np.where(pd.to_datetime(T["entry"]).dt.month <= 6, "H1", "H2")
    picks = []
    for half, g in T.groupby("half"):
        g = g.sort_values("dollar_volume_m").reset_index(drop=True)
        picks.append(g.iloc[len(g) // 2].to_dict())
    out = {"eligible_events": int(len(T)), "names": int(T["symbol"].nunique()), "share_of_events_with_negative_stock_return": round(float((T["stock_return"] < 0).mean()), 3),
           "median_stock_return": round(float(T["stock_return"].median()), 4), "mean_hedged_result": round(float(T["hedged_short_result"].mean()), 4),
           "examples_by_half_year": picks,
           "largest_gains": T.sort_values("hedged_short_result", ascending=False).head(10).to_dict("records"),
           "largest_losses": T.sort_values("hedged_short_result").head(10).to_dict("records")}
    (data / "research" / "books" / "formd_examples.json").write_text(json.dumps(out, indent=1, default=str))
    print("SUMMARY " + json.dumps({k: out[k] for k in ("eligible_events", "names", "share_of_events_with_negative_stock_return", "median_stock_return", "mean_hedged_result")}))
    for p in picks:
        print("EXAMPLE " + json.dumps(p, default=str))
    print("GAINS " + json.dumps([(r["symbol"], r["entry"], r["hedged_short_result"]) for r in out["largest_gains"]]))
    print("LOSSES " + json.dumps([(r["symbol"], r["entry"], r["hedged_short_result"]) for r in out["largest_losses"]]))


if __name__ == "__main__":
    main()
