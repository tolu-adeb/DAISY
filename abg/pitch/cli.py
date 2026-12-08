"""``abg pitch ...`` - the pitch desk by hand (the monitor runs the weekly batch when ABG_PITCH_ENABLED=true).

    abg pitch screen [--top 15]     rank the universe on the factor screen
    abg pitch make SYMBOL [--ai]    write a memo (saved to <data_dir>/pitch/memos; never posts)
    abg pitch list                  every pitch with its scorecard vs SPY
    abg pitch score                 mark every pitch against SPY now
    abg pitch deck SYMBOL|ID        the AIBG 5-slide deck for the stock desk's latest pitch on SYMBOL
    abg pitch challenge [--last 5]  AI challenge on the newest saved pitches (pilot, untested; API key)
"""
from __future__ import annotations

import asyncio

import typer
from rich.console import Console
from rich.table import Table

pitch_app = typer.Typer(help="Pitch desk: factor screen, valuation, memos with sources, scorecard vs SPY.",
                        no_args_is_help=True)
console = Console()


def _run(fn):
    from abg.config import Settings
    from abg.engine import AnalysisEngine
    from abg.pitch.desk import PitchDesk

    async def go():
        s = Settings()
        async with AnalysisEngine(s) as eng:
            return await fn(PitchDesk(s, eng))
    return asyncio.run(go())


def _pct(x):
    return "-" if x is None else f"{x * 100:+.1f}%"


@pitch_app.command("screen")
def screen(top: int = typer.Option(15, "--top")):
    """Rank the universe on momentum, value, quality, growth and low volatility."""
    r = _run(lambda d: d.screen())
    t = Table(title=f"Pitch screen - {r['n']} names ({len(r['missing'])} without data)")
    for c in ("#", "symbol", "name", "composite", "momentum", "earn. yield", "margin", "growth"):
        t.add_column(c)
    for row in r["rows"][:top]:
        raw = row["raw"]
        t.add_row(str(row["rank"]), row["symbol"], (row.get("name") or "")[:28],
                  "-" if row["composite"] is None else f"{row['composite']:+.2f}", _pct(raw.get("momentum")),
                  _pct(raw.get("value")), _pct(raw.get("quality")), _pct(raw.get("growth")))
    console.print(t)


@pitch_app.command("make")
def make(symbol: str, ai: bool = typer.Option(False, "--ai/--no-ai", help="Claude write-up (API key; tokens).")):
    """Write a memo for SYMBOL (saved; never posted from the CLI)."""
    r = _run(lambda d: d.make(symbol, post=False, ai=ai))
    console.print(r["memo"])


@pitch_app.command("deck")
def deck(key: str = typer.Argument(..., help="ticker (newest pitch) or a pitch id like 2026-11-06-trend_pullback-NVDA"),
         out: str = typer.Option(None, "--out", help="where to save the .pptx (default: next to the memo)")):
    """Fill the AIBG pitch template from a stock-desk pitch (numbers and charts from its saved pack)."""
    from pathlib import Path
    from abg.config import Settings
    from abg.stocks.desk import StockDesk
    s = Settings()
    d = StockDesk(s, engine=None)
    try:
        path = d.deck(key, Path(out) if out else None)
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    finally:
        d.store.close()
    console.print(f"Deck saved: {path}")


@pitch_app.command("list")
def list_():
    """Every pitch with its scorecard vs SPY."""
    from abg.config import Settings
    from abg.pitch.desk import PitchDesk
    sc = PitchDesk(Settings(), None).scorecard()
    t = Table(title="Pitches")
    for c in ("id", "verdict", "price", "fair value", "return", "vs SPY"):
        t.add_column(c)
    for p in sc["pitches"]:
        t.add_row(p["id"], p["verdict"], f"{p['price']:.2f}", "-" if not p["fair_value"] else f"{p['fair_value']:.2f}",
                  _pct(p["return"]), _pct(p["excess"]))
    console.print(t)


@pitch_app.command("score")
def score():
    """Mark every pitch against SPY now."""
    sc = _run(lambda d: d.score())
    a = sc["all"]
    beat = "-" if a["beat_spy"] is None else f"{a['beat_spy']:.0%}"
    console.print(f"{a['n']} pitches, {a['marked']} marked, avg vs SPY {_pct(a['avg_excess'])}, beat SPY {beat}")


@pitch_app.command("challenge")
def challenge(last: int = typer.Option(5, "--last", help="how many of the newest pitches"),
              redo: bool = typer.Option(False, "--redo", help="also redo pitches that already have one")):
    """AI devil's advocate on saved pitches (pilot, untested). Prints counts only, never the key."""
    async def go(d):
        ps = sorted(d.pitches(), key=lambda p: p.get("made_at", ""), reverse=True)[: max(0, last)]
        done = []
        for p in ps:
            if d.challenge_get(p["id"]) and not redo:
                continue
            c = await d.challenge(p["id"])
            done.append((p["id"], len(c["fields"]), len(c["rejected"]), c.get("error")))
        return done
    for pid, kept, rej, err in _run(go):
        console.print(f"{pid}: {kept} fields kept, {rej} refused" + (f", error {err}" if err else ""))
