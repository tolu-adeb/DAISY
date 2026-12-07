"""The Lab's strategy builder: reading a summary or a file into a card, the general engines on made-up prices,
the trade-log track record check and the runner's build queue. Synthetic data only (ZZ symbols)."""
from __future__ import annotations

import base64
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from abg.research_bot import builder as BD
from abg.research_bot import lab as LB

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture(autouse=True)
def no_repo_ledger(monkeypatch):
    monkeypatch.setattr(LB, "ledger_files", lambda: [])


def test_normalize_clamps_and_reports():
    c, errs = BD.normalize({"kind": "etf_rotation", "params": {"top_n": 9, "lookback_days": "abc", "universe": "planets"}})
    assert c["params"]["top_n"] == 5 and c["params"]["lookback_days"] == 126 and c["params"]["universe"] == "sectors"
    assert len(errs) == 3
    none, errs = BD.normalize({"kind": "options_wheel"})
    assert none["kind"] == "none" and errs


def test_keyword_reading_and_finish():
    card = BD.read_summary("Buy TLT for the last 4 trading days of every month and hold cash otherwise.")
    assert card["kind"] == "calendar" and card["params"]["symbol"] == "TLT" and card["params"]["days_before_month_end"] == 4
    assert card["buildable"] and card["trials"] == 1 and len(card["fingerprint"]) == 16
    assert card["param_ranges"]["symbol"]["choices"] and card["param_ranges"]["days_before_month_end"] == {"min": 0, "max": 10}
    rev = BD.read_summary("Buy the stocks with the biggest 5-day drop, the bottom 5% of liquid stocks, and hold them 5 days.")
    assert rev["kind"] == "stock_reversal" and rev["params"]["lookback_days"] == 5 and rev["params"]["bottom_pct"] == 5
    mom = BD.read_summary("Each month buy the top 10% of stocks by 12-month momentum and short the stocks that fell most.")
    assert mom["kind"] == "stock_momentum"
    class Off: ai_enabled = False
    assert "off" in BD.read_summary("Buy the stocks with the biggest 5-day drop and hold them 5 days.", Off())["reader"]
    opt = BD.read_summary("Sell weekly covered call options on SPY when implied vol is high.")
    assert "options prices" in opt["not_in_data"]
    with pytest.raises(ValueError):
        BD.read_summary("too short")


def test_fingerprint_follows_the_card():
    a = BD.finish({"kind": "calendar", "params": {"symbol": "SPY"}})
    b = BD.finish({"kind": "calendar", "params": {"symbol": "TLT"}})
    assert a["fingerprint"] != b["fingerprint"] and a["fingerprint"] == BD.finish({"kind": "calendar", "params": {"symbol": "SPY"}})["fingerprint"]


def _docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f"<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")
    return buf.getvalue()


def test_read_upload_text_docx_and_unreadable(tmp_path):
    e = lambda b: base64.b64encode(b).decode()  # noqa: E731
    t = BD.read_upload(tmp_path, "idea.md", e(b"Hold the three best sector ETFs by six-month return."))
    assert "sector" in t["text"] and not t["could_not_read"]
    assert (tmp_path / "research_bot" / "lab_uploads" / f"{t['sha']}_idea.md").exists()
    d = BD.read_upload(tmp_path, "note.docx", e(_docx("Buy the stocks that fell most over five days")))
    assert "fell most" in d["text"]
    x = BD.read_upload(tmp_path, "sheet.xlsx", e(b"PK\x03\x04junk"))
    assert x["could_not_read"] and "CSV" in x["could_not_read"]
    bad = BD.read_upload(tmp_path, "scan.pdf", e(b"%PDF-1.4 not really a pdf"))
    assert bad["could_not_read"] and bad["text"] == ""
    with pytest.raises(ValueError):
        BD.read_upload(tmp_path, "big.txt", e(b"x" * (BD.MAX_UPLOAD + 1)))


