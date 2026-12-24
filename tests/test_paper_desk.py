"""The Lab's paper trading tracker (abg/research_bot/paper_desk.py): read-only, made-up books and prices only."""
import json
import sqlite3

from abg.research_bot import paper_desk as PD

DAYS = ["2026-11-27", "2026-11-28", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]


def make(tmp_path, alpaca="dry"):
    paper = tmp_path / "research" / "paper"
    paper.mkdir(parents=True)
    curve = [[d, 100000 * (1 + 0.004 * i)] for i, d in enumerate(DAYS[2:])]
    for name in ("tlt_month_end", "rebal_flow_ls", "blend_flow_long"):
        (paper / f"orders_{name}.json").write_text(json.dumps({
            "book": name, "paper_only": True, "sent_to_broker": False, "track_from": "2026-12-01", "as_of": DAYS[-1],
            "start_equity": 100000.0, "equity": curve[-1][1], "pnl": curve[-1][1] - 1e5, "total_return": curve[-1][1] / 1e5 - 1,
            "positions": [{"symbol": "ZZB", "shares": 100.0, "price": 90.0, "value": 9000.0, "weight": 0.09}], "cash": 91000.0,
            "orders": [{"day": "2026-12-01", "symbol": "ZZB", "side": "buy", "shares": 100.0, "price": 90.0, "notional": 9000.0,
                        "cost_est": 0.9, "status": "filled (paper)"}], "curve": curve}))
    (paper / "zz_mix.json").write_text(json.dumps({"book": "zz_mix", "track_from": "2026-12-01", "tier": "kept (watch)"}))
    (paper / "zz_mix.csv").write_text("day,ret\n" + "".join(f"{d},-0.002\n" for d in DAYS[2:]))
    if alpaca:
        (paper / "alpaca_plan.json").write_text(json.dumps({"trade_close": "2026-12-07", "decided_on_close": DAYS[-1], "for_session": "2026-12-08",
            "scale": 0.25, "orders": [{"symbol": "ZZB", "side": "buy", "qty": 10, "est_notional": 900.0}], "flags": [],
            "books": {"tlt_month_end": {"rows": [{"symbol": "ZZB", "target_shares": 10, "slice_shares": 0, "order_shares": 10, "left_as_drift": False}]}}}))
        (paper / "alpaca_slices_dry.json").write_text(json.dumps({"tlt_month_end": {"ZZB": 10}}))
        if alpaca == "sent":
            (paper / "alpaca_sent.jsonl").write_text(json.dumps({"at": "2026-12-07T21:00", "symbol": "ZZB", "side": "buy", "qty": 10, "status": "filled"}) + "\n")
    con = sqlite3.connect(tmp_path / "stocks.sqlite3")
    con.execute("CREATE TABLE bars (symbol TEXT, day TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, adjusted INTEGER)")
    con.executemany("INSERT INTO bars VALUES ('SPY', ?, 0, 0, 0, ?, 0, 1)", [(d, 500 + i) for i, d in enumerate(DAYS)])
    con.commit()
    con.close()
    return tmp_path


def test_lists_every_paper_book_and_marks_the_alpaca_three(tmp_path):
    v = PD.view(make(tmp_path))
    ids = [b["id"] for b in v["books"] if not b.get("waiting")]
    assert set(ids) == {"tlt_month_end", "rebal_flow_ls", "blend_flow_long", "zz_mix"} and ids[-1] == "zz_mix"
    on = {b["id"]: b["where"] for b in v["books"]}
    assert on["tlt_month_end"] == "Alpaca paper (dry run)" and on["zz_mix"] == "Inside DAISY only"
    assert v["alpaca"]["mode"] == "dry run" and v["alpaca"]["slices_are"] == "dry run" and v["alpaca"]["n_sent"] == 0
    t = next(b for b in v["books"] if b["id"] == "tlt_month_end")
    assert t["alpaca_slice"] == {"ZZB": 10} and t["alpaca_plan"]["rows"][0]["order_shares"] == 10


