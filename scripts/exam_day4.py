"""Exam of the four-ETF day book on the sealed window (docs/29, "Exam of the four-ETF day book, July 2025 to November
2026"), server runner. Registered first; one look; report only, 0 trials.

Toluwani's "adopt all" (Dec 12 2026, 7:13 PM ET) to the day-desk methodology review, change 1: one look at the window
nothing in the day family has been selected on (every day batch, 27 through 198, stopped at 2025-06-30) for batch 190's
noise_day4_both, rules and costs unchanged (UPRO 1.06 / TQQQ 0.83 measured, TECL / SOXL from batch 188's file, + 0.2
fees + 0.5 bp locate per short). Window 2025-07-01 to 2026-11-30 (the last complete month).

Marks, written first (noise_day4_both, 1x): Sharpe of excess return after costs at least 0.80 (about half the search
value 1.59); worst drop no deeper than -15%; Sharpe above SPY's over the same days; at least 120 sessions with full
5-minute bars for all eight symbols, else "not in data". Rebuild check: the rebuilt series on the search window must
match batch 190's stored series (daily correlation >= 0.95) or the result is void. Reported, not judged: the 2x / 3x
sizes (same trades, k x the excess return; their worst drops against the -20% guard), each sleeve, batch 180's index
book and the live long-only rule (noise_lev_long). Power: ~17 months; a true Sharpe of 1.5 clears 0.80 about 4 times in
5, a true 0 about 1 time in 5, so paper fills stay the final exam. After the run the window is spent for the day family.

  cd ~/abg-next && .venv/bin/python scripts/exam_day4.py fingerprint | fetch | run
  python scripts/exam_day4.py selftest
Writes research/books/exam_day4.json and exam_day4_<name>.csv. Research, not advice.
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
import intraday_batch27 as B27  # noqa: E402
import noise_day4_batch190 as B190  # noqa: E402
import noise_short_batch180 as B180  # noqa: E402

DOC = ROOT / "docs" / "29-edge-search.md"
SPEC = {
    "exam": "exam_day4", "book": "noise_day4_both", "base": "batch190 (115aa5003c88943c), rules and costs unchanged",
    "since": "2016-01-04", "window": ["2025-07-01", "2026-11-30"], "search_from": "2016-07-01",
    "marks": {"sharpe_min": 0.80, "max_dd_min": -0.15, "beat_spy_sharpe": True, "min_sessions": 120, "rebuild_corr_min": 0.95},
    "sizes_reported": [2, 3], "dd_guard": -0.20, "trials": 0,
}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def registered() -> str | None:
    m = re.search(r"Exam day4 fingerprint: `([0-9a-f]{16})`", DOC.read_text(encoding="utf-8")) if DOC.exists() else None
    return m.group(1) if m else None


def _sharpe(x: pd.Series) -> float | None:
    x = x.dropna()
    return round(float(x.mean() / x.std() * math.sqrt(252)), 3) if len(x) > 20 and x.std() > 0 else None


def _dd(r: pd.Series) -> float:
    eq = (1 + r.fillna(0.0)).cumprod()
    return round(float((eq / eq.cummax() - 1).min()), 4)


def verdict(sh: float | None, dd: float, spy_sh: float | None, sessions: int, corr: float | None) -> str:
    m = SPEC["marks"]
    if corr is None or corr < m["rebuild_corr_min"]:
        return "void (rebuild check failed)"
    if sessions < m["min_sessions"] or sh is None:
        return "not in data"
    ok = sh >= m["sharpe_min"] and dd >= m["max_dd_min"] and (spy_sh is None or sh > spy_sh)
    return "holds up" if ok else "fails the exam"


def fetch(s, data: Path) -> dict:
    from abg.research_bot.intraday import MinuteStore, backfill
    st = MinuteStore.for_data_dir(data)
    syms = tuple(list(B190.SPEC["sleeves"]) + list(B190.SPEC["sleeves"].values()))
    out = backfill(st, s.alpaca_key_id, s.alpaca_secret_key, syms, SPEC["since"])
    w0, w1 = SPEC["window"]
    cov = {}
    for sym in syms:
        df = st.frame(sym, w0)
        df = df[df.index < pd.Timestamp(w1) + pd.Timedelta(days=1)]
        n = df.groupby(df.index.normalize()).size() if len(df) else pd.Series(dtype=int)
        cov[sym] = {"sessions": int(len(n)), "full_sessions": int((n == B27.NBARS).sum())} if len(n) else "not in data"
    st.close()
    return {"errors": {k: v for k, v in out["by_symbol"].items() if v.get("error")} or None, "window_coverage": cov}


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("fingerprint", "fetch", "run", "selftest"):
        sys.exit("usage: python scripts/exam_day4.py fingerprint | fetch | run | selftest")
    if argv[0] == "selftest":
        return selftest()
    import run_guard as RG
    if argv[0] == "fingerprint":
        print(json.dumps({"exam": SPEC["exam"], "fingerprint": fingerprint(), "registered": registered(), "report_only": True,
                          "ledger_trials_now": RG.trials()}))
        return
    sys.path.insert(0, str(ROOT))
    from abg.config import Settings
    s = Settings()
    data = Path(s.data_dir).expanduser().resolve()
    if data.name == "abg-data":
        sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
    if registered() != fingerprint():
        sys.exit(f"not registered: write 'Exam day4 fingerprint: `{fingerprint()}`' in docs/29 and commit it first")
    if argv[0] == "fetch":
        print("FETCH " + json.dumps(fetch(s, data), default=str))
        return
    from abg.research_bot.intraday import MinuteStore
    from abg.stocks.store import BarStore
    from overlay_test import tbill
    RG.require_clean()
    RG.assert_not_run(name="exam_day4", spec_fingerprint=fingerprint())
    folder = data / "research" / "books"
    res_file = folder / "exam_day4.json"
    if res_file.exists():
        sys.exit("exam_day4 already ran: the window is spent")
    f188, f190 = folder / "batch188.json", folder / "batch190_noise_day4_both.csv"
    for f in (f188, f190):
        if not f.exists():
            sys.exit(f"not in data: {f.relative_to(data)}")
    bps = B190.bps_table(json.loads(f188.read_text()))
    mdb = data / "research_bot" / "minute.sqlite3"
    prov = RG.provenance(Path(__file__), [mdb, data / "research" / "dtb3.csv", f188, f190], base=data)
    w0, w1 = pd.Timestamp(SPEC["window"][0]), pd.Timestamp(SPEC["window"][1])
    syms = list(B190.SPEC["sleeves"]) + list(B190.SPEC["sleeves"].values())
    st = MinuteStore(mdb)
    mats, full = {}, {}
    for sym in syms:
        df = st.frame(sym, SPEC["since"])
        df = df[df.index < w1 + pd.Timedelta(days=1)]
        if df.empty:
            sys.exit(f"{sym}: not in data")
        mats[sym] = B27.day_matrices(df)
        full[sym] = int(sum(1 for d in mats[sym]["days"] if pd.Timestamp(d) >= w0))
    st.close()
    spy = BarStore.from_settings(s).frame("SPY")["close"].sort_index()
    spy = spy[spy.index <= w1]
    idx = spy.index[spy.index >= pd.Timestamp(SPEC["since"])]
    spy_ret = spy.pct_change(fill_method=None).reindex(idx)
    rf = tbill(data / "research" / "dtb3.csv").reindex(idx).ffill().fillna(0.0) / 252
    g, c, info = B190.build(mats, idx, bps)
    ex = g - c
    stored = pd.read_csv(f190, index_col=0, parse_dates=True)["ret"]
    srch = (idx >= pd.Timestamp(SPEC["search_from"])) & (idx < w0)
    corr = round(float((rf + ex)[srch].corr(stored.reindex(idx[srch]))), 4)
    win = idx >= w0
    sessions = min(full.values())
    spy_sh = _sharpe((spy_ret - rf)[win])
    rows = {}
    for k in [1] + SPEC["sizes_reported"]:
        e = k * ex[win]
        r = rf[win] + e
        sh = _sharpe(e)
        rows[f"{SPEC['book']}" + ("" if k == 1 else f"_x{k}")] = {
            "size": k, "sharpe": sh, "total_return": round(float((1 + r).prod() - 1), 4), "return_pa": round(float(e.mean() * 252 + rf[win].mean() * 252), 4),
            "max_dd": _dd(r), "verdict": verdict(sh, _dd(r), spy_sh, sessions, corr) if k == 1 else
            ("inside the -20% guard" if _dd(r) >= SPEC["dd_guard"] else "past the -20% guard")}
        (rf + k * ex)[win].rename("ret").to_csv(folder / f"exam_day4_{SPEC['book']}{'' if k == 1 else f'_x{k}'}.csv", header=True)
    sleeves = {sig: {"exec": B190.SPEC["sleeves"][sig], "sharpe": _sharpe((info["G"][sig] - info["C"][sig])[win])} for sig in B190.SPEC["sleeves"]}
    parts = {}
    for name, mode in (("noise_lev_both_short3x", "short3x"), ("noise_lev_long", "long")):
        G = []
        for sg in B180.SPEC["signals"]:
            x = B180.SPEC["long"][sg]
            b = B180.SPEC["bps_side"][x] + B180.SPEC["fees_bps"]
            gg, cc, _, _ = B180.noise_both(mats[sg], mats[x], None, b, b, mode)
            G.append((gg - cc).reindex(idx).fillna(0.0))
        e = (sum(G) / len(G))[win]
        parts[name] = {"sharpe": _sharpe(e), "max_dd": _dd(rf[win] + e), "return_pa": round(float(e.mean() * 252 + rf[win].mean() * 252), 4)}
    res = {"exam": SPEC["exam"], "fingerprint": fingerprint(), "window": SPEC["window"], "sessions_full_min": sessions, "sessions_by_symbol": full,
           "rebuild_corr": corr, "bps_side_used": bps, "spy": {"sharpe": spy_sh, "total_return": round(float((1 + spy_ret[win].fillna(0)).prod() - 1), 4),
           "max_dd": _dd(spy_ret[win])}, "marks": SPEC["marks"], "results": rows, "sleeves": sleeves, "parts_reported": parts, "provenance": prov}
    res_file.write_text(json.dumps(res, default=str, indent=1))
    row = RG.record(name="exam_day4", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=0, where="server",
                    provenance=prov, result_file=res_file, note="docs/29 exam_day4: four-ETF day book on the sealed window (report only)")
    print(json.dumps({x: res[x] for x in ("window", "sessions_full_min", "rebuild_corr", "spy")}))
    print("RESULTS " + json.dumps(rows))
    print("SLEEVES " + json.dumps(sleeves))
    print("PARTS " + json.dumps(parts))
    print(json.dumps({"ledger_row": row}))


def selftest() -> None:
    """The verdict follows the marks written first; scaled sizes keep the Sharpe; the drawdown helper is right."""
    assert verdict(1.0, -0.10, 0.5, 300, 0.99) == "holds up"
    assert verdict(0.7, -0.10, 0.5, 300, 0.99) == "fails the exam"
    assert verdict(1.0, -0.16, 0.5, 300, 0.99) == "fails the exam"
    assert verdict(1.0, -0.10, 1.2, 300, 0.99) == "fails the exam"
    assert verdict(1.0, -0.10, 0.5, 100, 0.99) == "not in data"
    assert verdict(1.0, -0.10, 0.5, 300, 0.90) == "void (rebuild check failed)"
    assert _dd(pd.Series([0.1, -0.5, 0.2])) == -0.5
    e = pd.Series(np.random.default_rng(1).normal(0.001, 0.01, 300))
    assert _sharpe(e) == _sharpe(2 * e)
    print("selftest ok")


if __name__ == "__main__":
    main()