def _bars(start: float, n: int = 30, step: float = 1.0) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-02", periods=n)
    c = start + step * np.arange(n)
    return pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c}, index=idx)


def test_trade_log_check_replays_and_flags():
    frames = {"ZZA": _bars(100), "SPY": _bars(400, step=2)}
    text = ("date,ticker,side,entry,exit,exit_date\n"
            "2024-01-02,ZZA,buy,100,105,2024-01-09\n"        # +5%
            "2024-01-03,ZZA,short,101,,\n"                     # next close 102: a loss
            "2024-01-04,ZZA,buy,150,,\n"                       # impossible: the day's range is 101 to 103
            "2024-01-05,ZZQ,buy,10,11,2024-01-08\n")           # no bars: unmatched
    rows, warns = BD.parse_log(text)
    assert len(rows) == 4 and rows[1]["side"] == "short"
    out = BD.check_log(rows, lambda s: frames[s] if s in frames else (_ for _ in ()).throw(KeyError(s)))
    assert out["label"] == BD.LOG_LABEL and out["used"] == 2 and out["unmatched"] == 1 and out["impossible_fills"] == 1
    assert out["hit_rate"] == 0.5 and out["profit_factor"] > 1 and out["spy_same_span"] is not None


def test_request_with_card_builds_after_a_yes(tmp_path):
    card = {"kind": "calendar", "params": {"symbol": "TLT", "days_before_month_end": 4}}
    r = LB.add_request(tmp_path, "", "ZZ tester", card=card, source={"kind": "pasted summary"})
    assert r["card"]["buildable"] and r["draft"]["trials"] == 1 and "TLT" in r["idea"]
    assert not BD.build_file(tmp_path, r["id"]).exists()
    LB.decide(tmp_path, r["id"], "approved", "admin")
    b = json.loads((tmp_path / "research" / "lab_builds" / f"{r['id']}.json").read_text())
    assert b["status"] == "approved" and b["fingerprint"] == r["card"]["fingerprint"]
    q = next(x for x in LB.queue(tmp_path) if x["id"] == r["id"])
    assert q["build"]["status"] == "approved" and "batch runner" in q["note"]
    # a card the engine cannot build is queued for a hand-written script, and approval makes no build file
    r2 = LB.add_request(tmp_path, "Sell covered calls every week on the index", "ZZ", card={"kind": "options"})
    LB.decide(tmp_path, r2["id"], "approved")
    assert not BD.build_file(tmp_path, r2["id"]).exists()


def test_compare_finds_family_and_leaders():
    tests = [{"id": "a", "file": "etf3_calendar", "name": "tlt_month_end", "headline": 0.9, "card": {"plain_name": "TLT at month end"}},
             {"id": "b", "file": "batch25", "name": "blend_v25a", "headline": 1.6, "card": {}},
             {"id": "c", "file": "stock_batch", "name": "mom12", "headline": 0.4, "card": {}}]
    cm = BD.compare({"kind": "calendar"}, tests)
    assert [r["id"] for r in cm["family"]] == ["a"] and [r["name"] for r in cm["leaders"]] == ["blend_v25a"]


def test_engines_on_made_up_prices():
    import lab_build as LBD
    idx = pd.bdate_range("2019-01-01", periods=400)
    rng = np.random.default_rng(3)
    syms = sorted(set(BD.SECTORS + BD.STYLES + BD.CAL_SYMBOLS))
    etf = pd.DataFrame({s: 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, len(idx)))) for s in syms}, index=idx)
    rf = pd.Series(0.0, index=idx)
    cal = LBD.calendar({"symbol": "TLT", "days_before_month_end": 4, "days_after_month_start": 0, "side": "long"}, etf, rf)
    assert len(cal) == len(idx) and cal.notna().all() and (cal != 0).sum() < len(idx) * 0.4
    rot = LBD.etf_rotation({"universe": "sectors", "lookback_days": 63, "skip_days": 0, "top_n": 3, "rebalance": "monthly", "trend_filter_days": 100}, etf, rf)
    assert rot.notna().all() and rot.abs().max() < 0.2
    C = pd.DataFrame({f"ZZ{i}": 20 * np.exp(np.cumsum(rng.normal(0, 0.02, len(idx)))) for i in range(40)}, index=idx)
    V = pd.DataFrame(1e6, index=idx, columns=C.columns)
    mom = LBD.stock_momentum({"lookback_days": 126, "skip_days": 21, "top_pct": 10, "side": "long_short", "rebalance": "monthly", "hedge_spy": False}, C, V, etf["SPY"], rf)
    rev = LBD.stock_reversal({"lookback_days": 5, "bottom_pct": 10, "hold_days": 5, "hedge_spy": True}, C, V, etf["SPY"], rf)
    for r in (mom, rev):
        assert r.notna().all() and r.abs().max() < 0.5


