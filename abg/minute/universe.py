"""Ticker universes shared by the minute-bar and quote fetch scripts."""
from __future__ import annotations

import argparse
import logging
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

CORE_ETFS = ["SPY", "QQQ", "IWM", "DIA", "MDY", "XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV",
             "XLY", "GLD", "TLT", "IEF", "HYG", "EEM", "EFA", "VTI", "SMH", "XBI", "KRE", "IYR"]


def build_universe(args) -> tuple[set[str] | None, list[tuple[str, str]]]:
    """Ticker set to keep (None = everything) and the S&P rename pairs, for the QA note."""
    tickers: set[str] = set()
    renames: list[tuple[str, str]] = []
    if args.tickers:
        tickers |= {t.strip() for t in args.tickers.split(",") if t.strip()}
    if args.tickers_file:
        tickers |= {ln.split("#")[0].strip() for ln in Path(args.tickers_file).read_text().splitlines()}
    if args.universe in ("sp500-history", "sp500-current"):
        from abg.stocks.index_sources import RENAMES, SP500_HISTORY_URL, norm, parse_history
        with urllib.request.urlopen(SP500_HISTORY_URL, timeout=90) as r:
            hist = parse_history(r.read().decode("utf-8", "replace"))
        if args.universe == "sp500-current":
            tickers |= set(hist.current)
        else:
            tickers |= set(hist.stints)
            # pull the pre-rename symbols too: the source may file old years under them
            tickers |= {old for old, _ in hist.renamed}
        renames = [(norm(a), norm(b)) for a, b in RENAMES]
        log.info("S&P 500 %s: %d tickers (snapshot %s)", args.universe, len(tickers), hist.as_of)
    if args.universe == "all":
        return None, renames
    if args.universe != "none" and args.universe not in ("sp500-history", "sp500-current"):
        raise SystemExit(f"unknown --universe {args.universe}")
    if args.etfs:
        tickers |= set(CORE_ETFS)
    tickers = {t.upper().replace(".", "-") for t in tickers if t}
    if not tickers:
        raise SystemExit("no tickers: give --tickers, --tickers-file or --universe")
    return tickers, renames


def add_universe_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--tickers", help="comma list, e.g. AAPL,MSFT,SPY")
    ap.add_argument("--tickers-file", help="one ticker per line (# comments ok)")
    ap.add_argument("--universe", default="none", help="none | sp500-current | sp500-history | all")
    ap.add_argument("--no-etfs", dest="etfs", action="store_false", help="don't add the core ETF list")