def test_spy_is_the_same_days_from_the_close_before(tmp_path):
    v = PD.view(make(tmp_path))
    t = next(b for b in v["books"] if b["id"] == "tlt_month_end")
    assert t["spy_curve"][0][0] == "2026-12-01" and abs(t["spy_return"] - (505 / 501 - 1)) < 1e-4   # anchored on Nov 28's close
    assert abs(t["vs_spy"] - (t["total_return"] - t["spy_return"])) < 1e-5
    z = next(b for b in v["books"] if b["id"] == "zz_mix")
    assert z["total_return"] < 0 and z["sessions"] == 4


def test_sending_and_stopped_modes(tmp_path):
    assert PD.view(make(tmp_path, alpaca="sent"))["alpaca"]["mode"] == "sending"
    (tmp_path / "research" / "paper" / "ALPACA_STOP").write_text("")
    assert PD.view(tmp_path)["alpaca"]["mode"] == "stopped"


def test_nothing_on_paper_says_so(tmp_path):
    v = PD.view(tmp_path)
    assert all(b["waiting"] for b in v["books"]) and "not in data" in v["why"] and v["alpaca"]["mode"] == "not started"


def test_projection_gets_a_realistic_line_and_spy(tmp_path):
    import numpy as np
    import pandas as pd
    from abg.research_bot import lab as LB
    from abg.research_bot.desks import REALISTIC_KEEP, fan, fan_extras
    days = pd.bdate_range("2019-01-02", periods=900)
    rng = np.random.default_rng(1)
    r = pd.Series(rng.normal(0.0008, 0.01, len(days)), index=days, name="ret")
    (tmp_path / "research" / "books").mkdir(parents=True)
    csv = tmp_path / "research" / "books" / "zz_test_book.csv"
    r.to_csv(csv)
    con = sqlite3.connect(tmp_path / "stocks.sqlite3")
    con.execute("CREATE TABLE bars (symbol TEXT, day TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, adjusted INTEGER)")
    px = 300 * np.cumprod(1 + rng.normal(0.0004, 0.011, len(days) + 1))
    con.executemany("INSERT INTO bars VALUES ('SPY', ?, 0, 0, 0, ?, 0, 1)", [(str(d.date()), float(p)) for d, p in zip([days[0] - pd.Timedelta(days=1), *days], px)])
    con.commit()
    con.close()
    f = fan(csv)
    out = LB._with_spy(tmp_path, csv, f)
    assert out["spy_curve"] and out["spy_curve"][0][0] == "2019-01"
    assert len(f["realistic_p50"]) == len(f["p50"]) == len(f["spy_p50"]) == 13 and f["realistic_keep"] == REALISTIC_KEEP
    assert f["realistic_p50"][-1] < f["p50"][-1]                        # keeping part of the edge ends lower
    assert "spy_p50" not in fan_extras(r.to_numpy(), None)             # no SPY bars: no SPY line, never a made-up one


def test_stop_freezes_the_value_keeps_history_and_resume_restarts(tmp_path):
    import pytest
    d = make(tmp_path)
    log = tmp_path / "research" / "paper" / PD.STOPS
    with pytest.raises(KeyError):
        PD.set_stop(d, "nope", True, known={"zz_mix"})
    with pytest.raises(ValueError):
        PD.set_stop(d, "zz_mix", False)                      # not stopped yet
    # stopped after the Dec 2 close (8 PM ET): Dec 3 and Dec 4 are sat out, the curve stays flat, the days stay listed
    log.write_text(json.dumps({"book": "zz_mix", "action": "stop", "at": "2026-12-03T01:00:00+00:00", "by": "T"}) + "\n")
    v = {b["id"]: b for b in PD.view(d)["books"]}
    z = v["zz_mix"]
    assert z["stopped"]["last_session_in"] == "2026-12-02" and len(z["curve"]) == 4
    assert z["curve"][-1][1] == z["curve"][-2][1] and z["equity"] == round(100000 * 0.998 * 0.998, 2)
    assert v["tlt_month_end"]["stopped"] is None and PD.stopped(d) == {"zz_mix": PD.stop_log(d)["zz_mix"][-1]}
    # a stop placed during the session leaves that day out too
    assert PD._cut_day("2026-12-04T15:00:00+00:00") == "2026-12-03" and PD._cut_day("2026-12-04T22:00:00+00:00") == "2026-12-04"
    with pytest.raises(ValueError):
        PD.set_stop(d, "zz_mix", True)                       # already stopped
    with log.open("a") as fh:                                # resumed after the Dec 3 close: Dec 4 counts again
        fh.write(json.dumps({"book": "zz_mix", "action": "resume", "at": "2026-12-04T01:00:00+00:00"}) + "\n")
    z = {b["id"]: b for b in PD.view(d)["books"]}["zz_mix"]
    assert z["stopped"] is None and z["sat_out"] == [["2026-12-02", "2026-12-03"]] and z["equity"] == round(100000 * 0.998 ** 3, 2)
    row = PD.set_stop(d, "zz_mix", True, "T", known={"zz_mix"})
    assert row["paper_only"] is True and row["action"] == "stop" and "zz_mix" in PD.stopped(d)