def test_runner_queues_approved_builds(tmp_path, monkeypatch):
    import batch_runner as BR
    rd = tmp_path / "research" / "runner"
    rd.mkdir(parents=True)
    monkeypatch.setattr(BR, "ledger_trials", lambda: 239)
    assert BR.next_lab_build(rd) is None
    BD.save_build(tmp_path, "abc1234567", {"kind": "calendar", "params": {}}, "admin")
    e = BR.next_lab_build(rd)
    assert e["name"] == "lab_abc1234567" and e["ledger_before"] == 239 and e["args"] == ["abc1234567"]
    (rd / "batch31.json").write_text(json.dumps({"ledger_rows": ["batch31,x,fp,4,243,server,,,,"]}))
    assert isinstance(BR.next_lab_build(rd), str)                     # an uncommitted row: builds wait


def test_api_read_compare_upload(monkeypatch, tmp_path):
    for k, v in {"ABG_ALLOW_SYNTHETIC": "true", "ABG_PROVIDER_ORDER": "synthetic", "ABG_CACHE_DIR": str(tmp_path / "c"),
                 "ABG_DATA_DIR": str(tmp_path / "d"), "ABG_MONITOR_ON_SERVE": "false", "ABG_NOTIFY_DESKTOP": "false", "ABG_AI_ENABLED": "false"}.items():
        monkeypatch.setenv(k, v)
    from fastapi.testclient import TestClient
    from abg.api.server import app
    with TestClient(app) as c:
        r = c.post("/api/research-bot/lab/read", json={"text": "Each month hold the 3 best sector ETFs by 6-month return."}).json()
        assert r["mode"] == "summary" and r["card"]["kind"] == "etf_rotation" and r["card"]["params"]["lookback_days"] == 126 and "leaders" in r["compare"]
        r2 = c.post("/api/research-bot/lab/compare", json={"card": {"kind": "etf_rotation", "params": {"top_n": 2}}}).json()
        assert r2["card"]["params"]["top_n"] == 2
        up = c.post("/api/research-bot/lab/upload", json={"name": "idea.txt", "b64": base64.b64encode(b"Buy QQQ for the last 3 trading days of each month.").decode()}).json()
        assert up["mode"] == "summary" and up["card"]["params"]["symbol"] == "QQQ" and "text" not in up["upload"]
        assert c.post("/api/research-bot/lab/read", json={"text": "x"}).status_code == 400
        q = c.post("/api/research-bot/lab/request", json={"idea": "", "card": r["card"], "source": {"kind": "pasted summary"}}).json()
        assert q["card"]["buildable"] and q["draft"]["trials"] == 1
        log = c.post("/api/research-bot/lab/upload", json={"name": "trades.csv", "b64": base64.b64encode(b"date,ticker,side\n2024-01-02,ZZA,buy\n").decode()}).json()
        assert log["mode"] == "tradelog" and log["check"]["label"] == BD.LOG_LABEL and log["check"]["unmatched"] == 1


