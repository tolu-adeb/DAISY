# Phase 6 handoff: research bot, tester bot, trackers (in progress, Dec 3 2026)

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
- Company fill done: station "not in data" phrases 256 -> 120; descriptions 38 -> 104 of 104; fundamentals 40 -> 102.
- Minute backfill done: 20 names, 5-minute SIP bars Jan 2016 to Dec 3, 3,122 calls in 32 min, no errors.
- Tests: research_bot 15, range_calibration 4, station 19. Full suite: 515 pass, 8 skipped, 2 fail, neither from Phase 6:
  test_research_day morning catchup (date-dependent; fails at a1294f8 too) and test_swing readonly dashboard (needs the
  `mnq` package, not installed in the cloud copy).

## Running on the server (test copy only)
- Company fill: `~/company_fill.log` (warm_profiles done; company_data.py running; restarts abg-next at the end).
- Minute backfill: `~/minute_backfill.log`, writes `~/abg-next-data/research_bot/minute.sqlite3`.

## Next steps
1. Read the R8b output; change the station range only on 4 of 4 and Toluwani's yes.
2. When the backfill finishes: `cd ~/abg-next && .venv/bin/python -m abg.research_bot.run backtest --since 2020-01-01`
   then `... -m abg.research_bot.run sample` (12-1 momentum from the pitch table + a synthetic day leg); restart abg-next.
3. Screenshots of #/bots and the ORB card on the test site; run the full test suite once; Checkpoint 6.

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
- ORB has no volume filter; shorts, options and futures stay untested.
Last commit: see `git log -1` on next. Next: Phase 7 (`7-ship.md`) in this thread.