def test_alpaca_plan_zeroes_a_stopped_book():
    import importlib.util
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "scripts"))
    spec = importlib.util.spec_from_file_location("paper_alpaca_t", root / "scripts" / "paper_alpaca.py")
    PA = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(PA)
    acct = {"equity": 100000.0, "start_equity": 100000.0}
    ahead = {"decided_on_close": "2026-12-04", "trade_close": "2026-12-07", "for_session": "2026-12-08", "closes": {c: 100.0 for c in PA.SYMS},
             "weights": {b: {c: 0.5 for c in PA.SYMS} for b in PA.PO.BOOKS}}
    slices = {b: {c: 100 for c in PA.SYMS} for b in PA.PO.BOOKS}
    p = PA.plan(ahead, {b: acct for b in PA.PO.BOOKS}, slices, 0.25, {"tlt_month_end"})
    rows = {r["symbol"]: r for r in p["books"]["tlt_month_end"]["rows"]}
    assert p["books"]["tlt_month_end"]["reduce_only"] and all(r["target_shares"] == 0 for r in rows.values())
    assert not p["books"]["rebal_flow_ls"]["reduce_only"] and any("stopped from the site" in f for f in p["flags"])


def test_every_tracked_book_is_listed_before_its_first_run(tmp_path):
    """A book scripts/paper_track.py puts on paper shows on the page even before the nightly run writes it. Made-up data."""
    import json as _j
    from abg.research_bot import paper_desk as P
    names = P.tracked_books()
    assert {"formd_burn20_short", "formd_fastburn20_short", "unreg_burn20_short", "blend_v6_clean", "tlt_month_end"} <= set(names)
    paper = tmp_path / "research" / "paper"
    paper.mkdir(parents=True)
    (paper / "late_filer20_short.json").write_text(_j.dumps({"status": "data fetch failed"}))
    v = P.view(tmp_path)
    got = {b["id"]: b for b in v["books"]}
    assert set(names) <= set(got) and v["available"]
    assert got["formd_burn20_short"]["waiting"] and got["late_filer20_short"]["waiting_pill"] == "waiting for data"


def test_each_book_carries_what_it_does_and_its_trade_log(tmp_path):
    v = {b["id"]: b for b in PD.view(make(tmp_path))["books"]}
    t = v["tlt_month_end"]
    assert "Treasuries" in str(t["about"]["what"]) and [r["symbol"] for r in t["trades"]] == ["ZZB"]
    assert v["zz_mix"]["trades"] == [] and "about" in v["zz_mix"]


