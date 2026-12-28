"""Weekly read of the futures paper books (report only, 0 trials; docs/lessons-futures.md "What paper taught us").

For every research/paper/fut_*.json book written by scripts/paper_fut_first60.py, print one FUT_PAPER line:
sessions, days with a position, missing weekdays since track_from (data gaps), paper return vs NQ held on the same
days, closed trades with net NQ points and win rate from orders_<book>.json, and the back-test reference from the
newest research/books/batch*_<book>.csv (2020 on): mean daily return and how far paper sits from it in standard
errors (z). Reads files only; buys no data, changes no book. Never use these numbers to retune a book.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SPEC = {"report": "paper_fut_read", "books_glob": "fut_*.json", "outlier_pts": 300, "backtest_from": "2020-01-02",
        "backtest_file": "newest research/books/batch<N>_<book>.csv", "z": "(paper mean - back-test mean) / (back-test sd / sqrt(paper sessions))"}


def fingerprint() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def backtest(books: Path, book: str) -> pd.Series | None:
    fs = [(int(m.group(1)), f) for f in books.glob(f"batch*_{book}.csv") if (m := re.fullmatch(rf"batch(\d+)_{re.escape(book)}\.csv", f.name))]
    if not fs:
        return None
    s = pd.read_csv(max(fs)[1], index_col=0, parse_dates=True).iloc[:, 0].dropna()
    return s[s.index >= SPEC["backtest_from"]]


def read_book(paper: Path, books: Path, j: Path, today: str) -> dict:
    rec = json.loads(j.read_text())
    book = rec.get("book") or j.stem
    out = {"book": book, "track_from": rec.get("track_from"), "as_of": rec.get("as_of"), "note": rec.get("note")}
    c = paper / f"{book}.csv"
    df = pd.read_csv(c) if c.exists() else pd.DataFrame(columns=["day", "ret", "nq_ret"])
    df = df[df["day"] >= str(rec.get("track_from") or "")]
    days = set(df["day"])
    want = [str(d.date()) for d in pd.bdate_range(rec.get("track_from") or today, today)][:-1]   # today may not be scored yet
    ret = df["ret"].astype(float)
    nq = pd.to_numeric(df.get("nq_ret"), errors="coerce") if "nq_ret" in df else pd.Series(dtype=float)
    out.update({"sessions": len(df), "days_with_position": int((ret != 0).sum()),
                "missing_weekdays": [d for d in want if d not in days],           # holidays show here too: read by eye
                "paper_total": round(float(np.prod(1 + ret) - 1), 4) if len(ret) else None,
                "nq_total_same_days": round(float(np.prod(1 + nq.dropna()) - 1), 4) if nq.notna().any() else "not in data",
                "nq_ret_missing": int(nq.isna().sum()) if len(nq) else len(df)})
    o = paper / f"orders_{book}.json"
    rows = json.loads(o.read_text()).get("orders", []) if o.exists() else []
    pts = [float(m.group(1)) for r in rows if (m := re.match(r"([+-][\d.]+) \w+ pts", str(r.get("status", ""))))]
    out.update({"trades_closed": len(pts), "trades_open": sum(str(r.get("status", "")).startswith("open") for r in rows),
                "avg_net_pts": round(float(np.mean(pts)), 2) if pts else None,
                "win_rate": round(float(np.mean([p > 0 for p in pts])), 2) if pts else None,
                "outliers": [{k: r.get(k) for k in ("day", "side", "price", "reason", "status")} for r in rows
                             if (m := re.match(r"([+-][\d.]+) \w+ pts", str(r.get("status", "")))) and abs(float(m.group(1))) > SPEC["outlier_pts"]]})
    bt = backtest(books, book)
    if bt is None or not len(ret):
        out["backtest"] = "not in data"
    else:
        sd = float(bt.std())
        out["backtest"] = {"mean_daily": round(float(bt.mean()), 5), "share_days_active": round(float((bt != 0).mean()), 2),
                           "paper_mean_daily": round(float(ret.mean()), 5),
                           "z": round((float(ret.mean()) - float(bt.mean())) / (sd / np.sqrt(len(ret))), 2) if sd > 0 else None}
    return out


def run(paper: Path, books: Path, today: str) -> list[dict]:
    return [read_book(paper, books, j, today) for j in sorted(paper.glob(SPEC["books_glob"])) if not j.stem.startswith("orders_")]


def selftest() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        p, b = Path(t) / "paper", Path(t) / "books"
        p.mkdir(), b.mkdir()
        (p / "fut_x.json").write_text(json.dumps({"book": "fut_x", "track_from": "2026-12-07", "as_of": "2026-12-10"}))
        (p / "fut_x.csv").write_text("day,ret,nq_ret\n2026-12-07,0.01,0.02\n2026-12-08,0,\n2026-12-10,-0.005,0.01\n")
        (p / "orders_fut_x.json").write_text(json.dumps({"orders": [{"status": "+12.50 NQ pts, +0.50% after costs"},
                                                                    {"status": "-4.00 NQ pts, -0.20% after costs"}, {"status": "open (paper)"},
                                                                    {"day": "2026-12-09", "status": "-400.00 NQ pts, -1.60% after costs"}]}))
        idx = pd.bdate_range("2020-01-02", periods=500)
        pd.Series(np.r_[np.full(250, 0.002), np.full(250, -0.002)], index=idx, name="ret").to_csv(b / "batch84_fut_x.csv")
        pd.Series(np.full(500, 9.0), index=idx, name="ret").to_csv(b / "batch5_fut_x.csv")   # older batch: must be ignored
        r = run(p, b, "2026-12-11")
        assert len(r) == 1, r
        r = r[0]
        assert r["sessions"] == 3 and r["days_with_position"] == 2 and r["missing_weekdays"] == ["2026-12-09"], r
        assert abs(r["paper_total"] - (1.01 * 0.995 - 1)) < 1e-4 and r["nq_ret_missing"] == 1, r
        assert [x["day"] for x in r["outliers"]] == ["2026-12-09"], r
        assert r["trades_closed"] == 3 and r["trades_open"] == 1 and r["avg_net_pts"] == -130.5 and r["win_rate"] == 0.33, r
        assert abs(r["backtest"]["mean_daily"]) < 1e-9 and r["backtest"]["z"] > 0, r    # newest batch (84) read, not batch 5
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
        data = Path(Settings().data_dir).expanduser().resolve() / "research"
        today = str(pd.Timestamp.now(tz="America/New_York").date())
        for r in run(data / "paper", data / "books", today):
            print("FUT_PAPER", json.dumps(r, default=str))
    else:
        sys.exit("usage: paper_fut_read.py fingerprint | selftest | run")


if __name__ == "__main__":
    main()
