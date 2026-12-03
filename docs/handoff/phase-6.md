# Phase 6 handoff: research bot, tester bot, trackers (in progress, Dec 3 2026, 4:00 PM ET)

## What changed (branch next)
- 6.1 data probe (`scripts/intraday_probe.py`). Alpaca paper keys are in the test `.env` (ABG_BROKER unset). Alpaca SIP
  1-min history since 2016 (latest 15 min held back), snapshots live; Twelve Data 800/day used up by 11 AM (check what burns it).
- `docs/28-trading-bots.md`: design, data table, tester, card, trackers, gates, load, build order.
- `abg/research_bot/`: tester (walk-forward, baselines, deflated Sharpe, 8 pass bars fixed in code), paper fills, mix,
  tracker (versioned SQLite in `<data>/research_bot/`), layered card, ORB family, 12-1 momentum adapter, 5-min backfill.
- API `/api/research-bot/*` (writes admin-only); pages `#/bots`, `#/bot/<kind>/<id>/<ver>`, linked from Strategy.
- Station range calibration (docs/27 R8) passed 4 of 4 (58.7% inside over 184,536 cases); R8b, widening the range in
  stress, passed 4 of 4 and is on the test site with Toluwani's yes (ee0c3d8).
- Company fill and the 20-name minute backfill are done; the 60-name backfill for batch 2 started Dec 3, 3:46 PM ET.
- Tests at the F3 commit: 565 pass, 8 skipped, 2 fail and both predate this phase (test_research_day morning catchup; test_swing needs `mnq`).

## Added Dec 3 afternoon (docs/28 sections 9 and 10, docs/29)
- ORB on real data: 2 of 8 bars, -0.028R after costs over 11,941 trades. It stays research.
- Test pitch (`#/testpitch`, `abg/stocks/sandbox.py`) and Signals log (`#/signals`, `abg/stocks/signals.py`): buys go to
  the paper tracker (`signals_log`); Discord off (ABG_STOCKS_POST_SIGNALS).
- Portfolio mode: open holdings tag themselves in Signals (switch on the page, on by default); tags live in the data dir.
- ML shadow: `scripts/ml_shadow.py` also writes `model.joblib`, `xsec.json`, `history.json`; any name outside the S&P core
  is scored on demand and flagged out of sample. ML page `#/ml`. Not scheduled: run by hand (`--history` rebuilds history).
- Options chains: each fetch keeps a gzipped copy per day (`<data>/stocks/options/history/`).
- Edge search (docs/29): pre-registered batches, every trial in a ledger, holdout from 2025-07-01 never read.
  Batch 1 (14 trials): nothing passes; best `orb_quality_retest` 5 of 8, +0.052R, t 1.57 on 560 trades.
  Batch 2 registered (`fed3b68e2c20c3d9`, 6 trials): the same three rules on 60 unseen names and the old names before 2020.
- Leverage overlay on SPY, v1 and v2 (4 trials): both fail 1 of 4. No third overlay here.
- ETF trend book (`scripts/trend_book_test.py`, 2 trials): both arms fail (Sharpe 0.30 long-short, 0.49 long-flat with
  correlation 0.34); both decayed in the second half. No holdout run.
- Mix of books (`scripts/book_mix.py`, 4 trials, a diagnostic with a block-bootstrap Monte Carlo): registered
  (`5a62111046e279b2`), runs once after the live pass. 71 trials counted in all.
- Live look (docs/28 section 11): tagged names' levels against Alpaca `iex` snapshots every 15 min; logs only, the close
  still decides; off until switched on the Signals page. `scripts/edgar_facts.py` fetches SEC company facts.

## Standing goal (Toluwani, Dec 3)
Terminal-wide Sharpe of at least 1.2, out of sample, after costs, every trial counted; then keep improving. The fund
is tax exempt. The phased plan is in the project files (`research/sharpe-plan/plan.md`): about 5 to 6 books near 0.6.

## Approved Dec 3, 3:48 PM ET (applied on next and the test site only)
- F3: `regime.vol_high_pct: 1.01` in configs/stocks.yaml (risk-off = under the 200-day only). Live keeps 0.80 until the ship.
- Carried-over SELL/TRIM rows leave the scorecard (payload key `dropped`); they stay in the pitch book.
- Near-trigger ideas stay in Present mode, labelled untested as a call (no code change).
- After Sunday, with the ship: `ABG_LOG_LEVEL=INFO` on live and the live deploy of the bug fixes.

## Next steps
Order agreed with Toluwani, Dec 3:
1. Tonight and Friday: `scripts/book_mix.py run` and `-m abg.research_bot.search run 2` (the last ORB batch) after 5:05 PM
   ET; `scripts/edgar_facts.py`; record each in docs/29. Holdout only for an 8 of 8 variant.
2. Before Sunday: no new edges. Lock the demo (Present mode, Thesis Station, ML page, scorecard, labels); Checkpoint 6.
3. After Sunday: the composite score on EDGAR data (long-only and market-neutral), then one registered batch (F4, forced
   exit on a regime flip, weekly momentum, entries and stops on live prices). Automate the server jobs. Combine books
   only once 2 or 3 pass alone.

## Phase 7 plan additions (Toluwani's yes, Dec 3)
Weekly strategy lab (one registered family a week, lab table on #/bots, running trial count); a "Waiting on your
approval" list with Approve / Deny, evidence and a log; odin.trading ideas ("Needs you" list, results in R, gate rail).

## Waiting for Toluwani's yes
F4 (after its walk-forward); LLM rephrase; the Alpha Vantage options month (after Sunday).

## Open problems
- 12-1 momentum paper fills do not model the rule-exit signal yet (time/stop/target only).
- Shorts, options and futures stay untested. A portfolio tag with no linked pitch has no stop until someone sets one.
- The shadow model and the option-chain archive have no schedule.
Last commit: see `git log -1` on next. Next: Phase 7 (`7-ship.md`) in this thread.
