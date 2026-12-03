# Phase 1 handoff: audit of the live desk (Dec 2 2026, ~22:40 ET)

No code changed. `next` was created on GitHub from `main` at `b1f5748` (= tag `stable-2026-12-02`).
The live server runs `b1f5748`. Evidence: read-only API pulls, desk.sqlite3/stocks.sqlite3 opened read-only,
and every dashboard page read as text at desktop and 390 px width.

## State of the live desk
| Item | Value |
|---|---|
| Last daily pass | ran 2026-12-02 17:03 ET, **as_of 2026-12-01**, 130 s, peak 4,749 MB, market_bar true |
| Last catch-up pass | not in data (desk logs are not written: log level is WARNING, 0 `stocks:` lines in 7 days) |
| Coverage | 5,510 covered, 1,892 eligible, 1,923 in rule panel, 578 too new |
| Regime / stress | crisis, crisis mode on, stress 0.222 (2 of 9 flags: vol_spike, correlation_spike) |
| Book weights | xs_momentum 0.348, dual_momentum 0.260, trend_pullback 0.209, mean_reversion 0.183 |
| Pitches | 75: 2 new, 52 active, 21 closed; every close is "rule exit" |
| Watchlist | 174 rows: 78 watching, 27 in play, 2 triggered, 67 dropped; ranks 3: 81, 4: 26, 5: 67; no Rank 1 or 2 |
| News | 5,027 items stored in the last 7 days, all kind "news" (0 filings) |
| Server | 7.7 GB RAM, 1.2 GB used after tonight's restart; previous run peaked 5.3 GB with 1.4 GB swap |

## Findings that matter for later phases
1. **Crisis mode is working as written, held only by min_days.** Entered at the 2026-11-19 close (stress 0.625,
   peak 0.778 on 11-20). Stress has been 0.222 (< exit 0.25) since 11-30. `crisis_mode()` needs 10 sessions
   on; 12-01 is session 7. If stress stays < 0.25 it clears at the **Dec 4 close** (session 10). Phase 2.
2. **SPY bar is a day stale.** SPY last_day 2026-12-01, refreshed 11:56 ET Dec 2 (Tiingo); 1,906 symbols have
   12-02. The 16:20 pass ran on the Dec 1 close. If this repeats Friday, crisis clearing slips past Sunday. Phase 2.
3. **43 of 75 pitches are carried-over SELL/TRIM rows** (migrated from pitches.json; 37 xs_momentum SELL,
   2 dual SELL, 4 dual TRIM) scored as if bought. Buy-only record (computed from /api/stocks/pitches):
   32 pitches, avg +2.48%, +2.81% vs SPY, 58.1% winners, 64.5% beat SPY. By book: xs_momentum 19 at +3.86%,
   dual_momentum 10 at -0.02%, crisis_alpha 2 at -0.45%, analyst 1 at +4.14%. Phases 3/4.
4. **avg_excess_sector empty:** `sectors` kv row does not exist in stocks.sqlite3, so all 75 pitches have
   sector None, no ETF, no sector cut. **avg_r empty:** 0 of 52 plans carry a stop (momentum books have none).
5. Scorecard payload has two "all" records that disagree: `all` +3.17%/67.1% vs `track.all` +2.44%/68.5%.
6. Watchlist cards show stale prices (ABSI card $8.16 vs Dec 1 close $10.01, checked against Twelve Data).
   24 names past "Leaves the list" still shown; 20 show earliest trigger after their leave date.

## Decisions waiting for Toluwani
- Whether migrated SELL/TRIM rows should leave the scorecard (or be scored as exits). No rule change implied.
- Turn desk INFO logging on for the live service (ABG_LOG_LEVEL=INFO), or leave live untouched until Sunday.

## Open problems (full list in the Checkpoint 1 message in the project thread)
Broken: no desk logs; SPY stale; sector map missing. Wrong: SELL rows scored long; stale watchlist prices;
Strategy page says all rules "in use" while crisis stands 3 down; 43 vs 45 new highs on one page.
Slow: Today ~4 s (/api/stocks/desk 3.4 s), Pitches ~4 s, Scorecard ~7 s, Explore narrative 3-4 s and shows the
previous name meanwhile. Phone width: no horizontal overflow on any page.

Last commit: see `git log -1 next` (this file).
