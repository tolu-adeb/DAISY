"""Price filter regrade (REPORT ONLY, 0 trials; Toluwani's yes, Dec 25 2026): the stock books with the minimum-price rule
reading the price quoted that day, old and new grades side by side.

Each batch below is run again by its own script, unchanged rules, with sec_events_batch22.QUOTED set (raw Alpaca closes,
batch 212's store), in a scratch data folder: links to the real research data plus its own copy of research/books, so no
stored result, ledger row or data file is touched. Batches run in order, so a mix or a sized-up book reads its regraded
parts. A control pass repeats the older batches and those behind the paper books with the old filter: the event engine's four
base batches must give the stored series back (correlation 0.999, the batches' own rebuild check) or the report stops; any
other that does not is left out and named. The control series is the "old" side where there is one, so the two sides differ
only in the filter. (First try, Dec 25: batches on the pool to 2026-11 gave their series back exactly; batches 22 to 30, on
the pool to 2025-06, were off by at most 0.33% on a day, likely SPY's own bars restated since; the exact test stopped it.) Old and new series are then scored by the same scorer, at today's trial count.
Not covered: batches 39, 43 and 45 (failed text and fundamentals tests whose run step rewrites shared data), batch 6's
residual books (their old pool; the paper versions use the new filter), and who was let into the pool in the first place.
  python scripts/price_filter_regrade.py fingerprint | selftest | run
Writes research/books/regraded/<batch>_<book>.csv and research/books/regraded/grades.json.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run_guard as RG  # noqa: E402

SPEC = {"report": "price_filter_regrade", "trials": 0, "filter": "raw close of the decision day; stored close where no raw bar",
        "control": [22, 23, 24, 25, 28, 30, 32, 33, 34, 35, 36, 37, 38, 41, 42, 47, 53, 54, 55, 56, 57, 58, 62, 65, 81, 90, 92, 128, 136, 140], "control_must_match": [22, 24, 30, 92],
        "batches": [22, 23, 24, 25, 28, 30, 32, 33, 34, 35, 36, 37, 38, 41, 42, 47, 53, 54, 55, 56, 57, 58, 59, 62, 63, 65, 69, 71, 72, 73, 76, 78,
                    81, 86, 88, 90, 92, 94, 96, 98, 100, 102, 104, 106, 108, 110, 112, 114, 116, 118, 120, 122, 124, 126, 128, 130, 132, 134, 136,
                    138, 140, 142, 144, 146, 148, 150, 152, 154, 156, 158, 160, 168, 170, 184],
        "score_from": "2016-07-01", "trial_sharpe_sd_pa": 0.219, "dsr_min": 0.95, "control_min_corr": 0.999}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def script_of(n: int) -> str:
    return next((ROOT / "scripts").glob(f"*_batch{n}.py")).stem


def scratch(data: Path, out: Path) -> Path:
    """A data folder that reads everything from ``data`` and writes its books to itself."""
    shutil.rmtree(out, ignore_errors=True)                    # links are removed, never followed
    (out / "research").mkdir(parents=True)
    for src, dst in ((data, out), (data / "research", out / "research")):
        for p in src.iterdir():
            if p.name not in ("research", "books") and p != out:
                (dst / p.name).symlink_to(p)
    shutil.copytree(data / "research" / "books", out / "research" / "books", ignore=shutil.ignore_patterns("regraded"))
    return out


def replay(n: int, quoted: bool) -> None:
    """One batch's own main(), with the ledger and registration steps switched off (this process only)."""
    from abg.config import Settings
    import sec_events_batch22 as B22
    data = Path(Settings().data_dir).expanduser().resolve()
    if not data.name.startswith("regrade-"):
        sys.exit(f"replay writes only to a scratch folder, not {data}")
    if quoted:
        print(json.dumps(B22.use_quoted(data)))
    m = importlib.import_module(script_of(n))
    for f in (data / "research" / "books").glob(f"batch{n}[._]*"):     # this batch's stored results: written again below
        f.unlink()
    RG.require_clean = RG.assert_not_run = lambda *a, **k: None
    RG.trials = lambda *a, **k: m.SPEC["ledger"]["before"]
    RG.provenance = lambda *a, **k: {"replay": SPEC["report"]}
    RG.record = lambda *a, **k: {"replay": SPEC["report"], "trials_added": 0}
    m.registered = m.fingerprint
    m.main(["run"])


