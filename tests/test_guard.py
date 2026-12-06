"""The guardrail layer: kill switch, one sender at a time, the pre-order check and reconciliation. Paper only."""
from abg.research_bot import guard as GD
import pytest

LIM = GD.LIMITS["blend_v25a"]


def _o(sym, side, qty):
    return {"symbol": sym, "side": side, "qty": qty}


def test_pre_order_holds_big_orders_collar_misses_and_everything_on_kill_or_day_loss():
    orders = [_o("SPY", "buy", 100), _o("ZZAA", "sell", 100), _o("ZZBB", "sell", 10), _o("ZZCC", "sell", 5)]
    prices = {"SPY": 600.0, "ZZAA": 20.0, "ZZBB": 50.0, "ZZCC": 10.0}
    latest = {"SPY": 601.0, "ZZAA": 25.0, "ZZBB": 50.5}             # ZZAA moved 25%; ZZCC has no latest trade
    g = GD.pre_order(orders, equity=100_000, positions={}, prices=prices, latest=latest, limits=LIM)
    assert [o["symbol"] for o in g["may_send"]] == ["SPY", "ZZBB"] and not g["why"]
    why = {h["symbol"]: h["why"] for h in g["held"]}
    assert "collar" in why["ZZAA"] and "no latest" in why["ZZCC"]
    big = GD.pre_order([_o("SPY", "buy", 200)], equity=100_000, positions={}, prices=prices, latest=prices, limits=LIM)
    assert big["may_send"] == [] and "above" in big["held"][0]["why"]
    for kw in ({"kill": {"on": True, "why": "x"}}, {"day_change": -0.05}):
        g = GD.pre_order(orders[:1], equity=100_000, positions={}, prices=prices, latest=latest, limits=LIM, **kw)
        assert g["may_send"] == [] and g["why"]
    many = GD.pre_order([_o("SPY", "buy", 1)], equity=100_000, positions={f"ZZ{i}": -1 for i in range(200)}, prices=prices, latest=prices, limits=LIM)
    assert any("positions" in w for w in many["why"])
    gross = GD.pre_order([_o("SPY", "buy", 100)], equity=100_000, positions={"SPY": 450}, prices=prices, latest=prices, limits=LIM)
    assert any("gross" in w for w in gross["why"])


def test_kill_switch_and_send_lock(tmp_path):
    assert GD.kill_state(GD.paper_dir(tmp_path)) == {"on": False}
    st = GD.set_kill(tmp_path, True, by="Admin", why="test")
    assert st["on"] and st["by"] == "Admin" and (GD.paper_dir(tmp_path) / GD.KILL_ALL).exists()
    assert not GD.set_kill(tmp_path, False)["on"]
    assert len((GD.paper_dir(tmp_path) / "kill_log.jsonl").read_text().splitlines()) == 2
    with GD.send_lock(tmp_path):
        with pytest.raises(RuntimeError):
            with GD.send_lock(tmp_path):
                pass
    with GD.send_lock(tmp_path):                                       # free again afterwards
        pass


def test_reconcile_rows():
    rows = GD.reconcile_positions({"SPY": 10, "TLT": 5}, {"SPY": 10, "TLT": 4, "ZZAA": 0})
    assert rows == [{"symbol": "SPY", "alpaca": 10, "books": 10, "ok": True}, {"symbol": "TLT", "alpaca": 5, "books": 4, "ok": False}]