# A futures signal log (made-up rows): points per contract, times of day, a micro contract and a row with no date.
FUT_LOG = ("signal_no,trade_date_et,caller,instrument,side,result_pts,entry_price,exit_price,fill_time_et\n"
           "1,2024-01-02,zz_a,NQ,Long,40.0,17000,17040,9:35:04 AM\n"
           "2,2024-01-02,zz_a,NQ,Short,-20.0,17050,17070,2:10:00 PM\n"
           "3,2024-01-03,zz_b,MNQ,Long,12.5,17100,17130,10:01:00 AM\n"     # trimmed half: points differ from exit - entry
           "4,2024-01-03,zz_b,ES,Short,5.0,4800,4795,11:00:00 AM\n"
           "5,,zz_b,NQ,Long,10.0,17200,17210,\n")                          # no date: in the totals only


def test_futures_log_is_scored_as_logged_not_replayed_on_daily_bars():
    rows, warns = BD.parse_log(FUT_LOG)
    assert [r["ticker"] for r in rows] == ["NQ", "NQ", "MNQ", "ES", "NQ"] and all(r["future"] for r in rows)
    assert rows[0]["time"] == "09:35:04" and rows[1]["time"] == "14:10:00" and rows[4]["date"] is None and any("no date" in w for w in warns)
    out = BD.check_log(rows, lambda s: (_ for _ in ()).throw(KeyError(s)))       # no bars at all: still scored
    assert out["mode"] == "as_logged" and out["used"] == 5 and out["undated"] == 1 and out["futures"] == ["ES", "NQ"]
    assert out["unit"] == "dollars per 1 full-size contract" and out["points_differ"] == 1
    nq = next(b for b in out["by_instrument"] if b["name"] == "NQ")              # the micro counts with NQ
    cost = BD.cost_points("NQ")
    assert nq["trades"] == 4 and abs(nq["net"] - (40 - 20 + 12.5 + 10 - 4 * cost)) < 1e-6
    assert abs(nq["profit_factor"] - (40 + 12.5 + 10 - 3 * cost) / (20 + cost)) < 1e-3
    assert out["gross"]["profit_factor"] > out["overall"]["profit_factor"] and out["overall"]["days"] == 2
    assert {b["name"] for b in out["by_caller"]} == {"zz_a", "zz_b"} and "not replayed" in out["note"]


def test_one_instrument_reads_in_points_and_rough_check_flags_a_typo():
    text = ("date,instrument,side,entry,exit,time\n" + "".join(f"2024-01-{d:02d},NQ,long,{17000 + 10 * d},{17030 + 10 * d},09:40\n" for d in range(2, 10) if d not in (6, 7))
            + "2024-01-10,NQ,long,1710,1740,09:40\n")                            # a dropped digit
    rows, _ = BD.parse_log(text)
    idx = pd.bdate_range("2024-01-02", periods=10)
    qqq = pd.DataFrame({"open": 415.0, "high": 418.0, "low": 412.0, "close": 415.0}, index=idx)
    out = BD.check_log(rows, lambda s: qqq if s == "QQQ" else (_ for _ in ()).throw(KeyError(s)))
    assert out["unit"] == "NQ points per 1 contract" and out["overall"]["trades"] == 7 and out["overall"]["losses"] == 0
    assert out["rough_check"]["n_flagged"] == 2 and out["benchmark_same_span"]["symbol"] == "QQQ"


def test_stock_log_with_times_is_scored_on_its_own_prices_and_es_stays_a_stock_without_a_futures_column():
    rows, _ = BD.parse_log("date,ticker,side,entry,exit,entry_time\n2024-01-02,ES,buy,60,61.2,09:45\n2024-01-02,ZZA,short,100,101,10:15\n")
    assert not rows[0]["future"] and rows[0]["ticker"] == "ES"
    out = BD.check_log(rows, lambda s: (_ for _ in ()).throw(KeyError(s)))
    assert out["mode"] == "as_logged" and out["unit"] == "% per trade" and out["overall"]["wins"] == 1 and out["overall"]["losses"] == 1
    daily, _ = BD.parse_log("date,ticker,side\n2024-01-02,ZZA,buy\n")           # a daily stock log still replays
    assert BD.check_log(daily, lambda s: (_ for _ in ()).throw(KeyError(s)))["mode"] == "replayed"