def pass_over(data: Path, batches: list[int], quoted: bool, where: Path) -> dict:
    """Replay batches in order; {batch: None or the last line of its error}."""
    scratch(data, where)
    out = {}
    for n in batches:
        r = subprocess.run([sys.executable, "-W", "ignore", __file__, "replay", str(n), "quoted" if quoted else "stored"], cwd=ROOT,
                           env={**os.environ, "ABG_DATA_DIR": str(where)}, capture_output=True, text=True)
        out[n] = None if r.returncode == 0 else ((r.stderr or r.stdout).strip().splitlines() or ["no message"])[-1][:200]
        if out[n]:
            print("FAILED " + json.dumps({"batch": n, "why": out[n]}), flush=True)
    return out


def series(f: Path) -> pd.Series:
    return pd.read_csv(f, index_col=0, parse_dates=True).iloc[:, 0].astype(float).dropna()


def grade(r: pd.Series, rf: pd.Series, spy: pd.Series, bar: float, n: int) -> dict:
    """The batches' own grading rules (v3.3, today's drop limit) at today's trial count."""
    import edge_stats as ES
    import laptop_batch19 as B19
    r = r[r.index >= pd.Timestamp(SPEC["score_from"])]
    sc = B19.score(r, rf, spy, None, bar)
    a, q = ES.alpha_t_vs_spy(r, spy, rf).get("alpha_t"), ES.deflated_sharpe(r, rf, n, SPEC["trial_sharpe_sd_pa"]).get("dsr")
    ch, rs = sc["checks"], sc["recent_wf_sharpe"] or -9
    base = ch["recent_t"] and ch["beats_spy_recent"] and ch["crash_safe"] and ch["full_sharpe"]
    sig = a is not None and a >= bar and (q or 0) >= SPEC["dsr_min"]
    return {"recent": sc["recent_wf_sharpe"], "full": sc["full_wf_sharpe"], "cagr": sc["recent_cagr"], "max_dd": sc["recent_max_dd"],
            "alpha_t": a, "grade": "passes" if base and sig and rs >= 1.2 and ch["pf_rule"] else "kept" if base and rs >= 1.0
            else "close to goal" if base and rs >= 0.8 else "below"}


