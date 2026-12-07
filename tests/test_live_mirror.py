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
