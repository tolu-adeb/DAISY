"""Day desk context line: bands, squeeze and levels are computed right and never feed a rule."""
import datetime as dt

from abg.research_bot import day_context as DC


def _bars(closes, rng=0.1):
    t = dt.datetime(2026, 1, 1, 9, 30)
    return {(t + dt.timedelta(minutes=5 * i)).strftime("%H:%M"): (c, c + rng, c - rng, c, 1000.0) for i, c in enumerate(closes)}


def test_bands_squeeze_and_levels():
    flat = _bars([100.0 + 0.01 * (i % 2) for i in range(30)], rng=0.5)        # tiny closes, wide ranges: bands inside Keltner
    key = max(flat)
    c = DC.context(flat, key, {"prev_high": 101.0, "prev_low": 98.0, "prev_close": 99.5}, vwap=100.2)
    assert c["squeeze"].startswith("on") and "inside the Bollinger Bands" in c["text"] and c["label"] == "context, not a signal"
    assert c["above"]["name"] == "VWAP" and c["below"]["name"] in ("round 100", "yesterday's close", "opening-range low")
    jump = _bars([100.0 + 0.01 * (i % 2) for i in range(27)] + [101.0, 102.5, 104.0], rng=0.1)
    c2 = DC.context(jump, max(jump), {"prev_high": 101.0, "prev_low": 98.0, "prev_close": 99.5})
    assert "above the upper Bollinger Band" in c2["text"] and not c2["squeeze"].startswith("on")
    assert c2["above"]["name"] == "round 105" and c2["below"]["level"] < 104.0
    early = DC.context(_bars([100.0] * 5), "09:50")
    assert "bands need 21 bars" in early["text"] and DC.context({}, "10:00")["text"] == "not in data"


def test_context_reaches_the_post_and_changes_no_trade(tmp_path):
    from abg.research_bot import live_signals as LS
    from abg.research_bot import noise_live as NL
    from test_live_signals import Feed, _path, _s
    runs = []
    for with_ctx in (True, False):
        d = tmp_path / str(with_ctx)
        posts, feed, today = [], Feed("2026-12-07", _path), "2026-12-07"
        real = DC.context
        if not with_ctx:
            DC.context = lambda *a, **k: {"text": ""}
        try:
            w = NL.Watcher(_s(), d, feed, post=lambda url, body: posts.append(body) or 204)
            for hm in ("09:48", "10:01", "10:31", "11:01", "16:00"):
                feed.now_hm = hm
                w.tick(dt.datetime.fromisoformat(f"{today}T{hm}").replace(tzinfo=LS.NY))
        finally:
            DC.context = real
        runs.append(([p["content"] for p in posts if p["content"].startswith(("BUY ", "CLOSE "))], LS.trades(d), posts))
    assert runs[0][0] == runs[1][0] and [t["r"] for t in runs[0][1]] == [t["r"] for t in runs[1][1]]
    names = [f["name"] for p in runs[0][2] for f in p["embeds"][0].get("fields", [])]
    assert any("context, not a signal" in n for n in names)
    assert not any("context" in f["name"] for p in runs[1][2] for f in p["embeds"][0].get("fields", []))
