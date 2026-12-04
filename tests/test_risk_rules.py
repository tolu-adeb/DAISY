"""Risk-notes work (Dec 4 2026): the card checklist, the engine switches (off by default) and the batch's guards.
Made-up numbers only."""
import sys
import warnings
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import risk_rules_batch as RRB  # noqa: E402
from abg.stocks import riskcheck as RC  # noqa: E402


def _brief(**lv):
    return {"symbol": "XYZ", "call": {"call": "Buy"}, "technical": {"as_of": "2026-12-01"},
            "horizon": {"hold_days": 20, "review_date": "2026-12-29"},
            "levels": {"entry_ref": 100.0, "stop": 94.0, "t1": 110.0, "t2": 118.0, "pct_of_fund": 0.02, **lv}}


SCEN = {"available": True, "start": 100.0, "bull": {"price": 115.0}, "bear": {"price": 90.0}, "base": {"price": 102.0}}
OPT = {"available": True, "kind": "call", "expiry": "2027-01-15", "max_loss": 420.0,
       "legs": [{"side": "buy", "strike": 100, "iv": 0.30, "mid": 4.2}]}


def test_checklist_marks_every_rule_and_counts_only_judged_items():
    closes = [100 * (1.01 if i % 2 else 0.99) ** (i % 3) for i in range(40)]
    rc = RC.checklist(_brief(), OPT, SCEN, "2026-12-10", closes, [], "2026-12-01")
    keys = [x["key"] for x in rc["items"]]
    assert keys == ["outcomes", "after_run", "structure", "iv", "spread", "earnings", "sizing", "roll", "rehedge", "partials", "close_by"]
    by = {x["key"]: x for x in rc["items"]}
    assert by["outcomes"]["status"] == "ok"
    assert by["earnings"]["status"] == "check"                   # Dec 10 is inside both the hold and the option's life
    assert by["roll"]["status"] == "check" and "Dec 16 2026" in by["roll"]["text"]   # hold runs past Jan 15 less 30 days
    assert "$112.00" in by["rehedge"]["text"]                     # entry + 2 x (100 - 94)
    assert rc["of"] == sum(1 for x in rc["items"] if x["status"] in ("ok", "check"))
    assert "Untested" in rc["label"]


def test_missing_data_reads_not_in_data():
    rc = RC.checklist({"symbol": "XYZ", "call": {"call": "Buy"}, "levels": {}, "horizon": {}}, None, None, None, [], [], "2026-12-01")
    by = {x["key"]: x for x in rc["items"]}
    assert by["outcomes"]["status"] == "check" and "not in data" in by["outcomes"]["text"]
    assert by["iv"]["status"] == "na" and by["earnings"]["status"] == "na" and "not in data" in by["earnings"]["text"]
    assert by["close_by"]["status"] == "check"


def test_iv_percentile_needs_history_and_atm_iv_picks_the_money():
    assert RC.iv_percentile(0.3, [0.2] * 10) is None
    assert RC.iv_percentile(0.3, [0.2] * 30 + [0.4] * 30) == 0.5
    ch = {"price_ref": 100, "day": "2026-12-01", "contracts": [
        {"type": "call", "expiry": "2026-12-12", "strike": 100, "iv": 0.9},
        {"type": "call", "expiry": "2027-01-15", "strike": 95, "iv": 0.4},
        {"type": "call", "expiry": "2027-01-15", "strike": 101, "iv": 0.3}]}
    assert RC.atm_iv(ch, "call") == 0.3


def test_batch_registration_guard_and_fixed_spec(monkeypatch, tmp_path):
    assert len(RRB.fingerprint()) == 16 and RRB.SPEC["trials"] == len(RRB.SPEC["variants"])
    assert RRB.SPEC["end"] < RRB.SPEC["holdout_from"] and RRB.SPEC["last_test_year"] < 2025
    monkeypatch.setattr(RRB, "DOC", tmp_path / "none.md")
    with pytest.raises(SystemExit):
        RRB.main(["run"])


def test_switches_are_off_by_default_and_each_one_changes_the_run(tmp_path):
    from abg.stocks import research as R
    from abg.tradebook.common.config import with_overrides
    from test_stocks import make_cfg, make_store
    st, u = make_store(tmp_path, n_stocks=10, days=1900)
    cfg = make_cfg(u)
    cfg["start"] = "2019-12-31"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        panel = st.panel(u.core(), benchmark="SPY", min_bars=250, warn=False)
        lab = R.Lab(cfg, panel)
        a, b = lab.run(cfg), lab.run(with_overrides(cfg, {}))
        assert a["equity"]["equity"].equals(b["equity"]["equity"])
        base_eq = a["equity"]["equity"]
        for key, ov in RRB.SPEC["variants"].items():
            c2 = with_overrides(cfg, ov)
            if key == "skip_earnings":
                days = [str(d.date()) for d in panel.dates[::40]]
                c2["earnings_calendar"] = {t: days for t in panel.tickers}
            r = lab.run(c2)
            if len(a["trades"]):
                assert not r["equity"]["equity"].equals(base_eq), key
    st.close()


def test_after_a_run_says_start_small():
    closes = [100 * 1.02 ** i * (1.004 if i % 2 else 0.996) for i in range(40)]
    by = {x["key"]: x for x in RC.checklist(_brief(), None, SCEN, None, closes, [], "2026-12-01")["items"]}
    assert by["after_run"]["status"] == "check" and "start small" in by["after_run"]["text"]
    assert by["structure"]["status"] == "info" and "Stock only" in by["structure"]["text"]
