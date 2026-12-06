"""blend_v25a's own Alpaca paper mirror: borrow checks, crossing zero, part fills, and every guard before a send."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import paper_alpaca as PA  # noqa: E402
import paper_alpaca_v25a as V  # noqa: E402

DEC = {"decided_on_close": "2026-12-07", "trade_close": "2026-12-08", "for_session": "2026-12-09",
       "weights": {"SPY": 0.60, "TLT": 0.20, "ZZAA": -0.02, "ZZBB": -0.02, "ZZCC": -0.01}}
CLOSES = {"SPY": 600.0, "TLT": 90.0, "ZZAA": 20.0, "ZZBB": 50.0, "ZZCC": 10.0}
OK = {"tradable": True, "shortable": True, "easy_to_borrow": True}


class Resp:
    def __init__(self, code, body):
        self.status_code, self._b, self.content = code, body, b"x"

    def json(self):
        return self._b


class Fake:
    def __init__(self, positions=None, account=None, open_orders=None):
        self.posts, self.positions, self.open, self.orders = [], positions or [], open_orders or [], {}
        self.account = {"status": "ACTIVE", "equity": "100000", "last_equity": "100000", "buying_power": "200000", "shorting_enabled": True} | (account or {})

    def get(self, url, headers=None, params=None):
        assert url.startswith("https://paper-api.alpaca.markets/")
        if url.endswith("/v2/account"):
            return Resp(200, self.account)
        if url.endswith("/v2/positions"):
            return Resp(200, self.positions)
        if url.endswith("/v2/orders"):
            return Resp(200, self.open)
        if "by_client_order_id" in url:
            o = self.orders.get(params["client_order_id"])
            return Resp(200, o) if o else Resp(404, {})
        return Resp(404, {})

    def post(self, url, headers=None, json=None):
        assert url == "https://paper-api.alpaca.markets/v2/orders"
        if json["client_order_id"] in self.orders:
            return Resp(422, {"message": "client_order_id must be unique"})
        self.posts.append(json)
        self.orders[json["client_order_id"]] = {"status": "accepted", "filled_qty": "0"}
        return Resp(200, {"id": "x"})


def test_plan_sizes_whole_shares_and_skips_shorts_alpaca_cannot_borrow():
    assets = {k: OK for k in CLOSES} | {"ZZBB": {"tradable": True, "shortable": True, "easy_to_borrow": False}}
    p = V.plan(DEC, CLOSES, 100_000, {}, assets)
    o = {x["symbol"]: x for x in p["orders"]}
    assert o["SPY"]["qty"] == 100 and o["SPY"]["side"] == "buy" and o["TLT"]["qty"] == 222
    assert o["ZZAA"]["side"] == "sell" and o["ZZAA"]["qty"] == 100 and o["ZZAA"]["opens_short"]
    assert "ZZBB" not in o and p["weight_left_out"] == pytest.approx(0.02)
    assert all(x["time_in_force"] == "cls" and x["client_order_id"].startswith("v25a-2026-12-08-") for x in p["orders"])
    # an existing short in a name that is no longer borrowable is kept, never added to
    p2 = V.plan(DEC, CLOSES, 100_000, {"ZZBB": -10}, assets)
    assert not any(x["symbol"] == "ZZBB" for x in p2["orders"])
    # a name the plan no longer holds is closed; a stopped book only reduces
    p3 = V.plan(DEC, CLOSES, 100_000, {"ZZDD": -30}, assets | {"ZZDD": OK}, )
    assert not any(x["symbol"] == "ZZDD" for x in p3["orders"])          # no price for ZZDD: left alone and flagged
    assert any("ZZDD" in f for f in p3["flags"])
    p4 = V.plan(DEC, CLOSES | {"ZZDD": 5.0}, 100_000, {"ZZDD": -30, "SPY": 100}, assets | {"ZZDD": OK}, reduce_only=True, why_reduce="stopped")
    assert {(x["symbol"], x["side"], x["qty"]) for x in p4["orders"]} == {("ZZDD", "buy", 30), ("SPY", "sell", 100)} and "stopped" in p4["flags"]


def test_crossing_zero_only_closes_to_flat_and_big_orders_are_held():
    p = V.plan(DEC | {"weights": {"SPY": -0.10}}, CLOSES, 100_000, {"SPY": 50}, {"SPY": OK})
    assert p["orders"] == [p["orders"][0]] and p["orders"][0]["qty"] == 50 and p["orders"][0]["side"] == "sell" and not p["orders"][0]["opens_short"]
    p = V.plan(DEC | {"weights": {"SPY": 1.2}}, CLOSES, 100_000, {}, {"SPY": OK})
    assert p["orders"] == [] and any("held back" in f for f in p["flags"])
    p = V.plan(DEC | {"weights": {"ZZAA": -0.20}}, CLOSES, 100_000, {}, {"ZZAA": OK})
    assert p["orders"][0]["qty"] == 250 and any("single-stock limit" in f for f in p["flags"])


def test_guards_hold_the_send_and_part_fills_are_recorded(tmp_path):
    p = V.plan(DEC, CLOSES, 100_000, {}, {k: OK for k in CLOSES})
    with pytest.raises(SystemExit):
        PA.Paper("AKLIVE", "s", Fake())
    api = PA.Paper("PKV25A", "s", Fake())
    assert V.checks(api, tmp_path, p, {}, "PKETF", "PKV25A") == []
    assert any("ETF mirror's key" in w for w in V.checks(api, tmp_path, p, {}, "PKV25A", "PKV25A"))
    (tmp_path / "ALPACA_V25A_STOP").write_text("x")
    assert any("kill switch" in w for w in V.checks(api, tmp_path, p, {}, "PKETF", "PKV25A"))
    (tmp_path / "ALPACA_V25A_STOP").unlink()
    assert any("open orders" in w for w in V.checks(PA.Paper("PKV25A", "s", Fake(open_orders=[{"id": 1}])), tmp_path, p, {}, None, "PKV25A"))
    assert any("day loss" in w for w in V.checks(PA.Paper("PKV25A", "s", Fake(account={"equity": "96000"})), tmp_path, p, {}, None, "PKV25A"))
    assert any("shorting" in w for w in V.checks(PA.Paper("PKV25A", "s", Fake(account={"shorting_enabled": False})), tmp_path, p, {}, None, "PKV25A"))
    assert any("positions changed" in w for w in V.checks(PA.Paper("PKV25A", "s", Fake(positions=[{"symbol": "SPY", "qty": "3"}])), tmp_path, p, {}, None, "PKV25A"))
    assert any("buying power" in w for w in V.checks(PA.Paper("PKV25A", "s", Fake(account={"buying_power": "10"})), tmp_path, p, {}, None, "PKV25A"))
    http = Fake()
    api = PA.Paper("PKV25A", "s", http)
    sent = V.send(api, tmp_path, p)
    assert [r["event"] for r in sent] == ["sent"] * len(p["orders"])
    assert [r["event"] for r in V.send(api, tmp_path, p)] == ["already sent"] * len(p["orders"])       # never twice
    assert all(r["status"] == "accepted" for r in V.record_fills(api, tmp_path))
    spy = next(o for o in p["orders"] if o["symbol"] == "SPY")
    for o in p["orders"]:
        http.orders[o["client_order_id"]] = {"status": "filled", "filled_qty": str(o["qty"]), "filled_avg_price": "1"}
    http.orders[spy["client_order_id"]] = {"status": "canceled", "filled_qty": "40", "filled_avg_price": "600"}
    rows = V.record_fills(api, tmp_path)
    part = next(r for r in rows if r["symbol"] == "SPY")
    assert part["part_fill"] and part["filled"] == 40 and sum(r["part_fill"] for r in rows) == 1
    assert V.record_fills(api, tmp_path) == []                                # recorded once
    # the next plan starts from Alpaca's real positions, so the unfilled 60 SPY are asked for again
    nxt = V.plan(DEC | {"trade_close": "2026-12-09"}, CLOSES, 100_000, {"SPY": 40}, {k: OK for k in CLOSES})
    assert next(o for o in nxt["orders"] if o["symbol"] == "SPY")["qty"] == 60


def test_latest_decision_and_dry_positions(tmp_path):
    (tmp_path / "decided_blend_v25a_2026-12-08.json").write_text(json.dumps(DEC | {"for_session": "2026-12-08"}))
    (tmp_path / "decided_blend_v25a_2026-12-09.json").write_text(json.dumps(DEC))
    (tmp_path / "decided_blend_v24_2026-12-10.json").write_text(json.dumps(DEC | {"for_session": "2026-12-10"}))
    assert V.latest_decision(tmp_path)["for_session"] == "2026-12-09"
    p = V.plan(DEC, CLOSES, 100_000, {"ZZAA": -50}, {k: OK for k in CLOSES})
    assert V.dry_positions({"ZZAA": -50}, p)["ZZAA"] == -100
