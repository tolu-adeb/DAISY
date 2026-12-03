# Phase 6 handoff: research bot, tester bot, trackers (in progress, Dec 3 2026, 3:50 PM ET)

## What changed (branch next)
- 6.1 data probe (`scripts/intraday_probe.py`). Alpaca paper keys are now in the test `.env` (ABG_ALPACA_KEY_ID/SECRET_KEY; ABG_BROKER unset).
  Alpaca SIP 1-min history since 2016 (latest 15 min held back), IEX bars ~2 min behind, snapshots live; Tiingo IEX ~0.6 min
  (50/hour); Polygon free end of day; Finnhub quote only; FMP intraday 402; Twelve Data 800/day used up by 11 AM (check what burns it).
- `docs/28-trading-bots.md`: design, data table, tester, card, trackers, gates, load, build order.
- `abg/research_bot/`: tester (walk-forward, random and shuffled baselines, deflated Sharpe, projections, 8 pass bars fixed in
  code), paper fills (ideal/realistic, latency, costs, gaps, session end), mix, tracker (versioned SQLite in
  `<data>/research_bot/`), side-by-side, layered card, ORB day family, 12-1 momentum adapter, Alpaca 5-min backfill.
- API `/api/research-bot/*` (writes admin-only); pages `#/bots`, `#/bot/<kind>/<id>/<ver>`, linked from Strategy.
- Station range calibration (docs/27 R8) passed 4 of 4: 58.7% inside, 20.4% above, 20.9% below over 184,536 cases; crisis
  years too narrow (2008 39.8% inside). Station label now "tested" with that caveat (6c34a13).
- R8b, widening the range in stress: passed 4 of 4 (stressed days inside 51.5% -> 61.1%); Toluwani said yes; live on
  the test site (ee0c3d8).
- Company fill and the 20-name minute backfill (5-minute SIP bars from Jan 2016) are done.
- Tests: full suite 523 pass at 7302e6e; 1 fails (test_research_day morning catchup, date-dependent, fails at a1294f8
  too); test_swing needs the `mnq` package. Since then only the changed files' tests were run (all pass).

## Added Dec 3 afternoon (docs/28 sections 9 and 10, docs/29)
- ORB on real data: 2 of 8 bars, -0.028R after costs over 11,941 trades. It stays research.
- Test pitch (`#/testpitch`, `abg/stocks/sandbox.py`) and Signals log (`#/signals`, `abg/stocks/signals.py`): buys go to
  the paper tracker (`signals_log`); Discord off (ABG_STOCKS_POST_SIGNALS).
- Portfolio mode: open holdings tag themselves in Signals (switch on the page, on by default); tags live in the data dir.
- ML shadow: `scripts/ml_shadow.py` also writes `model.joblib`, `xsec.json`, `history.json`; any name outside the S&P core
  is scored on demand, cached per day, logged, flagged out of sample. ML page `#/ml` (`GET /api/stocks/ml`).
  The shadow run is not scheduled: run it by hand outside the live pass, `--history` rebuilds the history.
- Options chains: each fetch keeps a gzipped copy per day (`<data>/stocks/options/history/`). No schedule yet.
- Edge search (docs/29): pre-registered batches, every trial in a ledger, holdout from 2025-07-01 never read.
  Batch 1 (14 trials): nothing passes; best `orb_quality_retest` 5 of 8, +0.052R, t 1.57 on 560 trades.
  Batch 2 registered (`fed3b68e2c20c3d9`, 6 trials): the same three rules on 60 unseen names and the old names before 2020.
- Leverage overlay on SPY, v1 and v2 (4 trials): both fail 1 of 4. No third overlay here.

## Standing goal (Toluwani, Dec 3)
Terminal-wide Sharpe of at least 1.2, out of sample, after costs, every trial counted; then keep improving. The fund
is tax exempt. A second research pass will send a phased plan; it slots in after batch 2 and the slow stock score.

## Next steps
1. Server: pull, restart, `scripts/ml_shadow.py --history`; check `#/ml`, `#/signals`, a test pitch on a non-S&P name.
2. Backfill the 60 batch 2 names (`-m abg.research_bot.intraday backfill --symbols ...`), then after 17:05 ET
   `-m abg.research_bot.search run 2`; record the result in docs/29. Holdout only for an 8 of 8 variant.
3. Shortlist tests 2 to 4 (slow stock score needs a contact email for SEC EDGAR; options data waits for the
   Alpha Vantage month, after Sunday).
4. Real-data screenshots of the bot card and the options play; Checkpoint 6.

## Added to the Phase 7 plan (Toluwani's yes, Dec 3)
- Weekly strategy lab: one new pre-registered family a week, tested automatically; a lab table on #/bots with pass
  bars and the running trial count; live paper tracker on Alpaca IEX snapshots.
- "Waiting on your approval" list in DAISY with Approve / Deny per item: admin only, shows the before-and-after
  evidence and pass bars, logs who/when/version, reversible; Approve records the yes and the change still ships
  through test and deploy. First items: F3, vol-managed SPY test, SELL/TRIM in the record, live deploy.
- odin.trading ideas: a "Needs you" list, results in R per book with n and win rate, goal odds, gate rail per alert,
  selectivity funnel, pass bars set before each test.

## Waiting for Toluwani's yes
F3; drop old SELL/TRIM; INFO logging on live; near-trigger ideas in Present mode; LLM rephrase; vol-managed SPY test;
live deploy after Sunday (Phase 7).

## Open problems
- 12-1 momentum paper fills do not model the rule-exit signal yet (time/stop/target only).
- Shorts, options and futures stay untested. A portfolio tag with no linked pitch has no stop until someone sets one.
Last commit: see `git log -1` on next. Next: Phase 7 (`7-ship.md`) in this thread.
