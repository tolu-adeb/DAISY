"""Price filter report (REPORT ONLY, 0 trials): the filing shorts with the $2 filter on real prices.

The books skip a stock under $2, but the stored prices are restated for later reverse splits, so a stock that traded at
$0.50 and reverse-split a year later reads as $10 and is let in (docs/30 names this leak; it was never measured for the
filing shorts). Before = the filter as it is. After = the same books, with the filter reading the price quoted that day
(batch 212's raw Alpaca bars). Events with no raw price that day keep the stored one and are counted. Nothing else moves.
Also counts, for the Dec 24 2026 price reload, how many names held on paper crossed $2 because their history was restated.
  python scripts/price_filter_report.py fingerprint | selftest | run
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import borrow_cost_report as BCR  # noqa: E402
import sample26 as S26  # noqa: E402
import sec_dilution_batch24 as B24  # noqa: E402
import sec_events_batch22 as B22  # noqa: E402

SPEC = {"report": "price_filter_report", "trials": 0, "min_price": B22.SPEC["filters"]["min_price"], "rule": B24.BOOK, "borrow_pa": 0.05,
        "bps": B22.SPEC["bps"], "raw": "research/ohlc_pool/ohlc_raw.pkl", "from": ["2016-07-01", "2020-01-01"], "sample_end": S26.SAMPLE_END,
        "books": ["hungry_union20_short", "hungry_union20_short_smallaud", "formd20_short", "late_filer20_short", "unreg_sale20_short", "dilution20_short"]}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def entry_prices(ev: pd.DataFrame, C: pd.DataFrame, raw: pd.DataFrame) -> pd.DataFrame:
    """Each event with the stored and the quoted close of its decision day (the first session after the filing date)."""
    k = C.index.searchsorted(pd.to_datetime(ev["date"]).to_numpy(), side="right")
    A, Q = C.to_numpy(), raw.reindex(index=C.index, columns=C.columns).to_numpy()
    j = C.columns.get_indexer(ev["symbol"])
    ok = (k < len(C)) & (j >= 0)
    get = lambda M: np.where(ok, M[np.minimum(k, len(C) - 1), j], np.nan)      # noqa: E731
    return ev.assign(stored=get(A), quoted=get(Q))


def stats(r: pd.Series, rf: pd.Series, start: str) -> dict:
    r = r[r.index >= pd.Timestamp(start)]
    x = r - rf.reindex(r.index).fillna(0.0)
    eq = (1 + r).cumprod()
    return {"sharpe": round(float(x.mean() / x.std() * np.sqrt(252)), 2), "return_pa": round(float(eq.iloc[-1] ** (252 / len(r)) - 1), 4),
            "max_dd": round(float((eq / eq.cummax().clip(lower=1.0) - 1).min()), 3)}


def compare(ev: pd.DataFrame, C: pd.DataFrame, V: pd.DataFrame, raw: pd.DataFrame, spy: pd.Series, rf: pd.Series) -> dict:
    ev = ev[["symbol", "date"]].drop_duplicates().sort_values("date")
    e = entry_prices(ev, C, raw)
    price = e["quoted"].fillna(e["stored"])
    old, oi = B22.event_book(ev, C, V, spy, rf, SPEC["rule"], SPEC["bps"], SPEC["borrow_pa"])
    keep = B22.SPEC["filters"]
    B22.SPEC["filters"] = {**copy.deepcopy(keep), "min_price": 0.0}              # the price test is done here, on the quoted price
    try:
        new, ni = B22.event_book(e[price >= SPEC["min_price"]][["symbol", "date"]], C, V, spy, rf, SPEC["rule"], SPEC["bps"], SPEC["borrow_pa"])
        only, _ = B22.event_book(e[(e["stored"] >= SPEC["min_price"]) & (price < SPEC["min_price"])][["symbol", "date"]], C, V, spy, rf,
                                 SPEC["rule"], SPEC["bps"], SPEC["borrow_pa"])
    finally:
        B22.SPEC["filters"] = keep
    tested = e["stored"].notna()
    return {"events_used_before": oi["events_used"], "events_used_after": ni["events_used"],
            "let_in_by_a_later_split": int(((e["stored"] >= SPEC["min_price"]) & (price < SPEC["min_price"])).sum()),
            "shut_out_wrongly": int(((e["stored"] < SPEC["min_price"]) & (price >= SPEC["min_price"])).sum()),
            "no_quoted_price": int((tested & e["quoted"].isna()).sum()), "with_price": int(tested.sum()),
            **{f"since_{a[:4]}": {"before": stats(old, rf, a), "after": stats(new, rf, a), "only_let_in": stats(only, rf, a)} for a in SPEC["from"]}}


def paper_reload(paper: Path) -> dict:
    """Names held on paper in December whose stored price crossed the filter when the history was reloaded (counts only)."""
    a, b = paper / "stock_close.pkl", paper / "stock_close_v2.pkl"
    if not (a.exists() and b.exists()):
        return {"note": "not in data"}
    A, B = pd.read_pickle(a), pd.read_pickle(b)
    held = set()
    for f in paper.glob("decided_*_2026-12-*.json"):
        held |= set(json.loads(f.read_text()).get("weights") or {})
    cols = [c for c in A.columns.intersection(B.columns) if c in held]
    a, b = (x[cols].loc["2026-11-01":"2026-12-22"] for x in (A, B))
    a, b = a.align(b, join="inner")
    return {"held_names": len(cols), "now_above_2_was_below": int(((a < 2) & (b >= 2)).any().sum()), "now_below_2_was_above": int(((a >= 2) & (b < 2)).any().sum())}


def run(s, data: Path) -> dict:
    from overlay_test import tbill
    end, clean = pd.Timestamp(S26.SAMPLE_END), data / "research" / S26.POOL
    C, V = pd.read_pickle(clean / "close.pkl"), pd.read_pickle(clean / "volume.pkl")
    C, V = C[C.index <= end], V[V.index <= end]
    raw = pd.read_pickle(data / SPEC["raw"])["close"]
    spy = pd.read_pickle(data / "research" / S26.ETF / "alp_close.pkl").sort_index().reindex(C.index).ffill()["SPY"]
    rf = tbill(data / "research" / "dtb3.csv").reindex(C.index).ffill().fillna(0.0) / 252
    sic = json.loads((clean / "sic.json").read_text())
    kept = set(json.loads((clean / "_pool.json").read_text())["ever_eligible"]) & set(C.columns)
    ev = dict(BCR.events(s, data)[0])
    ev["late_filer20_short"] = B22.events(data, {k: v for k, v in sic.items() if k in kept})[0]["late_filer"]
    ev24 = B24.all_events(data, sic, kept)[0]
    for b in ("unreg_sale20_short", "dilution20_short"):
        ev[b] = pd.concat([ev24[x] for x in B24.SPEC["books"][b]])
    print("PAPER " + json.dumps(paper_reload(data / "research" / "paper")), flush=True)
    out = {"report": SPEC["report"], "fingerprint": fingerprint(), "trials": 0, "books": {}}
    for b in SPEC["books"]:
        out["books"][b] = compare(ev[b], C, V, raw, spy, rf)
        print("BOOK " + json.dumps({"book": b, **out["books"][b]}), flush=True)
    (data / "research" / "books" / "price_filter_report.json").write_text(json.dumps(out, indent=1))
    return out


def selftest() -> None:
    rng, idx = np.random.default_rng(3), pd.bdate_range("2019-06-03", periods=300)
    raw = pd.DataFrame(5 * np.exp(np.cumsum(rng.normal(0, 0.01, (300, 2)), axis=0)), index=idx, columns=["OK", "PENNY"])
    raw["PENNY"] = 0.5 * np.exp(-0.005 * np.arange(300))
    C = raw.copy()
    C["PENNY"] *= 20                                       # a 1-for-20 reverse split after the sample
    V, spy, rf = pd.DataFrame(1e7, index=idx, columns=C.columns), pd.Series(300.0, index=idx), pd.Series(0.0, index=idx)
    ev = pd.DataFrame({"symbol": ["OK", "PENNY"], "date": [idx[160], idx[170]]})
    r = compare(ev, C, V, raw, spy, rf)
    assert (r["events_used_before"], r["events_used_after"], r["let_in_by_a_later_split"], r["shut_out_wrongly"]) == (2, 1, 1, 0), r
    assert B22.SPEC["filters"]["min_price"] == 2.0
    print("selftest ok")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint()}))
    elif cmd == "selftest":
        selftest()
    elif cmd == "run":
        sys.path.insert(0, str(ROOT))
        from abg.config import Settings
        s = Settings()
        run(s, Path(s.data_dir).expanduser().resolve())
    else:
        sys.exit("usage: price_filter_report.py fingerprint | selftest | run")


if __name__ == "__main__":
    main()
