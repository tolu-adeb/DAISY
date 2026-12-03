"""Phase 4: the slow pages are cached until the desk's data moves, and any POST clears the cache."""
import asyncio

from abg.stocks import routes as R


class FakeDB:
    def __init__(self):
        self.n = 0

    def q(self, sql, args=()):
        return [{"n": self.n}]


class FakeDesk:
    def __init__(self, tmp):
        self.dir, self.db, self.live = tmp, FakeDB(), {"last_tick": "a"}
        self._screen = {"at": "1"}

    def screen_meta(self):
        return self._screen

    def watch_meta(self):
        return {}


def test_cache_hits_until_the_data_moves(tmp_path):
    R.cache_clear()
    d = FakeDesk(tmp_path)
    calls = []

    async def build():
        calls.append(1)
        return {"n": len(calls)}
    run = lambda key="x", **k: asyncio.run(R._cached(d, key, build, **k))  # noqa: E731
    assert run() == {"n": 1} and run() == {"n": 1}
    d.db.n = 1                                   # a pitch was added
    assert run() == {"n": 2}
    d._screen = {"at": "2"}                      # a new screen
    assert run() == {"n": 3}
    (tmp_path / "today.json").write_text("{}")   # a pass wrote today.json
    assert run() == {"n": 4}
    assert run("y", live=True) == {"n": 5} and run("y", live=True) == {"n": 5}
    d.live = {"last_tick": "b"}                  # the live layer ticked: only the live-keyed page rebuilds
    assert run("y", live=True) == {"n": 6} and run() == {"n": 4}
    R.cache_clear()
    assert run() == {"n": 7}


def test_cache_is_per_desk(tmp_path):
    R.cache_clear()
    a, b = FakeDesk(tmp_path / "a"), FakeDesk(tmp_path / "b")

    async def mk(v):
        return v
    assert asyncio.run(R._cached(a, "k", lambda: mk("a"))) == "a"
    assert asyncio.run(R._cached(b, "k", lambda: mk("b"))) == "b"
