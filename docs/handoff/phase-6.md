# Phase 6 handoff: research bot, tester, trackers, paper record (Dec 4 2026, 5:15 PM ET)

## What changed (branch next)
- `abg/research_bot/`: tester (walk-forward, baselines, deflated Sharpe, pass bars fixed in code), paper fills, tracker,
  desks, Lab (`lab.py`), live paper values (`paper_live.py`). API `/api/research-bot/*` (writes admin-only).
- Pages: `#/bots` (Day desk, Swing desk), `#/lab`, `#/bot/paper/<id>`, `#/signals`, `#/testpitch`, `#/ml`. Terminal look unchanged.
- Live prices, display only (`/api/stocks/quotes`, Alpaca IEX): cards, theses, pitches, Portfolio. Rules use the close.
  While the market is open the store holds part-day bars (the 30-minute sweep); Portfolio labels them.
- Paper record: `scripts/paper_track.py` (search thread), `scripts/paper_orders.py` (internal $100k accounts, decision
  log `decisions.jsonl`, hash-chained, append-only, void lines, running loss test), cron 17:15 ET weekdays on the test server (22:40 until Dec 8 2026).
- `scripts/paper_alpaca.py`: Alpaca PAPER mirror, dry run unless `--send` and `ABG_PAPER_SEND=yes`. Dry run verified Dec 4.
- Discord for signals and bots: `ABG_STOCKS_SIGNALS_WEBHOOK_URL`, `ABG_STOCKS_POST_SIGNALS`, `ABG_STOCKS_POST_BOTS`
  (off by default; on for the test site's own test channel).
- Crisis mode per site: the rule file keeps `stress.enabled: true`; the test site sets `ABG_STOCKS_CRISIS_MODE=false`.
- Valuation: bear/base/bull ordered; unreliable fair values read "not in data". Price goals 1/3/6 months (6 months untested).
- Docs: 28 (bots, paper, Discord), 29 (every trial), 30 (testing audit).

## Results (all in docs/29; 203 trials by Dec 4)
- Fail: ORB, leverage overlays, ETF trend, composite (S&P, wide pool, clean pool), risk rules, earnings premium, post-earnings
  drift, activist targets, auditor/restatement/delisting shorts.
- Pass: `crisis_off` (rules batches 1 and 2).
- `blend_v6` passed in sample and got the one holdout look with Toluwani's yes. It did NOT hold up (Sharpe -0.13 against
  SPY 0.73). The holdout is spent for it and its five parts; never use those numbers to pick or reweight.
- Kept on paper, none proven: `blend_flow_long` (10-year 1.14), the clean five-book mix (kept by Toluwani's choice),
  `blend_v23` = kept mix + 20-day late-filer short (walk-forward since 2020 Sharpe 1.40, 17.2% a year against SPY 14.4%,
  alpha t 3.37 under the 3.67 bar, chosen with hindsight, holdout sealed, exam `scripts/exam_v23.py` queued).
- Nothing has reached 1.2 out of sample.

## Standing decisions (Toluwani)
- Goal 1.2 out of sample after costs, not a ceiling; keeping floor 1.0; beat SPY's Sharpe over the same window; report
  return against SPY; rank by walk-forward since 2020; holdout looks only for full passes. Tax exempt.
- Dec 4: Alpaca paper is dry run until Monday, then send by his paste. Never `ABG_BROKER` or `ABG_ALPACA_LIVE`.
- Dec 4, 12:52 PM ET: ship `next` to the live site now (his card choice; replaces "after Sunday"). Not carried to live
  without a separate yes: crisis mode off, signal and bot posts in the fund's channel, anything Alpaca.

## Next steps
1. Ship: preflight block, then tag `pre-next-2026-12-04`, back up `~/abg-data`, fast-forward `~/abg` to next, restart,
   check, then fast-forward `main`. Rollback: `git -C ~/abg reset --hard pre-next-2026-12-04 && sudo systemctl restart abg`.
2. After-close check: today's bars are closes, signals check ran, Discord posts arrived. Freeze the demo path for Saturday.
3. Run the `blend_v23` exam on the test site; forward the output to the search thread.
4. Monday: compare the Alpaca dry plan with the internal accounts, then the send block.
5. Checkpoint 6 report (screens 20 to 26 in the project files), then Phase 7 (`7-ship.md`) in this thread.

## Open problems
- Full suite Dec 4: 642 pass, 4 fail, none a feature: dashboard size 2% over its 200 KB budget; a stale ledger-count
  test; `test_research_day` catchup and `test_swing` (`mnq`) fail only in the cloud checkout.
- Pitch verdict and conviction still read the old fair value (rule change, needs a yes). F4 on live needs a yes.
- Portfolio tags without a stop, target or trigger are not watched by the live look. Shorts, options, futures untested.
- Laptop-only batches and paper records are not on the server. Decision log head on Dec 4 noon: a1a09fe139796446.
Last commit: see `git log -1` on next.
