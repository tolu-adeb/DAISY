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
    ids = [b["id"] for b in v["books"]]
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
    assert v["available"] is False and "not in data" in v["why"] and v["alpaca"]["mode"] == "not started"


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
