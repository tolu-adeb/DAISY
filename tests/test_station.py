"""Phase 5: the Thesis Station builds briefs from computed numbers, each labelled by source."""
import asyncio
import warnings

import pytest

from abg.stocks import station as S

PARTS = ("headline", "call", "play", "horizon", "levels", "why_now", "case", "technical", "fundamental",
         "risks", "wrong_if", "source_line", "plain", "company", "rationale")


@pytest.fixture(scope="module")
def desk(tmp_path_factory):
    from tests.test_stocks import _desk
    d = _desk(tmp_path_factory.mktemp("station"))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        asyncio.run(d.daily(post=False))
        asyncio.run(d.morning(post=False))
    yield d
    d.store.close()


def test_station_has_rule_and_near_trigger_briefs_in_order(desk):
    st = desk.station()
    assert st["n"] == len(st["briefs"]) > 0 and st["disclaimer"] == "Research, not advice."
    srcs = {b["source"] for b in st["briefs"]}
    assert "rule" in srcs and "near_trigger" in srcs
    for b in st["briefs"]:
        assert all(k in b for k in PARTS)
        assert b["source_line"].endswith("Research, not advice.")
        assert b["tested"] == (b["source"] == "rule")
        assert b["play"]["options"]["label"].startswith("untested")
    sorts = [tuple(b["sort"]) for b in st["briefs"]]
    assert sorts == sorted(sorts)
    assert set(st["filters"]["source"]) <= set(S.SOURCES)


def test_rule_brief_numbers_come_from_the_pack(desk):
    c = next(x for x in desk.today()["candidates"] if (x.get("rec") or {}).get("rating") == "BUY")
    b = S.from_pack(c, None, desk.screen_rows().get(c["symbol"]))
    tg, risk = c["plan"]["targets"], c["plan"]["risk"]
    assert b["levels"]["stop"] == pytest.approx(tg["stop"]) and b["levels"]["t1"] == pytest.approx(tg["t1"])
    assert b["levels"]["rr"] == pytest.approx(risk["rr"]) and b["levels"]["pct_of_fund"] == pytest.approx(risk["pct_of_fund"])
    assert b["call"]["call"] == "Buy" and b["call"]["conviction"] == c["rec"]["conviction"]["score"]
    assert b["headline"].startswith(f"Buy {c['symbol']}")
    assert b["case"]["bull"] and b["case"]["bear"]
    base = c["plan"]["base_rates"]
    if base.get("n"):
        assert any(f"of {base['n']} trades" in p["text"] for p in b["case"]["bull"])
    assert b["links"]["deck"].endswith(c["id"])


def test_technical_read_from_a_screen_row():
    r = {"close": 110.0, "sma50": 100.0, "sma200": 90.0, "ema50": 101.0, "ema200": 92.0, "rsi14": 75.0, "rsi2": 90.0,
         "mom_12_1": 0.3, "mom_pct": 0.9, "macd_hist": 0.5, "macd_hist_prev": 0.4, "prev_high": 112.0,
         "hi252": 120.0, "lo252": 70.0, "adv20_usd": 2.5e9, "atr14": 2.2, "day": "2026-12-01"}
    t = S.technical(r, "AAA")
    assert t["trend"]["word"] == "Uptrend" and t["trend"]["dist_200"] == pytest.approx(110 / 90 - 1, abs=1e-4)
    assert "overbought" in t["rsi"]["text"]
    assert [x["level"] for x in t["support"]] == [100.0, 90.0] and [x["level"] for x in t["resistance"]] == [112.0, 120.0]
    assert "$2.5B a day" in t["volume"]["text"] and "Volume trend: not in data" in t["volume"]["text"]
    assert S.technical(None, "ZZZ")["available"] is False


