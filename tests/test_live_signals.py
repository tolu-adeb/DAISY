"""Live signal posts: switches, kill switch, stale guard, the noise_lev_long watcher's lifecycle and the scorecard."""
import datetime as dt
from types import SimpleNamespace

from abg.research_bot import live_signals as LS
from abg.research_bot import noise_live as NL

NY = LS.NY
URL = "https://discord.invalid/api/webhooks/0/not-a-real-token"


def _s(**kw):
    base = dict(live_signals_stocks=True, live_signals_stocks_webhook_url=URL, live_signals_nq=False,
                live_signals_nq_webhook_url=None, live_signals_stale_sec=120, stocks_tag="TEST SITE")
    return SimpleNamespace(**{**base, **kw})


def _times():
    t = dt.datetime(2026, 1, 1, 9, 30)
    return [(t + dt.timedelta(minutes=5 * i)).strftime("%H:%M") for i in range(78)]


def _hist_days(n=20):
    d, out = dt.date(2026, 11, 3), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


class Feed:
    """History: each day opens at 100 and drifts to 100.5 (|move| 0.5% at every check after the first bars)."""
    def __init__(self, today, path):
        self.today, self.path, self.now_hm = today, path, "09:30"

    def bars5(self, syms, start, end):
        out = {}
        for s_ in syms:
            rows = []
            if start != end:
                for i, d in enumerate(_hist_days()):
                    for k, hm in enumerate(_times()):
                        c = 100 + 0.5 * min(k, 6) / 6 + (0.01 * (i % 3))
                        rows.append((f"{d} {hm}", c, c + .05, c - .05, c, 1000))
            else:
                for hm in _times():
                    end_hm = (dt.datetime.strptime(hm, "%H:%M") + dt.timedelta(minutes=5)).strftime("%H:%M")
                    if end_hm > self.now_hm:
                        break
                    c = self.path(s_, hm)
                    rows.append((f"{self.today} {hm}", c, c + .05, c - .05, c, 1000))
            out[s_] = rows
        return out, None

    def latest(self, syms):
        t = dt.datetime.fromisoformat(f"{self.today}T{self.now_hm}").replace(tzinfo=NY)
        px = {"SPY": 100.0, "QQQ": self.path("QQQ", self.now_hm), "UPRO": 50.0, "TQQQ": 50.0 * (1 + 3 * (self.path("QQQ", self.now_hm) / 100 - 1))}
        return {k: (v, t) for k, v in px.items() if k in syms}, None


def _path(sym, hm):
    if sym != "QQQ":
        return 100.0
    if hm < "09:45":
        return 100.2
    if hm < "09:50":
        return 100.85         # within a quarter band width of the 10:00 band (~100.93): heads-up
    if hm < "10:25":
        return 101.5          # above the band (~100.5) at the 10:00 check
    if hm < "10:55":
        return 101.8          # still above at 10:30
    return 100.1              # back under at 11:00


def test_lifecycle_open_update_close_and_log(tmp_path):
    today = "2026-12-07"
    posts = []
    feed = Feed(today, _path)
    w = NL.Watcher(_s(), tmp_path, feed, post=lambda url, body: posts.append(body) or 204)
    for hm in ("09:48", "10:01", "10:31", "11:01", "16:00", "16:06"):
        feed.now_hm = hm
        w.tick(dt.datetime.fromisoformat(f"{today}T{hm}").replace(tzinfo=NY))
    heads = [p["content"] + " " + str(p["embeds"][0].get("author", {}).get("name", "")) for p in posts]
    orders = [p["content"] for p in posts if p["content"].startswith(("BUY ", "CLOSE "))]
    assert orders[0].startswith("BUY TQQQ @ ") and orders[0].endswith("| DAY-NB 1207-QQQ-1") and orders[1].startswith("CLOSE TQQQ @ ")
    assert any("HEADS-UP" in h for h in heads)
    assert any("SIGNAL · LONG" in h for h in heads) and any("UPDATE" in h for h in heads) and any("CLOSED" in h for h in heads)
    assert any("SIGNAL LOG" in h for h in heads)
    tr = LS.trades(tmp_path)
    assert len(tr) == 1 and tr[0]["symbol"] == "TQQQ" and tr[0]["r"] < 0      # bought 101.5 area, out at 100.1
    assert URL not in (tmp_path / "research" / "live_signals" / "posts.jsonl").read_text()
    assert all("not financial advice" in p["embeds"][0]["footer"]["text"] for p in posts)


