# Phase 2 handoff: why nothing has reached Rank 1 or 2 (Dec 2 2026, ~23:00 ET)

## What changed
- `docs/24-why-no-signals.md`: the fund-readable answer, six causes with evidence, what would change it.
- `scripts/why_no_signals.py`: read-only probe. It replays the books like the daily pass and prints regime and flags
  by session, the month-end flag, replay vs pitch book, trigger convictions and eligibility. It refuses the live data dir.
  Run: `cd ~/abg-next && .venv/bin/python scripts/why_no_signals.py` (peak 1.18 GB, 44 s on the test copy).
- No rule, threshold or payload changed. Test site deployed at 8d5f961.

## Numbers that matter later (Dec 1 close)
- Regime risk-off since Nov 5 (18 sessions). Cause: SPY 20-day vol 32.2% vs 80th-pct level 15.8% (rank 0.996);
  SPY is 1.02% above its 200-day ($739.05 vs $731.59). Risk-off earliest clears about Dec 21 (flat) / Dec 22 (+/-0.7% days),
  projected by extending SPY forward: untested.
- Crisis since Nov 19 (stress 0.556; peak 0.778 Nov 20); stress 0.222 since Nov 30 (vol_spike, correlation_spike).
  Min stay 10 sessions; Dec 1 = session 7; earliest clear Dec 4 close. The vol_spike flag duplicates the regime vol test.
- 9 buy triggers since Nov 3 (28 ledger rows, duplicates from repeat passes), all Low (3 to 42). Medium needs 45.
- market_bar true on all 30 sessions; ~1,920 names in the panel daily. Eligibility: 1,892 of 5,537 (not binding).
- Next month end for 12-1 momentum and ETF rotation: Dec 31.

## Bugs found (not fixed; each changes what is pitched, so each needs a yes)
1. `abg/tradebook/stocks/data.py:last_trading_day_of_month` flags the last panel row as month end (Dec 1 = True).
   Live monthly books act daily; 82 dual/xs pitch rows sit on non-month-end days (Nov 6-20) that the replay doesn't have.
   Back-tests skip the last day, so tested results are unaffected. Fix: flag month end by calendar (next session in a new month).
2. Nov 30 (a real month end): the replay sells 22 xs names and rotates dual into XLP; the pitch book has XLE/XLV BUYs, no sells.
3. SPY stale on Dec 2 (fetched 11:56 ET): the pass ran on Dec 1, and the Dec 2 close is lost as a signal day; the SPY
   crisis-alpha pitch will be measured from an open that happened before it was filed. Earlier 5 rule pitches were fine.
4. Watchlist ignores the regime: it shows trend/MR names "one step away" while those rules stand down.

## Decisions waiting for Toluwani
- Fix bug 1 (and replay the last 20 sessions before and after) in Phase 3 or 4?
- Fix bug 3 (refresh the benchmark after the close; refuse the pass if SPY lacks the market bar's session)?
- Carried over from Phase 1: take migrated SELL/TRIM rows out of the scorecard; INFO logging on live.

## Open problems
- Cause of bug 2 is not proven (likely: exits only recorded for pitched names, plus the replay start moving between passes).
- Strategy page shows base weights as "in use" in risk-off and crisis.

Last commit: see `git log -1 next` (this file).
