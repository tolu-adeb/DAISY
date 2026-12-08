# 30. Audit of how we test strategies (Dec 4 2026)

Toluwani asked for an in-depth audit of how strategies have been tested so far, and for changes that would make the
results more trustworthy. This audit only reads things. **No rule, bar or result changes here.** Every item marked
"rule change" waits for Toluwani's yes and a before-and-after check, as the project rules require.

Sources: docs/25, docs/26, docs/29 (trial ledger, batches 1-18, protocols v1-v3), scripts/*batch*.py,
scripts/holdout_v6.py, scripts/laptop_*.py, scripts/sharpe_windows.py, scripts/paper_track.py,
abg/research_bot/lab.py, and research/edges/notes/validation_methods.md in the project files.
Numbers: `python scripts/testing_audit.py` (no market data; it uses the ledger figures in docs/29, standard formulas
and labelled simulations). Output: `docs/samples/30-testing-audit.json` and the chart below.

![Testing audit](samples/30-testing-audit.png)

*Plain reading: (A) 17 months, or a year of paper, cannot tell a 1.2 strategy from SPY; (B) with 166 tries, the best
back-test looks good even when nothing works, and that is roughly what happened to blend_v6; (C) the Monte Carlo gate
mostly repeats the back-test; (D) the ten changes, ranked.*

## The short answer

The discipline is good: specs are written down before runs, trials are counted, the holdout was opened once, bugs
were recorded instead of quietly fixed, and failures are reported in full. That is rarer than it should be.

The weak points are about **what the tests measure**, not about honesty:

1. **The significance bar tests "beats cash", not "adds something to SPY".** Every blend includes SPY, so part of its
   t comes from the stock market's own return. SPY alone over 1994-2026 scores t 2.90 on this test; the blends that
   "nearly pass" add only part of their t themselves. docs/26 used the right test (alpha t against SPY); later batches
   dropped it.
2. **After 174 trials, a good back-test is expected even with no edge.** In a simulation of 166 strategies with no edge
   over 7.3 years, the best one's median back-test Sharpe is 0.98 (90th percentile 1.19), and its Sharpe on the next
   17 months is about 0. blend_v6 beat SPY's Sharpe by 0.67 in the back-test and trailed it by 0.86 in the holdout.
3. **The exams are too short to confirm the goal.** Telling a 1.2 strategy from SPY's 0.6 at 95% confidence takes about
   31 years of data if the two are uncorrelated, 18 at correlation 0.5, and 9 at 0.8. The holdout was 1.4 years.
   A 17-month holdout passes a strategy with true Sharpe 1.2 about 69% of the time and one with true Sharpe 0 about
   22% of the time. It can warn; it cannot confirm.
4. **The Monte Carlo gate adds almost no information.** It resamples the back-test, so its median 5-year Sharpe is the
   back-test Sharpe again (simulated: 0.62 back-test, 0.59 Monte Carlo median, true Sharpe now 0).
5. **The forward paper record is rebuilt from bars on every run**, so it is a back-test of frozen code, not a log of
   decisions made at the time. Its kill band (Sharpe below -1.36 after 12 months for tlt_month_end) almost never fires.

## Findings by area

### 1. Leakage and look-ahead: mostly clean

Checked in code:
- Calendar books (tlt_month_end, bond_me_ief_lqd) use the trading calendar, which is known in advance. paper_track
  reindexes onto Alpaca's exchange calendar, so "last five days of the month" is right in a live month too.
- rebal_flow_ls decides on the close 7 sessions before month end and enters a session later (flow_batch5.flow_weights).
- drift_book trades a decision `lag` sessions later at the close and earns from the next session; blends size on
  trailing data only.
- Stock books: pool, sector match and betas use trailing data only (stock_ls_batch.month_maps).

Real leaks found, all small:
- **Price filters on back-adjusted prices.** Alpaca bars are fetched with `adjustment=all`, so the "$5 or more" filter
  reads prices adjusted for later splits and dividends. A stock that later reverse-split looks expensive in the past.
- **Idea selection.** Every new book is chosen by people who have seen 1993-2026, the spent holdout and the 2024-now
  re-check. Walk-forward cannot remove this, because the walk-forward reruns the code, not the choice of idea.
  It is the largest leak, and only fresh data fixes it.
- **Registered spec, unregistered code.** The fingerprint hashes the SPEC dictionary only. Code changed after
  registration (the batch 9 FOMC parser, the batch 15 blend fix) does not change the fingerprint.

### 2. Multiple-testing control: honest count, wrong yardstick

- The Bonferroni bar is applied correctly to the count (3.23 at 41 trials, 3.61 at 166, 3.63 at 174). Bonferroni is too
  strict for correlated trials, such as blends rebuilt from the same parts (blend_v8_long = blend_flow_long), and too
  loose for the choices the count never sees.
- **The t is the wrong statistic for blends.** t = Sharpe x sqrt(years) over T-bills. A blend that is mostly SPY clears
  more of the bar the longer its window: SPY 2003-2025 alone scores 2.58. The question that matters is whether the
  blend beats SPY, which is the floor Toluwani set on Dec 4. That calls for an alpha t or a Sharpe-difference t against
  SPY, with Newey-West errors.
- **The bar favours long, old effects.** At the 174-trial bar a book needs Sharpe 1.34 over 7.3 years but only 0.77
  over 22 years, so the search keeps finding published calendar effects with long history, which tend to fade.
- **Uncounted looks that still steered ideas:** the 1,562-mix re-check, the regime test and the Lab page. They are rightly "report only", but they shaped what came next.
- **Blends assembled from near-misses** (blend_v5, v6, v10) are chosen after the fact on the same window. Calling that
  a pre-registered trial understates how much was chosen. blend_v6 passed by 0.0006 of t and then failed its exam.

### 3. Holdout and protocol design

- **The one holdout look was run well.** The pass mark was written first, the rebuild check matched exactly, the
  script refuses a second run, and the result was reported in full. The flaw is power: see point 3 above.
- **Protocol v3 (walk-forward with recency weights x1/x2/x3):**
  - Walk-forward is a real out-of-sample test only for steps a program does (scans, the context allocator). For books
    chosen by people, it is not out of sample.
  - Recency weights are fine for **fitting**. In the **pass mark** they change what is measured and cut the evidence.
    From 2006, 20.9 calendar years count as 16.8 effective years, and 2024-on is 14% of the days but 28% of the weight.
    The years with the most weight are also the years SPY's Sharpe is inflated by megacap concentration (SPY 0.95 vs
    RSP 0.68 over 2023-now), so the SPY floor gets hardest exactly where diversifiers look worst.
  - The disjoint-asset exam is meaningful for the stock pool (thousands of names). On 22 ETFs that have all been
    looked at, it is weak.
  - **There is no clean sealed period left.** Everything up to Dec 2026 has been seen. The only clean exams are forward
    data (from Dec 1 2026) and data nobody has loaded yet.

### 4. Costs and slippage

- ETF costs (SPY 0.75 bps, TLT 2 bps a side, borrow 0.5%, 1.5% over T-bills above 1x) are reasonable for these sizes.
- Weak spots: a flat 5 bps a side for weekly stock reversal (it trades into the very moves it bets against, so real
  costs run higher); a flat 0.5% borrow on the short side of the best recent performers (often hard to borrow);
  VIXY borrow at 3% with no check that shares are available.
- No candidate reports its **break-even cost**: the cost at which its Sharpe halves. That one number would show which
  edges are only cost assumptions.

### 5. Survivorship and universe

- **S&P core tests use today's members** (rules batches 1-2, risk rules, PEAD, earnings premium, crisis_off). These are
  stated in docs/29; crisis_off compares two rows on the same names, so the bias partly cancels.
- **The wide pool lets ETFs in.** It filters by exchange and symbol shape only, so TQQQ, SQQQ, NVDL, MSTX and similar
  funds can enter the "top 500 by dollar volume", where they rank high. The effect on batches 4 and 6, holdout_v6 and
  the paper books has not been measured.
- **Delisting returns are missing.** A stock that stops trading earns 0 after its last bar, which flatters the long leg
  of reversal books. Dead companies also mostly lack SEC records (17 of 712 scored).

### 6. The Monte Carlo

- It resamples the back-test's own days, so the 5-year median Sharpe is the back-test Sharpe. The gate "median at least
  1.0" therefore repeats the Sharpe bar, and it cannot catch decay (docs/29 found this with vix_carry_short).
- It uses fixed 21-day blocks (a moving-block bootstrap), not the stationary bootstrap the docs describe. Small point.
- The gate scores the unweighted series while the pass mark uses the weighted Sharpe, so the two disagree on purpose.
- Its useful role is honest error bars: the range of 5-year outcomes **if** the edge holds. It should not be a gate.

### 7. Reproducibility and fingerprints

- The fingerprint covers SPEC only: no script hash, no git commit, no data hash.
- The "runs once" guard checks for a result file on the machine that ran it. On the laptop, deleting the file allows a
  rerun, and nothing central would know.
- Data comes from two vendors: Alpaca plus spliced store bars on the server, Yahoo adjusted closes on the laptop.
  Yahoo revises adjusted history, and the cache is not hashed, so a laptop batch may not rebuild the same numbers later.
  (The Monte Carlo already rebuilds bond_me_ief_lqd on Yahoo bars, while its registered 0.828 came from Alpaca.)
- The paper record is rebuilt each run, so a code or data revision silently rewrites the past paper record.

### 8. Code bugs in the harness

| Where | What | Effect |
|---|---|---|
| etf_books_batch.blend (fixed Dec 4, batch 15) | a book flat for its trailing year zeroed the whole mix | 31-34 month ends in cash; +0.02 to +0.05 Sharpe once fixed |
| every gate on `st["t"] >= bar` | both sides are rounded to 2 decimals before comparing | 3.495 vs 3.4963 rounds to 3.50 = 3.50 and passes; the holdout script re-checked unrounded, the batch scripts do not |
| drift_book | `ret.fillna(0)`: a book with a missing day earns 0 rather than T-bills while weighted | small drag; wrong in principle |
| laptop_montecarlo vs laptop_batch16.montecarlo | drawdown measured from the first day in one, from at least $1 in the other | the two drawdown numbers do not match |
| composite_wide_test.common_stock | ETFs pass the "common stock" filter | see section 5 |
| lab.rate / lab.odds | grades and odds use in-sample Sharpe; "odds of reaching 1.2" ignores the 174 trials | the page says so; the numbers still read too high |

No look-ahead bug was found in the engines.

### 9. Is the search aimed at the goal?

- **The goal is a whole-terminal Sharpe of 1.2, out of sample.** Books combine as s x sqrt(n / (1 + (n-1)p)). With
  books at Sharpe 0.5 and correlation 0.1, it takes about 12 books; at 0.6 and 0.1, about 6; at 0.4 and 0.1, about 81.
  If live Sharpe is 25-50% below the back-test (validation_methods.md), the true need is the 0.3-0.4 rows.
- **The 166 trials keep circling one plateau.** Free daily ETF calendar, trend and volatility effects stop at a blend
  Sharpe of about 0.85. Every high-Sharpe book there moves with SPY. Each further batch of the same kind adds trials,
  which raises the bar, with little chance of a new answer.
- **The only robust leads are forced flows** (pension rebalancing, month-end bond buying). That fits the economics:
  someone must trade at those times. More of these, and data others do not combine, is where the odds are better.
- **Profitability needs leverage.** Sharpe 1.2 at 10% volatility is about 12% a year over T-bills. Beating SPY's return
  needs about SPY's volatility, so gross exposure and financing cost belong in every test, as batch 14 began to do.

## Ranked changes

Impact and effort are judgments. "Rule change" means it changes a pass bar or protocol and needs Toluwani's yes.

| # | Change | Why | Impact | Effort | Rule change? |
|---|---|---|---|---|---|
| 1 | **Test the edge over SPY, not over cash.** For every book and blend, report the alpha t against SPY (Newey-West) and the Sharpe-difference t (Jobson-Korkie/Memmel), and gate the ledger bar on that | Stops counting SPY's own return as evidence; matches the beat-SPY floor | High | Low (one function in a shared module) | Yes |
| 2 | **Point-in-time paper log.** Each day, write the signal and target weights *before* the trading close to an append-only file, hash it, commit the hash weekly, and score only from the log. Set kill bands from the haircut Sharpe using a running test such as CUSUM, not "Sharpe below -1.36" | Makes the forward record a real exam and catches broken books in weeks, not years | High | Medium | Kill bands: yes |
| 3 | **Replace the Monte Carlo gate with a haircut.** Report the Deflated Sharpe Ratio with the trial count and the spread of Sharpes across trials, and the probability of back-test overfitting (CSCV) on the stored trial returns. Keep the Monte Carlo only as error bars | The current gate repeats the back-test; these measure how much luck the search bought | High | Low | Yes |
| 4 | **Pin code and data.** Fingerprint = SPEC + script hash + git commit + a manifest of input files with hashes; store all of it in the result JSON; keep one committed ledger file (docs/ledger.csv) checked before any run; refuse to run on a dirty checkout | Results can be rebuilt and audited; "runs once" is enforced everywhere | Medium-high | Low-medium | No |
| 5 | **Fresh data, not more calendar tricks.** Pause new daily-ETF calendar batches. Point the search at sources few people combine: SEC filings x prices on the moving pool (already downloaded), the daily options-chain archive, the forward news archive, and more forced-flow events (index reconstitution, quarter-end, fund rebalancing). Hold back half the stock pool by ticker hash, **never loaded**, as the clean exam | Ideas from data we have not mined; restores a sealed exam | High | High | Pausing batches: no |
| 6 | **Clean the stock pool.** Drop ETFs, ETNs and funds (Alpaca asset attributes plus a fund-name list); use unadjusted prices for the price filter; apply a delisting return (CRSP practice: about -30% for performance delistings when unknown); rerun batches 4 and 6 once as **new, counted** trials to measure the ETF effect | The wide-pool results are of unknown quality today | Medium | Medium | No (new trials, counted) |
| 7 | **Cost stress on every candidate.** Report Sharpe at 1x, 2x and 3x costs and the break-even cost; use an easy-to-borrow flag for shorts | Shows which edges are only cost assumptions | Medium | Low | No (reporting) |
| 8 | **Recency weights out of the pass mark.** Keep x1/x2/x3 for fitting and the allocator, but judge on the unweighted walk-forward, with 2024-on shown beside it | Weights cut evidence by about 20% and lean on the megacap years | Medium | Low | Yes |
| 9 | **Count every look.** Log report-only scans (re-check, regimes, Lab) in the ledger as "families looked at", and count a blend of earlier near-misses as the number of combinations considered, not as 1 | The bar reflects what was really tried | Medium | Low-medium | Yes |
| 10 | **Gate on unrounded numbers** everywhere; round only for display. Fix the drift_book NaN fill and the two drawdown definitions | Removes a class of on-the-line errors | Low-medium | Low | No |

**Order to do them:** 10, 4, 7 and 1/3 as reporting first (no rule change, same day). Then ask Toluwani about making
1, 3, 8 and 9 the rules, with the before-and-after check on the trials already in the ledger. Build 2 next, since the
paper books are already running. Then 6, then 5.

**What this means for the 1.2 goal now:** nothing found so far has reached 1.2 out of sample, and the current exams
could not confirm 1.2 if something had. The realistic route is several small, unrelated, economically forced books,
judged against SPY, tracked forward with a point-in-time log, and built from data that has not been mined.

## Addendum: protocol v3.1 (written the same morning, after this audit was drafted)

docs/29 now makes the 2020-now walk-forward Sharpe the headline score (t of 2 or more on it, beat SPY on it, a -20%
crash rule for 2008, covid and 2022, and the full history at 0.4 with t at the ledger bar for a pass). Batch 18's
allocator was not adopted. How the findings above apply:
- **Good:** the crash rule and the full-history sanity check answer part of finding 3 (recency in the pass mark).
- **Still open:** a 7-year headline window has a standard error near 0.4 and needs a true Sharpe near 1.34 to clear the
  174-trial bar, so picking the best headline across many ideas is where the winner's curse (panel B) is strongest.
  Change 1 (test against SPY, not cash) and change 3 (deflate for the number of tries) matter more under v3.1, not less.
- **SPY over 2020-now** is the window most lifted by megacap concentration, so the beat-SPY floor there is a hard bar
  for diversifiers; showing the equal-weight S&P beside it, as v3.1 already asks, is the right fix.

## What was not checked

- The engines of docs/25-28 (swing books, ORB) beyond what docs/29 records.
- The options and news code (no history to test).
- Anything that needs market data. The cloud session has none, so the leveraged-ETF effect and break-even costs are
  untested.

## What has been applied (Toluwani's yes, Dec 4 2026, about 10:04 AM ET)

| Change | Status | Where |
|---|---|---|
| 1. Edge over SPY (alpha t, Sharpe-difference t) | done, protocol v3.2 | scripts/edge_stats.py, docs/29 (before/after: 2 -> 3 pass, none lost) |
| 2. Point-in-time paper log, CUSUM loss test | done | scripts/paper_orders.py, docs/28 |
| 3. Deflated Sharpe instead of the Monte Carlo gate | done, protocol v3.2 | scripts/edge_stats.py |
| 4. Code + data provenance, committed ledger | done (bookkeeping only) | scripts/run_guard.py, docs/ledger.csv (seeded from docs/29: 30 rows, 178 trials; old rows read "not recorded") |
| 7. Cost stress at 1x/2x/3x, break-even costs | done (reporting only) | scripts/cost_stress.py |
| 10. Unrounded gates | done in edge_stats; old batch scripts left as they ran | |
| 5, 6, 8, 9 | not started | 6 needs counted reruns on the server; 8 and 9 are rule changes still to ask |

Batches from 20 on call `run_guard.require_clean()`, `assert_not_run(...)`, store `provenance(...)` in the result JSON,
append their row with `record(...)`, and report `cost_stress.stress(...)` for every book. Tests:
tests/test_run_guard_cost_stress.py.

## Addendum: protocol v3.3 (Toluwani's yes, Dec 5 2026, 11:46 AM ET)

Profit factor (gross gains / gross losses) joins the pass rule as an added condition: on calendar-month returns since
2020 it must be >= 2.0 and above SPY's on the same days, with return a year above SPY's and the 2020-on worst drop
no worse than -20% (his card answer: beside Sharpe 1.2, not instead of it). Sharpe, the alpha-t bar, deflated Sharpe, cost stress and the
regime rule are unchanged. Reason and before/after in docs/29 ("Profit factor beside Sharpe"): profit factor and Sharpe
rank the 46 stored series the same at the top (rank correlation 0.91 monthly), a daily profit-factor bar would carry
no new information, and profit factor alone would promote two low-return books; no stored result changes tier.

## Addendum: protocol v3.4, the stock sample's end moves to the present (Toluwani's yes, Dec 7 2026, 2:24 AM ET)

Before: the stock search read bars and filings to 2025-06-30 and sealed 2025-07-01 on as a holdout, opened once per
candidate with marks written first (the exam rule). On Dec 7 2026 the one look happened for the stock candidates
(docs/29, "Holdout exam of the stock candidates": formd20_short held up at Sharpe 1.53 against its 0.75 mark; the two
mixes' legs were already compromised). After: that window is spent for every book named there and for any mix of
them, and the sample runs to the last complete month (2026-11-30 at the fold-in; scripts/sample26.py names the end,
the pool folder research/wide_clean26 and the ETF folder research/etf26). Batches registered from this point read the
new folders and cut at that end; their walk-forward, alpha-t bar, deflated Sharpe, cost stress, regime, profit-factor
and recency rules are unchanged, and the recency window still starts 2020-01-01 (now 83 months instead of 66). The old
folder research/wide_clean is untouched, so every stored series still rebuilds. Pool membership is frozen at the
batch 21 clean pool's list; names that first listed after June 2025 enter at a future pool rebuild (a data step, said
plainly in each result that it matters to). There is no sealed holdout any more for stocks: the forward paper record
(scripts/paper_track.py) is the exam for every candidate, and a book's holdout months may never be quoted as unseen
evidence for it again. The fold-in itself is a data step (scripts/fold_in_2026.py, 0 trials, fingerprint in docs/29)
and changes no stored result or tier. Futures keep their own sealed holdout (their protocol change of Dec 7).

## Soft drop tier (Dec 8 2026, Toluwani's yes after the before/after in docs/29 "Drop tier report result")
Protocol v3.3 tiers gain "passes (soft drop)": every pass mark met except a worst drop (2020-on, or a crash window)
between -20% and -25%. Such a book may be paper-traded (auto-paper rule applies, exam drop steps use the same band) but
never traded with real money until its paper record confirms, and live sizing halves while it is more than 15% under its
peak. A full pass keeps the -20% guard. Scorer: scripts/drop_tier_report.py re-grades stored results; new batches report
the soft label beside tier_v33.