def test_fundamental_read_says_not_in_data():
    f = S.fundamental(None)
    assert f["available"] is False and f["why"].startswith("not in data")
    pk = {"overview": {"pe_ntm": 20.0, "metrics": {"EPS growth (TTM, YoY)": 12.0, "Operating margin": 0.25}},
          "peers": [{"forward_pe": 25.0}, {"forward_pe": 30.0}, {"forward_pe": 15.0}], "plan": {"investment": {}}}
    f = S.fundamental(pk)
    assert f["available"] and "peer median of 25.0" in f["lines"][0]["text"] and "cheaper" in f["lines"][0]["text"]
    assert any("+12.0%" in x["text"] for x in f["lines"]) and any("25.0%" in x["text"] for x in f["lines"])


def test_options_play_is_always_labelled_untested():
    assert S._options("Buy", 30)["days"] == 45 and S._options("Buy", 60)["days"] == 90
    assert "too short" in S._options("Buy", 5)["text"] and "not a buy" in S._options("Sell", 30)["text"]


def test_near_trigger_and_research_briefs():
    w = {"symbol": "AAA", "status": "watching", "drank": 3, "updated": "2026-12-03",
         "card": {"source": "setup", "name": "Aaa Inc", "price": 50.0, "drank": 3,
                  "strategy": {"book": "trend_pullback", "label": "Trend pullback", "steps": 1, "trigger": "a close above $51.00",
                               "missing": ["a close above $51.00"], "passing": ["close above the 200-day EMA"],
                               "level": 51.0, "level_kind": "above", "stop_note": "stop 2 ATR ($3.00) under the close that triggers",
                               "entry": "the open after the close that triggers it"},
                  "timeline": {"earliest": "2026-12-04", "leaves": "2026-12-17", "expected_hold": "about 8 sessions"}}}
    b = S.from_watch(w, None, {"n": 120, "win_rate": 0.55, "median_hold_days": 8})
    assert b["source"] == "near_trigger" and not b["tested"] and b["call"]["call"] == "Watch"
    assert b["headline"] == "AAA is one step from a trend-pullback buy: a close above $51.00" and b["levels"]["trigger_level"] == 51.0
    assert any("55% of 120 trades" in p["text"] for p in b["case"]["bull"])
    two = {**w, "card": {**w["card"], "strategy": {**w["card"]["strategy"], "steps": 2}}}
    assert S.from_watch(two) is None                                      # two steps away is not a near-trigger brief
    idea = {"symbol": "BBB", "status": "watching", "drank": 4, "updated": "2026-12-03",
            "card": {"source": "idea", "why": "Market scan: up +40% in a month and above its 50-day average.",
                     "strategy": {"book": None, "label": "Research idea (untested)"}, "timeline": {}}}
    r = S.from_watch(idea, {"close": 9.0, "why_not": "trades under $20M a day", "chg_21d": 0.4, "day": "2026-12-01"})
    assert r["source"] == "research" and "trades under $20M a day" in r["case"]["bear"][0]["text"]


def test_station_routes(desk, monkeypatch, tmp_path):
    for k, v in (("ABG_ALLOW_SYNTHETIC", "true"), ("ABG_PROVIDER_ORDER", "synthetic"), ("ABG_CACHE_DIR", str(tmp_path / "c")),
                 ("ABG_AI_ENABLED", "false"), ("ABG_DATA_DIR", str(tmp_path / "api")), ("ABG_MONITOR_ON_SERVE", "false")):
        monkeypatch.setenv(k, v)
    from fastapi.testclient import TestClient
    from abg.api.server import app
    with TestClient(app) as cl:
        app.state.stock_desk = desk
        try:
            st = cl.get("/api/stocks/station").json()
            assert st["n"] > 0
            bid = st["briefs"][0]["id"]
            one = cl.get(f"/api/stocks/station/{bid}").json()
            assert one["id"] == bid and "scenarios" in one and "scenarios" not in st["briefs"][0]
            sc = one["scenarios"]
            if sc.get("available"):
                assert sc["bear"]["price"] <= sc["base"]["price"] <= sc["bull"]["price"]
                assert sc["tested"] == (sc["horizon"] in (5, 21, 63)) and sc["label"].startswith("tested" if sc["tested"] else "untested at exactly")
            assert cl.get("/api/stocks/station/nope").status_code == 404
            assert cl.get("/api/stocks/station/a%20b").status_code == 400
        finally:
            app.state.stock_desk = None


