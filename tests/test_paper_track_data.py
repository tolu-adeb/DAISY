"""The paper record's own data joins: a split inside the top-up week, and a futures day that has not landed."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import paper_track as PT  # noqa: E402


def test_a_split_inside_the_topup_week_makes_no_jump(tmp_path, monkeypatch):
    idx = pd.bdate_range("2026-11-02", "2026-12-18")
    raw = pd.DataFrame({"AAA": np.linspace(10, 11, len(idx)), "BBB": np.linspace(50, 55, len(idx))}, index=idx)
    vol = pd.DataFrame(1000.0, index=idx, columns=raw.columns)
    asked = []

    def pool(split):
        def fetch(s, start, end):
            asked.append(start)
            c, v = raw.loc[start:end].copy(), vol.loc[start:end].copy()
            if split:                                       # 1-for-13 reverse split: every bar comes back restated
                c["AAA"], v["AAA"] = c["AAA"] * 13, v["AAA"] / 13
            c["NEW"], v["NEW"] = 5.0, 10.0                  # a listing the cache has never seen
            return c, v, {"failed_batches_by_http": {}}
        return fetch
    monkeypatch.setattr(PT, "fetch_pool", pool(False))
    PT.stock_bars(None, tmp_path, idx[-2])
    monkeypatch.setattr(PT, "fetch_pool", pool(True))
    C, V, rep = PT.stock_bars(None, tmp_path, idx[-1])
    assert asked[0] == PT.SIZE_FROM and asked[1] > "2026-12-01"
    assert C["AAA"].pct_change().abs().max() < 0.01 and np.allclose(C["AAA"], raw["AAA"] * 13) and np.allclose(V["AAA"], 1000 / 13)
    assert np.allclose(C["BBB"], raw["BBB"]) and rep["rescaled"] == {"AAA": 13.0}


def test_an_incomplete_full_reload_is_not_cached(tmp_path, monkeypatch):
    df = pd.DataFrame({"AAA": [1.0]}, index=[pd.Timestamp("2026-12-01")])
    monkeypatch.setattr(PT, "fetch_pool", lambda *a: (df, df, {"failed_batches_by_http": {"500": 1}}))
    with pytest.raises(RuntimeError, match="incomplete"):
        PT.stock_bars(None, tmp_path, pd.Timestamp("2026-12-01"))
    assert not list(tmp_path.glob("*.pkl"))


def test_a_mix_ends_on_the_last_day_every_part_has(tmp_path):
    import cross_mix_batch112 as B112
    folder = tmp_path / "research" / "paper"
    folder.mkdir(parents=True)
    days = pd.bdate_range("2026-12-14", "2026-12-18")
    name, w = next(iter(B112.SPEC["mixes"].items()))

    # every other mix's parts exist too
    import cross_mix_batch114 as B114, cross_mix_batch120 as B120, cross_mix_batch132 as B132  # noqa: E401
    import cross_mix_batch154 as B154, cross_mix_batch156 as B156, cross_mix_batch158 as B158  # noqa: E401
    parts = {B112.ANCHOR, B120.ANCHOR, B132.ANCHOR, "namechg20_short_xs"}
    for m in (B112, B114, B120, B132):
        parts |= {p for x in m.SPEC["mixes"].values() for p in x}
    for m in (B154, B156, B158):
        parts |= {x["anchor"] for x in m.SPEC["mixes"].values()} | {p for x in m.SPEC["mixes"].values() for p in x["w"]}
    for p in parts:
        d = days[:-1] if p in w else days                   # the futures parts have not landed for the last day
        pd.Series(0.01, index=d, name="ret").rename_axis("day").to_csv(folder / f"{p}.csv")
    PT.cross_mixes(tmp_path)
    rec = json.loads((folder / f"{name}.json").read_text())
    assert rec["as_of"] == "2026-12-17" and rec["sessions"] == 4
    assert np.allclose(pd.read_csv(folder / f"{name}.csv")["ret"], 0.01 * (1 + sum(w.values())))


def test_picks_come_out_on_the_close_that_decides_them():
    """Friday's (and month end's) run logs the picks for the next close, and the scored returns do not change."""
    from etf_books_batch import SECTORS
    cal = pd.bdate_range("2025-01-01", "2026-12-31")
    rng = np.random.default_rng(3)
    walk = lambda cols: pd.DataFrame(50 * np.exp(np.cumsum(rng.normal(0, 0.01, (len(cal), len(cols))), axis=0)), index=cal, columns=cols)  # noqa: E731
    stocks, etf = walk([f"S{i}" for i in range(110)]), walk(["SPY", "TLT", *SECTORS])
    vol, rf = pd.DataFrame(1e6, index=cal, columns=stocks.columns), pd.Series(0.0, index=cal)
    parts = pd.DataFrame(rng.normal(0, 0.005, (len(cal), 3)), index=cal, columns=["SPY", "tlt_month_end", "rebal_flow_ls"])

    def run(day, pad=True):
        keep, seen = {}, cal[cal <= day]
        nxt = cal[cal > day][0] if pad else None
        ret, _ = PT.v6_books(parts.loc[seen], etf.loc[seen], stocks.loc[seen], vol.loc[seen], rf, keep, nxt)
        W = pd.DataFrame(0.0, index=cal, columns=["SPY", "TLT"])
        return ret, *PT.holdings(keep, etf.reindex(cal), W, rf, "")
    fri, mon = pd.Timestamp("2026-11-13"), pd.Timestamp("2026-11-16")
    rev = "resid_rev_weekly_x"
    _, held_f, dec_f = run(fri)
    ret, held_m, dec_m = run(mon)
    old, _, dec_old = run(fri, pad=False)
    assert dec_f["decided_on_close"] == "2026-11-13" and dec_f["trade_close"] == "2026-11-16"
    assert dec_f["weights"][rev] == held_m[rev]["weights"] == dec_m["weights"][rev]       # Friday's picks are what Monday's close trades
    assert dec_f["weights"][rev] != held_f[rev]["weights"] and dec_old["weights"][rev] == held_f[rev]["weights"]
    pd.testing.assert_frame_equal(ret, run(mon, pad=False)[0])                            # the score itself does not move
    assert ret.index[-1] == mon
    mom = "resid_mom_monthly_x"
    _, _, dec_me = run(pd.Timestamp("2026-10-30"))
    assert dec_me["weights"][mom] == run(pd.Timestamp("2026-11-02"))[1][mom]["weights"]


def test_the_price_filter_reads_the_price_quoted_that_day(monkeypatch):
    """A $0.50 stock that later reverse-split reads as $10 in the stored closes: the back-test book, the paper picks and
    the pool rule must all leave it out, and a name with no raw bar falls back to its stored price."""
    import sec_events_batch22 as B22
    import stock_ls_batch as S4
    idx = pd.bdate_range("2026-01-05", periods=60)
    C = pd.DataFrame({"OK": 10.0, "PENNY": 10.0, "NORAW": 10.0}, index=idx)
    V, flat = pd.DataFrame(1e6, index=idx, columns=C.columns), pd.Series(0.0, index=idx)
    ev = pd.DataFrame({"symbol": list(C.columns), "date": idx[50]})
    rule = B22.SPEC["books"]["late_filer20_short"]
    used = lambda: B22.event_book(ev, C, V, flat + 1, flat, rule, B22.SPEC["bps"], 0.05)[1]["events_used"]      # noqa: E731
    assert used() == 3
    monkeypatch.setattr(B22, "QUOTED", pd.DataFrame({"OK": 10.0, "PENNY": 0.5}, index=idx))
    assert used() == 2
    assert set(PT.late_filer_targets(ev, C, V, 1).index) == {"OK", "NORAW"}
    assert (B22.quoted_frame(C) >= 2).iloc[-1].to_dict() == {"OK": True, "PENNY": False, "NORAW": True}
    assert S4.B22 is B22


def test_raw_closes_are_topped_up_and_survive_a_failed_fetch(tmp_path, monkeypatch):
    idx = pd.bdate_range("2026-12-01", "2026-12-24")
    full = pd.DataFrame({"AAA": np.arange(1.0, len(idx) + 1)}, index=idx)
    asked = []

    def pool(s, start, end, adjustment="all"):
        asked.append((start, adjustment))
        q = full[(full.index >= start) & (full.index <= end)]
        return q, q, {}
    monkeypatch.setattr(PT, "fetch_pool", pool)
    PT.raw_closes(None, tmp_path, idx[-3])
    q = PT.raw_closes(None, tmp_path, idx[-1])
    pd.testing.assert_frame_equal(q, full, check_freq=False)
    assert asked[0] == (PT.SIZE_FROM, "raw") and asked[1][0] > "2026-12-01"

    def broken(*a, **k):
        raise RuntimeError("alpaca assets HTTP 500")
    monkeypatch.setattr(PT, "fetch_pool", broken)
    assert len(PT.raw_closes(None, tmp_path, idx[-1])) == len(full)
    assert PT.raw_closes(None, tmp_path / "none", idx[-1]) is None
