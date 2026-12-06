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
    assert not (tmp_path / "research_bot" / "lab_builds" / f"{r['id']}.json").exists()
    LB.decide(tmp_path, r["id"], "approved", "admin")
    b = json.loads((tmp_path / "research_bot" / "lab_builds" / f"{r['id']}.json").read_text())
    assert b["status"] == "approved" and b["fingerprint"] == r["card"]["fingerprint"]
    q = next(x for x in LB.queue(tmp_path) if x["id"] == r["id"])
    assert q["build"]["status"] == "approved" and "batch runner" in q["note"]
    # a card the engine cannot build is queued for a hand-written script, and approval makes no build file
    r2 = LB.add_request(tmp_path, "Sell covered calls every week on the index", "ZZ", card={"kind": "options"})
    LB.decide(tmp_path, r2["id"], "approved")
    assert not (tmp_path / "research_bot" / "lab_builds" / f"{r2['id']}.json").exists()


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