def test_open_momentum_pitch_reads_as_held_with_dated_prices():
    pack = {"id": "2026-11-06-xs_momentum-ADI", "symbol": "ADI", "book": "xs_momentum", "as_of": "2026-11-06",
            "price": 363.56, "rec": {"rating": "BUY"}, "plan": {}}
    scr = {"close": 369.19, "day": "2026-12-01", "sma200": 377.5, "sma50": 393.2}
    b = S.from_pack(pack, {"status": "open", "rating": "BUY"}, scr)
    assert b["play"]["text"].startswith("Bought at the open after the 2026-11-06 signal")
    assert b["levels"]["entry_ref"] == 363.56 and b["levels"]["ref_day"] == "2026-11-06"
    assert b["levels"]["last_close"] == 369.19 and b["levels"]["last_day"] == "2026-12-01"
    assert b["why_now"] and "2026-11-06" in b["why_now"][0]
    assert b["wrong_if"] and "month-end re-rank" in b["wrong_if"][0]
    assert "no tested hold length" in b["play"]["options"]["text"]


def test_near_trigger_level_already_passed_is_called_stale():
    w = {"symbol": "ABSI",
         "card": {"source": "setup", "price": 10.01, "price_day": "2026-12-01", "book_standing_down": True,
                  "standing_down_note": "Trend pullback stands down in the crisis regime", "timeline": {"earliest": "2026-11-20", "leaves": "2026-12-07"},
                  "strategy": {"book": "trend_pullback", "label": "Trend pullback", "steps": 1, "level": 8.69,
                               "level_kind": "above", "trigger": "a close above $8.69 (today's high)",
                               "missing": ["a close above $8.69 (today's high)"], "passing": ["close above the 200-day EMA"]}}}
    b = S.from_watch(w, {"close": 10.01, "day": "2026-12-01"}, {"n": 747, "win_rate": 0.35})
    assert "$8.69" not in b["headline"] and b["headline"].endswith("on hold while the rule stands down")
    assert b["levels"]["trigger_stale"] and "already above" in b["call"]["one_liner"]
    assert all("today's" not in x["text"] for x in b["case"]["bear"])
    assert b["case"]["bear"][-1]["text"].endswith(".")


def test_crisis_index_leg_is_not_called_defensive():
    from types import SimpleNamespace
    from abg.stocks import thesis as T
    c = SimpleNamespace(symbol="SPY", book="crisis_alpha", is_entry=True, action="BUY", price=739.05, reason="crisis_rebalance")
    txt = T._what_happened(c, {"close": 739.05, "sma50": 755.94, "mom63": -0.027})
    assert "index leg" in txt and "positive 63-day" not in txt and "below its 50-day" in txt
    ok = T._what_happened(c, {"close": 110.0, "sma50": 100.0, "mom63": 0.05})
    assert "defensive sleeve" in ok and "positive 63-day return" in ok


def test_a_stored_crisis_pitch_on_the_index_leg_is_reworded_in_the_brief():
    """A pitch written before the wording fix still says 'defensive sleeve'. The brief corrects it from the pitch's own numbers."""
    facts = {"close": 739.05, "sma50": 755.94, "mom63": -0.027}
    pack = {"id": "2026-12-01-crisis_alpha-SPY", "symbol": "SPY", "book": "crisis_alpha", "action": "BUY", "as_of": "2026-12-01",
            "price": 739.05, "facts": facts,
            "what_happened": "Crisis mode is on, so this book has the capital. SPY is part of the defensive sleeve or the index hedge: "
                             "it is held while it stays above its 50-day average ($755.94) with a positive 63-day return (-2.7%).",
            "rec": {"rating": "BUY", "one_liner": "Buy SPY at Wednesday's open near $739.05. Crisis mode is on and this is the defensive sleeve."}}
    b = S.from_pack(pack)
    assert "index leg" in b["headline"] and "index leg, not a defensive" in b["why_now"][0] and "below its 50-day" in b["why_now"][0]
    assert "positive 63-day" not in " ".join(b["why_now"]) and "index leg" in b["plain"] and "defensive sleeve" not in b["call"]["one_liner"]
    held = S.from_pack({**pack, "symbol": "GLD", "id": "x", "facts": {"close": 400.0, "sma50": 380.0, "mom63": 0.05}})
    assert "crisis sleeve" in held["headline"] and "defensive sleeve" in held["call"]["one_liner"]        # a real defensive holding keeps its words