def test_futures_books_compare_with_nq_buy_and_hold(tmp_path):
    from abg.research_bot import lab as LB
    f = tmp_path / "fut_x.csv"
    f.write_text("day,ret,nq_ret\n2026-12-08,0.01,0.02\n2026-12-09,0.0,-0.01\n")
    nq = PD.nq_returns(f, "nq_ret")
    assert PD._vs_nq([["2026-12-08", 101000.0], ["2026-12-09", 101000.0]], nq) == [["2026-12-08", 102000.0], ["2026-12-09", 100980.0]]
    assert PD._vs_nq([["2026-12-10", 1.0]], nq) == [] and PD.nq_returns(tmp_path / "none.csv") == {}
    books = tmp_path.joinpath("research", "books"); books.mkdir(parents=True)
    days = [f"2024-0{m}-0{d}" for m in (1, 2) for d in (2, 3, 4)]
    (books / "nq_buy_hold.csv").write_text("day,ret\n" + "".join(f"{d},0.01\n" for d in days))
    (tmp_path / "s.csv").write_text("day,ret\n" + "".join(f"{d},0.0\n" for d in days))
    out = LB._with_spy(tmp_path, tmp_path / "s.csv", None, futures=True)
    assert [k for k, _ in out["nq_curve"]] == ["2024-01", "2024-02"] and abs(out["nq_curve"][-1][1] - 1.01 ** 6) < 1e-3
    assert LB._with_spy(tmp_path, tmp_path / "s.csv", None)["nq_curve"] is None


def test_loop_appended_and_day_leg_books_are_listed():
    t = PD.tracked_books()
    assert {"formd_fastburn20_short_x3_efit", "hungry_union20_short_x2_efit", "noise_lev_long", "blend_v29"} <= set(t)
    assert all(b in PD.PLAIN for b in t)


def test_decision_log_reads_added_dropped_resized(tmp_path):
    import json as _j
    from abg.research_bot import paper_desk as PD
    w = {"2026-12-08": {"AAA": -0.03, "BBB": -0.03, "SPY": 0.06}, "2026-12-09": {"AAA": -0.03, "CCC": -0.03, "SPY": 0.09}}
    for day, x in w.items():
        (tmp_path / f"decided_zz_book_{day}.json").write_text(_j.dumps({"decided_on_close": "2026-12-04", "weights": x}))
    (tmp_path / "decisions.jsonl").write_text(_j.dumps({"book": "zz_book", "for_session": "2026-12-09", "ts": "2026-12-08T03:41:00+00:00", "late": False, "hash": "ab" * 8}) + "\n")
    r = PD.decisions(tmp_path)["zz_book"]
    assert [x["for_session"] for x in r] == ["2026-12-09", "2026-12-08"] and r[1]["first"]
    assert [a["symbol"] for a in r[0]["added"]] == ["CCC"] and r[0]["dropped"] == ["BBB"]
    assert r[0]["resized"] == [{"symbol": "SPY", "from": 0.06, "to": 0.09}] and r[0]["logged_at"].startswith("2026-12-08")


def test_trades_from_target_weights_with_realised_pnl(tmp_path):
    import json as _j
    import sqlite3
    from abg.research_bot import order_log as OL
    paper = tmp_path / "research" / "paper"; paper.mkdir(parents=True)
    for i, (day, w) in enumerate((("2026-12-02", {"ZZA": -0.05}), ("2026-12-03", {"ZZA": -0.05}), ("2026-12-04", {}))):
        (paper / f"decided_zz_short_{day}.json").write_text(_j.dumps({"trade_close": day, "for_session": day, "weights": w}))
    con = sqlite3.connect(tmp_path / "stocks.sqlite3")
    con.execute("CREATE TABLE bars (symbol TEXT, day TEXT, close REAL)")
    con.executemany("INSERT INTO bars VALUES (?,?,?)", [("ZZA", "2026-12-02", 10.0), ("ZZA", "2026-12-04", 8.0)])
    con.commit(); con.close()
    rows = [r for r in OL.view(tmp_path)["rows"] if r["book"] == "zz_short"]
    assert [r["side"] for r in rows] == ["buy to cover", "sell short"]          # newest first
    assert rows[1]["shares"] == 500.0 and rows[0]["pnl"] == 1000.0            # short 500 at 10, cover at 8