def test_api_many_files_notes_and_attach(monkeypatch, tmp_path):
    for k, v in {"ABG_ALLOW_SYNTHETIC": "true", "ABG_PROVIDER_ORDER": "synthetic", "ABG_CACHE_DIR": str(tmp_path / "c"),
                 "ABG_DATA_DIR": str(tmp_path / "d"), "ABG_MONITOR_ON_SERVE": "false", "ABG_NOTIFY_DESKTOP": "false", "ABG_AI_ENABLED": "false"}.items():
        monkeypatch.setenv(k, v)
    from fastapi.testclient import TestClient
    from abg.api.server import app
    b = lambda x: base64.b64encode(x.encode()).decode()
    with TestClient(app) as c:
        r = c.post("/api/research-bot/lab/read-many", json={"notes": "Calls from a made-up signal group.", "files": [
            {"name": "calls.csv", "b64": b(FUT_LOG)}, {"name": "rule.md", "b64": b("Buy QQQ for the last 3 trading days of each month.")}]}).json()
        assert r["mode"] == "many" and [f["kind"] for f in r["files"]] == ["trade log", "document"]
        assert r["checks"][0]["check"]["mode"] == "as_logged" and "profit factor" in r["files"][0]["summary"]
        assert r["card"]["params"]["symbol"] == "QQQ" and r["notes"].startswith("Calls")
        q = c.post("/api/research-bot/lab/request", json={"idea": "", "card": r["card"], "source": {"kind": "files and notes", "files": r["files"], "notes": r["notes"]}}).json()
        assert len(q["source"]["files"]) == 2 and q["source"]["notes"]
        a = c.post("/api/research-bot/lab/attach", json={"id": q["id"], "notes": "More context.", "files": [{"name": "more.csv", "b64": b(FUT_LOG)}]}).json()
        assert a["attached"]["files"][0]["kind"] == "trade log"
        row = next(x for x in c.get("/api/research-bot/lab").json()["queue"] if x["id"] == q["id"])
        assert row["status"] == "waiting for approval" and len(row["attachments"]) == 1 and row["attachments"][0]["notes"] == "More context."
        assert c.post("/api/research-bot/lab/attach", json={"id": "nope", "notes": "x"}).status_code == 404
        assert c.post("/api/research-bot/lab/read-many", json={}).status_code == 400
        mixed = "Buy QQQ for the last 3 trading days of each month.\nThe calls so far:\n" + FUT_LOG      # his "both": a write-up with its log
        both = c.post("/api/research-bot/lab/read-many", json={"mode": "both", "text": mixed, "files": [{"name": "all.txt", "b64": b(mixed)}, {"name": "rule.md", "b64": b("Hold SPY.")}]}).json()
        assert [f["kind"] for f in both["files"]] == ["document and trade log", "document"] and "profit factor" in both["files"][0]["summary"]
        assert len(both["checks"]) == 2 and both["checks"][0]["check"]["mode"] == "as_logged" and both["card"]["params"]["symbol"] == "QQQ"
        assert BD.split_both("just words, no table") == ("just words, no table", "") and BD.split_both(FUT_LOG)[0] == ""
        only = c.post("/api/research-bot/lab/read-many", json={"files": [{"name": "calls.csv", "b64": b(FUT_LOG)}]}).json()
        assert "card" not in only and len(only["checks"]) == 1