def test_sell_brief_why_now_names_the_sale():
    pack = {"id": "2026-11-06-xs_momentum-MPC", "symbol": "MPC", "book": "xs_momentum", "as_of": "2026-11-06",
            "reason": "monthly rebalance", "rec": {"rating": "SELL"}, "plan": {},
            "what_happened": "MPC has one of the strongest risk-adjusted 12-month trends in the universe."}
    b = S.from_pack(pack, {"status": "open", "rating": "SELL"}, {"close": 379.86, "day": "2026-12-01"})
    assert b["why_now"][0].startswith("The cross-sectional 12-1 momentum rule called for a sale")
    assert "strongest" not in " ".join(b["why_now"])



def test_plain_english_layer_uses_the_numbers():
    scr = {"close": 369.19, "day": "2026-12-01", "sma200": 377.5, "sma50": 393.2, "mom_12_1": 0.592, "mom_pct": 0.86,
           "rsi14": 48, "rsi2": 86, "lo252": 263.22, "hi252": 444.13, "adv20_usd": 2.3e9}
    pack = {"id": "x", "symbol": "ADI", "name": "Analog Devices", "book": "xs_momentum", "as_of": "2026-11-06",
            "price": 363.56, "rec": {"rating": "BUY"}, "plan": {}}
    prof = {"sector": "Technology", "industry": "Semiconductors", "market_cap": 1.8e11,
            "description": "Analog Devices designs analog chips. It sells to industrial customers. A third sentence."}
    b = S.from_pack(pack, {"status": "open"}, scr, ctx={"profile": prof, "story": {"steps": ["Rank", "Own the top 20"],
                                                                                    "works": "clear leaders", "struggles": "reversals"}})
    t = b["technical"]
    assert "below both" in t["trend"]["plain"] and "86%" in t["momentum"]["plain"] and "+59.2%" in t["momentum"]["plain"]
    assert "At 48" in t["rsi"]["plain"] and "deep" in t["volume"]["plain"] and "-28.7%" in t["levels_plain"]
    co = b["company"]
    assert co["line"] == "Analog Devices (ADI) is a large-cap company in Semiconductors, worth about $180.0B on the market."
    assert co["about"].endswith("industrial customers.") and "third" not in co["about"]
    assert "86%" in b["plain"] and b["rationale"]["steps"] == ["Rank", "Own the top 20"]
    assert "no per-trade record" in b["rationale"]["record"] and b["rationale"]["caveat"]


def test_rationale_quotes_the_replay_record():
    base = {"n": 747, "win_rate": 0.35, "avg_win_R": 1.9, "avg_loss_R": -0.8, "expectancy_R": 0.14,
            "median_hold_days": 6, "period": ["2016-12-01", "2026-11-30"], "small_sample": False}
    r = S.rationale("near_trigger", "trend_pullback", base, None, True, "Trend pullback stands down in the crisis regime")
    assert "747 trades and won 35%" in r["record"] and "+0.14R" in r["record"] and "6 days" in r["record"]
    assert r["today"] == "Trend pullback stands down in the crisis regime."
    assert S.company("ZZZ", None, None)["why"].startswith("not in data")



