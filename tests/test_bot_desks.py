"""The Bots section's Day desk and Swing desk payload: honest when nothing has run, and read from the stored
results when something has. Made-up tickers and numbers."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from abg.research_bot import desks as DK
from abg.research_bot.tracker import Tracker

NOW = datetime(2026, 12, 3, 15, 0, tzinfo=ZoneInfo("America/New_York"))


def test_nothing_run_reads_as_not_armed_and_not_in_data(tmp_path):
    tr = Tracker.for_data_dir(tmp_path)
    d = DK.desks(tmp_path, tr, NOW)
    for desk in ("day", "swing"):
        assert d[desk]["armed"] is False and d[desk]["kill_switch"] == "not armed" and d[desk]["loss_limit"] is None
        assert d[desk]["paper_today"] == {"day": "2026-12-03", "signals": 0, "closed": 0, "r": None}
    assert [b["ran"] for b in d["swing"]["books"]] == [False] * 4 and d["day"]["books"] == []
    assert d["lab"] == {"batches": [], "ledger_trials": 0, "holdout_used": []} and d["goal_sharpe"] == 1.2


def test_stored_results_show_with_their_gap_to_the_goal(tmp_path):
    books = tmp_path / "research" / "books"
    books.mkdir(parents=True)
    (books / "etf_trend_v1.json").write_text(json.dumps({"arms": {
        "long_short": {"verdict": "fails", "passed": 2, "of": 3, "full": {"sharpe": 0.296, "max_dd": -0.089}},
        "long_flat": {"verdict": "passes", "passed": 3, "of": 3, "full": {"sharpe": 0.5, "max_dd": -0.088}}}}))
    (books / "rules_batch_1.json").write_text(json.dumps({"variants": {"crisis_off": {"verdict": "fails", "passed": 1, "of": 3, "wf": {"sharpe": 0.3, "max_dd": -0.2}}}}))
    (books / "book_mix_v1.json").write_text(json.dumps({"blends": {"three": {"schemes": {"equal": {"sharpe": 0.7, "max_dd": -0.1}}}, "four": {"available": False}}}))
    (books / "composite_v1.json").write_text("{not json")
    led = tmp_path / "research_bot" / "search"
    led.mkdir(parents=True)
    (led / "ledger.json").write_text(json.dumps({"trials": [{}] * 14, "holdout_used": {}, "batches": {"1": {"rows": [
        {"variant": "orb_a", "passed": 5, "of": 8, "mean_r": 0.052, "t": 1.57, "trades": 560}, {"variant": "orb_b", "passed": 8, "of": 8, "mean_r": 0.1}]}}}))
    d = DK.desks(tmp_path, Tracker.for_data_dir(tmp_path), NOW)
    by = {b["id"]: b for b in d["swing"]["books"]}
    assert by["etf_trend_v1"]["passing"] == ["long_flat"] and by["etf_trend_v1"]["arms"][0]["gap_to_goal"] == -0.904
    assert by["rules_batch_1"]["arms"][0]["sharpe"] == 0.3 and by["composite_v1"]["ran"] is False
    assert by["book_mix_v1"]["arms"] == [{"arm": "three, equal weights", "verdict": "diagnostic", "checks": None, "passed": None, "of": None,
                                          "sharpe": 0.7, "max_dd": -0.1, "gap_to_goal": -0.5}, {"arm": "four", "verdict": None, "checks": None, "passed": None,
                                          "of": None, "sharpe": None, "max_dd": None, "gap_to_goal": None}]
    assert by["etf_trend_v1"]["arms"][0]["checks"] is None and by["etf_trend_v1"]["curves"] == {} and "corr" not in by["etf_trend_v1"]
    assert d["swing"]["passing_tests"] == ["ETF trend book: long_flat"] and d["swing"]["armed"] is False   # a pass is not armed
    assert d["lab"]["ledger_trials"] == 14 and d["lab"]["batches"][0]["passing"] == ["orb_b"] and d["day"]["passing_tests"] == ["orb_b"]
    assert d["lab"]["batches"][0]["best"]["variant"] == "orb_b"


def test_book_signals_for_the_signals_page_are_recent_and_marked_untested(tmp_path):
    from types import SimpleNamespace
    tr = Tracker.for_data_dir(tmp_path)
    rows = {"zz_day": [{"ts": "2026-12-02T10:05:00-05:00", "symbol": "ZZQ", "side": "long", "price": 10.0, "stop": 9.5, "target": None, "reason": "why"},
                       {"ts": "2026-11-01T10:05:00-05:00", "symbol": "OLD", "side": "long", "price": 1.0, "stop": None, "target": None, "reason": ""}]}
    fake = SimpleNamespace(strategies=lambda: [{"id": "zz_day", "version": 1, "name": "ZZ day", "style": "day", "status": "research"},
                                              {"id": "signals_log", "version": 1, "name": "Signals", "style": "swing", "status": "research"}],
                           q=lambda sql, a: [r for r in rows.get(a[0], []) if a[2] <= r["ts"][:10] <= a[3]])
    got = DK.book_signals(fake, "2026-12-03", skip=("signals_log",))
    assert [(r["symbol"], r["book"], r["desk"], r["untested"]) for r in got] == [("ZZQ", "ZZ day", "day", True)]
    assert DK.book_signals(tr, "2026-12-03") == []


def test_kept_books_show_back_test_paper_record_and_fan(tmp_path):
    import numpy as np
    import pandas as pd
    tr = Tracker.for_data_dir(tmp_path)
    assert [k["paper"] for k in DK.desks(tmp_path, tr, NOW)["kept"]] == [None] * 4               # nothing stored: honest blanks
    assert all(k["fan"] is None and k["backtest"]["sharpe"] is None for k in DK.desks(tmp_path, tr, NOW)["kept"])
    books, paper = tmp_path / "research" / "books", tmp_path / "research" / "paper"
    books.mkdir(parents=True), paper.mkdir(parents=True)
    (books / "flow_batch5.json").write_text(json.dumps({"blends": {"blend_flow_long": {"sharpe": 1.065, "cagr": 0.1251, "max_dd": -0.1707,
                                            "verdict": "fails", "spy_same_window": 0.551, "halves_sharpe": [0.9, 1.2]}}, "books": {"rebal_flow_ls": {"sharpe": 0.599}}}))
    idx = pd.bdate_range("2015-01-02", periods=1500)
    pd.Series(np.random.default_rng(3).normal(0.0005, 0.006, 1500), index=idx, name="ret").to_csv(books / "flow5_blend_flow_long.csv", header=True)
    (paper / "blend_flow_long.json").write_text(json.dumps({"sessions": 3, "total_return": 0.00323, "status": "ok", "flags": [], "windows": None}))
    (paper / "tlt_month_end.json").write_text(json.dumps({"sessions": 3, "status": "ok", "windows": [{"month": "2026-11", "status": "done"},
                                                         {"month": "2026-12", "entry_close": "2026-12-23", "exit_close": "2026-12-31", "status": "upcoming"}]}))
    d = DK.desks(tmp_path, tr, NOW)
    k = {x["id"]: x for x in d["kept"]}
    b = k["blend_flow_long"]
    assert d["keep_floor"] == 1.0 and b["backtest"]["above_floor"] is True and b["backtest"]["kept_under_floor"] == 1.0 and b["backtest"]["gap_to_goal"] == -0.135 and b["backtest"]["verdict"] == "fails"
    assert "final exam" in b["label"] and b["paper"]["sessions"] == 3 and b["curve"]
    f = b["fan"]
    assert f["months"] == 12 and len(f["p50"]) == 13 and f["p5"][0] == f["p95"][0] == 1.0 and f["p5"][12] < f["p50"][12] < f["p95"][12]
    assert DK.fan(books / "flow5_blend_flow_long.csv") == f                                        # same seed, same fan
    assert k["rebal_flow_ls"]["backtest"]["above_floor"] is False and k["tlt_month_end"]["next_window"]["month"] == "2026-12"


def test_paper_plan_lists_only_open_windows(tmp_path):
    assert DK.paper_plan(tmp_path) == []
    paper = tmp_path / "research" / "paper"
    paper.mkdir(parents=True)
    (paper / "tlt_month_end.json").write_text(json.dumps({"windows": [{"month": "2026-11", "status": "done"},
        {"month": "2026-12", "signal_close": "2026-12-22", "entry_close": "2026-12-23", "exit_close": "2026-12-31", "rebal_flow_side": "not set yet", "status": "upcoming"}]}))
    rows = DK.paper_plan(tmp_path)
    assert [r["trade"] for r in rows] == ["Buy TLT", "not set yet"] and all(r["month"] == "2026-12" and "paper only" in r["label"] for r in rows)


def test_five_book_mix_shows_its_holdout_run_only_when_stored(tmp_path):
    tr = Tracker.for_data_dir(tmp_path)
    v6 = lambda: next(k for k in DK.desks(tmp_path, tr, NOW)["kept"] if k["id"] == "blend_v6")   # noqa: E731
    assert v6()["holdout"] == {"ran": False, "verdict": "not run yet"}
    books = tmp_path / "research" / "books"
    books.mkdir(parents=True)
    (books / "stock_batch6.json").write_text(json.dumps({"spy_same_window": 0.625, "blends": {"blend_v6": {"sharpe": 1.293, "verdict": "passes", "max_dd": -0.1397}}}))
    (books / "holdout_v6.json").write_text(json.dumps({"verdict": "does not hold up", "holdout": {"sharpe": 0.31, "max_dd": -0.09}, "spy_holdout": {"sharpe": 0.9}}))
    k = v6()
    assert k["backtest"]["verdict"] == "passes" and k["backtest"]["above_floor"] is True and k["backtest"]["spy_same_window"] == 0.625
    assert k["holdout"]["ran"] and k["holdout"]["verdict"] == "does not hold up" and k["holdout"]["sharpe"] == 0.31 and k["holdout"]["spy_sharpe"] == 0.9


def test_num_survives_odd_shapes():
    from abg.research_bot.desks import _num
    assert _num({"sharpe": 0.6254}) == 0.625 and _num({"x": 1}) is None and _num([1]) is None and _num("n/a") is None
    assert _num("1.25") == 1.25 and _num(float("nan")) is None and _num(True) is None


def test_paper_order_book_follows_the_tracked_return_and_sends_nothing(tmp_path):
    import sys
    from pathlib import Path
    import numpy as np
    import pandas as pd
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import paper_orders as P
    idx = pd.bdate_range("2024-06-03", "2026-12-31")
    rng = np.random.default_rng(3)
    close = pd.DataFrame({"SPY": 500 * np.cumprod(1 + rng.normal(0.0004, 0.01, len(idx))), "TLT": 90 * np.cumprod(1 + rng.normal(0.0001, 0.009, len(idx)))}, index=idx)
    close.loc[close.index > "2026-12-03"] = np.nan                       # sessions not finished yet
    rf = pd.Series(0.04 / 252, index=idx)
    res = P.build(close, rf)                                             # raises if the rebuilt mix differs from paper_track
    assert set(res) == set(P.BOOKS) and all(r["sent_to_broker"] is False and r["as_of"] == "2026-12-03" for r in res.values())
    mix = res["blend_flow_long"]
    assert mix["orders"] and mix["orders"][0]["day"] == "2026-11-30" and mix["orders"][0]["side"] == "buy"
    assert abs(mix["cash"] + sum(p["value"] for p in mix["positions"]) - mix["equity"]) < 0.02
    assert res["tlt_month_end"]["orders"] == [] and res["tlt_month_end"]["positions"] == []      # early December: cash
    # a longer look: TLT is bought before the last five sessions of a month and sold on the last one
    bk, _, _ = P.books(close, rf)
    _, e_pos = P.month_pos(close.index)
    w = pd.DataFrame({"SPY": 0.0, "TLT": (e_pos < 5).astype(float)}, index=close.index)
    o = P.order_book("tlt_month_end", close, bk["tlt_month_end"], w, {"TLT": 2.0}, track_from="2026-10-01")
    sides = [(x["day"], x["side"]) for x in o["orders"]]
    assert sides == [("2026-10-23", "buy"), ("2026-10-30", "sell"), ("2026-11-23", "buy"), ("2026-11-30", "sell")]
    track = bk["tlt_month_end"][(bk.index >= "2026-10-01") & (bk.index <= "2026-12-03")]
    assert abs(o["equity"] - 100_000 * float((1 + track).prod())) < 0.02 and o["orders"][0]["cost_est"] == round(o["orders"][0]["notional"] * 2 / 1e4, 2)
    paper = tmp_path / "research" / "paper"
    paper.mkdir(parents=True)
    (paper / "orders_blend_flow_long.json").write_text(json.dumps(mix))
    (paper / "orders_tlt_month_end.json").write_text(json.dumps({"orders": [], "sent_to_broker": True}))      # not ours: ignored
    k = {x["id"]: x for x in DK.desks(tmp_path, Tracker.for_data_dir(tmp_path), NOW)["kept"]}
    assert k["blend_flow_long"]["orders"]["n_orders"] == len(mix["orders"]) and k["blend_flow_long"]["orders"]["equity"] == mix["equity"]
    assert k["tlt_month_end"]["orders"] is None and k["rebal_flow_ls"]["orders"] is None


def test_paper_decision_log_is_append_only_checked_and_the_loss_test_can_trip(tmp_path):
    import datetime as dt
    import sys
    from pathlib import Path
    from zoneinfo import ZoneInfo
    import numpy as np
    import pandas as pd
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import paper_orders as P
    idx = pd.bdate_range("2024-06-03", "2027-01-29")
    rng = np.random.default_rng(3)
    full = pd.DataFrame({"SPY": 500 * np.cumprod(1 + rng.normal(0.0004, 0.01, len(idx))), "TLT": 90 * np.cumprod(1 + rng.normal(0.0001, 0.009, len(idx)))}, index=idx)
    rf = pd.Series(0.04 / 252, index=idx)
    et, log = ZoneInfo("America/New_York"), tmp_path / "decisions.jsonl"

    def run(day, at):                                                    # one evening run after ``day``'s close
        close = full.copy()
        close.loc[close.index > day] = np.nan
        ctx = P.context(close, rf)
        n = P.append_log(log, P.decide(close, rf, ctx), at, "abc1234")
        rows, ok = P.read_log(log)
        return n, rows, ok, P.check_log(rows, ok, close, ctx), close, ctx
    n, rows, ok, chk, _, _ = run("2026-12-21", dt.datetime(2026, 12, 21, 17, 40, tzinfo=et))
    assert n == 3 and ok and rows[0]["for_session"] == "2026-12-23" and rows[0]["trade_close"] == "2026-12-22" and not rows[0]["late"]
    assert chk["tlt_month_end"]["sessions_logged_ahead"] == 0             # that session has not happened yet
    assert run("2026-12-21", dt.datetime(2026, 12, 21, 18, 0, tzinfo=et))[0] == 0      # a second run the same evening adds nothing
    for d in ("2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25", "2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31"):
        n, rows, ok, chk, close, ctx = run(d, dt.datetime.fromisoformat(d + "T17:40").replace(tzinfo=et))
    assert ok and len(rows) == 27 and all(c["mismatches"] == [] and c["flags"] == [] for c in chk.values())
    assert chk["tlt_month_end"]["sessions_logged_ahead"] == 7 and chk["tlt_month_end"]["sessions_rebuilt_only"] == chk["tlt_month_end"]["sessions_tracked"] - 7
    tlt = [r for r in rows if r["book"] == "tlt_month_end"]
    assert [r["decision"]["TLT"] for r in tlt] == [0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.0, 0.0]      # in for the last five sessions, logged before each trade
    mix = [r for r in rows if r["book"] == "blend_flow_long"]
    assert mix[-1]["decision"]["rebalance"] is True and set(mix[-1]["decision"]["book_targets"]) == {"SPY", "tlt_month_end", "rebal_flow_ls"}
    # the month-end targets logged on Dec 31 match the rebuild once January exists
    n, rows, ok, chk, close, ctx = run("2027-01-05", dt.datetime(2027, 1, 5, 17, 40, tzinfo=et))
    assert chk["blend_flow_long"]["mismatches"] == [] and chk["blend_flow_long"]["sessions_logged_ahead"] == 9
    # a late line is kept but not counted; an edited line breaks the chain and raises a flag
    assert P.append_log(log, {**P.decide(close, rf, ctx), "for_session": "2027-01-08"}, dt.datetime(2027, 1, 6, 16, 30, tzinfo=et), None) == 3
    assert P.read_log(log)[0][-1]["late"] is True
    lines = log.read_text().splitlines()
    lines[6] = lines[6].replace('"TLT": 1.0', '"TLT": 0.0')
    log.write_text("\n".join(lines) + "\n")
    rows, ok = P.read_log(log)
    bad = P.check_log(rows, ok, close, ctx)["tlt_month_end"]
    assert ok is False and len(bad["mismatches"]) == 1 and len(bad["flags"]) == 2
    # the loss test: quiet on a steady book, tripped by a long losing run
    days = pd.bdate_range("2025-06-02", "2029-11-30")
    z = pd.Series(np.random.default_rng(5).normal(0.0, 0.01, len(days)), index=days)
    zero = pd.Series(0.0, index=days)
    good = P.loss_test(z + 0.0005, zero, 1.0)
    lost = P.loss_test(z.where(z.index < "2026-12-01", z - 0.0015), zero, 1.0)
    assert good["status"] == "ok" and lost["status"] == "tripped" and lost["peak"] > lost["limit"] > 0
    assert 0 < good["catches_if_true_sharpe_0"]["1y"] < good["catches_if_true_sharpe_0"]["3y"] < 1 and good["untested"] is True
    assert P.loss_test(z.iloc[:50], zero, 1.0)["status"] == "not in data"


def test_paper_accounts_mark_to_live_prices_for_display_only(tmp_path):
    from datetime import datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo
    from abg.research_bot import paper_live as PL
    now = datetime(2026, 12, 4, 11, 0, tzinfo=ZoneInfo("America/New_York"))
    none = SimpleNamespace(alpaca_key_id=None, alpaca_secret_key=None)
    assert PL.live(tmp_path, none, now)["available"] is False                                   # no account yet
    paper = tmp_path / "research" / "paper"
    paper.mkdir(parents=True)
    mk = lambda pos, cash, eq: {"sent_to_broker": False, "as_of": "2026-12-03", "start_equity": 100000.0, "equity": eq, "cash": cash, "positions": pos, "orders": []}  # noqa: E731
    (paper / "orders_blend_flow_long.json").write_text(json.dumps(mk([{"symbol": "SPY", "shares": 40.0}, {"symbol": "TLT", "shares": -10.0}], 61900.0, 100000.0)))
    (paper / "orders_tlt_month_end.json").write_text(json.dumps(mk([], 100048.0, 100048.0)))
    (paper / "orders_other.json").write_text(json.dumps({"sent_to_broker": True, "positions": []}))          # not ours
    assert PL.live(tmp_path, none, now)["why"] == "no market-data key on this server"
    feed = lambda syms, day: ({"SPY": {"price": 1010.0, "prev_close": 1000.0}, "TLT": {"price": 91.0, "prev_close": 90.0}},      # noqa: E731
                              {"SPY": [["09:30", 1000.0], ["09:35", 1005.0]], "TLT": [["09:30", 90.0], ["09:35", 90.5], ["09:40", 91.0]]}, None)
    d = PL.live(tmp_path, none, now, fetch=feed)
    b = d["books"]
    assert set(b) == {"blend_flow_long", "tlt_month_end"} and d["sent_to_broker"] is False and d["as_of"] == "11:00"
    assert b["blend_flow_long"]["value"] == 61900 + 40 * 1010 - 10 * 91 and b["blend_flow_long"]["today"] == 1390.0
    assert b["blend_flow_long"]["line"] == [["09:30", 101000.0], ["09:35", 101195.0]]             # only times both symbols traded
    assert b["tlt_month_end"]["in_cash"] is True and b["tlt_month_end"]["today"] == 0.0 and b["tlt_month_end"]["line"] == []
    gone = PL.live(tmp_path, none, now, fetch=lambda s, day: ({"SPY": {"price": 1010.0}}, {}, None))["books"]["blend_flow_long"]
    assert gone["available"] is False and "TLT" in gone["why"]                                   # never guesses a missing price
    assert PL.book(tmp_path, "nope", None) is None
    one = PL.book(tmp_path, "blend_flow_long", None)
    assert one["book"]["id"] == "blend_flow_long" and one["account"]["cash"] == 61900.0 and one["lab"] is None and one["sharpe_windows"] is None
    books = tmp_path / "research" / "books"
    books.mkdir(parents=True)
    (books / "blend_flow_long_windows.json").write_text(json.dumps({"windows": {"ten_years": {"sharpe": 1.14, "std_error": 0.33}}, "spy_windows": {}, "holdout_from": "2025-07-01", "note": "reporting only"}))
    (books / "tlt_month_end_windows.json").write_text(json.dumps({"book": "tlt_month_end", "note": "not in data"}))
    assert PL.book(tmp_path, "blend_flow_long", None)["sharpe_windows"]["windows"]["ten_years"]["sharpe"] == 1.14
    assert PL.book(tmp_path, "tlt_month_end", None)["sharpe_windows"] is None


def test_kept_books_say_what_the_final_exam_already_showed(tmp_path):
    tr = Tracker.for_data_dir(tmp_path)
    k = {x["id"]: x for x in DK.desks(tmp_path, tr, NOW)["kept"]}
    assert k["tlt_month_end"]["seen_in_holdout"] == {"ran": False, "parts": {"tlt_month_end": None}} and k["blend_v6"]["seen_in_holdout"] is None
    assert all("Not tested on the holdout" not in x["label"] for x in k.values())
    books = tmp_path / "research" / "books"
    books.mkdir(parents=True)
    (books / "holdout_v6.json").write_text(json.dumps({"verdict": "does not hold up", "holdout": {"sharpe": -0.132, "from": "2025-07-01", "to": "2026-11-30"},
                                                      "spy_holdout": {"sharpe": 0.728}, "parts_sharpe_holdout": {"tlt_month_end": -0.463, "rebal_flow_ls": 0.17}}))
    k = {x["id"]: x for x in DK.desks(tmp_path, tr, NOW)["kept"]}
    z = k["blend_flow_long"]["seen_in_holdout"]
    assert z["parts"] == {"tlt_month_end": -0.463, "rebal_flow_ls": 0.17} and z["spy_sharpe"] == 0.728 and z["own"] is False
    assert k["tlt_month_end"]["seen_in_holdout"]["own"] is True and "Seen in the final exam" in k["tlt_month_end"]["label"]


def test_paper_book_page_reads_the_edge_breakdown_and_clean_record(tmp_path):
    from abg.research_bot import paper_live as PL
    assert PL.book(tmp_path, "blend_v6", None)["edge"] is None and PL.book(tmp_path, "blend_v6", None)["paper_clean"] is None
    books, paper = tmp_path / "research" / "books", tmp_path / "research" / "paper"
    books.mkdir(parents=True), paper.mkdir(parents=True)
    (books / "blend_v6_edge.json").write_text(json.dumps({"window": "2018-03-01 to 2025-06-30", "blend": {"sharpe": 1.336}, "parts": {"SPY": {"avg_weight": 0.4}},
                                                          "years": {"2022": {"blend_v6": 0.07, "SPY": -0.18}}, "years_blend_beats_spy": 1, "stress": {}, "extra": 1}))
    (books / "other_edge.json").write_text(json.dumps({"parts": "nope"}))
    (paper / "blend_v6_clean.json").write_text(json.dumps({"sessions": 3, "tier": "kept (watch): paper only, not a pass", "total_return": 0.01}))
    one = PL.book(tmp_path, "blend_v6", None)
    assert one["edge"]["blend"]["sharpe"] == 1.336 and "extra" not in one["edge"] and one["edge"]["years"]["2022"]["SPY"] == -0.18
    assert one["paper_clean"]["tier"].startswith("kept (watch)") and PL.edge(tmp_path, "other") is None
    assert one["edge"]["key"] == "blend_v6" and PL.edge(tmp_path, "blend_v6_clean")["key"] == "blend_v6"       # the clean version reads the same file


def test_every_tracked_book_gets_a_paper_account_and_a_live_mark_when_holdings_are_stored(tmp_path):
    from datetime import datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo
    from abg.research_bot import paper_live as PL
    paper = tmp_path / "research" / "paper"
    paper.mkdir(parents=True)
    (paper / "blend_v6_clean.json").write_text(json.dumps({"track_from": "2026-12-01", "sessions": 2, "status": "ok", "tier": "kept (watch): paper only, not a pass", "backtest_10y_sharpe": 1.34}))
    (paper / "blend_v6_clean.csv").write_text("date,ret\n2026-12-02,0.01\n2026-12-03,-0.005\n")
    (paper / "broken.json").write_text(json.dumps({"track_from": "2026-12-01", "status": "data fetch failed"}))
    a = PL.accounts(tmp_path)
    assert set(a) == {"blend_v6_clean"} and a["blend_v6_clean"]["equity"] == round(100000 * 1.01 * 0.995, 2) and a["blend_v6_clean"]["sent_to_broker"] is False
    assert a["blend_v6_clean"]["curve"] == [["2026-12-02", 101000.0], ["2026-12-03", 100495.0]] and a["blend_v6_clean"]["weights"] is None
    now, none = datetime(2026, 12, 4, 11, 0, tzinfo=ZoneInfo("America/New_York")), SimpleNamespace(alpaca_key_id=None, alpaca_secret_key=None)
    m = PL.live(tmp_path, none, now, fetch=lambda s, d: ({}, {}, None))["books"]["blend_v6_clean"]
    assert m["available"] is False and "not stored" in m["why"]                                   # no holdings file: no live guess
    (paper / "holdings_blend_v6_clean.json").write_text(json.dumps({"as_of": "2026-12-02", "weights": {"SPY": 0.5}}))
    assert "2026-12-02" in PL.accounts(tmp_path)["blend_v6_clean"]["weights_note"]                # stale holdings are not used
    (paper / "holdings_blend_v6_clean.json").write_text(json.dumps({"as_of": "2026-12-03", "weights": {"SPY": 0.5, "AAA": 0.3, "BBB": -0.3, "CCC": 0.05}}))
    q = {"SPY": {"price": 101.0, "prev_close": 100.0}, "AAA": {"price": 51.0, "prev_close": 50.0}, "BBB": {"price": 20.4, "prev_close": 20.0}}
    m = PL.live(tmp_path, none, now, fetch=lambda s, d: (q, {}, None))["books"]["blend_v6_clean"]
    assert m["available"] and abs(m["today_pct"] - (0.5 * 0.01 + 0.3 * 0.02 - 0.3 * 0.02)) < 1e-9 and m["priced"] == round(1.1 / 1.15, 3) and m["names"] == 4
    m = PL.live(tmp_path, none, now, fetch=lambda s, d: ({"SPY": q["SPY"]}, {}, None))["books"]["blend_v6_clean"]
    assert m["available"] is False and "cover only" in m["why"]
    k = {x["id"]: x for x in DK.desks(tmp_path, Tracker.for_data_dir(tmp_path), NOW)["kept"]}
    assert k["blend_v6_clean"]["watch"] is True and k["blend_v6_clean"]["name"] == "Five-part mix, real companies" and k["blend_v6_clean"]["orders"]["kind"] == "follows the tracked return"
    assert k["blend_v6_clean"]["backtest"]["sharpe"] == 1.34 and "broken" not in k or k["broken"]["orders"] is None
    assert PL.book(tmp_path, "blend_v6_clean", None)["account"]["equity"] == a["blend_v6_clean"]["equity"]


def test_void_cancels_a_part_day_decision_without_deleting_it(tmp_path):
    import datetime as dt
    from zoneinfo import ZoneInfo
    import paper_orders as P
    et, log = ZoneInfo("America/New_York"), tmp_path / "decisions.jsonl"
    dec = {"decided_on_close": "2026-12-04", "trade_close": "2026-12-07", "for_session": "2026-12-08", "closes": {"SPY": 1.0},
           "books": {"a": {"TLT": 1.0}, "b": {"TLT": 0.0}}}
    early = dt.datetime(2026, 12, 4, 11, 33, tzinfo=et)
    assert P.append_log(log, dec, early, "c1") == 2
    cut = dt.datetime(2026, 12, 4, 16, 20, tzinfo=et)
    assert P.void(log, "2026-12-04", "unfinished bar", early, "c2", before=cut) == 2
    rows, ok = P.read_log(log)
    assert ok and len(rows) == 4 and P.effective(rows) == []
    late = dt.datetime(2026, 12, 4, 22, 40, tzinfo=et)
    assert P.append_log(log, dec, late, "c3") == 2                 # the proper decision can now be logged
    assert P.void(log, "2026-12-04", "unfinished bar", late, "c4", before=cut) == 0   # and is not voided
    rows, ok = P.read_log(log)
    assert ok and len(rows) == 6 and len(P.effective(rows)) == 2


def test_day_desk_lists_registered_intraday_batches(tmp_path):
    import json
    from abg.research_bot import desks as DK
    b = tmp_path / "research" / "books"
    b.mkdir(parents=True)
    (b / "batch27.json").write_text(json.dumps({"batch": "batch27", "desk": "day", "trials_after": 223, "ledger_t_bar": 3.69, "results": {
        "lasthalf_rod": {"recent_wf_sharpe": 0.31, "spy_recent_sharpe": 0.61, "recent_cagr": 0.02, "full_wf_sharpe": 0.2, "full_max_dd": -0.12, "alpha_t": 0.9, "tier_v32": "below"},
        "gap_fade": {"recent_wf_sharpe": -0.4, "tier_v32": "below"}}}))
    (b / "batch24.json").write_text(json.dumps({"batch": "batch24", "results": {"blend_v24": {"recent_wf_sharpe": 1.49}}}))
    rows = DK.desk_tests(tmp_path, "day")
    assert [r["name"] for r in rows] == ["lasthalf_rod", "gap_fade"] and rows[0]["tier"] == "below" and rows[0]["t_bar"] == 3.69 and rows[1]["max_dd"] is None
    assert DK.desk_tests(tmp_path, "swing") == []


def test_desk_board_reads_the_lab_and_the_paper_accounts_by_style(tmp_path, monkeypatch):
    """Made-up results: a swing book on paper ahead of SPY and a day book; each desk lists only its own style."""
    from abg.research_bot import paper_desk as PD
    sc = {"recent_wf_sharpe": 1.3, "spy_recent_sharpe": 0.61, "full_wf_sharpe": 1.2, "alpha_t": 2.0, "recent_cagr": 0.12, "full_max_dd": -0.1, "from": "2017-01-03", "tier_v32": "kept",
          "checks": {"recent_t": True}, "dsr": 0.9}
    books = tmp_path / "research" / "books"
    books.mkdir(parents=True)
    (books / "zzswing.json").write_text(json.dumps({"batch": "zzswing", "trials_after": 9, "ledger_t_bar": 3.0, "results": {"zz_s": sc}}))
    (books / "zzday.json").write_text(json.dumps({"batch": "zzday", "desk": "day", "trials_after": 10, "ledger_t_bar": 3.0, "results": {"zz_d": sc}}))
    curve = [["2026-11-02", 100000.0], ["2026-11-03", 101000.0]]
    acct = lambda i: {"id": i, "name": i, "where": "Inside DAISY only", "track_from": "2026-11-02", "as_of": "2026-11-03", "sessions": 2, "equity": 101000.0,
                      "total_return": 0.01, "spy_return": 0.002, "vs_spy": 0.008, "curve": curve, "spy_curve": curve, "stopped": None}
    monkeypatch.setattr(PD, "view", lambda d: {"books": [acct("zz_s")], "alpaca": {"plan": None}})
    d = DK.desks(tmp_path, Tracker.for_data_dir(tmp_path), NOW)
    sw, dy = d["swing"]["board"], d["day"]["board"]
    assert sw["counts"]["tested"] == 1 and dy["counts"]["tested"] == 1 and [p["id"] for p in sw["paper"]] == ["zz_s"] and dy["paper"] == []
    assert sw["light"] == "pass" and sw["line"].startswith("1 paper account running, 1 ahead of SPY") and sw["paper"][0]["last_day_change"] == 0.01
    assert dy["light"] == "none" and dy["line"].startswith("Nothing is on paper on this desk yet") and len(sw["how"]) == 5 and "Sharpe" in sw["words"]
    assert sw["caution"] and any("10:40 PM ET" in x for x in sw["next"])


def test_profit_x_growth_multiple():
    from abg.research_bot.desks import profit_x
    p = profit_x(0.014, 0.18)
    assert p["monthly"] == 1.014 and p["yearly"] == 1.18 and p["basis"].startswith("average") and not p["meets_realistic"]
    q = profit_x(None, 0.2)                                     # no stored series: the yearly return compounded to a month
    assert abs(q["monthly"] - 1.2 ** (1 / 12)) < 1e-4 and not q["meets_realistic"] and profit_x(0.12, None)["meets_realistic"]
    assert profit_x(None, None) is None


def test_live_marks_for_overlay_day_leg_mood_mixes_and_futures(tmp_path):
    """Dec 9: every paper book gets a live mark where data allows, with the honest label where it does not."""
    import json as _j
    from datetime import datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo
    from abg.research_bot import live_signals as LS
    from abg.research_bot import paper_live as PL
    paper = tmp_path / "research" / "paper"
    paper.mkdir(parents=True)

    def book(name, **rec):
        (paper / f"{name}.json").write_text(_j.dumps({"track_from": "2026-12-01", "status": "ok", **rec}))
        (paper / f"{name}.csv").write_text("date,ret\n2026-12-08,0.0\n")
    book("hu_x15", spy_overlay_weight_now=0.2)
    (paper / "holdings_hu_x15.json").write_text(_j.dumps({"as_of": "2026-12-08", "weights": {"AAA": -0.5, "SPY": 0.3}}))
    book("blend_v25a")
    (paper / "holdings_blend_v25a.json").write_text(_j.dumps({"as_of": "2026-12-08", "weights": {"SPY": 1.0}}))
    book("mood_overlay", mood_now={"applied": 0.5})
    book("noise_lev_long")
    book("fut_trend_50d")
    book("mix_a", parts={"hu_x15": 1.0, "fut_trend_50d": 0.5})
    book("blend_v29", parts={"SPY": 0.4, "noise_lev_long": 0.3}, parts_note="weights as set at the last month end")
    book("mix_b", parts={"hu_x15": 1.0, "namechg20_short_xs": 0.5})
    LS.record(tmp_path, {"event": "closed", "id": "2026-12-09-noise_lev_long-SPY-1", "day": "2026-12-09", "strategy": "noise_lev_long", "leg_pnl": 0.01})
    (LS.folder(tmp_path) / "noise-2026-12-09.json").write_text(_j.dumps({"syms": {"QQQ": {"trade": {"id": "2026-12-09-noise_lev_long-QQQ-1", "w": 0.5, "entry_x": 100.0}}}}))
    q = {"SPY": {"price": 101.0, "prev_close": 100.0}, "AAA": {"price": 49.0, "prev_close": 50.0, "delayed": True}, "TQQQ": {"price": 102.0, "prev_close": 99.0}}
    now, none = datetime(2026, 12, 9, 11, 0, tzinfo=ZoneInfo("America/New_York")), SimpleNamespace(alpaca_key_id=None, alpaca_secret_key=None)
    m = PL.live(tmp_path, none, now, fetch=lambda s, d: (q, {}, None))["books"]
    hu = -0.5 * -0.02 + 0.5 * 0.01                                                   # overlay 0.2 adds to the 0.3 SPY held
    assert abs(m["hu_x15"]["today_pct"] - hu) < 1e-9 and m["hu_x15"]["delayed"] == round(0.5 / 1.0, 3)
    assert abs(m["mood_overlay"]["today_pct"] - 0.5 * 0.01) < 1e-9
    day = 0.5 * 0.01 + 0.5 * 0.5 * 0.02
    assert abs(m["noise_lev_long"]["today_pct"] - day) < 1e-9 and m["noise_lev_long"]["holding"] == ["TQQQ"]
    assert m["fut_trend_50d"]["available"] is False and "futures" in m["fut_trend_50d"]["why"]
    assert abs(m["mix_a"]["today_pct"] - hu) < 1e-9 and "counted flat" in m["mix_a"]["why_partial"]
    assert abs(m["blend_v29"]["today_pct"] - (0.4 * 0.01 + 0.3 * day)) < 1e-5 and "month end" in m["blend_v29"]["why_partial"]
    assert m["mix_b"]["available"] is False and "namechg20_short_xs" in m["mix_b"]["why"]


def test_sip_delayed_fills_thin_names_with_prior_close():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from abg.research_bot import paper_live as PL

    class R:
        def __init__(self, j): self.status_code, self._j = 200, j
        def json(self): return self._j

    class C:
        def get(self, url, params=None, headers=None):
            if params["timeframe"] == "5Min":
                return R({"bars": {"AAA": [{"t": "2026-12-09T15:00:00Z", "c": 4.0}, {"t": "2026-12-09T15:05:00Z", "c": 4.2}]}})
            return R({"bars": {"AAA": [{"t": "2026-12-07T05:00:00Z", "c": 3.9}, {"t": "2026-12-08T05:00:00Z", "c": 4.0}], "BBB": [{"t": "2026-12-08T05:00:00Z", "c": 1.0}]}})
    q, err = PL.sip_delayed("k", "s", ["AAA", "BBB"], datetime(2026, 12, 9, 11, 0, tzinfo=ZoneInfo("America/New_York")), client=C())
    assert err is None and q == {"AAA": {"price": 4.2, "prev_close": 4.0, "delayed": True, "source": "Alpaca SIP, 16 min delayed"}}
    assert PL.sip_delayed("k", "s", ["AAA"], datetime(2026, 12, 9, 9, 40, tzinfo=ZoneInfo("America/New_York")), client=C()) == ({}, None)