def test_records_and_sparkle_come_from_stored_files(tmp_path):
    from abg.research_bot import paper_desk as PD
    (tmp_path / "29-edge-search.md").write_text("## Batch 7 result\n\nzz_book made 1.2.\n\nOther text.\n\n## Batch 8\n\nnothing\n")
    (tmp_path / "ledger.csv").write_text("name,script,spec_fingerprint,trials_added,trials_after,where,provenance,result_sha256,ran_at,note\nbatch7,s.py,,3,10,server,,,2026-12-01,x\n")
    r = PD.records("zz_book", tmp_path)
    assert [x["title"] for x in r["sections"]] == ["Batch 7 result"] and r["sections"][0]["text"] == "zz_book made 1.2."
    assert [x["name"] for x in r["ledger"]] == ["batch7"]
    sp = PD.sparkle({"name": "ZZ", "track_from": "2026-12-01", "sessions": 3, "total_return": 0.01, "spy_return": 0.005, "tier": "hindsight mix", "trades": [], "trades_note": "A mix.", "flags": []}, None)
    assert sp["chip"] == "hindsight" and "+1.00%" in sp["text"] and "A mix." in sp["text"]


def test_paper_lessons_compare_each_book_with_its_backtest_pace_and_spy(tmp_path):
    root = make(tmp_path)
    books = root / "research" / "books"
    books.mkdir(parents=True)
    (books / "batch1_zz_mix.csv").write_text("day,ret\n" + "".join(f"2021-01-{1 + i % 28:02d},{0.001 if i % 2 else 0.003}\n" for i in range(100)))
    L = PD.view(root)["lessons"]
    z = next(r for r in L["books"] if r["id"] == "zz_mix")
    m, sd = 0.002, PD.statistics.stdev([0.001, 0.003] * 50)
    assert abs(z["pace"] - ((1 + m) ** 4 - 1)) < 1e-5 and abs(z["range"] - sd * 2) < 1e-5     # 4 sessions
    assert abs(z["z"] - round((4 * -0.002 - 4 * m) / (sd * 2), 2)) < 0.011 and z["verdict"].startswith("behind")
    assert z["family"] == "Filing-event shorts" and PD.family("mix_v112a") == "Cross-desk mixes" and L["too_early"] and L["sessions"] == 4
    same = [r for r in L["books"] if r["id"] in ("tlt_month_end", "rebal_flow_ls", "blend_flow_long")]
    assert sum(r["same_as"] is None for r in same) == 1                       # identical streams counted once
    assert next(r for r in same if r["id"] == "tlt_month_end")["verdict"].startswith("not in data")
    assert "not measurable yet" in L["fills"] and "retuned" in L["rule"]


def test_signal_books_read_one_row_per_signal(tmp_path):
    import json as _j
    from abg.research_bot import paper_desk as PD
    (tmp_path / "tb_runaway.csv").write_text("ts,day,side,stop,t1,entry,exit,how,R_pts,pts_net,r_net,status,after_rule_fixed\n"
                                             "2026-12-09T10:31:00,2026-12-09,long,21000,21040,21010,21040,target,10,28,2.8,closed,True\n")
    (tmp_path / "tb_runaway.json").write_text(_j.dumps({"signals": 1, "scored": 1, "all": {"trades": 1, "avg_r_net": 2.8, "win_rate": 1.0, "pf": None}}))
    t = PD.signal_trades(tmp_path, "tb_runaway")
    assert t[0]["side"] == "buy" and t[0]["price"] == 21010.0 and "+2.80R" in t[0]["status"]
    w = PD._waiting(tmp_path, "tb_runaway")
    assert w["waiting_pill"] == "per-signal score" and "1 signals" in w["waiting"] and "tb_runaway" in PD.tracked_books()


