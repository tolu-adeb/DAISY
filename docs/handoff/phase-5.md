# Phase 5 handoff: the Thesis Station (Dec 3 2026)

On `next` and deployed to the test site only (6a2eefc; ef71437 is pushed and not yet deployed). The live site is untouched.

## What changed
| Area | Change |
|---|---|
| `abg/stocks/station.py` (new) | Pure functions that build a thesis brief in the guide's order: headline, call, play, time period, levels, why now, bull and bear case, technical read, fundamental read, risks and "wrong if", source line. Every number is read from the pitch pack, the watchlist card or the whole-market screen, and the sentences are templates around those numbers. There is no LLM text in briefs. |
| Sources | `rule`: today's BUY/ADD/SELL/TRIM triggers plus open rule pitches (tested). `near_trigger`: watchlist setups one step from a rule (untested as a call: "what would make this a buy"). `analyst`: members' pitches. `research`: market-scan ideas (untested). Each brief carries `source_label`, `tested`, `label` and "Research, not advice." |
| Options | A plain description only, for example "call spread about 45 days" for buys held 10 or more sessions. Always labelled "untested: options are not back-tested". |
| Desk | `InsightMixin.station()` gathers the sources. One bad pack is logged and listed in `not_built` instead of emptying the page. |
| Routes (new only) | `GET /api/stocks/station` (cached like the other pages) and `GET /api/stocks/station/{id}`. Every existing pitch route and key is unchanged. |
| UI | **Theses** tab (`#/station`): card grid with filters for source, call, horizon and sector, sorted by DAISY Rank then conviction. `#/thesis/{id}` is the full thesis with a 130-session price chart, plus links to the pitch and memo, the deck download, Explore and Present. `#/present/{id}` shows one thesis per screen in large type; arrow keys move, Esc exits. |
| Phase 4 timing fix | `/watchlist`, the watchlist rank study (also used by `/scorecard`) and `/settings` now go through the response cache, off the event loop. They were 4.3 s and 2.0 s warm on the test site. |

## Fixes from the Checkpoint 5 look at the test site
| Commit | Fix |
|---|---|
| c5ff28c | Sort by DAISY Rank, then source (rule, analyst, near-trigger, research), then conviction. The crisis headline follows the call. |
| 6a2eefc | Rule briefs label the pitch price "Price at the {date} signal" and add the last close. Open pitches read as held, with a why-now and wrong-if taken from the rule. When a near-trigger level has already been passed, it is called stale (ABSI: $8.69 level, $10.01 close). The headline says when the rule stands down. Ideas that aren't calls yet are labelled Watch, not Hold. |
| ef71437 | The crisis write-up called SPY "defensive, positive 63-day return" when it had neither. Names that fail that test are now described as the index leg. Sale briefs no longer reuse the buy write-up. This is a text change only. Stored packs pick it up on the next pass. |

Screenshots (1440 px, dark theme) are in the project files under `screens/phase-5/`: the station, the ADI rule thesis and the ABSI near-trigger thesis.

## Evidence
- Tests: `tests/test_station.py` has 11 tests (7 at build, 4 added at the checkpoint): levels equal the pack's, base-rate text matches the replay, the technical read, "not in data" fundamentals, options always untested, near-trigger and research briefs, and the routes. Full suite: 485 passed, 8 skipped, 2 failed. Both failures predate Phase 4 (morning catch-up, and the missing module in test_swing).
- Test site after 6a2eefc: 104 briefs (27 rule, 76 near-trigger, 1 analyst, 0 research), `not_built` empty, station API 42 to 52 ms. Warm routes are all 114 ms or less (watchlist 28 ms, settings 3 ms). Cold first loads: watchlist 5.9 s, settings 2.0 s, pitches and scorecard 1.6 s.
- Local render on synthetic data at 1440 and 375 px: no console errors and no horizontal scroll.
- Test-site timing before this fix (Dec 3, 8:56 AM ET): warm desk 28 ms, pitches 13 ms, scorecard 15 ms, watchlist 4.3 s, settings 2.0 s. The first scorecard load after a data change takes 6.0 s.
- Shadow model on the test site: `b7f03966e1`, as of Dec 1, 498 names, top fifth 99, 41 s.

## Decisions waiting for Toluwani
- Should near-trigger and research briefs be shown at fund meetings, or only rule pitches? The station filter handles either.
- An LLM rephrase of briefs is not added. The existing validator would have to check every number first. Do we want it?
- Still open from earlier: F3, the SELL/TRIM record, INFO logging on live, deploying to live after Sunday.

## Open problems
- Fundamentals are "not in data" for most names until the fundamentals provider and sector map are filled (the Phase 4 note).
- Volume trend is "not in data": the screen stores only the 20-day average dollar volume.
- The first page load after a data change is still slow (scorecard 6 s). The pass could warm the cache when it finishes.

Last commit: see `git log -1 next`.
