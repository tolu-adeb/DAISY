# Phase 6 handoff: research bot, tester bot, trackers (in progress, Dec 4 2026, 12:45 AM ET)

## What changed (branch next)
- 6.1 data probe (`scripts/intraday_probe.py`). Alpaca paper keys are in the test `.env` (ABG_BROKER unset). Alpaca SIP
  1-min history since 2016 (latest 15 min held back), snapshots live; Twelve Data 800/day used up by 11 AM (check what burns it).
- `docs/28-trading-bots.md`: design, data table, tester, card, trackers, gates, load, build order.
- `abg/research_bot/`: tester (walk-forward, baselines, deflated Sharpe, 8 pass bars fixed in code), paper fills, mix,
  tracker (versioned SQLite in `<data>/research_bot/`), layered card, ORB family, 12-1 momentum adapter, 5-min backfill.
- API `/api/research-bot/*` (writes admin-only); pages `#/bots`, `#/bot/<kind>/<id>/<ver>`, linked from Strategy.
- Station range calibration (docs/27 R8) passed 4 of 4 (58.7% inside over 184,536 cases); R8b, widening the range in
  stress, passed 4 of 4 and is on the test site with Toluwani's yes (ee0c3d8).
- Done: company fill, 20-name minute backfill, EDGAR facts (500 of 503; briefs do not read them). 60-name backfill running.
- Tests at the F3 commit: 565 pass, 8 skipped, 2 fail and both predate this phase (test_research_day morning catchup; test_swing needs `mnq`).

## Added Dec 3 (docs/28 sections 9 to 13, docs/29)
- Test pitch (`#/testpitch`), Signals log (`#/signals`) with pitch-style cards and a "From the books" table, portfolio
  mode, live look (Alpaca `iex`, logs only), ML shadow page `#/ml`, options chain archive, thesis horizon slider.
- Bots (`#/bots`, an add-on section; terminal look unchanged): Day desk and Swing desk tabs with charts, each with a
  "How to read it" line. `abg/research_bot/desks.py`, route `/api/research-bot/desks`.
- News archive (`scripts/news_archive.py`): 42,110 earnings 8-Ks back to 1994. Alpaca headlines on our keys start
  2026-04-29, so a headline back-test is "not in data"; only the forward archive builds history.
- Standard Sharpe table (`scripts/sharpe_windows.py`): this year, last year, 5 and 10 years with a standard error
  each; holdout cells read "sealed". Reporting only.

## Results so far (all in docs/29; 110 trials registered; holdout from 2025-07-01 never read)
- Fail: ORB (2 batches, line closed), leverage overlays, ETF trend, composite score on the S&P and on a wide moving
  pool of 5,908 US stocks, mix of books, risk rules batch, ETF batch 3, stock long-short batch 4.
- Pass: `crisis_off`, 3 of 3 on 10 years and 4 of 4 on 20 years with 2008 (rules batches 1 and 2).
- Lead: `blend_flow_long` (SPY + TLT at month end + month-end rebalancing trade), Sharpe 1.07 for 2003 to mid 2025,
  SPY 0.55; fails its Sharpe and drawdown bars. Batches 6 and 7 are running or queued (Sharpe search thread).

## Standing goal and decisions (Toluwani)
- Dec 3: terminal-wide Sharpe of at least 1.2, out of sample, after costs, every trial counted. Tax exempt.
- Dec 4: 1.0 is the floor for keeping a book on paper; 1.2 is not a ceiling. `blend_flow_long` is kept: paper-tracked
  from Dec 2026 by `scripts/paper_track.py`, shown on the Swing desk with a Monte Carlo fan, no orders, holdout sealed.
- Dec 3: F3 (`regime.vol_high_pct: 1.01`). Dec 4: F4 (`stress.enabled: false`). Both on next and the test site only;
  live keeps the old rules until the ship and a separate yes. Carried-over SELL/TRIM rows leave the scorecard.
- Build before Sunday on next and the test site; the live site is untouched until after the presentation.

## Next steps
1. Read batches 6 and 7; forward logs to the Sharpe search thread, which records them in docs/29.
2. Friday evening: refresh the test site's data (as of Dec 1 now), freeze the Present-mode path, Saturday dry run.
3. Checkpoint 6: real-data screenshots, sample report, open questions. Then Phase 7.
4. News: score the earnings 8-Ks (plan N3) as a registered trial; run `news_archive.py forward` daily.
5. After Sunday: `ABG_LOG_LEVEL=INFO` on live, live deploy of the fixes, automate the server jobs.

## Phase 7 plan additions (Toluwani's yes, Dec 3)
Weekly strategy lab (one registered family a week, lab table on #/bots, running trial count); a "Waiting on your
approval" list with Approve / Deny, evidence and a log; odin.trading ideas ("Needs you" list, results in R, gate rail).
Waiting for his yes: F4 on the live site; LLM rephrase; the Alpha Vantage options month (after Sunday).

## Open problems
- 12-1 momentum paper fills do not model the rule-exit signal yet. Shorts, options and futures stay untested. A tag with
  no linked pitch has no stop. No schedule for the shadow model or the chain archive. Test-site data is as of Dec 1.
Last commit: see `git log -1` on next. Next: Phase 7 (`7-ship.md`) in this thread.