def run(data: Path) -> dict:
    from statistics import NormalDist
    from overlay_test import tbill
    import sample26 as S26
    books = data / "research" / "books"
    control, fresh = data.parent / "regrade-control", data.parent / "regrade-quoted"
    try:
        bad = pass_over(data, SPEC["control"], False, control)
        off = {}
        for n in SPEC["control"]:
            for f in sorted(books.glob(f"batch{n}_*.csv")):
                g = control / "research" / "books" / f.name
                a, b = series(f), series(g) if g.exists() else pd.Series(dtype=float)
                x = pd.concat([a, b], axis=1, join="inner")
                c = float(x.corr().iloc[0, 1]) if len(x) > 0.98 * len(a) else None
                if len(a) >= 252 and (c is None or c < SPEC["control_min_corr"]):
                    off[f.name] = c
        print("CONTROL " + json.dumps({"batches": SPEC["control"], "failed": {k: v for k, v in bad.items() if v}, "differ_from_stored": off}), flush=True)
        out_of_line = {n for n in SPEC["control"] if bad[n] or any(f.startswith(f"batch{n}_") for f in off)}
        if out_of_line & set(SPEC["control_must_match"]):
            sys.exit("the control pass does not give the stored series back; nothing regraded")
        failed = {k: v for k, v in pass_over(data, SPEC["batches"], True, fresh).items() if v}
        spy_c = pd.read_pickle(data / "research" / S26.ETF / "alp_close.pkl").sort_index()["SPY"].dropna()
        spy = spy_c.pct_change(fill_method=None)
        rf = tbill(data / "research" / "dtb3.csv").reindex(spy.index).ffill().fillna(0.0) / 252
        n_tr = RG.trials()
        bar = NormalDist().inv_cdf(1 - 0.05 / (2 * n_tr))
        out = {"report": SPEC["report"], "fingerprint": fingerprint(), "trials": n_tr, "t_bar": round(bar, 3), "failed": failed,
               "left_out": sorted(out_of_line), "books": {}}
        keep = books / "regraded"
        keep.mkdir(exist_ok=True)
        for n in (x for x in SPEC["batches"] if x not in failed and x not in out_of_line):
            for f in sorted(books.glob(f"batch{n}_*.csv")):
                g = fresh / "research" / "books" / f.name
                if not re.fullmatch(rf"batch{n}_\w+\.csv", f.name) or not g.exists():
                    continue
                h = control / "research" / "books" / f.name
                a, b = series(h if n in SPEC["control"] else f), series(g)
                if len(a) < 252 or (a.index.equals(b.index) and float((a - b).abs().max()) < 1e-9):
                    continue                                  # the filter does not touch this book
                shutil.copyfile(g, keep / f.name)
                out["books"][f.stem] = {"old": grade(a, rf, spy, bar, n_tr), "new": grade(b, rf, spy, bar, n_tr)}
        (keep / "grades.json").write_text(json.dumps(out, indent=1))
        return out
    finally:
        for p in (control, fresh):
            shutil.rmtree(p, ignore_errors=True)


def show(out: dict) -> None:
    b = out["books"]
    moves: dict = {}
    for v in b.values():
        k = f"{v['old']['grade']} -> {v['new']['grade']}"
        moves[k] = moves.get(k, 0) + 1
    d = pd.Series([v["new"]["recent"] - v["old"]["recent"] for v in b.values() if v["new"]["recent"] is not None and v["old"]["recent"] is not None], dtype=float)
    print("SUMMARY " + json.dumps({"changed_books": len(b), "moves": moves, "median_change": round(float(d.median()), 3) if len(d) else None,
                                   "went_up": int((d > 0).sum()), "failed_batches": out["failed"], "left_out": out["left_out"], "t_bar": out["t_bar"]}))
    for k, v in b.items():
        if v["old"]["grade"] != "below" or v["new"]["grade"] != "below":
            print("BOOK " + k + " " + " ".join(f"{x}={v['old'][x]}>{v['new'][x]}" for x in v["old"]))


def selftest() -> None:
    import tempfile
    for n in SPEC["batches"]:
        assert "def main(argv=None)" in (ROOT / "scripts" / f"{script_of(n)}.py").read_text(), n
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "data"
        (d / "research" / "books" / "regraded").mkdir(parents=True)
        (d / "research" / "pool").mkdir()
        (d / "research" / "books" / "batch22_x.csv").write_text("day,ret\n")
        s = scratch(d, Path(t) / "regrade-x")
        (s / "research" / "books" / "batch22_x.csv").write_text("changed")
        assert (d / "research" / "books" / "batch22_x.csv").read_text() == "day,ret\n" and (s / "research" / "pool").is_symlink()
        shutil.rmtree(s)
        assert (d / "research" / "pool").exists()
    print("selftest ok")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.path.insert(0, str(ROOT))
    if cmd == "fingerprint":
        print(json.dumps({"report": SPEC["report"], "fingerprint": fingerprint()}))
    elif cmd == "selftest":
        selftest()
    elif cmd == "replay" and len(sys.argv) == 4:
        replay(int(sys.argv[2]), sys.argv[3] == "quoted")
    elif cmd == "run":
        from abg.config import Settings
        data = Path(Settings().data_dir).expanduser().resolve()
        if data.name == "abg-data":
            sys.exit(f"refusing to run against the live data directory ({data}); run from ~/abg-next")
        show(run(data))
    else:
        sys.exit("usage: price_filter_regrade.py fingerprint | selftest | run")


if __name__ == "__main__":
    main()
