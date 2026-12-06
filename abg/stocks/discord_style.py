"""One look for every DAISY Discord post (Toluwani's yes, Dec 5 8:27 PM ET: four channels, frequent updates, better
organized). Each post opens with the same header line, its embeds take the kind's colour, and they end with the same
footer and a link to the matching dashboard page.

    📈 DAISY · PICKS — Open board · Mon Dec 7 · 9:00 ET

Channels: picks -> the desk's own channel (stocks_webhook_url); signals -> stocks_signals_webhook_url; paper ->
stocks_paper_webhook_url (unset: the signals channel); ops -> ops_webhook_url. An unset channel falls back to the desk's, so nothing is lost before
the webhooks are added. Addresses live in .env only: they carry a token.
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
KINDS = {
    "picks": ("📈", "PICKS", 0x3FB68B, "#/today"),
    "signals": ("🔔", "SIGNALS", 0xE8A33D, "#/signals"),
    "paper": ("🧪", "PAPER", 0x4E9AF1, "#/lab/paper"),
    "ops": ("🛠", "OPS", 0x8A9BB0, "#/lab/status"),
}
FOOTER = "DAISY · Research, not advice. Paper only: nothing here places a real order."


def when(now: datetime | None = None) -> str:
    n = (now or datetime.now(NY)).astimezone(NY)
    return f"{n:%a %b} {n.day} · {n.hour % 12 or 12}:{n:%M} {'AM' if n.hour < 12 else 'PM'} ET"


def header(kind: str, title: str, now: datetime | None = None, tag: str = "") -> str:
    icon, word, _, _ = KINDS.get(kind, KINDS["ops"])
    tag = (tag or "").strip()
    return (f"{icon} **DAISY · {word}**" + (f" [{tag}]" if tag and tag != "RESEARCH" else "") + f" — {title} · {when(now)}")[:300]


def style(kind: str, embeds: list[dict], dashboard: str | None = None) -> list[dict]:
    """The kind's colour, the shared footer and a dashboard link on each embed (a copy; the input is not changed)."""
    _, _, color, path = KINDS.get(kind, KINDS["ops"])
    url = (dashboard.rstrip("/") + "/" + path) if dashboard else None
    out = []
    for e in embeds:
        e = {**e, "color": color, "footer": {"text": FOOTER}}
        if url and not e.get("url"):
            e["url"] = url
        out.append(e)
    return out


def channel(s, kind: str) -> str | None:
    base = getattr(s, "stocks_webhook_url", None) or getattr(s, "pitch_webhook_url", None) or None
    own = {"picks": None, "signals": getattr(s, "stocks_signals_webhook_url", None),
           "paper": getattr(s, "stocks_paper_webhook_url", None), "ops": getattr(s, "ops_webhook_url", None)}.get(kind)
    if kind == "paper" and not own:                      # before its own channel exists, paper keeps going where it went before
        own = getattr(s, "stocks_signals_webhook_url", None)
    return own or base
