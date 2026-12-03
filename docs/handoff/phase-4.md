# Phase 4 handoff: bugs, ease of use and speed (Dec 3 2026, overnight)

Code only, on `next`. Not yet deployed to the test site, and the live site is untouched. Before-and-after
screenshots and the server route timings are taken after the deploy (Checkpoint 4).

## What changed (each with tests)
| Area | Change |
|---|---|
| Scorecard | Leads with the buy-only record (`buys`). SELL/TRIM pitches are scored as exits (`exits`: right when the name then lags SPY). Empty columns say why (`gaps`: no sector map; R needs a stop, and momentum books have none). `notes` explains the two older "all" records. Old keys are kept. |
| Scorecard | A closed pitch picks up its sector comparison once the sector map knows the name. |
| Pitches | Exit calls are listed apart from buy ideas. The headline counts open buy ideas. |
| Watchlist | Every card shows the latest screen close (`price`, `price_day`, `price_built`). Names past their leave date are dropped, even if scanned again. Momentum names stay until their month-end rebalance. Cards say when the rule stands down in today's regime. |
| Strategy | Each rule shows its status and weight in today's regime ("Stands down in the crisis regime"), and the page says how many rules stand down. |
| Today | Mood and heat strip read the same screen (fixes 43 vs 45 new highs); the 8:30 mood is kept as `mood_morning`. Each part loads on its own, and `missing` names any part that failed. The headline says why buys are few, and there is a next-action link. |
| All pages | After 250 ms a loading state replaces the old page, so Explore no longer shows the previous name. The error page offers a retry. |
| Speed | `/desk`, `/pitches`, `/scorecard` and `/name/{sym}` are cached until the data moves (today.json, screen, watchlist, pitch count, live tick), for at most 10 minutes. Any POST clears the cache. |
| Tools | `scripts/route_timing.py`: cold and warm times per route, flags anything over 1 s. The token is read from `.env` and never printed. |
| ML shadow | `scripts/ml_shadow.py` (frozen GBM `gbm_rank_v1`) plus `GET /api/stocks/ml-shadow`. It is shown on the Strategy and pitch pages as "research, not a signal" and never changes a pitch. |
| Glossary | Adds "Stands down" and "Exit call". |

## Evidence
- Tests: full suite 478 passed, 8 skipped, 2 failed. Both failures predate Phase 4:
  `test_research_day::test_morning_catchup...` fails on the pre-change code too, and `test_swing::test_readonly_dashboard_takes_over` is a missing module.
- Closes are all "rule exit" because 0 of the 52 plans carry a stop (the momentum books close on rule exits). That is
  correct behaviour, not a bug, and the scorecard now says so.
- Research round (docs/26): nothing clears t > 3.23 (41 trials). GBM ranker t 2.99 from 2000, fades after 2021.
  Volatility-managed SPY beat SPY on Sharpe and drawdown in both the 2007-16 holdout and after it.

## Morning steps (Toluwani, on the server)
1. Deploy to the test site: `cd ~/abg-next && git pull --ff-only origin next && .venv/bin/pip install -q -e ".[all]" && sudo systemctl restart abg-next`
2. Time the routes: `cd ~/abg-next && .venv/bin/python scripts/route_timing.py --base http://127.0.0.1:8001`
3. Run the shadow model once, outside the live pass: `cd ~/abg-next && .venv/bin/python scripts/ml_shadow.py`

## Decisions waiting for Toluwani
- Volatility-managed SPY for idle cash (goal 1): run a paired Sharpe test first?
- Still waiting from earlier phases: F3; whether SELL/TRIM rows leave the record (Phase 4 scores them as exits
  without removing them); INFO logging on live; deploying fixes to live after Sunday.

## Open problems
- The sector map is empty on live, so sector comparisons stay "not in data" until a sweep with FMP constituents
  or a fundamentals fetch fills it.
- Daily pass memory (4.7 GB peak) is not cut yet. It needs a server measurement.
- 375/1440 px screenshots in both themes have not been taken yet (after the deploy).

Last commit: see `git log -1 next`.