def test_an_intraday_write_up_is_not_read_as_a_daily_engine():
    text = ("Level rejection day trade on QQQ. 1-minute bars, regular session. Entries are limit orders at yesterday's high and low between "
            "9:45 AM and 12:00 PM ET. Stop: 0.07% beyond the level. Target: 0.25% from entry, half off at session VWAP. Momentum fades by midday.")
    c = BD.read_summary(text)
    assert c["kind"] == "none" and c["intraday"] and not c["buildable"] and "minute bars" in c["kind_words"] and "daily close" in c["why"]
    assert BD.read_summary("Each month buy the top 10% of stocks by 12-month momentum, skip the last month.")["kind"] == "stock_momentum"
    assert BD.read_summary("Buy TLT for the last 4 trading days of every month and sit in cash otherwise.")["kind"] == "calendar"


def test_queue_rows_have_a_title_an_author_and_a_plain_next_step(tmp_path):
    r = LB.add_request(tmp_path, "", "", card={"kind": "none", "intraday": True}, source={"kind": "upload", "file": "zz_signal_calls.csv"})
    q = next(x for x in LB.queue(tmp_path) if x["id"] == r["id"])
    assert q["title"] == "zz signal calls" and q["next"]["who"] == "you"
    LB.decide(tmp_path, r["id"], "approved")
    q = next(x for x in LB.queue(tmp_path) if x["id"] == r["id"])
    assert q["next"]["who"] == "a person" and "Will not run by itself" in q["next"]["words"] and "minute bars" in q["next"]["words"]
    LB.rename(tmp_path, r["id"], "ZZ futures calls", "ZZ tester")
    q = next(x for x in LB.queue(tmp_path) if x["id"] == r["id"])
    assert q["title"] == "ZZ futures calls" and q["by"] == "ZZ tester" and q["status"] == "approved"
    b = LB.add_request(tmp_path, "", "ZZ", card={"kind": "stock_momentum", "params": {"lookback_days": 30}}, title="ZZ momentum")
    assert b["draft"]["family_words"].startswith("Stock momentum") and b["title"] == "ZZ momentum"
    LB.decide(tmp_path, b["id"], "approved")
    q = next(x for x in LB.queue(tmp_path) if x["id"] == b["id"])
    assert q["next"]["who"] == "the Lab" and "ahead of the next research batch" in q["next"]["words"]
    plain = LB.add_request(tmp_path, "Sell covered calls every week on the index and roll them", "ZZ")
    assert next(x for x in LB.queue(tmp_path) if x["id"] == plain["id"])["title"].startswith("Sell covered calls every week")


def test_a_build_approved_on_live_lands_where_the_runner_looks(tmp_path):
    test_data, live = tmp_path / "test", tmp_path / "live"
    (test_data / "research" / "books").mkdir(parents=True)
    (live / "research").mkdir(parents=True)
    (live / "research" / "books").symlink_to(test_data / "research" / "books")
    r = LB.add_request(live, "", "ZZ", card={"kind": "calendar", "params": {"symbol": "TLT"}})
    LB.decide(live, r["id"], "approved")
    assert (test_data / "research" / "lab_builds" / f"{r['id']}.json").exists() and r["id"] in BD.builds(test_data)
    # one approved before the change sits in live's own folder: reading the queue puts it where the runner looks, once
    old = LB.add_request(live, "", "ZZ", card={"kind": "calendar", "params": {"symbol": "IEF"}})
    LB._append(live, {"id": old["id"], "status": "approved"})
    d = live / "research_bot" / "lab_builds"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{old['id']}.json").write_text(json.dumps({"id": old["id"], "status": "approved", "fingerprint": "ffff", "card": {"kind": "calendar", "params": {}}, "approved_at": "2026-12-06T00:00:00+00:00"}))
    LB.queue(live)
    assert json.loads((test_data / "research" / "lab_builds" / f"{old['id']}.json").read_text())["fingerprint"] == "ffff"
    # a finished build in the old folder is never put back as approved
    done = LB.add_request(live, "", "ZZ", card={"kind": "calendar", "params": {"symbol": "GLD"}})
    LB._append(live, {"id": done["id"], "status": "approved"})
    (d / f"{done['id']}.json").write_text(json.dumps({"id": done["id"], "status": "done", "fingerprint": "eeee", "card": {"kind": "calendar", "params": {}}}))
    row = next(x for x in LB.queue(live) if x["id"] == done["id"])
    assert row["status"] == "built and run" and not (test_data / "research" / "lab_builds" / f"{done['id']}.json").exists()


