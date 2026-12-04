"""The one holdout run for blend_v6 (docs/29, "Holdout test for blend_v6"). Registered before it runs; runs only
after Toluwani's yes. Nothing about blend_v6 changes: books, blend rule, costs and parts are batch 6's, unchanged.

Before reading any holdout day it checks, and stops if any fails:
  1. blend_v6 passed batch 6 (stock_batch6.json verdict "passes")
  2. its t, recomputed unrounded from the stored daily returns, is at or above the unrounded ledger bar at 106 trials
     (the printed t and bar were both 3.50, equal at two decimals)
  3. this run has not happened before (holdout_v6.json does not exist)

Then it rebuilds every part from Alpaca bars through the last complete month (2026-11-30), checks that the rebuild
matches batch 6 on the search window (daily correlation 0.95 or more, else the result is void and says so), and
scores only 2025-07-01 to 2026-11-30.

Holdout pass mark (registered before the run): Sharpe after costs of 0.65 or more (half of the search value 1.293)
and a worst drop no deeper than -15%. About 17 months is little data: a blend whose true Sharpe is 1.2 would clear
0.65 about 7 times in 10, and one whose true Sharpe is 0 about 1 time in 4. After this run the holdout is spent for
blend_v6 and its parts; any later word on them comes from the forward paper record.

  cd ~/abg-next && .venv/bin/python scripts/holdout_v6.py fingerprint
  cd ~/abg-next && .venv/bin/python scripts/holdout_v6.py run

Writes <data>/research/books/holdout_v6.json and holdout_v6_blend.csv. Research, not advice.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import stock_ls_batch as S4  # noqa: E402
import stock_ls_batch6 as S6  # noqa: E402
from etf_books_batch import SECTORS, SPEC as B3, blend, calendar_book, drift_book, fetch_alpaca, month_pos, stats, yearly  # noqa: E402
from flow_batch5 import SPEC as B5, flow_weights, held_book  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "test": "holdout_v6", "of": "blend_v6", "batch6_fingerprint": "7d48cee1a275bca4", "holdout_from": "2025-07-01",
    "holdout_to": "2026-11-30", "etf_from": "2016-01-01", "stock_new_bars_from": "2025-07-01",
    "parts": S6.SPEC["blend_books"], "blend": S6.SPEC["blend"],
    "pass": {"sharpe": 0.65, "max_dd": -0.15}, "reproduce_min_corr": 0.95, "ledger_trials": 106, "alpha": 0.05,
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Holdout v6 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def unrounded_t(ret: pd.Series, rf: pd.Series) -> float:
    r = ret.dropna()
    ex = r - rf.reindex(r.index).fillna(0.0)
    return float(ex.mean() / ex.std() * math.sqrt(252) * math.sqrt(len(r) / 252))


def rebuild(EC, C, V, tb, stored, gate) -> tuple[dict, pd.Series]:
    """Every part with its rule unchanged, the blend, the reproduction check and the holdout score."""
    end, cut = pd.Timestamp(SPEC["holdout_to"]), pd.Timestamp(SPEC["holdout_from"])
    C, V = C[(C.index >= EC.index[0]) & (C.index <= end)], V[(V.index >= EC.index[0]) & (V.index <= end)]
    E, spy = EC[SECTORS].reindex(C.index), EC["SPY"].reindex(C.index)
    rf = tb.reindex(C.index).ffill().fillna(0.0) / 252
    # the parts, rules unchanged
    ret = EC.reindex(C.index).pct_change(fill_method=None)
    _, e_pos = month_pos(C.index)
    tme = calendar_book(ret["TLT"], e_pos < B3["books"]["tlt_month_end"]["last_days"], rf, B3["bps"]["TLT"]).where(ret["TLT"].notna())
    W = flow_weights(EC.reindex(C.index)[["SPY", "TLT"]], B5["books"]["rebal_flow_ls"])
    flow = held_book(ret[["SPY", "TLT"]], W, rf, B5["bps"], B5["borrow_pa"])
    s4 = copy.deepcopy(S4.SPEC)
    s4["books"] = copy.deepcopy(S6.SPEC["batch4_books"])
    tg, maps = S4.build_books(C, V, E, spy, s4)
    R = C[next(iter(tg.values())).columns].pct_change(fill_method=None)
    bps = {c: s4["bps"] for c in R.columns}
    parts = {"SPY": ret["SPY"], "tlt_month_end": tme, "rebal_flow_ls": flow}
    for new, old in S6.SPEC["books_from_batch4"].items():
        parts[new] = drift_book(R, tg[old], rf, bps, {"default": s4["borrow_pa"]}, s4["spread_pa"], s4["books"][old]["lag"])["ret"]
    P = pd.DataFrame(parts)[SPEC["parts"]]
    P = P[P.notna().all(axis=1).cumsum() > 0]
    bl = blend(P, rf, SPEC["blend"])["ret"]
    bl = bl[bl.index >= bl.dropna().index[0]]
    # reproduction check on the search window only
    a, b = bl[bl.index < cut].align(stored, join="inner")
    ok = a.notna() & b.notna()
    repro = {"days": int(ok.sum()), "corr": round(float(a[ok].corr(b[ok])), 4) if ok.sum() > 100 else None,
             "sharpe_rebuilt": stats(a[ok], rf).get("sharpe"), "sharpe_batch6": stats(b[ok], rf).get("sharpe")}
    valid = repro["corr"] is not None and repro["corr"] >= SPEC["reproduce_min_corr"]
    h = bl[(bl.index >= cut) & (bl.index <= end)]
    hs = stats(h, rf) if len(h) >= 120 else {"note": "not in data", "n_days": int(len(h))}
    spy_h = stats(ret["SPY"][(ret.index >= cut) & (ret.index <= end)], rf)
    checks = {} if "note" in hs else {"sharpe": hs["sharpe"] >= SPEC["pass"]["sharpe"], "max_dd": hs["max_dd"] >= SPEC["pass"]["max_dd"]}
    verdict = "void: the rebuild does not match batch 6" if not valid else ("holds up" if checks and all(checks.values()) else "does not hold up")
    monthly = (1 + h).groupby(h.index.to_period("M")).prod() - 1
    parts_h = {k: stats(P[k][(P.index >= cut)], rf).get("sharpe") for k in P.columns}
    res = {"test": SPEC["test"], "fingerprint": fingerprint(), "gate": gate, "reproduction": repro, "window": [str(cut.date()), str(end.date())],
           "holdout": hs, "spy_holdout": spy_h, "parts_sharpe_holdout": parts_h, "checks": checks, "verdict": verdict,
           "monthly": {str(k): round(float(v), 4) for k, v in monthly.items()}, "years_ret": yearly(h), "pool_months": len(maps)}
    return res, h


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "run"):
        sys.exit("usage: python scripts/holdout_v6.py fingerprint | run")
    bar = NormalDist().inv_cdf(1 - SPEC["alpha"] / (2 * SPEC["ledger_trials"]))
    if argv[0] == "fingerprint":
        print(json.dumps({"test": SPEC["test"], "fingerprint": fingerprint(), "registered": registered(), "bar_unrounded": round(bar, 4)}))
        return
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Holdout v6 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    sys.path.insert(0, str(ROOT))
    from overlay_test import tbill
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    folder = data / "research" / "books"
    out_file = folder / "holdout_v6.json"
    if out_file.exists():
        sys.exit("the holdout run for blend_v6 already happened; it runs once")
    b6 = json.loads((folder / "stock_batch6.json").read_text())
    if b6.get("fingerprint") != SPEC["batch6_fingerprint"] or b6["blends"]["blend_v6"]["verdict"] != "passes":
        sys.exit("blend_v6 did not pass batch 6; no holdout run")
    tb = tbill(data / "research" / "dtb3.csv")
    stored = pd.read_csv(folder / "stock6_blend_v6.csv", index_col=0, parse_dates=True)["ret"]
    rf_s = tb.reindex(stored.index).ffill().fillna(0.0) / 252
    t_exact = unrounded_t(stored, rf_s)
    gate = {"t_unrounded": round(t_exact, 4), "bar_unrounded": round(bar, 4)}
    print(json.dumps({"gate": gate}), flush=True)
    if t_exact < bar:
        out_file.write_text(json.dumps({"verdict": "not run: t under the bar unrounded", **gate}, indent=1))
        sys.exit("blend_v6's unrounded t is under the bar: it does not pass, and the holdout stays sealed")
    # ---- from here on the holdout is read --------------------------------------------------------------------
    end = pd.Timestamp(SPEC["holdout_to"])
    cache = data / "research" / "holdout_v6"
    cache.mkdir(parents=True, exist_ok=True)
    if not (cache / "etf_close.pkl").exists():
        EC, _ = fetch_alpaca(s, ["SPY", "TLT"] + SECTORS, B3, SPEC["etf_from"], SPEC["holdout_to"] + "T23:59:59Z")
        EC.to_pickle(cache / "etf_close.pkl")
    if not (cache / "close_new.pkl").exists():
        Cn, Vn, rep = S6.fetch_extra(s, {"extra_bars": [SPEC["stock_new_bars_from"], SPEC["holdout_to"]]})
        Cn.to_pickle(cache / "close_new.pkl")
        Vn.to_pickle(cache / "volume_new.pkl")
    EC = pd.read_pickle(cache / "etf_close.pkl")
    EC = EC[EC.index <= end]
    Cn, Vn = pd.read_pickle(cache / "close_new.pkl"), pd.read_pickle(cache / "volume_new.pkl")
    Cx, Vx = pd.read_pickle(data / "research" / "stock6" / "close_extra.pkl"), pd.read_pickle(data / "research" / "stock6" / "volume_extra.pkl")
    Cw, Vw = pd.read_pickle(data / "research" / "wide" / "close.pkl"), pd.read_pickle(data / "research" / "wide" / "volume.pkl")
    cut = pd.Timestamp(SPEC["holdout_from"])
    Cw, Vw = Cw[Cw.index < cut], Vw[Vw.index < cut]
    C = pd.concat([Cx[Cx.index < Cw.index[0]], Cw, Cn[Cn.index >= cut]]).sort_index()
    V = pd.concat([Vx[Vx.index < Cw.index[0]], Vw, Vn[Vn.index >= cut]]).sort_index().reindex_like(C)
    res, h = rebuild(EC, C, V, tb, stored, gate)
    out_file.write_text(json.dumps(res, indent=1, default=str))
    h.rename("ret").to_csv(folder / "holdout_v6_blend.csv", header=True)
    print(json.dumps(res, default=str))


if __name__ == "__main__":
    main()
