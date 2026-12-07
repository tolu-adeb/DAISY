"""DAISY's Discord signal bot: one channel per strategy, made and archived by the bot (Toluwani's yes, Dec 7 2026).

Layout it keeps in the server (guild):
    📈 Stock signals   stock-signals-summary (pinned strategy key, heads-ups, holds, nightly log) + one channel per strategy
    📉 NQ signals      nq-signals-summary + one channel per futures strategy (none until one passes)
    🗄 Signals archive  channels of strategies taken off paper, moved here (history kept, nothing new posts)

A strategy channel carries ORDERS ONLY (entry, close, book changes), each with a plain first line a trade copier can read
("BUY TQQQ @ 92.46 | DAY-NB 1207-1"); the human detail is in the embed below it. A copier route listens to one channel,
so each strategy is its own route.

Which strategies get a channel: live_signals.strategies() (the posting strategies whose paper book is not stopped).
A strategy approved later gets its channel at the next sync; one stopped on the paper tracker moves to the archive.

Token and server id live in .env only (ABG_LIVE_SIGNALS_BOT_TOKEN, ABG_LIVE_SIGNALS_GUILD_ID); the token is never printed
or logged. Permissions it needs: View Channels, Manage Channels, Send Messages, Embed Links, Manage Messages (to pin the
key), Read Message History (permission integer 93200). Channel ids (not secrets) are kept in
<data>/research/live_signals/channels.json. Nothing here places an order. Research, not advice.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

API = "https://discord.com/api/v10"
PERMISSIONS = 93200
CATEGORIES = {"stocks": "📈 Stock signals", "nq": "📉 NQ signals", "archive": "🗄 Signals archive"}
SUMMARY = {"stocks": "stock-signals-summary", "nq": "nq-signals-summary"}


def map_path(data) -> Path:
    from .live_signals import folder
    return folder(data) / "channels.json"


def load_map(data) -> dict:
    p = map_path(data)
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except ValueError:
        return {}


class Bot:
    def __init__(self, token: str, guild: str, client=None):
        import httpx
        self.h = {"Authorization": f"Bot {token}", "Content-Type": "application/json"}
        self.guild = str(guild)
        self.c = client or httpx.Client(timeout=20.0)

    def _r(self, method: str, path: str, body=None) -> tuple[int, object]:
        r = self.c.request(method, API + path, headers=self.h, json=body)
        try:
            j = r.json() if r.content else None
        except ValueError:
            j = None
        return r.status_code, j

    def post(self, channel_id: str, body: dict) -> int:
        body = {k: v for k, v in body.items() if k in ("content", "embeds", "allowed_mentions")}
        return self._r("POST", f"/channels/{channel_id}/messages", body)[0]

    # ------------------------------------------------------------ layout

    def sync(self, data, strategies: dict[str, dict]) -> dict:
        """Make sure categories, summary channels and one channel per active strategy exist; archive the rest.
        Returns the channel map (also written to channels.json). Raises RuntimeError with a status code on failure."""
        code, chans = self._r("GET", f"/guilds/{self.guild}/channels")
        if code != 200 or not isinstance(chans, list):
            raise RuntimeError(f"could not list the server's channels (http {code})")
        by_name = {(c.get("type"), c.get("name")): c for c in chans}
        m = load_map(data)
        m.setdefault("strategies", {})
        cats = {}
        for key, name in CATEGORIES.items():
            if key == "nq" and not any(v["desk"] == "nq" for v in strategies.values()) and (4, name) not in by_name:
                continue                                         # no NQ category until a futures strategy is on paper
            c = by_name.get((4, name)) or self._make({"name": name, "type": 4})
            cats[key] = c["id"]
        m["categories"] = cats
        m.setdefault("summary", {})
        for desk, name in SUMMARY.items():
            if desk not in cats:
                continue
            c = by_name.get((0, name)) or self._make({"name": name, "type": 0, "parent_id": cats[desk],
                                                      "topic": "DAISY signal key, heads-ups, holds and the nightly log. Paper only. Not financial advice."})
            m["summary"][desk] = c["id"]
        live = {}
        for tag, st in strategies.items():
            name = tag.lower()
            c = by_name.get((0, name))
            if c is None:
                c = self._make({"name": name, "type": 0, "parent_id": cats[st["desk"]], "topic": st["about"][:1000]})
            elif str(c.get("parent_id")) != str(cats[st["desk"]]):
                self._move(c["id"], cats[st["desk"]])               # back from the archive
            live[tag] = c["id"]
        for tag, cid in m["strategies"].items():
            if tag not in live and "archive" in cats:
                self._move(cid, cats["archive"])
                m.setdefault("archived", {})[tag] = cid
        m["strategies"] = live
        for tag in live:
            m.get("archived", {}).pop(tag, None)
        self._key(m, strategies)
        map_path(data).write_text(json.dumps(m, indent=1))
        return m

    def _make(self, body: dict) -> dict:
        code, j = self._r("POST", f"/guilds/{self.guild}/channels", body)
        if code not in (200, 201) or not isinstance(j, dict):
            raise RuntimeError(f"could not create channel {body.get('name')} (http {code}; the bot needs Manage Channels)")
        return j

    def _move(self, cid: str, parent: str) -> None:
        code, _ = self._r("PATCH", f"/channels/{cid}", {"parent_id": parent})
        if code != 200:
            raise RuntimeError(f"could not move a channel (http {code})")

    def _key(self, m: dict, strategies: dict) -> None:
        """Post and pin the strategy key in each summary channel when the set of strategies changes."""
        from .live_signals import key_body
        m.setdefault("key", {})
        for desk, cid in m["summary"].items():
            mine = {t: v for t, v in strategies.items() if v["desk"] == desk}
            body = key_body(desk, mine, m["strategies"])
            h = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
            if m["key"].get(desk, {}).get("hash") == h:
                continue
            code, j = self._r("POST", f"/channels/{cid}/messages", body)
            if code in (200, 201) and isinstance(j, dict):
                self._r("PUT", f"/channels/{cid}/pins/{j['id']}")
                old = m["key"].get(desk, {}).get("message")
                if old:
                    self._r("DELETE", f"/channels/{cid}/pins/{old}")
                m["key"][desk] = {"hash": h, "message": j["id"]}