def test_switch_kill_and_stale_guard(tmp_path):
    body = LS.message("test", "x", [], desk="Stocks desk", now=dt.datetime.now(NY))
    sent = []
    post = lambda url, b: sent.append(b) or 204                                  # noqa: E731
    assert LS.send(_s(live_signals_stocks=False), tmp_path, "stocks", body, post=post).startswith("off")
    assert LS.send(_s(), tmp_path, "nq", body, post=post).startswith("off")
    LS.set_kill(tmp_path, True, why="test")
    assert LS.send(_s(), tmp_path, "stocks", body, post=post).startswith("muted")
    LS.set_kill(tmp_path, False)
    assert LS.send(_s(), tmp_path, "stocks", body, bar_age_s=500, post=post).startswith("stale")
    assert LS.send(_s(), tmp_path, "stocks", body, post=post) == "posted" and len(sent) == 1
    (tmp_path / "research" / "paper").mkdir(parents=True)
    (tmp_path / "research" / "paper" / "ALPACA_STOP").write_text("{}")
    assert LS.send(_s(), tmp_path, "stocks", body, post=post).startswith("muted")
    assert LS.FUTURES_ON_PAPER == {}                                            # NQ waits for a pass (his card, Dec 7)


def test_scorecard_numbers():
    rows = [{"day": "d1", "r": 2.0}, {"day": "d1", "r": -1.0}, {"day": "d2", "r": -1.5}, {"day": "d2", "r": 0.05}]
    c = LS.scorecard(rows, "d2")
    a = c["all"]
    assert (a["n"], a["wins"], a["losses"], a["be"]) == (4, 1, 2, 1)
    assert a["total_r"] == -0.45 and a["pf"] == round(2.05 / 2.5, 2) and a["worst_run_r"] == -2.5
    assert c["today"]["n"] == 2


def test_daily_books_post_only_todays_orders(tmp_path):
    res = {"tlt_month_end": {"orders": [{"day": "2026-12-04", "for_session": "2026-12-07", "symbol": "TLT", "side": "buy", "shares": 10.0, "price": 90.0}],
                             "equity": 101000.0, "total_return": 0.01, "track_from": "2026-11-01"},
           "rebal_flow_ls": {"orders": [{"day": "2026-12-03", "symbol": "SPY", "side": "sell", "shares": 1.0, "price": 600.0}],
                             "equity": 99000.0, "total_return": -0.01, "track_from": "2026-11-01"}}
    sent = []
    out = LS.post_daily_books(_s(), tmp_path, res, "2026-12-04", post=lambda u, b: sent.append(b) or 204)
    assert out == {"tlt_month_end": "posted", "rebal_flow_ls": "no order"} and "BUY 10 TLT" in str(sent[0])



def test_stock_book_changes_post_once(tmp_path):
    import json
    pf = tmp_path / "paper"
    pf.mkdir()
    (pf / "decided_blend_v25a_2026-12-08.json").write_text(json.dumps({"decided_on_close": "2026-12-04", "trade_close": "2026-12-07",
        "for_session": "2026-12-08", "weights": {"SPY": 0.9, "ZZAA": -0.02, "ZZBB": -0.02}}))
    (pf / "decided_blend_v25a_2026-12-09.json").write_text(json.dumps({"decided_on_close": "2026-12-07", "trade_close": "2026-12-08",
        "for_session": "2026-12-09", "weights": {"SPY": 0.95, "ZZAA": -0.021, "ZZCC": -0.03}}))
    sent = []
    post = lambda u, b: sent.append(b) or 204                                   # noqa: E731
    assert LS.post_weight_changes(_s(), tmp_path, "blend_v25a", pf, post=post) == "posted"
    assert LS.post_weight_changes(_s(), tmp_path, "blend_v25a", pf, post=post) == "already posted" and len(sent) == 1
    txt = sent[0]["embeds"][0]["fields"][0]["value"]
    assert "ADD SPY: +90.0% to +95.0%" in txt and "SHORT ZZCC: new, -3.0%" in txt and "COVER ZZBB" in txt and "ZZAA" not in txt



