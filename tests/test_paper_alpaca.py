"""The Alpaca paper mirror: plans from the internal paper accounts, never sends in a dry run, and refuses when unsafe."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import paper_alpaca as PA  # noqa: E402
import paper_orders as PO  # noqa: E402


def _world(last="2026-12-21"):
    idx = pd.bdate_range("2024-06-03", "2027-01-29")
    rng = np.random.default_rng(3)
    close = pd.DataFrame({"SPY": 500 * np.cumprod(1 + rng.normal(0.0004, 0.01, len(idx))), "TLT": 90 * np.cumprod(1 + rng.normal(0.0001, 0.009, len(idx)))}, index=idx)
    close.loc[close.index > last] = np.nan
    rf = pd.Series(0.04 / 252, index=idx)
    ctx = PO.context(close, rf)
    return close, rf, ctx, PO.build(close, rf, ctx)


class Resp:
    def __init__(self, code, body):
        self.status_code, self._b, self.content = code, body, b"x"

    def json(self):
        return self._b


class Fake:
    """Stands in for httpx.Client; records every call and never leaves the paper host."""

    def __init__(self, positions=None, account=None):
        self.calls, self.posts, self.positions = [], [], positions or []
        self.account = {"status": "ACTIVE", "equity": "100000", "last_equity": "100000", "buying_power": "200000", "shorting_enabled": True} | (account or {})
        self.orders = {}

    def get(self, url, headers=None, params=None):
        assert url.startswith("https://paper-api.alpaca.markets/")
        self.calls.append(url)
        if url.endswith("/v2/account"):
            return Resp(200, self.account)
        if url.endswith("/v2/positions"):
            return Resp(200, self.positions)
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
        return Resp(200, {"id": f"id-{len(self.posts)}"})


def test_plan_sizes_each_books_slice_and_nets_one_order_per_symbol():
    close, rf, ctx, res = _world("2026-12-22")                           # decided on Dec 22, traded at the Dec 23 close, held from Dec 24
    ahead = PA.ahead_weights(close, rf, ctx)
    assert (ahead["decided_on_close"], ahead["trade_close"], ahead["for_session"]) == ("2026-12-22", "2026-12-23", "2026-12-24")
    assert ahead["weights"]["tlt_month_end"] == {"SPY": 0.0, "TLT": 0.0}                    # Dec 24 is the sixth session from the end
    close, rf, ctx, res = _world("2026-12-23")
    ahead = PA.ahead_weights(close, rf, ctx)
    assert ahead["weights"]["tlt_month_end"]["TLT"] == 1.0 and abs(sum(ahead["weights"]["rebal_flow_ls"].values())) < 1e-9
    p = PA.plan(ahead, res, {}, 0.25)
    tlt = next(r for r in p["books"]["tlt_month_end"]["rows"] if r["symbol"] == "TLT")
    assert tlt["target_shares"] == int(res["tlt_month_end"]["equity"] * 0.25 / ahead["closes"]["TLT"]) and tlt["order_shares"] == tlt["target_shares"]
    by = {o["symbol"]: o for o in p["orders"]}
    asked = {c: sum(r["order_shares"] for b in p["books"].values() for r in b["rows"] if r["symbol"] == c) for c in ("SPY", "TLT")}
    assert all((o["qty"] if o["side"] == "buy" else -o["qty"]) == asked[c] for c, o in by.items())
    assert all(o["time_in_force"] == "cls" and o["type"] == "market" for o in by.values())
    assert all(o["client_order_id"].startswith("daisy-" + p["trade_close"]) for o in p["orders"]) and p["host"] == "https://paper-api.alpaca.markets"
    # filled in full, the slices hold exactly what each book asked for, and the next plan asks for nothing
    slices = PA.dry_fill({}, p)
    assert sum(slices[b].get("TLT", 0) for b in PO.BOOKS) == asked["TLT"] and PA.plan(ahead, res, slices, 0.25)["orders"] == []
    assert max(PA.tracking(slices, res, 0.25).values()) < 1.0
    # a book past its loss limit only reduces
    hurt = {**res, "tlt_month_end": {**res["tlt_month_end"], "equity": 90000.0}}
    q = PA.plan(ahead, hurt, slices, 0.25)
    row = next(r for r in q["books"]["tlt_month_end"]["rows"] if r["symbol"] == "TLT")
    assert q["books"]["tlt_month_end"]["reduce_only"] and row["target_shares"] == 0 and row["order_shares"] == -slices["tlt_month_end"]["TLT"] and q["flags"]


def test_send_goes_only_to_the_paper_host_and_every_guard_holds_it_back(tmp_path):
    close, rf, ctx, res = _world("2026-12-23")
    p = PA.plan(PA.ahead_weights(close, rf, ctx), res, {}, 0.25)
    with pytest.raises(SystemExit):
        PA.Paper("AKLIVEKEY", "s", Fake())                                # not a paper key
    api = PA.Paper("PKTEST", "s", Fake())
    assert PA.checks(api, tmp_path, p, {}) == []
    (tmp_path / PA.STOP_FILE).write_text("stop")
    assert any("kill switch" in w for w in PA.checks(api, tmp_path, p, {}))
    (tmp_path / PA.STOP_FILE).unlink()
    assert any("day loss" in w for w in PA.checks(PA.Paper("PKTEST", "s", Fake(account={"equity": "96000"})), tmp_path, p, {}))
    assert any("reconcile" in w for w in PA.checks(PA.Paper("PKTEST", "s", Fake(positions=[{"symbol": "SPY", "qty": "3"}])), tmp_path, p, {}))
    assert any("other symbols" in w for w in PA.checks(PA.Paper("PKTEST", "s", Fake(positions=[{"symbol": "AAPL", "qty": "1"}])), tmp_path, p, {}))
    assert any("buying power" in w for w in PA.checks(PA.Paper("PKTEST", "s", Fake(account={"buying_power": "10"})), tmp_path, p, {}))
    http = Fake()
    api = PA.Paper("PKTEST", "s", http)
    sent = PA.send(api, tmp_path, p)
    assert [r["event"] for r in sent] == ["sent"] * len(p["orders"]) and len(http.posts) == len(p["orders"]) and all(b["time_in_force"] == "cls" for b in http.posts)
    assert [r["event"] for r in PA.send(api, tmp_path, p)] == ["already sent"] * len(p["orders"]) and len(http.posts) == len(p["orders"])       # never twice
    # nothing settles while the orders wait; a fill moves the slices and is compared with the internal fill
    slices, rows = PA.reconcile(api, tmp_path, {}, res)
    assert slices == {} and all(r["status"] == "accepted" for r in rows)
    for o in p["orders"]:
        http.orders[o["client_order_id"]] = {"status": "filled", "filled_qty": str(o["qty"]), "filled_avg_price": "100.0"}
    slices, rows = PA.reconcile(api, tmp_path, {}, res)
    assert slices == PA.dry_fill({}, p) and all(r["filled"] == r["asked"] for r in rows)
    assert PA.reconcile(api, tmp_path, slices, res) == (slices, [])        # settled once


def test_the_mix_may_buy_its_full_bond_weight_and_the_nightly_match_reads_the_traded_close():
    close, rf, ctx, res = _world("2026-12-23")
    ahead = PA.ahead_weights(close, rf, ctx)
    ahead["weights"]["blend_flow_long"] = {"SPY": -0.24, "TLT": 1.65}                       # the real Dec 23 mix: over the old 1.25 limit
    p = PA.plan(ahead, res, {}, 0.25)
    row = next(r for r in p["books"]["blend_flow_long"]["rows"] if r["symbol"] == "TLT")
    assert row["order_shares"] == row["target_shares"] > 0 and not any("held back" in f for f in p["flags"])
    ahead["weights"]["blend_flow_long"]["TLT"] = 2.6                                         # past what the mix may ever hold
    assert any("held back" in f for f in PA.plan(ahead, res, {}, 0.25)["flags"])
    # plan the evening before, fill at the close, then compare with the books at that same close
    c0, rf, ctx0, r0 = _world("2026-12-22")
    p0 = PA.plan(PA.ahead_weights(c0, rf, ctx0), r0, {}, 0.25)
    want = {b: {x["symbol"]: int(x["shares"] * 0.25) for x in res[b]["positions"]} for b in PO.BOOKS}
    p0["trade_close"] = res["blend_flow_long"]["as_of"]
    assert PA.match(want, res, 0.25, p0)["ok"] is True
    off = {**want, "tlt_month_end": {"TLT": 0}}
    assert PA.match(off, res, 0.25, p0)["ok"] is (not want["tlt_month_end"].get("TLT"))
    off = {**want, "rebal_flow_ls": {"SPY": 90}}
    assert PA.match(off, res, 0.25, p0)["ok"] is False
    assert PA.match(want, res, 0.25, {"trade_close": "2026-12-04"})["ok"] is None            # a stale plan proves nothing


def test_a_stock_list_decision_is_revised_once_before_its_close_and_never_after(tmp_path):
    import datetime as dt
    from zoneinfo import ZoneInfo
    et = ZoneInfo("America/New_York")
    log = tmp_path / "decisions.jsonl"
    base = {"decided_on_close": "2026-12-28", "trade_close": "2026-12-29", "for_session": "2026-12-30", "closes": {}}
    first = {**base, "books": {"late_filer20_short": {"holdings_sha256": "a", "names": 3, "gross": 0.12}, "tlt_month_end": {"TLT": 1.0}}}
    assert PO.append_log(log, first, dt.datetime(2026, 12, 28, 17, 15, tzinfo=et), "c1") == 2
    same = {**base, "books": {"late_filer20_short": {"holdings_sha256": "restated bars", "names": 3, "gross": 0.12}, "tlt_month_end": {"TLT": 0.0}}}
    assert PO.append_log(log, same, dt.datetime(2026, 12, 29, 2, 30, tzinfo=et), "c2") == 0          # same names: nothing written
    more = {**base, "books": {"late_filer20_short": {"holdings_sha256": "b", "names": 4, "gross": 0.16}}}
    assert PO.append_log(log, more, dt.datetime(2026, 12, 29, 16, 1, tzinfo=et), "c3") == 0          # after the close: too late
    assert PO.append_log(log, more, dt.datetime(2026, 12, 29, 2, 30, tzinfo=et), "c4") == 1          # overnight, before the close
    rows, whole = PO.read_log(log)
    assert whole and len(rows) == 4 and sum(1 for r in rows if r.get("void")) == 1
    stand = {r["book"]: r for r in PO.effective(rows)}
    assert stand["late_filer20_short"]["decision"]["names"] == 4 and not stand["late_filer20_short"]["late"]
    assert stand["tlt_month_end"]["decision"] == {"TLT": 1.0}


def test_the_sec_daily_list_parses_like_the_quarter_index():
    import sec_events_batch22 as B22
    daily = ("Form Type   Company Name                 CIK         Date Filed  File Name\n" + "-" * 80 + "\n"
             "NT 10-K     LATE CO INC                  1234567     20261223    edgar/data/1234567/0001234567-26-000001.txt\n"
             "10-K        ON TIME CO                   7654321     20261223    edgar/data/7654321/0007654321-26-000002.txt\n")
    df = B22.parse_index(daily, {"NT 10-K"})
    assert df.to_dict("records") == [{"form": "NT 10-K", "company": "LATE CO INC", "cik": 1234567, "date": "2026-12-23"}]


def test_every_evening_has_a_plan_and_the_slices_follow_the_books_over_a_month_end():
    """Replays the nightly dry run: each evening's plan fills at the next close and must match the books there, except when
    a net position crossed zero (closed to flat first, the known one-close delay)."""
    full = _world("2027-01-29")[0]
    cal, days = full.index, full.index[(full.index >= "2026-10-26") & (full.index <= "2026-11-05")]
    assert all((PO.horizon(cal, d) > d).sum() >= 2 for d in full.index[full.index < "2026-12-31"])
    slices, last, crossed, seen = {}, {}, set(), 0
    for d in days:
        close = full.reindex(PO.horizon(cal, d)).copy()
        close.loc[close.index > d] = np.nan
        rf = pd.Series(0.04 / 252, index=close.index)
        ctx = PO.context(close, rf)
        res, ahead = PO.build(close, rf, ctx), PA.ahead_weights(close, rf, ctx)
        assert ahead is not None and PO.decide(close, rf, ctx) is not None, f"no plan on {d.date()}"
        if last:
            m = PA.match(slices, res, 0.25, last)
            assert m["ok"] is not None and all(r["ok"] or r["symbol"] in crossed for r in m["rows"]), (d, m)
            seen += m["ok"]
        last = PA.plan(ahead, res, slices, 0.25)
        crossed = {f.split(":")[0] for f in last["flags"] if "crosses zero" in f}
        slices = PA.dry_fill(slices, last)
    assert seen >= 6
