"""Market trend scanner: flag logic on hand-made bars, and one live tick against a fake feed."""
import datetime as dt
import json

import numpy as np

from abg.research_bot import market_scan as M


def _day(vals):
    a = np.full((1, M.NB), np.nan)
    a[0, :len(vals)] = vals
    return a


def test_first_true_and_window():
    m = np.array([[0, 1, 1, 0, 1] + [0] * 73], bool)
    assert np.flatnonzero(M.first_true(m)[0]).tolist() == [1]
    assert not M.window(M.first_true(m).astype(np.int8)).any()          # bar 1 is before 10:00: dropped


def test_breakout_needs_volume_and_first_cross():
    c = _day([100] * 10 + [102] * 5 + [99] * 10)
    rv = np.full((1, M.NB), 2.5)
    ev = M.breakout_events(c, [101], [95], rv)[0]
    assert np.flatnonzero(ev).tolist() == [10] and ev[10] == 1
    assert not M.breakout_events(c, [101], [95], np.full((1, M.NB), 1.5)).any()   # quiet volume: no flag


def test_volume_flag_direction_and_ffill():
    c = _day([50] * 8 + [np.nan, 49.0, 49.0])                    # missing bar is carried forward
    rv = np.full((1, M.NB), 1.0)
    rv[0, 9:] = 4.0
    ev = M.volume_events(c, [50.0], rv)[0]
    assert np.flatnonzero(ev).tolist() == [9] and ev[9] == -1


def test_sector_and_breadth():
    spy = _day(np.full(20, 100.0))
    xlk = _day(np.r_[np.full(7, 100.0), np.full(13, 101.0)])
    rel = M.sector_rel(xlk, [100.0], spy, [100.0])
    ev = M.sector_events(rel, np.full((1, M.NB), 0.004))[0]
    assert np.flatnonzero(ev).tolist() == [7] and ev[7] == 1
    b = _day(np.r_[np.full(10, 0.3), np.full(10, 0.6)])
    assert np.flatnonzero(M.breadth_events(b)[0]).tolist() == [10]


def test_relvol_uses_same_time_median():
    v = _day([10] * 6)
    med = np.cumsum(np.full(M.NB, 5.0))[None, :]
    assert M.rel_volume(v, med)[0, 5] == 2.0


class FakeFeed:
    def __init__(self, today):
        self.today = today

    def bars5(self, symbols, start, end):
        out = {}
        for s in symbols:
            rows = []
            if start != end:                                    # history: flat sessions
                for d in range(25):
                    day = (dt.date(2026, 11, 2) + dt.timedelta(days=d)).isoformat()
                    for k in range(M.NB):
                        t = 570 + 5 * k
                        p = 100 + 0.01 * ((d * 7 + k) % 5)
                        rows.append((f"{day} {t // 60:02d}:{t % 60:02d}", p, p + .1, p - .1, p, 1000))
            else:
                for k in range(12):
                    t = 570 + 5 * k
                    p = 100.0 if (s != "AAA" or k < 8) else 103.0
                    rows.append((f"{start} {t // 60:02d}:{t % 60:02d}", p, p, p, p, 20000 if s == "AAA" and k >= 8 else 1000))
            out[s] = rows
        return out, None


def test_tick_writes_scan(tmp_path):
    now = dt.datetime(2026, 12, 14, 10, 31, tzinfo=M._ny())
    sc = M.Scanner(tmp_path, FakeFeed(None), ["AAA", "BBB"])
    r = sc.tick(now)
    assert r["scan"] == "ok" and r["bar"] == 11
    res = json.loads((tmp_path / "research" / "market_scan" / "2026-12-14.json").read_text())
    kinds = {(f["sym"], f["kind"], f["dir"]) for f in res["flags"]}
    assert ("AAA", "breakout", 1) in kinds and ("AAA", "volume", 1) in kinds
    assert res["status"] == M.UNTESTED and M.latest(tmp_path)["bar"] == 11
    assert sc.tick(now)["scan"] == "up to date"


def test_status_reads_batch_verdicts(tmp_path):
    f = tmp_path / "research" / "books"
    f.mkdir(parents=True)
    (f / "batch199.json").write_text(json.dumps({"verdicts": {"breakout_hour": "no edge after costs", "breadth_day": "no edge after costs"}}))
    assert M.status(tmp_path).startswith("tested 2016-25 (batch 199): no flag predicted")
    (f / "batch199.json").write_text(json.dumps({"verdicts": {"breakout_hour": "no edge after costs", "breadth_day": "hint, not proven"}}))
    assert "breadth day hint, not proven" in M.status(tmp_path)
