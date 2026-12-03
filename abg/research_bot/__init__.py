"""Research bot, tester bot and trackers (Phase 6 scaffold; docs/28-trading-bots.md).

Research, not a signal: nothing here posts anywhere, talks to a broker or touches the live pitch book.
  families/   written hypothesis families (one day, one swing) that turn bars into signals
  costs       spread, slippage and latency assumptions
  paper       the paper tracker's fills: ideal (the signal's own price) and realistic (late, with costs)
  tester      walk-forward, baselines, multiple-testing correction, projections and the gate rail
  mix         a combination of strategies is itself a strategy
  tracker     SQLite tables: strategy, mix, signal, paper_fill, live_trade (versioned)
  side        paper against live, side by side
  report      the layered strategy card
"""