def test_snapshot_keeps_first_written_days_and_the_desk_shows_rewrites(tmp_path):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import paper_track as PT
    root = make(tmp_path)
    paper = root / "research" / "paper"
    (paper / "zz_part.csv").write_text(",ret\n2026-12-01,0.01\n")                 # pandas header without "day"
    (paper / "notes.csv").write_text("symbol,weight\nZZB,1\n")                    # not a book record
    out = PT.snapshot(paper, "2026-12-04")
    assert out["books"] == 2 and (paper / "snapshots" / "2026-12-04" / "zz_mix.csv").exists()
    assert not (paper / "snapshots" / "2026-12-04" / "notes.csv").exists()
    L = PD.view(root)["lessons"]
    assert next(r for r in L["books"] if r["id"] == "zz_mix")["revised_days"] == 0 and L["revisions"].startswith("0 books")
    (paper / "zz_mix.csv").write_text("day,ret\n" + "".join(f"{d},{-0.004 if d == DAYS[2] else -0.002}\n" for d in DAYS[2:]) + "2026-12-07,0.001\n")
    PT.snapshot(paper, "2026-12-07")                                               # a rewrite of Dec 1 never replaces its first value
    import json
    assert json.loads((paper / "snapshots" / "first_seen.json").read_text())["zz_mix"]["2026-12-01"] == -0.002
    z = next(r for r in PD.view(root)["lessons"]["books"] if r["id"] == "zz_mix")
    assert z["revised_days"] == 1 and abs(z["revised_by"] + 0.002) < 1e-9


def test_market_adjusted_takes_out_beta_times_the_market_move():
    m = [0.01, -0.02, 0.005, -0.01, 0.015, 0.0]
    curve, eq = [], 100000.0
    for i, x in enumerate(m):
        eq *= 1 + x
        curve.append([f"2026-12-{i + 1:02d}", eq])
    beta, adj = PD.market_adjusted([2 * x + 0.001 for x in m], curve)
    assert abs(beta - 2.0) < 0.01 and abs(adj - 0.006) < 1e-4
    assert PD.market_adjusted([0.01] * 4, curve[:4]) == (None, None)            # too few days to say


def test_futures_pass_runs_databento_books_then_mixes_then_snapshot(tmp_path, monkeypatch):
    import sys
    import types
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import pandas as pd
    import paper_track as PT
    calls = []
    def boom():
        calls.append("tb")
        raise RuntimeError("422 not yet published")                              # one step failing never stops the rest
    monkeypatch.setitem(sys.modules, "paper_tb_validated", types.SimpleNamespace(main=boom))
    monkeypatch.setitem(sys.modules, "paper_fut_first60", types.SimpleNamespace(main=lambda: calls.append("fut")))
    monkeypatch.setattr(PT, "cross_mixes", lambda d: calls.append("mix") or {})
    monkeypatch.setattr(PT, "snapshot", lambda f, day: calls.append(f"snap {day}") or {})
    PT.futures_pass(tmp_path, pd.Timestamp("2026-12-15"))
    assert calls == ["tb", "fut", "mix", "snap 2026-12-15"]


def test_a_stopped_book_is_judged_only_on_the_days_it_ran(tmp_path):
    book = lambda **k: {"id": "zz", "name": "ZZ", "total_return": 0.01, "spy_return": 0.05,  # noqa: E731
                        "curve": [["2026-12-01", 101000.0], ["2026-12-02", 101000.0], ["2026-12-03", 101000.0]],
                        "spy_curve": [["2026-12-01", 99000.0], ["2026-12-02", 102000.0], ["2026-12-03", 105000.0]], **k}
    run = PD.paper_lessons(tmp_path, [book()], "dry run")["books"][0]
    off = PD.paper_lessons(tmp_path, [book(stopped={"last_session_in": "2026-12-01"})], "dry run")
    assert run["sessions"] == 3 and run["spy"] == 0.05
    assert off["books"][0]["sessions"] == 1 and off["books"][0]["spy"] == -0.01 and off["books"][0]["verdict"].startswith("stopped")
    assert off["notes"]


