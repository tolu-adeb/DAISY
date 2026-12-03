# Phase 3 handoff: strategy audit (Dec 3 2026)

## What changed
- `docs/25-strategy-audit.md`: the fund-readable audit (each book, the checks, the market filter, the fixes table, bugs fixed).
- `docs/handoff/phase-3-backtests.md`: every back-test number, run once. Don't re-run; reprint with
  `cd ~/abg-next && .venv/bin/python scripts/strategy_audit.py --print` (reads ~/phase3_audit.json on the server).
- `scripts/strategy_audit.py` (308e30b): the audit. A full run takes 79 min on the test copy. Never run it during the
  live pass (16:20 to 17:05 ET, 06:30).
- Bug fixes with tests (e22a492, c37d19d): month end on every day; benchmark refreshed before the daily pass
  (`last_daily.calendar`, a new key); REBALANCE rated by its change. On next and the test site only, not live.
- No rule, threshold or weight changed.

## Headline numbers
- System 10 y: 2.55% CAGR, Sharpe 0.31, DD -18.3% (SPY 14.76% / 0.85 / -33.7%). WF OOS 0.91% / 0.15.
- Swing IS +0.0265R (t 2.31), OOS -0.0072R. Trend pullback no edge; mean reversion decayed (last 2 y -0.0178R).
- Filter: risk-off 13.3% + crisis 14.6% of days since 2016.
- F1, F2 (half size) rejected: worse WF OOS. F3 (no vol leg) WF OOS 1.97% / 0.27: cautious yes, test site only.
- F4 (crisis off / shorter stay): only the full-period ablation exists (3.97% / 0.45 / -14.4%), with no WF yet.

## Tests
- New: test_month_end (5), test_fresh_calendar (3), test_rebalance_rating (7). Adjusted:
  test_pitchbook next-session test (it relied on the every-day month end).
- Full suite: 462 passed, 8 skipped. 2 failures were there before this phase: test_research_day morning catch-up,
  and test_swing readonly takeover (missing module mnq).

## Decisions waiting for Toluwani
- F3: apply on the test site? (Live only after Sunday, and only with a yes.)
- F4: run its walk-forward (about 20 min)?
- Carried over: drop migrated SELL/TRIM rows from the scorecard; INFO logging on live; deploy bug fixes to live after Sunday.

## Open problems
- Survivorship: past S&P members are missing from the panel. The small-cap side of the live universe (about 1,977 names) is untested.
- The watchlist ignores the regime (Phase 2 bug 4). Left for Phase 4.
- The two failing tests above.

Next file: 4-bugs-ux-speed.md. Last commit: see `git log -1 next`.
