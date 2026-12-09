"""The Lab's Order log: every paper order of every strategy on paper, with a reason worked out from the book's own order
sequence, the Alpaca paper status for the mirrored books, and the Day desk watcher's entries and exits. Made-up data."""
import json

from abg.research_bot import order_log as OL


def test_orders_reasons_alpaca_status_and_day_rows(tmp_path):
    paper = tmp_path / "research" / "paper"
    paper.mkdir(parents=True)
    o = lambda day, nxt, sym, side, n: {"day": day, "for_session": nxt, "symbol": sym, "side": side, "shares": n, "price": 10.0, "notional": n * 10.0, "status": "filled (paper)"}
    (paper / "orders_tlt_month_end.json").write_text(json.dumps({"orders": [o("2026-11-24", "2026-11-25", "ZZA", "buy", 100), o("2026-11-25", "2026-11-26", "ZZA", "buy", 50),
                                                                              o("2026-11-26", "2026-11-27", "ZZA", "sell", 30), o("2026-11-30", "2026-12-01", "ZZA", "sell", 120)]}))
    (paper / "orders_zz_short_book.json").write_text(json.dumps({"orders": [o("2026-12-01", "2026-12-02", "ZZB", "sell short", 40)]}))
    (paper / "alpaca_plan.json").write_text(json.dumps({"trade_close": "2026-12-01", "orders": [{"symbol": "ZZA", "qty": 120, "side": "sell"}]}))
    (paper / "alpaca_sent.jsonl").write_text(json.dumps({"event": "refused", "http": 403, "symbol": "ZZA", "side": "buy", "qty": 100, "client_order_id": "daisy-20261125-zza"}) + "\nnot json\n")
    sig = tmp_path / "research" / "live_signals"
    sig.mkdir(parents=True)
    sig.joinpath("signals.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"event": "open", "id": "t1", "day": "2026-12-02", "strategy": "zz_day", "symbol": "ZZX", "signal_on": "ZZQ", "side": "long", "entry": 50.0, "weight": 0.5, "check": "10:30", "time": "10:30:05"},
        {"event": "closed", "id": "t1", "day": "2026-12-02", "strategy": "zz_day", "symbol": "ZZX", "side": "long", "exit": 51.0, "r": 0.8, "why": "band", "exit_time": "15:55:00"}]))
    v = OL.view(tmp_path)
    by = {(r["book"], r["day"], r["symbol"], r["side"]): r for r in v["rows"]}
    a = [r for r in v["rows"] if r["book"] == "tlt_month_end"][::-1]
    assert [r["reason"].split(":")[0] for r in a] == ["opens a position", "adds to the position", "trims the position", "closes the position"]
    assert a[0]["alpaca"].startswith("refused by Alpaca (403)") and a[-1]["alpaca"] == "dry run: planned, not sent" and a[1]["alpaca"].startswith("not in data")
    assert by[("zz_short_book", "2026-12-01", "ZZB", "sell short")]["reason"].startswith("opens a short position") and by[("zz_short_book", "2026-12-01", "ZZB", "sell short")]["alpaca"] is None
    d = [r for r in v["rows"] if r["desk"] == "day"]
    assert [r["side"] for r in d] == ["sell", "buy"] and d[1]["reason"] == "opens: ZZQ closed above its band at the 10:30 check" and d[0]["status"] == "closed, +0.80R after costs"
    assert v["rows"][0]["day"] == "2026-12-02" and v["count"] == 7 and {b["id"]: b["orders"] for b in v["books"]} == {"tlt_month_end": 4, "zz_short_book": 1, "zz_day": 2}


def test_nothing_stored_reads_not_in_data(tmp_path):
    v = OL.view(tmp_path)
    assert v["rows"] == [] and v["why"].startswith("not in data")


def test_decided_book_priced_from_pool_closes_when_store_lacks_the_name(tmp_path):
    paper = tmp_path / "research" / "paper"
    paper.mkdir(parents=True)
    (paper / "decided_zz_hungry_2026-12-08.json").write_text(json.dumps({"trade_close": "2026-12-08", "for_session": "2026-12-08", "weights": {"ZZC": -0.04, "ZZD": -0.04}}))
    (paper / "pool_closes.json").write_text(json.dumps({"ZZC": {"2026-12-08": 5.0}}))
    r = {x["symbol"]: x for x in OL.view(tmp_path)["rows"] if x["book"] == "zz_hungry"}
    assert r["ZZC"]["price"] == 5.0 and r["ZZC"]["shares"] == 800.0 and r["ZZC"]["status"] == "filled (paper)"
    assert r["ZZD"]["price"] is None and r["ZZD"]["status"].startswith("price not in data")