def test_an_approved_build_goes_ahead_of_the_next_registered_batch(tmp_path, monkeypatch):
    import batch_runner as BR
    rd = tmp_path / "research" / "runner"
    rd.mkdir(parents=True)
    ran = []
    monkeypatch.setattr(BR, "ledger_trials", lambda: 300)
    monkeypatch.setattr(BR, "load_queue", lambda: [{"name": "batch99", "script": "scripts/zz.py", "fingerprint": "a" * 16, "ledger_before": 300, "steps": ["run"]}])
    monkeypatch.setattr(BR, "valid_entry", lambda e: None)
    monkeypatch.setattr(BR, "_run_batch", lambda rd, e, now: ran.append(e["name"]) or {"did": "ran", "batch": e["name"]})
    monkeypatch.setattr(BR, "_git", lambda *a: None)
    monkeypatch.setattr(BR, "_publish", lambda rd: None)
    import abg.research_bot.ops as OPS
    monkeypatch.setattr(OPS, "pull_next", lambda root, tries=3: (0, ""))
    now = BR.dt.datetime(2026, 12, 7, 10, 0, tzinfo=BR.NY)
    assert BR._tick(rd, now)["batch"] == "batch99"                    # no build waiting: the batch runs
    BD.save_build(tmp_path, "abc1234567", {"kind": "calendar", "params": {}}, "admin")
    out = BR._tick(rd, now)
    assert out["batch"] == "lab_abc1234567" and out["ahead_of"] == "batch99" and ran == ["batch99", "lab_abc1234567"]
    monkeypatch.setattr(BR, "ledger_trials", lambda: 301)             # the build added a trial: the batch must be registered again
    (rd / "lab_abc1234567.json").write_text(json.dumps({"status": "done"}))
    assert "registered again" in BR._tick(rd, now)["why"]


def test_an_idea_linked_to_a_registered_batch_runs_by_itself(tmp_path, monkeypatch):
    r = LB.add_request(tmp_path, "", "", card={"kind": "none"}, title="ZZ calls")
    LB.decide(tmp_path, r["id"], "approved")
    monkeypatch.setattr(LB, "_linked_batches", lambda: {"zz calls": "batch999"})
    q = next(x for x in LB.queue(tmp_path) if x["id"] == r["id"])
    assert q["batch"] == "batch999" and q["next"]["who"] == "the Lab" and "batch999" in q["next"]["words"]
    import hashlib, re
    monkeypatch.setattr(LB, "_linked_batches", lambda: {"t:" + hashlib.sha256(b"zz calls").hexdigest()[:12]: "batch998"})   # a title kept out of the repo
    assert next(x for x in LB.queue(tmp_path) if x["id"] == r["id"])["batch"] == "batch998"
    monkeypatch.undo()
    committed = json.loads((LB.Path(LB.__file__).resolve().parents[2] / "docs" / "batch_queue.json").read_text())
    assert all(re.fullmatch(r"t:[0-9a-f]{12}|[0-9a-f]{10}", str(e["lab"])) for e in committed if e.get("lab")), "the public queue file links ideas by id or title hash, never by a title"


def test_the_runner_adopts_a_build_approved_on_live_once(tmp_path, monkeypatch):
    live, test = tmp_path / "abg-data", tmp_path / "abg-next-data"
    old = live / "research_bot" / "lab_builds"
    old.mkdir(parents=True)
    (old / "zz1.json").write_text(json.dumps({"id": "zz1", "status": "approved", "fingerprint": "a" * 16}))
    (old / "zz2.json").write_text(json.dumps({"id": "zz2", "status": "done"}))
    monkeypatch.setenv("ABG_LIVE_DATA", str(live))
    assert BD.adopt_live(test) == ["zz1"] and BD.builds(test)["zz1"]["status"] == "approved" and "zz2" not in BD.builds(test)
    assert BD.adopt_live(test) == [] and BD.adopt_live(live) == []
    assert sorted(p.name for p in old.iterdir()) == ["zz1.json", "zz2.json"]            # live's folder is only read


