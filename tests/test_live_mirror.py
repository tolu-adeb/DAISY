"""Records written on the live site show on the test site at once (read-only merge). Made-up data only."""
import json

from abg.research_bot import builder as BD, lab, livemirror, paper_desk as PD


def _sites(tmp_path, monkeypatch):
    live, test = tmp_path / "abg-data", tmp_path / "abg-next-data"
    for d in (live, test):
        (d / "research_bot").mkdir(parents=True)
        (d / "research" / "paper").mkdir(parents=True)
    monkeypatch.setenv("ABG_LIVE_MIRROR", "yes")
    monkeypatch.setenv("ABG_LIVE_DATA", str(live))
    return live, test


def _w(f, rows):
    f.write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_live_dir_only_on_test(tmp_path, monkeypatch):
    live, test = _sites(tmp_path, monkeypatch)
    assert livemirror.live_dir(test) == live
    assert livemirror.live_dir(live) is None                     # live never reads anything but its own
    monkeypatch.setenv("ABG_LIVE_MIRROR", "no")
    assert livemirror.live_dir(test) is None


def test_queue_merges_live_requests(tmp_path, monkeypatch):
    live, test = _sites(tmp_path, monkeypatch)
    _w(live / "research_bot" / "lab_requests.jsonl", [{"id": "r1", "idea": "buy dips in made-up stock", "status": "waiting"}])
    _w(test / "research_bot" / "lab_requests.jsonl", [{"id": "r2", "idea": "test-site idea", "status": "waiting"},
                                                       {"id": "r1", "status": "declined"}])
    q = {r["id"]: r for r in lab.queue(test)}
    assert set(q) == {"r1", "r2"} and q["r1"]["status"] == "declined"
    assert {r["id"] for r in lab.queue(live)} == {"r1"}          # test-site data never shows on live
    assert not (live / "research_bot" / "lab_requests.jsonl").read_text().count("r2")


def test_hidden_and_stops_merge_in_time_order(tmp_path, monkeypatch):
    live, test = _sites(tmp_path, monkeypatch)
    _w(live / "research_bot" / "lab_hidden.jsonl", [{"id": "a", "action": "hide", "at": "2026-12-07T10:00:00+00:00"}])
    _w(test / "research_bot" / "lab_hidden.jsonl", [{"id": "a", "action": "show", "at": "2026-12-07T09:00:00+00:00"}])
    assert "a" in lab.hidden(test)
    _w(live / "research" / "paper" / "paper_stops.jsonl", [{"book": "x", "action": "stop", "at": "2026-12-07T15:00:00+00:00"}])
    assert [r["action"] for r in PD.stop_log(test)["x"]] == ["stop"]
    assert PD.stop_log(live)["x"]


def test_paper_chains_checked_apart(tmp_path, monkeypatch):
    live, test = _sites(tmp_path, monkeypatch)
    import hashlib

    def row(book, prev):
        r = {"book": book, "at": "2026-12-07T15:00:00+00:00", "prev": prev}
        r["hash"] = hashlib.sha256(json.dumps(r, sort_keys=True).encode()).hexdigest()[:16]
        return r
    lr, tr = row("live_book", ""), row("test_book", "")
    _w(live / "research_bot" / "lab_paper.jsonl", [lr])
    _w(test / "research_bot" / "lab_paper.jsonl", [tr])
    p = lab.paper_approvals(test)
    assert set(p["books"]) == {"live_book", "test_book"} and p["chain_ok"] and p["head"] == tr["hash"]
    assert p["books"]["live_book"]["from_live"] is True


def test_stored_upload_read_from_live(tmp_path, monkeypatch):
    live, test = _sites(tmp_path, monkeypatch)
    ref = "0123456789abcdef_notes.txt"
    (live / "research_bot" / "lab_uploads").mkdir()
    (live / "research_bot" / "lab_uploads" / ref).write_text("Buy the made-up stock when it falls 3%.")
    assert "made-up" in BD.read_stored(test, ref)["text"]


def _desk_dbs(tmp_path, monkeypatch):
    from abg.stocks.deskdb import DeskDB
    live, test = _sites(tmp_path, monkeypatch)
    return live, test, DeskDB(live / "stocks" / "desk.sqlite3"), DeskDB(test / "stocks" / "desk.sqlite3")


def test_fund_portfolio_is_live_read_only(tmp_path, monkeypatch):
    import pytest
    from abg.stocks.portfolio import Portfolio
    live, test, ldb, tdb = _desk_dbs(tmp_path, monkeypatch)
    Portfolio(ldb, live).add({"symbol": "ZZZT", "shares": 10, "cost": 5.0, "opened": "2026-12-01"})
    pt = Portfolio(tdb, test)
    rows = pt.rows()
    assert [r["symbol"] for r in rows] == ["ZZZT"] and rows[0]["from_live"]
    with pytest.raises(ValueError):
        pt.add({"symbol": "YYYT", "shares": 1, "cost": 1.0, "opened": "2026-12-01"})
    assert not tdb.q("SELECT * FROM holding")                    # nothing written on either side by the test site
    assert len(ldb.q("SELECT * FROM holding")) == 1


def test_notes_and_analyst_pitches_from_live(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from abg.stocks import pitchbook as PB
    from abg.stocks.daybook import DayMixin
    live, test, ldb, tdb = _desk_dbs(tmp_path, monkeypatch)
    ldb.x("INSERT INTO note(pitch_id, at, name, vote, text) VALUES(?,?,?,?,?)", ("2026-12-04-analyst-ZZZT", "2026-12-07T10:00:00-05:00", "Ana", "up", "made up"))
    tdb.x("INSERT INTO note(pitch_id, at, name, vote, text) VALUES(?,?,?,?,?)", ("2026-12-04-analyst-ZZZT", "2026-12-07T11:00:00-05:00", "Tess", "down", None))
    ns = SimpleNamespace(db=tdb, dir=test / "stocks")
    got = DayMixin.notes(ns, "2026-12-04-analyst-ZZZT")
    assert [n["name"] for n in got] == ["Ana", "Tess"] and got[0]["from_live"]
    PB.PitchBook(ldb).add({"id": "2026-12-04-analyst-ZZZT", "symbol": "ZZZT", "book": "analyst", "as_of": "2026-12-04"})
    (live / "stocks" / "memos").mkdir(parents=True)
    (live / "stocks" / "memos" / "2026-12-04-analyst-ZZZT.md").write_text("# made-up memo")
    tb = PB.PitchBook(tdb, test)
    assert tb.get("2026-12-04-analyst-ZZZT")["from_live"]
    assert (test / "stocks" / "memos" / "2026-12-04-analyst-ZZZT.md").exists()
    assert PB.PitchBook(ldb).rows() and len(ldb.q("SELECT * FROM pitch")) == 1


def test_terminal_portfolio_live_read_only(tmp_path, monkeypatch):
    import pytest
    from abg.portfolio import PortfolioError, PortfolioStore
    live, test = _sites(tmp_path, monkeypatch)
    PortfolioStore(live / "portfolio.sqlite3").add_transaction("main", "AAPL", "BUY", 3, 100.0)
    ts = PortfolioStore(test / "portfolio.sqlite3")
    assert [t.symbol for t in ts.transactions("main")] == ["AAPL"]
    with pytest.raises(PortfolioError):
        ts.add_transaction("main", "MSFT", "BUY", 1, 1.0)


def test_futures_ideas_nq_es_in_data():
    from abg.research_bot import builder as BD
    assert BD.nq_es("buy NQ at the 9:30 open") and not BD.nq_es("crude oil futures")