def test_fast_books_are_scored_by_the_trade(tmp_path):
    """Per-trade table (display only): signal books in R with took/skipped apart, the sleeve from its trade file, a
    futures rule against its back-test's average losing day, and "not in data" where nothing sets 1R."""
    data = make(tmp_path)
    paper, books = data / "research" / "paper", data / "research" / "books"
    books.mkdir()
    (paper / "tb_validated.json").write_text(json.dumps({"book": "tb_validated", "track_from": "2026-12-01"}))
    (paper / "tb_validated.csv").write_text("ts,day,side,status,r_net,took\n2026-12-01 10:00,2026-12-01,1,ok,1.0,took\n"
                                            "2026-12-02 10:00,2026-12-02,1,ok,-1.0,skipped\n2026-12-03 10:00,2026-12-03,1,ok,0.5,took\n"
                                            "2026-12-04 10:00,2026-12-04,1,no bars,,\n")
    (paper / "fast_sleeve_r05.json").write_text(json.dumps({"book": "fast_sleeve_r05", "track_from": "2026-12-01"}))
    (paper / "fast_sleeve_r05.csv").write_text("day,ret\n2026-12-01,0.005\n2026-12-02,-0.005\n")
    (paper / "fast_sleeve_r05_trades.csv").write_text("day,part,r\n2026-12-01,nq_1030,1.0\n2026-12-02,day_rule,-1.0\n2026-12-02,nq_1030,bad\n")
    for b in ("fut_first60_follow", "fut_first30_mix"):
        (paper / f"{b}.json").write_text(json.dumps({"book": b, "track_from": "2026-12-01"}))
        (paper / f"{b}.csv").write_text("day,ret\n2026-12-01,0.008\n2026-12-02,0\n2026-12-03,-0.004\n")
    (books / "batch84_fut_first60_follow.csv").write_text("day,ret\n" + "".join(f"2021-{m:02d}-{d:02d},{'-0.004' if d % 2 else '0.006'}\n" for m in (1, 3, 5) for d in range(1, 29)))
    pt = PD.view(data)["per_trade"]
    rows = {r["name"]: r for r in pt["rows"]}
    ids = [r["id"] for r in pt["rows"]]
    assert pt["available"] and "zz_mix" not in ids and "fut_first30_mix" not in ids and "tlt_month_end" not in ids
    sig = [r for r in pt["rows"] if r["id"] == "tb_validated"]
    assert [(r["trades"], r["avg_r"]) for r in sig] == [(3, 0.167), (2, 0.75), (1, -1.0)] and sig[1]["name"].endswith("(signals you took)")
    sl = next(r for r in pt["rows"] if r["id"] == "fast_sleeve_r05")
    assert (sl["trades"], sl["avg_r"], sl["worst_run"]) == (2, 0.0, 1)
    fu = next(r for r in pt["rows"] if r["id"] == "fut_first60_follow")
    assert (fu["trades"], fu["avg_r"], fu["win_rate"]) == (2, 0.5, 0.5) and "-0.40%" in fu["unit"], fu       # +2R and -1R; the flat day is no trade
    assert PD.trade_stats([])["trades"] == 0 and PD.trade_stats([1.0, 1.0, -0.5, 1.5])["need"] == 6           # (2 x 0.866 / 0.75)^2 = 5.3, rounded up
    assert rows and PD.is_fast("noise_lev_long") and not PD.is_fast("fut_trend_50d")


def test_the_replay_check_line_counts_matches_and_names_the_last_difference(tmp_path):
    assert PD.replay_check(tmp_path) is None
    f = tmp_path / "research" / "paper" / "replay_check.json"
    f.parent.mkdir(parents=True)
    ok = {"live": 2, "replay": 2, "same": 2, "only_live": [], "only_replay": []}
    f.write_text(json.dumps({"days": {"2026-12-28": {"noise_day4_both": {**ok, "same": 1, "only_live": [["SOXX", "10:00", "long"]], "only_replay": [["SOXX", "10:30", "long"]]}},
                                      "2026-12-29": {"noise_lev_long": ok, "noise_day4_both": ok}}}))
    line = PD.replay_check(tmp_path)
    assert "2026-12-29" in line and "took 4 entries" in line and "logged 4" in line and "1 had a difference" in line and "2026-12-28 in noise_day4_both" in line
    f.write_text(json.dumps({"days": {"2026-12-30": {"skipped": "SPY: no minutes for 2026-12-30 yet"}}}))
    assert "not in data" in PD.replay_check(tmp_path)
