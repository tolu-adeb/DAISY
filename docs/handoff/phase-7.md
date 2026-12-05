# Phase 7 handoff: shipped to live, Lab redesign, presentation day (Dec 5 2026, 11:05 AM ET)

## State
- Live (`~/abg`, port 8000) runs `d9e32b8`. Shipped Dec 5 on Toluwani's yes (Dec 4 card "Right now", then "put it straight on
  the live site" for the Lab). Tags on the server: `pre-next-2026-12-05`, `pre-lab-fix-2026-12-05`, `pre-lab-cards-2026-12-05`.
  Backups `~/abg-data.bak-1205`, `~/abg-env.bak-1205`.
- Rollback: `sudo systemctl stop abg && git -C ~/abg reset --hard pre-lab-cards-2026-12-05 && sudo systemctl start abg`.
- GitHub `main` is at `c0a246a`, behind live: the push to `main` was refused from the build session. Open item.
- Live keeps crisis mode on, signal and bot Discord posts off, no broker settings. It has the Alpaca market-data key (prices only).
- Live reads `research/books` and `research/paper` through symlinks into `~/abg-next-data`. Check any refresh script keeps them.
- Test site (`~/abg-next`, port 8001) follows `next`; crisis mode off there; its Dec 4 bars are part-day for 525 names.
- Presentation moved to Dec 5, 2 to 5 PM ET, from live: home, `#/lab`, `#/bots/swing`, `#/signals`.

## What changed in this phase (branch next)
- Lab reads the walk-forward-scored batches (22 on): `tier_v32` is the verdict, exam and holdout files are reports, not rows.
- Lab page: plain summary line, best-against-goal bars, three groups of cards (close to the goal, kept and paper-tracking,
  tried and closed), hover notes, full table folded. API keys added: `groups`, `group_words`, `plain`, `paper_log`, and per test
  `card`, `headline`, `ledger`, `spy_cagr`. Nothing renamed or removed.
- "Approve for paper" (admin write, `POST /api/research-bot/lab/paper`): one hash-chained line in
  `<data>/research_bot/lab_paper.jsonl` per book, labelled under test, $100,000, paper only, never an order. Value = the nightly
  tracker's returns for sessions after the approval day. Only close-to-the-goal cards carry the button.
- Bots page wording for an empty tracker; names for the batch 24 books; ledger test no longer pinned to 178.

## Results (docs/29; ledger 216 on Dec 5)
- Nothing passes at the 1.2 goal. Kept, not proven: `blend_v24` (since 2020 Sharpe 1.49, 17.4% a year against SPY 14.4%, worst
  drop -16.0%, alpha t 3.54 under the 3.67 bar), `blend_v23` (1.40; exam: halves, 3x costs, deflated Sharpe pass, every-regime
  fails, not a pass), `unreg_sale20_short` (1.10, worst drop -32.6%). Forward paper is the final exam.

## Not verified
- Discord posts arriving in the test channel after the nightly run. The under-test value on live (first number after Monday's
  22:40 ET run). The size of the stock books' Dec 4 return (missing until Monday's run). Full suite not re-run since Dec 4.

## Waiting for Toluwani's yes
- Crisis mode off on live (rule change; `crisis_off` passed its bars). Pitch verdict and conviction still read the old fair value.
- Signal and bot posts in the fund's channel. Alpaca paper send from Monday (`--send` and `ABG_PAPER_SEND=yes`). Never
  `ABG_BROKER` or `ABG_ALPACA_LIVE`.
- Dashboard size budget (about 205 KB against 200 KB). `ABG_LOG_LEVEL=INFO` on live. Bring `main` level with live.

## Next steps
1. After the presentation: batch 25 block, the EDGAR paper check, then the intraday batches (their own thread registers them).
2. Monday: compare the Alpaca dry plan with the internal accounts; first under-test and `blend_v23`/`blend_v24` paper sessions.
3. Full test suite, docs chapter updates (24, 25, settings table), and the hand-back report.
Last commit: see `git log -1` on next.
