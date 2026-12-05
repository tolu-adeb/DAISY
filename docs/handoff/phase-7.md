# Phase 7 handoff: shipped to live, presentation done (Dec 5 2026, 6:45 PM ET)

## State
- Live (`~/abg`, port 8000) runs `2b40408`. Shipped Dec 5 on Toluwani's yes (Dec 4 card "Right now", then per-change yeses on
  Dec 5). Rollback tags on the server, oldest first: `pre-next-2026-12-05`, `pre-lab-fix-2026-12-05`,
  `pre-lab-cards-2026-12-05`, `pre-day-desk-2026-12-05`, `pre-profit-factor-2026-12-05`, `pre-pf-goal-2026-12-05`,
  `pre-portfolio-fix-2026-12-05`. Backups `~/abg-data.bak-1205`, `~/abg-env.bak-1205`.
- Rollback: `sudo systemctl stop abg && git -C ~/abg reset --hard pre-portfolio-fix-2026-12-05 && sudo systemctl start abg`.
- GitHub `main` is at `c0a246a`, behind live: the push to `main` is refused from the build session. Toluwani pushes it.
- Live has no broker settings. It has the Alpaca market-data key (prices only). Settings changed Dec 5 evening: see below.
- Live reads `research/books` and `research/paper` through symlinks into `~/abg-next-data`. Check any refresh script keeps them.
- Test site (`~/abg-next`, port 8001) follows `next`; crisis mode off there; its Dec 4 bars are part-day for 525 names.
- The presentation was given from live on Dec 5, 2 to 5 PM ET.

## What changed in this phase (branch next)
- Lab reads the walk-forward-scored batches (22 on); exam, holdout and profit-factor report files are reports, not rows.
- Lab page: plain summary line, three groups of cards, hover notes, full table folded, "Approve for paper" (admin write,
  `POST /api/research-bot/lab/paper`, one hash-chained line per book in `<data>/research_bot/lab_paper.jsonl`, paper only).
- A result whose own entry carries a `hindsight` string shows as Candidate with a warning and is not counted as passed.
- Profit factor (protocol v3.3, Toluwani's yes Dec 5, added beside Sharpe 1.2, not instead): monthly profit factor since 2020
  at least 2.0 and above SPY's on the same days, return a year above SPY's, worst drop within 20%. `desks.PF_RULE`,
  `desks.profit_factor` (from each test's stored daily series), `desks.pf_goal`. Lab: card line, "Regraded by profit factor"
  table, two-goal summary; keys `pf`, `pf_goal`, `pf_rank`, `sharpe_rank` per test, `pf_regrade`, `plain.reach_both_goals`.
  SPY's same-day figures come from `research/books/profit_factor_report.json` (`scripts/profit_factor_report.py`, report only).
  The Lab uses the stored whole-history worst drop, which is never easier than the since-2020 one.
- Day desk lists result files that name the desk (`desks.desk_tests`, key `tests`), with profit factor.
- Batch runner (`scripts/batch_runner.py`, systemd timer every 10 minutes on the test site only, `ABG_BATCH_RUNNER=yes`):
  runs the first unfinished entry of `docs/batch_queue.json` when its fingerprint prints and the ledger count matches; status
  at `GET /api/research-bot/runner` (admin) and under `<data>/research/runner/`. It never commits; the search thread commits rows.
- Portfolio: a holding the monitor's last sweep could not price is asked for again in the snapshot (one failed quote left a
  row blank for up to 30 minutes off hours).

## Results (docs/29; ledger 233 on Dec 5)
- Nothing has passed every bar at both goals. Four mixes reach both goal lines on the back-test: `blend_v25a` (since 2020 Sharpe
  1.66, 19.9% a year against SPY 14.3%, monthly profit factor 4.20 against 1.80, alpha t 4.26 over the 3.69 bar, exam passed, but
  labelled hindsight: one leg was chosen after its result was known), `blend_v24` (1.49), `blend_v23` (1.40), `blend_v26` (1.48).
- Batches 26 (machine-learning ranker), 27 (intraday index ETFs) and 28 (SEC bad-news shorts): no single book passes.
  `blend_v28` (1.46) clears the evidence bar but its 23.2% worst drop breaks the 20% limit: kept, not a pass.
- Forward paper is the final exam for every one of them.

## Not verified
- The look of the two-goal Lab and the profit-factor tables on live in a browser (the build session's browser tool froze; the
  API numbers were checked). Discord posts arriving in the test channel after the nightly run. The under-test value on live
  (first number after Monday's 22:40 ET run). The EDGAR paper check has not been rerun since it was stopped on Dec 5 morning.

## Decided Dec 5 evening (Toluwani's "yes to all", 6:46 PM ET)
- On live since 6:48 PM ET: crisis mode off, signal and bot posts on (no separate signals channel is set, so they go to
  the desk's own channel), `ABG_LOG_LEVEL=INFO`. Undo: `cp -p ~/abg-env.bak-1205-evening ~/abg/.env && sudo systemctl restart abg`.
- Dashboard size budget raised to 220 KB.
- Valuation reading (his card choice "Cautious: lower of the two", 6:57 PM ET): conviction and the pitch verdict read
  the lower of the blended fair value's upside and the probability-weighted bear/base/bull upside, only when the
  valuation is reliable (`pitch.valuation_source: cautious`; `scenarios` and `fair_value` are the other readings).
  Rescore of live's stored pitches (`scripts/fair_value_compare.py`, report only): 258 stock desk packs unchanged; of 23
  pitch desk memos one moves (LONG to WATCH, unreliable valuation). No performance back-test: point-in-time
  fundamentals are not in data.
- Alpaca paper send from Monday, only after the dry plan matches the internal accounts (`--send` and
  `ABG_PAPER_SEND=yes`). Never `ABG_BROKER` or `ABG_ALPACA_LIVE`.

## Next steps
1. Toluwani fast-forwards GitHub `main` to the commit live runs. Rerun the EDGAR paper check on the test site.
2. Monday: compare the Alpaca dry plan with the internal accounts; first paper sessions for `blend_v23`, `blend_v24`,
   `blend_v25a` and any under-test account (cron 22:40 ET, runs from `~/abg-next`).
3. Docs chapter updates (24, 25, settings table), the abg-next slow-stop on restart, and the hand-back report.
Last commit: see `git log -1` on next.