def test_scenarios_are_percentiles_of_the_stocks_own_moves():
    import math
    px = [100 * math.exp(0.001 * i + 0.02 * math.sin(i / 3)) for i in range(400)]
    days = [f"2025-{i:04d}" for i in range(400)]
    sc = S.scenarios(px, days, "TST", 10, {"stop": 95.0, "t1": 160.0})
    rets = sorted(px[i + 10] / px[i] - 1 for i in range(len(px) - 504 - 10 if len(px) > 514 else 0, len(px) - 10))
    assert sc["available"] and sc["horizon"] == 10 and sc["windows"] == len(rets)
    assert abs(sc["base"]["ret"] - rets[len(rets) // 2]) < 0.002
    assert sc["bear"]["price"] < sc["base"]["price"] < sc["bull"]["price"]
    assert sc["bull"]["path"][0] == round(px[-1], 2) and sc["bull"]["path"][-1] == sc["bull"]["price"]
    assert [x["what"] for x in sc["rule_levels"]] == ["T1", "Stop"] and sc["label"].startswith("untested at exactly 10") and sc["calibration"]["inside"] > 0.55
    assert not S.scenarios(px[:50], days[:50], "TST", 10)["available"]


def test_fundamentals_fall_back_to_the_cached_profile():
    prof = {"day": "2026-12-01", "fundamentals": {"pe": 30.2, "forward_pe": 24.5, "profit_margin": 0.27, "beta": 1.1,
                                                 "dividend_yield": 0.012, "market_cap": 1.8e11, "industry": "Semiconductors"},
            "peers": [{"symbol": "TXN", "forward_pe": 28.0}, {"symbol": "MCHP", "forward_pe": 20.0}, {"symbol": "NXPI", "forward_pe": 18.0}]}
    fu = S.fundamental(None, prof)
    txt = " ".join(x["text"] for x in fu["lines"])
    assert fu["available"] and "Forward P/E 24.5 against a peer median of 20.0" in txt and "27.0%" in txt and "Beta 1.10" in txt
    assert "cached Explore profile (2026-12-01)" in fu["source"] and fu["missing"] == ["growth"]
    assert not S.fundamental(None, None)["available"]


def test_second_source_fills_gaps_but_never_overrides_the_profile():
    full = {"day": "2026-12-01", "fundamentals": {"name": "Analog Devices", "industry": "Semiconductors", "forward_pe": 25.0,
                                                 "market_cap": 1.7e11, "extra": {"eps_growth_ttm_yoy_pct": 12.5}},
            "peers": []}
    comp = {"at": "2026-12-03", "sources": ["FMP company profile", "Finnhub peers and metrics"],
            "industry": "Semiconductor Equipment", "sector": "Technology", "description": "Analog Devices makes chips. More.",
            "city": "Wilmington", "state": "MA", "employees": 24000, "metrics": {"revenue_growth_pct": -3.2, "pe": 60.0},
            "peers": [{"symbol": "TXN", "pe": 35.0, "forward_pe": 30.0}, {"symbol": "MCHP", "pe": None, "forward_pe": 22.0},
                      {"symbol": "NXPI", "pe": 20.0, "forward_pe": 18.0}]}
    m = S.merge_company(full, comp)
    fu = m["fundamentals"]
    assert fu["industry"] == "Semiconductors" and fu["sector"] == "Technology" and fu["pe"] == 60.0
    assert fu["eps_growth_pct"] == 12.5 and fu["revenue_growth_pct"] == -3.2
    f = S.fundamental(None, m)
    txt = " ".join(x["text"] for x in f["lines"])
    assert "Forward P/E 25.0 against a peer median of 22.0 (3 peers: TXN, MCHP, NXPI): dearer" in txt
    assert "revenue -3.2%, earnings per share +12.5%" in txt and "FMP company profile" in f["source"]
    co = S.company("ADI", None, None, None, fu)
    assert co["about"] == "Analog Devices makes chips. More." and co["facts"] == "Based in Wilmington, MA. About 24,000 employees."
    assert S.merge_company(full, None) is full


def test_rule_pack_with_empty_overview_still_gets_profile_fundamentals():
    pack = {"overview": {"pe_ntm": None, "pe_ltm": None, "metrics": {}, "description": None}, "peers": []}
    prof = {"day": "2026-12-03", "fundamentals": {"pe": 11.0}, "peers": [{"symbol": "VLO", "pe": 13.0}, {"symbol": "PSX", "pe": 15.0}]}
    f = S.fundamental(pack, prof)
    assert f["available"] and "Trailing P/E 11.0 against a peer median of 15.0" in f["lines"][0]["text"]
    full = S.fundamental({"overview": {"pe_ntm": 20.0, "source": "FMP"}, "peers": []}, prof)
    assert "Trailing P/E 11.0 against" in full["lines"][0]["text"] and full["source"].startswith("FMP; gaps from")


def test_why_it_should_play_is_specific_to_the_stock():
    def brief(sym, d200, m12, mp, g, fpe):
        scr = {"close": 100.0, "day": "2026-12-01", "sma200": 100 / (1 + d200), "sma50": 100.0, "mom_12_1": m12, "mom_pct": mp,
               "atr14": 2.5, "rsi14": 55, "rsi2": 40}
        pack = {"id": sym, "symbol": sym, "book": "xs_momentum", "as_of": "2026-11-06", "price": 99.0,
                "rec": {"rating": "BUY"}, "plan": {}}
        prof = {"day": "2026-12-01", "fundamentals": {"forward_pe": fpe, "eps_growth_pct": g, "beta": 1.3},
                "peers": [{"symbol": "P1", "forward_pe": 20.0}, {"symbol": "P2", "forward_pe": 22.0}]}
        return S.from_pack(pack, {"status": "open"}, scr, ctx={"profile": prof["fundamentals"], "profile_full": prof})
    a, b = brief("AAA", -0.022, 0.59, 0.86, 12.5, 25.0), brief("BBB", 0.15, 0.31, 0.74, -8.0, 15.0)
    fa, fb = a["rationale"]["fit"], b["rationale"]["fit"]
    assert fa != fb and fa[0].startswith("AAA is up +59.0%") and "slipped 2.2% below" in fa[0]
    assert "leadership is intact" in fb[0]
    assert any("earnings behind it" in x for x in fa) and any("running ahead of the business" in x for x in fb)
    assert any("priced above its peers" in x for x in fa) and any("cheaper than its peers" in x for x in fb)
    assert any("2.5% on a typical day" in x for x in fa)


def test_stressed_market_widens_the_range_only_when_flagged():
    import math
    import random
    rnd = random.Random(4)
    px, p = [], 100.0
    for i in range(700):                      # calm, then a volatile last month
        p *= math.exp(rnd.gauss(0, 0.01 if i < 680 else 0.04))
        px.append(p)
    days = [f"d{i:04d}" for i in range(700)]
    calm = S.scenarios(px, days, "X", 21, stressed=False)
    hot = S.scenarios(px, days, "X", 21, stressed=True)
    unknown = S.scenarios(px, days, "X", 21)
    assert calm["bull"]["price"] == unknown["bull"]["price"] and calm["stress"]["k"] == 1.0
    assert hot["stress"]["on"] and hot["stress"]["k"] > 1.0
    assert hot["bull"]["price"] > calm["bull"]["price"] and hot["bear"]["price"] < calm["bear"]["price"]
    assert hot["base"]["price"] == calm["base"]["price"]          # the median does not move
    assert "not in data" in unknown["stress"]["note"]
    spy = [100 * math.exp(0.0002 * i + (rnd.gauss(0, 0.01 if i < 380 else 0.05))) for i in range(400)]
    assert S.spy_stressed(spy) is True and S.spy_stressed(spy[:100]) is None


def _chain(day="2026-12-03", spread=0.04, cheap=True):
    rows = []
    for exp in ("2026-12-19", "2027-01-15", "2027-02-19"):
        for k in range(80, 125, 5):
            intrinsic = max(0.0, 100 - k)
            tv = (1.5 if cheap else 7.0) * (1.0 if exp != "2026-12-19" else 0.5) * 2.718 ** (-abs(k - 100) / 8)
            mid = intrinsic + tv
            rows.append({"occ": f"X{exp}C{k}", "type": "call", "expiry": exp, "strike": float(k),
                         "bid": round(mid * (1 - spread / 2), 2), "ask": round(mid * (1 + spread / 2), 2), "iv": 0.3, "delta": 0.5})
    return {"day": day, "source": "test", "contracts": rows}


def _scen(bull=120.0, bear=90.0):
    return {"available": True, "start": 100.0, "start_day": "2026-12-01", "horizon": 21,
            "bull": {"price": bull}, "base": {"price": 101.0}, "bear": {"price": bear}}


def test_options_play_picks_a_real_contract_only_when_it_fits():
    one = S.options_play("Buy", _scen(), _chain())
    assert one["available"] and one["structure"] == "long call" and one["expiry"] == "2027-01-15"   # >= hold + a week
    assert one["legs"][0]["strike"] == 100.0 and one["label"].startswith("untested")
    assert one["at_cases"]["bull"] > 2 * one["cost"] and one["at_cases"]["bear"] == -one["cost"]
    spread = S.options_play("Buy", _scen(bull=118.0), _chain(cheap=False))
    assert spread["available"] and spread["structure"] == "call spread" and spread["legs"][1]["strike"] == 120.0
    assert spread["max_gain"] > 1.5 * spread["max_loss"]
    none = S.options_play("Buy", _scen(bull=103.0), _chain(cheap=False))
    assert not none["available"] and "too expensive" in none["text"]
    assert not S.options_play("Buy", _scen(), _chain(spread=0.3))["available"]                 # wide quotes
    assert "stale" in S.options_play("Buy", _scen(), _chain(day="2026-11-20"))["text"]
    assert not S.options_play("Hold", _scen(), _chain())["available"]
    assert "not in data" in S.options_play("Buy", _scen(), None)["text"]


def test_option_symbols_parse():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("options_chains", Path(__file__).resolve().parents[1] / "scripts" / "options_chains.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.parse_occ("AAPL270115C00200000") == {"expiry": "2027-01-15", "type": "call", "strike": 200.0}
    assert m.parse_occ("BRKB270115P00487500")["strike"] == 487.5
    rows = m.contracts({"ADI270115C00380000": {"latestQuote": {"bp": 12.1, "ap": 12.7}, "impliedVolatility": 0.31,
                                               "greeks": {"delta": 0.52}}})
    assert rows[0]["bid"] == 12.1 and rows[0]["iv"] == 0.31 and rows[0]["type"] == "call"
    from datetime import date

    class Fake:   # one page, records the query so the expiry window can be checked
        def get(self, url, params, headers):
            self.params = dict(params)
            return type("R", (), {"status_code": 200, "json": lambda _: {"snapshots": {}}})()
    m.PACE_S = 0
    f = Fake()
    assert m.fetch(f, "SPY", 700.0, {}, date(2026, 12, 7), 0) == ([], 1, None)
    assert f.params["expiration_date_gte"] == "2026-12-07" and f.params["strike_price_lte"] == 875.0
    m.fetch(f, "ADI", 100.0, {}, date(2026, 12, 7))
    assert f.params["expiration_date_gte"] == "2026-12-21" and set(m.ARCHIVE) == {"SPY", "QQQ", "IWM"}


def test_the_horizon_cone_matches_the_main_range_and_labels_untested_horizons():
    import numpy as np
    rng = np.random.default_rng(2)
    px = [float(x) for x in 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.015, 700)))]
    sc = S.scenarios(px, [f"d{i}" for i in range(700)], "AAA", 21, stressed=False)
    c = sc["cone"]
    assert c["available"] and c["horizons"][0] == 5 and c["horizons"][-1] == S.CONE_MAX and c["tested_horizons"] == [5, 21, 63]
    i = c["horizons"].index(21)
    assert (c["bull"][i], c["base"][i], c["bear"][i]) == (sc["bull"]["price"], sc["base"]["price"], sc["bear"]["price"])
    assert all(a >= b >= d for a, b, d in zip(c["bull"], c["base"], c["bear"]))
    st = dict(zip(c["horizons"], c["status"]))
    assert st[5].startswith("tested") and st[21].startswith("tested") and st[63].startswith("tested")
    assert st[30].startswith("untested at exactly 30") and st[126].startswith("untested: longer than the 63")
    assert c["separate"][-1] == 4 and "4 separate" in st[126] and c["span_words"][c["horizons"].index(63)] == "63 sessions, about 3 months"
    wide = S.scenarios(px[:-21] + [px[-22] * (1.06 if j % 2 else 0.95) for j in range(21)], [f"d{i}" for i in range(700)], "AAA", 21, stressed=True)
    k = wide["cone"]["k"]
    assert k > 1 and wide["cone"]["bull"][wide["cone"]["horizons"].index(21)] == wide["bull"]["price"]      # the stress stretch carries over
    short = S.scenarios(px[:150], [f"d{i}" for i in range(150)], "AAA", 21, stressed=False)["cone"]
    assert short["horizons"][-1] == 90                                                                   # a young stock gets a shorter cone