class FakeDiscord:
    """Records bot REST calls; channels live in a list like Discord's."""
    def __init__(self):
        self.chans, self.calls, self.n = [], [], 100

    def request(self, method, url, headers=None, json=None):
        self.calls.append((method, url.split("/api/v10")[1], json))
        path = url.split("/api/v10")[1]
        if method == "GET":
            return _Resp(200, list(self.chans))
        if method == "POST" and path.endswith("/channels"):
            self.n += 1
            c = {"id": str(self.n), **json}
            self.chans.append(c)
            return _Resp(201, c)
        if method == "PATCH":
            cid = path.split("/")[-1]
            for c in self.chans:
                if c["id"] == cid:
                    c.update(json)
            return _Resp(200, {})
        if method == "POST":
            self.n += 1
            return _Resp(200, {"id": str(self.n)})
        return _Resp(204, None)


class _Resp:
    def __init__(self, code, j):
        import json as J
        self.status_code, self._j = code, j
        self.content = J.dumps(j).encode() if j is not None else b""

    def json(self):
        return self._j


def test_bot_makes_channels_routes_orders_and_archives(tmp_path):
    import json
    s = _s(live_signals_stocks_webhook_url=None, live_signals_bot_token="x" * 10, live_signals_guild_id="1")
    fd = FakeDiscord()
    r = LS.sync_channels(s, tmp_path, force=True, client=fd)
    assert r["bot"] == "synced" and r["strategies"] == ["DAY-4E", "DAY-LS", "DAY-NB", "ETF-BOOKS", "SWING-V25A"]
    names = {c["name"]: c for c in fd.chans}
    assert "📈 Stock signals" in names and "📉 NQ signals" not in names and "stock-signals-summary" in names and "day-nb" in names and "day-ls" in names and "day-4e" in names
    assert any(m == "PUT" and "/pins/" in p for m, p, _ in fd.calls)                       # key pinned
    m = json.loads((tmp_path / "research" / "live_signals" / "channels.json").read_text())
    got = []
    post = lambda target, b: got.append(target) or 200                                     # noqa: E731
    body = LS.message("long", "x", [], desk="Day desk", now=dt.datetime.now(NY), strategy="DAY-NB", copier="BUY TQQQ @ 1 | DAY-NB 1")
    assert LS.send(s, tmp_path, "stocks", body, post=post, strategy="DAY-NB", order=True) == "posted"
    assert LS.send(s, tmp_path, "stocks", body, post=post, strategy="DAY-NB", order=False) == "posted"
    assert got == [f"bot:{m['strategies']['DAY-NB']}", f"bot:{m['summary']['stocks']}"]
    (tmp_path / "research" / "paper").mkdir(parents=True, exist_ok=True)                 # stop blend_v25a on the paper tracker
    (tmp_path / "research" / "paper" / "paper_stops.jsonl").write_text(json.dumps({"book": "blend_v25a", "action": "stop", "at": "x"}) + "\n")
    r = LS.sync_channels(s, tmp_path, client=fd)
    assert r["bot"] == "synced" and "SWING-V25A" in r["archived"]
    arch = next(c for c in fd.chans if c["name"] == "🗄 Signals archive")
    assert next(c for c in fd.chans if c["name"] == "swing-v25a")["parent_id"] == arch["id"]
    assert "x" * 10 not in (tmp_path / "research" / "live_signals" / "posts.jsonl").read_text()