def test_files_stream_one_by_one_and_zips_unpack_with_guards(monkeypatch, tmp_path):
    """Several files for one strategy, sent on their own (no base64), and a zip of them unpacked on the server. Unsafe
    paths, links, nested zips and unread types are skipped with a reason. Made-up data."""
    import io
    import zipfile
    for k, v in {"ABG_ALLOW_SYNTHETIC": "true", "ABG_PROVIDER_ORDER": "synthetic", "ABG_CACHE_DIR": str(tmp_path / "c"),
                 "ABG_DATA_DIR": str(tmp_path / "d"), "ABG_MONITOR_ON_SERVE": "false", "ABG_NOTIFY_DESKTOP": "false", "ABG_AI_ENABLED": "false"}.items():
        monkeypatch.setenv(k, v)
    from fastapi.testclient import TestClient
    from abg.api.server import app
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("pack/calls.csv", FUT_LOG)
        z.writestr("pack/rule.md", "Buy QQQ for the last 3 trading days of each month.")
        z.writestr("../escape.txt", "x")
        z.writestr("/abs.txt", "x")
        z.writestr("inner.zip", "PK")
        z.writestr("sheet.xlsx", "x")
        z.writestr("__MACOSX/pack/._rule.md", "x")
        link = zipfile.ZipInfo("pack/link.txt")
        link.external_attr = 0o120777 << 16
        z.writestr(link, "/etc/passwd")
    with TestClient(app) as c:
        one = c.post("/api/research-bot/lab/file?name=notes.txt", content=b"A made-up note about the rule.").json()
        assert one["files"][0]["file"] == "notes.txt" and one["files"][0]["bytes"] == 30
        z = c.post("/api/research-bot/lab/file?name=pack.zip", content=buf.getvalue()).json()
        assert sorted(f["file"] for f in z["files"]) == ["pack__pack__calls.csv", "pack__pack__rule.md"]
        why = " | ".join(z["skipped"])
        assert "escape.txt: unsafe path" in why and "abs.txt: unsafe path" in why and "zip inside a zip" in why and ".xlsx is not" in why and "a link" in why and "MACOSX" not in why
        assert c.post("/api/research-bot/lab/file?name=evil.exe", content=b"x").status_code == 400
        assert c.post("/api/research-bot/lab/file?name=fake.zip", content=b"not a zip").status_code == 400
        assert c.post("/api/research-bot/lab/file?name=empty.txt", content=b"").status_code == 400
        r = c.post("/api/research-bot/lab/read-many", json={"files": one["files"] + z["files"]}).json()
        assert [f["kind"] for f in r["files"]] == ["document", "trade log", "document"] and r["files"][1]["from_zip"] == "pack.zip"
        assert r["checks"][0]["check"]["mode"] == "as_logged" and r["card"]["params"]["symbol"] == "QQQ"
        assert c.post("/api/research-bot/lab/read-many", json={"files": [{"ref": "../../etc/passwd"}]}).status_code == 400
    parts = list((tmp_path / "d" / "research_bot" / "lab_uploads").glob(".part_*"))
    assert parts == [] and not (tmp_path / "d" / "research_bot" / "escape.txt").exists()


def test_a_zip_bomb_member_is_skipped(tmp_path):
    import zipfile
    p = tmp_path / "bomb.zip"
    with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("zeros.csv", b"0" * (40 * 1024 * 1024))
        z.writestr("ok.txt", "fine")
    files, skipped = BD.unzip(tmp_path, p, "bomb.zip")
    assert [f["file"] for f in files] == ["bomb__ok.txt"] and skipped == ["zeros.csv: too large once unpacked"]
