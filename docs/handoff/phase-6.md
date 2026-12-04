# Phase 6 handoff: research bot, tester bot, trackers (in progress, Dec 4 2026, 1:15 AM ET)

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

## Results so far (all in docs/29; 114 trials registered; ledger t bar 3.52)
- Fail: ORB (2 batches, line closed), leverage overlays, ETF trend, composite score on the S&P and on a wide moving
  pool of 5,908 US stocks, mix of books, risk rules batch, ETF batch 3, stock long-short batch 4, batch 8 (earnings
  announcement premium).
- Pass: `crisis_off`, 3 of 3 on 10 years and 4 of 4 on 20 years with 2008 (rules batches 1 and 2).
- `blend_v6` (five-book mix) passed 4 of 4 in sample (Sharpe 1.293, 2018-03 to 2025-06) and got the one holdout look
  with Toluwani's yes. It did NOT hold up: 2025-07-01 to 2026-11-30 Sharpe -0.132 against SPY 0.728 (pass mark 0.65).
  The holdout is spent for `blend_v6` and its five parts; never use those numbers to pick or reweight.
- Nothing has reached 1.2 out of sample. `blend_flow_long` (Sharpe 1.07 for 2003 to mid 2025, 10-year 1.14) fails
  its Sharpe and drawdown bars and never earned a holdout read.

## Standing goal and decisions (Toluwani)
- Dec 3: terminal-wide Sharpe of at least 1.2, out of sample, after costs, every trial counted. Tax exempt.
- Dec 4: the floor for keeping a book on paper is 1.0 (1.1 for 40 minutes, then back); 1.2 is not a ceiling. Kept books are paper only,
  tracked from Dec 2026 by `scripts/paper_track.py`, shown on the Swing desk ("Kept books", Monte Carlo fan, holdout
  verdict) and on Signals ("Kept books: next paper trades"). No orders. `blend_flow_long` sits above the 1.0 floor
  and is kept and labelled until Toluwani decides.
- Dec 3: F3 (`regime.vol_high_pct: 1.01`). Dec 4: F4 (`stress.enabled: false`). Both on next and the test site only;
  live keeps the old rules until the ship and a separate yes. Carried-over SELL/TRIM rows leave the scorecard.
- Build before Sunday on next and the test site; the live site is untouched until after the presentation.
- Dec 4: Toluwani allows server commands to be run for him through his PC (test site only; keys never printed).

## Next steps
1. Route new search batches to the server and forward logs to the Sharpe search thread (it records docs/29).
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
