"""The news archive: rows are written once, a changed headline is logged and never overwrites, times are UTC, and
8-K rows carry their items. Made-up stories only; no network."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import news_archive as NA  # noqa: E402


class _Resp:
    def __init__(self, j, code=200):
        self._j, self.status_code = j, code

    def json(self):
        return self._j


class _Client:
    def __init__(self, pages):
        self.pages, self.calls = list(pages), []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        return self.pages.pop(0)


def test_times_become_utc():
    assert NA.utc("2020-03-02T09:30:00-05:00") == "2020-03-02T14:30:00Z" and NA.utc("2020-03-02T14:30:00Z") == "2020-03-02T14:30:00Z"
    assert NA.utc(1583159400) == "2020-03-02T14:30:00Z" and NA.utc("") is None and NA.utc("soon") is None


def test_a_row_is_written_once_and_a_changed_headline_is_only_logged(tmp_path):
    db = NA.open_db(tmp_path / "n.sqlite")
    j = {"news": [{"id": 7, "headline": "Acme beats", "created_at": "2020-03-02T14:30:00Z", "updated_at": "2020-03-02T15:00:00Z",
                   "symbols": ["zzq", "ZZQ"], "source": "benzinga", "summary": "s", "url": "u"}, {"id": 8}]}
    assert NA.store(db, NA.alpaca_rows(j), "forward", seen="2020-03-02T14:31:00Z") == 1
    j["news"][0]["headline"] = "Acme beats, raises guidance"
    assert NA.store(db, NA.alpaca_rows(j), "forward", seen="2020-03-03T00:00:00Z") == 0
    assert NA.store(db, NA.alpaca_rows(j), "forward", seen="2020-03-04T00:00:00Z") == 0      # the same change is logged once
    row = db.execute("SELECT headline, first_seen, published, symbols, mode FROM items").fetchall()
    assert row == [("Acme beats", "2020-03-02T14:31:00Z", "2020-03-02T14:30:00Z", "ZZQ", "forward")]
    assert db.execute("SELECT seen, headline FROM changes").fetchall() == [("2020-03-03T00:00:00Z", "Acme beats, raises guidance")]


def test_alpaca_pages_until_the_token_runs_out_and_keys_stay_in_headers(tmp_path, monkeypatch):
    monkeypatch.setattr(NA, "PACE", {k: 0 for k in NA.PACE})
    db = NA.open_db(tmp_path / "n.sqlite")
    page = lambda i, tok: _Resp({"news": [{"id": i, "headline": f"h{i}", "created_at": "2016-01-05T10:00:00Z"}], "next_page_token": tok})  # noqa: E731
    cl = _Client([page(1, "t1"), page(2, None)])
    r = NA.alpaca_pull(cl, db, {"APCA-API-KEY-ID": "fake-id", "APCA-API-SECRET-KEY": "fake-secret"}, "2016-01-01", None, "backfill", symbols="ZZQ")
    assert r == {"calls": 2, "added": 2} and cl.calls[1][1]["params"]["page_token"] == "t1"
    assert all("fake" not in url and "fake" not in str(kw["params"]) for url, kw in cl.calls)
    assert cl.calls[0][1]["params"]["sort"] == "asc" and cl.calls[0][1]["params"]["limit"] == 50


def test_a_refused_call_reports_the_status_only(tmp_path, monkeypatch):
    monkeypatch.setattr(NA, "PACE", {k: 0 for k in NA.PACE})
    try:
        NA._get(_Client([_Resp({}, 403)]), "alpaca", NA.ALPACA, params={}, headers={"APCA-API-SECRET-KEY": "fake-secret"})
        assert False
    except RuntimeError as e:
        assert str(e) == "alpaca HTTP 403"


def test_8k_rows_carry_items_and_flag_earnings(tmp_path):
    block = {"form": ["10-Q", "8-K", "8-K/A", "8-K"], "accessionNumber": ["a-1", "0001-22-000002", "0001-22-000003", ""],
             "items": ["", "2.02,9.01", "5.02", "8.01"], "acceptanceDateTime": [None, "2022-04-28T20:05:11.000Z", "2022-05-02T12:00:00.000Z", None],
             "filingDate": ["2022-04-01", "2022-04-28", "2022-05-02", "2022-06-01"], "reportDate": [None, "2022-04-28", None, None],
             "primaryDocument": ["q.htm", "ex.htm", None, "x.htm"]}
    rows = NA.edgar_rows(block, "zzq", 1234)
    assert [r["source_id"] for r in rows] == ["0001-22-000002", "0001-22-000003"]
    assert rows[0]["extra"]["earnings"] is True and rows[0]["extra"]["items"] == ["2.02", "9.01"] and rows[1]["extra"]["earnings"] is False
    assert rows[0]["published"] == "2022-04-28T20:05:11Z" and rows[0]["url"].endswith("/1234/000122000002/ex.htm") and rows[1]["url"] is None
    db = NA.open_db(tmp_path / "n.sqlite")
    NA.store(db, rows, "backfill")
    st = NA.status(db)
    assert st["earnings_8k"] == 1 and st["items"][0]["rows"] == 2 and st["items"][0]["mode"] == "backfill"


def test_other_vendors_parse():
    p = NA.polygon_rows({"results": [{"id": "p1", "title": "T", "published_utc": "2026-12-01T13:00:00Z", "tickers": ["zzq"],
                                      "publisher": {"name": "Wire"}, "article_url": "u"}, {"title": "no id"}]})
    assert len(p) == 1 and p[0]["symbols"] == ["ZZQ"] and p[0]["publisher"] == "Wire"
    f = NA.finnhub_rows([{"id": 5, "headline": "H", "datetime": 1583159400, "source": "X"}, {"headline": "no id"}], "zzq")
    assert len(f) == 1 and f[0]["published"] == "2020-03-02T14:30:00Z" and NA.finnhub_rows({"error": "x"}, "zzq") == []