def test_a_range_at_an_untested_horizon_does_not_borrow_the_tested_label():
    import numpy as np
    rng = np.random.default_rng(4)
    px = [float(x) for x in 50 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, 700)))]
    days = [f"d{i}" for i in range(700)]
    at = {h: S.scenarios(px, days, "AAA", h, stressed=False) for h in (5, 7, 21, 63)}
    assert at[21]["tested"] and at[21]["label"] == S.SCEN_LABEL and at[5]["tested"] and "59.9%" in at[5]["label"]
    assert at[63]["tested"] and "55.3%" in at[63]["label"]
    assert at[7]["tested"] is False and at[7]["label"].startswith("untested at exactly 7 sessions") and "not at 7" in at[7]["label"]
    assert "At the horizons that were tested" in at[7]["plain"] and "In testing, about three times in five" in at[21]["plain"]


def test_goals_read_one_three_and_six_months_off_the_cone():
    import math
    from abg.stocks import station as S
    px = [100 * math.exp(0.0004 * i + 0.02 * math.sin(i / 7)) for i in range(700)]
    c = S.cone(px)
    g = S.goals(c)
    assert [x["label"] for x in g] == ["1 month", "3 months", "6 months"] and [x["tested"] for x in g] == [True, True, False]
    for x in g:
        i = c["horizons"].index(x["sessions"])
        assert x["available"] and x["bear"] <= x["base"] <= x["bull"] and x["base"] == c["base"][i]
    short = S.goals(S.cone(px[:150]))
    assert short[-1] == {"label": "6 months", "sessions": 126, "available": False, "tested": False, "status": "not in data"}


def test_quotes_route_needs_a_key_and_caches(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from abg.stocks import routes as R, signals as SG
    calls = []

    def fake(kid, sec, syms, today, feed="iex", client=None):
        calls.append(list(syms))
        return {s: {"price": 101.0, "prev_close": 100.0} for s in syms if s != "ZZZ"}, None
    monkeypatch.setattr(SG, "alpaca_snapshots", fake)
    R._QUOTES.clear()
    desk = SimpleNamespace(s=SimpleNamespace(alpaca_key_id=None, alpaca_secret_key=None))
    monkeypatch.setattr(R, "_desk", lambda request: desk)
    out = asyncio.run(R.quotes(None, "AAPL"))
    assert out["available"] is False and out["quotes"] == {} and not calls
    desk.s = SimpleNamespace(alpaca_key_id="k", alpaca_secret_key="s")
    out = asyncio.run(R.quotes(None, "aapl, ZZZ, bad symbol!, AAPL"))
    assert out["quotes"] == {"AAPL": {"price": 101.0, "prev_close": 100.0, "change": 0.01}} and calls == [["AAPL", "ZZZ"]]
    asyncio.run(R.quotes(None, "AAPL"))
    assert len(calls) == 1                                            # cached for 30 seconds
