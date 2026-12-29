# 29. The edge search: limit entries and fewer, better setups (pre-registered)

Toluwani asked (Dec 3) for limit entries and fewer, better setups, tested side by side, and to keep trying
changes until a good edge turns up. This doc fixes how that search runs *before* it runs, so trying again
can't quietly turn into overfitting. Code: `abg/research_bot/search.py`, `families/orb_plus.py`, and the limit
fill in `paper.py`. Research, not a signal.

## Why

The plain opening-range breakout (ORB, 2020 to Dec 3 2026, 20 names, 11,941 out-of-sample trades) made +0.03R a
trade before costs and lost -0.03R after them, passing 2 of 8 bars. Costs run about 0.06R a trade at that trade
count. That leaves two ways to fix it:

1. **Pay less to get in.** Place a buy limit at the opening-range high, live for 6 bars (30 minutes), instead of
   buying at market on the next open. It pays no spread or impact on the way in; only the 0.5 bps fee allowance is
   charged.
2. **Trade only the better breakouts:**
   - gap days, where the open is at least 1% above the prior close
   - heavy opening volume, where the opening range trades at least 1.5x or 2x its 20-session average
   - SPY agreeing, where SPY is above its own open at that bar

## How the limit fill is modelled (honestly)

- **Ideal record:** the order fills at the limit when a bar touches it.
- **Realistic record:** it fills only when a bar trades *strictly through* the limit, at the better of that bar's
  open and the limit. A touch that never trades through is a missed trade. The ideal record keeps it, but the
  realistic record has no trade.
- Unfilled orders are counted. The fill rate is shown for every variant.
- **Adverse selection is not assumed away.** The breakouts that come back to the level are kept, losers included.
  A stop hit inside the fill bar counts as a stop.
- **Random baselines** carry the same limit distance and lifetime as the real signals.

## Rules of the search (fixed now)

1. **Pre-registration.** Each batch's spec gets a fingerprint (SHA-256 of the variants, grids, windows and holdout
   bars). The fingerprint is written below and committed before the run. `search run N` refuses a batch whose spec
   no longer matches. A batch can't run twice.
2. **Search window: 2020-01-01 to 2025-06-30.** Every variant goes through the same tester and the same eight
   bars (docs/28 6.5): 4-fold walk-forward, random entries, shuffled bars, deflated Sharpe, keeps half the ideal
   edge, months positive, and capacity.
3. **Every trial counts.** Every grid point of every variant in every batch goes into the ledger
   (`<data>/research_bot/search/ledger.json`). Each variant's deflated Sharpe corrects for *all* trials so far,
   not only its own.
4. **Holdout window: 2025-07-01 to the latest bar.** It stays untouched. A variant that passes all eight bars in
   the search gets one holdout run, at its last chosen parameters, unchanged. It counts as found only if the
   holdout gives:
   - at least 50 trades
   - t ≥ 2 after costs
   - realistic mean R ≥ half the ideal mean R
   - better than 95% of random entries
5. **At most 3 batches.** Batches 2 and 3 may use what batch 1 showed, but they're registered here before they
   run, and their trials count too. If nothing passes after batch 3, the result is **"no edge found in this
   search"**, with every result shown.
6. **Amendment, Dec 3 2026, written before batch 2 ran.** A later batch may bring data no earlier batch read: new
   names, or earlier years of the old names (from 2016-01-04). It names that data in its spec, so the fingerprint
   covers it, and it never reads a name inside a window an earlier batch already searched. Rule 2's window still
   holds for any name a batch has read. The holdout in rule 4 is the same for every name and is not touched.

## Batch 1 (registered Dec 3 2026)

Each variant is tried with a 2R target and with no target (out at the close), which is 2 trials per variant.
That makes 14 trials in all.

| Variant | Entry | Filters |
|---|---|---|
| orb_base | market | none: the baseline, rerun on the search window |
| orb_retest | limit at the range high, 6 bars | none |
| orb_gap | market | gap ≥ +1% |
| orb_rvol | market | opening-range volume ≥ 2x |
| orb_quality | market | volume ≥ 1.5x, SPY above its open |
| orb_quality_retest | limit | volume ≥ 1.5x, SPY above its open |
| orb_gap_quality_retest | limit | gap ≥ +1%, volume ≥ 1.5x, SPY above its open |

Batch 1 fingerprint: `6d07581c7bd76f28`

## Results

### Batch 1 (run Dec 3 2026, finished about 3:10 PM ET, at 18838f0): nothing passes

Search window 2020-01-01 to 2025-06-30, 20 liquid names, after costs. 14 trials counted (7 variants, 2 targets each). The holdout is untouched.

| Variant | Trades | Mean R after costs | t | Mean R before costs | Fill rate | Bars passed |
|---|---|---|---|---|---|---|
| orb_base | 9,090 | -0.0180 | -1.82 | +0.0531 | 100% | 2 of 8 |
| orb_retest | 6,903 | +0.0125 | 1.06 | +0.0622 | 75.9% | 4 of 8 |
| orb_gap | 1,227 | -0.0051 | -0.21 | +0.0380 | 100% | 3 of 8 |
| orb_rvol | 406 | +0.0217 | 0.62 | +0.0443 | 100% | 3 of 8 |
| orb_quality | 757 | +0.0321 | 1.22 | +0.0566 | 100% | 4 of 8 |
| orb_quality_retest | 560 | +0.0518 | 1.57 | +0.0661 | 74.0% | 5 of 8 |
| orb_gap_quality_retest | 162 | +0.0128 | 0.22 | +0.0268 | 76.1% | 3 of 8 |

What it says:
- **The limit entry works as designed.** It turned the plain breakout from a loss into a small gain by keeping about 0.03R of cost, at a 76% fill rate. The unfilled quarter did not carry the edge away.
- **The volume and SPY filter adds more.** With the limit entry it keeps 78% of its pre-cost edge (+0.052R of +0.066R).
- **The gap filter hurts**, alone and stacked. It is dropped.
- **Nothing is proven.** The best variant has t 1.57 on 560 trades, under the bar of 2 before the multiple-testing correction. It is promising, not found, and it does not go to the holdout or to paper trading.
- **Against the Sharpe 1.2 target:** no day book yet, so this adds nothing to it.

## Batch 2 (registered Dec 3 2026, before it runs): the same rules on data batch 1 never saw

Toluwani asked to widen the sample and the methods until we either find what works or narrow it down. Batch 1's best variants were short of the bars on few trades, so the honest next step is more data, not more tuning. Batch 2 changes no rule and adds no filter.

**What runs:** the three batch 1 variants that kept an edge after costs, with the same two targets (2R and none). That is 6 trials, added to the 14.
- `orb_retest_b2`: limit entry at the range high.
- `orb_quality_b2`: volume 1.5x and SPY agreeing, market entry.
- `orb_quality_retest_b2`: volume 1.5x, SPY agreeing, limit entry. This is the candidate.

**What data:** only bars no batch has read.
- **Unseen names:** 60 S&P names, 2016-01-04 to 2025-06-30. They were picked by a fixed rule, not by results: the desk's built-in list minus batch 1's 20 names, sorted by ticker, then 60 taken evenly across it. The list is in the spec and under the fingerprint.
- **Unseen years:** batch 1's 20 names, 2016-01-04 to 2019-12-31 only.
- **SPY** is read for the market filter over the whole window and is not traded in this batch.

**What stays the same:** the eight pass bars, the cost model, the limit fill model, the deflated Sharpe corrected for all 20 trials, and the holdout (2025-07-01 on, never read, one run only for a variant that passes 8 of 8).

**What to know before reading the result:**
- The plain breakout (v1, before the search) was tested on the old names' earlier years. The filtered and limit-entry variants were not.
- The new names are today's large companies, so the list has survivorship bias, as batch 1's did.
- In the shuffle test the stock's bars are shuffled and SPY's are real. In batch 1 SPY was among the shuffled names.
- If the candidate's edge is real at batch 1's size (+0.05R, about 0.78R a trade of noise), about 3,000 trades should show t above 3. If it is not there on this sample, the batch 1 result was luck and the ORB line stops.

Batch 2 fingerprint: `fed3b68e2c20c3d9`

## Overlay: shortlist test 1, the leverage overlay on vol-managed SPY (registered Dec 3 2026)

Toluwani approved testing the research shortlist on Dec 3, starting with this one. That approval covers the test
only, not a change to the rules. The source is `research/edges/Replicable equity edges for DAISY.md`, priority 1.
The code is `scripts/overlay_test.py` and the results go to `~/overlay_test.json`.

**Rule.** It is fixed in advance and has no fitted scaling constant.

- **Exposure.** Exposure is the median of all past 21-day SPY volatilities up to yesterday, divided by today's
  21-day volatility. It is capped at **1.5x** in one trial and **2.0x** in the other, so this is 2 trials.
- **Trend gate.** Exposure goes above 1.0x only while SPY is above its 200-day average.
- **Changing exposure.** Exposure comes down the next session. It goes up only at a month end.
- **Timing.** A decision on the close of day t is traded on the close of t+1.
- **Costs and financing.**
  - Switching costs 12 bps per unit traded, twice the desk's assumption.
  - Cash earns the 3-month T-bill (FRED DTB3).
  - Borrowing costs the T-bill plus 1.5% a year. A stress line at T-bill plus 3% is shown but not judged.
- **Window.** SPY from Feb 1993. Both SPY and the overlay are scored from the first day the overlay can hold
  anything.

**Pass rule.** The overlay must pass all four:

1. Its Sharpe beats SPY's by at least 0.05 in the first half of the sample.
2. It does the same in the second half.
3. Its worst drawdown is 60% or less.
4. From 2009 on, its CAGR is no more than 2% a year below SPY's.

**What is reported.** CAGR and worst drawdown always appear together. Constant 1.5x and 2x leverage are shown
for reference; they are not counted as trials.

Overlay fingerprint: `df7572ac56024ee5`

### Overlay result (run Dec 3 2026, 2:48 PM ET): fails, 1 of 4 checks at both caps

Both the overlay and SPY are scored from 1994-03-02 to 2026-12-03, with T-bill financing.

| | CAGR | Vol | Sharpe | Worst DD | Sharpe gain, 1st / 2nd half | CAGR vs SPY since 2009 |
|---|---|---|---|---|---|---|
| SPY | 10.75% | 18.8% | 0.506 | -55.2% | | |
| Cap 1.5x | 8.65% | 13.1% | 0.508 | -38.2% | +0.002 / -0.063 | -3.6%/yr |
| Cap 2.0x | 8.62% | 13.5% | 0.497 | -38.2% | -0.002 / -0.086 | -3.6%/yr |
| Constant 2x (reference, no rule) | 13.76% | 37.6% | 0.466 | -88.4% | | |

The overlay cut the drawdown by about a third but added no Sharpe. It averaged only 0.90x to 0.93x exposure. It was levered 35% of the time, but every cut lasted until the next month end, so it lagged SPY by 3.6% a year after 2009. Constant 2x shows the cost of leverage without a rule: 14% a year with an 88% drawdown. Per the rules this is one family and two counted trials. A changed rule would be a new registration, not a retune of this one.

## Overlay v2: registered Dec 3 2026, after v1 failed

Overlay v1 sat under 1x most of the time and re-levered only at month ends. Toluwani asked to keep pushing for an edge against the market, and said the caps are soft. v2 changes the design on purpose. Because it was designed after seeing v1's results, its 2 trials are new and counted on top of v1's 2.

**The rule:**
- **Normal state:** 1.0x SPY.
- **When it de-levers:** when 21-day volatility is at or above the 75th percentile of all past 21-day volatility, exposure drops to median ÷ current volatility, never above 1x.
- **When it levers:** only when volatility is at or below the 25th percentile and SPY is above its 200-day average. Exposure then rises to median ÷ current volatility, up to the cap.
- **Trend gate:** under the 200-day average, exposure is never above 1.0x.
- **Timing:** cuts apply the next session. Increases happen only on the week's last session.
- **Caps:** 2x and 3x. These are soft: the rule decides how much leverage, and the cap only bounds it.
- **Unchanged from v1:** timing lag, 12 bps switching cost, T-bill financing plus 1.5% (stress line plus 3%), start in Feb 1993, and the same four pass checks.

The 3x arm must also keep its worst drawdown at 60% or less.

Overlay v2 fingerprint: `2baef5c4bf29d6d9`

### Overlay v2 result (run Dec 3 2026, 3:13 PM ET, at 7302e6e)

It fails 1 of 4 checks at both caps. Only the drawdown check passes.

| | CAGR | Sharpe | Worst drawdown | CAGR since 2009 | Sharpe gain, first / second half | Average exposure | Time levered |
|---|---|---|---|---|---|---|---|
| SPY (from 1994-03-08) | 10.73% | 0.505 | -55.2% | 14.49% | | 1.00x | |
| v2, cap 2x | 8.32% | 0.452 | -48.6% | 11.55% | -0.076 / -0.097 | 0.995x | 20.3% |
| v2, cap 3x | 8.15% | 0.439 | -48.6% | 11.34% | -0.082 / -0.121 | 1.007x | 20.3% |
| Constant 2x (reference) | 13.73% | 0.465 | -88.4% | | | 2.00x | |

With financing at T-bills plus 3%, the CAGR is 8.09% (2x) and 7.91% (3x).

What it says: v2 did worse than v1 on Sharpe in both halves. Two overlay designs, 4 trials, and neither beats SPY on risk-adjusted return. Timing leverage on SPY with volatility and the 200-day average is not an edge in this data. No third overlay is registered here; any further leverage work waits for the plan from the research pass on risk-adjusted returns, and its trials are counted on top of these 4.


## ETF trend book (book B of the Sharpe plan): registered Dec 3 2026, before it runs

**Why.** Toluwani's standing goal is a terminal-wide Sharpe of at least 1.2, out of sample and after costs. The plan (`research/sharpe-plan/plan.md` in the project files) shows that long-only stock books cannot get there together, because they all move with the market. It needs books that do not. Toluwani said yes on Dec 3 to testing ETFs and short selling, on paper only. This is the first such book. The code is `scripts/trend_book_test.py`.

**The rule.** It is fixed in advance. Every setting is a round, standard one, and none was fitted.
- **Universe:** nine ETFs the desk already stores: SPY, IWM, EFA, EEM (stocks), IEF, TLT (Treasuries), GLD (gold), HYG, LQD (credit). An ETF joins once it has 273 sessions of history. Commodities are not in data.
- **Signal:** at each month end, for the 12-month and the 3-month look-back, +1 if the ETF's total return beat T-bills over that stretch, else -1. The signal is the average of the two: +1, 0 or -1.
- **Size:** each ETF gets the same risk: signal x (10% ÷ its 63-day volatility) ÷ the number of ETFs live. Total long plus short is capped at 2.0x.
- **Two arms, 2 trials:** `long_short` (short when the trend is down) and `long_flat` (cash instead of shorts).
- **Timing:** decided on the month-end close, traded on the next session's close. Positions drift in between.
- **Costs:** 12 bps per unit traded. Shorts pay 0.5% a year to borrow and earn T-bills on the proceeds. Cash earns T-bills. Borrowing above 1x long costs T-bills plus 1.5% a year.
- **Window:** from the first day five ETFs are live to 2025-06-30. The holdout from 2025-07-01 is the same one the edge search keeps, and the run does not read it.

**Pass rule, from the plan, all three:**
1. Sharpe after costs of 0.4 or more.
2. Correlation of its monthly returns with SPY's of 0.2 or less.
3. A positive month in at least 5 of SPY's 10 worst months.

**Also reported, not judged:** both halves, worst drawdown, the t-stat of its monthly excess return, average exposure, turnover, and each year.

**If an arm passes,** it gets one holdout run (2025-07-01 on). That window is about 17 months, so it can only catch a broken book, not prove one. The book then waits for the combine step (P4) and for Toluwani's yes before anything is paper-traded.

**Trial count after this:** 41 (docs/26) + 4 overlay + 14 edge search batch 1 + 6 batch 2 + 2 here = 67.

Trend book fingerprint: `4d87b049715b2d8c`

### Result (run once, Dec 3 2026, 3:47 PM ET, at 1b65d6d): both arms fail

Window 2003-09-03 to 2025-06-30 (262 months), all 9 ETFs present, after costs. SPY over the same window: 10.64% a year, Sharpe 0.545, worst drop -55.2%.

| Arm | Return a year | Vol | Sharpe | Worst drop | Corr with SPY (monthly) | Up in SPY's 10 worst months | Halves (Sharpe) | Checks |
|---|---|---|---|---|---|---|---|---|
| Long and short | 3.18% | 5.58% | 0.296 | -8.9% | -0.088 | 8 | 0.576 / 0.023 | 2 of 3 (fails Sharpe) |
| Long or cash | 3.90% | 4.68% | 0.493 | -8.8% | 0.338 | 4 | 0.768 / 0.238 | 1 of 3 (fails correlation and worst months) |

Also reported: t-stat of the monthly excess return 1.60 and 2.81; average gross exposure 0.71 and 0.53; turnover 4.8 and 3.1 times a year.

**Reading.** Neither arm passes, so there is no holdout run and no trend book. Both lost most of their Sharpe in the second half of the window. Against the 1.2 goal: the plan needs books near 0.6 each, and this one is at 0.30 with no edge in the recent half. The long and short arm did what a hedge should (it moved against SPY and was up in 8 of SPY's 10 worst months), so a hedge role in the combine step (P4) is an open question, but only as a new registered test with its own trial count. This result is not rescued.

## Mix of books (a diagnostic, registered Dec 3 2026 before it ran)

Toluwani asked whether a mix of the books has been tested, and for a Monte Carlo beside it. It had not been. This
measures the return streams we already have, together. **It is a diagnostic, not a strategy:** every part below has
failed or not finished its own test, so a good-looking mix here proves nothing by itself and nothing is traded on it.
What it can show is whether the parts help each other enough to be worth combining once some of them pass.

**Streams** (monthly, after each stream's own costs, `scripts/book_mix.py`):

| Stream | What it is |
|---|---|
| core | SPY with the volatility-managed overlay v1 at the 1.5x cap, exactly as tested |
| momentum | the 12-1 momentum book alone with the crisis book on, under the live rules (as audited in docs/25) |
| trend_ls | the ETF trend book, long and short, as it ran (above) |
| orb | the best opening-range variant of batch 1 (`orb_quality_retest`): each month's total R at 0.5% of equity risked a trade, cash in T-bills |
| system | everything the live desk runs today. Comparison only: it already contains the momentum book |
| spy | SPY. Comparison only |

**Blends, 4 trials:** "three" = core + momentum + trend_ls (from 2017). "four" adds orb (a shorter window, from orb's
first month). Each with equal weights and with equal-risk weights (1 / trailing 24-month volatility, known a month
ahead; equal weights until 12 months exist). Rebalanced monthly, 5 bps on the weight moved.

**Reported:** each stream alone, the correlation matrix, and for each blend its return, volatility, Sharpe over
T-bills, worst month-end drop, both halves of the window, the gain over the best single book and over SPY, and the
gap to the 1.2 goal.

**Monte Carlo (an estimate, not a forecast):** 5,000 one-year paths drawn from the blend's own months in blocks of
6, the same months for every book so the links between books are kept, at the blend's latest weights. Three cases
for the edge of the books other than the core: as measured, half of it (the base case, because a searched edge is
usually overstated), none of it (stress). For each: the spread of the one-year Sharpe, the worst drop, and the odds
of beating SPY, beating the best single book, a losing year, and a Sharpe at the goal. A one-year Sharpe from 12
months is noisy by nature.

**The holdout stays locked.** The window ends 2025-06-30. No part has passed its own test, and reading the holdout
for a diagnostic would spend the one honest exam every later book needs. In place of it, both halves of the window
are reported.

**Trial count after this:** 67 + 4 = 71.

Book mix fingerprint: `5a62111046e279b2`

## Composite score (book C of the Sharpe plan): registered Dec 3 2026, before it runs

`scripts/composite_test.py`. A slow stock score built on the SEC annual records (`scripts/edgar_facts.py`, 500 of
503 names, values as first filed), tested two ways. Every number was fixed before the run and none is fitted.

**Universe.** The S&P core stocks in the store, each from the day it has 273 sessions of prices and a usable SEC
record. These are today's index members, so survivorship flatters both arms. For that reason the long-only arm is
judged against the equal-weight average of the same names, not against SPY.

**Point in time.** At a month end a record counts only if its 10-K reached the SEC before that day and its fiscal
year end is under 550 days old.

**The score.** Four parts, each a rank from 0 to 1 inside the stock's own sector (a sector with fewer than 8
ranked names is ranked against everyone). The score is the plain average of the parts a stock has; it needs
momentum and two of the other three.

| Part | Measure |
|---|---|
| momentum | return from 252 sessions ago to 21 sessions ago |
| profitability | gross profit / total assets (revenue minus cost of revenue when gross profit is missing; not in data for banks and insurers) |
| value | book equity / market value, where market value is the public float on the 10-K cover carried forward with the stock's return; negative book equity is not in data |
| low asset growth | minus the change in total assets from the prior fiscal year |

**Two arms, 2 trials.** `long_only`: the 30 best scores, equal weight, a holding stays until it leaves the best
60. `market_neutral`: long the best fifth and short the worst fifth, equal weight in each leg, a name stays until
it leaves the best (worst) two fifths; the short leg is sized so the legs' trailing 252-day betas to SPY cancel,
kept between 0.5x and 1.5x of the long leg.

**Timing and costs.** Decided on the month-end close, traded on the next session's close. 12 bps per unit traded;
shorts pay 1.0% a year to borrow and earn T-bills on the proceeds.

**Pass (all three for an arm).** The t bar is the ledger's: with 71 trials counted and these 2, it is 3.40.

| Arm | 1 | 2 | 3 |
|---|---|---|---|
| long_only | at least 1% a year over the equal-weight universe, after costs | t of the monthly return over that universe above 3.40 | Sharpe at or above that universe's |
| market_neutral | Sharpe after costs of 0.4 or more | monthly correlation with SPY and with the ETF trend book within -0.2 to 0.2 | t of the monthly return over T-bills above 3.40 |

**Known limits, written before the run.** XBRL records start around 2009 to 2011, so the window is about 14 years
and a t of 3.40 needs a Sharpe near 0.9; a real but modest edge can fail this bar. The sector map is today's. The
float understates companies with large insider holdings. Net share issuance is left out because the store has no
split history. The holdout (2025-07-01 on) is not read; one holdout run exists for an arm that passes.

**Trial count after this:** 71 + 2 = 73.

Composite fingerprint: `4c7a27d8156585f0`

## News archive (data only, no trial yet; Dec 3 2026)

`scripts/news_archive.py` starts the data for the news-sentiment book (plan: project files,
`research/news-data/plan.md`). Version 1 is professional news plus SEC filings, with no chatter and no paid data
(Toluwani, Dec 3). `forward` stores the last 3 days from Alpaca (Benzinga), Polygon and Finnhub and each company's
8-Ks; `backfill` pulls Alpaca's history from 2015 and the older 8-Ks. Every row keeps the vendor's publish time and
the time this job first saw it, is written once, and a changed headline is logged, not overwritten. Item 2.02 8-Ks
are flagged as earnings releases; the release text (Exhibit 99.1) is not fetched yet. Untested: the SEC acceptance
time zone and Alpaca's `created_at` as a first-publish time must be checked on a sample before any back-test. The
scoring model and the two arms are not registered yet, so the trial count stays at 73.

## Rules batch 1: registered Dec 3 2026, before it runs

`scripts/rules_batch.py`. Four changes to the desk's own rules that the Dec 3 audit named as likely drags, each
tested alone against the rules as they stand on `next` (F3 applied). Nothing here changes a rule: a variant that
passes goes to Toluwani with its before-and-after for a yes or no.

| Variant | Change |
|---|---|
| crisis_off | no crisis mode at all (this is F4; so far measured on the full period only) |
| crisis_short | crisis mode keeps its triggers; its minimum stay falls from 10 sessions to 3 |
| hold_through_regime | trend pullback and mean reversion stop selling everything when the regime turns risk-off or crisis; their own exits and stops still apply and no new entries are made while it lasts |
| weekly_momentum | the 12-1 momentum book rebalances on each week's last session, not only at month end |

Two new switches make this possible (`exit_on_regime`, `clock`); both default to the live behaviour.
**Not in this batch:** entries on live prices. Daily bars cannot test them (stops already fill inside the day in
the engine), so they stay untested until the Signals live look has collected enough days.

**Method,** the same as the F3 test in docs/25: the S&P core panel, the last 10 years, costs as configured, a full
run split at 2021 and the anchored walk-forward from 2021. Today's index members. There is no untouched holdout
for the desk's rules, because docs/25 and docs/26 already read this window.

**Pass (all three, against the baseline measured in the same run):** walk-forward Sharpe higher by 0.05 or more;
walk-forward worst drawdown no more than 2 points deeper; full-run Sharpe higher both before 2021 and from 2021.

**Trial count after this:** 73 + 4 = 77.

Rules batch 1 fingerprint: `eca92ea34882fe5c`

### Composite score result (run once, Dec 3 2026, 5:11 PM ET, at ed8e6ce): both arms fail

Window 2010-03-02 to 2025-06-30, 184 months, 497 names (496 with SEC records, a median of 429 scored each month).

| | Return a year | Volatility | Sharpe | Worst drop | Bars |
|---|---|---|---|---|---|
| long_only (30 names) | 15.34% | 19.82% | 0.754 | -43.9% | 0 of 3 |
| equal-weight universe (same names) | 17.22% | 18.13% | 0.895 | -38.0% | |
| SPY | 13.89% | 17.39% | 0.760 | -33.7% | |
| market_neutral | -2.09% | 6.68% | -0.480 | -46.9% | 1 of 3 |

- **long_only:** 1.88% a year behind the equal-weight universe (t -0.82), with a lower Sharpe. It beats SPY's return
  only because every name is a survivor; against its fair benchmark it loses. Halves 1.018 and 0.558.
- **market_neutral:** loses money in both halves (-0.432, -0.525), t over T-bills -1.68. Its only pass is low
  correlation (SPY -0.133, trend book -0.060). Average hedge 0.963, gross 1.98, turnover 4.9 times a year.
- **One thing did not run as intended.** The store holds no sector map on the test copy (`sectors_known: 0`), so
  every rank fell back to the whole universe, as the registered rule says it does for a group under 8 names. The
  result is therefore for plain ranks, not ranks inside each sector. A sector-ranked version would be a new
  registered trial, not a rerun.
- **Against the 1.2 goal:** this book adds nothing. No holdout run. Trials counted stay at 77.

### Mix of books result (run once, Dec 3 2026, about 5:20 PM ET, at ececd70): no mix helps

| Blend | Window | Return a year | Volatility | Sharpe | Worst drop | Gap to 1.2 | Best book alone | SPY, same window |
|---|---|---|---|---|---|---|---|---|
| three, equal | 2016-12 to 2025-06 (103 months) | 5.67% | 7.57% | 0.467 | -12.4% | -0.733 | core 0.771 | 0.803 |
| three, equal risk | same | 5.25% | 6.05% | 0.498 | -10.4% | -0.702 | core 0.771 | 0.803 |
| four, equal | 2021-02 to 2025-06 (53 months) | 5.77% | 5.45% | 0.473 | -4.4% | -0.727 | core 0.607 | 0.700 |
| four, equal risk | same | 5.99% | 4.79% | 0.572 | -4.4% | -0.628 | core 0.607 | 0.700 |

- **Every blend has a lower Sharpe than the core book alone and than SPY** over its own window, and returns 8 to 9
  points a year less than SPY. What the blends buy is a much smaller drop (4% to 12% against SPY's 24% to 25%).
- **Why:** mixing only lifts a Sharpe when the parts each earn something. Momentum alone earned a Sharpe of 0.004
  and the trend book 0.342 (0.057 in its second half), so they dilute the core more than they diversify it.
- **The parts do move differently**, which is the useful finding: core with trend_ls 0.02 (-0.278 from 2021), orb
  with SPY -0.003, trend_ls with SPY -0.217 to -0.434. Core with momentum is 0.608 and core with SPY 0.877 to 0.928.
- **Monte Carlo, as measured:** odds of a one-year Sharpe at 1.2 are 22% to 24%, which is the noise of a single
  year around a true Sharpe near 0.5, not evidence of 1.2. The mix beats SPY's return in 16% to 23% of years and
  has the smaller drop in 89% to 99%. A losing year: 9% to 20%.
- **Against the 1.2 goal:** the goal needs several books that each earn about 0.6 with correlations near 0.1. We have
  the low correlations and one book near that level (the core, which is mostly SPY). Trials counted stay at 77.

## The standard Sharpe table (Toluwani, Dec 3 2026): reporting only

Every test from here on prints its Sharpe for this year, last year, the last 5 years and the last 10 years, for the
book and for its benchmarks (`scripts/sharpe_windows.py`). It judges nothing: the pass bars stay the registered ones.

- **The holdout stays sealed.** It starts 2025-07-01, so "this year" (2026) reads "sealed" and "last year" (2025)
  covers January to June only, marked as the open part. The 5 and 10 year windows end 2025-06-30. The sealed cells
  fill in only for a variant that passes every bar and earns its one holdout run.
- **Each cell carries its uncertainty.** The standard error of a Sharpe over T years is about sqrt((1 + S*S/2) / T):
  about 1.0 for one year (1.4 for a half year), 0.45 for five years, 0.32 for ten. A one-year Sharpe of 1.5 and one
  of 0.0 are therefore not reliably different; the 10-year column carries the most weight.
- A window the data does not cover reads "not in data".
- `python scripts/sharpe_windows.py` prints the table for every stored book series beside SPY.

## Composite score, wide pool: registered Dec 3 2026, before it runs

Toluwani asked for the composite on a wider range of companies than today's S&P 500 survivors, not frozen at one
date. `scripts/composite_wide_test.py`. The score, arms, timing, costs and pass bars are those of the first run.

- **Pool:** every US common stock Alpaca lists on NYSE, NASDAQ or AMEX, active or no longer trading (share classes,
  warrants, rights and units left out). At each month end a stock is eligible with 273 sessions of history, a close
  of $5 or more, and a median of $1 million or more traded a day over the last 20 sessions. Later listings join when
  they qualify; a stock that stops trading counts while it traded, earns nothing after its last bar and leaves at the
  next month end.
- **Data:** Alpaca daily bars (adjusted) 2018-06-01 to 2025-06-30; SEC company facts for every pool stock with an
  SEC ID; ranks inside ten broad groups built from each company's SIC code.
- **Window:** scored 2020-01-02 to 2025-06-30, about 66 months. The holdout is not read.
- **Benchmark:** the scored stocks of each month held equally, and SPY.
- **Bias that remains, stated now:** the SEC's ticker list covers companies listed today, so a company that died
  usually has prices but no record and cannot be scored or sit in the benchmark. The run counts those names.
- **Stated before the run:** 66 months cannot clear a t near 3.4 unless the Sharpe is near 1.5, so a fail on that
  bar alone is not evidence against the score. The row to read is long_only against the equal-weight pool.

**Trial count after this:** 77 + 2 = 79.

Composite wide fingerprint: `ae431f0e83dbc6fb`

## Risk rules batch: registered Dec 4 2026, before it runs

Toluwani asked whether study notes on one trader's risk method ("Learning from Johnny") could feed the strategy.
`scripts/risk_rules_batch.py`. Five rules the stock back-test can carry, each tested alone on both swing books
(trend pullback and mean reversion), one fixed setting each, no grid. Switches live in
`SwingBook.risk_overlays` (abg/tradebook/stocks/books.py) and are off unless a variant sets them.

| Variant | The note | The setting |
|---|---|---|
| dead_time | "a dead range means close" | trend pullback: exit after 10 sessions if not up 0.5 ATR; mean reversion: after 3 if not above entry |
| tranche_exit | partial sales at set levels | sell half the first time the close reaches 1x the initial risk |
| scale_in | a starter piece, add on confirmation | buy half; add the rest once after 2 sessions, only if the close is above the entry |
| run_lock | re-hedge after a big run | after a run of 2x the initial risk, raise the stop to lock 1x (stock stand-in for buying puts) |
| skip_earnings | avoid earnings inside the window | no entry when an 8-K item 2.02 falls inside the book's maximum hold; needs the 8-K backfill, else "not in data" and not counted |

- **Not testable here** (no options history, docs/27 R7): buy options only when IV is low, the spread check, roll 30
  days before expiry, roll at equal dollars, strangles, put hedges. These are on the thesis and test-pitch cards as
  an untested risk checklist (abg/stocks/riskcheck.py).
- **Window:** S&P core panel, 2015-07-01 to 2025-06-30. Full run split at 2021; anchored walk-forward with the
  study's grid, test years 2021 to 2024. The holdout (from 2025-07-01) is sealed: no run reads it.
- **Pass (all three, against the baseline in the same run):** walk-forward Sharpe +0.05 or more; walk-forward worst
  drawdown no more than 2 points deeper; full-run Sharpe higher in both halves.
- **Reported:** the standard Sharpe table for baseline, each variant and SPY, against the 1.2 goal.
- **Stated now:** these change how trades are managed, not what is picked. The swing books are a small share of the
  terminal's risk, so even a pass is likely to move the whole-terminal Sharpe by a few hundredths, not toward 1.2 alone.

**Trial count after this:** 79 + 5 = 84 (79 + 4 if skip_earnings has no calendar).

Risk rules batch fingerprint: `723bfb29507665b6`

### Risk rules batch: result (run Dec 4 2026, 4,258 s, 528 names, 7,403 baseline trades)

Nothing passes. Every variant fails "both halves": none beats the baseline before 2021, so no rule changes.
The 8-K calendar was in place, so skip_earnings ran and all five count. **Trials counted: 84.** Holdout not read.
Baseline here is the desk with crisis mode still on (the batch ran before crisis_off was applied on `next`).

| Row | WF Sharpe | Gain | WF worst DD | Before 2021 | From 2021 | Checks | Verdict |
|---|---|---|---|---|---|---|---|
| baseline | 0.355 | | -15.5% | 0.320 | 0.417 | | |
| dead_time | 0.419 | +0.064 | -14.2% | 0.296 | 0.425 | 2 of 3 | fails |
| tranche_exit | 0.331 | -0.024 | -15.2% | 0.323 | 0.406 | 1 of 3 | fails |
| scale_in | 0.416 | +0.061 | -12.1% | 0.303 | 0.442 | 2 of 3 | fails |
| run_lock | 0.360 | +0.005 | -15.8% | 0.325 | 0.411 | 1 of 3 | fails |
| skip_earnings | 0.323 | -0.032 | -14.3% | 0.264 | 0.415 | 1 of 3 | fails |

Standard Sharpe table (net of costs, over T-bills; 2026 sealed, 2025 = Jan-Jun only):

| Row | 2026 | 2025* | 5 years | 10 years |
|---|---|---|---|---|
| SPY | sealed | 0.43 | 0.80 | 0.68 |
| baseline | sealed | 0.03 | 0.31 | 0.15 |
| dead_time | sealed | 0.05 | 0.31 | 0.14 |
| tranche_exit | sealed | 0.04 | 0.30 | 0.14 |
| scale_in | sealed | 0.06 | 0.32 | 0.14 |
| run_lock | sealed | 0.03 | 0.31 | 0.14 |
| skip_earnings | sealed | 0.08 | 0.30 | 0.12 |

- **Read:** dead_time and scale_in improve 2021-2024 (walk-forward +0.06, shallower drawdown) but lose before 2021,
  so they look like a recent-years effect, not an edge. Selling half at 1R, locking gains and skipping earnings do
  nothing or hurt. Every row moves the 5 and 10 year Sharpe by 0.01-0.03.
- **Against the 1.2 goal:** no help. Trade management on the swing books cannot move the whole terminal; the gap is
  in what is held, not how trades are managed. The risk notes stay on the cards as an untested checklist only.
- Not re-run on the crisis-off desk: a rerun would be new trials, and none of the gains was large enough to justify it.

### Batch 2 result (run Dec 3 2026, finished about 7 PM ET, at ececd70): nothing passes; the ORB line stops

| Variant | Trades | Mean R | t | Mean R before fills and costs | Fill rate | Bars |
|---|---|---|---|---|---|---|
| orb_retest_b2 | 36,683 | -0.0719 | -15.75 | -0.0016 | 73.9% | 1 of 8 |
| orb_quality_b2 | 4,329 | -0.0568 | -5.28 | +0.0017 | 100% | 1 of 8 |
| orb_quality_retest_b2 (the candidate) | 3,016 | -0.0161 | -1.13 | +0.0278 | 69.7% | 3 of 8 |

On names and years no batch had read, the candidate's +0.05R from batch 1 became -0.016R on 3,016 trades. As
stated before the run, that makes the batch 1 result luck. 20 ORB trials are counted and no batch 3 is registered.
The holdout was not read. **Against the 1.2 goal:** the opening-range book adds nothing.

### Rules batch 1 result (run once, Dec 3 2026, finished about 7:30 PM ET, at ececd70): crisis_off passes

Window 2016-12-03 to 2026-12-03, 528 names. Walk-forward test years 2021 to 2025.

| | Full-run Sharpe | Before 2021 | From 2021 | Walk-forward Sharpe | Walk-forward return | Walk-forward worst drop | Up years | Verdict |
|---|---|---|---|---|---|---|---|---|
| rules as they stand | 0.350 | 0.381 | 0.352 | 0.286 | 2.16% | -15.5% | 2 of 5 | |
| crisis_off | 0.491 | 0.531 | 0.489 | 0.409 | 3.26% | -14.7% | 4 of 5 | passes 3 of 3 |
| crisis_short | 0.399 | 0.412 | 0.413 | 0.311 | 2.38% | -15.8% | 3 of 5 | fails (gain 0.025) |
| hold_through_regime | 0.357 | 0.388 | 0.359 | 0.289 | 2.18% | -15.5% | 3 of 5 | fails (gain 0.003) |
| weekly_momentum | 0.363 | 0.376 | 0.378 | 0.422 | 3.33% | -11.9% | 4 of 5 | fails (worse before 2021) |

- **crisis_off** is the only pass: the full-run worst drop is also smaller (-15.6% against -19.0%). No rule has
  changed; it waits for Toluwani's yes or no.
- **What the pass does not cover:** the window holds the 2020 and 2022 drops but nothing like 2008, the kind of year
  crisis mode exists for. It is one of four variants, on today's index members, on a window earlier studies read.
  Rules batch 2 below checks it on a longer history before the decision.
- **Against the 1.2 goal:** a repair, not an edge. The desk's Sharpe goes from about 0.35 to about 0.49.

### The standard Sharpe table for the books run so far (Dec 3 2026, 8:30 PM ET; plus or minus one standard error)

| | This year | Last year (Jan to Jun only) | 5 years to 2025-06-30 | 10 years to 2025-06-30 |
|---|---|---|---|---|
| SPY | sealed | 0.43 (±1.50) | 0.80 (±0.52) | 0.68 (±0.35) |
| composite_v1 long_only | sealed | 0.84 (±1.67) | 0.91 (±0.53) | 0.61 (±0.34) |
| composite_v1 market_neutral | sealed | 0.10 (±1.44) | 0.08 (±0.45) | -0.46 (±0.33) |
| etf_trend_v1 long_flat | sealed | 0.45 (±1.51) | 0.05 (±0.45) | 0.28 (±0.32) |
| etf_trend_v1 long_short | sealed | -0.81 (±1.66) | -0.07 (±0.45) | 0.05 (±0.32) |

No book is distinguishable from SPY on any window; the composite's long_only arm holds survivors (see its result).

### News archive backfill (finished Dec 3 2026, 971 seconds, 0 errors)

SEC filings: 158,499 rows from 1994, of which 42,110 are earnings 8-Ks, for 500 of 503 names. Alpaca news: 68,301
rows, but the earliest is 2026-04-29 although 2015-01-01 was asked for. Probed Dec 3, 8:39 PM ET: with our keys the
news endpoint returns nothing for AAPL in Jan to Feb 2019 and nothing for any name on 2017-06-01, and AAPL asked from
2015 starts at 2026-04-29. So the archive these keys can read begins there (about 7 months). News before that date
reads "not in data", no news back-test is registered, and the forward archive is the only free way to build history.

## Rules batch 2: registered Dec 3 2026, before it runs

`scripts/rules_batch_2.py`. One trial: `crisis_off` again, on the longest history the test store holds (up to 20
years, bars from 2005 where they exist), so the 2008 crash is inside the full run.

- **Halves:** before 2016 and from 2016. **Walk-forward:** anchored, first test year as early as five training
  years allow.
- **Pass (all four, against the baseline measured in the same run):** walk-forward Sharpe higher by 0.05 or more;
  walk-forward worst drawdown no more than 2 points deeper; full-run Sharpe higher in both halves; full-run worst
  drawdown no more than 2 points deeper.
- **Known limit:** only today's index members with bars that far back (about 446 names), so survivors flatter both
  rows alike. The run prints the window it actually got; if it does not reach 2008 the result says so.

**Trial count after this:** 84 + 1 = 85 (79 after the wide composite, 84 after the risk rules batch).

Rules batch 2 fingerprint: `6902d314ee450b53`

## ETF books batch 3: registered Dec 4 2026, before it runs

Toluwani asked (Dec 4) for a standing loop of new strategies aimed at the 1.2 goal. The plan (research/sharpe-plan)
says 1.2 comes from several books that move differently, not from one better stock signal, so this batch tries
cheap ETF and calendar books with low expected correlation to the desk. `scripts/etf_books_batch.py`. Every setting
is a round one from the literature; nothing is fitted.

| Book | Rule | Cost a side |
|---|---|---|
| overnight_spy | hold SPY from each close to the next open (auctions) | 0.75 bps |
| turn_of_month_spy | hold SPY on the last trading day of a month and the first three of the next | 0.75 bps |
| tlt_month_end | hold TLT on the last five trading days of each month | 2 bps |
| sector_mom_ls | 9 SPDR sectors, 12-1 month return: long top 3, short bottom 3, monthly | 3 bps |
| sector_rev_weekly | 9 SPDR sectors, last 5 sessions: long the 2 worst, short the 2 best, weekly | 3 bps |
| country_mom_ls | 18 country ETFs, 12-1 month return: long top 4, short bottom 4, monthly | 8 bps |
| lev_decay_pair | short SSO and SDS, half each, reset weekly (decay of daily-reset funds; crash risk) | 5 bps |
| risk_parity_3 | SPY, TLT, GLD by inverse 63-day volatility, scaled to 10% expected volatility, monthly | 2 bps |

- **Blends (one trial each):** `blend_candidates` is SPY plus every book that clears the candidate bars;
  `blend_all` is SPY plus all eight. Weights are inverse trailing-12-month volatility, the whole scaled to 10%
  expected volatility, gross capped at 2x, decided at a month end and traded the next close.
- **Accounting:** T-bills + weights x (ETF return - T-bills), less costs, borrow on shorts (0.5% a year; country
  ETFs 1%; SSO 1%; SDS 3%, an assumption, not a measured rate) and 1.5% a year on gross above 1x. Signal books trade
  on the close after the signal.
- **Data:** Alpaca daily bars adjusted for dividends, 2016-01-01 to 2025-06-30. Earlier store bars are spliced in
  for a symbol only if they match Alpaca's daily returns on the overlap (correlation 0.995+, gap under 0.3% a year),
  so books on SPY, sectors, TLT or GLD may reach back before 2016; the run prints where each starts. The holdout
  (from 2025-07-01) is not read.
- **Candidate bars (a book):** Sharpe after costs of 0.4 or more, positive in both halves, t of 2 or more.
  A book "clears the ledger bar" only with t of 3.47 or more (two-sided Bonferroni at 95 trials).
- **Pass (a blend, all four):** Sharpe 1.2 or more, 0.8 or more in each half, worst drop no deeper than -15%, and t
  of 3.47 or more. Only a passing blend earns its one holdout run.
- **Stated now:** these effects are published (turn of month 1987, Treasury month end 2000s, overnight drift
  2010s, sector and country momentum 1990s), so the years before publication flatter them. The 10-year column is the
  one to read. A blend that clears 1.2 here is still a back-test; the plan expects about a quarter to a half of it to
  vanish live.

**Trial count after this:** 85 + 10 = 95.

ETF books batch 3 fingerprint: `20fe62572619849c`

## Stock long-short batch 4: registered Dec 4 2026, before it runs

Three market-neutral stock books from the papers shortlist (research/papers), on a moving pool with no survivor
filter, plus one blend of every candidate so far. `scripts/stock_ls_batch.py`. Runs after batch 3, whose ETF bars
and candidate books it reads.

- **Pool:** the wide pool's Alpaca bars (every US common stock, active or no longer trading, 2018-06-01 to
  2025-06-30). Each month end: the 500 names with the largest median dollar volume over 20 sessions, close $5 or
  more, 273 sessions of history. A name that stops trading earns nothing after its last bar. A delisting loss after
  the last bar is not in data, which flatters the long leg of a reversal book (stated now).
- **Sector:** each month end, every pool name is matched to the SPDR sector ETF its last 252 daily returns
  correlate with most, with its beta to that ETF over the same days. Trailing data only.

| Book | Rule |
|---|---|
| resid_rev_weekly | 5-session sector-residual return: long the worst tenth, short the best tenth, weekly, next close |
| resid_mom_monthly | sector-residual return from 252 to 21 sessions back over its volatility: long best tenth, short worst tenth, monthly |
| bab_ls | beta to SPY over 252 sessions, shrunk 0.6/0.4 to 1: long lowest fifth, short highest fifth, each leg scaled to beta 1, monthly |
| blend_all_cands | SPY plus every book from batch 3 or 4 that clears the candidate bars, batch 3's blend rule |

- **Costs:** 5 bps a side, borrow 0.5% a year, 1.5% a year on gross above 1x, T-bills on the rest.
- **Bars:** batch 3's. A book is a candidate at Sharpe 0.4+, positive in both halves, t 2+. The blend passes at
  Sharpe 1.2+, 0.8+ in each half, worst drop no deeper than -15% and t of 3.48+ (Bonferroni at 99 trials).
- **Stated now:** the scored window is about six years (mid-2019 to mid-2025), so the t bar needs a Sharpe near 1.4.
  A book can be useful in a blend without clearing it alone.

**Trial count after this:** 95 + 4 = 99.

Stock long-short batch 4 fingerprint: `60f42a9fa3623f56`

### Composite score, wide pool result (run once, Dec 3 2026, about 9:40 PM ET, at c42a4d9): both arms fail

Pool: 8,838 Alpaca listings (1,281 no longer trading), 7,591 with bars, 5,908 ever eligible. 4,001 have SEC records;
1,182 have no SEC ID. Of the 712 eligible names that stopped trading before the end, only 17 have records, so dead
companies are almost entirely unscored and absent from the benchmark: the bias stated at registration is large.
A median of 2,129 names scored each month; 4,453 with a sector group. Window 2020-02-04 to 2025-06-30, 65 months.

| | Return a year | Volatility | Sharpe | Worst drop | Bars |
|---|---|---|---|---|---|
| long_only (30 names) | 4.76% | 30.33% | 0.218 | -42.1% | 0 of 3 |
| pool, equal weight (same scored names) | 7.01% | 26.76% | 0.288 | -41.2% | |
| SPY | 14.45% | 21.55% | 0.611 | -33.7% | |
| market_neutral | 0.03% | 8.55% | -0.264 | -19.2% | 0 of 3 |

- **long_only:** 2.25% a year behind its own pool (t -0.27), lower Sharpe, halves 0.257 and 0.173. Far behind SPY.
- **market_neutral:** flat, Sharpe negative in both halves (-0.381, -0.116), correlation with SPY 0.206 (bar 0.2).
- **Sharpe by window (± one standard error):** last year, January to June: long_only -0.75 (±1.63), pool -0.17
  (±1.45), SPY 0.43 (±1.50). Five years: long_only 0.35 (±0.46), pool 0.40 (±0.47), SPY 0.80 (±0.52),
  market_neutral -0.05 (±0.45). Ten years: not in data. This year: sealed.
- **Reading:** with sector ranks and a pool five times wider, the score still does not beat holding its own pool.
  That agrees with the first run, so the composite is closed in this form. The wider pool itself trails SPY badly
  in these years (large companies led), which is a fact about the pool, not about the score.
- **Against the 1.2 goal:** nothing added. No holdout run. Trials counted: 79 for this book.

### Rules batch 2 result (run once, Dec 3 2026, finished about 11:55 PM ET, at c42a4d9): crisis_off passes 4 of 4

Window 2006-12-03 to 2026-12-03, 528 names, so the 2008 crash is inside the full run. Walk-forward test years 2011
to 2025.

| | Full-run Sharpe | Before 2016 | From 2016 | Full-run worst drop | Walk-forward Sharpe | Walk-forward return | Walk-forward worst drop |
|---|---|---|---|---|---|---|---|
| rules as they stand | 0.408 | 0.583 | 0.286 | -24.5% | 0.328 | 2.63% | -20.9% |
| crisis_off | 0.508 | 0.584 | 0.462 | -18.5% | 0.425 | 3.56% | -15.9% |

- All four bars pass: walk-forward Sharpe +0.097, walk-forward worst drop 5 points smaller, both halves higher,
  full-run worst drop 6 points smaller.
- **How strong each part is:** before 2016, which holds 2008, the two are level (0.584 against 0.583) and the worst
  drop there is slightly deeper without crisis mode (-13.7% against -12.3%). The whole gain is from 2016 on. So crisis
  mode gave a little protection in the 2008 era and has cost much more than that since.
- **Limits:** today's index members only (survivors flatter both rows); 2008 is in the full run but not in the
  walk-forward test years, which start in 2011; positive years are 10 of 15 for both.
- No rule has changed. This goes to Toluwani for a yes or no. **Against the 1.2 goal:** a repair worth about 0.1
  of Sharpe on the desk, not an edge.
- **Decision (Toluwani, Dec 4 2026, 12:15 AM ET): yes, off on the test desk.** Applied on `next` in
  `configs/stocks.yaml`; the live site is unchanged.

### ETF books batch 3 and stock long-short batch 4 results (run once, Dec 4 2026, about 12:15 AM ET, at 9a9ec1c): nothing passes

Standard Sharpe table (holdout sealed; plus or minus one standard error; "last year" is Jan to Jun 2025 only):

| | Last year (open part) | 5 years to 2025-06-30 | 10 years to 2025-06-30 | Daily corr. with SPY | Candidate |
|---|---|---|---|---|---|
| SPY | 0.43 (±1.50) | 0.80 (±0.51) | 0.68 (±0.35) | 1 | |
| overnight_spy | -0.93 | 0.31 | 0.21 | monthly 0.53 | no |
| turn_of_month_spy | 0.10 | 0.28 | 0.27 | monthly 0.40 | no |
| **tlt_month_end** | 3.63 | 0.36 | **0.64 (±0.35)** | monthly 0.06 | **yes** (t 3.24, under the 3.47 bar) |
| sector_mom_ls | -0.41 | -0.21 | not in data | monthly -0.29 | no |
| sector_rev_weekly | 1.44 | -0.26 | -0.34 | monthly 0.09 | no |
| country_mom_ls | -1.99 | -0.76 | not in data | monthly -0.10 | no |
| lev_decay_pair | 0.45 | -0.28 | not in data | monthly -0.24 | no |
| risk_parity_3 | 1.20 | 0.36 | not in data | monthly 0.52 | no |
| blend_candidates (SPY + tlt_month_end) | 1.78 | 0.73 (±0.50) | **0.89 (±0.37)** | | fails 4 bars |
| blend_all | 0.87 | 0.06 | 0.25 | | fails |
| resid_rev_weekly (2019-08 on) | 1.28 | 0.27 | not in data | daily 0.21 | no (full 0.54, t 1.32) |
| resid_mom_monthly (2019-08 on) | 0.27 | 0.43 | not in data | daily -0.09 | no (full 0.41, t 1.00) |
| bab_ls (2019-08 on) | -0.22 | -0.34 | not in data | daily -0.22 | no |
| blend_all_cands (SPY + tlt_month_end, 2019-06 on) | | 0.77 (t 1.90) | | | fails 4 bars; SPY same window 0.71 |

- **Data:** the store's bars passed the total-return check for SPY (from 1993), TLT (2002) and five sector ETFs
  (1998); every other symbol starts in 2016. The wide pool gave 71 month ends and 1,080 names ever in the pool.
- **The one lead:** Treasuries held the last five trading days of each month made money in 23 of 24 years
  (2002 to mid-2025, worst year -0.5%) with almost no link to stocks. Its t of 3.24 is under the ledger bar of 3.47,
  so it does not pass, and the holdout stays sealed. With SPY it gives 0.89 over ten years against SPY's 0.68, and
  lost about 10% in 2008 against SPY's 37%.
- **Near misses with short data:** both sector-residual stock books earned about 0.4 to 0.5 with near-zero
  correlation to each other, to SPY and to the Treasury book, but six years cannot give a t of 2.
- **Dead:** sector and country momentum, weekly sector reversal, the leveraged-fund pair and low-beta long-short.
- **Against the 1.2 goal:** best blend 0.89 (ten years), gap -0.31. Trials counted: 99.

## Flow batch 5: registered Dec 4 2026, before it runs

Follows up batch 3's one lead (Treasuries held over the last five trading days of each month). `scripts/flow_batch5.py`.
Accounting, costs, splice check and holdout as batch 3. Needs batches 3 and 4 run (reads their daily returns).

| Trial | Rule |
|---|---|
| rebal_flow_ls | Pension rebalancing (Harvey, Mazzoleni and Melone). On the close 7 trading days before the month end, compare SPY and TLT month to date. Over the last five trading days: long TLT / short SPY if SPY was ahead, else long SPY / short TLT, 1x each leg, entered a day after the signal |
| bond_me_ief_lqd | The month-end trade on IEF and LQD, half each, last five trading days. Tests whether the TLT effect is general |
| blend_flow_long | SPY + tlt_month_end + rebal_flow_ls, batch 3's blend rule, longest common history |
| blend_v5 | SPY + tlt_month_end + rebal_flow_ls + resid_rev_weekly + resid_mom_monthly, scored once all five are live (about 2020-08 on) |

- **Stated now:** blend_v5 includes the two stock books because batch 4 showed them near the bar, so it is partly
  chosen on data already seen. It counts as a trial and faces the same bar; even a pass would need a forward record
  before anyone trusts it. Its window is about five years, so the t bar asks for a Sharpe near 1.6.
- **Bars:** batch 3's. Books: candidate at Sharpe 0.4+, both halves positive, t 2+. Blends: Sharpe 1.2+, 0.8+ each
  half, worst drop no deeper than -15%, t of 3.49+ (Bonferroni at 103 trials).

**Trial count after this:** 99 + 4 = 103.

Flow batch 5 fingerprint: `578dea6bde71fbaa`

## Forward paper track: tlt_month_end (Toluwani's yes, Dec 4 2026, about 12:21 AM ET)

tlt_month_end missed the ledger bar (t 3.24 against 3.47), so the holdout stays sealed. Instead it is tracked forward
on paper with the rule frozen as batch 3 tested it. `scripts/paper_track.py` rebuilds the record from Alpaca bars on
every run and scores only sessions from 2026-12-01, so the sealed holdout (2025-07-01 to 2026-11-30) is not read.
Paper only: no orders, no change to the desk.

- **Kill band, set before any record exists:** flagged after 12 months if its Sharpe is under 0.64 - 2 x 1.0 = -1.36,
  or at any time if one five-day window loses more than 8%.
- This is not a trial and does not move the count (103).

### Flow batch 5 result (run once, Dec 4 2026, about 12:22 AM ET, at 961aa7a): nothing passes; blend_flow_long 1.07

| | From | Sharpe | t | Halves | Return a year | Worst drop | 5 years | 10 years | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| rebal_flow_ls | 2002-07 | 0.599 | 2.87 | 0.56 / 0.65 | 8.6% | -20.5% | 0.75 | 0.69 | candidate; under the 3.49 bar |
| bond_me_ief_lqd | 2016-01 | 0.828 | 2.55 | 1.50 / 0.43 | 4.7% | -4.3% | 0.41 | not in data | candidate; under the bar; monthly corr. 0.84 with tlt_month_end |
| **blend_flow_long** (SPY + tlt_month_end + rebal_flow_ls) | 2003-08 | **1.065** | **4.98** | 0.94 / 1.18 | 12.5% | -17.1% | 1.03 (±0.56) | **1.14 (±0.41)** | fails Sharpe and worst drop |
| blend_v5 (+ two stock books) | 2020-08 | 1.119 | 2.48 | 0.52 / 1.72 | 14.5% | -7.8% | 1.12 | not in data | fails 3 of 4 |
| SPY, same window as blend_flow_long | 2003-08 | 0.551 | | | | | 0.80 | 0.68 | |

- **rebal_flow_ls** made money in 21 of 24 years, including 2008 (+29%) and 2022 (+19%), with monthly correlation
  -0.20 to SPY and 0.07 to tlt_month_end. **blend_flow_long** was up in 22 of 23 years; worst year 2008 (-1.5%).
- **Read with care:** the blend's t includes SPY's own return; tlt_month_end entered this blend after batch 3 picked
  it out; and the effects are published, so the early years flatter them. No holdout run.
- **Against the 1.2 goal:** gap -0.135 over 22 years and -0.06 over the last ten. Trials counted: 103.

## Keeper tier (Toluwani, Dec 4 2026, about 12:25 AM ET)

Toluwani: "keep this strategy ... let's make 1.0 sharpe our soft/bottom lower bound, then keep searching."

- **Keeper:** a blend registered and run here with a full-window Sharpe of 1.0 or more after costs and a t above
  the ledger bar is kept: tracked forward on paper (`scripts/paper_track.py`) and shown on the Bots page, but not
  traded and not given the holdout run. **Pass** stays 1.2 with every registered bar, and only a pass earns the
  holdout. Results already recorded keep their registered verdicts.
- **Kept now:** blend_flow_long (1.065, t 4.98), tracked with its parts tlt_month_end and rebal_flow_ls from
  2026-12-01, rules frozen as batch 5 ran them. Its weights read bars from about November 2025 for sizing only; no
  day before 2026-12-01 is scored. Kill bands are in the script header. No rule change to the desk.

## Stock long-short batch 6: registered Dec 4 2026, before it runs

Batch 4's two near-miss stock books, rules unchanged, on a longer survivor-free pool, plus the five-book blend.
`scripts/stock_ls_batch6.py`. Needs batches 3 to 5 run.

- **New data:** Alpaca daily bars 2016-01-01 to 2018-05-31 for every US common stock Alpaca lists (active or not,
  the wide pool's filter), joined to the wide pool's bars from 2018-06-01. Pool, sector match, costs and accounting
  are batch 4's.
- **Trials:** resid_rev_weekly_x and resid_mom_monthly_x (scored from early 2017), and blend_v6 = SPY +
  tlt_month_end + rebal_flow_ls + the two books, batch 3's blend rule, scored once all five are live (about 2018).
- **The confirmation test:** each book also reports the months before 2019-08 on their own. Batch 4 never scored
  them, so a book that held up there is evidence; one that did not is batch 4's luck.
- **Bars:** books as batch 3 (candidate at 0.4, both halves positive, t 2). Blend: keeper at Sharpe 1.0 and t 3.50;
  pass at Sharpe 1.2, 0.8 in each half, worst drop no deeper than -15%, t 3.50 (Bonferroni at 106 trials).
- **Stated now:** blend_v6 is built from books chosen after earlier batches, so even a pass needs its forward record.

**Trial count after this:** 103 + 3 = 106.

Stock long-short batch 6 fingerprint: `7d48cee1a275bca4`

## Flow batch 7: registered Dec 4 2026, before it runs

Toluwani said "continue" and that 1.2 is not a ceiling. Three more calendar and flow books on the long history, and a
blend with the kept blend's parts. `scripts/flow_batch7.py`. Reads batch 5's bar cache and daily returns.

| Trial | Rule |
|---|---|
| tlt_month_start_short | short TLT over the first three trading days of each month (the give-back after month-end extension buying; an untested idea) |
| ief_month_end | tlt_month_end's rule on IEF, 2002 to mid-2025: does the effect hold on a second Treasury fund over the long history |
| pre_holiday_spy | hold SPY over each session right before a market holiday; dates from the session calendar (the run prints the days per year; about 9 expected) |
| blend_v7 | SPY + tlt_month_end + rebal_flow_ls + every book here that clears the candidate bars, batch 3's blend rule |

- **Bars:** books as batch 3. Blend: keeper at Sharpe 1.0 and t 3.51; pass at Sharpe 1.2, 0.8 in each half, worst drop
  no deeper than -15%, t 3.51 (Bonferroni at 110 trials).
- **Stated now:** ief_month_end is close kin to tlt_month_end, so it mostly tests that the effect is real; it adds
  little to the blend. pre_holiday_spy is published (1990) and has likely faded.

**Trial count after this:** 106 + 4 = 110.

Flow batch 7 fingerprint: `5b99877f2658a47b`

### Stock long-short batch 6 result (run once, Dec 4 2026, finished about 12:40 AM ET, at 25096b4): blend_v6 passes, on the line

Pool: 100 month ends (2017-02 to 2025-06), 1,210 names ever in it, 7,611 symbols with bars (4,716 with bars before
2018-06; 1,281 no longer trading listed by Alpaca). No failed downloads.

| | From | Sharpe | t | Halves | Return a year | Worst drop | Fresh 2017-03 to 2019-07 | Verdict |
|---|---|---|---|---|---|---|---|---|
| resid_rev_weekly_x | 2017-03 | 0.446 | 1.29 | 0.62 / 0.25 | 10.4% | -30.2% | **0.06 (t 0.09): did not hold up** | not a candidate |
| resid_mom_monthly_x | 2017-03 | 0.469 | 1.35 | 0.41 / 0.55 | 11.2% | -42.4% | **0.77 (t 1.20): held up** | not a candidate (t) |
| **blend_v6** | 2018-03 | **1.293** | **3.50** | 1.09 / 1.53 | 17.5% | -14.0% | | **passes 4 of 4** (bar 3.50) |
| SPY, same window | 2018-03 | 0.625 | | | | | | |

- **Read with care, all stated before the run or plain from the output:** the blend's t is 3.50 against a bar of
  3.50, equal at two decimals, so the pass is on the line; the reversal book failed its confirmation segment, so part
  of the blend's lift rests on a book whose earlier result looks like luck; the blend's parts were chosen after
  earlier batches; and the window is 7.3 years. By the registered rule it earns its one holdout run, which needs
  Toluwani's yes and a holdout test registered before it runs.
- Standard table: blend_v6 5 years 1.14 (±0.58), last year (Jan to Jun 2025) 2.04; SPY 0.80 and 0.43.

### Flow batch 7 result (run once, Dec 4 2026, about 12:42 AM ET, at 573d48c): the Treasury month-end effect confirmed

| | From | Sharpe | t | Halves | Worst drop | 10 years | Corr. SPY (daily) | Verdict |
|---|---|---|---|---|---|---|---|---|
| tlt_month_start_short | 2002-07 | 0.373 | 1.79 | 0.70 / 0.09 | -15.9% | -0.10 | 0.14 | not a candidate (faded) |
| **ief_month_end** | 2002-07 | **0.749** | **3.58** | 0.62 / 0.90 | -9.0% | 0.81 | -0.13 | **candidate; clears the ledger bar (3.51)** |
| pre_holiday_spy | 1993-02 | 0.225 | 1.28 | 0.19 / 0.27 | -5.6% | 0.35 | 0.16 | not a candidate (9.0 days a year, as expected) |
| blend_v7 (kept blend + ief_month_end) | 2003-08 | 1.067 | 4.99 | 0.97 / 1.17 | -17.6% | 1.13 | | keeper; fails Sharpe and worst drop |

- **ief_month_end is the first single book to clear the ledger bar.** IEF held over the last five trading days of each
  month made money in 22 of 24 years. Its monthly correlation with tlt_month_end is 0.91, so it confirms that effect
  rather than adding a new one, and blend_v7 is the kept blend again (1.067 against 1.065).
- **Trials counted: 110.**

## Holdout test for blend_v6: registered Dec 4 2026, before any holdout day is read

Toluwani said yes (decision card in the build thread, 12:43 AM ET: "Yes, one look, pass mark first") to spending
the one holdout run on blend_v6, and on blend_v6 only. `scripts/holdout_v6.py`. Nothing about blend_v6 changes:
its five parts, rules, costs and blend rule are batch 6's.

- **Gates, checked before any holdout day is read:** blend_v6 passed batch 6; its t recomputed unrounded from the
  stored daily returns is at or above the unrounded bar at 106 trials (3.4963; both printed as 3.50); the run has not
  happened before. If the t gate fails, blend_v6 does not pass after all and the holdout stays sealed.
- **Window:** 2025-07-01 to 2026-11-30, the last complete month (about 17 months).
- **Rebuild check:** every part is rebuilt from Alpaca bars and must match batch 6 on the search window (daily
  correlation 0.95 or more); otherwise the result is void and says so.
- **Holds up if both:** Sharpe after costs of 0.65 or more (half of the search value, 1.293) and a worst drop no
  deeper than -15%.
- **How much 17 months can say:** a blend whose true Sharpe is 1.2 clears 0.65 about 7 times in 10; one whose true
  Sharpe is 0 clears it about 1 time in 4. So "holds up" is support, not proof, and "does not hold up" is a strong
  warning, not certainty. Either way the forward paper record decides from here.
- **One look:** after this run the holdout is spent for blend_v6 and its five parts. The script refuses a second
  run. The result is reported in full, whatever it shows, with the parts' holdout Sharpes and SPY's.

Holdout v6 fingerprint: `638722c3a953d350`

## Keeper floor raised to 1.1; blend_v6 on paper (Toluwani, Dec 4 2026, about 12:47 AM ET)

- Toluwani: "keep looking for more strategies tightening our soft lower bound to 1.1". From batch 8 on, a blend is a
  keeper at a full-window Sharpe of 1.1 or more after costs with a t above the ledger bar. blend_flow_long (1.065)
  stays kept, because it was kept by name under the earlier floor. The pass stays at 1.2 with every registered bar.
- `scripts/paper_track.py` now also tracks blend_v6 and its two stock books from 2026-12-01, rules frozen as batch 6
  ran them, whatever the holdout run shows (Toluwani asked whether it starts now: on paper, yes; with money, no).
  It reads bars from June 2024 for signals and sizing only and scores nothing before 2026-12-01. It does not touch
  the holdout script or its data.

## Earnings batch 8: registered Dec 4 2026, before it runs

Toluwani: keep looking, keeper floor 1.1. The earnings-announcement premium (Beaver 1968; Frazzini-Lamont 2007;
Barber et al. 2013): stocks earn more around their scheduled earnings release. It needs only release dates, which the
SEC 8-K archive holds (item 2.02, from August 2004), so it has about 20 years of data and a low expected link to the
kept books. `scripts/eap_batch8.py`.

- **No look-ahead:** each name's next release is predicted as the session of its same-quarter release a year earlier
  plus 364 days. A release accepted at or after 4 PM New York time belongs to the next session.
- **Book:** long every name inside its predicted window at a fixed weight 1/K (K = the past year's average number
  of names in a window, so weights do not churn), long leg capped at 1.5x; short the eligible S&P core universe equal
  weight at 1x, reset only at month starts. Flat for the first year and when under 10 names qualify. Costs 5 bps a
  side, borrow 0.5%, 1.5% a year on gross above 1x. Prices: the store's S&P core (today's members; the hedge is the
  same names, so survivorship mostly cancels).

| Trial | Rule |
|---|---|
| eap_7d | window from 5 sessions before the predicted release to 1 after |
| eap_3d | window from 1 session before to 1 after |
| blend_v8_long | SPY + tlt_month_end + rebal_flow_ls + every eap book that clears the candidate bars, from about 2005 |
| blend_v8_all | blend_v6's five parts + every eap candidate, scored once all are live (about 2018) |

- **Bars:** books as batch 3. Blends: keeper at Sharpe 1.1 and t 3.52; pass at Sharpe 1.2, 0.8 in each half, worst
  drop no deeper than -15%, t 3.52 (Bonferroni at 114 trials).
- **Stated now:** the cost of entering and leaving about 2,000 windows a year is roughly 4 to 6% a year, close to the
  premium the papers report, so the book may well fail on costs. blend_v8_all reuses parts whose holdout is being
  spent, so it can be kept or not but cannot earn a holdout run of its own.

**Trial count after this:** 110 + 4 = 114.

Earnings batch 8 fingerprint: `3d639d2ad1fcc09a`

### Holdout result for blend_v6 (run once, Dec 4 2026, about 12:52 AM ET, at 395304e): does not hold up

- **Gates:** unrounded t 3.4969 against the unrounded bar 3.4963 (passed by 0.0006). Rebuild matched batch 6 exactly
  on the search window (1,843 days, correlation 1.000, Sharpe 1.293 both). 8,703 symbols fetched, no failures.
- **Holdout, 2025-07-01 to 2026-11-30 (1.4 years):** Sharpe **-0.13** (t -0.16), 1.8% a year, volatility 10.9%,
  worst drop -12.2%, halves 0.07 / -0.29. SPY over the same months: Sharpe 0.73, 13.9% a year, worst drop -11.5%.
  The pass mark was Sharpe 0.65 and a drop no deeper than -15%: **fails on Sharpe.**
- **Parts in the holdout (Sharpe):** SPY 0.73, tlt_month_end -0.46, rebal_flow_ls 0.17, resid_rev_weekly_x -0.93,
  resid_mom_monthly_x 0.64.
- **Monthly:** 2025-07 +2.3%, 08 -1.3%, 09 +1.3%, 10 +1.9%, 11 +0.2%, 12 -1.8%; 2026-01 -0.1%, 02 +0.6%, 03 +0.1%,
  04 +3.1%, 05 +3.3%, 06 +1.4%, 07 -5.6%, 08 +0.9%, 09 -3.1%, 10 -2.0%, 11 +1.9%.
- **What it means:** 17 months is short (a true 1.2 blend fails this about 3 times in 10), but this is the warning the
  test exists to give: the back-test's 1.29 should not be trusted. blend_v6 stays on paper as Toluwani asked, with no
  money and no desk change.
- **The holdout is now spent for blend_v6 and its five parts** (SPY, tlt_month_end, rebal_flow_ls and the two stock
  books). These holdout numbers are not used to pick, drop or reweight anything in later batches; every new batch
  still ends at 2025-06-30. Any later word on these parts comes from the forward paper record. Trials counted: 114.

### Flow batch 8 result: earnings-announcement premium (run Dec 4, at 4872a0d)

Trials 110 -> 114, ledger bar 3.52. 493 names priced, 39,004 earnings events (8-K item 2.02) from 2004-08. **Nothing passes; no candidates.**

| Book / blend | From | Sharpe | t | Halves | Max drop | Corr SPY | Verdict |
|---|---|---|---|---|---|---|---|
| eap_7d (long names E-5..E+1, short the pool) | 2005-09 | -0.00 | -0.01 | 0.03 / -0.04 | -58% | -0.47 | not a candidate |
| eap_3d (E-1..E+1) | 2005-09 | -0.20 | -0.88 | -0.15 / -0.25 | -83% | -0.54 | not a candidate |
| blend_v8_long (SPY + tlt_month_end + rebal_flow_ls, no new book) | 2003-08 | 1.062 | 4.97 | 0.94 / 1.17 | -17.1% | | fails (Sharpe, drop) |
| blend_v8_all (blend_v6 parts, no new book) | 2018-03 | 1.289 | 3.49 | 1.09 / 1.53 | -13.5% | | fails (t 3.49 < bar 3.52) |

Sharpe table: eap_7d 5y -0.01, 10y -0.03; eap_3d 5y -0.64, 10y -0.23; SPY 5y 0.80, 10y 0.68.

- The premium is not there after costs on large caps over 2005-2025: the long leg lost to the short hedge in most years
  (eap_3d down 12 of 21 years). Both books are strongly short SPY (corr -0.5), so the short leg did most of the work.
- With no candidate, both blends are just earlier blends rebuilt: blend_v8_long matches blend_flow_long (1.065) and
  blend_v8_all matches blend_v6 (1.293); the one-trial difference in t only moves it under the higher bar. Neither is new
  evidence. blend_v6 already failed its holdout.
- Earnings-premium books are closed. Trials counted: 114.

## Laptop data route (Dec 4 2026, Toluwani's yes to run overnight on his laptop)

The cloud and the server sandbox cannot reach public market data; Toluwani's laptop can (probed Dec 4: Yahoo chart API,
FRED DTB3 via curl, fiscaldata.treasury.gov, federalreserve.gov, Ken French library all answer). Batches from 9 on may run
there through scripts/laptop_data.py (Yahoo adjusted closes, cached under `research-data` next to the clone). Same rules:
registered here before they run, search window ends 2025-06-30, every trial counted, results recorded here.
Toluwani's target (Dec 4): 3 to 5 strategies that pass the back-test bars AND the holdout ("final exam"). He pre-approved
one holdout look for each candidate that fully passes, with its pass mark written here first. blend_v6's five parts
have spent their holdout: they stay on the paper track and may sit in a mix, but exam credit goes only to new books.

## Batch 9: Treasury auction cycle, FOMC drift, managed-vol SPY (registered Dec 4 2026, not yet run)

scripts/laptop_batch9.py. Books, all new: auction_cycle_ief (short IEF over the 5 sessions into each 10-year auction
close, long the 5 after; Lou, Yan & Zhang 2013), auction_cycle_tlt (same on TLT around 30-year auctions), fomc_drift_spy
(SPY held over each scheduled FOMC announcement day; Lucca & Moench 2015), vol_managed_spy (SPY at min(1.5, 15% / 63-day
realized vol), set monthly; Moreira & Muir 2017). blend_v9 = vol_managed_spy + every candidate here, batch 3's rule.
Costs SPY 0.75 bps, IEF/TLT 2 bps, borrow 0.5%, 1.5% a year above 1x. Event dates from fiscaldata (TIPS excluded) and
federalreserve.gov (scheduled meetings only). Trials 114 -> 119, ledger bar 3.53. Tiers as batch 8; a book can pass.

Batch 9 fingerprint: `aedab566ce316095`

### Batch 9 result (run Dec 4 on the laptop, fingerprint aedab566ce316095)

Trials 119, ledger bar 3.53. **Nothing passes.** Events: 269 ten-year and 215 thirty-year auctions (TIPS excluded), 251
scheduled FOMC announcement days 1994 to mid-2025 (8 a year; 7 in 2020, the March 17-18 meeting was cancelled).
The FOMC parser was corrected before the run (minutes-release dates had dropped some meetings; one 2003 meeting was
listed twice); no book rule changed. Two stray auction rows in 2019 (a $25M 9-year-11-month row and a 3-year note
tagged 10-year) were left in: one event each, found after the fact, not worth a post-hoc change.

| Book / blend | From | Sharpe | t | Halves | Max drop | Corr SPY | Verdict |
|---|---|---|---|---|---|---|---|
| auction_cycle_ief | 2002-07 | 0.126 | 0.60 | 0.25 / 0.01 | -11% | 0.02 | not a candidate |
| auction_cycle_tlt | 2002-07 | 0.431 | 2.06 | 0.72 / 0.22 | -25% | -0.01 | candidate (fading) |
| fomc_drift_spy | 1993-02 | 0.553 | 3.15 | 0.70 / 0.40 | -4% | 0.18 | candidate |
| vol_managed_spy | 1993-05 | 0.527 | 2.98 | 0.35 / 0.69 | -40% | 0.91 | candidate |
| blend_v9 (the three candidates) | 1994-05 | 0.746 | 4.16 | 0.70 / 0.79 | -21% | | fails (SPY same window 0.505) |

Ten-year Sharpe: auction_cycle_tlt 0.23, fomc_drift_spy 0.26, vol_managed_spy 0.55, blend_v9 0.65, SPY 0.68. Both
event effects are weaker in the second half, as published effects often are after publication.

## Batch 10: FOMC cycle, options-expiry week, turn of the year, VIX term structure (registered Dec 4 2026, not yet run)

scripts/laptop_batch10.py, laptop route. Books, all new: fomc_cycle_spy (SPY in the even weeks of the FOMC cycle:
days -1..3, 9..13, 19..23, 29..33 from each scheduled announcement; Cieslak, Morse & Vissing-Jorgensen 2019),
opex_week_spy (SPY over each monthly options-expiration week, Monday to the third Friday), turn_of_year_iwm (long IWM,
short SPY, Dec 15 to Jan 15), vix_term_spy (SPY when the VIX closes below the 3-month VIX, else T-bills).
blend_v10 = vol_managed_spy + batch 9's candidates (auction_cycle_tlt, fomc_drift_spy) + this batch's candidates.
Costs SPY 0.75 bps, IWM 1 bp, borrow 0.5%. Trials 119 -> 124, ledger bar 3.54. Tiers as batch 9; a book can pass.

Batch 10 fingerprint: `d72afcdecb77cdd5`

### Batch 10 result (run Dec 4 on the laptop, fingerprint d72afcdecb77cdd5)

Trials 124, ledger bar 3.54. **Nothing passes.**

| Book / blend | From | Sharpe | t | Halves | Max drop | Corr SPY | Verdict |
|---|---|---|---|---|---|---|---|
| fomc_cycle_spy | 1994-02 | 0.643 | 3.60 | 0.65 / 0.64 | -27% | 0.76 | candidate |
| opex_week_spy | 1993-02 | 0.206 | 1.17 | 0.27 / 0.14 | -31% | 0.48 | not a candidate |
| turn_of_year_iwm | 2000-05 | 0.277 | 1.39 | 0.33 / 0.22 | -6% | 0.05 | not a candidate |
| vix_term_spy | 2006-07 | 0.627 | 2.73 | 0.47 / 0.79 | -39% | 0.71 | candidate |
| blend_v10 (vol_managed_spy, auction_cycle_tlt, fomc_drift_spy, fomc_cycle_spy, vix_term_spy) | 1994-05 | 0.812 | 4.53 | 0.67 / 0.95 | -20% | | fails (SPY same window 0.505) |

Ten-year Sharpe: fomc_cycle_spy 0.39, vix_term_spy 0.75, blend_v10 0.81, SPY 0.68. The two new candidates move with
SPY (daily corr 0.6 to 0.9 with each other and vol_managed_spy), so they add little diversification.

## Batch 11: diversifiers away from equities (registered Dec 4 2026, not yet run)

scripts/laptop_batch11.py, laptop route. Books, all new: commodity_xs_mom (8 commodity ETFs, 12-1 month momentum,
long top 2 / short bottom 2, monthly), fx_xs_mom (6 currency ETFs, same rule), bond_tsmom_tlt (TLT long if its
12-month return beat T-bills, else short; monthly), gold_tsmom (same on GLD). Blends: blend_v11_all (every candidate
from batches 9 to 11) and blend_v11_lowcorr (vol_managed_spy + candidates with |daily corr SPY| < 0.3). Costs
commodity/currency ETFs 5 bps, TLT/GLD 2 bps, borrow 1% (0.5% TLT/GLD). Trials 124 -> 130, ledger bar 3.55.

Batch 11 fingerprint: `5e0131bd96035540`

### Batch 11 result (run Dec 4 on the laptop, fingerprint 5e0131bd96035540)

Trials 130, ledger bar 3.55. **Nothing passes; no candidates.** commodity_xs_mom 0.17 (t 0.71, worst drop -70%),
fx_xs_mom -0.38, bond_tsmom_tlt 0.08, gold_tsmom 0.21. All four are nearly uncorrelated with SPY (|corr| under 0.3) but
carry no edge after costs on these ETFs in 2007-2025. With no new candidate, blend_v11_all equals blend_v10 (0.812)
and blend_v11_lowcorr equals blend_v9 (0.746).

## Batch 12: volatility carry, panic rebounds, dual momentum (registered Dec 4 2026, not yet run)

scripts/laptop_batch12.py, laptop route. Books, all new: vix_carry_short (short VIXY at 0.5 when the VIX is below the
3-month VIX at the close before, else T-bills), vix_spike_spy (SPY for 5 sessions after a close with the VIX 20% or
more above its 20-session average), dual_mom_spy_ief (monthly: SPY if it beat T-bills and IEF over 12 months, else
IEF if IEF beat T-bills, else T-bills). Blends blend_v12_all and blend_v12_lowcorr as in batch 11. Costs SPY 0.75 bps,
IEF 2, VIXY 10; borrow 0.5% (VIXY 3%). Trials 130 -> 135, ledger bar 3.56.

Batch 12 fingerprint: `8462e64854bed7b9`

### Batch 12 result (run Dec 4 on the laptop, fingerprint 8462e64854bed7b9)

Trials 135, ledger bar 3.56. **Nothing passes.** vix_carry_short 0.768 (t 2.92, from 2011, worst drop -34%, corr SPY
0.61, -24% in 2018) and dual_mom_spy_ief 0.578 (t 2.70, corr SPY 0.52) are candidates; vix_spike_spy 0.341 is not.
blend_v12_all (seven books) 0.805, below blend_v10's 0.812; blend_v12_lowcorr unchanged at 0.746. SPY same window 0.505.
Ten-year Sharpe: vix_carry_short 0.70, dual_mom_spy_ief 0.51, blend_v12_all 0.76, SPY 0.68.

**What batches 9 to 12 show.** Every book with a Sharpe over 0.5 moves with SPY (daily corr 0.5 or more); every book
nearly uncorrelated with SPY has a Sharpe under 0.45. Blending them stops improving at about 0.8. Free daily ETF data
on known calendar, flow, trend and volatility effects does not reach 1.2; what could is a market-neutral stock-level
source, which needs the server's stock data (batch 13).

## Batch 13: post-earnings drift on the announcement return (registered Dec 4 2026, not yet run; server)

scripts/pead_batch13.py. One book, pead_ear_60d: for each 8-K item 2.02 release of an S&P core name (batch 8's events
and session rule), EAR = stock minus SPY return from the close of E-2 to the close of E+1; at the close of E+1 an EAR in
the top fifth of the past 252 sessions' EARs goes long, bottom fifth short, held 60 sessions (E+2..E+61) at a fixed
weight 1/K per side (K = trailing average open count, at least 10), each side capped at 1x. Long leg minus short leg,
no index hedge. 5 bps a side, borrow 0.5%. Brandt et al. 2008; Chan, Jegadeesh & Lakonishok 1996. Survivor prices
(today's members) on both legs. Trials 135 -> 136, ledger bar 3.56.

Batch 13 fingerprint: `ba7f2f219d9fef8d`

**Keeper floor back to 1.0 (Toluwani, Dec 4 ~1:27 AM ET).** The soft lower bound for keeping a strategy on paper is
Sharpe 1.0 again (with t at the ledger bar); 1.2 stays the goal. Scripts registered with keeper 1.1 (batches 9 to 13)
are read against 1.0 when recorded; the keeper tier is a label, not a pass bar, so no fingerprint changes. Nothing from
batches 9 to 12 reaches 1.0 (best blend 0.812).

**Close-to-goal watchlist (Toluwani, Dec 4 ~1:29 AM ET).** A third tier under kept (1.0) and the goal (1.2): strategies
with a back-test Sharpe of 0.8 or more after costs (t at least 2) are paper-tracked and shown as "close to goal",
labelled untested, to watch and learn from. No change to pass bars or holdout rules. Qualifiers so far: blend_v10
(0.812) and bond_me_ief_lqd (batch 5, 0.828, t 2.55; a sibling of tlt_month_end, which did not hold up on the
holdout). blend_v12_all (0.805) is blend_v10 plus two correlated books, so only blend_v10 is tracked. vix_carry_short
(0.768) is under 0.8. Tracker: scripts/laptop_paper.py (laptop route, from 2026-12-01). Monte Carlo for the kept and
close-to-goal blends: scripts/laptop_montecarlo.py (block bootstrap of the search-window returns; not a test).

### Batch 13 result (run Dec 4 on the server, fingerprint ba7f2f219d9fef8d)

Trials 136, ledger bar 3.56. **Fails all four bars; not a candidate.** pead_ear_60d (493 names, 37,886 releases,
about 87 positions a side): Sharpe 0.193, t 0.86, halves 0.37 / -0.00, 2.7% a year vs SPY's ~10%, vol 6.3%, worst drop
-29% (2009), corr SPY -0.10. Ten-year Sharpe 0.01. Post-earnings drift on the S&P core is gone after 2015, as the
literature on large caps suggests. Earnings books (batches 8 and 13) are closed.

## Batch 14: mixes and return-scaled mixes (registered Dec 4 2026, not yet run; laptop)

Toluwani (Dec 4 ~8:51-8:53 AM ET): push returns, not only Sharpe ("we really need the thing to be profitable"), and test
more mixes of the books we have. From now on every result reports annual return next to SPY's over the same days.
scripts/laptop_batch14.py. No new book. Four mixes, each at two risk levels (10% expected vol, gross up to 2x; and 15%,
about SPY's, gross up to 3x), 1.5% a year paid on gross above 1x: mix_new_all (the nine never-examined books:
vol_managed_spy, auction_cycle_tlt, fomc_drift_spy, fomc_cycle_spy, vix_term_spy, turn_of_year_iwm, vix_carry_short,
dual_mom_spy_ief, bond_me_ief_lqd; inverse-vol weights), mix_new_lowcorr (vol_managed_spy + the four with |corr SPY|
under 0.3), mix_new_eqw (the nine, equal weights), mix_kept_plus (blend_flow_long's parts + the nine; holds holdout-spent
parts, so paper only and never exam credit). A mix is kept from at least three live books. Trials 136 -> 144, ledger
bar 3.58. Tiers: pass 1.2 / kept 1.0 / close to goal 0.8 (t 2).

Batch 14 fingerprint: `046b71de8a30efe9`

### Batch 14 result (run Dec 4 on the laptop, fingerprint 046b71de8a30efe9)

Trials 144, ledger bar 3.58. **Nothing passes; every mix is tier "below".** Annual return vs SPY over the same days:

| mix | Sharpe | t | return/yr | SPY/yr | worst drop | gross |
|---|---|---|---|---|---|---|
| mix_new_all_v10 | 0.714 | 3.93 | 7.3% | 10.8% | -17.8% | 1.81 |
| mix_new_all_v15 | 0.650 | 3.58 | 9.0% | 10.8% | -29.2% | 2.71 |
| mix_new_lowcorr_v10 | 0.610 | 2.99 | 4.2% | 8.8% | -8.1% | 1.78 |
| mix_new_lowcorr_v15 | 0.505 | 2.47 | 4.7% | 8.8% | -12.7% | 2.67 |
| mix_new_eqw_v10 | 0.767 | 4.23 | 10.2% | 10.8% | -18.4% | 1.36 |
| mix_new_eqw_v15 | 0.724 | 3.99 | **13.1%** | 10.8% | -30.0% | 2.03 |
| mix_kept_plus_v10 (paper only) | 0.770 | 4.30 | 8.2% | 10.7% | -20.7% | 1.77 |
| mix_kept_plus_v15 (paper only) | 0.711 | 3.96 | 10.2% | 10.7% | -33.3% | 2.65 |

Only mix_new_eqw_v15 beats SPY's return, at SPY-like risk but with a -30% drop. Book corr with SPY: vol_managed 0.91,
fomc_cycle 0.76, vix_term 0.71, vix_carry 0.61, dual_mom 0.52; tlt_month_end -0.13, the rest under 0.2.

**Bug found in the run (Dec 4):** batch 3's blend rule sent the WHOLE mix to T-bills at any month end where one book was
flat for its full trailing year (std 0 -> 1/0 -> NaN weights -> every weight 0). auction_cycle_tlt is flat 2003-2006 (no
30-year auctions 2002-2005), dual_mom_spy_ief twice in 2023: 31-33 month ends in cash per inverse-vol mix (the 2004 and
2005 rows equal the T-bill rate). Affected: blend_v9, blend_v10, blend_v11_*, blend_v12_* and batch 14's inverse-vol
mixes. Not affected: equal-weight mixes, and blends with no flat book (batch 3-7 blends; checked for blend_flow_long in
batch 15). Fixed in etf_books_batch.blend and laptop_batch14.mix: a book flat for the whole window is left out at that
month end. The numbers above and in batches 9-12 stand as recorded (they are what ran); the corrected numbers come only
from batch 15, as new trials.

## Batch 15: corrected rerun of the inverse-volatility mixes (registered Dec 4 2026, not yet run; laptop)

scripts/laptop_batch15.py. Same books and rules as batch 10's blend_v10 and batch 14's inverse-vol mixes, with the fix
above. Seven trials: blend_v10, mix_new_all v10/v15, mix_new_lowcorr v10/v15, mix_kept_plus v10/v15 (paper only).
blend_v9/v11/v12 are not rerun (each was below 0.8, or blend_v10 plus correlated books). Also reports, as a check, how
many month ends the old rule sent each mix to cash, and for blend_flow_long's parts (zero means its numbers stand).
Trials 144 -> 151, ledger bar 3.59. Tiers as batch 14. blend_v10's close-to-goal tag (0.812) is reviewed on this result.

Batch 15 fingerprint: `7e1b09a3811e910a`

### Batch 15 result (run Dec 4 on the laptop, fingerprint 7e1b09a3811e910a)

Trials 151, ledger bar 3.59. **Nothing passes.** The fix only changes 2003-2006 and 2023; no warnings left. Month ends the
old rule put in cash: blend_flow_long's parts 0 (its registered numbers stand), blend_v10 32, other inverse-vol mixes
32-34 (auction_cycle_tlt 31, dual_mom_spy_ief 2, fomc_drift_spy 1). Sharpe old -> new, return/yr vs SPY:

| result | Sharpe | t | halves | return/yr | SPY/yr | worst drop | tier |
|---|---|---|---|---|---|---|---|
| blend_v10 | 0.812 -> **0.858** | 4.79 | 0.77 / 0.95 | 10.2% | 10.7% | -19.7% | close to goal |
| mix_new_all_v10 | 0.714 -> 0.739 | 4.07 | 0.66 / 0.83 | 7.6% | 10.8% | -17.8% | below |
| mix_new_all_v15 | 0.650 -> 0.670 | 3.69 | 0.60 / 0.76 | 9.3% | 10.8% | -29.2% | below |
| mix_new_lowcorr_v10 | 0.610 -> 0.604 | 2.96 | 0.68 / 0.52 | 4.3% | 8.8% | -8.1% | below |
| mix_new_lowcorr_v15 | 0.505 -> 0.490 | 2.40 | 0.57 / 0.40 | 4.7% | 8.8% | -12.7% | below |
| mix_kept_plus_v10 (paper) | 0.770 -> 0.796 | 4.44 | 0.61 / 1.04 | 8.5% | 10.7% | -20.7% | below |
| mix_kept_plus_v15 (paper) | 0.711 -> 0.732 | 4.09 | 0.56 / 0.96 | 10.6% | 10.7% | -33.3% | below |

blend_v10 stays on the close-to-goal watchlist at 0.858 (laptop_paper.py and laptop_montecarlo.py now use the batch 15
series). The fix is worth about +0.02 to +0.05 Sharpe; the free daily ETF books still plateau near 0.85, 0.34 short of
1.2. Only batch 14's mix_new_eqw_v15 has beaten SPY's return (13.1% vs 10.8%, Sharpe 0.72, worst drop -30%).

**Paper check (Dec 4, scripts/paper_diag.py on the server):** the stock books' +4% in three sessions is real, not a data
error: spread over many 2%-weight names with genuine large moves (HUT, PWR, AMD, MDB, ...). Hygiene note for any future
stock-book batch: the wide pool's filter (composite_wide_test.common_stock: exchange + symbol shape) lets exchange-listed
leveraged and single-stock ETFs through (TQQQ, MUU, NVDL, MSTX). The back-test pool had them too, so the paper record
matches the tested rule; excluding them is a rule change and needs its own registered test.

**Correction (Dec 4):** the "wide US stock pool" registered as "every US common stock" (composite_wide_v1, stock batches 4
and 6, holdout_v6, and the resid paper books) filters only by exchange (NYSE/NASDAQ/AMEX) and symbol shape, so it also
includes exchange-listed leveraged and single-stock ETFs (TQQQ, MUU, NVDL, MSTX seen). The registered wording "US common
stock" is wrong on that point. Results stand as run; the effect of the ETFs on them is not measured.

## Protocol change: exam from 2022 for new strategies (Toluwani, Dec 4 2026 ~9:08 AM ET, decision card yes) -- SUPERSEDED at 9:10 AM ET, see the next section

For every NEW strategy registered from batch 16 on:
- **Search window:** design, tuning and the back-test bars use data up to **2021-12-31** only.
- **Exam (holdout):** **2022-01-01 to the last finished session**, read once per candidate that fully passes the
  back-test bars, with the pass mark written in this file and committed before the look. Same full-pass rule (Sharpe 1.2,
  each half 0.8, worst drop -15%, t at the ledger bar on the search window; then the exam).
- Exam pass mark default (each batch restates it before running): Sharpe >= 0.65 and worst drop >= -15% over the exam
  window, and the annual return reported against SPY over the same days.
- A batch 16+ script must refuse to read bars on or after 2022-01-01 in its search step.

Existing strategies and books (batches 3-15, everything already examined on 2022-2025 data) keep the old split: search to
2025-06-30, exam 2025-07-01 to 2026-11-30 (spent for blend_v6 and its parts). They can't use the 2022 exam, because their
rules were chosen after seeing 2022-2025. A new mix that contains any of them is in the same position.
Every result keeps reporting annual return vs SPY beside Sharpe.

## Protocol for new strategies, revised (Toluwani, Dec 4 2026 9:10 AM ET; replaces the 2022 split above)

Toluwani: "train them on full data but higher weight 2020 till now, then test them on both random monte carlo sims and
also 2024- now". Reading recorded here: training on the exam years would make the exam meaningless, so "full data"
means all history up to the exam. For every NEW strategy registered from batch 16 on:
- **Search window:** all available history up to **2023-12-31**; the batch script refuses bars on or after 2024-01-01 in
  its search step.
- **Recent weight:** sessions from 2020-01-01 to 2023-12-31 count **double** in the search-window Sharpe used for the
  Sharpe bar (weighted mean and std of daily excess returns). The 2020-2023 Sharpe on its own is reported too. Halves,
  worst drop and t are on the unweighted series (t with the ledger bar as before).
- **Monte Carlo gate (extra, not a substitute for the exam):** stationary block bootstrap of the search-window daily
  returns (21-session blocks, 5,000 paths, 5-year horizon, as scripts/laptop_montecarlo.py). Gate: median 5-year Sharpe
  >= 1.0 and odds of a 5-year loss <= 5%. Reported for every candidate; only a candidate passing the bars and this gate
  earns the exam.
- **Exam:** **2024-01-01 to the last finished session**, read once per candidate, pass mark written here and committed
  before the look. Default pass mark: Sharpe >= 0.65 and worst drop >= -15% over the exam, with annual return vs SPY
  over the same days reported.
Existing strategies (batches 3-15) are unchanged: search to 2025-06-30, exam 2025-07-01 to 2026-11-30. The 2024 exam is
not open to them or to mixes containing them (their rules were chosen after seeing 2024-2025). Every result keeps
reporting annual return vs SPY beside Sharpe.

## Re-check of existing strategies under the new protocol (Toluwani, Dec 4 2026 9:11 AM ET) -- REPORT ONLY

Toluwani asked to run the new protocol on the strategies already found, "in many different combinations". scripts/
laptop_recheck.py: 12 ETF books alone, blend_flow_long, blend_v10, and every mix of 2, 3 or 4 of the 12 books at two
risk levels (1,562 mixes tried, all counted and all in the CSV). Search numbers to 2023 (2020-23 double weight), the
Monte Carlo gate, and a 2024-now read. **Not a clean exam and not a test that can pass anything:** the ideas were chosen
after seeing 2024-2025, and SPY / tlt_month_end / rebal_flow_ls spent the old holdout. No result here changes a tier, a
keeper or a paper book, and its 2024-now numbers are never used to pick, drop or reweight. The 25 mixes shown in full are
ranked on search-window data only. Not added to the trial ledger, because nothing here can be selected; any mix
someone wants to pursue must be registered as a new batch first and can't use the 2024 exam.

## Regime-robustness test (Toluwani, Dec 4 2026 9:19 AM ET)

"Non-correlative markers ... that will keep things going no matter what": a strategy should make money in every kind of
market, not just on average. scripts/laptop_regimes.py fixes 14 windows before any result is seen (7 stress: dotcom bust,
2008, 2011 euro, 2015-16 China/oil, late 2018, covid 2020, rates 2022; 7 calm/up: 2003-07, 2009-11, 2012-14, 2016-17,
2019, 2020-21, 2022-23), all inside the search window. Robust = positive excess return in at least 75% of windows and 60%
of the stress windows, and |beta to SPY in down months| <= 0.3. From batch 16 on it is part of the candidate rule. Run
alone, it scores the strategies we already have (report only, to learn what the robust ones share).

## Batch 16: low-correlation books, overfit checks, context layer (registered Dec 4 2026, not yet run; laptop)

First batch under the new protocol. scripts/laptop_batch16.py. Five economically motivated books with fixed textbook
rules and no tuning: ff_prof_inv (profitability + investment factors, half each, less 2%/yr), ff_umd (momentum factor,
less 3%/yr), ff_hml (value, less 2%/yr): these three are PAPER FACTORS from French's library and would need a stock
long-short book to own; gold_tsmom (GLD when its 12-1 month return beats T-bills); curve_term (IEF when the 10y-2y slope is
above its 5-year median). Overfit checks: parameter neighbourhood (gold 6/9 months, curve 3/7 years; the median must clear
the candidate Sharpe), deflated Sharpe with the full trial count, the regime test above, and the Monte Carlo gate. Mixes:
mix16_all (inverse vol) and mix16_ctx (a small context layer: per-book ridge regression on 4 inputs, VIX vs its 1-year
median, SPY vs its 200-day average, 3-month T-bill change and 10y-2y slope; expanding window, finished months only; it
tilts each book's weight between 0.5x and 1.5x), each at 10% and 15% risk. Search to 2023-12-31 (later data cut before
anything is built), 2020-23 double weight. Trials 151 -> 164, ledger bar 3.61. Exam 2024-now only for a full pass, pass
mark written here first.

Batch 16 fingerprint: `7c27c9bd9235e2dd`

### Re-check result (Dec 4, laptop, report only; 1,562 mixes, last bar 2026-12-03)

No single strategy or mix reaches a training (to 2023, 2020-23 double) weighted Sharpe of 1.2; 2 reach 1.0
(tlt_month_end + vix_carry_short), 150 reach 0.8. Every mix in the top 25 contains vix_carry_short, and all 10 that pass
the Monte Carlo gate do; vix_carry_short alone fell from 0.84 in training to 0.21 in 2024-now (drop -26%), so the top
mixes fell to 0.25-0.92 and none beat SPY's 2024-now return (17.7%/yr). blend_flow_long (kept): training 0.90, 2024-now
1.20, 17.1%/yr vs SPY 17.7%. 2024-now Sharpe was 0.65 or more for 35% of all mixes. Lessons for new work: the Monte Carlo
gate resamples the training history, so it cannot catch a premium that fades (VIX carry); the regime test and the
exam must do that. Report only: nothing here changes a tier, and 2024-now numbers are not used to pick anything.
Chart: research/sharpe-search/recheck-training-vs-2024.png.

### Regime test on existing strategies (Dec 4, laptop, report only)

Robust (positive in at least 75% of the 14 windows, at least 60% of stress windows, |down beta| <= 0.3): only
**rebal_flow_ls** (12 of 14 windows positive, all 7 stress windows, +21.5% in 2008 and +17.4% in covid; down beta -0.19)
and **bond_me_ief_lqd** (12 of 14, 5 of 7 stress, never below -0.4% in a window; down beta 0.06, small gains). Both are
forced-flow books (pension/balanced-fund rebalancing; month-end bond index extension). Not robust: vix_carry_short and
blend_v10 lose in every stress window; blend_flow_long gains in 1 of 6 stress windows (down beta 0.32); fomc_drift 4 of 7;
auction_cycle_tlt 5 of 7 stress but 64% overall. Lead for new ideas: more forced, non-discretionary flows (index
rebalancing, month/quarter-end flows, fund rebalancing), not risk premia that pay in calm years.
Chart: research/sharpe-search/regimes-existing.png.

### Batch 16 result (run Dec 4 on the laptop, fingerprint 7c27c9bd9235e2dd)

Trials 164, ledger bar 3.61. **Nothing passes; nothing is even a candidate.** Weighted Sharpe (2020-23 double), return/yr
vs SPY: gold_tsmom 0.43 (7.4% vs 9.8%; t 1.98, halves 0.67/0.16, neighbourhood median 0.39, unstable), curve_term 0.26
(neighbourhood median 0.34; 2020-23 -0.52), ff_prof_inv 0.25 (3.7%), ff_umd 0.05, ff_hml 0.00. The French factors faded
after the mid-2000s (second-half Sharpe 0.03, -0.32, -0.17), as the post-publication decay literature reports.
mix16_all_v10 0.11, mix16_ctx_v10 0.19 (context layer: mean tilt 15%, a small gain, still below 0.4); all four mixes lose
in 2020-23. Stress windows: ff_umd 7/7, ff_prof_inv and the mixes 6/7 positive, but they lose in calm years, so none is
robust. Deflated Sharpe at most 0.64. Lesson: textbook risk premia (value, momentum, quality, gold and curve trend) do
not clear the bars on 2020-23-weighted data; the robust leads remain forced, non-discretionary flows.

## SPY floor (Toluwani, Dec 4 2026 9:39 AM ET)

From batch 17 on, every strategy must also have a Sharpe above SPY's over the same days, in the search window and in the
exam, as a floor next to the 1.2 goal. Each result reports "beats SPY Sharpe: yes/no" per window, beside annual return vs
SPY. A strategy below SPY's Sharpe in either window cannot be a candidate, kept, close to goal, or pass.

Concentration check (Dec 4, laptop, Yahoo, market data only): SPY beat the equal-weight S&P (RSP) by +12.5, +12.1 and
+6.5 points in 2023, 2024, 2025 (+34.8 points 2023-01-01 to 2026-12-04; SPY Sharpe 0.95 vs RSP 0.68 over 2023-now, vs
0.49 vs 0.57 in 2003-2014). 2026 so far reversed (RSP +16.7% vs SPY +8.4%). The recent SPY bar is unusually high and
narrow (mega-cap, AI-linked), so books without full mega-cap exposure look like they fade against it.

## Batch 17: data-discovery scan (registered Dec 4 2026, not yet run; laptop)

Toluwani (9:40 AM ET): look for our own patterns in the data, not only published strategies; do well in the current
AI-led market without fitting to it, and hold up in crises. scripts/laptop_batch17.py scans 1,551 simple flow-like rules
on 22 ETFs (calendar: one turn-of-month session, weekday or pre-holiday; lead-lag: sign of ETF A's 1- or 5-day return,
^VIX included as a signal, sets the position in ETF B; flow: month-end long the month-to-date loser of every ETF pair,
short the winner, last 3 sessions), costs and borrow charged, all on data to 2023-12-31. Three stages: discover on data
to 2012 (direction set there; Benjamini-Hochberg false-discovery rate 10% over the whole scan); confirm on 2013-2023
(rule and direction frozen; positive Sharpe, one-sided t at the Bonferroni bar over the survivors); qualify on the whole
search window (new protocol bars, regime test, SPY-Sharpe floor, Monte Carlo gate). Ledger: every discovery survivor
counts as one trial, plus 2 for the survivors' mix (count fixed by the rule, set at run time); the scan itself is a
family controlled by its own false-discovery rate. Each result also reports the equal-weight S&P 500 (RSP) over the same
days. Synthetic check before registering: on random data the scan found nothing; a planted 0.4% month-end effect in one
ETF was found and confirmed. Intraday seasonality is not in data on this route.

Batch 17 fingerprint: `f6b7ebde28f216d2`

### Batch 17 result (run Dec 4 on the laptop, fingerprint f6b7ebde28f216d2)

**Nothing discovered.** 1,551 rules scanned; under the 10% false-discovery rate a rule needed p <= ~6.4e-5 on the
discovery window (to 2012); the best was p 0.0013 (ll5 XLU->XLP short, t 3.21). The top 30 (t 2.3-3.2) sit where chance
puts the best of 1,551 tries. Recurring themes: Treasury and corporate-bond month-end/start (the flows our existing books
already use) and equities' 5-day move leading LQD. Trials 164 -> 166 (0 survivors + 2 for the mix, per the rule).
Lesson: simple daily price patterns on liquid ETFs are arbitraged; the discovery window (often only 2002-2012 for bond
ETFs) is also short. Next discovery work needs data others don't combine (filings x prices, options archive, flows).

Recency weighting in scans (Toluwani, Dec 4 9:44 AM ET): from batch 18 on, discovery scans also weight 2020-2023 double
(in the confirmation stage and the qualify stage; the discovery stage ends before 2020). 2024-now stays the exam and is
never weighted into training. Batch 17 used no recency weight in its discover/confirm stages (its qualify stage did); it
found nothing at the discovery stage, so the result does not change.

## Protocol v3 for new strategies (Toluwani, Dec 4 2026 9:45 AM ET; replaces the 2024-now time exam for batch 18 on)

Toluwani: train on all data including 2024-now (post-2024 matters most, AI economy), and use our own exam, not only the
market, while still testing against the market. Recorded before batch 18:
1. **Walk-forward exam (main evidence).** The whole process, including any scan or selection, is rerun at each yearly
   step on data before that step only, then traded unchanged for the next year; the scored record is the chain of those
   next-year results through the last finished month. So 2024-2026 are still scored out of sample, step by step.
   Recency weights in every score: before 2020 x1, 2020-2023 x2, 2024 on x3. Pass mark (written first): weighted
   walk-forward Sharpe >= 1.2, each half >= 0.8, worst drop >= -15%, t at the ledger bar, Sharpe above SPY's on the same
   days (and on 2024-on alone), Monte Carlo gate as before.
2. **Disjoint-asset exam.** Rules found on one fixed half of the universe (split by a hash of the ticker, set before the
   run) must work unchanged on the other half: weighted Sharpe >= 0.4, same sign, on the held-out tickers.
3. **Every-regime test, beat-SPY floor, equal-weight S&P comparison** as already recorded.
4. **Forward paper record** from the day a strategy passes 1-3: the final, real exam; reviewed after 3 and 12 months.
The final model for paper/live use is then refit on all data with the same rule (recent years weighted); that refit's
own back-test is never evidence. Every scanned rule and step counts in the ledger as before.
Strategies from batches 3-17 keep their recorded verdicts; they can be re-scored by walk-forward as report-only.

## Batch 18: context allocator (registered Dec 4 2026, not yet run; laptop; protocol v3)

Toluwani (9:48-9:50 AM ET): "mixes" means a desk that leans into or out of the logged strategies by market context; test it
first, gentle tilts only, don't wire it into the paper desk until he has reviewed the results, and keep fixed weights
unless it clearly wins without overfitting. scripts/laptop_batch18.py: 4 market states (VIX above/below its 1-year
median x SPY above/below its 200-day average); per book, its state Sharpe vs overall Sharpe on past data only (recency
x1/x2/x3), shrunk half-way; weight = inverse vol x (1 + 0.5 tanh(state - overall)), so 0.5x-1.5x, never zero.
Walk-forward: refit each January from 2006, trade the year unchanged; scored 2006 to the last bar. Compared with the fixed
inverse-vol mix and batch 16's ridge tilt. Overfit checks: tilt strengths 0.25/0.75 (neighbourhood), unseen-books halves
(hash split). Adoption (written first): allocator beats the fixed mix by at least 0.05 weighted Sharpe at both risk
levels, in the neighbourhood median and on both halves; otherwise fixed weights stay. Report only until Toluwani reviews.
Caveat: the 12 books were chosen with data to mid-2025, so their selection is not out of sample; the allocator's fitting is.
Trials 166 -> 174, ledger bar 3.62. Synthetic check: on random books the allocator did not beat fixed weights (correct).

Batch 18 fingerprint: `20dcd28664f7ec8d`

### Batch 18 result (run Dec 4 on the laptop, fingerprint 20dcd28664f7ec8d)

Trials 174, ledger bar 3.63. **Allocator not adopted: all adoption checks false; fixed weights stay.** Walk-forward
weighted Sharpe 2006-2026 (2020-23 x2, 2024+ x3): fixed mix v10 0.825 vs allocator 0.813 (tilt 0.25: 0.820, 0.75: 0.805),
ridge tilt 0.775; v15 0.756 / 0.744 / 0.707; unseen halves A 0.477 vs 0.457, B 0.938 vs 0.933. Tilts stayed gentle
(0.59x-1.41x, mean 7.8%) and cost about 0.01 Sharpe everywhere. All beat SPY's weighted Sharpe (0.58) but none beats SPY
on 2024-on alone (0.81; best half B 0.77, fixed v10 0.63). Fixed v10: 7.9%/yr vs SPY 10.9%, worst drop -8.6%. Half B (the
8 non-SPY-type books, fixed weights): 0.94, Monte Carlo gate passed, corr SPY 0.45, +16.5% in 2008, +15.3% in 2020,
-3.5% in 2026 so far; not robust (3 of 6 stress windows). Nothing wired into the paper desk.
Chart: research/sharpe-search/batch18-allocator.png.

## Protocol v3.1: recency-led selection (Toluwani, Dec 4 2026 9:55-9:56 AM ET, "yes, make it make sense")

Toluwani: recent years matter most for how markets trade today; improve and keep strategies on recent performance. Made
sound as follows, for every strategy from batch 19 on (earlier ones may be re-scored the same way, report only):
- **Headline score = recent walk-forward Sharpe:** the walk-forward (out-of-sample, refit yearly on past data only) record
  from 2020-01-01 to the last finished month, shown with its standard error (about sqrt((1 + S^2/2) / years); ~0.4 for
  7 years) so a short window is not over-trusted.
- **Tiers on the headline score:** goal 1.2, kept 1.0, close to goal 0.8, and in every tier t >= 2 on the recent record
  and a recent Sharpe above SPY's over the same days (the beat-SPY floor now applies to the recent window).
- **Safety rule (surprises happen):** the strategy may not blow up in the big stress episodes: worst drop no worse than
  -20% inside each of 2008 (Oct 2007-Mar 2009), covid (Feb-Mar 2020) and 2022, on its walk-forward record where it existed.
- **Full history still required as a sanity check:** full walk-forward Sharpe at least 0.4 and t at the ledger bar for a
  "passes" (so a lucky few recent years cannot pass alone); every trial still counts.
- Reported for each: recent and full walk-forward Sharpe, both standard errors, SPY and equal-weight S&P on the same days,
  return per year vs SPY, the regime table.

## Batch 19: mood-based exposure scaling (registered Dec 4 2026, not yet run; laptop; protocol v3.1)

Batch 18 showed the moods don't help pick between strategies; Toluwani (9:58 AM ET) asked how to use them. This tests the
other use: the fixed-weight mix of the 12 logged books (batch 3's rule) at full exposure normally, and all weights times
0.7 when fear is high and the trend is down (VIX above its 1-year median and SPY below its 200-day average), applied after
the gross cap (the cap binds most months, so scaling the risk target alone would do nothing; caught in the synthetic check).
Fixed rule, nothing fitted. Neighbours 0.5x and 0.85x. Scored on protocol v3.1 (headline = Sharpe 2020-now with standard
error; crash safety; full record >= 0.4). Adopted over fixed weights only if better by 0.05 on the headline at both risk
levels and in the neighbourhood median and not worse on the full record; report only until Toluwani reviews. Also reports
each book's Sharpe in each of the 4 moods (2006-2023 and 2024 on). Trials 174 -> 178, ledger bar 3.63.

Batch 19 fingerprint: `e1d8d811cfdbb928`

### Batch 19 result (run Dec 4 on the laptop, fingerprint e1d8d811cfdbb928)

Trials 178. **Not adopted; fixed weights stay.** Cutting the fixed mix to 0.7x in "fear high, trend down" months lowered
crash drops (2008 -7.1% vs -8.6%, covid -3.0% vs -4.3%) but not the recent Sharpe: 2020-now walk-forward 0.667 vs fixed
0.678 (+/-0.42; SPY 0.617, equal-weight 0.502); 0.5x 0.650, 0.85x 0.675. Full record 0.914 vs 0.916. Recent return 7.8-8.2%
a year vs SPY 14.2%. None clears the recent t >= 2 check (6 years, error 0.42). Mood table (report): in 2024 on, the bond
and flow books led in "fear, uptrend" months (tlt_month_end 1.56, rebal_flow 1.47, bond_me 1.53; VIX carry -1.40), and
the equity books in "calm, uptrend" months (fomc_cycle 1.94, VIX carry 1.51, SPY 1.41). Cells are 14-18 months: a lead,
not a finding (batch 18 found no such switching value over 2006-2026).

## Protocol v3.2 (Toluwani yes, Dec 4 2026 10:00 AM ET; docs/30 changes 1, 3 and 5)

1. **Significance is tested against SPY, not cash.** The ledger bar is applied to the Newey-West alpha t of daily excess
   returns regressed on SPY's (scripts/edge_stats.py), reported with the Sharpe-difference t (Jobson-Korkie/Memmel).
2. **The Monte Carlo gate is replaced by the deflated Sharpe ratio** (Bailey-Lopez de Prado) with the full trial count
   and the spread of Sharpes across trials; gate DSR >= 0.95. The Monte Carlo stays only as error bars.
3. **All gates compare unrounded numbers.**
4. **No new daily-ETF calendar batches.** New batches use data few combine: SEC filings x prices on the moving stock pool
   (server), the daily options-chain archive, forward news, forced-flow events.
Before and after on existing results: scripts/laptop_rule_check.py (report only), recorded below.
Everything else in v3.1 stands.

### v3.2 before and after on existing results (report only, run Dec 4 on the laptop at ff5f08d)

50 saved series (12 books, blend_flow_long, blend_v10, batch 14/15/16/18/19 mixes), each on its own saved window; trials
178, ledger bar 3.632, spread of trial Sharpes 0.219/yr. Not a trial; nothing selected or reweighted.

| series | Sharpe | t vs cash | MC median | before | alpha t vs SPY | Sharpe-diff t | DSR | after |
|---|---|---|---|---|---|---|---|---|
| blend_flow_long | 1.023 | 4.94 | 1.03 | pass | 4.58 | 2.38 | 0.981 | pass |
| batch18_allocator_halfB_v10 | 1.047 | 4.78 | 1.07 | pass | 4.12 | 2.22 | 0.981 | pass |
| batch18_fixed_halfB_v10 | 0.998 | 4.82 | 1.00 (below 1.0 unrounded) | fail | 4.07 | 2.01 | 0.974 | pass |
| batch15_blend_v10 | 0.858 | 4.79 | 0.85 | fail | 4.06 | 2.87 | 0.929 | fail |
| blend_v10 | 0.829 | 4.73 | 0.82 | fail | 3.87 | 2.66 | 0.909 | fail |
| batch19_fixed_v10 | 0.916 | 4.18 | 0.90 | fail | 3.61 | 2.39 | 0.927 | fail |
| bond_me_ief_lqd | 0.720 | 3.55 | 0.73 | fail | 3.97 | 0.58 | 0.730 | fail |
| tlt_month_end | 0.642 | 3.17 | 0.65 | fail | 3.88 | 0.29 | 0.590 | fail |
| rebal_flow_ls | 0.594 | 2.93 | 0.59 | fail | 3.07 | 0.14 | 0.495 | fail |
| vix_carry_short | 0.716 | 2.85 | 0.71 | fail | 1.30 | -0.11 | 0.678 | fail |

Count passing significance + gate: before 2, after 3. Nothing that passed before fails after. The one change is the
fixed half B mix, which failed the old Monte Carlo gate by a hair and passes the deflated Sharpe. The single bond/flow
books add real alpha against SPY (alpha t 3.1-4.0, beta about 0) but their Sharpe alone is too low to beat luck across
178 trials; they earn their place inside mixes. VIX carry and the equity timing books mostly carry SPY (alpha t < 2.4).
These are significance/gate checks only: under v3.1 a strategy still needs the recent walk-forward tier, beating SPY on
the same days and crash safety (fixed half B: 2024-on 0.77 vs SPY 0.81, so it does not clear the SPY floor). Full output:
<DAISY_RESEARCH_DATA>/recheck/rule_check.json. Chart: research/sharpe-search/rule-check-v32.png.

## Batch 20: Treasury cash and Fed liquidity flows (registered Dec 4 2026, protocol v3.2, laptop)

Fresh data, fixed rules, nothing fitted (scripts/laptop_batch20.py). Fed net liquidity (Fed assets - Treasury cash
account - reverse repo, weekly) 4-week change > 0 -> SPY, else T-bills (neighbour: 13 weeks). Withheld income and payroll
tax deposits from the Daily Treasury Statement (2005 on) as a pay-roll nowcast: 63-day sum's year-on-year growth above its
own 1-year average -> SPY, else IEF (neighbour: 21-day sum). blend_v20 = batch 3 inverse-vol blend of SPY, tlt_month_end,
rebal_flow_ls and the two main new books. Data used two sessions after its date. Scored with v3.1 tiers and v3.2
significance (alpha t vs SPY at the unrounded bar, deflated Sharpe >= 0.95, 183 trials), cost stress 1x/2x/3x, regimes,
equal-weight shown. Ledger row via run_guard. Trials 178 -> 183, bar 3.64.

Batch 20 fingerprint: `db4faff92ebdfcc9`

### Batch 20 result (run Dec 4 on the laptop at 2432f02, fingerprint db4faff92ebdfcc9, provenance 91f0e179d77a59a8)

Trials 183, bar 3.639. **Nothing passes; every book is tier "below" and none is significant under v3.2.**

| book | recent 2020-now (SPY 0.616, equal-weight 0.502) | full from 2006 | max drop | alpha t vs SPY | DSR |
|---|---|---|---|---|---|
| liq4w_spy | 0.603 +/-0.41 | 0.533 | -46% | 0.73 | 0.38 |
| liq13w_spy | 0.635 +/-0.42 | 0.496 | -47% | 0.39 | 0.32 |
| withheld_spy_ief | 0.062 +/-0.38 | 0.153 | -36% | -0.64 | 0.03 |
| withheld21_spy_ief | 0.044 +/-0.38 | 0.217 | -36% | -0.26 | 0.05 |
| blend_v20 | 0.462 +/-0.40 | 0.827 | -28% | 1.66 | 0.83 |

The liquidity books sit in SPY about 60% of the time and still take nearly all of the 2008 and covid drops: Fed money
flow did not time the market. The withheld-tax books lose to a plain SPY/IEF hold and are cost-fragile (Sharpe halves at
2.6-3.4x costs). Correction note: the registered match "contains withheld" also caught the "Not Withheld" / "Non
Withheld" (estimated-tax) categories, so the nowcast mixed quarterly estimated payments into payroll withholding. The
result stands as registered; a withheld-only version would be a new counted trial. Ledger row committed (docs/ledger.csv,
183). Fed-liquidity and tax-receipt timing closed.

## Clean stock pool (docs/30 change 6; Toluwani Dec 4 2026 10:20 AM ET)

scripts/clean_pool.py build (data step, not a trial) makes <data>/research/wide_clean from the wide bars plus batch 6's
2016-2018 bars: companies only (fund-like names out; SEC industry codes 6221/6722/6726/6770 out; SEC ID with no
industry code out; names with no SEC ID kept and flagged unverified), and a delisting bar for every name that stops
more than 10 days before the data ends (-30% when the last close was under $5 or 50%+ below its 1-year high, else 0%).
Every removed name and its reason is in removed.csv; delistings in delist.csv. Alpaca bars start in 2016, so the pool
cannot reach further back on this data. Old results stand as recorded.

## Batch 21: stock tests on the clean pool (registered Dec 4 2026, protocol v3.2, server)

scripts/clean_pool_batch21.py reruns, rules unchanged, stock batch 4 (3 books + blend_all_cands, 2018-06 bars on),
stock batch 6 (resid_rev_weekly_x, resid_mom_monthly_x, blend_v6, 2016 bars on) and composite_wide (long_only,
market_neutral) on the clean pool. Each module's own verdict is reported, and every series is scored with v3.2 (alpha t
vs SPY at the unrounded bar, deflated Sharpe >= 0.95, 192 trials) beside the old wide-pool series. Holdout not read.
blend_v6's holdout stays spent: nothing here can earn it a second look. Trials 183 -> 192, bar 3.65.

Re-registered before any run (Dec 4 ~11:10 AM ET, twice): the first pool build still kept QQQ (no SEC ID), a royalty
trust and about 75 preferreds, depositary preferreds and baby bonds. The pool rule now also removes "QQQ" and "Trust,
Series" fund names, and names reading preferred, "interest in a share", cumulative, debenture(s), senior or subordinated
notes, units of beneficial interest, royalty trust, or a coupon "%" (reason "not common stock"; per-pattern counts in
summary.json). Pool decision: ADRs ("American Depositary Shares") stay, as do Invesco Ltd and Invesco Mortgage Capital.
Fingerprints 03720d0bd4e18686 and 987dc95218ba74bd never ran.

Batch 21 fingerprint: `7c2d9a03e7daef6a`

### Clean pool build and batch 21 result (server, Dec 4 at c111e21, fingerprint 7c2d9a03e7daef6a, provenance 3c8a7aa99cd604e6)

Pool: 6,016 names ever eligible -> 4,999 kept, 1,017 removed (funds/ETFs/leveraged by name, SEC fund or shell codes, SEC
ID with no industry code, preferreds and baby bonds); TQQQ, SQQQ, NVDL, MSTX, QQQ, MARPS, ACGLN, AFGB removed; AAPL, MSFT,
O, NTRS, IVZ, IVR, TSM, BABA kept. 683 names stopped trading early: 94 got the -30% delisting bar, 589 a 0% one.

Trials 192, bar 3.652. **Nothing passes; the pool flaw moved results only a little.** Same days, clean vs old:

| series | Sharpe clean / old | 2020-on clean / old (SPY 0.62) | alpha t vs SPY clean / old | DSR clean / old |
|---|---|---|---|---|
| resid_rev_weekly (b4) | 0.560 / 0.543 | 0.55 / 0.54 | 1.07 / 1.02 | 0.46 / 0.44 |
| resid_mom_monthly (b4) | 0.499 / 0.413 | 0.61 / 0.54 | 1.42 / 1.19 | 0.40 / 0.32 |
| bab_ls (b4) | -0.229 / -0.307 | -0.23 / -0.31 | -0.32 / -0.42 | 0.02 / 0.01 |
| blend_all_cands (b4) | 0.772 / 0.772 | 0.62 / 0.62 | 1.00 / 1.00 | 0.66 / 0.66 |
| resid_rev_weekly_x (b6) | 0.454 / 0.446 | 0.55 / 0.53 | 0.99 / 0.94 | 0.33 / 0.32 |
| resid_mom_monthly_x (b6) | 0.512 / 0.469 | 0.57 / 0.54 | 1.66 / 1.50 | 0.40 / 0.35 |
| blend_v6 (b6) | 1.336 / 1.293 | 1.28 / 1.23 | 2.94 / 2.83 | 0.978 / 0.971 |
| composite long_only | 0.150 / 0.218 | same window | -1.09 / -0.86 | 0.15 / 0.19 |
| composite market_neutral | -0.257 / -0.264 | same window | -1.02 / -1.04 | 0.02 / 0.02 |

blend_all_cands is identical because batch 4 had no stock-book candidate (candidates []), so that blend holds no stock
book. blend_v6 on the clean pool: own t 3.61 below today's bar 3.65 and alpha t vs SPY 2.94 (most of its edge is SPY plus
the bond books), so it fails both; its holdout stays spent (it lost there: -0.13), and nothing here earns another look.
resid_rev's fresh 2017-19 segment still fails (-0.02). The composite was worse once ETFs left the pool (long-only 0.15 vs
the equal-weight pool 0.29). Conclusion: the leak flattered nothing that mattered; stock books on free price data stay
below SPY. Ledger row committed (192).

### blend_v6 on the clean pool kept as a watch book (Toluwani Dec 4 2026 11:20 AM ET)

Toluwani: "I also would like to keep this one" (blend_v6 on the clean pool: Sharpe 1.34, t 3.61 vs bar 3.65). Kept tier
(paper only, watched, not a pass, never examined again: its one exam look on the old pool lost, -0.13 vs SPY 0.73).
scripts/paper_track.py now also tracks resid_rev_weekly_x_clean, resid_mom_monthly_x_clean and blend_v6_clean from
2026-12-01 (pool filtered by the clean rule's name test on Alpaca's live asset names plus wide_clean/removed.csv; a
forward delisting gets no -30% bar: untested). The old-pool blend_v6 record continues unchanged beside it. Edge
breakdown (reporting only): scripts/v6_edge.py -> research/books/blend_v6_edge.json.

## Batch 22: SEC filing events x prices (registered Dec 4 2026, protocol v3.2, server)

Fresh data: EDGAR's full filing index (form.idx, 2015-2025) joined to the clean pool's prices (scripts/sec_events_batch22.py).
Rules fixed from the literature, nothing fitted: late filers (NT 10-K / NT 10-Q) shorted 60 sessions (neighbour 20),
2% per event, short capped at 50%, SPY-hedged, borrow 5%/yr; activist Schedule 13D targets held long 60 sessions (neighbour
20), 2% per event, capped at 100%, SPY-hedged. Entry on the close of the first session after the filing date. Stocks: clean
pool, SEC ID mapped, $2+ and $0.5m median daily dollar volume. blend_v22 = batch 3 blend of SPY, tlt_month_end, rebal_flow_ls
and the two 60-session books. Window 2016-07 to 2025-06-30 (holdout not read). v3.1 tiers + v3.2 significance (197 trials),
cost stress, ledger row via run_guard. Trials 192 -> 197.

Batch 22 fingerprint: `4943dd5a4d5ccda8`

### Batch 22 result (server, Dec 4 at 41bf2f7, fingerprint 4943dd5a4d5ccda8, provenance 0d78f61d584740ad)

Trials 197, bar 3.658. Events mapped to the clean pool: late filers 3,323 (1,013 tradable), activist 13D 4,922 (2,343
tradable). **Nothing passes the significance bar; one lead.**

| book | 2020-on (SPY 0.61) | full 2016-07 on | max drop | alpha t vs SPY | DSR | tier |
|---|---|---|---|---|---|---|
| late_filer_short (60d) | 0.803 +/-0.49 | 0.649 | -22% | 2.42 | 0.55 | below (recent t < 2) |
| late_filer20_short | 0.987 +/-0.52 | 0.700 | -14% | 2.35 | 0.61 | close to goal |
| activist_long (60d) | -0.443 | -0.378 | -63% | -1.34 | 0.00 | below |
| activist20_long | -0.839 | -0.664 | -51% | -2.13 | 0.00 | below |
| blend_v22 | 1.072 +/-0.54 | 1.129 | -7.7% | 2.73 | 0.939 | kept (not a pass) |

Late filers: shorting companies that announce a late 10-K/10-Q earns about 6-9% a year over SPY with beta near zero,
covid drop -5%, 2022 -5 to -10%, and survives 3x costs (Sharpe halves only at 6-9x). It is the first fresh-data book with
an alpha t above 2.3, though under the 3.66 bar. Activist 13D targets lost heavily on the clean pool (the published
effect does not show here); flipping that sign afterwards would be fitting to this result, so it is not done.
blend_v22 (SPY + two bond-flow books + the two 60-day event books): Sharpe 1.13 since 2017, 1.07 since 2020, worst
drop -7.7%, 13.1% a year vs SPY 14.4%; alpha t 2.73 and DSR 0.939 miss v3.2's bars. Ledger row committed (197).

## Batch 23: SEC distress events and the late-filer mix (registered Dec 4 2026, protocol v3.2, server)

Follow-up to batch 22's lead, rules fixed first (scripts/sec_distress_batch23.py): blend_v23 = batch 3 blend of SPY,
tlt_month_end, rebal_flow_ls and late_filer20_short (no activist book). Other distress filings from each company's SEC
history (original 8-K items): 4.01 auditor change, 4.02 non-reliance/restatement, 3.01 delisting notice, each a 20-session
SPY-hedged short with batch 22's sizing and costs; distress20_short shorts all four kinds (NT filings included);
blend_v23_distress = kept mix + distress20_short. Every-regime test on late_filer20_short reported (not a trial).
Trials 197 -> 203.

Batch 23 fingerprint: `790038f272f061a4`

### Batch 23 result (server, Dec 4 at cd0ed09, fingerprint 790038f272f061a4, provenance 76f39fd4191efece)

Trials 203, bar 3.666. 8-K items from 4,306 companies' SEC histories (none failed): auditor changes 2,457 events (1,047
traded), restatements 728 (339), delisting notices 4,986 (1,060). **Nothing passes the significance bar.**

| book | 2020-on (SPY 0.61) | yearly 2020-on (SPY 14.4%) | full | max drop | alpha t vs SPY | DSR | tier |
|---|---|---|---|---|---|---|---|
| auditor20_short | -0.05 | 1.9% | -0.11 | -22% | -0.12 | 0.01 | below |
| restate20_short | 0.23 | 3.6% | 0.29 | -9% | 0.99 | 0.18 | below |
| delist_notice20_short | -0.20 | -1.6% | -0.11 | -42% | -0.22 | 0.01 | below |
| distress20_short (all four) | -0.06 | 0.2% | -0.04 | -53% | 0.12 | 0.03 | below |
| blend_v23 (SPY + 2 bond-flow + late filer) | **1.402 +/-0.60** | **17.3%** | 1.385 since 2017 | -10.1% | 3.37 | 0.988 | kept (not a pass) |
| blend_v23_distress | 0.75 | 10.8% | 0.94 | -23% | 1.97 | 0.83 | below |

blend_v23: covid drop -5.7%, 2022 -6.5%, beta 0.18, alpha 9.6% a year; it clears every v3.1 check (recent t, beats SPY,
crash safety, full Sharpe) and DSR at 203 trials (0.988 >= 0.95), but its alpha t vs SPY 3.37 is under the 3.666 bar, so
v3.2 calls it not significant: tier kept. Honest caveats: the late-filer leg was chosen after batch 22 showed it (that
choice is counted, but the mix is a second look at the same data); two of its parts (tlt_month_end, rebal_flow_ls) were
already seen in blend_v6's holdout; its own 2025-07 on window stays sealed (exam looks are for full passes only), so its
exam is the forward paper track. The other distress filings carry no signal (closed; not flipped). Every-regime test on
late_filer20_short (report only): positive in 5 of 7 windows (0.71 < 0.75 needed), all 3 stress windows positive, down
beta -0.03, worst calm 2016-17 -3.4%: not robust by the rule, close. Ledger row committed (203).

## Exam of blend_v23 (protocol v3 own-exam steps; registered Dec 4 2026 before any number is read; report only)

Asked by the coordinator after batch 23. blend_v23 is not a full pass (alpha t 3.37 < 3.666), so its 2025-07 on window
stays sealed and the tier cannot rise above kept whatever this shows; the forward paper track (scripts/paper_track.py,
from 2026-12-01) is its final exam. These are the in-sample exam steps, one look, nothing selected or reweighted, no
trials added (scripts/exam_v23.py, same window, pool, rules and costs as batch 23). Pass marks, fixed now:

1. Halves by ticker (sha256(symbol) even = A, odd = B; late-filer events only). On each half: late_filer20_short 2020-on
   Sharpe >= 0.35 and alpha t vs SPY >= 1.0 (a uniform edge on half the names keeps about 0.99/sqrt(2) = 0.70; the mark
   is half of that), and blend_v23 rebuilt with that half 2020-on Sharpe >= 1.0 and above SPY's. Both halves were in batch
   22's sample, so this tests that the edge is spread across names, not that it holds on unseen names.
2. Costs: blend_v23 at 3x trading costs (late-filer stock trades, SPY hedge, the blend's rebalancing; the bond-flow
   parts' own costs stay at 1x as stored; borrow and spread at 1x): Sharpe >= 1.0 and excess return above zero.
3. Deflated Sharpe at 203 trials >= 0.95.
4. Every-regime rule (scripts/laptop_regimes.py: >= 75% of windows positive, >= 60% of stress windows, |down beta| <= 0.3).
5. Equal weight: 2020-on Sharpe above RSP's over the same days (RSP from the wide pool's Alpaca bars; missing reads
   "not in data" and the step neither passes nor fails).

Exam passed = every step with data passes. The script stops before scoring if its rebuilt blend_v23 differs from batch
23's stored series.

Exam v23 fingerprint: `e22ee9eed2bc1a09`

### blend_v23 paper track

scripts/paper_track.py adds blend_v23 (batch 3 blend of SPY, tlt_month_end, rebal_flow_ls, late_filer20_short, rules
frozen) from 2026-12-01, tier kept (watch). The late-filer book now reads EDGAR's index from SIZE_FROM (2024-06) so the
blend's 252-day risk window has the book's history; that history only sizes weights and is never scored or printed.
Holdings for live marks and the decision log (Dec 5): holdings_late_filer20_short.json and holdings_blend_v23.json, from the
same event rule (a filing dated on the last bar uses that bar's price filter, since the next session's is not known yet).
Holdings for live marks are not written for the late-filer book or blend_v23 yet (daily close record only).

## Batch 24: SEC dilution and management-change events (registered Dec 5 2026, protocol v3.2, server)

Fresh events from the same two SEC sources, rules fixed first (scripts/sec_dilution_batch24.py): 8-K item 3.02
(unregistered sales of equity) and prospectus supplements 424B5 (shelf takedowns; bond deals included, so a noisy proxy
for share sales) as the dilution kinds; 8-K item 5.02 (officer or director departure or appointment) and item 2.04
(triggering events on debt). Each a 20-session SPY-hedged short with batch 22's sizing and costs on the clean pool;
dilution20_short shorts both dilution kinds; blend_v24 = blend_v23's parts + dilution20_short, fixed before any of
these books is seen. Every-regime test on dilution20_short and blend_v24 reported (not trials). Trials 203 -> 209.

Batch 24 fingerprint: `417f39f6dbe86ff7`

Exam v23, first attempt (Dec 5, server): the script stopped itself before scoring because the rebuilt blend_v23 differed
from batch 23's stored series by at most 1.76e-07 a day over 2,134 days (tolerance was 1e-8). That is a float-level
difference, not a rule difference; the tolerance is 1e-5 from here and nothing was read on that attempt. Fingerprint
unchanged (the exam's SPEC did not change).

### Exam of blend_v23 result (server, Dec 5 at 3d3856b, fingerprint e22ee9eed2bc1a09, provenance 03b343229ae3c706)

Rebuild matched batch 23's series to 1.8e-07. **Exam not passed (4 of 5 steps pass; the every-regime step fails).**

| step | result | mark | pass |
|---|---|---|---|
| halves by ticker | A (464 names): book 0.72, alpha t 1.45; blend 1.33 > SPY 0.61. B (485): book 0.66, alpha t 1.97; blend 1.15 | book >= 0.35 and alpha t >= 1.0; blend >= 1.0 and > SPY | yes, both |
| 3x costs | blend 1.39 -> 1.35 -> 1.31; Sharpe halves at 18x costs | >= 1.0, excess > 0 | yes |
| deflated Sharpe (203 trials) | 0.988 | >= 0.95 | yes |
| every regime | 5 of 7 windows positive; stress 1 of 3 (selloff 2018 -2.0%, covid +3.6%, 2022 -0.8%); down beta 0.28 | >= 75% / >= 60% / <= 0.3 | **no** |
| equal weight (RSP) | not in data (RSP is not in the server's bar files) | > RSP | neither |

Reading: the late-filer edge is spread across names (both halves hold up, blends 1.15 to 1.33) and does not rest on
costs or on the trial count; what fails is behaviour in sell-offs, where the mix is SPY-like (its SPY leg plus beta 0.18)
and its two stress windows are small losses, not blow-ups (2018 -2%, 2022 -0.8%; covid +3.6%). Tier stays kept (alpha t
3.37 < 3.666 anyway); the forward paper track remains the final exam. No holdout look.

### Batch 24 result (server, Dec 5 at 3d3856b, fingerprint 417f39f6dbe86ff7, provenance f4206ffbc6c20cef)

Trials 209, bar 3.674. Events on the clean pool: 8-K 3.02 unregistered sales 12,240 (4,449 traded), 424B5 takedowns
17,434 (12,090), 5.02 officer changes 75,128 (47,250), 2.04 debt triggers 404 (221). **Nothing passes the significance
bar; one new lead and the best mix so far, both kept tier.**

| book | 2020-on (SPY 0.61) | yearly 2020-on (SPY 14.4%) | full | max drop | alpha t vs SPY | DSR | tier |
|---|---|---|---|---|---|---|---|
| unreg_sale20_short (8-K 3.02) | **1.099 +/-0.54** | 18.1% | 1.096 | -33% | 3.38 | 0.924 | kept (not a pass) |
| takedown20_short (424B5) | 0.36 | 5.6% | 0.15 | -26% | 0.47 | 0.09 | below |
| officer_change20_short (5.02) | -0.25 | 0.5% | -0.37 | -30% | -0.71 | 0.00 | below |
| debt_trigger20_short (2.04) | -0.17 | 1.7% | -0.12 | -12% | -0.09 | 0.01 | below |
| dilution20_short (3.02 + 424B5) | 0.74 | 9.5% | 0.56 | -27% | 1.70 | 0.44 | below (recent t < 2) |
| blend_v24 (v23 parts + dilution) | **1.493 +/-0.62** | **17.4%** | 1.44 since 2017 | -16% | 3.54 | 0.991 | kept (not a pass) |

Unregistered share sales (8-K item 3.02: private placements, PIPEs, warrant and convertible deals) shorted 20 sessions:
about 14% a year over SPY with beta -0.09, covid -9%, 2022 -8%, survives 3x costs (Sharpe 0.83); alpha t 3.38 under
the 3.674 bar and DSR 0.924 under 0.95, so not significant; worst drop -33% for the book alone. The 424B5 proxy is noise
(bond and large-cap deals mixed in) and dilutes the union to 0.74. Officer changes and debt triggers carry nothing
(closed). blend_v24 clears the 1.2 goal on recent walk-forward (1.49), beats SPY's return (17.4% vs 14.4%), is robust
by the every-regime rule (6 of 7 windows, stress 2 of 3, down beta 0.16), covid -7.3%, 2022 -4.3%, but its alpha t 3.54
is under the bar: tier kept. A mix with unreg_sale20_short in place of the union would be a choice made after seeing
this result; if tried, it is a registered trial of its own (not done here). Ledger row committed (209).

### blend_v24 and the share-sale short on the paper track (Dec 5 2026)

scripts/paper_track.py now follows unreg_sale20_short, dilution20_short and blend_v24 (rules frozen from batch 24) from
2026-12-01, tier kept (watch), beside blend_v23. Events on the paper pool: 424B5 and NT rows from one EDGAR index read
(paper/sec_index/form_*_v2.csv, PAPER_FORMS); 8-K item 3.02 from batch 23's 8-K store for history plus a live top-up
(data.sec.gov submissions for companies with an 8-K in the last 25 sessions, cached under paper/sec_8k_live; the index
alone names no items). Holdings files and decision-log lines for all three; the mix's stock legs are the two event
books' shorts scaled by their mix weights, with the SPY hedge folded into the SPY line. Untested on live data until the
22:40 run of Dec 5.

## Batch 25: filing lag and the share-sale mix (registered Dec 5 2026, protocol v3.2, server)

Fresh signal from data we already read (scripts/sec_filing_lag_batch25.py): a company's own 10-K / 10-Q timing. A
filing at least 7 calendar days later than the same form a year earlier (nearest within 45 days; amendments excluded) =
slipped filer, shorted 20 sessions (slip20_short); at least 7 days earlier = early filer, held long 20 sessions
(early20_long). Chambers and Penman (1984) and the late-filer literature; 7 days and 20 sessions fixed, not searched.
Batch 22's sizing and costs (shorts capped 50%, longs 100%, SPY hedge). blend_v25a = batch 23's parts with
unreg_sale20_short in place of batch 24's dilution union: that leg was chosen after seeing batch 24, so it is a counted
trial labelled hindsight. blend_v25 = blend_v25a's parts + slip20_short + early20_long, fixed before the lag books are
seen. Every-regime test on all four reported (not trials). Trials 209 -> 213 as first registered; re-registered Dec 5
10:55 AM ET with only the ledger position changed (216 -> 220), because batch 26 runs first (Toluwani wanted to see it
before the presentation), and again Dec 5 11:12 AM ET (223 -> 227, bar 3.695) because the intraday batch 27 also runs
first (his ask at 11:08 AM ET). Nothing had been run or read at either change; only the ledger numbers in the SPEC
moved. Old fingerprints dd7708ca801e48fb and 2eb38bf8a8ac032e are retired. Runs on the test-site batch runner
(docs/batch_queue.json), which refuses it unless the ledger reads 223.

Batch 25 fingerprint: `feb8c573c800bf4f`

### Batch 25 result (ran Dec 5 2026 11:22 AM ET on the test copy by the batch runner; ledger 227, bar 3.695, provenance ad077692d32db4d8)

Trials 223 -> 227. **blend_v25a is the first series in tier "passes" under protocol v3.2, and it is labelled hindsight.**
Both fresh books fail. Data before 2025-07-01 as in batches 22-24; 2025-07 on stays sealed.

| Series | Recent WF Sharpe 2020-25 (+/- SE; SPY 0.61) | %/yr 2020-25 (SPY 14.4%) | Full WF Sharpe | Max dd | covid / 2022 | Alpha t (bar 3.695) | DSR | Regime robust | Tier |
|---|---|---|---|---|---|---|---|---|---|
| blend_v25a (SPY, TLT month-end, rebal flow, late-filer short, share-sale short) | 1.66 +/- 0.66 | 20.0% | 1.69 | -15.2% | -7.7% / -4.4% | 4.26 | 0.999 | yes (86% of windows, 2 of 3 stress, down beta 0.17, worst 2018 selloff -0.3%) | **passes (hindsight)** |
| blend_v25 (the above + both lag books) | 1.25 +/- 0.57 | 13.1% | 1.32 | -17.4% | -6.9% / -7.3% | 3.25 | 0.983 | no (stress 1 of 3, worst rates_2022) | kept |
| slip20_short (10-K/Q filed 7+ days later than a year before) | n/a | 2.7% | 0.03 | -25.2% | | 0.47 | | no | below (closed) |
| early20_long (filed 7+ days earlier) | n/a | -8.7% | -0.15 | -48.0% | | -0.73 | | no | below (closed) |

Reading. The filing-lag signal is dead on this pool: neither direction earns its costs, and adding the two books to the
mix (blend_v25) only dilutes it. The pass comes from recombining the SEC-filing shorts of batches 22 and 24 with the
bond-flow parts; no new alpha was found in this batch. What the pass means and does not mean:

- The five parts and the inverse-volatility weights (10% vol target, 2x gross cap, monthly, 252-day window, no fitted
  numbers) were written in the fingerprinted spec and here before the run.
- Hindsight: the share-sale leg replaced batch 24's dilution union because it was the stronger leg in batch 24's
  result. It is one counted trial, but picking the better of two seen legs is selection the bar does not fully price.
- Significance: alpha t 4.26 over the 3.695 bar, DSR 0.999 at 227 trials, beta 0.13, alpha about 12.7% a year over SPY.
- The standard error of the 2020-on Sharpe is 0.66: 1.66 is not distinguishable from 1.0 on 5.5 years.
- Not run on this mix: 2x/3x cost stress and the ticker-half split (the parts survived 3x in their own batches;
  blend_v23 went 1.39 -> 1.31 at 3x). Registered below as "Exam of blend_v25a", report only.
- Holdout: a look at 2025-07 on is weak evidence for this mix, because tlt_month_end and rebal_flow_ls already had
  their look spent with blend_v6 (both poor in that window). Not recommended; forward paper (from Dec 2026) is the exam.

Words for the Lab and the presentation: "passed the registered back-test bars after 227 counted trials, labelled
hindsight, cost and half checks pending, now on paper trading as its exam". Not "we hit 1.2". Chart
/mnt/project-files/research/sharpe-search/batch25-blend-v25a.png.

## Exam of blend_v25a (protocol v3 own-exam steps; registered Dec 5 2026 before any number is read; report only)

Same steps and marks as the exam of blend_v23, on blend_v25a, with both event books (late-filer, share-sale) rebuilt by
ticker half: scripts/exam_v25a.py, zero trials, one look, runs on the batch runner (docs/batch_queue.json, ledger must
read 227). Marks, fixed here first: (1) halves: in each half, both event books recent WF Sharpe >= 0.35 and alpha t >=
1.0, the rebuilt mix >= 1.0 and above SPY's Sharpe on the same days; (2) costs: the mix at 3x trading costs keeps
Sharpe >= 1.0 with positive excess return; (3) DSR at 227 trials >= 0.95; (4) the every-regime rule; (5) above
equal-weight S&P 500 (RSP) since 2020, or "not in data". A failed step is reported beside the tier and the paper
record; it does not raise the tier, and the tier set by batch 25 ("passes", hindsight) is not changed by passing. The
script stops before scoring if its rebuilt blend_v25a differs from batch 25's stored series by more than 1e-5 a day.

Exam v25a fingerprint: `ca7739b3dbe3311f`

### Exam of blend_v25a result (test copy, Dec 5 2026 by the batch runner, fingerprint ca7739b3dbe3311f, provenance 74985fcfedd8f7c7)

Rebuild matched batch 25's stored series (max diff 6.5e-8 a day over 2,134 days). **Every step with data passes; the
tier stays "passes (hindsight)"; forward paper is the final exam.**

| Step | Result | Mark | Pass |
|---|---|---|---|
| Ticker halves | A: late-filer 0.72 (alpha t 1.45), share-sale 0.76 (2.27), mix 1.42 +/- 0.60 (alpha t 3.50); B: late-filer 0.66 (1.97), share-sale 1.09 (3.07), mix 1.42 +/- 0.61 (alpha t 3.73); both mixes above SPY 0.61 | books >= 0.35 and alpha t >= 1; mix >= 1.0 and > SPY | yes |
| 3x costs | mix 1.69 -> 1.60 -> 1.51; alpha t 3.73 at 3x (bar 3.695); Sharpe halves at 10x costs, excess zero at 19x | >= 1.0, excess > 0 | yes |
| DSR at 227 | 0.999 | >= 0.95 | yes |
| Regimes | positive 86% of windows, 2 of 3 stress, down beta 0.17, worst 2018 selloff -0.3% | laptop_regimes rule | yes |
| Equal weight | RSP not in data | > RSP | not in data |

Caveats carried: the hindsight label from batch 25; half A's mix on its own is under the bar (alpha t 3.50); at 3x costs
the alpha t clears the bar by 0.04. The Lab (display, build thread 9680fe1) shows a result that carries a hindsight
label as "Candidate" with the warning and does not count it in "passed every bar at the goal"; the data keeps tier
"passes". Series exam_v25a_*.csv under research/books.

## Profit factor beside Sharpe (report only, Dec 5 2026)

Toluwani (Dec 5, 11:35 AM ET): could profit factor (gross gains / gross losses, "1x to 2x") replace Sharpe as the
standard, and run the earlier strategies on it; "the main goal is profit factor"; regrade everything tested and show the
effects; show it in the Lab and Bots pages. Per the standing rule nothing switches without a before/after and his yes:
scripts/profit_factor_report.py re-scores the STORED return series (research/books, every batch*/etf3/flow5/exam file
plus a named headline list and SPY) and the saved ORB card, fetches nothing, adds no trial. Profit factor is given on
daily returns, on calendar-month returns, and per trade where a series is one trade a day (batch 27) or has trades
stored (ORB); windows full and 2020-on; beside Sharpe, return a year, worst drawdown and SPY on the same days. A grid of
candidate rules (daily PF >= 1.1/1.2/1.3/1.5, monthly PF >= 1.5/1.75/2/2.5, beats SPY's monthly PF, drawdown >= -20%)
is reported for every series so a PF rule can be proposed with its before/after. Outputs research/books/
profit_factor_report.json (keys series, regrade, rule_compare_2020on, orb), profit_factor_report.csv,
profit_factor_regrade.csv.

Why not a straight swap, written before the numbers: on daily returns of a diversified book, profit factor is almost a
one-to-one function of the Sharpe ratio (daily PF of about 1.1 is SPY-like; 1.3 is roughly Sharpe 1.5), so a daily PF
bar carries no new information and a bar of 1.5 on daily returns would be far stricter than Sharpe 1.2. On monthly
returns or per trade it is a different and useful lens (how lumpy the gains are), but it ignores how long the money
was at work and how many trades there were, and it is flattered by strategies with many small wins and rare large
losses (short volatility, selling options), which is the failure the drawdown and regime checks exist to catch. The
proposal that follows the numbers will therefore be "PF added as a headline beside Sharpe, with a unit and a drawdown
guard", not "PF instead of Sharpe", unless the before/after shows otherwise.

Profit factor report fingerprint: `d27c27e112707989`

### Profit factor regrade result (test copy, Dec 5 2026 11:40 AM ET, fingerprint d27c27e112707989)

56 stored series regraded (46 strategy series plus exam halves), SPY and the saved ORB card (research/books/
profit_factor_report.json, profit_factor_regrade.csv; chart /mnt/project-files/research/sharpe-search/
profit-factor-regrade.png). blend_v6_clean has no stored series file (not in data). Since 2020 (to 2025-06; SPY monthly
PF 1.80, daily 1.15, Sharpe 0.61, 14.3%/yr):

| Series | PF monthly | PF daily | Sharpe | %/yr | Max dd |
|---|---|---|---|---|---|
| blend_v25a | 4.20 | 1.41 | 1.66 | 19.9% | -15% |
| blend_v24 | 3.59 | 1.37 | 1.49 | 17.3% | -16% |
| lev_decay_pair (etf3) | 3.56 | 1.39 | 0.10 | 3.0% | -4% |
| blend_v23 | 3.52 | 1.37 | 1.40 | 17.2% | -10% |
| blend_v26 | 3.44 | 1.35 | 1.48 | 18.3% | -20% |
| bond_me_ief_lqd | 3.34 | 1.56 | 0.68 | 5.2% | -4% |
| blend_v22 | 3.09 | 1.29 | 1.07 | 13.1% | -8% |
| blend_v25 | 3.02 | 1.32 | 1.25 | 13.1% | -17% |
| late_filer20_short | 2.69 | 1.32 | 0.99 | 11.5% | -14% |
| unreg_sale20_short | 2.56 | 1.24 | 1.10 | 18.0% | -33% |
| ORB card (per month, R) | 1.52 | not in data (no trade list stored) | | | |

Findings. Spearman rank correlation of Sharpe with monthly PF 0.91 and with daily PF 0.88 across the 46 series: the
two measures order the strategies the same way at the top. The only movers are two low-return books that profit factor
flatters (lev_decay_pair, bond_me_ief_lqd: steady tiny gains); nothing good moves down. Rule grid on 2020-on numbers:
"monthly PF >= 2.0, > SPY's monthly PF same days, return > SPY, max dd >= -20%" passes blend_v23, v24, v25a, v26 (same
set at 2.5 and 3.0); the current Sharpe >= 1.2 screen passes those four plus blend_v25 (below SPY's return). A daily PF
bar carries no new information (daily PF 1.1 ~ SPY, 1.4 ~ Sharpe 1.6 here).

Proposal posted to Toluwani Dec 5 11:45 AM ET, awaiting his yes (no switch until then): profit factor becomes a
headline beside Sharpe everywhere (done on the site, display only), and a pass CONDITION added to protocol v3.2, not a
replacement: monthly profit factor >= 2.0 and above SPY's on the same days, beside the Sharpe 1.2 bar, the significance
gate, the drawdown guard and the every-regime rule. Before/after on past results: no previously passed or kept mix
changes tier; blend_v25 would lose "kept" only if the return-above-SPY test were also adopted.

### Protocol v3.3: profit factor added to the pass rule (Toluwani's yes, Dec 5 2026 11:46 AM ET)

Toluwani said "yes to the profit factor rule" to the proposal above. Read as proposed: profit factor is ADDED to the
pass rule, not swapped for the Sharpe bar. From now (batch 28 on, and the shared scorer scripts/laptop_batch19.py
score(), keys pf_monthly_recent, spy_pf_monthly_recent, pf_daily_recent, checks.pf_rule), tier "passes" needs, beside
everything in v3.2 (recent walk-forward Sharpe >= 1.2 with t >= 2 and above SPY's, no crash worse than -20%, full
Sharpe >= 0.4, alpha t vs SPY at the ledger bar, deflated Sharpe >= 0.95, every-regime rule, cost stress reported):
**profit factor on calendar-month returns since 2020 >= 2.0 and above SPY's monthly profit factor on the same days,
with return a year since 2020 above SPY's and the worst drop since 2020 no worse than -20%** (the four parts of the
rule tested in the grid above; Toluwani's card answer in the build thread, 11:47 AM ET: "Beside Sharpe 1.2 (as
proposed)", so it is added, not a replacement).
Profit factor (monthly and daily, the strategy's and SPY's) is a headline beside Sharpe and return a year on every
result, card and batch table. Kept / close-to-goal tiers are unchanged. If Toluwani meant profit factor to REPLACE the
Sharpe 1.2 bar, the switch is one line (drop `rs >= t["goal"]`); on every stored result it changes nothing, because the
four mixes that clear PF 2.0 and beat SPY also clear Sharpe 1.2 and the reverse (blend_v25 clears both but is kept, not
passed, on alpha t). Before/after on the ledger: no result changes tier under v3.3; blend_v25a stays "passes
(hindsight)" (PF monthly 4.20 vs SPY 1.80).

### Stretch mark: Sharpe 2.0 (Toluwani, Dec 5 2026 6:50 PM ET)

"Things can have a higher Sharpe than 2.0 ... that would also be a good goal but keep all current goals." No rule
change: every goal above stays. The scorer now reports stretch_2_0 (recent walk-forward Sharpe >= 2.0) and near_stretch
(>= 1.8) for every result; anything near_stretch is flagged to him at once. The way there is the same as the way to
1.2: more independent fresh-data legs in one mix (blend_v25a sits at 1.66 +/- 0.66; single books from public data do
not reach 2.0 after costs).

## Batch 28: SEC bad-news items and distress clusters (registered Dec 5 2026, protocol v3.3, server runner)

Fresh SEC events joined to the clean pool (scripts/sec_negative_batch28.py), rules fixed here before any return is
read. Three 8-K items no batch has touched, each a bad-news disclosure with a documented drift after it: 2.06 material
impairments, 2.05 restructuring (exit or disposal costs), 3.03 modification of security-holder rights (reverse splits,
poison pills, charter-level dividend cuts). Plus one join of filings with filings: a distress cluster, the second
bad-news filing of a company within 60 days (bad news = items 3.02, 4.01, 4.02, 3.01, 2.04, 5.02, 2.05, 2.06 or an NT
10-K/10-Q), shorted from the second filing. All 20-session shorts with batch 22's sizing and costs (2% an event, short
gross capped 50%, SPY hedge, borrow 5%, 10 bps a side). Books: impair20_short, restruct20_short, rights20_short,
cluster20_short, negative_union20_short (the three items together), blend_v28 = blend_v25a's parts + negative_union20_short
(fixed now, before the books are seen; not hindsight, because the added leg is chosen before its result). Scoring v3.3:
v3.2 gates plus the profit-factor condition, with monthly and daily profit factor reported beside Sharpe and return a
year for every book; every-regime test on all six (report only). Data: the sec_8k store (items since 2015), batch 22's
NT index, bars before 2025-07-01; no fetch. Trials 6 (227 -> 233), bar 3.701. Runs on the batch runner.

Batch 28 fingerprint: `73c3d474501a3587`

### Batch 28 result (test copy, Dec 5 2026 5:20 PM ET by the batch runner; ledger 233, bar 3.701, provenance df2f0624ab11661f)

Trials 227 -> 233. **Nothing passes. The three bad-news items and the distress cluster are dead; blend_v28 is kept
(Sharpe 1.46, significant) but fails the new profit-factor condition on its drawdown guard.** First batch scored under
v3.3 (profit factor beside Sharpe). Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80):

| Book | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | 2020-on max dd | Alpha t (bar 3.701) | DSR | Regime robust | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|
| impair20_short (8-K 2.06) | 0.21 +/- 0.43 | 3.0% | 3.15 / 1.40 | -5% | 0.07 | 0.02 | no | below (closed) |
| restruct20_short (2.05) | 0.08 +/- 0.43 | 3.0% | 1.51 / 1.10 | -12% | 0.28 | 0.02 | no | below (closed) |
| rights20_short (3.03) | 0.41 +/- 0.45 | 7.2% | 1.62 / 1.13 | -36% | 1.16 | 0.22 | no | below (closed) |
| cluster20_short (2nd bad-news filing in 60d) | 0.09 +/- 0.43 | 3.1% | 1.31 / 1.06 | -33% | 0.67 | 0.05 | no | below (closed) |
| negative_union20_short | 0.22 +/- 0.43 | 4.8% | 1.39 / 1.08 | -41% | 0.67 | 0.07 | no | below (closed) |
| blend_v28 (v25a parts + union) | 1.46 +/- 0.61 | 18.5% | 3.71 / 1.35 | -23% | 3.74 | 0.991 | yes (86%, stress 3/3) | kept |

Reading. The impairment, restructuring and rights-change items carry no tradable drift on this pool at 20 days: all
three books earn T-bill-like returns (3%/yr) with tiny activity (impair20_short's PF of 3.15 on monthly returns is the
profit-factor trap again: almost no exposure, so the few positive months dominate). The cluster idea (a second bad-news
filing within 60 days) does not work either: the names are already down and the shorts lose through the 2020-21
recovery (worst window for every book). blend_v28 clears the Sharpe bar, the alpha-t bar (3.74 vs 3.70) and DSR, but its
2020-on worst drop is -23% against the -20% guard in the profit-factor condition, so it is kept, not passed; it is also
worse than blend_v25a (1.66, -15%) on every count, because the union leg adds a -41% drawdown book at a sizeable
inverse-vol weight. No reweighting (that would be a new trial). Bad-news 8-K item shorts are closed as a family; the
SEC edges that work remain the two already kept (late filers, unregistered share sales). Chart
/mnt/project-files/research/sharpe-search/batch28-bad-news.png.

## Batch 30: share-supply filings and IPO lockups (registered Dec 5 2026, protocol v3.3, server runner)

Fresh SEC events from a part of EDGAR's full index no batch has used (scripts/sec_supply_batch30.py), joined to the
clean pool, rules fixed here before any return is read. Every one is an announced or forced increase in the supply of a
company's shares, the family the two kept SEC edges (NT late filers, 8-K 3.02 unregistered sales) belong to: S-3 and
S-3ASR shelf registrations (shelf20_short); Form D exempt-offering notices (formd20_short); a company's 424B4 prospectus
after its first one, a seasoned public offering (followon20_short); and the end of the IPO lockup, 180 calendar days
after a company's first 424B4, shorted from 8 calendar days before it for 10 sessions (lockup10_short). Batch 22's
sizing and costs (2% an event, short gross capped 50%, SPY hedge, borrow 5%, 10 bps a side). supply20_short = shelf +
Form D + follow-on together; blend_v30 = blend_v25a's parts + supply20_short, fixed now before any of these is seen.
Scoring v3.3 with profit factor and the 2.0 stretch flag beside Sharpe; every-regime test on all six (report only).
Data: form.idx rows for these forms (fetch step, cached under research/sec_index_supply), bars before 2025-07-01.
Trials 6 (239 -> 245, after the day desk's batch 29), bar 3.714. Runs on the batch runner (steps fetch, run).

Batch 30 fingerprint: `0ec72944fb412aa1`

### Batch 30 result (batch runner on the test copy, Dec 5 2026 7:30 PM ET; ledger 245, bar 3.714, provenance 8fffe7037bbf5382; row committed 8fa4ce4)

Trials 239 -> 245. **formd20_short passes every pre-registered bar with no hindsight label: the first such result of
the search.** Shelf registrations, seasoned offerings and IPO lockups are dead; blend_v30 is kept (significant, fails
the -20% guard). Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80):

| Book | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | 2020-on max dd | Alpha t (bar 3.714) | DSR | Regime robust | 3x costs | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|
| shelf20_short (S-3, S-3ASR) | 0.09 +/- 0.43 | 3.1% | 1.32 / 1.06 | -33% | 0.43 | 0.05 | no | -0.40 | below (closed) |
| **formd20_short (Form D)** | **1.51 +/- 0.63** | **17.2%** | **3.45 / 1.38** | **-13.5%** | **3.84** | **0.989** | **yes (100%, stress 3/3, down beta -0.27)** | **1.26** | **passes** |
| followon20_short (2nd+ 424B4) | 0.38 +/- 0.44 | 4.5% | 1.94 / 1.19 | -14% | 0.95 | 0.20 | no | 0.23 | below (closed) |
| lockup10_short (IPO + 172d) | -0.17 +/- 0.43 | 1.6% | 1.33 / 1.08 | -10% | -0.08 | 0.02 | no | -0.23 | below (closed) |
| supply20_short (shelf + Form D + follow-on) | 0.55 +/- 0.46 | 7.7% | 1.78 / 1.15 | -30% | 1.81 | 0.41 | yes | 0.11 | below |
| blend_v30 (v25a parts + supply) | 1.53 +/- 0.63 | 18.6% | 3.61 / 1.36 | -22.5% | 4.01 | 0.997 | yes (100%, stress 3/3) | not run | kept |

Stretch line (Sharpe 2.0): none; nothing at or above 1.8.

Reading. A Form D is a company's notice that it sold securities without registering them, which for a listed company
is almost always a private placement (a PIPE, convertible notes, warrants): the same economic event as the 8-K 3.02
book kept in batch 24, read from a different filing. Shorting the pool's Form D filers for 20 sessions after the notice,
SPY-hedged, earned 17.2%/yr since 2020 with a worst drop of -13.5%, was positive in all 14 regime windows and in all
three stress windows, and barely moves under costs (Sharpe 1.39 full sample at 1x, 1.26 at 3x; halves only at 11.7x).
Alpha t 3.84 against the bar of 3.714 at 245 trials, deflated Sharpe 0.989 at 245 trials, monthly profit factor 3.45
against SPY's 1.80, return above SPY's: every condition of v3.3 is met, and the book was named and sized in the
registration above before any number was read. Caveats, in order of weight: the standard error is wide (+/- 0.63, so the
2020-on Sharpe is somewhere between about 0.9 and 2.1); the book is small (1,031 events used of 3,863, the rest removed
by the $2 price and $0.5m volume filters; 610 names; average short gross 17%, so about eight names at a time), so it is
a sleeve, not a portfolio; it is one more short-dilution book and its overlap with unreg_sale20_short (same companies,
near the same dates) is not yet measured; and the Sharpe-difference t against SPY is only 1.37 (the gate is alpha t,
which is 3.84, but the two books' Sharpes are not statistically distinguishable on 5.5 years). The exam below
(report only) settles the overlap and the ticker halves; forward paper is the final exam. The other supply events have
no edge at 20 days: shelf registrations are routine housekeeping at large companies (6,063 events, half the pool's
short gross all the time, 3%/yr), seasoned offerings are already priced by the first session after the prospectus, and
the lockup-expiry short loses money (the known 2000s lockup drift is gone or priced in earlier). The union book
inherits the shelf book's noise. blend_v30 (1.53, 18.6%/yr, PF 3.61, alpha t 4.01, DSR 0.997, every regime positive)
clears every bar but the -20% guard (2020-on worst drop -22.5%, from the supply leg's 2020-21 recovery losses), so it
is kept, below blend_v25a (1.66, -15%). Form D's by-year counts are steady (300-440 a year on the pool) and the 2021
spike seen in 424B4s is absent, so the edge is not a SPAC-era artefact. Closed: shelf, follow-on, lockup. Chart
/mnt/project-files/research/sharpe-search/batch30-supply.png.

Next for formd20_short (all before any new trial): exam report (ticker halves, overlap and daily correlation with
unreg_sale20_short and late_filer20_short, DSR at 245, regimes, RSP if in data), paper tracking from the next cron run,
and a registered blend with blend_v25a's parts (a new trial, since the leg is chosen after its result: hindsight label).

## Batch 26: machine-learning stock ranker on the clean pool (registered Dec 5 2026, protocol v3.2, server)

Toluwani asked (Dec 5) whether machine learning could help and to start testing it. One cross-sectional model ranks
every eligible clean-pool stock (price >= $5, 20-day median dollar volume >= $1M, 252 sessions of history) at each
month end by its expected next-month return (scripts/ml_rank_batch26.py). Inputs fixed: 12 price/volume inputs
(12-1 and 6-1 momentum, 1-month and 1-week reversal, 60-day volatility, 252-day beta, largest daily gain last month,
dollar volume, dollar-volume trend, distance to 52-week high, illiquidity, price level) and 6 SEC event counts over
the last 126 sessions (NT 10-K/Q, 8-K 3.02, 424B5, 8-K 4.01/4.02/3.01, 8-K 5.02, all 8-Ks), each ranked across stocks.
Value and quality inputs are not in data for the clean pool. Models fixed, no tuning: ridge (alpha 10), gradient
boosting (sklearn HistGradientBoosting, 300 trees, 15 leaves, 500 per leaf, rate 0.05, seed 0), and their average
rank. Walk-forward: refit each year on every earlier month whose target had ended (expanding, purged); first hold year
2018; never a fit on the year it scores. Books per model: long top decile / short bottom decile, 100% each side,
dollar neutral (_ls), and long top decile only, unhedged (_long). Costs 10 bps a side on monthly traded weight, 3% a
year borrow on shorts, 1.5% a year spread drag on gross. blend_v26 = blend_v24's parts + ens_ls; blend_v24 on the same
days printed as a reference (not a trial). Report only: monthly IC by model, year and input, ridge coefficients,
this year / last year / 5y Sharpe, regimes, cost stress 1x-3x. docs/26 tried a similar ranker on S&P names with price
inputs only (faded after 2021); this run uses the clean pool, filing inputs and a long/short book. Data before
2025-07-01 only. Runs before batch 25 (order swapped Dec 5 10:55 AM ET, before any run; refuses unless the ledger reads
209). Trials 209 -> 216, bar 3.682. First fingerprint d02525fd80e54f2b (ledger 213) is retired.

Batch 26 fingerprint: `528279fe2d7865d6`

### Batch 26 result (ran Dec 5 2026 10:54 AM ET on the test copy; ledger 216, bar 3.682)

Nothing passes; blend_v26 is "kept" only because blend_v24 already is, and adding the ML book did not raise it.

| Book (walk-forward from 2018-01, after costs) | Sharpe 2020 on | SPY same days | Return/yr 2020 on | SPY | Full Sharpe | Max DD | Alpha t vs SPY | DSR | Tier |
|---|---|---|---|---|---|---|---|---|---|
| ridge_ls | 0.53 | 0.61 | 13.1% | 14.4% | 0.35 | -62.9% | 1.21 | 0.24 | below |
| gbm_ls | 0.48 | 0.61 | 12.6% | 14.4% | 0.35 | -39.2% | 1.04 | 0.23 | below |
| ens_ls | 0.59 | 0.61 | 15.3% | 14.4% | 0.41 | -55.9% | 1.31 | 0.29 | below |
| ridge_long | 0.31 | 0.61 | 7.4% | 14.4% | 0.26 | -39.3% | -2.10 | 0.17 | below |
| gbm_long | 0.41 | 0.61 | 11.0% | 14.4% | 0.37 | -51.6% | -0.62 | 0.26 | below |
| ens_long | 0.37 | 0.61 | 9.5% | 14.4% | 0.33 | -48.9% | -1.06 | 0.22 | below |
| blend_v26 (v24 parts + ens_ls), from 2019 | 1.48 | 0.61 | 18.3% | 14.4% | 1.43 | -19.7% | 3.20 | 0.98 | kept |
| blend_v24 same days (reference, not a trial) | 1.49 | 0.61 | 17.4% | 14.4% | 1.51 | -16.0% | 3.26 | 0.99 | kept |

- The ranking is real but small: monthly IC 0.051 (t 3.38) for the average model, 0.065 since 2020; ridge 0.052 (t 3.30),
  boosting 0.042 (t 2.86). Strongest single inputs: SEC distress 8-Ks (IC t -6.7), NT late filings (-4.9), 8-K 3.02
  share sales (-4.7), illiquidity (-4.5), dollar volume (+4.3), volatility (-3.2), lottery days (-3.1), 52-week high (+2.8).
- Costs eat it: long/short turnover about 1.9 to 2.4 of capital a month; Sharpe halves at 1.5x to 1.6x costs (rests on
  costs). 2019 and 2020 lost 16% and 24% (ens_ls), then 2021 to 2024 made money. Boosting lost in 2025 H1 (IC -0.09).
- Long-only top decile trails SPY on return and Sharpe in every model (beta about 1, no alpha).
- Windows (ens_ls / SPY): 2025 H1 0.09 / 0.43, 2024 1.53 / 1.44, 5y 0.86 / 0.80; 10y not in data.
- Lesson: the useful information is already in the SEC event books (late filer, share sale); a monthly full-pool
  ranker adds trading cost, not a new edge. Next ML try, if any: lower-turnover ranking (quarterly, or only trade
  names that move across the decile by a margin) on the same inputs, registered as a new batch. Chart
  docs/samples/29-batch26-ml-ranker.png.
## Batch 27: intraday index-ETF day books (registered Dec 5 2026, protocol v3.2, server)

Toluwani asked (Dec 5) to keep looking for intraday strategies. The only day family tested so far, opening-range
breakout, lost after costs (batches 1-2, 20 trials). This batch takes the intraday rules with the best published
after-cost evidence on index products and fixes them as published, before any return is read
(scripts/intraday_batch27.py). Data: Alpaca SIP 5-minute bars for SPY, QQQ and IWM (minute.sqlite3; `fetch` tops
them up and prints coverage per year), full 78-bar sessions only (half days skipped), data before 2025-07-01, scored
from 2016-07-01 (the 5-minute history starts in 2016, so the 2008 crash window is not in data). A bar's timestamp is
its start; a signal read at a bar's close fills at the next bar's open; the day ends at the close of the 15:55 bar.
Each book trades the three ETFs equally.
- lasthalf_rod: sign of the prior close to 15:30 return, held 15:30 to the close, 1x (Baltussen, Da, Lammers and
  Martens, JFE 2021: short-gamma and leveraged-ETF hedging trade with the day's move; one-tick costs left a positive
  Sharpe in S&P futures).
- lasthalf_fh: the same trade signed by the prior close to 10:00 return (Gao, Han, Li and Zhou, JFE 2018).
- lasthalf_rod_big: lasthalf_rod only when the move to 15:30 is at least 1%.
- noise_long / noise_both: Zarattini, Aziz and Barbon (2024) "Beat the Market" final rules: noise band from the
  14-day average move from the open at each time of day, checks at :00 and :30 from 10:00 to 15:30, stop at the
  band or VWAP, out at the close, size min(4, 2% / 14-day daily vol). Long only, and both sides. (An independent NQ
  replication found the long side held 2018-2026 and the short side did not; both are counted here.)
- gap_fade: opening gap of 0.5% or more faded from the 09:35 open, out at the prior close or the close.
- blend_v27: blend_v24's parts + lasthalf_rod + noise_long (house monthly inverse-vol blend), picked now.
Costs per side 1x: SPY 1.5 bps, QQQ 1.5 bps, IWM 2.0 bps (every entry, exit and reversal); 2x and 3x reported.
Gates: v3.2 (recent walk-forward Sharpe 2020-on with t >= 2 and above SPY's, full Sharpe >= 0.4, alpha t vs SPY at
the ledger bar, deflated Sharpe >= 0.95). Day desk also needs 100 out-of-sample trades (docs/28). Report only, not
trials: random-direction twin (200 runs, same days and costs) for the sign books, years, regimes, and the return a
year at SPY's volatility (an illustration). Futures versions (NQ/ES, lower costs) belong to Cervo's own ledger and
KH's approval and are not run here. Runs right after batch 26, before batch 25 (order swapped Dec 5 11:08 AM ET at
Toluwani's ask, before any run; refuses unless the ledger reads 216). Trials 216 -> 223, bar 3.690. First
fingerprint 9d59cf2cbc08248a (ledger 220) is retired.

Batch 27 fingerprint: `958007a51e6c5efa`

### Batch 27 result (ran Dec 5 2026 11:12 AM ET on the test copy, Toluwani's paste; ledger 223, bar 3.690, provenance e2dd5e9ff94852e8)

Nothing passes; every day book is "below", and the index-ETF day books are closed. Coverage: SPY 2,726, QQQ 2,724,
IWM 2,721 full sessions 2016-2026 (233 full sessions in 2026); scored 2016-07-01 to 2025-06-30.

| Book | Trades (ETF-days) | Recent WF Sharpe 2020-25 (SPY 0.61) | %/yr 2020-25 (SPY 14.4%) | Full Sharpe 1x / 2x / 3x | Before costs (est.) | Alpha t |
|---|---|---|---|---|---|---|
| lasthalf_rod | 7,067 | -1.15 | -3.6% | -1.37 / -3.18 / -4.98 | +0.44 | -4.44 |
| lasthalf_fh | 7,067 | -2.17 | -8.2% | -2.22 / -4.08 / -5.95 | -0.36 | -6.57 |
| lasthalf_rod_big | 2,251 | -0.79 | -1.0% | -0.59 / -1.31 / -2.01 | +0.13 | -2.17 |
| noise_long | 2,310 | 0.15 | 3.5% | -0.01 / -1.19 / -2.34 | +1.17 | -0.76 |
| noise_both | 4,304 | 0.10 | 3.2% | 0.04 / -1.24 / -2.50 | +1.32 | 0.35 |
| gap_fade | 2,517 | -0.62 | -3.6% | -0.68 / -1.04 / -1.39 | -0.32 | -2.35 |
| blend_v27 | | 0.69 | 7.5% | 0.62 (blend) | | 1.15 |

"Before costs" is 2 x (1x Sharpe) - (2x Sharpe), exact when the cost drag is steady; it is a reading of the result,
not a test. Random-direction twin (200 runs, same days and costs): lasthalf_rod -1.37 beats the twins' 95th
percentile (-2.23), so the sign carries a little information, but break-even is at about a quarter of the charged cost
(about 0.36 bps a side); lasthalf_fh -2.22 is at the twins' 95th percentile (-2.21); lasthalf_rod_big -0.59 just under
it (-0.55); gap_fade -0.68 below the median twin's 95th percentile (0.08). The noise band reproduces its published
gross edge (about 1.2-1.3 Sharpe before costs, the paper's 1.33) but trades up to 4x leverage several times a day, and
1.5-2 bps a side takes all of it (break-even at about 1.0x). gap_fade also fails the crash check. blend_v27 (0.69)
is far below blend_v24 (1.49): the day books dilute the kept mix. Reading: on ETFs the intraday momentum edges are
smaller than their costs; only a much cheaper instrument (index futures, about 0.4 bps a side on ES) could keep the
noise-band edge, which is the family Cervo's MOMENTUM model already trades on NQ. No rule change and no rerun at a
lower cost: that would be a new registered trial. Chart docs/samples/batch27-results.png.

## Batch 29: cheaper day books (registered Dec 5 2026, protocol v3.3, server runner)

Toluwani asked (Dec 5, 6:36 PM ET) to continue the search and testing for day strategies. Batch 27 showed the
noise-band rule keeps its published edge before costs (about 1.2 Sharpe) and loses all of it to 1.5-2 bps a side on
the plain index ETFs. This batch attacks the cost two ways, rules fixed here before any return is read
(scripts/intraday_batch29.py; bars, timing, window and data cut are batch 27's).
- Cheaper exposure: the signal is read on SPY and QQQ and traded through the 3x index ETFs, long UPRO / TQQQ for a
  long and long SPXU / SQQQ for a short (no borrow). One spread buys three units of index exposure; positions are
  flat by the close, so there is no overnight leveraged-ETF decay; returns come from the 3x ETFs' own 5-minute bars.
- Fewer trades: a slow version with the band at 1.5x the average move (noted in the paper) and one entry a day.
Books: noise_lev_long and noise_lev_both (batch 27's rules, weight min(1, (2% / 14-day vol) / 3) in the 3x ETF);
noise_lev_slow_long (slow, 3x ETFs); noise_slow_long (slow, plain SPY/QQQ, weight min(4, 2% / vol));
lasthalf_lev_highvol (last half hour signed by the day so far, 3x ETFs at weight 1, only when 14-day vol is above
its 252-day median; partly hindsight, batch 27's regime table showed it positive in stress windows only);
blend_v29 = blend_v25a's parts + noise_lev_long, picked now. IWM is left out (its 3x ETF is too wide).
Costs per side 1x: SPY 1.5, QQQ 1.5, TQQQ 2.0, UPRO 2.5, SQQQ 3.0, SPXU 3.0 bps of the traded ETF; 2x and 3x reported.
Scoring v3.3: the Sharpe 1.2 rule and the profit-factor rule (monthly PF >= 2.0, above SPY's PF and return, worst
drop since 2020 >= -20%), profit factor printed beside Sharpe. Report only: Sharpe before costs, round trips a year,
years, regimes. Every book is a variant of a family batch 27 already looked at: each is a counted trial and a pass
would be labelled "hindsight variant" and go to forward paper, not to a claim. Runs after batch 28 (refuses unless
the ledger reads 233). Trials 233 -> 239, bar 3.708.

Batch 29 fingerprint: `58ef1a8473e453a6`

### Batch 29 result (batch runner on the test copy, Dec 5 2026 6:47 PM ET; ledger 239, bar 3.708, provenance c4c65475863aba0d)

Trading the noise band through the 3x index ETFs keeps part of the edge after costs. blend_v29 is in tier "passes"
under v3.3 as a **hindsight variant** (every book here is a variant of batch 27's family, and blend_v25a's
share-sale leg was itself picked in hindsight): a candidate for forward paper, not a strategy shown to work.

| Book | Round trips a year | Sharpe before costs | Recent WF Sharpe 2020-25 (SPY 0.61) | %/yr (SPY 14.4%) | PF monthly (SPY 1.80) | Worst drop 2020-on | Full Sharpe 1x / 2x / 3x | Alpha t (bar 3.71) | DSR | Tier |
|---|---|---|---|---|---|---|---|---|---|---|
| noise_lev_long | 225 | 1.44 | 1.26 +/- 0.57 | 12.0% | 4.31 | -5.9% | 0.92 / 0.39 / -0.14 | 2.44 | 0.83 | kept |
| noise_lev_both | 423 | 1.60 | 1.19 +/- 0.56 | 17.4% | 3.23 | -9.8% | 0.93 / 0.26 / -0.41 | 3.22 | 0.84 | kept |
| noise_lev_slow_long | 101 | 1.03 | 0.72 +/- 0.48 | 5.9% | 3.24 | -3.3% | 0.66 / 0.28 / -0.10 | 1.80 | 0.55 | below |
| noise_slow_long | 101 | 1.08 | 0.48 +/- 0.45 | 4.9% | 2.56 | -4.1% | 0.34 / -0.41 / -1.16 | 0.78 | 0.20 | below |
| lasthalf_lev_highvol | 219 | 0.51 | 0.13 +/- 0.43 | 3.5% | 1.35 | -28.8% | 0.03 / -0.44 / -0.92 | -0.09 | 0.04 | below |
| blend_v29 (from 2017) | | | **1.98 +/- 0.74** | **21.3%** | **5.63** | -12.2% | 1.94 (full) | **5.07** | 0.9999 | **passes (hindsight variant)** |

Reading. (1) The cheaper instrument is what matters: the same slow rule earns 0.66 through 3x ETFs and 0.34 on plain
ETFs, and batch 27's noise_long (-0.01 at 1x) becomes 0.92 full / 1.26 recent. (2) Fewer trades did not help: the
slow band halves the trades but also gives up edge. (3) noise_lev_long alone does not pass: alpha t 2.44 and DSR 0.83
are under the bars, its return (12.0%) is under SPY's so the profit-factor rule fails on that part, and it is
cost-fragile: Sharpe halves at 1.9x costs and the excess return is gone at 2.7x. The 2 to 3 bps a side charged on
TQQQ/UPRO/SQQQ/SPXU is an assumption, not a measured spread ("untested"); 2016, 2017 and 2020 were about flat.
Regimes: robust (86% of windows positive, 2 of 3 stress). (4) noise_lev_both passes the profit-factor rule (17.4% a
year) but leans on 2018 (+44%) and is not regime-robust. (5) lasthalf_lev_highvol fails; the last-half-hour line is
closed. (6) blend_v29 clears every bar (Sharpe 1.98 vs goal 1.2 and near the 2.0 stretch goal, PF 5.63, alpha t 5.07,
DSR 0.9999), but its standard error is 0.74, the day leg rests on the cost assumption, and the blend's own 2x/3x
cost stress was not run (cost_text null). Before any claim: measure real spreads on the four 3x ETFs at the fill
times, forward paper with intraday fills (the nightly close-fill tracker cannot follow the day leg), and the usual
own-exam steps. The 2025-07 on holdout stays sealed. Toluwani pressed "Approve for paper" for blend_v29 on the test
site (Dec 5 7:19 PM ET). Chart docs/samples/batch29-results.png.

## Batch 31: market mood engine (registered Dec 5 2026, protocol v3.3, server runner)

Toluwani asked (Dec 5, 6:48 PM ET) for a general market sentiment engine that combines different crowds, and chose
(7:10 PM ET) to test whether it should drive any decision. The engine is scripts/market_mood.py: five layers scored
daily from 2004 (fear: VIX, VIX/VIX3M, VVIX, SKEW; credit: HYG/IEF, LQD/IEF; breadth of index members; risk appetite:
IWM/SPY, XLY/XLP, SPY/GLD; crowd: CFTC E-mini speculator net long), each a 252-session z-score, equal layer weights,
score 0-100. Built and charted Dec 5 as a display only. Three arms, rules fixed here before any return is read
(scripts/mood_batch31.py):
- mood_overlay: blend_v25a at half size while the score is under 10 and below its value 5 sessions earlier, full
  otherwise, the rest in T-bills, 12 bps per unit traded. Built on a hindsight mix, so a pass stays "hindsight".
- mood_contrarian: SPY for 20 sessions after the score closes at 5 or below, T-bills otherwise.
- mood_split: SPY, except T-bills while credit <= -1 and breadth <= -1 and fear >= 0 (the crowds disagree).
Decided on the close of t, traded on the close of t+1; SPY switches 0.75 bps a side. Bars before 2025-07-01; SPY arms
scored from 2006-01-01. The engine's source hash is in the fingerprint. Past single-gauge timing (overlays v1/v2,
batch 10 vix_term_spy) did not pass, so the prior is weak. Limits: breadth leans to surviving names; CFTC release
delays not modelled. Runs after batch 30 (refuses unless the ledger reads 245). Trials 245 -> 248, bar 3.717.

Batch 31 fingerprint: `80d3749ef9e90f00`

## Batch 35: 8-K charter, bankruptcy, control and debt items (registered Dec 6 2026, protocol v3.3, server runner, auto queue)

Back to the SEC 8-K store with items no batch has used (scripts/sec_items_batch35.py), joined to the clean pool, rules
fixed here before any return is read; 2% an event, short gross capped 50%, long 100%, SPY hedge, borrow 5%, 10 bps a
side, 20 sessions from the close of the first session after the filing: charter20_short (item 5.03, amendments to the
articles or bylaws or a change in fiscal year: at small companies this is where reverse stock splits are reported, at
large ones routine governance, so the item is noisy by construction and the test is whether the reverse-split signal
survives the noise; short); bankrupt20_short (item 1.03, bankruptcy or receivership; short; the borrow is often
impossible in practice, so this is a test of the drift, not a tradable plan); control20_long (item 5.01, changes in
control; long); debt20_short (item 2.03, creation of a direct financial obligation; short). No blend this batch: a mix
with an untested leg has only ever lost ground (batches 28, 33, 34). Scoring v3.3 with profit factor, the per-year PF
line and the 2.0 stretch flag; every-regime test on all four (report only); fewer than 200 events used reads "not in
data" and the trial still counts. Data: the sec_8k store from 2015, bars before 2025-07-01, no fetch. Trials 4
(263 -> 267), bar 3.736. Queued on the runner.

Batch 35 fingerprint: `291f8f54bd92501b`

### Batch 35 result (batch runner on the test copy, Dec 6 2026 1:50 PM ET; ledger 267, bar 3.736, provenance in results/batch35; row committed by the runner)

Trials 263 -> 267. **Nothing: charter amendments, change of control and new-debt filings carry no 20-day drift, and the
pool has too few bankruptcies to test (12 usable events, "not in data").** Since 2020 (SPY: Sharpe 0.61, 14.4%/yr,
monthly PF 1.80, per-year PF x1.21):

| Book | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.736) | DSR | Regime robust | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|
| charter20_short (8-K 5.03; 7,481 events used) | 0.08 +/- 0.43 | 3.0% | 1.33 / 1.07 | x1.14, worst x0.82 | -30% | 0.09 | 0.02 | no | below (closed) |
| bankrupt20_short (8-K 1.03; 12 events used of 74) | 0.56 +/- 0.46 | 3.0% | 42.9 / 6.94 (12 events) | x5.7 (meaningless) | -0.5% | -0.45 | 0.01 | no | not in data |
| control20_long (8-K 5.01; 335 events) | -0.11 +/- 0.43 | 1.8% | 1.32 / 1.08 | x1.14, worst x0.99 | -9% | -0.63 | 0.01 | no | below (closed) |
| debt20_short (8-K 2.03; 14,519 events) | -0.32 +/- 0.44 | -0.2% | 1.01 / 1.00 | x1.08, worst x0.80 | -31% | -0.65 | 0.00 | no | below (closed) |

Stretch line (Sharpe 2.0): none.

Reading. Item 5.03 is governance housekeeping at most filers and the reverse-split signal, if it is there, is drowned
(3%/yr, -30% through the 2020-21 recovery, like every broad short book); item 2.03 is ordinary corporate borrowing with
no return signature; change of control events are too few and too mixed to carry a long drift. The bankruptcy book is
the profit-factor trap in its purest form: a monthly PF of 42.9 on twelve events and 3%/yr, reported only because the
table must be complete; the pool's price and volume filters remove almost every bankrupt name before the filing. The
8-K item family is now exhausted on this pool: items 2.02 (earnings), 3.01, 3.02, 3.03, 4.01, 4.02, 5.02, 2.04, 2.05,
2.06, 2.01, 5.03, 1.03, 5.01, 2.03 have all been tested; only 3.02 (unregistered sales) has an edge, and it lives in
blend_v25a and blend_v32. Chart /mnt/project-files/research/sharpe-search/batch35-items.png. Next: batch 36 turns from
new families to the anatomy of the one edge that passed without hindsight (Form D): where it sits by company size and
how long it lasts, as registered trials, because that decides capacity and the live design.

## Batch 34: forced calendar flows on the clean stock pool (registered Dec 6 2026, protocol v3.3, server runner, auto queue)

A different data family from batches 22-33: prices and volume alone (scripts/flow_stock_batch34.py), on the clean pool,
at the dates when money is forced to move, rules fixed here before any return is read. Every book is a cross-sectional
rank among the pool's eligible names on the rank date (price >= $2, median 20-session dollar volume >= $0.5m), turned into
dated events and run through batch 22's event machinery (2% a name, long gross capped 100% and short gross 50%, so a
decile of 200+ names is equal-weighted under the cap; SPY hedge of the same gross; borrow 5% on shorts; 10 bps a side):
me_loser5_long (at the session three before each month end, the bottom decile of 21-session returns, long from the next
close for 5 sessions: the last two of the month and the first three of the next, the window-dressing and rebalancing
bounce); me_winner5_short (same date and hold, the top decile, short); qe_loser5_long (the loser book at quarter ends
only); june_recon20_long (at the last session of May, among the smaller half of eligible names by dollar volume, the top
decile of 252-session returns, long 20 sessions: the names most likely to be added at the June small-cap reconstitution,
with dollar volume standing in for market cap); blend_v34 = blend_v32's parts + me_loser5_long, fixed now, HINDSIGHT by
construction (the Form D leg). Scoring v3.3 with profit factor, the per-year PF line (mean and worst year since 2020,
report only, per the Dec 6 proposal) and the 2.0 stretch flag; every-regime test on all five (report only). Data: the
clean pool's close and volume, bars before 2025-07-01, no fetch. Trials 5 (258 -> 263), bar 3.732. Queued on the runner.

Batch 34 fingerprint: `717e128657e47c9b`

### Batch 34 result (batch runner on the test copy, Dec 6 2026 12:50 PM ET; ledger 263, bar 3.732, provenance c67e8ea9def9879e; row committed by the runner)

Trials 258 -> 263. **All four calendar-flow books lose money and are closed; blend_v34 (1.74, hindsight) is blend_v32 made
worse by a dead leg.** Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80, per-year PF x1.21):

| Book | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.732) | DSR | Regime robust | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|
| me_loser5_long (month-end bottom decile, 5 sessions; 32,089 events) | -0.48 +/- 0.45 | -4.1% | 0.84 / 0.92 | x0.93, worst x0.68 | -28% | -1.29 | 0.00 | no | below (closed) |
| me_winner5_short (top decile, short) | -0.65 +/- 0.47 | -0.4% | 0.95 / 0.98 | x1.04, worst x0.70 | -15% | -1.46 | 0.00 | no | below (closed) |
| qe_loser5_long (quarter ends only) | -0.54 +/- 0.46 | -2.0% | 0.85 / 0.90 | x1.01, worst x0.48 | -18% | -0.82 | 0.00 | no | below (closed) |
| june_recon20_long (small-name 12-month winners from May's close) | -0.63 +/- 0.47 | -1.4% | 0.74 / 0.91 | x1.10, worst x0.53 | -20% | -1.30 | 0.00 | no | below (closed) |
| blend_v34 (v32 parts + me_loser5_long), HINDSIGHT | 1.74 +/- 0.68 | 18.2% | 4.29 / 1.43 | x1.52, worst x1.02 | -14.1% | 4.56 | 0.9997 | yes | passes (hindsight), below blend_v32 |

Stretch line (Sharpe 2.0): none at or above 1.8.

Reading. The month-end loser bounce and the winner fade do not exist on this pool after costs: the loser book loses
4%/yr with a -28% drop (its worst windows are the 2020-21 recovery, when last month's losers kept falling), the winner
short loses too, and both are worse at quarter ends. The June reconstitution proxy (dollar volume for size, 12-month
return for likely additions) is negative in five of six years; without real index membership the "addition" guess is
mostly noise. Turnover is the killer for all four: 5-session holds on a decile of 300 names cost 20-25 bps a round
trip, and the raw effect, where it exists, is smaller than that. blend_v34 drops to 1.74 from blend_v32's 1.94 by
carrying a losing leg at inverse-vol weight, which is the expected cost of adding a book with no edge: another reason
the blends are fixed before a batch runs and never re-weighted after. Stock calendar flows on free prices are closed, as
ETF calendar effects were in batch 17. Chart /mnt/project-files/research/sharpe-search/batch34-flows.png. Next: batch 35
returns to the SEC store with items no batch has used (5.03 reverse splits, 1.03 bankruptcy, 5.01 change in control).

## Batch 33: resale and small-cap share registrations (registered Dec 6 2026, protocol v3.3, server runner, auto queue)

The family that works is announced new share supply at small companies (late filers, 8-K 3.02 private sales, Form D
private placements). The registrations that let privately placed shares be sold into the market are a different filing
and a later moment, the overhang (scripts/sec_resale_batch33.py), joined to the clean pool, rules fixed here before any
return is read: s1_20_short (S-1 registration statements, excluding a company's first-ever S-1 since 2015, which is an IPO
registration with no listed stock yet, and counting at most one S-1 per company per 90 days so amendment chains are one
event; resale S-1s register PIPE and warrant shares; short 20 sessions); b3_20_short (424B3 final resale prospectuses, at
most one per company per 60 days, not for SIC 6000-6999 because banks and brokers file 424B3s daily for structured notes;
short 20 sessions); f_20_short (F-1, F-3, F-3ASR, foreign private issuers' registrations for the ADRs in the pool, one per
company per 90 days, excluding a first-ever F-1; short 20 sessions); resale20_short (the three together); blend_v33 =
blend_v32's parts + resale20_short, labelled HINDSIGHT by construction (the Form D leg was chosen after batch 30).
Batch 22's sizing and costs (2% an event, short gross capped 50%, SPY hedge, borrow 5%, 10 bps a side). Scoring v3.3
with profit factor and the 2.0 stretch flag beside Sharpe; every-regime test on all five (report only); a book with
fewer than 200 events used reads "not in data" and its trial still counts. Data: form.idx rows for these forms kept for
pool CIKs only (fetch step, cached under research/sec_index_resale), bars before 2025-07-01. Trials 5 (253 -> 258),
bar 3.727. Queued on the runner after the profit-factor-by-period report (steps fetch, run).

Batch 33 fingerprint: `6d6873942c2d90ba`

### Batch 33 result (batch runner on the test copy, Dec 6 2026 12:20 PM ET; ledger 258, bar 3.727, provenance c781c18b3006e777; row committed by the runner)

Trials 253 -> 258. **Three kept books, no pass: resale S-1s and foreign-issuer registrations carry a real but
under-powered short edge; 424B3s do not; blend_v33 (1.92, hindsight) fails the -20% guard by 0.8 points.** Since 2020
(SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80):

| Book | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | 2020-on max dd | Alpha t (bar 3.727) | DSR | Regime robust | 3x costs | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|
| s1_20_short (resale S-1s; 623 events used, 474 names) | 1.03 +/- 0.53 | 11.3% | 3.31 / 1.29 | -16% | 2.53 | 0.75 | yes (86%, stress 3/3) | 0.76 | kept |
| b3_20_short (424B3; 3,119 events) | 0.69 +/- 0.47 | 11.2% | 1.88 / 1.17 | -31% | 1.36 | 0.29 | no | 0.18 | below (closed) |
| f_20_short (F-1/F-3; 672 events, 346 names) | 1.09 +/- 0.54 | 9.5% | 3.61 / 1.33 | -8% | 2.70 | 0.79 | yes (86%, stress 2/3) | 0.77 | kept |
| resale20_short (union; 4,404 events) | 1.13 +/- 0.55 | 17.3% | 2.63 / 1.25 | -29% | 2.42 | 0.74 | no (down beta -0.40) | 0.54 | kept |
| blend_v33 (v32 parts + resale), HINDSIGHT | 1.92 +/- 0.72 | 23.0% | 4.87 / 1.44 | -20.8% | 4.61 | 0.9998 | yes (100%, stress 3/3) | not run | kept (fails -20% guard) |

Stretch line (Sharpe 2.0): blend_v33 1.92 is near the stretch mark (flag) but is hindsight and fails the drop guard.

Reading. Resale registrations behave like the Form D book, only thinner: the S-1 and F-1/F-3 shorts earn 10-11%/yr with
small drawdowns, are positive in six of seven regime windows and survive 3x costs, but with 600-700 usable events their
alpha t (2.5-2.7) is well under the bar at 258 trials and the deflated Sharpe (0.75-0.79) under 0.95, so they are kept
as watch books, not passes. The 424B3 book is the noisy one (3,119 events, a -31% drop through the 2020-21 recovery,
down beta -0.44) and it drags the union to -29%; the union is kept on its Sharpe (1.13) but is the worst of the three on
every risk line. blend_v33 adds the union to blend_v32 and gains nothing: 1.92 against 1.94, a wider worst drop (-20.8%,
over the guard) because the union's 2020-21 losses coincide with the other short legs'. No reweighting (a new trial).
Closed: 424B3. Kept for the paper track if Toluwani wants them: s1_20_short, f_20_short (single books, small). Chart
/mnt/project-files/research/sharpe-search/batch33-resale.png. Next: batch 34 from a different data family; the
short-supply family is now fully mapped (NT, 3.02, Form D pass or keep; 424B5, S-3, 424B4, lockup, 144, 424B3 dead;
S-1, F-1/F-3 kept but under-powered), and the three strongest legs are already in blend_v32.

### Profit factor by period (report only, 0 trials; registered Dec 6 2026 11:00 AM ET)

Toluwani asked for the average month-over-month and year-over-year profit factor of the best strategies, written like
x1.5, and a goal to push to. scripts/pf_by_period.py (fingerprint `d2bedd452cd44b4e`) reports, since 2020, for formd20_short,
blend_v32, blend_v30, blend_v29, blend_v25a, blend_v24, blend_v23, unreg_sale20_short, late_filer20_short, noise_lev_long
and SPY on the same days: the per-month PF (gross daily gains over gross daily losses inside each month: mean, median,
share of months at or above 1x, months with no losing day), the per-year PF (the same inside each calendar year, listed by
year), and the whole-period PF on monthly and on daily returns (the v3.3 goal is the whole-period monthly one). Result
recorded below when the runner forwards it.

Result (batch runner, Dec 6 2026 12:10 PM ET; research/books/pf_by_period.json and .csv; chart
/mnt/project-files/research/sharpe-search/pf-by-period.png). Since 2020-01-02, to 2025-06-30, SPY on the same days:

| Strategy | Whole period, monthly / daily | Per-month PF: median (mean), months >= x1 | Per-year PF: mean, worst year | 2020 / 21 / 22 / 23 / 24 / 25 | %/yr |
|---|---|---|---|---|---|
| blend_v32 (hindsight) | x5.12 / x1.46 | x1.39 (x2.32), 74% | x1.59, worst x1.10 | 1.10 / 1.21 / 1.41 / 1.67 / 2.13 / 2.02 | 22.4% |
| blend_v29 (hindsight) | x5.63 / x1.52 | x1.49 (x2.14), 76% | x1.63, worst x1.01 | 1.01 / 1.43 / 1.35 / 1.82 / 2.06 / 2.10 | 21.2% |
| blend_v25a (hindsight) | x4.20 / x1.41 | x1.38 (x2.20), 68% | x1.54, worst x1.02 | 1.02 / 1.23 / 1.23 / 1.61 / 2.08 / 2.07 | 19.9% |
| blend_v30 | x3.61 / x1.36 | x1.36 (x1.88), 67% | x1.49, worst x0.95 | 0.95 / 1.17 / 1.30 / 1.53 / 1.96 / 2.00 | 18.5% |
| blend_v24 | x3.58 / x1.37 | x1.35 (x1.88), 65% | x1.49, worst x1.05 | 1.05 / 1.15 / 1.18 / 1.60 / 1.99 / 1.99 | 17.3% |
| blend_v23 | x3.52 / x1.37 | x1.46 (x1.79), 68% | x1.46, worst x1.12 | 1.12 / 1.30 / 1.12 / 1.42 / 2.11 / 1.67 | 17.2% |
| Form D short | x3.45 / x1.38 | x1.48 (x2.30), 70% | x1.42, worst x1.16 | 1.19 / 1.16 / 1.72 / 1.53 / 1.56 / 1.39 | 17.1% |
| noise_lev_long (day leg) | x4.31 / x1.60 | x1.51 (x2.12), 70% | x1.60, worst x0.97 | 0.97 / 1.81 / 1.68 / 2.02 / 1.55 / 1.56 | 12.0% |
| late-filer short | x2.69 / x1.32 | x1.47 (x2.09), 71% | x1.32, worst x0.94 | 0.94 / 1.18 / 1.37 / 1.50 / 1.57 / 1.38 | 11.5% |
| 8-K 3.02 short | x2.56 / x1.24 | x1.29 (x1.61), 65% | x1.32, worst x0.87 | 0.87 / 1.07 / 1.30 / 1.55 / 1.32 / 1.81 | 18.0% |
| SPY | x1.80 / x1.15 | x1.38 (x1.62), 65% | x1.21, worst x0.89 | 1.14 / 1.40 / 0.89 / 1.35 / 1.37 / 1.13 | 14.3% |

Reading. Three different numbers hide under "profit factor". (1) The whole-period monthly PF (the v3.3 rule) is high,
x3.5 to x5.6 for the mixes, because losing days cancel inside a month and losing months are few. (2) Inside a single
month the picture is ordinary: the median month of the best mixes runs x1.4 to x1.5 against SPY's x1.38, and the mean
is inflated by a few very good months; what separates the mixes from SPY here is consistency, 68-76% of months at or
above x1 against 65%. (3) Inside a calendar year the mixes average x1.5 to x1.6 and never had a losing year since 2020
(worst x1.01-x1.12), while SPY averages x1.21 with a losing 2022 (x0.89); the single books are weaker (worst years x0.87
to x0.97 for the 8-K 3.02, late-filer and day-leg books; Form D's worst year is x1.16, the best worst-year of any
series). 2020 is the weak year for every mix (x1.01-x1.12) and 2024-25 the strong ones (x2.0+), so the per-year
numbers are rising with the SEC-event legs' recent run, which is also what a forward paper record has to confirm.
Proposal (not a rule until Toluwani's yes; reporting starts now): report the per-year PF mean and the worst year beside
the whole-period monthly PF on every result; goal to push to = per-year PF mean >= x1.5 with every calendar year >= x1.0
(no losing year); stretch = per-year mean >= x1.75 with the worst year >= x1.2 (nothing meets the stretch yet: the
best mixes' 2020 is x1.0-x1.1). The x2.0 whole-period monthly rule, the Sharpe 1.2 goal and the evidence bars stay.

## Batch 32: insider filings, completed deals and the Form D blend (registered Dec 6 2026, protocol v3.3, server runner, auto queue)

First batch registered under the auto queue (Toluwani's yes, Dec 6 2026 9:42 AM ET: after each result the next batch is
designed, registered here and queued without waiting). Fresh SEC events from parts of EDGAR no batch has used
(scripts/sec_insider_batch32.py), joined to the clean pool, rules fixed here before any return is read:
f144_20_short (Form 144, an insider's notice of a planned sale of restricted or control stock, under the issuer's CIK;
short 20 sessions; electronic filing has been mandatory only since April 2023, so most events are 2023-04 on, and if fewer
than 200 events map to the pool the book reads "not in data" while its trial still counts); ins_cluster20_long and
ins_cluster20_short (three or more Form 4 insider-transaction filings under the issuer's CIK on distinct days within 7
calendar days, dated at the third; the index does not say buy or sell, so both directions are separate trials);
acq20_short (8-K item 2.01, completion of an acquisition or disposition: short the filer 20 sessions, the post-deal
acquirer drift); blend_v32 = blend_v25a's parts + formd20_short, labelled HINDSIGHT whatever it scores because the leg
was chosen after batch 30's result. Batch 22's sizing and costs (2% an event, short gross capped 50%, long 100%, SPY
hedge, borrow 5%, 10 bps a side). Scoring v3.3 with profit factor and the 2.0 stretch flag beside Sharpe; every-regime
test on all five (report only). Data: form.idx rows for forms 4 and 144 kept for pool CIKs only (fetch step, cached
under research/sec_index_insider), the sec_8k store from 2015, bars before 2025-07-01. Trials 5 (248 -> 253, after the
mood batch 31), bar 3.722. Queued on the runner after exam_v29 and exam_formd (steps fetch, run).

Batch 32 fingerprint: `e58b1e422c3d18df`

### Batch 32 result (batch runner on the test copy, Dec 6 2026 10:12 AM ET; ledger 253, bar 3.722, provenance 8a767af16bdf765a; row committed by the runner)

Trials 248 -> 253. **No new edge: Form 144 sales, Form 4 clusters (either way) and completed-deal acquirers are dead and
closed. blend_v32 (blend_v25a's parts + formd20_short) is the strongest mix so far, 1.94, but it is a HINDSIGHT blend by
construction.** Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80):

| Book | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | 2020-on max dd | Alpha t (bar 3.722) | DSR | Regime robust | 3x costs | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|
| f144_20_short (Form 144; 48,172 events, 95% from 2023-04 on) | 0.13 +/- 0.43 | 3.2% | 1.64 / 1.13 | -10% | 0.52 | 0.05 | no | -0.28 | below (closed) |
| ins_cluster20_long (3+ Form 4 in 7 days; 70,335 events) | -0.23 +/- 0.43 | -1.3% | 0.98 / 1.00 | -47% | -1.13 | 0.01 | no | -0.71 | below (closed) |
| ins_cluster20_short | -0.85 +/- 0.50 | -3.1% | 0.73 / 0.93 | -29% | -2.95 | 0.00 | no | -1.63 | below (closed) |
| acq20_short (8-K 2.01; 3,308 events) | -0.15 +/- 0.43 | 0.7% | 1.10 / 1.02 | -30% | 0.63 | 0.07 | yes | -0.24 | below (closed) |
| blend_v32 (v25a parts + formd20_short), HINDSIGHT | 1.94 +/- 0.73 | 22.4% | 5.12 / 1.46 | -14.9% | 4.96 | 0.9999 | yes (100%, stress 3/3, down beta 0.03) | not run | passes (hindsight) |

Stretch line (Sharpe 2.0): blend_v32 1.94 is within 0.1 of the stretch mark (flag "near stretch"); nothing at 2.0.

Reading. Form 144 notices carry no 20-day drift on this pool (the sale is usually small against float and often already
executed under a 10b5-1 plan); the Form 4 cluster is a filing-intensity count with no direction and it loses both ways
(the short loses hardest, -0.85: clusters of insider reports are mostly option exercises after good news); the
completed-deal short is flat. All four are closed. The Form 144 book's history is really 2023-04 on (62,920 events, 95%
after electronic filing became mandatory), so "dead" there means dead in the last two years. blend_v32 is blend_v25a
with Form D added at inverse-vol weight: 1.94 +/- 0.73, 22.4%/yr, monthly PF 5.12, worst drop -14.9%, every regime
positive, alpha t 4.96, DSR 0.9999. It passes every v3.3 condition but is labelled hindsight (registered as such before
the run) because the Form D leg was chosen after batch 30 showed it; like blend_v29 it is a candidate to paper-track,
not a pass at the goal. Its edge over blend_v25a (1.66) is one more independent short-dilution book (Form D's
correlation with the 8-K 3.02 book is 0.50, exam above), which is also why the standard error widens to 0.73: five
of the six parts are short-supply or flow bets that share bad weeks. The queue is empty after this batch, so the Lab's
own builds may run before batch 33. Chart /mnt/project-files/research/sharpe-search/batch32-insider.png.

## Exam of formd20_short (registered Dec 6 2026 before any number is read; report only, 0 trials)

Batch 30's formd20_short passed every pre-registered bar with no hindsight label, so it takes protocol v3's own-exam
steps (scripts/exam_formd.py, server runner, one look), marks fixed here first. Nothing is selected or reweighted; the tier
cannot rise above "passes"; forward paper is the final exam. Steps and marks: (1) ticker halves (sha256(symbol) even/odd),
the book rebuilt on each half: 2020-on walk-forward Sharpe >= 0.35 and alpha t >= 1.0 on both; (2) costs at 3x: Sharpe
>= 1.0 and positive excess; (3) deflated Sharpe at the ledger count when it runs (245 or more, never fewer) >= 0.95;
(4) the every-regime rule; (5) overlap: the share of Form D events with an 8-K 3.02 unregistered-sale event for the same
company within 10 calendar days, the daily return correlation since 2020 with unreg_sale20_short and late_filer20_short,
and the book rebuilt on the Form D events with no 8-K 3.02 within 10 days (a diagnostic series, exam_formd_formd_ex_overlap_diag,
never a strategy name): passes if correlation with unreg_sale20_short <= 0.70 and the ex-overlap book has 2020-on Sharpe
>= 0.35 and alpha t >= 1.0; (6) 2020-on Sharpe above the equal-weight S&P 500 (RSP) when it is in data, else "not in
data". Rebuild check: the rebuilt book must match batch 30's stored series within 1e-5 a day before anything is scored.
Exam passed = every step with data passes. Queued on the runner after batch 31 and the day desk's exam of blend_v29.

Exam formd fingerprint: `624c5f9c6b831f90`

### Exam of formd20_short: result (batch runner, Dec 6 2026 10:00 AM ET; DSR at 248; provenance bceaea826d1e625f)

**Every step with data passes; tier stays "passes"; forward paper is the final exam.** Rebuild matched batch 30's series
exactly (2,386 days, max diff 0). (1) Halves: A (1,971 events, 653 names) 2020-on Sharpe 1.67 +/- 0.66, 11.3%/yr, PF 7.27,
dd -4.4%, alpha t 4.84; B (2,111 events, 667 names) 0.87 +/- 0.50, 8.3%/yr, PF 2.49, dd -13.7%, alpha t 1.93; both over
the 0.35 / 1.0 marks, but the edge is uneven across names (B is the weaker half and would be "close to goal" on its own).
(2) Costs: 1.39 / 1.33 / 1.26 at 1x/2x/3x, excess positive: pass. (3) DSR 0.989 at 248: pass. (4) Regimes: 7 of 7
windows positive, 3 of 3 stress, down beta -0.27: pass. (5) Overlap: 1,170 of 4,082 Form D events (29%) have an 8-K 3.02
by the same company within 10 days; daily correlation since 2020 with unreg_sale20_short 0.50 and with late_filer20_short
0.24; the ex-overlap book (2,912 events, 1,152 names) scores 1.25 +/- 0.57, 11.2%/yr, PF 3.34, dd -8.8%, alpha t 3.33,
DSR 0.94: pass (marks 0.70 / 0.35 / 1.0). So Form D is mostly a different set of events from the 8-K 3.02 book (71%
have no 3.02 nearby) and keeps its edge without them; the two books share about a quarter of their variance.
(6) RSP not in data. Reading: the result is what a real, if modest, edge looks like after one look; its one weak spot is
half B. Nothing changes in the book. Paper tracking starts Monday Dec 7 (scripts/paper_track.py 6d637fb).

## Exam of blend_v29 (registered Dec 5 2026 before any number is read; report only, 0 trials)

blend_v29 passed batch 29's bars as a hindsight variant: its day leg was designed after batch 27 showed the noise
band's edge before costs, and it sits on blend_v25a, whose share-sale leg was itself picked in hindsight. This exam
(scripts/exam_v29.py) checks the two weak points, with pass marks fixed here first. Nothing is selected or tuned, no
tier can rise, and no series built here can receive a tier or a paper account without its own registration.
Assumptions stated: 1x costs are 2.0 bps a side on TQQQ and 2.5 on UPRO (not measured: "untested"); a signal read at
a 5-minute bar's close fills at the next bar's open.
1. Costs: blend_v29 with the day leg's costs at 1x, 2x, 3x, 4x. Marks: at 2x the blend's 2020-on Sharpe is 1.2 or more
   AND above blend_v25a's on the same days (the day leg still helps); at 3x it is 1.0 or more.
2. No hindsight: blend_v23's parts + noise_lev_long (v23n) and blend_v24's parts + noise_lev_long (v24n), beside those
   mixes without the day leg on the same days. Mark: v23n 2020-on Sharpe 1.2 or more and above blend_v23's on the
   same days. These are reference series ("report, not a trial").
3. Halves: the day leg on the SPY signal alone and the QQQ signal alone. Mark: each 2020-on Sharpe 0.6 or more.
4. Report: calendar years, and the day leg's correlation with each other part.
Exam passed = steps 1 to 3 all pass. The tier stays "passes (hindsight variant)"; the final exam is forward paper
with intraday fills and measured spreads. Data before 2025-07-01; the holdout stays sealed.

Exam v29 fingerprint: `00babcd691b84e60`

### Exam of blend_v29 result (batch runner, Dec 6 2026 9:50 AM ET, ledger 248; rebuild checks 0.0)

**Exam passed on every step with data.** The tier stays "passes (hindsight variant)"; the final exam is forward
paper with intraday fills. Costs stay the written assumption (2.0 bps a side TQQQ, 2.5 UPRO; fills at the next
5-minute bar's open); measured 3x ETF spreads are being fetched by the minute-archive thread.

| Step | Mark | Result | Pass |
|---|---|---|---|
| Costs 2x | blend >= 1.2 and above blend_v25a on the same days (1.66) | 1.81 (PF 4.97, 19.5%/yr) | yes |
| Costs 3x | blend >= 1.0 | 1.64 (PF 4.37, 17.7%/yr); now just below v25a's 1.66 | yes |
| Costs 4x (report) | | 1.47; day leg alone -0.15 | |
| No hindsight: v23n | >= 1.2 and above blend_v23 on the same days | 1.75 vs 1.40 (PF 4.76, dd -8.7%) | yes |
| No hindsight: v24n (report) | | 1.82 vs 1.49 | |
| Halves | each signal alone >= 0.6 | SPY 0.86, QQQ 1.37 | yes |

Day leg alone by cost: 1.26 / 0.79 / 0.32 / -0.15 at 1x-4x. It helps the mix up to about 3x the assumed cost and
hurts beyond. Correlation of the day leg with the other parts since 2020: SPY 0.30, all others within +/-0.05.
blend_v29 by year: 2017 10.1%, 2018 11.6%, 2019 17.6%, 2020 -0.1%, 2021 17.6%, 2022 16.9%, 2023 31.4%, 2024 36.4%,
2025 (to June) 16.9%. The QQQ half carries more of the edge than the SPY half. Chart docs/samples/exam-v29.png.

### Batch 31 result (server runner, Dec 6 2026 9:48 AM ET, ledger 248, bar 3.717): the mood engine adds no decision value

| Book | Sharpe since 2020 | Return/yr | Monthly PF | Worst drop since 2020 | Alpha t | Tier |
| --- | --- | --- | --- | --- | --- | --- |
| blend_v25a as is (reference) | 1.663 | 20.0% | 4.20 | -15.2% | | passes (hindsight) |
| mood_overlay | 1.656 +/- 0.66 | 19.0% | 4.10 | -12.9% | 4.28 | passes (hindsight, inherited) |
| SPY (reference) | 0.61 | 14.3% | 1.80 | -33.7% | | |
| mood_contrarian | 0.219 | 4.8% | 3.23 | -28.3% | -0.52 | below |
| mood_split | 0.581 | 13.6% | 1.75 | -33.7% | 0.04 | below |

What it says: the overlay cut blend_v25a to half size on 2.4% of days (40 switches) and changed the Sharpe from 1.663
to 1.656: no gain, a 2.3-point softer worst drop, 1 point a year less return. Its "passes" tier is blend_v25a's,
inherited, and stays labelled hindsight; it is not a new result. Buying extreme fear lost 25.6% in 2008 and 28.3% in
2020 (the score sat at 5 or below while prices kept falling) and fails every check. The "crowds disagree" rule
almost never fired (1.7% of days) and is SPY with a 2008 drop of -51%. Like the single-gauge overlays (v1, v2,
batch 10), the combined score describes the tape as it falls rather than ahead of it. The mood engine stays a
display for pitches and meetings; no rule reads it. Chart docs/samples/batch31-results.png.

## Batch 36: anatomy of the Form D edge, by company size and holding period (registered Dec 6 2026, protocol v3.3, server runner, auto queue)

formd20_short (batch 30) is the one book that passed every bar set before it ran, with no hindsight. Before it can be
sized for a live design we need to know whether the edge lives in the smallest names (little capacity, worst borrow)
or across the pool, and whether 20 sessions is the right holding period. Five registered variants of the same Form D
event list (scripts/formd_anatomy_batch36.py), same sizing and costs as batch 30 (2% an event, short gross capped 50%,
SPY hedge, borrow 5%, 10 bps a side), rules fixed here before any return is read: formd_small20_short,
formd_mid20_short, formd_large20_short (events split into thirds by the company's liquidity at decision time, the
median 20-session dollar volume on the first session after the filing, terciles cut over all eligible Form D events
from prices and volumes only); formd10_short (all events, held 10 sessions: is the edge front-loaded?); formd40_short
(all events, held 40: does it keep going?). formd20_short is rebuilt from its stored series for the same-day comparison
and the correlation of each variant with it (report only, not a trial). These are variants of an edge already seen, so
every result is labelled "variant": a variant replaces formd20_short in the paper track or a blend only after its own
exam, never on this batch's numbers. No blend. Scoring v3.3 with profit factor, the per-year PF line and the 2.0
stretch flag; every-regime test on all five (report only); fewer than 200 events used reads "not in data" and the
trial still counts. Data: research/sec_index_supply (batch 30's fetch), bars before 2025-07-01, no fetch. Trials 5
(267 -> 272), bar 3.7403. Queued on the runner.

Batch 36 fingerprint: `6c6c35009e2d2907`

### Batch 36 result (batch runner on the test copy, Dec 6 2026 3:00 PM ET; ledger 272, bar 3.740, provenance in results/batch36; row committed by the runner)

Trials 267 -> 272. **The Form D edge is not a small-cap artefact and 20 sessions is the right hold: every size third
carries part of it (middle third strongest, largest third next, smallest third weakest and the only one that fails the
regime test); half the hold keeps most of the Sharpe on half the exposure, double the hold adds exposure and a -27%
drop but no edge. No variant beats the whole book, so formd20_short stays as it is.** Eligible Form D events 1,031
(of 4,082 index rows on pool companies); liquidity cuts at $1.7m and $10.2m a day of median dollar volume; thirds of
344 / 344 / 343 events (249 / 247 / 228 names). Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80, per-year PF
x1.21):

| Book | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.740) | DSR | Regime robust | 3x costs | Corr with formd20 | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| formd20_short (reference, all events, hold 20; not a trial) | 1.51 +/- 0.63 | 17.2% | 3.45 / 1.38 | x1.42, worst x1.16 | -13.5% | 3.84 | 0.989 | yes | 1.26 | | passes (batch 30) |
| formd_small20_short (median $0.9m/day) | 0.82 +/- 0.49 | 6.5% | 2.50 / 1.31 | x1.37, worst x0.94 | -8.8% | 2.02 | 0.63 | no (57%, stress 1/3) | 0.66 | 0.62 | below (variant) |
| formd_mid20_short ($4.0m/day) | 1.18 +/- 0.56 | 8.9% | 4.11 / 1.41 | x1.53, worst x1.14 | -5.5% | 3.14 | 0.93 | yes (100%, 3/3) | 1.03 | 0.72 | kept (variant) |
| formd_large20_short ($34m/day) | 0.97 +/- 0.52 | 6.8% | 3.55 / 1.40 | x1.48, worst x0.93 | -5.6% | 2.55 | 0.74 | yes (86%, 3/3) | 0.75 | 0.63 | close to goal (variant) |
| formd10_short (all, hold 10) | 1.28 +/- 0.58 | 10.5% | 3.70 / 1.40 | x1.41, worst x1.17 | -9.2% | 3.60 | 0.96 | yes (100%, 3/3) | 1.05 | 0.82 | kept (variant) |
| formd40_short (all, hold 40) | 1.19 +/- 0.56 | 18.4% | 2.59 / 1.26 | x1.31, worst x0.88 | -27.0% | 3.22 | 0.93 | yes (86%, 2/3) | 1.04 | 0.82 | kept (variant) |

Stretch line (Sharpe 2.0): none.

Reading. Size: each third is a third of the events, so each has about a third of the whole book's return and a lower
t by construction; what matters is the shape. The middle third (companies trading $1.7m to $10m a day) has the best
Sharpe, profit factor and regime record; the largest third (median $34m a day, names a fund can actually borrow and
trade in size) still beats SPY with a Sharpe near 1.0 and a 5.6% worst drop; the smallest third is the weakest and the
only one that loses in a stress window (the 2020-21 recovery). So the edge survives in liquid names and the capacity
question is answered in the right direction: dropping the smallest third would lose the least. That drop is not made
here: it would be a selection on this result and goes through an exam if ever proposed. Average gross short in each
third is 5.7% of the account (the whole book 17%), 7-9 names at a time.

Hold: the drift is front-loaded. Ten sessions keep 85% of the Sharpe (1.28 vs 1.51) on half the exposure (gross 8.6%
vs 17%) and the highest DSR of the batch, but earn 10.5%/yr instead of 17.2%: shorter holds mean less capital at work,
not more edge per event. Forty sessions earn a point more a year (18.4%) at the price of a -27% drop, the weakest
profit factors and two losing years by PF (2020 x0.88, 2021), so sessions 21-40 are mostly market noise on a bigger
short book. Twenty sessions stays. Both hold variants are 0.82 correlated with the reference; the size thirds 0.62-0.72.

What changes: nothing in the paper track or any blend. formd20_short keeps its batch 30 tier; the five variants are
recorded, labelled "(variant)", and none becomes a candidate. The one design idea worth an exam later, once the paper
track has months of its own data, is formd20_short without the smallest third. Chart
/mnt/project-files/research/sharpe-search/batch36-formd-anatomy.png. Next: batch 37 returns to fresh SEC forms no
batch has used (ownership and exit filings: SC 13G, 13G-to-13D switches, Form 15 deregistration, Form 25 delisting
notices, tender offers), the last untested corner of the EDGAR index on this pool.

## Batch 37: ownership and exit filings: new 13G holders, 13G-to-13D switches, Form 15, Form 25, tender offers (registered Dec 6 2026, protocol v3.3, server runner, auto queue)

The last untested corner of the EDGAR form index on the clean pool (scripts/sec_holders_batch37.py). form.idx rows
carry the subject company's CIK and the accession path, whose first number is the filer's CIK, so a filer can be
followed on one company over time. Rules fixed here before any return is read; 2% an event, short gross capped 50%,
long 100%, SPY hedge, borrow 5% on shorts, 10 bps a side, 20 sessions from the close of the first session after the
filing: g_new20_long (a filer's first Schedule 13G on a pool company, no 13G or 13G/A by that filer on it before, from
2016 so that "first" has a year of history behind it; one event per company per 10 calendar days; long); g2d20_long
(a Schedule 13D, not an amendment, by a filer with a 13G or 13G/A on the same company in the previous 365 days: a
passive holder turning active; long); form15_20_short (Form 15, 15-12B, 15-12G, 15-15D: the company deregisters, going
dark; short); form25_20_short (Form 25 and 25-NSE delisting notices, by the company or the exchange, split reported;
short); to_t20_long (SC TO-T, a third party's tender offer for the company, one per company per 60 days; long);
to_i20_long (SC TO-I, the company's own tender offer, one per 60 days; long). No blend. Scoring v3.3 with profit
factor, the per-year PF line and the 2.0 stretch flag; every-regime test on all six (report only); fewer than 200
events used reads "not in data" and the trial still counts. Data: form.idx rows for these forms 2015-2025 (fetch step,
cached under research/sec_index_holders with the filer's CIK), bars before 2025-07-01. Trials 6 (272 -> 278), bar
3.7457. Queued on the runner.

Batch 37 fingerprint: `f3bb48510ba84731`

### Batch 37 result (batch runner on the test copy, Dec 6 2026 4:12 PM ET; ledger 278, bar 3.746, provenance in results/batch37; row committed by the runner)

Trials 272 -> 278. **Nothing: long books after holder filings and tender offers lose money, going-dark and delisting
shorts earn 2-4% a year, and the third-party tender book has too few events to read.** 176,348 index rows mapped to
pool companies. Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80, per-year PF x1.21):

| Book | Events used | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.746) | DSR | Regime robust | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|
| g_new20_long (first 13G on the company) | 801 | -0.53 +/- 0.46 | -2.1% | 0.82 / 0.95 | x1.00, worst x0.76 | -34% | 0.93 | 0.05 | no (29%, stress 0/3) | below (closed) |
| g2d20_long (13D within 365 days of a 13G) | 2,083 | -0.92 +/- 0.51 | -8.1% | 0.56 / 0.89 | x0.87, worst x0.67 | -44% | -2.26 | 0.00 | no (14%, 0/3) | below (closed) |
| form15_20_short (going dark) | 230 | -0.14 +/- 0.43 | 2.4% | 2.74 / 1.40 | x1.75, worst x0.91 | -5.4% | 0.05 | 0.02 | no | below (closed) |
| form25_20_short (delisting notice) | 1,454 | 0.19 +/- 0.43 | 3.7% | 1.60 / 1.13 | x1.23, worst x0.90 | -15% | 0.46 | 0.08 | no | below (closed) |
| to_t20_long (third-party tender) | 172 | -0.88 +/- 0.50 | 1.9% | 3.73 / 1.55 (172 events) | x1.70 | -1.5% | -1.93 | 0.00 | no | not in data |
| to_i20_long (self-tender) | 223 | -1.37 +/- 0.59 | 0.3% | 1.14 / 1.04 | x1.11, worst x0.69 | -3.5% | -2.70 | 0.00 | no (14%, 0/3) | below (closed) |

Stretch line (Sharpe 2.0): none.

A correction on what the two holder books measured. The registration said the filer would be read from the accession
path of each form.idx row. The run shows that path carries the row's own CIK, not the filer's (every Form 25 row read
as "filed by the company", every company had exactly one "first 13G"), so g_new20_long became "the company's first 13G
in the window since 2016" and g2d20_long "a 13D within 365 days of any 13G on the company", by any filer. Both are
weaker definitions than the ones registered; both trials count as run. The filer-specific versions can be built by
pairing the rows that share an accession number (the filer's row and the subject company's row), and batch 38
registers them that way so that the switch idea is tested as designed rather than left half-read.

Reading. Both holder books lose heavily (-2% and -8% a year with 34-44% drops): the pool's 13G and 13D events cluster
in the names that rose most into the filing, and the twenty sessions after are give-back, not drift. The two tender
books show a design effect worth writing down: a long book's SPY hedge shorts the market at the book's full weight, so
a target stock that stops moving with the market after a tender (its return is now the deal spread) pays the hedge's
cost in a rising market and earns almost nothing; monthly PF 3.7 on 1.9%/yr with a -1.5% worst drop is the profit-
factor trap again, on a book that cannot be scaled because the names are pinned to the deal price. Merger arbitrage
is a strategy of its own with its own hedge, not an event book in this frame. Going dark (Form 15) and delisting
notices (Form 25, all filed by the company as mapped here) are known to the market before the form: the shorts earn
2-4%/yr with no regime record. With this batch the EDGAR form index is mapped on the clean pool: forms tested across
batches 22-37 are NT 10-K/Q, 13D, 13G, 8-K items 1.03 to 5.03, 424B3/B4/B5, S-1, S-3, F-1/F-3, Form D, Form 4, Form
144, Form 15, Form 25, SC TO-T/TO-I; edges found: NT late filers, 8-K 3.02 unregistered sales, Form D. Chart
/mnt/project-files/research/sharpe-search/batch37-holders.png. Next: batch 38 = the two holder books as designed (filer
paired by accession number) plus S-4 acquirers (companies registering shares to pay for a deal), the last unused form.

## Batch 38: the holder books as designed (filer paired by accession number) and S-4 acquirers (registered Dec 6 2026, protocol v3.3, server runner, auto queue)

Batch 37 read the filer of a 13G or 13D from the accession path of each form.idx row; that path carries the row's own
CIK, so its two holder books tested a weaker rule than registered. A filing has one row per entity involved, all
sharing one accession number (the last part of the File Name): for a 13G or 13D on a pool company the subject row
carries the company's CIK and the other row(s) the filer's. scripts/sec_holders_batch38.py pairs them (rows whose
accession has no other row are dropped and counted) and reruns the two ideas as designed, plus the last unused form.
Rules fixed here before any return is read; 2% an event, short gross capped 50%, long 100%, SPY hedge, borrow 5% on
shorts, 10 bps a side, 20 sessions from the close of the first session after the filing: g_new_acc20_long (a filer's
first Schedule 13G on a pool company, no 13G or 13G/A by that filer on it before, from 2016; one event per company per
10 calendar days; long); g2d_acc20_long (a Schedule 13D, not an amendment, by a filer with a 13G or 13G/A on the same
company in the previous 365 days; long); s4_20_short (Form S-4, not S-4/A, S-4MEF or POS, filed by a pool company:
shares registered to pay for an acquisition or exchange offer, the classic stock-financed acquirer; one event per
company per 90 days; short). No blend. Scoring v3.3 with profit factor, the per-year PF line and the 2.0 stretch flag;
every-regime test on all three (report only); fewer than 200 events used reads "not in data" and the trial still
counts. Data: form.idx rows for these forms 2015-2025 with the accession number (fetch step, cached under
research/sec_index_holders2), bars before 2025-07-01. Trials 3 (278 -> 281), bar 3.7484. Queued on the runner.

Batch 38 fingerprint: `50b08a8baf87572b`

### Batch 38 result (batch runner on the test copy, Dec 6 2026 5:22 PM ET; ledger 281, bar 3.748, provenance in results/batch38; row committed by the runner; the row's note field says "batch 37" by a copy error in the script's note string, the script, fingerprint and result file are batch 38's)

Trials 278 -> 281. **Nothing, and the form index is now fully mapped on the pool.** Pairing rows by accession number
worked: 577,447 index rows, 173,273 holder rows on pool companies, 172,930 paired with a filer, 343 dropped as
unpaired; 483 distinct filers made a 13G-to-13D switch. Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80,
per-year PF x1.21):

| Book | Events used | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.748) | DSR | Regime robust | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|
| g_new_acc20_long (a filer's first 13G) | 14,915 (3,519 names, gross 84%) | -0.56 +/- 0.46 | -9.6% | 0.74 / 0.93 | x0.92, worst x0.69 | -67% | 0.79 | 0.05 | no (29%, stress 0/3) | below (closed) |
| g2d_acc20_long (13D after that filer's 13G within 365 days) | 341 | -0.42 +/- 0.45 | 1.5% | 1.64 / 1.11 | x1.18, worst x0.85 | -7.1% | -0.08 | 0.04 | no (29%, 0/3) | below (closed) |
| s4_20_short (S-4 acquirers) | 1,106 | -0.19 +/- 0.43 | 1.8% | 1.37 / 1.09 | x1.27, worst x0.85 | -12.6% | -0.37 | 0.01 | no | below (closed) |

Stretch line (Sharpe 2.0): none.

Reading. With the filer read correctly, new passive holders are a crowd signal with the wrong sign: 15,000 events, a
long book at 84% gross that lost 9.6% a year since 2020 with a -67% drop, concentrated in the names that had already
run; the February pile-up of annual 13G filings puts the book long the previous year's winners right as they fade.
The passive-to-active switch, the cleanest version of the activist idea, is flat after costs (0.04 full-period
Sharpe); the 13D announcement gain is in the price before the filing date reaches the index. S-4 acquirers do not
drift over twenty sessions; whatever underperformance stock-financed acquirers have plays out over years, not weeks,
and this frame cannot hold it. All three closed. Across batches 22-38 the EDGAR form index on the clean pool has now
been tried form by form; the three edges it holds are NT late filers, 8-K 3.02 unregistered sales and Form D, and
nothing in holders, exits, deals, insiders, resale or supply registrations adds to them. Chart
/mnt/project-files/research/sharpe-search/batch38-holders-s4.png. Next: batch 39 opens the Form D documents
themselves (structured XML: security type, amount sold, industry, issuer size) to learn what inside the filing drives
the one clean edge, as registered variants.

## Batch 39: inside the Form D filing: security type, size of the raise, issuer revenue (registered Dec 6 2026, protocol v3.3, server runner, auto queue)

formd20_short (batch 30) is the one clean pass; batch 36 showed its edge in every size third. The form itself is
structured XML with what was sold and how much, and no batch has read it. scripts/formd_content_batch39.py fetches
each pool company's Form D primary_doc.xml (2015-2025, from form.idx rows with the accession number) and asks what
inside the filing drives the edge, as registered variants with batch 30's sizing and costs (2% an event, short gross
capped 50%, SPY hedge, borrow 5%, 10 bps a side, 20 sessions), rules fixed here before any return is read:
formd_equity20_short (offerings that include equity); formd_debt20_short (debt-only offerings: a falsification test,
no share supply); formd_bigraise20_short and formd_smallraise20_short (equity offerings at or above / below the median
of total amount sold divided by the company's median 20-session dollar volume on the first session after the filing,
median over eligible equity events with a stated amount); formd_norev20_short (equity offerings by issuers reporting
"No Revenues"). formd20_short is rebuilt from its stored series for the same-day comparison, and formd_doc_all (every
event with a parsed document, no selection) is a coverage check; neither is a trial. Every result is labelled
"variant": a variant replaces formd20_short in the paper track or a blend only after its own exam. A document that
cannot be fetched is counted and its event dropped. No blend. Scoring v3.3 with profit factor, the per-year PF line
and the 2.0 stretch flag; every-regime test on all five (report only); fewer than 200 events used reads "not in data"
and the trial still counts. Data: research/sec_formd (fetch step: index and about 4,000 documents at EDGAR's rate),
bars before 2025-07-01. Trials 5 (281 -> 286), bar 3.7529. Queued on the runner.

Batch 39 fingerprint: `14d29b056300ca04`

### Batch 39 result (batch runner on the test copy, Dec 6 2026 6:54 PM ET; ledger 286, bar 3.753, provenance in results/batch39; row committed by the runner)

Trials 281 -> 286. **The Form D edge is in equity offerings, and it is not the size of the raise: the smaller raises
relative to the company's liquidity carry more of it than the big ones, so the signal is the fact of a private sale,
not the supply it adds. No variant beats the whole book; formd20_short stays as it is.** Documents: 4,313 Form D
filings on pool companies, 4,308 read (5 missing, 0 unparsable); 1,091 eligible events after the price and volume
filters (batch 30 had 1,031 from a symbol-date index; the coverage book formd_doc_all is 0.98 correlated with the
reference and scores the same). Of the 1,091: 819 include equity, 101 are debt only, 171 other types; amount sold is
stated in 92%; the median raise is 3.5 times the company's median daily dollar volume; revenue is "Decline to
Disclose" in 789 cases (only 27 say "No Revenues", 19 of them equity); top industries biotechnology 217, other
technology 175, pharmaceuticals 119, commercial banking 76. Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80,
per-year PF x1.21):

| Book | Events used | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.753) | DSR | Regime robust | 3x costs | Corr with formd20 | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| formd20_short (reference, batch 30; not a trial) | 1,031 | 1.51 +/- 0.63 | 17.2% | 3.45 / 1.38 | x1.42, worst x1.16 | -13.5% | 3.84 | 0.989 | yes | 1.26 | | passes (batch 30) |
| formd_doc_all (coverage check; not a trial) | 1,091 | 1.54 +/- 0.63 | 18.5% | 3.44 / 1.39 | x1.46, worst x1.15 | -13.5% | 3.75 | 0.982 | yes | 1.21 | 0.98 | (reference) |
| formd_equity20_short | 819 | 1.36 +/- 0.59 | 13.6% | 3.22 / 1.37 | x1.39, worst x0.97 | -9.9% | 3.71 | 0.968 | yes (100%, 3/3) | 1.15 | 0.88 | kept (variant) |
| formd_debt20_short | 101 | 0.49 +/- 0.45 | 3.6% | 4.46 / 1.54 (101 events) | x1.63 | -2.6% | 1.56 | 0.36 | no | 0.45 | 0.31 | not in data |
| formd_bigraise20_short (raise >= 3.5x daily volume) | 387 | 0.65 +/- 0.47 | 5.9% | 2.50 / 1.27 | x1.39, worst x1.03 | -6.8% | 1.86 | 0.47 | yes (100%, 3/3) | 0.52 | 0.67 | below (variant) |
| formd_smallraise20_short (raise < 3.5x) | 387 | 1.29 +/- 0.58 | 8.8% | 3.42 / 1.44 | x1.46, worst x0.79 | -6.5% | 3.51 | 0.955 | yes (100%, 3/3) | 1.12 | 0.67 | kept (variant) |
| formd_norev20_short | 19 | 1.16 +/- 0.55 | 4.0% | 44.1 / 4.33 (19 events) | x10 (meaningless) | -0.9% | 2.35 | 0.88 | no | 0.93 | 0.17 | not in data |

Stretch line (Sharpe 2.0): none.

Reading. Three things the documents say. First, the equity book is the whole book minus a quarter of its events and
keeps most of the result (alpha t 3.71 against a bar of 3.75, DSR 0.97, every regime positive); the debt-only slice,
too small to grade, is the weakest and least correlated piece, which is the direction a share-supply story predicts.
Second, against that story, the size of the raise does not drive the drift: the half with the smaller raises relative
to daily volume (Sharpe 1.29, alpha t 3.51) beats the half with the bigger ones (0.65) by a wide margin, and the two
halves are only 0.67 correlated with the reference each. The large relative raises sit in the least liquid names,
which batch 36 already found to be the weakest third; the drift is strongest where a liquid company takes a private
placement that is small for it. So the information in a Form D is that the company chose private money at all (and
likely at a discount), not how much stock is coming. Third, the revenue field is unusable (73% decline to disclose) and
the no-revenue slice is another profit-factor trap: a PF of 44 on 19 events and 4%/yr. None of the five variants
replaces formd20_short; the two kept variants (equity, small raise) are recorded as evidence about the mechanism, not
as candidates, and would each need an exam before any use. The one design idea this adds for later is the same as
batch 36's: the weakest events are the illiquid ones with raises large for the company. Chart
/mnt/project-files/research/sharpe-search/batch39-formd-content.png. Next: batch 40 brings in a data source no batch
has touched, the SEC's fails-to-deliver files (published twice a month, public, no key), and uses the Form D
documents once more for the timing question (how long after the first sale the form was filed).

## Batch 40: fails-to-deliver spikes (new data source) and the timing of the Form D filing (registered Dec 6 2026, protocol v3.3, server runner, auto queue)

Two questions, four registered trials (scripts/ftd_formd_batch40.py), rules fixed here before any return is read.
Fails to deliver: the SEC publishes every settlement day's outstanding fails to deliver by security in a file for each
half month, about two weeks after the half month ends; public, no key; no batch has used it. For each file and pool
company, ratio = average failed balance in dollars (fails x close) over the file's settlement days divided by average
daily dollar volume over the same days. A spike is a file in which the company's ratio is in the top 2% of the pool
for that file and at least 3x its own median over the previous six files (at least four present); one event per
company per 60 calendar days; the event date is the file's last settlement date + 16 calendar days, a conservative
stand-in for the publication date, which the file does not state. ftd_spike20_short (20 sessions short from the
close of the first session after the event date: fails mark hard-to-borrow, heavily shorted names that keep falling)
and ftd_spike20_long (the opposite reading: constrained shorts, squeeze and reversal); two hypotheses on the same
events, at most one can be right, both count. Form D timing, from batch 39's cached documents: the form states the
date of first sale and is due within 15 days of it; formd_fresh20_short takes events filed within 4 calendar days of
the first sale or before it (the form is the first public word), formd_stale20_short those filed 16 days or more
after it (old news); 5 to 15 days left out. If the edge is information, fresh beats stale; if it is supply, the two
match. Sizing and costs as batch 22 (2% an event, short gross capped 50%, long 100%, SPY hedge, borrow 5% on shorts,
10 bps a side). formd20_short is rebuilt from its stored series as the reference (not a trial); the Form D books are
labelled "variant" and replace nothing without an exam. No blend. Scoring v3.3 with profit factor, the per-year PF
line and the 2.0 stretch flag; every-regime test on all four (report only); fewer than 200 events used reads "not in
data" and the trial still counts. Data: SEC fails-to-deliver files 2016-01 to 2025-06 (fetch step, 228 half-month
files, cached under research/ftd as CSV of the pool's rows), research/sec_formd, bars before 2025-07-01. Trials 4
(286 -> 290), bar 3.7563. Queued on the runner.

Batch 40 fingerprint: `2759623c4bf740f4`

### Batch 40 result (batch runner on the test copy, Dec 6 2026 8:04 PM ET; ledger 290, bar 3.756, provenance in results/batch40; row committed by the runner)

Trials 286 -> 290. **Fails-to-deliver spikes carry no edge in either direction, and the Form D drift does not depend
on the form being first with the news: the fresh and stale tails score alike and are both too small to grade.** Fails
data: 192 of 228 half-month files fetched (2017-06b to 2025-06b; the 35 files from 2016-01 to 2017-06a and 2019-10a
are not at either URL pattern, so the fails books start in mid-2017), 2.84m pool rows, 4,820 pool names with a fail
on some day; the top-2% cut is a failed balance of about 1.9 times a day's dollar volume; 4,507 spikes, 2,705 after
the 60-day rule, 814 used after the price and volume filters (338 names). Form D lag: 4,308 documents with a
first-sale date, 128 "yet to occur"; the lag's median is 13 days with quartiles 8 and 15, so 3,005 of 4,308 filings
sit in the 5-15 day band that was left out, leaving 488 fresh and 736 stale filings before the filters (148 and 125
used). Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80, per-year PF x1.21):

| Book | Events used | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.756) | DSR | Regime robust | 3x costs | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| ftd_spike20_short | 814 | 0.24 +/- 0.43 | 5.1% | 1.47 / 1.12 | x1.23, worst x0.80 | -35% | 0.94 | 0.25 | yes (86%, 2/3) | 0.30 | below (closed) |
| ftd_spike20_long | 814 | -0.37 +/- 0.44 | -5.6% | 0.79 / 0.93 | x0.94, worst x0.78 | -52% | -1.31 | 0.01 | no (14%) | -0.53 | below (closed) |
| formd20_short (reference, batch 30; not a trial) | 1,031 | 1.51 +/- 0.63 | 17.2% | 3.45 / 1.38 | x1.42, worst x1.16 | -13.5% | 3.84 | 0.989 | yes | 1.26 | passes (batch 30) |
| formd_fresh20_short (lag <= 4 days or sale to come) | 148 | 1.09 +/- 0.54 | 5.4% | 5.72 / 1.62 (148 events) | x1.70, worst x1.22 | -2.4% | 2.44 | 0.71 | yes | 0.75 | not in data |
| formd_stale20_short (lag >= 16 days) | 125 | 1.23 +/- 0.57 | 6.0% | 11.9 / 1.69 (125 events) | x1.84, worst x1.15 | -3.3% | 3.30 | 0.89 | no (71%, 2/3) | 1.01 | not in data |

Stretch line (Sharpe 2.0): none.

Reading. Fails to deliver: the short side is a weak positive (5%/yr with a -35% drop through the 2020-21 tape) and
the long side a clear loser, so a fails spike is neither a sell signal nor a squeeze signal at a 20-session horizon
on this pool; the names that fail are the same crowded small names every broad short book holds, and the two-week
publication delay leaves nothing. Closed in both directions; the 2016-17 files would not change a 0.24. Form D
timing: the drift is there whether the form arrives with the sale (1.09) or weeks after it (1.23), which is what a
supply or selection story predicts and an information story does not; combined with batch 39 (equity yes, raise
size no), the edge reads as "a listed company that takes private money is a company to be short of for a month",
not as news flow. Both tails are under the 200-event minimum and are recorded as not in data, not as kept variants.
formd20_short stays as it is. Chart /mnt/project-files/research/sharpe-search/batch40-ftd-formd-lag.png. Next:
batch 41 asks the implementation question the fails data can actually answer, whether the three SEC short edges
survive without the names that were hard to borrow at the time.

## Batch 41: do the three SEC short edges survive without the hard-to-borrow names? (registered Dec 6 2026, protocol v3.3, server runner, auto queue)

The search's three edges are shorts after SEC filings: NT 10-K/Q late filers (batch 22), 8-K 3.02 unregistered
sales (batch 24) and Form D private placements (batch 30). All three assume a 5% a year borrow and that every name
can be borrowed. Batch 40's fails-to-deliver files mark, twice a month, the names where the borrow was failing at the
time. scripts/borrow_check_batch41.py rebuilds each book without the events in names that were in that state when
the event happened, as registered trials, and adds the one-sleeve union a live desk would actually run:
late_exhtb20_short, unreg_exhtb20_short, formd_exhtb20_short (each parent's events minus hard-to-borrow names at the
event) and sec_short_union20_short (all three event lists as one book, one event per company per day, nothing
removed; HINDSIGHT, since its parts were chosen after their results; the implementation sleeve, not a discovery).
Hard to borrow at the event = in the latest fails file published on or before the event date (publication = the
file's last settlement date + 16 calendar days, as in batch 40), the company's failed balance in dollars was in the
top 2% of the pool for that file. Events before the first published file (mid-2017) cannot be judged and are kept;
their share is reported. Sizing and costs as batch 22 (2% an event, short gross capped 50%, SPY hedge, borrow 5%, 10
bps a side, 20 sessions). The three stored books are the references and the removed events' books are diagnostics
(what the excluded names earned); none is a trial. The ex-HTB books are variants of seen edges and labelled so; a
variant replaces its parent only after an exam. No blend. Scoring v3.3 with profit factor, the per-year PF line and
the 2.0 stretch flag; every-regime test on all four (report only); fewer than 200 events used reads "not in data" and
the trial still counts. Data: research/ftd (batch 40's fetch, 2017-06b on), research/sec_index, sec_8k,
sec_index_supply, bars before 2025-07-01; no fetch. Trials 4 (290 -> 294), bar 3.7598. Queued on the runner.

Batch 41 fingerprint: `7ec3358a7177c815`

### Batch 41 result (batch runner on the test copy, Dec 6 2026 9:10 PM ET; ledger 294, bar 3.760, provenance in results/batch41; row committed by the runner)

Trials 290 -> 294. **The hard-to-borrow names are 6-8% of each edge's events and carry about a fifth of its Sharpe:
without them late filers fall from 0.99 to 0.85, unregistered sales from 1.10 to 0.89 and Form D from 1.51 to 1.20.
Form D is the only edge that stays kept on borrowable names alone; the one-sleeve union of all three is 1.44 with a
-29% drop (hindsight, fails the drop guard).** Hard-to-borrow state from 192 fails files (publications 2017-07-16 to
2025-07-16; 657 pool names ever in the top 2%, 76 per file on average). Removed: late filers 169 of 2,740 judged
events (6.2%), unregistered sales 810 of 10,624 (7.6%), Form D 207 of 3,118 (6.6%); shares since 2020 the same;
606 / 1,616 / 964 events before mid-2017 kept as unjudged. Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80,
per-year PF x1.21):

| Book | Events used | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.760) | DSR | Regime robust | 3x costs | Corr with parent | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| late_filer20_short (reference, batch 22) | 1,013 | 0.99 +/- 0.52 | 11.6% | 2.69 / 1.32 | x1.32, worst x0.94 | -14% | 2.35 | 0.58 | no | | | close to goal |
| late_exhtb20_short | 972 | 0.85 +/- 0.50 | 9.7% | 2.52 / 1.28 | x1.30, worst x0.95 | -14% | 2.28 | 0.50 | no | 0.49 | 0.97 | below (variant) |
| late_htbonly20_short (diagnostic; 41 events) | 41 | 0.66 | 4.3% | 4.52 / 1.81 | | -4% | 0.93 | | no | | | diagnostic |
| unreg_sale20_short (reference, batch 24) | 4,449 | 1.10 +/- 0.54 | 18.1% | 2.56 / 1.24 | x1.32, worst x0.87 | -33% | 3.38 | 0.91 | no | | | kept |
| unreg_exhtb20_short | 4,250 | 0.89 +/- 0.51 | 14.5% | 2.26 / 1.20 | x1.26, worst x0.88 | -34% | 2.99 | 0.80 | no | 0.65 | 0.96 | close to goal (variant) |
| unreg_htbonly20_short (diagnostic; 199 events) | 199 | 1.03 | 10.1% | 4.06 / 1.43 | x1.56 | -10% | 2.48 | | no | | | diagnostic |
| formd20_short (reference, batch 30) | 1,031 | 1.51 +/- 0.63 | 17.2% | 3.45 / 1.38 | x1.42, worst x1.16 | -13.5% | 3.84 | 0.989 | yes | 1.26 | | passes |
| formd_exhtb20_short | 958 | 1.20 +/- 0.56 | 13.1% | 3.02 / 1.32 | x1.36, worst x1.12 | -11.7% | 3.29 | 0.94 | yes (100%, 3/3) | 1.02 | 0.97 | kept (variant) |
| formd_htbonly20_short (diagnostic; 73 events) | 73 | 1.51 | 6.5% | 8.64 / 1.82 | x2.41 | -2.4% | 3.33 | | yes | | | diagnostic |
| sec_short_union20_short (all three lists, one book; HINDSIGHT) | 6,462 (1,855 names, gross 49%) | 1.44 +/- 0.61 | 22.4% | 2.96 / 1.31 | x1.39, worst x0.92 | -29% | 4.18 | 0.987 | no (71%, 3/3) | 1.08 | | kept (hindsight) |

Stretch line (Sharpe 2.0): none.

Reading. The pattern is the same in all three edges: the names whose borrow was failing at the time are a small
slice of the events and a large slice of the return per event (Form D: 7% of events, a Sharpe of 1.5 on their own
with a 2.4% worst drop; unregistered sales: 199 events at 1.03). That is what a supply story predicts, since the
companies no one can borrow are the ones whose stock is most clearly about to be sold, and it is also the slice a
real desk may not be able to short at any price, or only at a borrow far above the 5% assumed. The honest reading
of each edge's size is therefore the ex-HTB line: Form D at 1.20 and 13%/yr is still a kept book on names that could
be borrowed, with every regime positive and alpha t 3.29 against a bar of 3.76; the other two drop to close to goal
or below. The ex-HTB books are variants and replace nothing: the live design decision they inform (skip or
down-weight names in the fails top 2%) goes through an exam and the paper track, not this batch. The union sleeve
is the implementation form of blend_v25a's two SEC legs plus Form D run as one book: 22%/yr, alpha t 4.18, DSR
0.99, but a -29% drop in the 2020-21 tape (the three lists pile into the same names in the same weeks and the gross
cap is the only brake), so it is kept, not a pass, and stays labelled hindsight. The inverse-vol blends (v25a, v32)
hold the same legs with a drop of -15%, which is why the blend, not the union, is the paper-tracked form.

Where the search stands after 294 trials. Every family of events in the EDGAR form index on this pool has now been
tried (batches 22-39), the fails-to-deliver files are tried (40), and the three edges' anatomy (size, hold,
security type, raise size, timing, borrowability) is mapped (36, 39, 40, 41). The server holds no other data a
fresh event family could come from: daily bars, the SEC stores and the fails files are all of it. New alpha from
here needs a new data source (options, news, short interest, transcripts, revisions: the ranked shortlist is in the
project's data-sources note), which is Toluwani's call because each has a licence or a cost; until then the queue
holds exams and robustness checks (report only, no trials) so that the trial count is not spent on low-prior
tests. Chart /mnt/project-files/research/sharpe-search/batch41-borrow-check.png.

## Batch 42: FINRA daily short-sale volume, a free source no batch has used (registered Dec 6 2026, protocol v3.3, server runner, auto queue)

FINRA publishes every evening the day's off-exchange short-sale volume by symbol (Reg SHO daily short volume files,
consolidated NMS; public, no key, since 2009), the timeliest public measure of how much of a stock's trading is short
selling. scripts/finra_shvol_batch42.py; rules fixed here before any return is read: svr_5 = short volume over the
last 5 sessions / FINRA-reported total volume over the same sessions; base = median svr_5 over the previous 60
sessions (at least 40); sv_usd = short volume x close summed over 5 sessions, sv_base its 60-session median.
Eligible names each day pass batch 22's filters. svr_top20_short (a name enters the top 1% of eligible names by svr_5
that day and svr_5 >= 1.2 x base; short 20 sessions from the next close); svr_bottom20_long (enters the bottom 1%
and svr_5 <= 0.8 x base; long 20); sv_spike20_short (sv_usd >= 3 x sv_base and enters the top 1% by sv_usd over
5 x median daily dollar volume; short 20). One event per name per 40 sessions in each book. The file for day t is
published that evening, so an event on day t trades on the close of t+1. Sizing and costs as batch 22 (2% an event,
short gross capped 50%, long 100%, SPY hedge, borrow 5% on shorts, 10 bps a side). No blend. Scoring v3.3 with profit
factor, the per-year PF line and the 2.0 stretch flag; every-regime test on all three (report only); fewer than 200
events used reads "not in data" and the trial still counts. Data: FINRA CNMSshvol daily files 2016-04-01 to
2025-06-30 (fetch step, about 2,300 files, cached under research/finra_shvol as CSV of the pool's rows; missing days
reported), bars before 2025-07-01. Trials 3 (294 -> 297), bar 3.7623. Queued on the runner.

Batch 42 fingerprint: `3fbf657b13765957`

### Batch 42 result (batch runner on the test copy, Dec 6 2026 10:19 PM ET; ledger 297, bar 3.762, provenance in results/batch42; row committed by the runner)

Trials 294 -> 297. **A lead from the first new data source: an abnormal burst of dollar short selling in a name
(sv_spike20_short) is followed by weakness worth Sharpe 1.31 and 38% a year since 2020, but with a -44% worst drop,
alpha t 2.78 against a bar of 3.76 and DSR 0.81: kept, not a pass, and the first new family lead since Form D. The
share of a stock's volume sold short, high or low, says nothing.** Data: 1,738 daily files fetched, 674 business days
missing (every day from 2016-04-01 to 2017-12-28: FINRA's older files are not at the cdn address used here, so the
series starts 2017-12-29; the 2020-on headline is unaffected), 6.07m pool rows, 4,822 pool names seen; the pool's
median 5-session short-volume share is 47%, the top-1% cut 77%, the bottom-1% cut 17%. Since 2020 (SPY: Sharpe 0.61,
14.4%/yr, monthly PF 1.80, per-year PF x1.21):

| Book | Events used (names) | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.762) | DSR | Regime robust | 3x costs | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| svr_top20_short (enters top 1% by short share, >= 1.2x own median) | 8,811 (2,503) | -0.32 +/- 0.44 | 0.1% | 1.04 / 1.01 | x1.03, worst x0.89 | -19% | -0.84 | 0.00 | no (14%) | -0.71 | below (closed) |
| svr_bottom20_long (enters bottom 1%, <= 0.8x own median) | 8,775 (2,618) | -0.57 +/- 0.46 | -6.2% | 0.73 / 0.94 | x0.91, worst x0.63 | -40% | -1.32 | 0.00 | no (29%) | -0.92 | below (closed) |
| **sv_spike20_short (5-session dollar short volume >= 3x own median and top 1% vs daily volume)** | 1,588 (578; gross 25%) | **1.31 +/- 0.58** | **37.8%** | **2.69 / 1.36** | x1.37, worst x0.83 (2020) | **-44%** | 2.78 | 0.81 | no (71%, stress 2/3; worst covid -11%) | 0.97 | **kept** |

Stretch line (Sharpe 2.0): none.

Reading. The ratio books fail in the way the literature on daily short-volume ratios warns: the FINRA share counts
market-maker and arbitrage shorting as much as directional shorting, so a high or low share is noise about the
future, and both books lose after costs with two thousand names each. The dollar burst is different: a name whose
short selling in dollars jumps to three times its own norm and into the top 1% of the pool against its usual volume
is a name where someone is selling short in size, and the next twenty sessions are weak enough to pay 38% a year on
a 25% gross book (1,588 events, 578 names, about 200 a year). The book is not a pass and should not be read as one:
its worst drop is -44% (the 2020-21 squeeze tape, when crowded shorts were run in; 2020's profit factor is x0.83),
its alpha t is a full point under the bar, its deflated Sharpe 0.81, and it fails the regime rule. It is the
first lead from a source outside the SEC stores since the search began, which is what the free-sources decision was
for. Two things to establish before any variant is registered: whether these bursts are the same events as the SEC
shorts (short sellers hedging a registered offering or a PIPE would make this the Form D and 3.02 edge seen through
another window) and whether the drop is a 2020-21 artefact or structural; both are exam questions (report only), so
the next entry is an exam of sv_spike20_short, not another trial. Chart
/mnt/project-files/research/sharpe-search/batch42-finra-shvol.png.

## Exam of sv_spike20_short (registered Dec 7 2026 before any number is read; report only, 0 trials)

Batch 42's sv_spike20_short is "kept", not a pass (alpha t 2.78 under the 3.762 bar, DSR 0.81, worst drop -44%, not
regime robust), so this is not the protocol's own exam of a pass; it is a report-only check of the two questions the
batch 42 reading left open, run on the server (scripts/exam_svspike.py, one look), marks fixed here first. Nothing is
selected, reweighted or tuned; the tier cannot rise; any variant that follows is a new registered trial. Steps and marks:
(1) ticker halves (sha256(symbol) even/odd), the book rebuilt on each half: 2020-on walk-forward Sharpe >= 0.35 and alpha
t >= 1.0 on both; (2) costs at 3x: Sharpe >= 1.0 and positive excess; (3) deflated Sharpe at the ledger count when it
runs (297 or more, never fewer) >= 0.95; (4) the every-regime rule; (5) overlap: the share of spike events with a Form D,
an 8-K 3.02 or an NT 10-K/Q event for the same company within +/- 10 calendar days, the daily return correlation since
2020 with formd20_short, unreg_sale20_short, late_filer20_short and blend_v32, and the book rebuilt on the spike events
with no SEC event within +/- 10 days (a diagnostic series, exam_svspike_ex_overlap_diag, never a strategy name): passes
if every correlation with the SEC books is <= 0.70 and the ex-overlap book has 2020-on Sharpe >= 0.35 and alpha t >= 1.0;
(6) drop: 2020-on worst drop >= -20% (the protocol's crash guard, expected to fail at -44%), with return by calendar year,
the worst 63-session window and its dates, and the share of events inside it, so the reading can say whether the drop is
the 2020-21 squeeze tape or structural; (7) 2020-on Sharpe above the equal-weight S&P 500 (RSP) when it is in data, else
"not in data". Rebuild check: the rebuilt book must match batch 42's stored series within 1e-5 a day before anything is
scored. Exam passed = every step with data passes (step 6 is expected to fail; then the exam fails and the book stays
kept). Queued on the runner at ledger 297, before batch 43.

Exam svspike fingerprint: `f8dba82d05ebe4e5`

## Batch 43 (registered Dec 7 2026 before any number is read; protocol v3.3; auto queue)

Second free source from the Dec 6 decision: the SEC's structured financial statements (XBRL companyfacts, data.sec.gov,
free, no key), joined to the clean pool as 20-session event books with the batch 22 engine (entry at the close of the
first session after the filing's `filed` date, SPY hedge at full stock weight, 10 bps stock / 0.75 bps SPY / 5%/yr
borrow, the usual price and liquidity filters). Point in time by construction: every value is the one FIRST reported,
and a filing is used only from its filed date, so restatements never leak back. Forms 10-K, 10-Q, 10-KT, 10-QT, 20-F and
40-F; amendments excluded. Script scripts/xbrl_fundamentals_batch43.py (fetch writes research/sec_xbrl/facts/<cik>.csv
for pool CIKs only). Five trials, no blend, ledger 297 -> 302, bar 3.7665 (unrounded, alpha t vs SPY and DSR >= 0.95);
fewer than 200 events used reads "not in data" and the trial still counts:

- issue20_short: the filing's cover share count (dei EntityCommonStockSharesOutstanding, classes summed) is >= 5% above
  the company's previous filing, previous filing within 200 days: short 20 sessions. The fundamentals twin of the 8-K
  3.02 and Form D edges (dilution confirmed in the share count rather than announced).
- buyback20_long: cover share count <= 2% below the previous filing: long 20 sessions.
- agrow20_short: total assets at the filing's balance-sheet date against the first-reported value 320-410 days earlier,
  growth in the top 10% of all pool filings filed in the previous 365 days (cutoff from the past only, at least 100
  filings in the window): short 20 sessions.
- burn_issue20_short: net income and operating cash flow over the filing's longest reported period (>= 80 days) both
  negative, and the share count >= 2% above the previous filing: short 20 sessions.
- gprof20_long: gross profit (or revenue less cost of revenue over the same period) over the filing's longest period,
  annualised, divided by total assets, in the top 10% of pool filings filed in the previous 365 days: long 20 sessions.

Expectations written first: issue and burn_issue are the ones with a mechanism this search has already found (share
supply), so they are the likeliest to hold; asset growth and gross profitability are the classic published anomalies
and will be judged as published-factor variants if they show anything; the long books carry the SPY-hedge penalty seen
in earlier long event books. Fetch is about 5,000 companyfacts documents at the SEC's pace (~15 minutes). Queued on the
runner after the exam of sv_spike20_short.

Batch 43 fingerprint: `7c6db42303031127`

### Exam of sv_spike20_short: result (batch runner, Dec 6 2026 11:30 PM ET; DSR at 297; provenance a650d03a2464be13)

**Exam not passed (4 of 6 steps with data fail); tier stays "kept".** What it settles: the dollar short burst is NOT the SEC
short edge seen through another window, and its -44% drop is one window, the Nov 2020 to Feb 2021 squeeze tape. Rebuild
matched batch 42's series exactly (2,386 days, max diff 0). (1) Halves: A (745 events, 270 names) 2020-on Sharpe 0.94
+/- 0.51, 20.2%/yr, PF 2.60, dd -39%, alpha t 1.95; B (860 events, 310 names) 1.15 +/- 0.55, 21.4%/yr, PF 2.47, dd -32%,
alpha t 2.60: both over the 0.35 / 1.0 marks, pass. (2) Costs: 1.05 / 1.01 / 0.97 at 1x/2x/3x (Sharpe halves at 14.8x
costs): fails the 1.0 mark at 3x by 0.03. (3) DSR 0.81 at 297: fail. (4) Regimes: 5 of 7 windows positive, 2 of 3 stress,
worst covid -11.2%, down beta -0.03: fail (71% under the 75% mark). (5) Overlap: only 188 of 1,605 spike events (12%)
have a Form D, 8-K 3.02 or NT 10-K/Q event for the same company within 10 days; daily correlation since 2020 with
formd20_short 0.30, unreg_sale20_short 0.35, late_filer20_short 0.24, blend_v32 0.34; the ex-overlap book (1,417 events,
536 names) 0.95 +/- 0.52, 25.5%/yr, PF 2.19, dd -45%, alpha t 2.06: pass (marks 0.70 / 0.35 / 1.0). So 88% of the bursts
are not around a filing we track, and the book keeps its return without them: a new family, with about a tenth of its
variance shared with the SEC shorts. (6) Drop: -44.4% from 2020-11-16 to 2021-02-17 (the worst 63-session window exactly;
76 events inside it; SPY +10% over the same window); return by calendar year 2020 -18%, 2021 +12%, 2022 +46%, 2023 +45%,
2024 +112%, 2025 (to June) +40%: fails the -20% guard; every year after the squeeze is positive and 2024's +112% on a
25% gross book says the return is concentrated in a few names and months (check before any variant: per-event return
distribution). (7) RSP not in data.

Reading. The burst is real information from a source outside the SEC stores and it survives the SEC-overlap test, which
is what the free-sources decision was for; it is not a strategy by this protocol: under the alpha bar, DSR 0.81, one
crash-size drop when crowded shorts were squeezed, and a return profile that leans on 2024. The honest next step is a
registered variant batch, not more exams: (a) the burst with a squeeze guard (skip entries when the name is up more than
x% over the prior 5 sessions, or when the pool's short books are drawing down), (b) the burst excluding hard-to-borrow
names (batch 41's finding), (c) hold 10 instead of 20. Each is a trial; all are variants of a kept book and replace
nothing. They go after batch 43 (XBRL) and the news batch so the free-sources order holds. Chart
/mnt/project-files/research/sharpe-search/exam-svspike.png.

## Batch 44: level-rejection day trade on QQQ (registered Dec 7 2026 before any number is read; protocol v3.3)

Toluwani's own written reading (Dec 6 2026) of how one futures day trader trades Nasdaq futures, moved to QQQ and
approved by him for a test. The rules are his; they are fixed in scripts/level_reject_batch44.py (docstring and SPEC)
before any return is read. One counted trial, ledger 302 -> 303, bar 3.7673 (alpha t vs SPY and DSR >= 0.95).

Data: QQQ regular-session 1-minute bars from the minute archive, 2011-04-01 to 2025-06-30 (QQQQ before March 2011;
2025-07-01 on stays sealed). Sessions with fewer than 200 bars are dropped; if more than 2% of sessions are, the run
stops before anything is recorded. Levels fixed before each open: yesterday's high/low, last calendar week's high/low,
VWAP and point of control. Entries 09:45-11:59 ET as a limit at the level against the approach (1 cent through to
fill), stop 0.07% beyond the level, target 0.25% with half at session VWAP when it lies between, out after 5 minutes
if not in profit, flat at 12:59. 4x notional per trade, T-bills otherwise. Costs a side: 0.5 bps limit fills, 1.0 bps
stop/time exits, 0.1 bps commission (measured SPY half-spread ~0.11 bps used as the proxy until a QQQ sample exists);
2x/3x stress reported.

Report only (not trials): the shifted-levels control (same rules, levels moved a random 0.25-1.0% up or down, 200 runs,
seed 44) and the share of those the real book beats; per-trade statistics (win rate, average win/loss, per-trade
profit factor, hold); results by level type and year; bar-count check.

Expectations written first: tight stop (0.07%) against a 0.25% target needs a win rate near 25-30% after costs; the
selftest shows the rules lose on a random walk (fills 1 cent through and stop-first are conservative) and find a
planted bounce, so a positive result means the levels hold more often than chance. The control is the key line: if the
real levels do not beat most shifted ones, the levels carry no information whatever the Sharpe says.

Reading note (Dec 7, before any run; SPEC unchanged): if the test site's venv has no parquet reader, the script lets the
minute archive's own venv (~/abg-minute/.venv, or ABG_MINUTE_PY) convert QQQ.parquet to a temporary CSV; same rows.

Batch 44 fingerprint: `4720fd91e065d7a2`

### Batch 43 result (batch runner, Dec 7 2026 12:11 AM ET; ledger 302; bar 3.7665; provenance af781fde750bcdd9)

**Nothing. All five fundamentals-at-filing books are "below" and closed; the SEC's structured financial statements, read
point in time on the filing day, carry no 20-session edge on the clean pool.** Data: 4,306 pool CIKs asked, 4,299
companyfacts documents fetched (7 not on data.sec.gov), 3.08m fact rows, 149,528 filings by 4,149 names from 2009-04 to
2025-06; 125,926 filings with a comparable previous share count, 136,438 with a year-earlier asset value, 83,306 with gross
profit, 143,745 with both income and operating cash flow. Events found / used (names): issue 10,359 / 4,616 (1,683),
buyback 7,056 / 3,999 (1,295), asset growth 13,770 / 7,132 (1,882), burn + issue 8,403 / 3,325 (912), gross profitability
8,343 / 4,547 (499). Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80):

| Book | Events used (names) | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.7665) | DSR | Regime robust | 3x costs | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| issue20_short (cover shares >= +5% vs previous filing) | 4,616 (1,683) | 0.16 +/- 0.43 | 3.9% | 1.40 / 1.08 | x1.14, worst x0.69 (2020) | -30% | 0.39 | 0.04 | no (57%) | -0.30 | below (closed) |
| buyback20_long (cover shares <= -2%) | 3,999 (1,295) | -0.99 +/- 0.52 | -8.9% | 0.51 / 0.85 | x0.86, worst x0.70 | -41% | -2.77 | 0.00 | no (29%) | -1.25 | below (closed) |
| agrow20_short (asset growth top 10% of trailing-year filings) | 7,132 (1,882) | 0.29 +/- 0.44 | 5.2% | 1.55 / 1.10 | x1.10, worst x0.80 (2020) | -22% | 0.69 | 0.05 | no (57%, stress 3/3) | -0.36 | below (closed) |
| burn_issue20_short (loss, negative cash flow, shares >= +2%) | 3,325 (912) | 0.32 +/- 0.44 | 6.1% | 1.54 / 1.10 | x1.18, worst x0.60 (2020) | -35% | 0.54 | 0.06 | no (57%) | -0.13 | below (closed) |
| gprof20_long (gross profit / assets top 10%) | 4,547 (499) | -0.74 +/- 0.48 | -7.2% | 0.61 / 0.90 | x0.90, worst x0.80 | -37% | -1.70 | 0.00 | no (29%) | -0.82 | below (closed) |

Stretch line (Sharpe 2.0): none.

Reading. The three short books lean the right way (every year after 2020 has a profit factor above x1.0 for issue and
burn + issue) but at 4-6% a year on a 25-35% gross book, with Sharpe 0.2-0.3 and alpha t under 1, and all three turn
negative at 2x costs: the information in a 10-Q's share count or balance sheet is small by the time the filing arrives,
and the filing day itself is the earnings day for most of these names, so the drift it carries is the post-earnings
tape the batch 13 PEAD test already closed. The two long books lose outright: buying share-count shrinkers or the most
profitable names for 20 sessions after their filing, hedged with SPY, is the familiar long-event failure (the hedge
takes the market, and these names have no excess drift). The fundamentals twin of the dilution edge (issue20_short) does
not reproduce it: the 8-K 3.02 and Form D edges come from the announcement, days to weeks before the count shows up in a
10-Q. Fundamentals as monthly rank books (a different engine, 12-month holds) remain untested here and are a published-
factor route, not discovery; they are not next. Data kept under research/sec_xbrl for later joins (e.g. a cash-runway
filter for the Form D and 3.02 shorts, which would be a variant trial). Chart
/mnt/project-files/research/sharpe-search/batch43-xbrl.png.

## Batch 45 (registered Dec 7 2026 before any number is read; protocol v3.3; auto queue)

Third free source from the Dec 6 decision: professional news. The fetch fills the existing news archive (scripts/news_archive.py,
research/news/news.sqlite, rows written once, never changed) with every Benzinga story on Alpaca's news feed tagged with a
clean-pool name from 2018-01-01 to 2025-06-30, in chunks of 40 pool symbols, resumable; the run reads only the archive.
A story's event day is its New York calendar day and the batch 22 engine enters at the close of the first session after
that day (a pre-open story costs one session of lag, the same for every book; conservative). SPY hedge, 10 bps stock /
0.75 bps SPY / 5%/yr borrow, the usual filters. Script scripts/news_batch45.py. Five trials, no blend, ledger 303 -> 308 (see the
re-registration below: 304 -> 309), bar 3.7714 (unrounded; 3.7722 at 304); fewer than 200 events used reads "not in data" and the trial still counts. The word lists and
regexes are fixed in the script and covered by the fingerprint:

- news_burst20_short: a name's story count on one day >= 5 and >= 4x its own mean daily count over the previous 60
  calendar days (days without stories count as zero; one entry per name per 40 sessions): short 20 sessions. The
  attention-burst reversal.
- news_neg20_short: the day's headlines score <= -2 (negative words minus positive words from two fixed lists, whole
  words, case folded; one entry per name per 20 sessions): short 20 sessions.
- news_pos20_long: the day's headline score >= +2: long 20 sessions.
- offering_news20_short: a headline announces, prices, launches or closes a public offering, direct offering, registered
  direct, private placement, at-the-market programme, underwritten or secondary offering, offering of common shares,
  unit or convertible-note offering (one per name per 60 sessions): short 20 sessions. The news-time twin of the 8-K 3.02,
  424B5 and Form D dilution edges, reaching the tape days before the filing.
- downgrade_news20_short: a headline says the name was downgraded (one per name per 40 sessions): short 20 sessions.

Expectations written first: the offering headline is the one with a mechanism this search has already found and the one
most likely to hold; attention bursts and downgrades are published effects and will be read as such; the long book
carries the SPY-hedge penalty of earlier long event books; headline word counts are a blunt instrument and may read
"below" without saying anything about news as a source. Benzinga's coverage of small names before 2019 is thin, so
event counts by year are reported. The fetch is long (an hour or more at Alpaca's pace); queued on the runner at 303.

Re-registered Dec 7 2026 12:55 AM ET: the first Lab build (lab_6e2f5ab46b, 1 trial) ran ahead of it and took ledger 303, so
batch 45 now runs from 304 -> 309, bar 3.7722 (unrounded); nothing else in the design changed. The earlier fingerprint
`fca68026b61169f0` never ran.

Batch 45 fingerprint: `860e7c8f22c3e308`

### Batch 44 result (batch runner, Dec 7 2026 12:27 AM ET; ledger 303; provenance 60ddeaa2843b8ae5)

**Below; closed on QQQ.** level_reject_qqq: Sharpe since 2020 -3.28 (full -4.00, before costs -1.61), -24.8%/yr vs SPY
+14.4%, monthly PF 0.07 vs SPY 1.80, worst drop -79%, alpha t -14.8. 4,921 trades (613 a year), win rate 18.9%, average
win +0.20% vs loss -0.08%, per-trade PF 0.59, average hold 9 minutes; 72% of trades end at the stop. Every level type
and every year loses (-2.3 to -3.1 bps a trade after costs). Control: the real levels beat only 31.5% of 200
shifted-level runs (median shifted Sharpe -3.89), so the levels carry no information under these rules. Bar check: 3,582
sessions, 4 under 200 bars. What it settles: a fixed 0.07% stop with a 5-minute no-profit exit on QQQ, using levels
computed from prior-day and prior-week data, does not reproduce the callers' record. Their record's edge sits in
runners and discretion (see the NQ replay next), not in touching these levels.

## Lab build 1 hand-check (lab_6e2f5ab46b, weekly stock momentum, Dec 7 2026 12:50 AM ET; ledger 304)

The first strategy the Lab's general engine (scripts/lab_build.py, engine lab-build-1) ran: "each week, buy the top 10% of
liquid stocks by 30-session return skipping the last 21", long only, no hedge. Result: recent WF Sharpe 0.11, full 0.24,
5.0%/yr vs SPY 14.4%, worst drop -55%, monthly PF 1.14, alpha t -1.58, DSR 0.12, tier below. Checked by reading the engine
against the batch scripts' conventions (the cloud has no market data, so this is a code reading, not a rerun):
same as the batches: 10 bps a side on stocks, 0.75 bps on SPY, 5%/yr borrow on shorts; decided on a close and earning
from the next session (the batch 22 event book does the same); the clean pool with its delisting bars (-30% rule), so a
name that stops trading takes its loss; walk-forward scoring, alpha t vs SPY, DSR at the ledger count (bar 3.768 at 304
is right), PF keys, correlation with the stored books. Differences and gaps, none of which change the verdict: (1) the
liquidity filter is stricter than the event books' ($5 and $5m median dollar volume over 63 sessions against $2 and
$0.5m), as the card's word "liquid" says; (2) weights are held fixed between rebalances, which assumes free daily
rebalancing back to equal weight, so turnover cost is slightly understated (small at a weekly rebalance; larger for
monthly books with volatile names); (3) a name whose price goes missing inside a week is dropped to zero weight without
renormalising the rest, so gross drifts down a little; (4) there is no volatility target or gross cap, so a long-only
unhedged card is a 100% equity book and its Sharpe is mostly market beta plus the signal; (5) the run log prints only
the summary, nothing a person can sanity-check (names held per rebalance, average count, turnover, cost drag): asked the
build thread to add those and PROGRESS lines. The number itself is plausible: one month of return, lagged one month, on
liquid names, fully invested through 2020 and 2022, with a -55% drop, is what a weak long-only momentum sort looks like.
Read as checked: the engine's conventions match the batches'; its results are still "untested" in the Lab until a
second build with a known answer (e.g. the kept rebal_flow_ls or late_filer20_short rebuilt as cards) matches the stored
series, which is the proper test and is recommended.

## Batch 46: fading the move at the day's extreme on NQ futures (registered Dec 7 2026 before any number is read; protocol v3.3)

Origin: Toluwani asked (Dec 7) to test what a group of discretionary NQ day traders actually do. A descriptive replay of
their logged entries (private, not in this repo, no trial; Jul 30 to Oct 23 2026 only) found the entries cluster on
fading a 15-minute move, stretched from session VWAP, near the day's high or low, while textbook prior-day and
prior-week levels did not matter (that matches batch 44 failing). This batch turns that into fixed rules and tests them
on 2020-01-02 to 2025-06-30, a period the replay never touched. Four counted trials, ledger 309 -> 313 (after batch 45),
bar 3.7754 (alpha t vs SPY and DSR >= 0.95).

Data: NQ and ES front-month 1-minute bars (Databento OHLCV-1m files copied from Cervo's development data with KH's and
Toluwani's agreement, stored on the server under the futures root, research only, not in the repo); VIX from FRED
VIXCLS; high-impact US release dates from the news calendar file stored with the futures data. Rules in
scripts/fut_fade_batch46.py (docstring and SPEC):

- fade_ny: entries 09:45-11:30 ET; long when the minute closes 0.10%+ below the close 15 minutes earlier, within 0.04%
  of the session low (session from 18:00 ET), below session VWAP (short the mirror); enter next minute's open; stop
  0.06%; stop to entry after +1R; half at session VWAP (at least +1R), rest at the session high/low as it stood at entry;
  out at the 5th minute's close if not +0.5R and nothing closed; flat at 12:59; up to 3 entries a day.
- fade_ny_filtered: fade_ny on days with no high-impact release, prior VIX close 18-22, and ES on the same side of its
  own session VWAP at the signal minute (the semis check the traders describe is not in data; ES stands in).
- fade_ny_stop10 / fade_ny_stop20: fade_ny with 0.04% / 0.08% stops (10 / 20 NQ points at 25,000).
- 4x notional per trade, T-bills otherwise; cost 1 NQ point a side (Cervo's 2 points round trip), stress 2x/3x.

Report only: random-entry control (same days and counts, random minute and side, same exits, 200 runs) and the share
the base beats; per-trade stats (win rate, per-trade PF, share of net from the top 10 trades, exits, years); regimes.

Expectations written first: the traders' edge depends on re-entries, stop management and judgment that fixed rules
cannot copy, so the likeliest outcome is below; a pass needs the base to beat most random-entry runs, not only a
Sharpe. The filtered book will trade on few days (VIX 18-22), so its standard error will be wide.

Batch 46 fingerprint: `2def48de00075260`

## Batch 48: first futures strategy search on NQ and ES (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures)

Origin: Toluwani asked (Dec 7) for a search for strategies on the NQ data now stored on the server, shown apart from the
stock books. Three counted trials, ledger 313 -> 316 (after batch 46), bar 3.7778 (alpha t vs SPY and DSR >= 0.95). Only
synthetic selftest numbers and a bar/day count of the files were seen before this was written; no strategy return was.

Data: NQ and ES front-month 1-minute bars (Databento OHLCV-1m files copied from Cervo's development data with KH's and
Toluwani's agreement, stored under the futures root, research only, not in the repo) and the news calendar file kept
with them. Sample 2020-01-02 to 2025-06-30. **2025-07-01 to 2026-10-22 is DAISY's sealed futures holdout** (one look,
pass mark written first, his yes). Cervo's own holdout (trade dates from 2026-10-26) is never read; the loader drops
everything from 2026-10-23 on. Rules in scripts/fut_search_batch48.py (docstring and SPEC):

- fut_macro_follow: on scheduled high-impact releases (08:30 CPI, jobs, PPI, retail sales, PCE, GDP; 14:00 FOMC
  statement), measure NQ's first 5 minutes (close at T+4 vs close at T-1), then trade NQ the same way from the open at
  T+5 to the 09:29 close (08:30 events) or the 14:29 close (FOMC). 2x notional. Why: prices under-react to scheduled
  macro news for some minutes; futures are the only instrument here that trades at 08:30.
- fut_pair_revert: NQ against ES, market neutral. From 10:00 to 15:00, the first minute NQ's move since 09:30 is 1.0
  sigma or more away from ES's (sigma = 20-session standard deviation of that gap at the close): short the leader, long
  the laggard, 3x notional a leg, out when the gap is back to zero or at 15:59. One entry a day. Why: a relative-value
  book with no market direction, unlike anything the stock desk or Cervo holds.
- fut_lasthalf: NQ in the direction of the move from yesterday's 15:59 close to today's 09:59 close, held 15:30 to
  15:59, 4x notional. The ETF version (batches 27, 29) showed a small gross edge that costs removed; futures cost about
  a third as much. Labelled "(futures re-test, variant)" because the family was seen before.
- Costs: NQ 1 point a side (Cervo's 2 points round trip), ES 0.5 points a side (2 ticks; a stated assumption),
  stress 2x/3x; T-bills on cash.

Report only (0 trials): NQ buy and hold (roll-aware, same days) as the benchmark beside SPY; noise_ref, a noise-band
breakout written to approximate Cervo's MOMENTUM model, used only to measure overlap (daily correlation of each book
with it, with NQ, SPY and blend_v32); NQ points per contract gross and net, win rate, per-trade profit factor; profit
factor by month and by year; regimes. A book with fewer than 200 traded days reads "not in data".

Not tested here, on purpose: opening-range breakout (closed after 20 trials), the noise band itself (Cervo's MOMENTUM
already trades it), fades of 15-minute moves at the day's extreme (batch 46).

Expectations written first: fut_macro_follow has about 480 events, so its standard error will be wide and a pass is
unlikely on one batch; fut_pair_revert pays two sets of costs on a small spread, so costs are the likeliest failure;
fut_lasthalf was weak before costs on ETFs and is the least likely to pass. The alpha-t and Sharpe bars are unchanged
from the stock search.

Batch 48 fingerprint: `29846ab45896e7ab`

### Batch 45 result (batch runner, Dec 7 2026 12:59 AM ET; ledger 309; bar 3.7722; provenance 3355ddbccf950fa7)

**Not in data, all five books: the fetch returned zero stories, so nothing was tested and the five trials still count.** The
fetch made one call per chunk of 40 pool symbols (125 chunks, 125 calls, 0 rows added, 45 seconds): every request came
back HTTP 200 with an empty list and no next page, so the archive stayed empty for 2018-2025 and every book used 0 events.
No number here says anything about news as a source; it says the request was wrong or the feed refused the symbol filter
silently. Cause under investigation with a report-only probe (below) before any re-run, which will be a new registered
batch. Lesson recorded: a fetch step must fail loudly when it brings back nothing (the next news batch refuses to run on an
archive with fewer than 1,000 pool stories).

## News feed probe (registered Dec 7 2026; report only, 0 trials)

scripts/news_probe.py asks Alpaca's news endpoint six small questions and prints only status codes, counts and first
headlines (never a key): one week of March 2024 with no symbol filter, for AAPL alone, for batch 45's first chunk of 40
pool symbols, for five of those one at a time, batch 45's exact first request (2018-01-01T00:00:00Z to
2025-06-30T23:59:59Z, sort asc, limit 50, include_content false) with the symbols, without the time suffix, and without
the symbols; then the archive's row counts by source and mode. It changes no data except research/news/probe.json.

News probe fingerprint: `6d5cae61312c3c4f`

### Batch 46 result (batch runner, Dec 7 2026 1:09 AM ET; ledger 313; provenance 4d92d2a743c6613d)

**All four below; closed as written.** 2020-01-06 to 2025-06-30, NQ front month, 1,417 days.

| Book | Sharpe before costs | Sharpe after costs | %/yr | Monthly PF | Worst drop | Trades | Win rate | PF per trade |
|---|---|---|---|---|---|---|---|---|
| fade_ny | 0.11 | -1.85 | -22.0% | 0.31 | -75.6% | 2,719 | 7.1% | 0.70 |
| fade_ny_filtered | 0.13 | -0.68 | -1.7% | 0.77 | -21.2% | 489 (194 days) | 6.5% | 0.74 |
| fade_ny_stop10 | -0.02 | -2.36 | -23.7% | 0.21 | -78.5% | 2,773 | 5.0% | 0.61 |
| fade_ny_stop20 | 0.43 | -1.22 | -17.4% | 0.44 | -69.2% | 2,668 | 9.5% | 0.80 |

SPY same days: Sharpe 0.61, +14.3%/yr, monthly PF 1.79. Exits (base): stop 1,426, breakeven 1,105, flat 95, no
reaction 52, runner to the extreme 41. Control: the base beat 98.5% of 200 random-entry runs with the same exits
(random median -3.13, 95th percentile -2.07).

What it settles: the entry (fade a stretched 15-minute move near the day's extreme) does carry information, since it
beats random entries clearly, but the exits as written cannot monetise it: the stop goes to breakeven at +1R and most
trades come back to it, so only 7% end in profit, and ~630 trades a year at 2 points round trip are larger than the
gross edge. A wider stop helps before costs (0.43 at 20 points). The filters cut losses mostly by trading on fewer
days. Any follow-up (a counted trial): same entry, fewer trades (first signal of the day only), wider stop, no
breakeven move, exit at session VWAP or by time. Chart /mnt/project-files/research/intraday/batch46-nq-fade.png.

### Batch 48 result (runner, Dec 7 2026 01:10 ET; ledger 316, bar 3.7778; NQ/ES 2020-01-06 to 2025-06-30, 1,420 sessions)

Nothing kept. All three books are below, and all three lose before costs too.

| book | Sharpe (2020 on) | before costs | return/yr | PF monthly | worst drop | alpha t | DSR | NQ pts/contract net | trades | win | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_macro_follow | -0.36 (±0.44) | -0.04 | 0.3% | 1.06 | -13.4% | -0.99 | 0.01 | -2.57 | 378 | 48% | below |
| fut_pair_revert | -1.96 (±0.73) | -0.69 | -18.6% | 0.25 | -69.8% | -4.57 | 0.00 | not one instrument | 708 days | 43% | below |
| fut_lasthalf (futures re-test, variant) | -0.91 (±0.51) | -0.39 | -22.1% | 0.52 | -84.1% | -2.46 | 0.00 | -4.23 | 1,305 | 46% | below |

References (0 trials): SPY 0.61, 14.3%/yr, PF monthly 1.79. NQ buy and hold 0.77, 20.8%/yr, drop -32.9% (untested
reference: its yearly figures run a few points off the index and are to be checked against QQQ before reuse; the three
verdicts do not depend on it). noise_ref (Cervo-style noise band, half-hour checks, 1x, same costs): 1.23 after costs,
1.55 before, 14.6%/yr, PF monthly 4.57, drop -11.1%, +8.4 NQ points a contract net over 1,111 trades, positive every
year 2020 to 2025.

Per-year return: macro 0.1 / -3.5 / 1.0 / 0.7 / 7.9 / -4.3; pair -19.4 / -23.8 / -27.8 / -14.7 / -16.9 / 3.1; last half
hour 8.4 / -40.8 / -36.9 / -19.6 / -2.8 / -19.2 (2020 to 2025 H1). Cost stress only makes each worse (2x: -0.69,
-3.20, -1.43). Regimes: none robust.

Reading:
- **Macro follow-through: no edge.** 378 events, average -0.57 NQ points before costs; the first five minutes carry no
  information about the next hour (08:30 events) or the half hour before the press conference (FOMC). Closed.
- **NQ vs ES gap does not close intraday, it widens.** The reversion book lost 13.75 NQ points a trade before costs, in
  five of six years (alpha t -4.57). That is evidence of intraday relative momentum, but the mirror trade would earn
  about +0.7 Sharpe before two legs of costs worth about 1.3, so it is not worth a trial as written. Closed; kept as a
  lesson (do not fade the leader).
- **Last half hour: closed on futures as well.** Negative before costs from 2021 on; the ETF finding of a small gross
  edge does not hold on NQ. Family closed for good.
- **The only intraday index edge seen so far is the noise-band breakout, and cheaper futures costs do keep it** (ETF
  version: costs took all of it in batch 27). That is Cervo's MOMENTUM model, so it is not a DAISY discovery and not a
  counted result here. Daily correlation of the three books with it: 0.03, -0.21, 0.12.

Against the goals: no contribution; ledger 316, bar rises to 3.778. Futures holdout (2025-07-01 to 2026-10-22) stays
sealed.

## Batch 49: NQ fade, once a day, wide stop, exit at VWAP (registered Dec 7 2026 before any number is read; protocol v3.3)

The follow-up to batch 46 that Toluwani approved (Dec 7). Batch 46's entry beat 98.5% of random entries, but its
breakeven stop scratched most trades and ~630 trades a year cost more than the gross edge. This keeps batch 46's entry
exactly and changes only trade count and exits. One counted trial, ledger 316 -> 317, bar 3.7786 (alpha t vs SPY and
DSR >= 0.95). NQ front month 2020-01-02 to 2025-06-30 (same files and window as batch 46).

- fade_ny_once: first batch 46 signal of the day only (09:45-11:30 ET); enter at the next minute's open; stop 0.12%
  (30 NQ points at 25,000), never moved; exit everything at session VWAP as it stood at the signal minute (limit, one
  tick through), else at 12:59's close; 4x notional, T-bills otherwise; 1 NQ point a side, stress 2x/3x.

Report only: random-entry control (same days, one random minute and side, same exits, 200 runs). Expectations written
first: about 1,000 trades instead of ~2,700 cuts costs by ~60%; batch 46's gross Sharpe was 0.1-0.4, so even a clean
exit may leave too little to clear SPY; a pass needs the entry to keep beating random entries under these exits.

Batch 49 fingerprint: `7e147f3f81b7bb8a`

## Batch 50: futures outside the usual hours, and a VWAP trend, on NQ (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures)

Follows batch 48 under the auto-queue rule. Three counted trials, ledger 317 -> 320 (after batch 49, the day desk's once-a-day NQ fade), bar 3.7809 (alpha t vs SPY and DSR
>= 0.95). Same files and windows as batch 48 (sample 2020-01-02 to 2025-06-30; futures holdout from 2025-07-01 sealed;
nothing from 2026-10-23 on is loaded). What batch 48 showed and what this batch may use of it: its three ideas are
closed and none is re-run or mirrored here; its noise_ref series is used only to measure overlap. Rules in
scripts/fut_hours_batch50.py (docstring and SPEC):

- fut_overnight_long: long NQ from the 18:00 open to the 09:29 close, every globex day, 1x. Why: the overnight drift
  (most of the index's long-run return has come outside cash hours). The SPY version (overnight_spy) failed on auction
  costs; a futures round trip costs about 1 bp.
- fut_vwap_trend: cash-session VWAP from 09:30; at each half hour from 10:00 to 15:30, long if the last close is above
  VWAP, short if below; flips at that bar's open; out at 15:59; 1x. A published intraday trend rule. It is a relative of
  the noise band, so its daily correlation with noise_ref is reported beside the score: at 0.7 or more it reads "same
  edge as Cervo's MOMENTUM" whatever it scores, and is not a DAISY candidate.
- fut_asia_breakout: Asia range = highest and lowest minute close 18:00 to 02:59; from 03:00 to 08:00 the first minute
  close outside the range is followed (next minute's open) to the 09:29 close; one entry a day, 2x. Labelled
  "(range-breakout relative)": the opening-range family is closed on stocks and ETFs, this is another session.
- Costs: NQ 1 point a side, stress 2x/3x; T-bills on cash. Fewer than 200 traded days reads "not in data".

Report only (0 trials): NQ buy and hold rebuilt so roll days keep their return (batch 48's reference dropped them, which
is why its yearly figures ran off), checked against QQQ (correlation and yearly gap); correlations with SPY, NQ and
noise_ref; NQ points per contract; profit factor by year; regimes.

Expectations written first: fut_overnight_long is mostly market exposure at night, so it must clear the alpha-t bar
against SPY, which is unlikely in six years; fut_vwap_trend will probably score but overlap the noise band; the Asia
breakout has the weakest prior.

Batch 50 fingerprint: `b670dc6210ee1941`

### Batch 49 result (batch runner, Dec 7 2026 1:28 AM ET; ledger 317; provenance 31bb4ce811e790e3)

**Below; the NQ fade line is closed.** fade_ny_once: Sharpe since 2020 -0.78 (before costs 0.03), -8.8%/yr vs SPY
+14.3%, monthly PF 0.65 vs 1.79, worst drop -41%. 1,093 trades (one a day), 22.8% winners, average win +0.39% vs loss
-0.13%, per-trade PF 0.86; exits: stop 840, VWAP 216, 1 PM 37. Control: the book beat only 28.5% of 200 random-entry
runs with the same exits (random median -0.45). What it settles: with a wide fixed stop and a VWAP target, the fade
entry is no better than a random entry; batch 46's 98.5% beat over random entries came from its exits interacting with
the entry, not from an entry edge that survives. Both NQ fade batches (46, 49) are closed.

## Batch 51: the noise-band day rule on single S&P stocks (registered Dec 7 2026 before any number is read; protocol v3.3)

Toluwani's yes (Dec 7) to "Batch C" of the intraday plan: does the noise-band breakout that holds on SPY/QQQ (batches
27/29, noise_lev_long) also work stock by stock? Labelled a family variant (the rule was chosen after its index
results). Three counted trials, ledger 320 -> 323, bar 3.7832 (alpha t vs SPY and DSR >= 0.95).

Data: the minute archive's regular-hours 1-minute bars for the names on its clean list (<= 10% days missing, no
unexplained price jump; S&P members past and present, so a survivorship tilt from names left out for bad data),
2007-01-02 to 2025-06-30. Rules in scripts/stock_noise_batch51.py (docstring and SPEC): the batch 27 noise band per
stock (open or prior close times 1 +/- the 14-day average absolute move from the open at that time of day), checks every
half hour 10:00-15:30, buy above the upper band at the next minute's open, sell when the check price falls below the band
or VWAP, else at the close; re-entry allowed. Eligible: >= 380 bars that day, open >= $5, 20-day average dollar volume
>= $20M. Portfolio: 20 slots of 10% (gross <= 2x, intraday only), strongest breakout first when a check has more
candidates than slots.

- noise_stk_long: long breakouts.
- noise_stk_long_hedged: the same with an equal SPY short over the same minutes (stock-specific part only).
- noise_stk_both: long and short breakouts sharing the slots.
- Costs per side from measured quotes: half the ticker's median regular-hours spread (quotes_qa.csv, sampled days 2016
  on, open/close windows) with a 1 bp floor, 3 bps without quotes; x3 before 2010 and x1.5 for 2010-2015 (an assumption:
  spreads were wider then); plus 0.5 bps fees and impact; SPY hedge 0.5 bps a side; stress 2x/3x.

Report only: random-stock control (each long trade moved to a random eligible stock, same day and minutes, 100 runs),
per-trade statistics, years, regimes, how many names had measured spreads. Expectations written first: single stocks
are noisier than the index and cost more to trade, so the long book likely keeps less of the edge than SPY did; the
hedged book tells whether there is a stock-specific edge or only market direction; a pass needs the long book to beat
most random-stock runs, not only a Sharpe.

Batch 51 fingerprint: `216842e18d1b08e8`

### Batch 50 result (runner, Dec 7 2026; ledger 320, bar 3.7809; NQ 2020-01-06 to 2025-06-30, 1,420 sessions; asset futures)

Nothing kept. All three are below.

| book | holding style | Sharpe (2020 on) | before costs | return/yr | PF monthly | worst drop | alpha t | DSR | NQ pts/contract net | trades | win | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_overnight_long | overnight (about 15 hours) | 0.37 (±0.44) | 0.62 | 7.2% | 1.64 | -28.1% | 0.08 | 0.26 | +2.30 | 1,416 | 53% | below |
| fut_vwap_trend | intraday (hours) | 0.59 (±0.46) | 1.20 | 12.4% | 1.87 | -22.7% | 1.60 | 0.45 | +1.54 | 4,090 | 34% | below |
| fut_asia_breakout (range-breakout relative) | intraday (hours, overnight session) | -0.16 (±0.43) | 0.19 | -1.7% | 0.97 | -35.9% | -0.42 | 0.03 | -1.48 | 1,207 | 49% | below |

References: SPY 0.61, 14.3%/yr. NQ buy and hold, rebuilt with roll days kept: 0.70, 19.3%/yr, drop -34.9%, PF monthly
1.93; it now matches QQQ (daily correlation 0.997, QQQ 0.72 and 19.6%/yr, yearly gap within 1.3 points; 9 days without a
return), so this is the benchmark to quote. Batch 48's 0.77 / 20.8% reference is superseded.

Per-year return (2020 to 2025 H1): overnight 41.9 / 4.1 / -20.3 / 1.7 / 20.6 / 1.2; VWAP trend 46.8 / 19.4 / 3.9 / 14.0 /
13.7 / -19.8; Asia breakout -1.7 / -22.4 / 7.9 / 31.8 / -11.8 / -5.1.

Reading:
- **Overnight hold is market exposure, not an edge.** Beta to SPY 0.38, alpha t 0.08; it earned less than holding NQ
  all day (7% against 19% a year) with a -28% drop. Closed.
- **VWAP trend has a real gross edge that costs halve.** 1.20 before costs, 0.59 after, zero at 2x costs; three flips
  a day at 2 points each is the problem (+3.5 points a trade gross, 34% winners). Correlation with the noise-band
  reference 0.48: related to Cervo's MOMENTUM but not the same series. It lost 20% in the first half of 2025. Below
  as registered; a slower version (fewer flips) would be a new, labelled variant trial, not a tweak of this result.
- **Asia-range breakout: nothing.** +0.5 points a trade before costs. Closed.

Against the goals: no contribution; ledger 320. Six futures ideas tested so far, none kept; the only intraday index
effect with life after costs remains trend-following inside the cash session (noise band, VWAP side), where Cervo
already works. Futures holdout stays sealed.

### News feed probe: result (batch runner, Dec 7 2026 1:4x AM ET)

**The feed is not the problem and neither was the request: on this account Alpaca's news endpoint returns nothing before
spring 2026.** Every probe request came back HTTP 200 with zero stories: a March 2024 week with no symbol filter, AAPL
alone, the chunk of 40, five single names, and batch 45's exact request with and without the time suffix and with and
without symbols. The archive itself holds 68,301 Alpaca stories, all published between 2026-04-29 and 2026-12-03 (the
earlier forward and backfill runs of scripts/news_archive.py), and 158,499 EDGAR rows back to 1994. So the keys work and
the parser works; the history simply is not served to this account (the vendor's stated 2015 start does not apply here,
or no longer applies). Consequence: professional news as a back-test source reads "not in data" on the free route; the
forward archive keeps growing from April 2026 and can be tested once it covers a year or more, or history comes from a
paid feed (the data-sources page lists them). Batch 45's five trials stand as spent. The news family is parked, not
closed. The free-sources order (FINRA, XBRL, news) is complete; the search returns to its own leads.

## Batch 47 (registered Dec 7 2026 before any number is read; protocol v3.3; auto queue)

Variants of the FINRA dollar-short-burst book (sv_spike20_short, batch 42, kept; exam in this file). The exam settled
that the burst is its own family and that its -44% drop is one squeeze window (Nov 2020 to Feb 2021), with costs at 3x,
DSR and regimes also failing. These four variants ask whether a rule written in advance removes the squeeze risk without
removing the edge. Same events as batch 42 (rebuilt from the same FINRA files; the plain book must match the stored
series within 1e-5 before anything is scored), same engine, costs, filters and SPY hedge. Script
scripts/svspike_variants_batch47.py, steps run only. Four trials, no blend, ledger 323 -> 327, bar 3.7863 (unrounded).
Each result is labelled "(variant)"; none replaces the plain book without an exam; fewer than 200 events used reads
"not in data" and the trial still counts:

- svspike_nameguard20_short: skip an entry when the name is already up more than 15% over the 5 sessions to the event
  day (a squeeze in progress is not a short).
- svspike_tapeguard20_short: skip an entry when the plain book's own trailing 20-session return (batch 42's stored
  series, the 20 sessions before the event day) is under -8%: when crowded shorts are being run in, stand aside.
- svspike_exhtb20_short: skip an entry when the name is hard to borrow in the latest SEC fails file published on or
  before the event day (batch 41's rule; expected to cost about a fifth of the Sharpe as it did for the SEC shorts).
- svspike10_short: the plain book with a 10-session hold.

Expectations written first: the tape guard is the one aimed at the actual failure (it would have stood aside through
most of Nov 2020 to Feb 2021 once the drawdown began, but not at its start), so it should cut the worst drop and may
cost return in 2022-24; the name guard removes the most squeezed names but few events; ex-HTB lowers the Sharpe; hold 10
keeps more of the Sharpe on less exposure, as it did for Form D. A variant that passes the -20% guard with Sharpe over
1.0 would be a candidate for an exam, not a pass.

Batch 47 fingerprint: `2929023ebc488b38`

## Batch 52: scalps on NQ futures, second-level bars (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, holding style scalp)

Origin: Toluwani asked (Dec 7) that the futures search also look for scalp strategies (trades of about 5 minutes or
less) and label them as such. One-minute bars cannot say whether a stop or a target was hit first inside a minute, so
this batch uses NQ 1-second bars (Databento GLBX.MDP3 ohlcv-1s, continuous front contract, bought with his account's
free sign-up credit after his choice on a decision card: 09:30-11:30 and 15:00-16:00 New York, every business day
2020-01-02 to 2025-06-30, plus a 20-day trades sample; research only, on the server, not in the repo). Registered while
the download was still running: no bar of it had been read. Four counted trials, ledger 327 -> 331, bar 3.7893 (alpha t
vs SPY and DSR >= 0.95). 2025-07-01 on is the sealed futures holdout and is not in the folder.

Fill rules for every book (scripts/fut_scalp_batch52.py, docstring and SPEC): signal at a second's close, market entry
at the next second's open; a stop fills one tick worse than its price (or at the open on a gap); a target fills only
when price trades one tick through it; stop and target in the same second counts as the stop; time exit at the open
after the hold limit; one position at a time; 4x notional; cost 1 NQ point a side, stress 2x/3x.

- scalp_open_drive: at 09:31:00, if NQ is 0.10% or more away from the 09:30:00 open, follow it. Stop 0.08%, target
  0.12%, at most 5 minutes. One trade a day.
- scalp_vol_burst: 5-second volume at least 8x the average of the previous 5 minutes with a 5-second move of 0.04% or
  more: follow it. Stop 0.05%, target 0.08%, at most 3 minutes; up to 5 a window.
- scalp_trend_pullback: price above the window's VWAP and up 0.15%+ over 15 minutes, a dip of 0.05%+ from the 15-minute
  high within the last 2 minutes, then a close above the previous 10 seconds' high: long (short the mirror). Stop
  0.06%, target 0.10%, at most 5 minutes; up to 3 a window.
- scalp_failed_break: price pokes at least a tick past the window's high (as it stood a minute ago) and within 30
  seconds closes back under it: short, stop two ticks past the poke (0.03% to 0.10% away, else no trade), target 1.5x
  the stop distance, at most 5 minutes; long the mirror at the low; up to 3 a window.

Extra for scalps, only stricter than v3.3 (shown to Toluwani in the design doc before the run): "passes" and "kept"
also need 300 trades and a Sharpe above 95% of 200 random-entry runs (same windows and counts, random second and side,
same stop, target and hold). Report only: spread check from the trades sample, exits, average hold, years, correlation
with SPY and batch 48's noise_ref.

Expectations written first: 2 points a round trip is 20% to 30% of these stops, so each rule needs roughly a 60% hit
rate at its own payoff to stand still; the likeliest outcome is that all four are below, with costs as the reason. A
result that is positive before costs and beats the random entries would still be worth knowing.

(First fingerprint 16346704c92249d5, retired the same night by the futures re-split below; no result was read.)

## Protocol change (futures only): new search / exam split (Toluwani's yes, Dec 7 2026 2:20 AM ET)

The futures search window becomes **2020-01-02 to 2026-03-31**. The sealed futures exam becomes **2026-04-01 to
2026-10-22**: one look, only for a full back-test pass, pass mark written first, his explicit yes. Nothing from
2026-10-23 on is ever loaded (Cervo's holdout starts 2026-10-26). Stock books are unchanged (their data still ends
2025-06-30 and their holdout rules stand).

Why it is clean: nobody had looked at the old futures holdout (2025-07-01 to 2026-10-22). Batches 46, 48, 49 and 50
loaded nothing after 2025-06-30, the 1-second exam-period download had started minutes earlier and no file of it had
been read, and no futures result was used to choose this split. Effect: about 9 more months to search on (fewer false
finds, tighter standard errors) and a shorter exam (about 7 months, roughly 140 sessions), so an exam can reject a
clearly broken rule but cannot prove one.

Rules that follow:
- Batches 46, 48, 49 and 50 stay graded as they ran (2020 to June 2025). Re-running any of their books on the longer
  window is a new counted trial, labelled as such.
- 1-second data: the Jul 2025 to Mar 2026 files from the exam-period download move into the search folder
  (~/minute-data/futures_1s); Apr to Oct 22 2026 stay in ~/minute-data/futures_1s_exam, which no search script reads.
- Batch 52 is re-registered on the new window below, before any result. Its other rules are unchanged; it now refuses
  to run until the moved files are in place (at least 1,500 sessions, last day on or after 2026-03-25).

(Second fingerprint c1169614d604d8fd at ledger 327, retired: batches 53 to 58 took the count to 349 while the 1-second download ran.)

## Holdout exam of the stock candidates, July 2025 to now (registered Dec 7 2026 2:40 AM ET before any holdout day is read; one look; report only, 0 trials)

Toluwani's yes (Dec 7 2026 2:24 AM ET): one look at the sealed window 2025-07-01 to 2026-11-30 (the last complete
month) for the current stock candidates, after which that data is folded into the stock search. Script
scripts/holdout_stock2025.py (fetch: form index quarters 2025Q3 to 2026Q4 into the batch 22 and batch 30 stores, the
holdout bars from the blend_v6 holdout cache; run: rebuild, check, score once). Books, rules unchanged:
- formd20_short: the clean exam (pre-registered pass, no hindsight, exam passed; nothing in it saw the window).
- blend_v25a (SPY, TLT month-end, rebalancing flow, late-filer short, share-sale short) and blend_v32 (those plus Form D):
  COMPROMISED. tlt_month_end and rebal_flow_ls spent their one holdout look in blend_v6 (they scored -0.46 and 0.17 over
  2025-07 to 2026-11), and the share-sale leg was chosen after batch 24. Their numbers are reported, never counted as
  clean passes; "holds up" for them reads "holds up (compromised legs: not a clean pass)".
- Parts reported, not judged: late_filer20_short, unreg_sale20_short, tlt_month_end, rebal_flow_ls, SPY.
Marks, written first: holdout Sharpe after costs at least half the search value (formd20_short 0.75, blend_v25a 0.85,
blend_v32 0.97); worst drop no deeper than -15%; Sharpe above SPY's over the same days; at least 120 sessions and, for an
event book, at least 30 events used inside the window, else "not in data". Each rebuilt series must match its stored one
on the search window (daily correlation >= 0.95) or its result is void. Where a store does not reach a date (the 8-K
store's last filing, the form index, the bars) the coverage is printed and the leg reads "not in data" past it; nothing
is stretched. Power: about 17 months; a book whose true Sharpe is 1.5 clears 0.75 about 4 times in 5, one whose true
Sharpe is 0 about 1 time in 5, so one look settles little either way and the forward paper record remains the final
exam. After the run the window is spent for every book named here; the stock sample's end then moves to the present
(the clean pool rebuilt with the holdout bars, the event stores extended), recorded in docs/30 as a protocol change.
Queued on the runner at ledger 323, ahead of batch 47.

Holdout stock 2025 fingerprint: `88d2e3f1ba8952b7`

### Batch 51 result (batch runner, Dec 7 2026 1:58 AM ET; ledger 323; provenance a7bf17404a7eb619)

**All three below; closed as written.** 585 of 621 clean names loaded, 2007-03-01 to 2025-06-30.

| Book | Sharpe before costs | Sharpe after costs (since 2020 / full) | %/yr since 2020 | Monthly PF | Trades a year | Win rate | PF per trade |
|---|---|---|---|---|---|---|---|
| noise_stk_long | 0.99 | -1.66 / -3.00 | -37.7% | 0.25 | 11,061 | 30.8% | 0.79 |
| noise_stk_long_hedged | 1.00 | -3.61 / -6.42 | -46.3% | 0.09 | 11,074 | 31.5% | 0.72 |
| noise_stk_both | 1.04 | -2.00 / -3.82 | -44.7% | 0.14 | 14,404 | 31.7% | 0.80 |

Costs: quotes_qa.csv was not in the store when it ran, so every name used the no-quotes rate (3 bps a side x era, plus
0.5 bps): about 9.6 bps a round trip on average (19 before 2010, 10 for 2010-2015, 7 from 2016). Gross gain per long
trade was about 2 to 5 bps in most years, under the cost in every year. Control: the long book beat 100% of 100
random-stock runs (random median -3.69), and the hedged book's gross Sharpe of 1.00 matches the unhedged one, so the
breakout has a real stock-specific edge before costs. What it settles: as written (every breakout in ~585 names,
~11,000 trades a year) the per-trade edge is smaller than any realistic cost. A follow-up, if wanted, is a new counted
trial: far fewer trades (strongest breakout per check, or the largest, cheapest names only) scored at measured spreads
once the S&P quote run lands. Chart /mnt/project-files/research/intraday/batch51-stock-noise.png.

### Batch 47 result (batch runner, Dec 7 2026 2:00 AM ET; ledger 327; bar 3.7863; provenance 040d4ad462a777e2)

**No variant beats the plain burst book, and none fixes its squeeze risk. The tape guard is the only one kept, as a
variant: Sharpe 1.45 against the plain book's 1.31, but the worst drop is still -38% and the evidence bar, deflated
Sharpe and regime test all fail. The other three lose edge.** Rebuild check: the plain book matched the stored batch 42
series exactly (max difference 0.0 over 2,386 sessions). The guards removed: name guard 787 of 1,605 events (half of the
bursts arrive in names already up more than 15% in a week), tape guard 144 (it stands aside on 4.4% of days), ex hard-
to-borrow 561 (35% of judged events). Since 2020 (SPY: Sharpe 0.61, 14.4%/yr, monthly PF 1.80; plain sv_spike20_short:
1.31, 37.8%/yr, PF 2.69, drop -44%):

| Book (variant) | Events used (names) | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.7863) | DSR | Regime robust | 3x costs | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| svspike_tapeguard20_short (stand aside while the book's own 20-session return < -8%) | 1,445 (558) | 1.45 +/- 0.61 | 40.5% | 3.36 / 1.42 | x1.46, worst x0.89 (2020) | -38% | 3.24 | 0.85 | no (71%, stress 2/3) | 1.08 | kept (variant) |
| svspike_nameguard20_short (skip names up > 15% in 5 sessions) | 806 (385) | 0.83 +/- 0.50 | 18.6% | 2.38 / 1.33 | x1.33, worst x0.83 (2020) | -40% | 1.80 | 0.49 | no (43%) | 0.58 | below |
| svspike_exhtb20_short (skip hard-to-borrow names) | 1,032 (495) | 0.79 +/- 0.49 | 19.3% | 2.16 / 1.26 | x1.23, worst x0.93 (2020) | -41% | 1.75 | 0.51 | no (71%) | 0.59 | below |
| svspike10_short (10-session hold) | 1,588 (578) | 0.73 +/- 0.48 | 16.9% | 1.94 / 1.25 | x1.27, worst x0.84 (2020) | -39% | 1.57 | 0.45 | no (71%) | 0.50 | below |

Stretch line (Sharpe 2.0): none.

Reading against the expectations written first. The tape guard did what it was aimed at in direction only: it stood
aside on 4% of days and lifted the Sharpe a little, but the squeeze drop runs from -44% to -38%, because a -8% trailing
return only triggers once the squeeze is well under way and the guard releases into the next leg of it; the book is 0.96
correlated with the plain one, so this is the same strategy with 144 fewer events, not a fix. The name guard removed
half of the events (bursts and sharp rallies arrive together) and most of the edge with them: the squeezed names are the
ones carrying the return as well as the risk. Ex hard-to-borrow cost about 40% of the Sharpe here (more than the fifth
expected for the SEC shorts), and the 10-session hold kept less of the Sharpe, not more: the burst's drift runs the full
four weeks, unlike Form D's. Conclusion: the squeeze risk is in the signal, not around it; a time or price guard written
on the book's own history cannot remove it. The family stays "kept" at batch 42's plain book, is not a candidate, and
gets no more variant trials; the only route left is a signal that marks a squeeze tape from outside the book (e.g.
market-wide short-covering), which would be a new family. Chart /mnt/project-files/research/sharpe-search/batch47-svspike-variants.png.

### Queue note (Dec 7 2026 2:45 AM ET)

Batch 47 ran before the two report-only entries queued ahead of it (the runner picked it up at ledger 323 before those
entries were committed), so the ledger reads 327 and the Form D examples report and the holdout exam of the stock
candidates, both at ledger_before 323, were held. Both are report only, 0 trials, and neither fingerprint depends on the
ledger count, so their queue entries now read ledger_before 327 and their registrations above stand unchanged. The
futures batch 52 (registered at 327 -> 331, not yet queued: it waits on a download) is told that batch 53 below runs at
327 first, so it registers again at 332.

## Batch 53: diversified rank books that trade many stocks and ETFs at once (registered Dec 7 2026 before any number is read; protocol v3.3; auto queue)

Origin: Toluwani's direction (Dec 7 2026, 2:37 AM ET) that the search aim at diversified strategies holding many stocks
and ETFs across the market rather than one filing theme, with a plain report after about five such batches on whether
the best kept result is improving. This is the first of those five. A new engine (scripts/diversified_batch53.py):
monthly long-short rank books decided at the last session of each month and held from the next, dollar-neutral, each
side holding the top or bottom tenth of the eligible pool (or every ETF of a set), scaled to a 10%/yr volatility target
with gross capped at 2, costs charged on every weight change (10 bps a side on stocks, 3 bps on ETFs) and 5%/yr borrow on
shorts. Eligible stocks: price >= $5 and a 63-session median dollar volume >= $2m at the rebalance (hundreds of names a
side). Fundamentals are batch 43's first-reported XBRL values, known from their filing date only. Five trials, no blend,
no hindsight mix, ledger 327 -> 332, bar 3.7901 (unrounded). Fewer than 100 names on a side at the first rebalance, or
fewer than 252 sessions of returns, reads "not in data" and the trial counts. Steps run only (needs batch 43's filings
table and batch 3's ETF closes, both on the server).

- xbrl_gprof_ls: long the top tenth, short the bottom tenth of gross profit over assets (latest filing known at the month end).
- xbrl_issue_ls: long the tenth whose cover share count shrank most against its filing about a year earlier (300-430
  days), short the tenth that grew most (net share issuance).
- xbrl_accrual_ls: long low accruals (net income minus operating cash flow, over assets), short high accruals.
- mom12_vol_ls: long the top tenth, short the bottom tenth of 12-month return skipping the latest month, divided by the
  name's 12-month daily volatility.
- etf_tsmom: every ETF of the batch 3 set (SPY, TLT, GLD, nine sectors, country funds; the leveraged pair left out): long
  where its own 12-month return is positive, short where negative, each position sized to equal risk.

Expectations written first. These are published factors (profitability, issuance, accruals, momentum, trend), tested
here because Toluwani asked for breadth, not because they are discoveries: the published long-run Sharpes are 0.3-0.6
before costs, so the honest expectation is "below" for the three fundamentals books and the ETF trend book since 2020
(trend had a good 2022 and little else), and the best chance is volatility-scaled momentum, which may reach 0.5-0.8 with
a 2020-21 reversal drop. A diversified book passing the pass tier here would be a surprise and would get an exam, not
a pass. The purpose of the batch is a measured baseline: what breadth alone buys on this pool, against which the next
four diversified batches (combinations of these ranks, a cross-sectional rank of the event signals, and a many-ETF
mix) are judged.

Batch 53 fingerprint: `1f24447780b43c89`

### Holdout exam of the stock candidates: result (batch runner, Dec 7 2026 2:48 AM ET; one look, now spent; 0 trials; ledger 327)

**formd20_short held up on data nothing had seen: July 2025 to November 2026 Sharpe 1.53 after costs, +32.4% against
SPY's +20.2%, worst drop -6.0%, monthly profit factor 5.98 against SPY's 2.76, 502 events in 322 names. Every mark
written first was met (0.75, -15%, above SPY, 30 events).** Both mixes also met their marks but stay "holds up
(compromised legs: not a clean pass)": blend_v25a 1.49 (+24.6%, drop -4.0%), blend_v32 1.70 (+29.3%, drop -3.6%).
Rebuild check passed for every series (daily correlation with the stored search-window series 0.991 to 0.999, max
difference 0.006 to 0.017, from the bar data's later adjustments). Coverage: form index to 2026-12-04 (Form D 10,121 /
10,680 / 10,406 / 7,690 filings in 2026Q1-Q4), 8-K store to 2026-12-04, bars 2025-07-01 to 2026-11-30 for 7,564 names,
ETF bars and T-bills to 2026-11-30/12-01; 357 sessions.

| Book | Status | Holdout Sharpe | Total return (SPY +20.2%) | Worst drop | PF monthly (SPY 2.76) | Events (names) in window | Mark | Verdict |
|---|---|---|---|---|---|---|---|---|
| formd20_short | clean (pre-registered pass, exam passed) | 1.53 | +32.4% | -6.0% | 5.98 | 502 (322) | 0.75 / -15% / > SPY / 30 | holds up |
| blend_v25a | compromised (TLT and flow legs spent in v6; share-sale leg hindsight) | 1.49 | +24.6% | -4.0% | 6.03 | n/a | 0.85 | holds up (compromised legs: not a clean pass) |
| blend_v32 | compromised (as v25a, plus Form D) | 1.70 | +29.3% | -3.6% | 8.14 | n/a | 0.97 | holds up (compromised legs: not a clean pass) |
| late_filer20_short (part, reported) | part | 1.23 | +23.8% | -7.8% | 5.55 | 475 (254) | none | reported |
| unreg_sale20_short (part, reported; hindsight leg) | part | 2.12 | +63.8% | -6.5% | 10.48 | 2,328 (950) | none | reported |
| tlt_month_end (part, spent) | part | -0.46 | +2.1% | -5.5% | 1.30 | n/a | none | reported |
| rebal_flow_ls (part, spent) | part | 0.17 | +7.1% | -8.7% | 1.66 | n/a | none | reported |
| SPY | reference | 0.73 | +20.2% | -11.5% | 2.76 | | | |

Months (formd20_short): 13 of 17 positive; worst -3.0% (Oct 2025), best +6.8% (Jul 2026); it made +4.3% in April 2026
while SPY rose 10.5%, so the hedge did not cost the month. Chart /mnt/project-files/research/sharpe-search/holdout-stock2025.png.

Reading, with the power caveat first: 17 months clears a true-Sharpe-1.5 book about 4 times in 5 and a true-zero book
about 1 time in 5, so this look raises the odds that the Form D edge is real; it does not settle them, and the forward
paper record (scripts/paper_track.py, since Dec 7) remains the final exam. The two mixes' numbers are reported for
completeness only. The 8-K 3.02 share-sale book's 2.12 is the strongest line and is exactly the one that cannot be
counted: it was chosen after batch 24 with the search window in view. Nothing here selects or reweights anything.
Consequences: the window is spent for formd20_short, late_filer20_short, unreg_sale20_short, blend_v25a and blend_v32
(never reused as evidence for those or any mix of them); per Toluwani's yes the stock sample's end now moves to the
present (fold-in registered below as a data step, 0 trials; protocol change recorded in docs/30).

### Example trades of formd20_short (report, Dec 7 2026 2:46 AM ET; stored results only, 0 trials)

Toluwani asked for names the Form D short actually traded. Rule, fixed in advance: for each half-year, the eligible
Form D event whose 20-session dollar volume is the median of that half-year's events (the most ordinary trade, not the
best or worst). 1,013 eligible events in 598 names since 2016-07; the stock fell over the 20-session hold in 58.8% of
them, median stock move -3.5%, mean hedged result +5.1% per event (short the stock, long SPY, before costs and sizing).
Prices are the bar store's split-adjusted values, so names that later reverse-split (SLS, WATT, KXIN, DBGI) show
inflated entry prices; the returns are unaffected.

| Half | Ticker (SIC) | Form D filed | Short at close | Covered | 20-session dollar volume | Stock | SPY | Hedged short result |
|---|---|---|---|---|---|---|---|---|
| 2016H2 | EVH (8741) | 2016-11-10 | 2016-11-11 | 2016-12-12 | $9.4m | -2.9% | +4.5% | +7.5% |
| 2017H1 | ABCB (6022) | 2017-01-31 | 2017-02-01 | 2017-03-02 | $7.6m | +2.9% | +4.7% | +1.8% |
| 2017H2 | WATT (3663) | 2017-07-20 | 2017-07-21 | 2017-08-18 | $2.6m | -31.6% | -1.7% | +29.9% |
| 2018H1 | UCB (6022) | 2018-02-14 | 2018-02-15 | 2018-03-16 | $11.6m | +5.3% | +0.8% | -4.5% |
| 2018H2 | TPB (2100) | 2018-09-17 | 2018-09-18 | 2018-10-16 | $3.5m | +2.1% | -3.2% | -5.3% |
| 2019H1 | REI (1311) | 2019-04-25 | 2019-04-26 | 2019-05-24 | $2.4m | -26.6% | -3.6% | +22.9% |
| 2019H2 | ARVN (2834) | 2019-07-19 | 2019-07-22 | 2019-08-19 | $4.0m | -3.2% | -1.9% | +1.4% |
| 2020H1 | BWIN (6411) | 2020-06-08 | 2020-06-09 | 2020-07-08 | $1.9m | +9.6% | -1.0% | -10.6% |
| 2020H2 | CTRM (4412) | 2020-07-21 | 2020-07-22 | 2020-08-19 | $4.1m | -35.9% | +3.2% | +39.1% |
| 2021H1 | KXIN (5500) | 2021-01-11 | 2021-01-12 | 2021-02-10 | $5.0m | +12.9% | +3.0% | -9.9% |
| 2021H2 | ASPN (5030) | 2021-07-01 | 2021-07-02 | 2021-08-02 | $5.1m | +5.8% | +0.9% | -4.9% |
| 2022H1 | ATER (3634) | 2022-03-18 | 2022-03-21 | 2022-04-19 | $7.0m | +144.8% | +0.2% | -144.6% |
| 2022H2 | QCRH (6022) | 2022-08-31 | 2022-09-01 | 2022-09-30 | $3.2m | -6.9% | -9.5% | -2.6% |
| 2023H1 | DBGI (5600) | 2023-01-13 | 2023-01-17 | 2023-02-14 | $3.0m | -26.5% | +3.7% | +30.2% |
| 2023H2 | DBGI (5600) | 2023-09-06 | 2023-09-07 | 2023-10-05 | $2.3m | -27.4% | -4.2% | +23.2% |
| 2024H1 | HCAT (7370) | 2024-06-06 | 2024-06-07 | 2024-07-09 | $3.2m | -5.5% | +4.4% | +10.0% |
| 2024H2 | ICU (3841) | 2024-07-26 | 2024-07-29 | 2024-08-26 | $2.8m | -35.6% | +2.9% | +38.5% |
| 2025H1 | TECX (2836) | 2025-02-14 | 2025-02-18 | 2025-03-18 | $12.6m | -30.6% | -8.3% | +22.3% |

Largest hedged gains by event: IMUX 2022-10 +92%, SI 2023-02 +91%, CYN 2024-11 +91%, GWAV 2024-05 +89%, RKDA 2018-04
+76%, PGY 2022-08 +76%, RVSN 2024-02 +73%, PRTA 2018-04 +69%, BURU 2024-08 +66%, CELU 2022-05 +62%. Largest losses:
PGY 2022-07 -384% (a 2% sleeve position, so about -8% of the book before the hedge), ATER 2022-03 -145%, SGLY 2020-12
-101%, DFDV 2025-05 -99%, CATX 2024-01 -93%, LFWD 2020-12 -81%, LGVN 2024-06 -79%, PULM 2019-02 -77%, AZR 2024-03 -66%,
RIOT 2019-02 -59%. The shape is the one a short book has: most events drift down a few percent, a few collapse, and a
few squeeze hard against it; the 2% per-event size and the 50% gross cap are what keep the squeezes survivable.
Note: ATER's 2022H1 pick is also the second-largest loss, by the rule, not by choice. File research/books/formd_examples.json.

### Batch 53 result (batch runner, Dec 7 2026 2:50 AM ET; ledger 332; bar 3.7901; provenance 79f324916f083c18; diversified 1 of 5)

**All five diversified rank books are "below" and closed; breadth alone buys nothing here after costs.** Each book held
118-217 names a side (median) at 113 month-end rebalances (ETF trend: 30 funds, 101 rebalances). Since 2020 (SPY:
Sharpe 0.61, 14.4%/yr, monthly PF 1.80):

| Book | Names a side (median) | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.7901) | DSR | Regime robust | 2x / 3x costs (full Sharpe) | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| xbrl_gprof_ls (profitability, from 2018-05) | 118 | 0.34 +/- 0.44 | 5.8% | 1.52 / 1.10 | x1.10, worst x0.95 (2020) | -19% | 1.40 | 0.24 | no (67%, stress 3/3) | -0.04 / -0.46 | below (closed) |
| xbrl_issue_ls (net share issuance) | 167 | 0.25 +/- 0.43 | 4.8% | 1.48 / 1.09 | x1.11, worst x0.81 (2020) | -23% | 0.37 | 0.03 | no (57%) | -0.42 / -0.88 | below (closed) |
| xbrl_accrual_ls (accruals) | 179 | -0.36 +/- 0.44 | -1.4% | 0.94 / 0.98 | x1.00, worst x0.82 (2022) | -30% | -1.43 | 0.00 | no (14%) | -0.93 / -1.53 | below (closed) |
| mom12_vol_ls (volatility-scaled 12-1 momentum) | 217 | 0.47 +/- 0.45 | 7.3% | 1.93 / 1.13 | x1.12, worst x1.01 (2023) | -12% | 0.75 | 0.11 | no (57%) | -0.15 / -0.51 | below (closed) |
| etf_tsmom (30-ETF 12-month trend) | 30 funds | -0.07 +/- 0.43 | 1.3% | 1.13 / 1.03 | x1.06, worst x0.83 (2020) | -19% | -0.50 | 0.03 | no (43%) | -0.02 / -0.04 | below (closed) |

Stretch line (Sharpe 2.0): none. Ledger row note reads "batch 52" (a label left in the script before the renumbering;
the row is batch 53's, fingerprint 1f24447780b43c89).

Reading against the expectations written first: as expected, with one surprise in degree. Volatility-scaled momentum
was the best (0.47, the only book with a profit factor above x1.0 in every year and a -12% drop) but did not reach the
0.5-0.8 hoped for; profitability and issuance are positive and small; accruals and ETF trend are nothing since 2020.
The surprise is how cost-fragile a monthly decile book is on this pool: the Sharpe halves at 1.0-1.4x the assumed 10
bps and excess return reaches zero at 1.1-1.9x, because 200 names a side rotating a tenth to a third each month turns
over the whole book several times a year while each name's edge is a few basis points a day. Published factor Sharpes
are gross, on large caps, before 2015; on a liquid-but-small pool after costs in 2020-25 they are not strategies.
Diversified count: 1 of 5 with no improvement on the best kept (formd20_short 1.51 clean; blend_v32 1.94 hindsight).
Next diversified batch (54): not more factor ranks; a cross-sectional rank of the event signals we know work (how many
supply events a name has had, 8-K 3.02 + Form D + late filing, across hundreds of names, monthly) and a many-ETF
calendar-and-flow mix, both with the costs stated per unit of turnover before the run. Chart
/mnt/project-files/research/sharpe-search/batch53-diversified.png.

## Fold-in of July 2025 to November 2026 into the stock sample (data step, Dec 7 2026; 0 trials; protocol v3.4 in docs/30)

Toluwani's yes (Dec 7 2026 2:24 AM ET) after the holdout look above. scripts/fold_in_2026.py: fetch pulls the batch 3
ETF set from Alpaca 2016-01-01 to 2026-11-30 into research/etf26 (the stock bars for the new window are already cached
by the holdout exam); run builds research/wide_clean26 from the raw wide and 2016-18 stores exactly as the clean pool
script does, joins the cached bars from 2025-07-01, applies the delisting-bar rule once at the new end, and checks that
the new close matches the old pool on every session to 2025-06-30 (the only expected differences are the old delisting
bars of names that in fact kept trading). Pool membership is frozen at the clean pool's "ever eligible" list (said
plainly: names that first listed after June 2025 are not in it until a future pool rebuild). The event stores already
reach 2026-12-04 from the holdout fetch. Nothing is scored; the old folder is not touched; no stored result changes.
Queued on the runner at ledger 332 (steps fetch, run). Batches 54 on read scripts/sample26.py.

Fold-in fingerprint: `bad276c1daba0b94`

## Batch 54: the SEC supply signals as a monthly book across hundreds of names (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; diversified 2 of 5)

Toluwani's direction (Dec 7): diversified books. Batch 53 showed published factor ranks buy nothing after costs; this
batch turns the information we know carries an edge one event at a time (Form D, 8-K item 3.02, NT 10-K/10-Q; batches
30, 24, 22) into a slow, broad book. At every month end each eligible pool name's supply events over a trailing window
are counted (the three kinds together, one per name per day, each known from the session after its filing day) and a
position is held for the next month. First batch on the extended sample (scripts/sample26.py: research/wide_clean26
and etf26, bars to 2026-11-30; recency window 2020-01 to 2026-11, 83 months). Script scripts/supply_rank_batch54.py:
batch 53's engine with costs per leg (10 bps a side on stocks + 5%/yr borrow on short stock, 3 bps on ETFs and SPY),
10%/yr volatility target, gross capped at 2, positions decided at the month's last session and held from the next.
Eligible: price >= $5 and 63-session median dollar volume >= $2m. Four trials, no blend, ledger 332 -> 336, bar 3.7930
(unrounded). A book whose median short count is under 30 names, or with under 252 sessions of returns, reads "not in
data" and the trial counts.

- supply6_short: short, equal weight, every eligible name with >= 2 supply events in the last 126 sessions; long SPY for
  the same dollars.
- supply12_short: the same with a 252-session window.
- supply12_ls: dollar-neutral: the supply12 shorts against an equal-weight long of every eligible name with no supply
  event in the last 504 sessions.
- supply6_sector_short: supply6_short hedged with each name's sector ETF (SIC group to XLE, XLU, XLF, XLV, XLK, XLP,
  XLY, XLI; names outside those groups hedge with SPY).

Expectations written first. The one-at-a-time books earn their return in the 20 sessions after the filing; a monthly
count book holds names for one to twelve months past the event, so most of each position's life is after the edge has
faded. Expect Sharpe 0.3-0.8 since 2020 for the two SPY-hedged counts (the 6-month window above the 12-month), on far
more names than the event books (tens to a few hundred shorts a month, where formd20_short holds about 8); the
clean-name long side adds the market's small-cap factor and is expected to lower the Sharpe, not raise it; the sector
hedge should be close to the SPY hedge with a little less volatility. A "kept" here would be a genuinely diversified
companion to the event books (low overlap in time, same names); a pass would be a surprise and gets an exam, not a
pass. If every book is below, the lesson is that the supply information is a short-lived event signal, not a slow
characteristic, and the remaining diversified batches look elsewhere.

Batch 54 fingerprint: `2eb25a25b943c579`

### Fold-in: result (batch runner, Dec 7 2026 3:26 AM ET; data step, 0 trials)

research/wide_clean26 built: 2,743 sessions 2016-01-04 to 2026-11-30 (357 added), 4,999 pool names of which 4,345 have
bars in the new window; 3,219 names with new bars are not in the frozen pool (new listings and names never eligible
before July 2025; said plainly, they enter at a future pool rebuild). Delisting bars: 670 in all, 16 in the new window.
Check: zero cells differ from the old research/wide_clean close on any session to 2025-06-30. Events in the stores to
2026-12-04: late filer 3,649 (475 in the new window), 8-K 3.02 share sales 12,240 (2,328), Form D 4,368 (502). ETF set
research/etf26: 32 funds, 2016-01-04 to 2026-11-30. Batches from 54 on read these folders.

### Batch 54 result (batch runner, Dec 7 2026 3:31 AM ET; ledger 336; bar 3.7930; provenance 47912b1de3dfa9fe; diversified 2 of 5; first on the sample to Nov 2026)

**The supply information does work as a broad monthly book, at about two thirds of the event books' strength: the
6-month count short against SPY scores 0.93 since 2020 with a monthly profit factor of 2.43 and a profit factor above
x1.0 in every year, on 39 names a month (15 to 135). "Close to goal", not kept: its worst drop is -25% and costs halve it
at 2x. The 12-month window and the clean-name long side are weaker; the sector hedge is a little weaker than SPY.**
20,074 supply events in 2,611 names 2015-2026 (2,050 in 2026 to Nov); 2,310 eligible names a month (median). Since 2020
to Nov 2026, 83 months (SPY: Sharpe 0.63, 14.3%/yr, monthly PF 1.89):

| Book | Shorts a month (median, range) | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.7930) | DSR | Regime robust | 2x / 3x costs (full Sharpe) | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| supply6_short (>= 2 events in 126 sessions, SPY hedge) | 39 (15-135) | 0.93 +/- 0.46 | 13.0% | 2.43 / 1.22 | x1.23, worst x1.07 (2020) | -25% | 2.62 | 0.45 | no (57%, stress 3/3) | 0.30 / 0.00 | close to goal |
| supply6_sector_short (sector ETF hedge) | 39 (15-135) | 0.83 +/- 0.44 | 11.8% | 2.22 / 1.20 | x1.21, worst x1.01 (2020) | -27% | 2.31 | 0.31 | no (57%, stress 3/3) | 0.17 / -0.14 | close to goal |
| supply12_short (252 sessions) | 89 (33-242) | 0.62 +/- 0.42 | 9.3% | 1.94 / 1.15 | x1.17, worst x0.89 (2020) | -32% | 1.82 | 0.16 | no (57%) | 0.00 / -0.33 | below (closed) |
| supply12_ls (vs 1,883 clean names long) | 89 (33-242) | 0.53 +/- 0.41 | 8.3% | 1.81 / 1.14 | x1.16, worst x0.78 (2020) | -28% | 1.49 | 0.08 | no (43%) | -0.21 / -0.64 | below (closed) |

Stretch line (Sharpe 2.0): none. Per-year profit factor, supply6_short: 2020 x1.07, 2021 x1.12, 2022 x1.35, 2023 x1.46,
2024 x1.15, 2025 x1.12, 2026 (to Nov) x1.32.

Reading against the expectations written first: the 6-month count came in at the top of the 0.3-0.8 range expected and
a little above it; the 12-month window is weaker, as expected; the clean-name long side lowered the Sharpe, as
expected; the sector hedge did not help. The signal survives being held for months, so it is partly a characteristic
(serial issuers keep issuing) and not only a 20-session event, but the slow book pays for that with a -25% drop in
2020-21 (serial issuers were the squeeze names) and its edge is only about twice the cost of running it. Against the
goal: not an improvement on the best kept (formd20_short 1.51 clean), but the first diversified book with a profit
factor above x1.0 every year, and a candidate companion to the event books if a faster version keeps more of the
edge. Diversified count: 2 of 5, no improvement yet. Next (batch 55): speed, within the same engine, written as
variants: a 3-month count, a recency-weighted count, a weekly rebalance, and count-proportional weights. Chart
/mnt/project-files/research/sharpe-search/batch54-supply-count.png.

## Batch 55: faster supply-count books (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; diversified 3 of 5; variants of batch 54)

Batch 54's 6-month supply count is a real broad book (0.93 since 2020, profit factor above x1.0 every year, 39 names a
month) but slow: a position decided at a month end can hold a name for up to six months after its last filing, long
after the 20-session edge the event books live on. Four variants aimed at speed, same engine and sample as batch 54
(scripts/supply_speed_batch55.py; per-leg costs 10 bps + 5%/yr borrow on stocks, 3 bps on SPY; 10% volatility target;
gross cap 2; eligible $5 and $2m a day), all against SPY, each labelled "(variant)"; none replaces supply6_short
without an exam. Four trials, ledger 336 -> 340, bar 3.7960 (unrounded). Under 30 shorts a period (median) or under 252
sessions reads "not in data" and the trial counts. Each book's correlation with the batch 54 series is printed.

- supply3_short: any supply event in the last 63 sessions, monthly rebalance.
- supply_decay_short: score 3 x events in the last 21 sessions + 2 x events in sessions 22-63 + 1 x events in 64-126;
  short names with score >= 3 (one fresh event, or two older ones), monthly.
- supply6_weekly_short: batch 54's rule (>= 2 events in 126 sessions) rebalanced at every week's last session.
- supply6_weighted_short: batch 54's rule with short weights proportional to the count.

Expectations written first. The 3-month "any event" book sits between the event books and the 6-month count and
should score 0.9-1.2 gross of the extra turnover, but it rotates more names and the 10 bps a side may take back the
gain; the decay score is the most likely to keep the edge (it leans on the fresh events) and should beat 0.93 if the
information is mostly in the recent filing; the weekly rebalance adds about four times the trading for a few sessions
of speed and is expected to lose to costs; count weighting concentrates in serial issuers and should raise the Sharpe a
little and the drop as well. A variant over 1.0 with a drop better than -20% would be a candidate for an exam.

Batch 55 fingerprint: `304fdd4daf9d4139`

### Batch 55 result (batch runner, Dec 7 2026 4:44 AM ET; ledger 340; bar 3.7960; provenance 3050bbae15ba6cc0; diversified 3 of 5; variants of batch 54)

**Speed does not help the supply-count book; concentration does. Weighting the shorts by the count (serial issuers
get more weight) lifts it from 0.93 to 1.13 since 2020 with a monthly profit factor of 2.75 and a profit factor above
x1.0 in every year: "kept (variant)", the first kept diversified book. The recency-weighted score ties the plain
book (0.93), the weekly rebalance (0.74) and the 3-month any-event book (0.54) lose to turnover.** Reference
(batch 54 supply6_short, same engine): 0.93, 13.0%/yr, PF 2.43, drop -25%. Since 2020 to Nov 2026 (SPY: Sharpe 0.63,
14.3%/yr, monthly PF 1.89):

| Book (variant) | Shorts a period (median, range) | Corr with batch 54 | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.7960) | DSR | Regime robust | 2x / 3x costs (full Sharpe) | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| supply6_weighted_short (weights by count) | 39 (15-135) | 0.97 | 1.13 +/- 0.49 | 15.4% | 2.75 / 1.26 | x1.27, worst x1.03 (2020) | -25% | 3.33 | 0.73 | no (71%, stress 3/3) | 0.56 / 0.28 | kept (variant) |
| supply_decay_short (recency score >= 3) | 51 (22-150) | 0.92 | 0.93 +/- 0.46 | 13.0% | 2.36 / 1.22 | x1.23, worst x1.01 (2020) | -26% | 2.63 | 0.44 | no (57%) | 0.22 / -0.16 | close to goal (variant) |
| supply6_weekly_short (weekly rebalance) | 39 (13-143) | 0.95 | 0.74 +/- 0.43 | 10.7% | 2.09 / 1.18 | x1.20, worst x0.94 (2024) | -28% | 1.93 | 0.21 | no (57%) | 0.08 / -0.23 | below |
| supply3_short (any event in 63 sessions) | 85 (41-209) | 0.88 | 0.54 +/- 0.41 | 8.4% | 1.82 / 1.14 | x1.16, worst x0.89 (2020) | -31% | 1.58 | 0.11 | no (57%) | -0.12 / -0.51 | below |

Stretch line (Sharpe 2.0): none. Per-year profit factor, supply6_weighted_short: 2020 x1.03, 2021 x1.13, 2022 x1.35,
2023 x1.53, 2024 x1.20, 2025 x1.18, 2026 (to Nov) x1.47.

Reading against the expectations written first: the opposite of the speed hypothesis. The 3-month book was expected
at 0.9-1.2 and came in at 0.54; the weekly rebalance lost to costs as expected; the decay score was expected to beat
0.93 and tied it. The information in a supply count is therefore not mainly in the freshest filing (that part the
event books already take) but in the persistence: a name with three or four supply events in six months is a serial
issuer, and the count-weighted book, which leans on exactly those names, is the best of the family (alpha t 3.33,
still under the 3.80 bar; deflated Sharpe 0.73). It is 0.97 correlated with the plain book, so it is a reweighting,
not a new source; its -25% drop (2020-21) is unchanged. Against the goal: not an improvement on the best kept
(formd20_short 1.51) but the diversified track is improving (0.47 in batch 53, 0.93 in batch 54, 1.13 here).
Diversified count: 3 of 5. Next (batch 56): a second crowding source on the same engine: FINRA short-volume bursts
counted per name (the batch 42 signal as a slow book), alone and combined with the supply count, on the sample to Nov
2026. Chart /mnt/project-files/research/sharpe-search/batch55-supply-speed.png.

## Batch 56: FINRA short-selling bursts counted per name, alone and with the supply count (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; diversified 4 of 5)

Batches 54-55 settled that the SEC supply count is a broad monthly book whose edge sits in the serial issuers. The
second crowding source we hold is batch 42's FINRA dollar short-volume burst (an abnormal burst of short selling in a
name against its own norm, one entry per name per 40 sessions; its 20-session book is kept, parked for its squeeze
drop). This batch counts bursts the same way and asks whether the two sources add up. Script
scripts/crowding_batch56.py: fetch pulls the FINRA daily files 2025-07-01 to 2026-11-30 into the batch 42 store (same
parser, same pool); run rebuilds the burst events on the extended sample with batch 42's rule unchanged. Same engine
as batch 54 (per-leg costs 10 bps + 5%/yr borrow on stocks, 3 bps on SPY; 10% volatility target; gross cap 2; eligible
$5 and $2m a day; decided at the month's last session, held from the next), all against SPY, 126-session window:

- burst6_short: >= 2 bursts, equal weight.
- burst6_weighted_short: the same, weights proportional to the burst count.
- crowd_weighted_short: score = supply count + 2 x burst count; names with score >= 2, weights proportional to the
  score (the two sources together).
- crowd_both_short: names with >= 2 supply events and >= 1 burst, equal weight (the overlap).

Reported beside the results: burst events by year on the extended sample, the share of burst names that are also
supply names, and each book's correlation with batch 55's supply6_weighted_short (the reference line). Under 30 shorts
a month (median) or under 252 sessions reads "not in data" and the trial counts (the two burst-only books may hit
this: batch 42 found about 1,600 bursts in nine years, so two in six months is rare). Four trials, no blend, ledger
340 -> 344, bar 3.7989 (unrounded).

Expectations written first. Bursts are rarer and more event-like than filings (the batch 42 book earned its return in
the first weeks and the exam found no overlap with the SEC books beyond 12%), so the burst-only counts are expected
to read "not in data" or score below 0.8, with the squeeze drop of 2020-21 intact; the composite should land close to
the count-weighted supply book (1.13) with a correlation above 0.9, because the supply names dominate the score; the
overlap book holds the fewest names and is the one that could surprise either way (a burst in a serial issuer is the
strongest crowding reading we can make). A composite that clears 1.2 with a drop better than -20% would be a candidate
for an exam, not a pass. If nothing beats 1.13, the lesson is that the two crowding sources do not add, and batch 57
(the last of the five) looks at the drop itself: the 2020-21 squeeze is the one thing every supply book shares.

Batch 56 fingerprint: `1e0280d12d53797d`

### Batch 56 result (batch runner, Dec 7 2026 5:56 AM ET; ledger 344; bar 3.7989; provenance 2898ccfc6bebc5fa; diversified 4 of 5)

**The two crowding sources do add. The composite (supply count + 2 x burst count, weights by score) scores 1.25 since
2020 on 60 names a month with a monthly profit factor of 2.79: "kept", the best diversified book so far and the first
over 1.2, but its -29% drop fails the -20% guard and its alpha t (3.43) is under the 3.80 bar, so it is not a pass.
The overlap book (a serial issuer that is also being shorted in size) is the strongest reading of all, 1.34 with a
-17% drop, a profit factor of 3.05 and 8 of 10 regime windows positive, but it holds 4 names a month and reads "not in
data" by the rule written first; so do the two burst-only books (1.21, 4 names).** FINRA fetch: 357 daily files
2025-07-01 to 2026-11-30 (13 holidays missing), 681,438 pool rows; the store now holds 2,095 days 2017-12-29 to
2026-11-30 for 4,917 pool names. Bursts on the extended sample, batch 42's rule unchanged: 1,857 events in 644 names
(2018: 43, 2019: 199, 2020: 208, 2021: 181, 2022: 207, 2023: 255, 2024: 335, 2025: 373, 2026 to Nov: 56); 79% of burst
names also have a supply filing in the sample, and at a typical month end 16 names carry both a burst and two or
more supply events. Reference (batch 55 supply6_weighted_short): 1.13, 15.4%/yr, PF 2.75, drop -25%. Since 2020 to
Nov 2026 (SPY: Sharpe 0.63, 14.3%/yr, monthly PF 1.89):

| Book | Shorts a month (median, range) | Corr with reference | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.7989) | DSR | Regime robust | 2x / 3x costs (full Sharpe) | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| crowd_weighted_short (supply + 2 x bursts, by score) | 60 (23-174) | 0.94 | 1.25 +/- 0.51 | 16.8% | 2.79 / 1.28 | x1.30, worst x0.93 (2020) | -29% | 3.43 | 0.81 | no (71%, stress 3/3) | 0.65 / 0.38 | kept |
| crowd_both_short (>= 2 supply and >= 1 burst) | 4 (1-12) | 0.52 | 1.34 +/- 0.52 | 19.5% | 3.05 / 1.35 | x1.40, worst x1.02 (2025) | -17% | 3.53 | 0.93 | yes (80%, stress 3/3) | 1.06 / 0.97 | not in data (4 names) |
| burst6_short (>= 2 bursts, equal weight) | 4 (1-17) | 0.26 | 1.21 +/- 0.50 | 18.9% | 2.71 / 1.34 | x1.41, worst x0.81 (2020) | -31% | 2.39 | 0.69 | no (60%) | 0.79 / 0.71 | not in data (4 names) |
| burst6_weighted_short | 4 (1-17) | 0.26 | 1.21 +/- 0.50 | 18.9% | 2.71 / 1.34 | x1.41, worst x0.80 (2020) | -30% | 2.35 | 0.68 | no (60%) | 0.77 / 0.70 | not in data (4 names) |

Stretch line (Sharpe 2.0): none. Per-year profit factor, crowd_weighted_short: 2020 x0.93, 2021 x1.10, 2022 x1.45,
2023 x1.58, 2024 x1.30, 2025 x1.23, 2026 (to Nov) x1.53.

Reading against the expectations written first: the burst-only books did read "not in data" as expected, but at 1.21
rather than below 0.8, and the composite did not merely match the supply book: it beat it (1.25 against 1.13,
correlation 0.94) with more names (60 against 39), so the bursts carry information the filings do not, even held for
months. The overlap book was the one allowed to surprise and it did: the strongest, steadiest crowding reading in the
search (profit factor above x1.0 every year, drop -17%, 1x to 3x costs 1.15 to 0.97) on far too few names to be a
strategy at 2% a position, which is exactly why the 30-name rule exists. Its line is recorded as what it is: a
pointer, not evidence. Against the goal: the diversified track has now produced a kept book above 1.2 (0.47, 0.93,
1.13, 1.25), still short of the best kept clean book (formd20_short 1.51), and every book in it shares the 2020-21
squeeze drop. Diversified count: 4 of 5. Next and last of the five (batch 57): the drop. A market-wide squeeze
marker written in advance from outside the book (the pool's own breadth), applied as a stand-aside rule to
crowd_weighted_short, plus a wider overlap rule (>= 1 supply and >= 1 burst over 12 months) to see whether the overlap
reading survives on enough names. Chart /mnt/project-files/research/sharpe-search/batch56-crowding.png.

## Batch 57: the squeeze drop handled from outside the book, and the overlap on more names (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; diversified 5 of 5)

Every short-crowding book of batches 54-56 shares one drop, the Nov 2020 to Feb 2021 squeeze (-25% to -31%), which
is what keeps the best of them (crowd_weighted_short, 1.25, kept) from the pass tier. Batch 47 showed a guard written
on the book's own history cannot remove it. This batch tries a marker from outside the book, the pool's own tape, and
a wider overlap rule. Script scripts/squeeze_guard_batch57.py; base book = batch 56's crowd_weighted_short (score =
supply count + 2 x short-selling bursts over 126 sessions, names with score >= 2, short weights by score, long SPY;
same engine, costs and filters). Markers, read at each month's last session from the equal-weight return of every
eligible pool name: ew21 = trailing 21-session return; ew63x = trailing 63-session return minus SPY's. Four trials,
ledger 344 -> 348, bar 3.8017 (unrounded). Each result carries "(variant)" (the first two of crowd_weighted_short, the
last two of crowd_both_short); none replaces a base book without an exam. Under 30 shorts a month (median) or under 252
sessions reads "not in data" and the trial counts. The run prints at which month ends each marker fired.

- crowd_guard21_short: the base book, but flat (T-bills) for the coming month when ew21 > +10% at the rebalance.
- crowd_guard63_short: flat when ew63x > +15%.
- crowd_overlap12_short: names with >= 1 supply event and >= 1 burst over 252 sessions, equal weight (batch 56's
  overlap, which held 4 names on a 6-month window with one event each required twice, widened).
- crowd_overlap12_weighted_short: the same names, weights by score.

Expectations written first. A broad small-cap melt-up is what a squeeze looks like from outside, so ew21 > 10% should
fire at a handful of month ends (late 2020, early 2021, perhaps one or two others) and cut the worst drop toward -20%
at the cost of a few points of return; a marker that fires at more than a tenth of month ends is a timing rule, not a
guard, and its result is read that way. ew63x is slower and should fire later and less. The 12-month overlap should
hold 15-40 names; if it reaches 30 it is a real test of the strongest crowding reading (batch 56: 1.34 on 4 names) and
the expectation is 1.0-1.3 with a drop near -20%; under 30 it reads "not in data" again. A guarded book that keeps the
Sharpe above 1.2 with a drop better than -20% and clears the profit-factor rule would be a candidate for an exam, not
a pass (alpha t must also clear 3.80). This is the fifth diversified batch: whatever it shows, the next post gives
Toluwani the plain reading of the five against the best kept clean book (formd20_short 1.51).

Batch 57 fingerprint: `fa1ce7d33639c0d2`

### Batch 57 result (batch runner, Dec 7 2026 7:31 AM ET; ledger 348; bar 3.8017; provenance de47d4543eab4e46; diversified 5 of 5; variants)

**The slow marker worked exactly where it was aimed and nowhere else: standing aside when the pool had beaten SPY by
more than 15% over 63 sessions fired at two month ends in 130 (Dec 31 2020 and Jan 29 2021) and turned the crowding
book from 1.25 with a -29% drop into 1.49 with a -16% drop, monthly profit factor 3.64, alpha t 4.06 above the 3.80
bar, 6 of 7 regime windows positive, profit-factor rule met; deflated Sharpe 0.92 is under 0.95, so it is "kept
(variant)", not a pass. Read it with its flaw stated first: the marker was written knowing the drop was the 2020-21
squeeze, and it fired only there, so on this sample it is a rule that removes one known episode; it earns an exam and
a forward record, not belief.** The fast marker (pool up 10% in 21 sessions) fired at five month ends (Jan 2019, Apr
2020, Nov 2020, Jan 2023, Dec 2023), caught the squeeze a month late and missed its worst part, and lowered the Sharpe
(1.16, drop unchanged). The 12-month overlap (one supply event and one burst) holds 14 names a month: "not in data"
again, with 1.02 equal weight and 1.14 weighted and a -33% drop. Reference: crowd_weighted_short 1.25, 16.8%/yr,
PF 2.79, drop -29%; crowd_both_short 1.34 (4 names). Since 2020 to Nov 2026 (SPY: Sharpe 0.63, 14.3%/yr, PF 1.89):

| Book (variant) | Shorts a month (median, range) | Stood aside | Corr with base | Recent WF Sharpe (+/- SE) | %/yr | PF monthly / daily | Per-year PF mean, worst | 2020-on max dd | Alpha t (bar 3.8017) | DSR | Regime robust | 2x / 3x costs (full Sharpe) | Tier v3.3 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| crowd_guard63_short (flat when pool - SPY > 15% over 63 sessions) | 58 (23-174) | 2 of 130 (2020-12-31, 2021-01-29) | 0.98 | 1.49 +/- 0.55 | 19.8% | 3.64 / 1.33 | x1.36, worst x0.93 (2020) | -16% | 4.06 | 0.92 | yes (86%, stress 3/3) | 0.81 / 0.54 | kept (variant) |
| crowd_guard21_short (flat when pool up > 10% in 21 sessions) | 61 (23-174) | 5 of 130 | 0.98 | 1.16 +/- 0.49 | 15.8% | 2.71 / 1.27 | x1.29, worst x0.99 (2020) | -30% | 3.21 | 0.76 | no (71%) | 0.60 / 0.34 | kept (variant) |
| crowd_overlap12_weighted_short (>= 1 supply and >= 1 burst, 252 sessions) | 14 (3-41) | | 0.69 | 1.14 +/- 0.49 | 15.7% | 2.59 / 1.27 | x1.31, worst x0.78 (2020) | -33% | 2.36 | 0.66 | no (33%) | 0.67 / 0.55 | not in data (14 names) |
| crowd_overlap12_short (equal weight) | 14 (3-41) | | 0.62 | 1.02 +/- 0.47 | 14.0% | 2.40 / 1.23 | x1.27, worst x0.76 (2020) | -34% | 2.03 | 0.51 | no (33%) | 0.52 / 0.38 | not in data (14 names) |

Stretch line (Sharpe 2.0): none. Per-year profit factor, crowd_guard63_short: 2020 x0.93, 2021 x1.47, 2022 x1.45,
2023 x1.58, 2024 x1.30, 2025 x1.23, 2026 (to Nov) x1.53 (identical to the base from 2022 on: the guard never fired
again). Chart /mnt/project-files/research/sharpe-search/batch57-squeeze-guard.png.

Reading against the expectations written first: the slow marker was expected to fire later and less than the fast one
and to cut the drop toward -20%; it fired at two month ends and cut it to -16%, better than expected, with the whole
gain coming from being flat in January and February 2021. The fast marker was expected to be the useful one and was
not: a 21-session melt-up is too common (five firings, three of them outside any squeeze) and too late. The overlap
widened to 12 months reached 14 names, not 30: the strongest crowding reading stays too narrow to be a strategy on
this pool. The honest status of crowd_guard63_short: every number clears the pass rule except the deflated Sharpe
(0.92 at 348 trials), and the rule that produced it was chosen with the one bad episode in view, which the deflated
Sharpe does not know about; a guard that fires twice in eleven years cannot be judged on its back-test, only on
whether it ever fires again for a reason. It goes to an exam (halves by name, costs, regimes, the marker's threshold
and window neighbours reported for fragility, overlap with formd20_short and unreg_sale20_short) and onto the paper
track as a candidate; it replaces nothing.

### The five diversified batches, read plainly (Dec 7 2026; Toluwani's ask of 2:37 AM ET)

Best book per batch since 2020, in order: 53 factor ranks 0.47 (all below), 54 supply count 0.93 (close to goal),
55 count-weighted 1.13 (kept), 56 plus short-selling bursts 1.25 (kept), 57 plus the squeeze stand-aside 1.49 (kept
variant). Against the best kept clean book, formd20_short 1.51 (pre-registered pass, holdout held up): level, not
beaten; against the best hindsight mix, blend_v32 1.94: not close. What the track did produce: a broad book (58 names
a month, 2% in no single name) whose signal is real across three independent tests (supply filings, FINRA short
selling, and their composite each beat the filings alone), whose only failure is the 2020-21 squeeze, and which is
0.3 correlated with formd20_short in time (different holding periods), so it is a companion to the event books rather
than a rival. What it did not produce: a pass, or a guard that can be trusted on back-test evidence. Direction for the
next batches: the exam of crowd_guard63_short and its paper record first (report only, no trial); then one hindsight
mix trial (formd20_short + crowd_guard63_short + the v25a parts) so the combination is on the ledger with its label;
then back to new data for the pass itself, since the shared squeeze risk means more crowding books will not get there
on their own.

## Exam of crowd_guard63_short (registered Dec 7 2026 before any number is read; report only, 0 trials)

Batch 57's lead goes through the protocol's own-exam steps (scripts/exam_crowd_guard63.py), same sample, pool, rules
and costs as batch 57; the rebuilt series must match the stored one (correlation >= 0.999) or every step is void.
Marks, written first: (1) halves by ticker hash, each half 2020-on Sharpe >= 0.60 and alpha t >= 1.5; (2) 3x costs
Sharpe >= 1.0 with positive excess; (3) deflated Sharpe >= 0.95 at the ledger count when it runs (348 or more; batch 57
read 0.92, so this step is expected to fail and the exam with it, which is the honest result); (4) the every-regime
rule; (5) marker fragility: the book rebuilt at each of nine neighbours of the marker (threshold 10/15/20%, window
42/63/84 sessions), every neighbour must keep Sharpe >= 1.0 and drop >= -25%; reported, never selected, the registered
marker does not change whatever this shows; (6) overlap: correlation since 2020 with formd20_short, unreg_sale20_short
and late_filer20_short each <= 0.70, plus what the unguarded base lost in the months the marker was flat; (7) 2020-on
drop >= -20%, return by year, worst 63-session window; (8) 2020-on Sharpe above RSP's when RSP is in data. Verdict:
"exam passed" only if every step with data passes; the tier stays "kept (variant)" either way, and the forward paper
record is the exam that counts for a rule that fired twice in eleven years. Queued on the runner at ledger 348.

Exam crowd guard63 fingerprint: `6d44f014236c3472`

### Exam of crowd_guard63_short: result (batch runner, Dec 7 2026 8:45 AM ET; report only, 0 trials; ledger 348)

**Not passed: 4 of 7 steps with data pass (halves, regimes, overlap, drop), 3 fail (costs, deflated Sharpe, marker
fragility). Tier stays "kept (variant)".** Rebuild: 2,661 sessions, correlation 1.000, max difference 0.0, marker
fired 2020-12-31 and 2021-01-29 as stored.

| Step | Mark | Result | Pass |
|---|---|---|---|
| 1 halves (by ticker hash) | each half 2020-on Sharpe >= 0.60, alpha t >= 1.5 | A 1.48 (alpha t 4.12, 28 names a month), B 1.21 (2.90) | yes |
| 2 costs | 3x Sharpe >= 1.0, excess > 0 | 1x 1.08, 2x 0.81, 3x 0.54 (excess +5.7%/yr); Sharpe halves at 3.0x, excess zero at 5.1x | no |
| 3 deflated Sharpe at 348 | >= 0.95 | 0.917 | no |
| 4 regimes | every-regime rule | 86% of windows positive, stress 3/3, down beta 0.01 | yes |
| 5 marker fragility | all 9 neighbours Sharpe >= 1.0 and drop >= -25% | see grid: two neighbours never fire (1.25, -29%), range 1.25 to 1.61 | no |
| 6 overlap | corr with each event book <= 0.70 | formd20_short 0.45, unreg_sale20_short 0.68, late_filer20_short 0.43; base 0.97 | yes |
| 7 drop | 2020-on >= -20% | -16.3% (trough 2021-03-01); worst 63 sessions 2020-03-19 to 06-17, -11.6% | yes |
| 8 equal weight | above RSP | RSP not in data | n/a |

Marker grid (window in sessions, threshold of pool-minus-SPY return; firings at month ends; 2020-on Sharpe; drop):

| | 10% | 15% (registered at 63) | 20% |
|---|---|---|---|
| 42 sessions | 2 (Nov, Dec 2020); 1.38; -24% | 0; 1.25; -29% | 0; 1.25; -29% |
| 63 sessions | 4 (Nov 2020 to Feb 2021); 1.61; -16% | 2 (Dec 2020, Jan 2021); 1.49; -16% | 1 (Jan 2021); 1.32; -25% |
| 84 sessions | 6 (Jul 2020, Nov 2020 to Mar 2021); 1.42; -19% | 3 (Dec 2020 to Feb 2021); 1.56; -16% | 2 (Jan, Feb 2021); 1.34; -25% |

The two flat months avoided base losses of -11.0% (Jan 2021, SPY -1.1%) and -3.2% (Feb 2021, SPY +2.7%). Returns by
year: 2020 -5.4%, 2021 +26.3%, 2022 +25.5%, 2023 +35.3%, 2024 +17.4%, 2025 +14.0%, 2026 to Nov +27.7%.

Reading. The signal survives the honest tests (both halves, every regime, low overlap with the event books), and the
guard's effect is real in the sense that it did avoid the two worst months; but every neighbouring setting that would
also have been a reasonable rule gives a different answer, from never firing to 1.61, and nothing fires after Feb
2021, so the back-test cannot say which of them is the rule. That, with costs (the book pays about 2.6%/yr in trading
at 1x and dies at 5x) and the deflated Sharpe, is why it stays kept. What the family has earned: the unguarded
crowd_weighted_short (1.25, -29%) and this guarded version both go onto the forward paper record when paper_track can
carry a monthly book with FINRA input (design step, not yet built), and one labelled hindsight mix trial with the event
books follows so the combination is on the ledger. Fewer names at 2% would not fix the costs: it is the monthly
rotation, not the position size. Files research/books/exam_crowd_guard63.json, exam_crowd_guard63_*.csv.

## Batch 58: one labelled hindsight mix, the event books with the crowding book (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; HINDSIGHT)

So the combination is on the ledger with its label: blend_v58 = blend_v32's parts (SPY, tlt_month_end, rebal_flow_ls,
late_filer20_short, unreg_sale20_short, formd20_short) + crowd_guard63_short (batch 57, kept (variant), exam not
passed), under batch 3's blend rule (inverse-volatility weights at month ends from trailing data only, 10% target
volatility, gross cap, 5 bps on the weight moved). Every part was chosen after its own result, so the mix is HINDSIGHT
and can never be a clean pass. Script scripts/mix_batch58.py: the event legs are rebuilt on the extended sample as the
holdout exam did and checked against their stored series (correlation >= 0.95 or the run stops), the ETF legs on
research/etf26, the crowding leg is batch 57's stored series; blend_v32 is rebuilt on the same sample as the reference
line (rule unchanged, no trial). The run prints the parts' correlation matrix since 2020. One trial, ledger 348 -> 349,
bar 3.8025 (unrounded).

Expectations written first: blend_v32 on the sample to Nov 2026 should read near its search value (1.94 to 2025-06;
the holdout months were strong for its parts, so 1.9-2.1); adding a 0.3-0.5 correlated leg with Sharpe 1.49 should
lift the mix by 0.1-0.3 and leave the drop near -15%; the stretch line (2.0) may be crossed, and if it is, it is
crossed by a hindsight mix of a hindsight mix, which the label says. Nothing is selected from this result.

Batch 58 fingerprint: `761e40e866478c85`

### Batch 52 queued (Dec 7 2026 10:40 AM ET)

The 1-second download finished (DONE, $58.15 for 2020-01-02 to 2025-06-30 plus the trades sample; the exam-period
download cost $13.94; $72.09 of the $125 credit in all). The search folder holds 3,168 window files through 2026-03-31;
the exam folder starts at 2026-04-01. No file has been read by any strategy code. Only the ledger count changes: batch 52
is registered again at 349 -> 353, bar 3.8053; rules, windows and fills are unchanged.

Batch 52 fingerprint: `4368d4fa6bfd32c7`

### Batch 52 result (runner, Dec 7 2026 10:43 AM ET; ledger 353, bar 3.8053; NQ 1-second windows 2020-01-02 to 2026-03-31, 1,611 sessions, 3,168 windows; asset futures, scalp)

Nothing kept. All four are below.

| book | Sharpe (2020 on) | before costs | return/yr | PF monthly | worst drop | NQ pts/contract gross / net | trades | win | avg hold | beats random | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| scalp_open_drive | -0.80 (±0.46) | 0.58 | -0.3% | 0.95 | -8.8% | +0.69 / -1.31 | 579 | 44% | 59 s | 98% | below |
| scalp_vol_burst | -4.24 (±1.27) | 0.12 | -17.6% | 0.08 | -71.5% | +0.04 / -1.96 | 2,645 | 39% | 67 s | 98% | below |
| scalp_trend_pullback | -6.84 (±1.98) | -0.28 | -51.6% | 0.02 | -99.0% | 0.00 / -2.00 | 8,008 | 38% | 116 s | 81% | below |
| scalp_failed_break | -8.00 (±2.30) | -0.69 | -49.0% | 0.02 | -98.5% | -0.14 / -2.14 | 7,120 | 40% | 74 s | 73% | below |

"Beats random" = share of 200 random-entry runs (same windows and counts, random second and side, same stop, target and
hold) whose Sharpe the book beats; the bar is 95%. Every book is a scalp by the Lab's rule (average hold under 5 minutes).

Spread check (trades sample, 48 windows, 1.03 million opposite-side print pairs within a second): median gap 0.25 points
(one tick), 90th percentile 0.75, 56% exactly one tick. So the real cost of a market-order round trip is about one tick of
spread plus fees, roughly 0.5 points (an estimate: fees not itemised), against the 2 points the protocol charges.

Reading:
- **Opening push is the only rule with an edge before costs.** +0.69 points a trade, Sharpe 0.58 gross, better entries
  than 98% of random runs. At the 2-point cost it loses (-0.80). At the measured ~0.5 points it would keep about +0.2
  points a trade, roughly a 0.2 to 0.3 Sharpe by a straight-line estimate: still nowhere near the 1.2 goal, and that cost
  is not the protocol's (changing it needs a before-and-after back-test and Toluwani's yes). One trade a day, 93 a year.
- **The volume burst entries are also better than random (98%) but earn nothing before costs** (+0.04 points a trade):
  the timing has information, the payoff after a 1-minute hold does not.
- **Trend-day pullback and failed break lose before costs** and are barely better than random entries. Closed.
- What the second-level data showed: with 1-minute bars these tests could not have been run honestly; with it, the
  answer is that scalps on NQ at these sizes are a cost problem first. Costs are 2 points against moves of 0 to 0.7.

Against the goals: no contribution; ledger 353. Futures exam (2026-04-01 on) stays sealed.

### Batch 58 result (runner, Dec 7 2026 9:54 AM ET; ledger 349, row committed by the runner; sample to 2026-11-30)

Every rebuilt part matched its stored series (correlations 0.995 to 1.0). Walk-forward since 2020, SPY-hedged mixes,
costs on; SE in brackets; bar 3.8025 at 348 trials.

| mix | Sharpe 2020-on | %/yr vs SPY 14.3% | PF monthly vs SPY 1.89 | PF daily | worst drop | alpha t | DSR | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| blend_v32 (reference, no trial) | 1.92 (0.64) | 21.9% | 5.47 | 1.46 | -14.1% | 5.45 | 0.99998 | robust 14/14, stress 3/3, down beta 0.04 | passes (hindsight; reference) |
| blend_v58 = v32 parts + crowd_guard63_short | 2.03 (0.67) | 23.8% | 5.70 | 1.48 | -15.5% | 5.65 | 0.99998 | robust, down beta 0.03 | passes (HINDSIGHT) |

Per-year PF (blend_v58): 2020 1.05, 2021 1.26, 2022 1.49, 2023 1.71, 2024 2.00, 2025 1.64, 2026 1.51 (mean 1.52, every
year above 1.0). blend_v32: 1.10, 1.20, 1.41, 1.66, 2.13, 1.73, 1.41. Crash drops: covid -6.0%, 2022 -4.8% (v58).

Stretch line (2.0): blend_v58 2.03 is the first result on it; blend_v32 1.92 (near). Both labels stand: the mix is
hindsight (every part picked after its result, and the added part's exam did not pass), so this is not a pass at the
stretch goal, and nothing is selected from it. The lift over v32 (+0.11 Sharpe, +1.9%/yr, drop 1.4 points worse) sits
inside one standard error.

Part correlations since 2020 (daily): crowd_guard63_short with unreg_sale20_short 0.71, formd20_short 0.48,
late_filer20_short 0.41; the ETF legs near zero with everything. So the crowding book is partly the same bet as the
share-sale short (both catch serial issuers), which is why the gain is small; its diversification value is lower than
batch 57's 0.3 correlation with formd20_short alone suggested.

Expectation check: v32 on the longer sample 1.92 (written 1.9-2.1, met); lift 0.11 (written 0.1-0.3, at the low end);
drop -15.5% (written near -15%, met); stretch crossed by a hindsight mix of a hindsight mix (written as possible).

Lab note: the Lab read the result's `hindsight: true` flag as absent (it accepted only a sentence) and graded blend_v58
and blend_v32 "proven"; fixed the same morning in abg/research_bot/lab.py (a bare true or a tier text "(hindsight" now
labels the result hindsight). The grade on the runner-results branch predates the fix.

Not done, by rule: no weights changed, no holdout look (the parts' holdout is spent), no paper tracking of blend_v58
until the crowding book has a nightly FINRA input (design pending).

## Batch 59: SEC staff comment letters (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; new data)

Back to new data for the pass itself. The SEC's Division of Corporation Finance reviews filings and sends comment
letters; EDGAR publishes the staff letters (form type UPLOAD) and the company's answers (CORRESP) together, no earlier
than 20 business days after a review closes, so the form.idx filing date is the first day the market could read them.
The review is private until then; the release is the news. Nothing on the server has read these rows before.

Rules, fixed first (scripts/sec_comment_batch59.py; fetch writes research/sec_index_comment, UPLOAD and CORRESP rows
2015 to the current quarter for pool CIKs only; events are one row per company per release day):
- cl20_short: short 20 sessions after a release day, at most one release per company per 90 days (one review's letters
  are posted in a burst). Batch 22 engine: 2% an event, short gross cap 50%, SPY hedge, 5% borrow, 10 bps a side.
- cl20_long: the same release days, long 20 sessions. Registered so that a sign surprise is a trial, not a free look.
- cl_heavy20_short: short 20 sessions after a release day when the company has had 4 or more release days in the
  trailing 126 sessions, this one included (a long or repeated review), one per company per 90 days.
- cl_count12_short: batch 54's monthly book: at each month end every eligible name (price >= $5, 63-day median dollar
  volume >= $2m) with 3 or more release days in the trailing 252 sessions, equal-weight short, SPY long, 10% vol target,
  gross cap 2, 10 bps + 5%/yr borrow on stocks, 3 bps on SPY.
Scoring v3.3 with the per-year PF line and the 2.0 stretch flag; an event book under 200 events used or a count book
under a 30-name median reads "not in data" and its trial counts. Sample: wide_clean26 to 2026-11-30 (v3.4). No blend,
no hindsight. Four trials, ledger 353 -> 357, bar 3.8081 (unrounded).

Expectations written first: the published studies on comment letters find a small negative drift after release,
concentrated in letters about revenue recognition and restatement risk, which form.idx cannot tell apart; most pool
companies get routine reviews. So cl20_short should read between 0 and 0.5, cl20_long the mirror, cl_heavy20_short
0.3 to 0.9 if repeated reviews mark trouble, cl_count12_short 0.2 to 0.8 with a broad book. Anything at or above 1.0
on the clean count book would be the first new family in this track since the Form D short and gets an exam next;
all below 0.5 closes the family.

Batch 59 fingerprint: `d8a9fdf373dc3ac1`

## Batch 60: second round of NQ scalps, bigger moves (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, holding style scalp)

Toluwani asked to keep testing scalp strategies. Batch 52 showed NQ scalps are a cost problem first: the 2-point round
trip the protocol charges is large against moves of 0 to 0.7 points, and only the opening push had an edge before
costs (+0.69 points a trade). This round asks one question: do scalps that wait for bigger moves, with stops and
targets of roughly 10 to 60 points, clear the same 2-point cost? Everything else is batch 52's, unchanged: the same
1-second NQ windows (09:30-11:30 and 15:00-16:00 New York, 2020-01-02 to 2026-03-31), fill rules, 4x notional, cost 1
point a side with 2x/3x stress, scalp extras (300 trades and beat 95% of 200 random-entry runs), and the sealed exam
from 2026-04-01. The cost is not changed to the measured ~0.5 points: that is a rule change and needs a before-and-after
back-test and Toluwani's yes.

Rules, fixed first (scripts/fut_scalp_batch60.py, engine imported from scripts/fut_scalp_batch52.py):
- scalp_open_drive_big: LABELLED VARIANT of batch 52's scalp_open_drive, picked after its gross edge was seen, so it is
  counted as its own trial. At 09:31:00, if the first minute moved 0.15% or more, follow it. Stop 0.12%, target 0.25%,
  hold limit 5 minutes, one trade a day.
- scalp_pm_drive: the same shape on the last hour: at 15:01:00, if 15:00's minute moved 0.06% or more, follow it. Stop
  0.08%, target 0.16%, 5 minutes, one a day.
- scalp_ten_jump: the 10:00 release second, every day: if price moved 0.06% or more from 09:59:59 to 10:00:30, follow
  it. Stop 0.08%, target 0.16%, 5 minutes, one a day. (The calendar file has no release times, so the move itself
  picks the days.)
- scalp_squeeze_break: from 10:00 (am) and 15:30 (pm): when the last 10 minutes' range is at most 0.6x the average of
  the two 10-minute ranges before, and price closes a tick beyond that 10-minute high (long) or low (short), follow it.
  Stop at the other side of the range, clipped to 0.05%-0.15%; target 2x the stop; 5 minutes; cooldown 5 minutes, at
  most 2 a window. Random runs for this book use a 0.10% stop and 0.20% target.

Four trials, ledger 357 -> 361, bar 3.8108 (unrounded 3.81082). Queued after batch 59 (353 -> 357).

Expectations written first: bigger targets need fewer moves to pay the cost, but follow-through after a big first
minute is not known to be stronger than after a small one. scalp_open_drive_big between -0.5 and 0.5 (it is the
best-placed, at about 0.6-1.2 points of cost per 20-50 points at stake); scalp_pm_drive and scalp_ten_jump between -1.0
and 0.3; scalp_squeeze_break between -1.5 and 0.3. Anything kept would be a first; all below means NQ scalps at the
protocol's cost are closed at both small and large sizes, and the only open scalp question is the cost rule itself.

Batch 60 fingerprint: `132cb9463a1fbaaf`

## Batch 61: how often should the day bot check? (registered Dec 7 2026 before any number is read; protocol v3.3)

Toluwani asked (Dec 7) whether the live day-trade rule should check more often than every 30 minutes, given how fast
markets move. The live rule is batch 29's noise_lev_long (noise band on SPY and QQQ 5-minute bars, traded through UPRO
and TQQQ, checks at 10:00, 10:30, ..., 15:30, fill at the next bar's open, flat at the close). This batch changes only
the check frequency; everything else is batch 29's code. Two counted trials, ledger 361 -> 363, bar 3.8122 (alpha t vs
SPY and DSR >= 0.95). A pass does not change the live bot: that needs a before/after and his yes.

- noise_lev_long_15m: checks every 15 minutes, 10:00 to 15:30 (23 a day).
- noise_lev_long_5m: checks every 5 minutes, 10:00 to 15:30 (67 a day).
- Reference (not a trial): the live 30-minute rule, re-scored on the same data and costs.

Data: the server's 5-minute SIP bars, 2016-01-04 to 2025-06-30, scored from 2016-07-01. Costs per side (provisional,
the 3x ETF quote measurement is not final): TQQQ 1.5 bps (measured median 0.95 for 2020-23, but 1.5-1.8 in 2022-23),
UPRO 2.5 bps (not yet measured; batch 29's assumption), plus 0.2 bps fees; 2x and 3x stress, and every book also at
batch 29's assumed costs (report only). Report only: trades a year, average hold, both halves (2016-07 to 2020-12 and
2021 to 2025-06), years, regimes. Labelled a variant of the batch 27/29 family. Expectations written first: faster
checks enter breakouts sooner but also trade more and get shaken out by noise more often; the cost per extra trade
decides it, so a faster version must beat the 30-minute reference after costs in both halves to count as better.
The synthetic check shows the 30-minute list reproduces batch 29's numbers exactly.

Batch 61 fingerprint: `6c6b8ef463cfeed1`

### Batch 61 result (batch runner, Dec 7 2026 11:43 AM ET; ledger 363; provenance 1625902bb09ef116)

**Checking more often does not help; the live 30-minute rule stays best.** Costs used: UPRO 2.7, TQQQ 1.7 bps a side.

| Checks | Role | Sharpe since 2020 | Since 2016 | Before costs | %/yr since 2020 | Monthly PF | Worst drop since 2020 | Trades a year | Avg hold | Halves (16-20 / 21-25) | 2x / 3x costs | Tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 30 min | live rule, reference | 1.26 | 0.92 | 1.44 | 12.0% | 4.32 | -5.9% | 225 | 125 min | 0.27 / 1.51 | 0.40 / -0.12 | kept |
| 15 min | trial | 1.20 | 0.82 | 1.47 | 11.5% | 4.25 | -5.9% | 285 | 99 min | 0.12 / 1.49 | 0.17 / -0.47 | kept |
| 5 min | trial | 0.70 | 0.26 | 1.25 | 8.0% | 2.88 | -7.1% | 456 | 62 min | -0.52 / 0.93 | -0.72 / -1.65 | below |

SPY since 2020: Sharpe 0.61, 14.4%/yr, monthly PF 1.80. None clears the alpha-t bar (30 min 2.46, 15 min 2.20, 5 min
0.20 vs 3.81). Regimes: 30 min robust (6 of 7 windows positive, 2 of 3 stress), 15 and 5 min not. What it settles:
faster checks catch breakouts a little earlier (15 min is slightly better before costs, 1.47 vs 1.44) but get shaken
out by noise more often, so they trade more and hold shorter; after costs every faster version is worse, and the
5-minute version loses most of the edge. No change to the live bot. Chart
/mnt/project-files/research/intraday/batch61-check-frequency.png.

Batch 61 note (Dec 7, report only, no new trial): the final 3x ETF spread table puts UPRO at 1.06 and TQQQ at 0.83 bps a
side (median at fill times, 2020-2025), so with 0.2 bps fees the measured cost is about 0.54x what batch 61 charged.
Interpolating each book between its before-cost and 1x Sharpe since 2016 gives 30 min 1.16, 15 min 1.12, 5 min 0.72:
the order and the conclusion are unchanged (30 minutes stays best), and the live rule's cost cushion is about twice
what batch 61 showed.

### Batch 60 result (runner, Dec 7 2026 11:12 AM ET; ledger 361, bar 3.8108; NQ 1-second windows 2020-01-02 to 2026-03-31, 1,611 sessions; asset futures, scalp)

Nothing kept. All four are below.

| book | Sharpe (2020 on) | before costs | return/yr | PF monthly | worst drop | NQ pts/contract gross / net | trades | win | avg hold | beats random | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| scalp_open_drive_big | -0.68 (±0.44) | -0.05 | -0.3% | 0.97 | -9.9% | -0.33 / -2.33 | 293 | 36% | 2.1 min | 58% | below |
| scalp_pm_drive | -0.71 (±0.45) | 0.43 | +0.5% | 1.15 | -13.3% | +0.93 / -1.07 | 368 | 40% | 2.6 min | 92.5% | below |
| scalp_ten_jump | -1.45 (±0.57) | -0.16 | -3.3% | 0.58 | -20.7% | -0.41 / -2.41 | 599 | 34% | 1.7 min | 52% | below |
| scalp_squeeze_break | -3.38 (±1.04) | -0.73 | -31.9% | 0.06 | -90.9% | -0.69 / -2.69 | 3,703 | 41% | 4.2 min | 58.5% | below |

SPY over the same days: Sharpe 0.59, 13.6%/yr, PF monthly 1.81. Correlations with SPY and noise_ref all within ±0.07.

Expectation check: open_drive_big -0.68 (written -0.5 to 0.5, missed low); pm_drive -0.71 and ten_jump -1.45 (written
-1.0 to 0.3; pm met, ten_jump missed low); squeeze -3.38 (written -1.5 to 0.3, missed low).

Reading:
- **Waiting for a bigger opening push made it worse, not better.** Batch 52's opening push caught +0.69 points a trade
  after a 0.10% first minute; after a 0.15% first minute the next five minutes give back -0.33 points on average and
  the entries are no better than random (58%). The small opening edge does not grow with the size of the push.
- **The last-hour push is the best scalp yet before costs** (+0.93 points a trade, gross Sharpe 0.43, entries better
  than 92.5% of random runs, under the 95% bar), and it was positive every year from 2022 (PF monthly 3.8, 1.8, 5.2,
  2.4) after losing in 2020-21. It still loses after the 2-point cost (-0.71). At the measured ~0.5 points it would
  keep roughly +0.4 points a trade on about 60 trades a year: a straight-line estimate, not a test, and far from 1.2.
- **The 10:00 jump and the quiet-then-break rule have no edge before costs**; squeeze breaks mostly run out of time
  (2,491 of 3,703 exits on the 5-minute limit). Closed.
- Across both rounds (eight scalp rules) the largest average move caught is under 1 point against a 2-point cost.

Against the goals: no contribution; ledger 361. Futures exam (2026-04-01 on) stays sealed. Two scalp rounds with no
improvement (Toluwani asked to be told after about five).

## Batch 64: third round of NQ scalps, closing flow and opening range (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, holding style scalp)

Toluwani asked to keep testing scalps. Rounds 1 and 2 (batches 52, 60; eight rules) found no NQ scalp that clears the
2-point round trip; the only edges before costs came at fixed clock moments (the opening minute, +0.69 points a trade;
the 15:00 minute, +0.93). This round tests two more clock moments with a known reason for order flow. Everything else
is batch 52's, unchanged: 1-second NQ windows 2020-01-02 to 2026-03-31, fills, 4x notional, 1 point a side with 2x/3x
stress, scalp extras (300 trades, beat 95% of 200 random-entry runs), sealed exam from 2026-04-01. No rule change; the
cost stays at 2 points.

Rules, fixed first (scripts/fut_scalp_batch64.py, engine imported from scripts/fut_scalp_batch52.py):
- scalp_moc_flow: 15:50 is when the closing-auction imbalances are published. If NQ moved 0.04% or more from 15:49:50
  to 15:50:09, follow it. Stop 0.08%, target 0.16%, hold limit 4 minutes, one a day.
- scalp_or15_break: the first second after 09:45 that closes a tick beyond the 09:30-09:44 range: follow it. Stop at
  the range's midpoint, clipped to 0.08%-0.20%; target 2x the stop; 5 minutes; one a day. (Not the closed ORB book,
  which held to the close; this is a 5-minute scalp.) Random runs use a fixed 0.12% stop and 0.24% target.

Two trials, ledger 363 -> 365, bar 3.8135 (unrounded 3.81355).

Expectations written first: scalp_moc_flow between -1.0 and 0.5 (the imbalance is known to move single stocks; how
much reaches NQ in 4 minutes is not); scalp_or15_break between -1.0 and 0.3 (range breaks were below on minute bars
held longer). If both are below, the scalp search has run three rounds (ten rules) without one clearing costs, and
the next step proposed to Toluwani is the cost question (a report-only before-and-after at the measured spread) rather
than more rules.

Batch 64 fingerprint: `07974463798fb50b`

### Batch 59 result (runner, Dec 7 2026 11:08 AM ET; ledger 357, row by the runner; sample to 2026-11-30; bar 3.8081)

Fetch: 70,023 UPLOAD/CORRESP rows for pool CIKs 2015-2026Q4 (cached under research/sec_index_comment); 62,965
release days, 4,134 names; 20,019 releases after the 90-day rule (1,300-2,400 a year), 8,719 heavy-review releases.
Event books used about half the releases (the rest fail the price/volume filters); 2,310 eligible names a month for the
count book, which held a median 491 names.

| book | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly vs SPY 1.89 | PF by year 2020-26 | worst drop | alpha t | DSR | regimes | costs | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| cl20_short | 0.93 (0.46) | 11.1% | 2.78 | 0.93 1.13 1.22 1.30 1.42 1.31 1.61 | -25% | 1.95 | 0.36 | 4/7, not robust | halves at 2.3x | close to goal |
| cl20_long | -1.77 (0.61) | -11.9% | 0.31 | all under 1 | -62% | -4.87 | 0.00 | 0/7 | n/a | below |
| cl_heavy20_short | 0.42 (0.40) | 7.2% | 1.78 | 0.77 1.05 1.16 1.53 1.12 1.22 1.45 | -40% | -0.91 | 0.00 | not robust | negative at 1x full sample | below |
| cl_count12_short | 0.29 (0.39) | 5.5% | 1.54 | 0.90 1.12 1.17 1.16 1.17 1.10 1.09 | -32% | 0.02 | 0.00 | not robust | negative at 1x full sample | below |

Full sample (2016-07 on): cl20_short 0.54, cl_heavy20_short -0.32 (a drop past -100% of starting capital before 2020,
i.e. the book blew up in 2016-19), cl_count12_short -0.13. Stretch line: nothing at or above 1.8.

Reading: a public comment-letter release carries a small negative drift (the long side loses -1.8 Sharpe after costs and
the hedge; the short side keeps 0.9 since 2020, 0.5 over the whole sample), but it is a 2020-on effect with a weak
start (PF 0.93 in 2020), it earns less than SPY, its alpha t is half the bar and its deflated Sharpe is 0.36. Repeated
or long reviews (cl_heavy) and persistence (cl_count12) make it worse, the opposite of the supply family where
persistence was the edge: so a comment letter is not a supply signal, it is a mild attention-and-uncertainty mark.
Expectations check: cl20_short 0.93 (written 0 to 0.5, above), cl20_long mirror (met), cl_heavy 0.42 (written 0.3 to
0.9, met at the low end), count book 0.29 (written 0.2 to 0.8, met at the low end); nothing at 1.0, so by the rule
written first the family CLOSES with cl20_short kept on file as "close to goal" and no variants. Nothing is selected.
The store (research/sec_index_comment) stays for a later join (a release joined to a supply event is a variant idea,
not queued).

## Batch 62: the kept supply shorts split by the issuer's reported cash burn (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; variants)

Numbers 60, 61 and 64 belong to the futures and intraday threads; 62 is the next free number. Batch 39 showed the Form D
edge is the fact of a private sale, not the raise's size; batch 43 showed XBRL fundamentals alone carry no edge. The
join is untested: does a share sale by a company that is burning cash carry a worse drift than one by a company that is
not? The state is read from the issuer's latest 10-K/10-Q in research/sec_xbrl/filings_batch43.csv (batch 43's
companyfacts fetch, first-reported values, filed date), the one filed on or before the event day and at most 400 days
before it. Burning = net income < 0 and operating cash flow < 0 in that filing. Events with no filing in reach are left
out of both halves and counted ("no state").

Rules, fixed first (scripts/burn_state_batch62.py, no fetch):
- formd_burn20_short / formd_noburn20_short: batch 30's Form D events at burning / non-burning issuers, short 20
  sessions, batch 22 engine (2% an event, short gross cap 50%, SPY hedge, 5% borrow, 10 bps a side).
- unreg_burn20_short / unreg_noburn20_short: batch 24's 8-K item 3.02 events, the same split.
- References, 0 trials: formd20_short and unreg_sale20_short rebuilt on the sample to 2026-11-30 and checked against
  their stored series (corr >= 0.95 or the run stops); each variant's correlation with its parent is printed. Reference
  rows carry hindsight: true (a rerun of a book already on the ledger is never a new pass).
Scoring v3.3 with the per-year PF line and the 2.0 stretch flag; under 200 events used reads "not in data" and the trial
counts. Every result is a "(variant)": a variant replaces its parent only after its own exam. Four trials, ledger
365 -> 369, bar 3.8162 (unrounded).

Expectations written first: about a third of Form D issuers in the pool are small companies without recent XBRL
income statements (the "no state" share could be 20-40%); among those with a state, burners should be the majority.
If the edge is cash hunger, formd_burn reads above formd20_short (1.5 or more) and formd_noburn below 1.0; if the edge
is the supply fact alone (batch 39's reading), both halves read near the parent and the split adds nothing. The 8-K
3.02 pair should move the same way. A burn half above its parent by more than one SE with the noburn half below 1.0
earns an exam; equal halves close the join.

Batch 62 fingerprint: `6804882d2c66d861`

### Batch 64 result (runner, Dec 7 2026 12:13 PM ET; ledger 365, bar 3.8135; NQ 1-second windows 2020-01-02 to 2026-03-31; asset futures, scalp)

Nothing kept. Both are below.

| book | Sharpe (2020 on) | before costs | return/yr | PF monthly | worst drop | NQ pts/contract gross / net | trades | win | avg hold | beats random | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| scalp_moc_flow | -0.89 (±0.47) | 0.80 | -1.1% | 0.83 | -19.1% | +0.97 / -1.03 | 781 | 42% | 2.4 min | 98.5% | below |
| scalp_or15_break | -1.25 (±0.54) | 0.16 | -9.3% | 0.51 | -52.1% | -0.24 / -2.24 | 1,603 | 45% | 4.4 min | 97% | below |

Both pass the scalp extras (300+ trades, entries better than 95% of random runs) and both lose after the 2-point cost.

Expectation check: moc_flow -0.89 (written -1.0 to 0.5, met); or15_break -1.25 (written -1.0 to 0.3, missed low).

Reading:
- **The 15:50 closing-flow push is the strongest scalp so far before costs**: gross Sharpe 0.80, +0.97 points a trade,
  better than 98.5% of random entries. After the 2-point cost it is -0.89; only 2024 and 2025 were positive. At the
  measured ~0.5 points it would keep roughly +0.5 points a trade, ~126 trades a year: a straight-line estimate, not a
  test, and on its own still well below the 1.2 goal.
- **Opening-range break**: entries better than random, but the moves after them are flat (-0.24 points); 1,202 of 1,603
  trades ran out the 5-minute clock. Closed.
- Three rounds, ten rules: the three with real edges before costs are all fixed clock moments (09:31 +0.69, 15:01
  +0.93, 15:50 +0.97 points a trade). Nothing catches more than 1 point against the 2 points charged.

As written at registration: the next step proposed to Toluwani is the cost question (a report-only before-and-after at
the measured spread), not more rules. Ledger 365; futures exam stays sealed. Three scalp rounds with no improvement.

## Batch 66: NQ trades aimed at 30+ points (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, intraday and swing)

Toluwani (Dec 7 2026, after the third scalp round): "i'm looking for at least 30pts per trade, keep testing alongside
search for new strategies". Ten scalp rules caught at most ~1 point a trade against a 2-point cost; moves of 30+
points need holds of hours or days, where the 2-point cost is small. New report line, no tier change: average NQ points
per contract per trade after costs and a flag `goal_30pts` (>= 30). Tiers, bars, costs (1 point a side, 2x/3x stress)
are v3.3 unchanged. Data: NQ front-month 1-minute bars, 2020-01-02 to 2026-03-31 (futures search window); the futures
exam from 2026-04-01 stays sealed. Stops on minute bars fill one tick worse, or at the bar's open if it gapped through.

Rules, fixed first (scripts/fut_bigmove_batch66.py):
- fut_gap_go (intraday): a 09:30 gap of 0.5% or more from the previous 15:59 close that the first half hour confirms
  (10:00 close beyond the 09:30 open in the gap's direction): follow it from the 10:00 open, stop 0.6%, out at 15:59.
- fut_inside_break (intraday): after an inside day (previous session's range inside the one before), the first minute
  close beyond the previous high or low between 09:30 and 14:59: follow it; stop at the previous mid-range (0.3%-1.0%);
  out at 15:59. One a day.
- fut_pm_push_hold (intraday): LABELLED VARIANT of batch 60's scalp_pm_drive, picked after its result: if the 15:00
  minute moved 0.06% or more, follow it from 15:01 to 15:59, stop 0.3%.
- fut_20d_breakout (swing): a 15:59 close above the highest (below the lowest) of the previous 20: long (short) at the
  next 09:30 open for 5 sessions, stop 2.5%, one position at a time, out on a contract roll; marked to market daily.
Off-limits and not re-tested: ORB, noise band (Cervo's MOMENTUM), fades at the day's extreme, overnight hold, VWAP
trend, Asia-range breakout.

Four trials, ledger 369 -> 373, bar 3.8189 (unrounded 3.81890).

Expectations written first: fut_gap_go 0 to 0.6 (gaps that hold the first half hour tend to run on in equity index
data; how much survives 2020-26 is open), ~40-60 trades a year, average move caught 20-60 points; fut_inside_break
-0.5 to 0.4; fut_pm_push_hold -0.5 to 0.5 with ~15-30 points a trade; fut_20d_breakout -0.3 to 0.6 (trend following on
one index future is weak in most published tests) but the largest points per trade (100+). The 30-point line is most
likely met by the swing book; a Sharpe at the 1.2 goal from any of them would be a surprise.

Batch 66 fingerprint (retired): `36f53194b2c525a5`

Batch 66 re-registered (Dec 7 2026 1:10 PM ET, before any number was read): the first run stopped at its first scoring
line with a missing SPEC key (`references`, the reference file names copied from batch 50), wrote no result and no
ledger row. The key is added; no rule, parameter, window or cost changed. Script now dry-run end to end on synthetic
data before queuing. Old fingerprint 36f53194b2c525a5 retired. Still four trials, ledger 369 -> 373, bar 3.8189.

Batch 66 fingerprint: `39aefcdc757bac73`

### Batch 66 result (runner, Dec 7 2026 1:08 PM ET; ledger 373, bar 3.8189; NQ 1-minute 2020-01-02 to 2026-03-31, 1,616 globex days; asset futures)

Nothing kept. None reaches the 30-point goal.

| book | hold | Sharpe (2020 on) | before costs | return/yr | PF monthly | worst drop | NQ pts/contract gross / net | avg size of move | trades | win | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_gap_go | intraday | 0.52 (±0.43) | 0.64 | 8.4% | 1.87 | -11.7% | +6.95 / +4.95 | 98 | 309 | 45% | below |
| fut_inside_break | intraday | -0.14 (±0.40) | -0.07 | 1.3% | 1.20 | -18.5% | +0.29 / -1.71 | 104 | 139 | 40% | not in data (< 200 days) |
| fut_pm_push_hold | intraday | -0.11 (±0.40) | 0.13 | 1.7% | 1.26 | -12.6% | +1.09 / -0.91 | 48 | 368 | 36% | below |
| fut_20d_breakout | swing | -0.21 (±0.41) | -0.20 | 0.9% | 1.17 | -21.3% | -7.83 / -9.83 | 266 | 57 | 49% | not in data (< 200 days) |

References, same days: NQ buy and hold Sharpe 0.66, 17.6%/yr, worst drop -34.9% (QQQ check corr 0.997); SPY 0.59,
13.6%/yr, PF monthly 1.81. Points goal (report line): `goal_30pts` false for all four.

Expectation check: gap_go 0.52 (written 0 to 0.6, met; ~50 trades a year, met; points caught +7 gross against 20-60
written, missed low); inside_break -0.14 (met); pm_push_hold -0.11 (met; points ~1 against 15-30 written, missed);
20d_breakout -0.21 (met), largest move size (266 points, met) but negative.

Reading:
- **The moves are big; the edge is not.** Average move sizes were 48 to 266 points, so the 2-point cost is now small
  (gap_go's Sharpe only halves at 3.1x costs). But the average kept per trade is near zero: being right on direction
  is close to a coin flip, so big swings in both directions cancel out. 30 points a trade on these sizes would need
  entries right about 60-65% of the time with even payoffs, far beyond anything found.
- **Gap and go is the only one with an edge**: +5 points a trade, Sharpe 0.52 (below NQ buy and hold's 0.66, alpha t
  1.27 against a 3.82 bar), positive in 2020, 2021, 2022 and 2024, negative in 2023 and 2025-26. A later variant (for
  example only gaps that open beyond the previous day's range) would be a labelled variant and its own trial.
- **The 15:00 push held to the close** keeps the scalp's ~1 point but adds risk: the push does not carry past 5
  minutes. Closed with batch 60's scalp_pm_drive.
- **Inside-day and 20-day breakouts** had too few trading days to grade (139 and 57 trades); both were negative.
  The 20-day swing also loses its position at every contract roll (written into the rules).

Against the goals: no contribution; ledger 373. Futures exam stays sealed.

### Batch 62 result (runner, Dec 7 2026 12:22 PM ET; ledger 369, row by the runner; sample to 2026-11-30; bar 3.8162)

Both parents rebuilt to their stored series (corr 0.999 / 0.997). States: Form D 4,366 events = 1,991 burning, 762 not
burning, 1,613 no filing in reach (37%; median filing age 53 days); 8-K 3.02 12,228 = 7,206 / 3,670 / 1,352 (11%). So
among issuers with a state, 72% of Form D sellers and 66% of 3.02 sellers were burning cash.

| book | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly vs SPY 1.89 | PF by year 2020-26 (worst) | worst drop | alpha t | DSR | regimes | costs (3x) | corr w/ parent | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| formd20_short (reference) | 1.52 (0.56) | 18.1% | 3.79 | 1.16 | -13.5% | 4.36 | 0.992 | robust | | | passes (reference) |
| formd_burn20_short | 1.60 (0.57) | 15.8% | 6.10 | 1.23 | -9.0% | 4.63 | 0.995 | robust 7/7 | 1.37 | 0.87 | passes (variant) |
| formd_noburn20_short | 0.36 (0.39) | 3.9% | 2.92 | 0.92 | -5.0% | 1.19 | 0.13 | not robust | 0.15 | 0.47 | below (variant) |
| unreg_sale20_short (reference) | 1.33 (0.52) | 22.5% | 3.20 | 0.86 | -31.9% | 4.34 | 0.975 | not robust | | | kept (reference) |
| unreg_burn20_short | 1.23 (0.50) | 25.3% | 2.94 | 0.84 | -31.2% | 3.68 | 0.941 | not robust | 1.01 | 0.88 | kept (variant) |
| unreg_noburn20_short | 0.45 (0.40) | 7.0% | 1.78 | 0.97 | -24.0% | 1.73 | 0.24 | not robust | 0.17 | 0.66 | below (variant) |

Events used: formd_burn 639 (gross 9%), formd_noburn 447, unreg_burn 2,704, unreg_noburn 2,548. Stretch line: nothing.

Reading. The edge of both supply shorts sits with issuers that are burning cash: the non-burning halves read 0.36 and
0.45 with alpha t near 1, the burning halves carry the parents' whole return. That corrects batch 39's reading: the
fact of a private sale matters, and it matters because of who sells (a company that needs the money). formd_burn20_short
clears every pass bar (alpha t 4.63 vs 3.816, DSR 0.995, PF 6.1 and above 1.2 in every year, drop -9%, costs almost
irrelevant at 10 bps on 9% gross) with no hindsight in its registration, so it is the second pre-registered pass on
the ledger; but it is a subset of the first (corr 0.87, half its events) and its Sharpe lift over the parent (+0.08) is
far inside one standard error (0.57), so by the criterion written first ("a burn half above its parent by more than
one SE with the noburn half below 1.0 earns an exam") it does NOT earn an exam, and formd20_short stays the tracked
book. The 8-K 3.02 split moves the same way but the burn half is below its parent (1.23 vs 1.33, drop unchanged): the
3.02 edge is less about the state. Expectations check: no-state share 37% (written 20-40%, met); burners the majority
(met); formd_burn 1.60 (written 1.5 or more if cash hunger, met) and noburn 0.36 (written below 1.0, met): the
cash-hunger reading holds for Form D; the 3.02 pair moved the same way (met) without a lift.

Not done, by rule: no replacement of formd20_short, no exam queued, nothing paper-tracked. Open to Toluwani: whether a
cash-burn filter on the Form D short deserves its own exam (halves, DSR at the then count, overlap with the parent,
costs) as a candidate beside the parent; the filter would cut the sleeve to half the events and 9% gross, and its lower
drop (-9% vs -13.5%) and PF (6.1 vs 3.8) are the case for it, the small lift in Sharpe is the case against.

## Batch 67: NQ entries with a directional reason, aimed at 30+ points (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures)

Batch 66 showed that holding for hours or days makes NQ moves of 50-270 points, so the 2-point cost stops mattering,
but its entries were close to a coin flip on direction (best: gap and go, +5 points a trade). Toluwani's goal is at
least 30 points a trade. This round tests four entries with a stated reason for direction. Data, window (2020-01-02 to
2026-03-31), fills, costs (1 point a side, 2x/3x stress), tiers and the `goal_30pts` report line are batch 66's.

Rules, fixed first (scripts/fut_dir_batch67.py, helpers imported from scripts/fut_bigmove_batch66.py):
- fut_dip_buy_3d (swing): after an NQ session down 2.0% or more (close to close), buy the next 09:30 open and hold 3
  sessions, stop 4%, one position at a time, out on a contract roll. Reason: sharp selloffs were mostly bought within
  days in 2020-26.
- fut_true_gap_go (intraday): LABELLED VARIANT of batch 66's fut_gap_go, picked after its result: only gaps of 0.5%+
  that open beyond the previous session's high or low, confirmed at 10:00, held to 15:59, stop at the previous close
  (0.4%-1.2%).
- fut_trend_day_pm (intraday): at 12:00, NQ is 0.8% or more from the 09:30 open and the 11:00 hour moved the same way:
  follow it to 15:59, stop 0.6%. Correlation with noise_ref reported (0.7 or more = Cervo's edge, not a new one).
- fut_selloff_overnight (overnight): after a cash session down 1.0% or more (open to close), long from 15:59 to the
  next 09:29, no stop. Reason: the overnight rebound after a hard selloff (batch 50's unconditional overnight was 0.37).
Minimum 200 days in the market (for the swing book every held day counts), else "not in data".

Four trials, ledger 373 -> 377, bar 3.8215 (unrounded 3.82153). Script dry-run end to end on synthetic data first.

Expectations written first: dip_buy_3d 0.2 to 0.8 with 50-150 points a trade (2022 is its test: dips kept falling);
true_gap_go 0.2 to 0.7, a little above gap_go's +5 points; trend_day_pm -0.3 to 0.5, 20-40 points a trade if any edge;
selloff_overnight 0 to 0.6, 20-50 points a trade. The likeliest to reach 30 points a trade is the dip buy.

Batch 67 fingerprint: `bba1f67f96fa4226`

## Batch 63: the diversified supply and crowding count books counting only cash-burning issuers (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; variants of batches 55-56)

Batch 62 put the supply shorts' return with cash-burning issuers. The diversified track's best clean books count the
same supply events per name (supply6_weighted_short 1.13, batch 55; crowd_weighted_short 1.25 with FINRA bursts,
batch 56), both kept, both short of the deflated-Sharpe bar. Does counting only burning issuers' events sharpen them?
Rules, fixed first (scripts/burn_crowding_batch63.py, no fetch; batch 56's engine, filters, costs and burst rule;
batch 62's state rule, latest 10-K/10-Q filed on or before the event and within 400 days, burning = net loss and
negative operating cash flow; events with no filing in reach count in neither half):
- supply6_burn_weighted_short: >= 2 burning-issuer supply events in 126 sessions, weights by count, SPY long.
- supply6_noburn_weighted_short: the same with non-burning issuers' events only (falsification).
- crowd_burn_weighted_short: score = burning-issuer supply count + 2 x burst count, >= 2, weights by score.
References, 0 trials: the stored series of batch55_supply6_weighted_short and batch56_crowd_weighted_short scored on
the same days (hindsight: true on reference rows); each variant prints its correlation with and Sharpe lift over its
parent. Every result is a "(variant)". Exam rule written first: a variant earns an exam if it reaches the passes tier
or reads above its parent by more than one standard error; otherwise the parents stand and the burn state is noted as
a filter idea only. Under a 30-name median or 252 sessions reads "not in data" and the trial counts. Three trials,
ledger 377 -> 380 (the futures thread's batch 67, queued first, runs 373 -> 377), bar 3.8235 (unrounded).

Expectations written first: the burn half held 72% of Form D and 66% of 3.02 events with a state, so the burn-only
count book keeps most of the parent's names and its Sharpe should land within 0.3 of the parent (1.0-1.5); the
non-burning book should read below 0.8; the crowding version 1.1-1.6. Reaching the passes tier would need the deflated
Sharpe to clear 0.95, which the parents missed at 0.73 and 0.81, so a pass is the less likely outcome.

Batch 63 fingerprint: `e86ccc54e8ba6445`

### Batch 67 result (runner, Dec 7 2026 1:28 PM ET; ledger 377, bar 3.8215; NQ 1-minute 2020-01-02 to 2026-03-31; asset futures)

Nothing kept. One rule clears the 30-point goal (report line), but none beats holding NQ.

| book | hold | Sharpe (2020 on) | before costs | return/yr | PF monthly | worst drop | NQ pts/contract gross / net | avg size of move | trades | days | win | beta to NQ | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_dip_buy_3d | swing | 0.32 (±0.41) | 0.34 | 5.9% | 1.77 | -19.7% | +37.6 / **+35.6** | 309 | 90 | 247 | 53% | corr 0.40 | below |
| fut_true_gap_go | intraday | -0.13 (±0.40) | -0.04 | 1.2% | 1.15 | -20.2% | -5.9 / -7.9 | 106 | 187 | 187 | 50% | corr 0.03 | not in data (< 200 days) |
| fut_trend_day_pm | intraday | 0.27 (±0.41) | 0.43 | 5.2% | 1.56 | -14.0% | +5.6 / +3.6 | 78 | 361 | 361 | 48% | corr -0.05 | below |
| fut_selloff_overnight | overnight | 0.20 (±0.41) | 0.28 | 4.8% | 1.39 | -26.7% | +5.8 / +3.8 | 117 | 248 | 248 | 52% | corr 0.33 | below |

References (batch 66, same days): NQ buy and hold Sharpe 0.66, 17.6%/yr, worst drop -34.9%; SPY 0.59.

Expectation check: dip_buy 0.32 (written 0.2-0.8, met; 50-150 points written, got 36, missed low); true_gap_go -0.13
(written 0.2-0.7, missed low: the narrower filter did worse than its parent); trend_day_pm 0.27 (met; correlation with
noise_ref 0.30, so not Cervo's edge); selloff_overnight 0.20 (met; 20-50 points written, got 4, missed low).

Reading:
- **fut_dip_buy_3d averages +35.6 points a trade after costs, the first futures rule over Toluwani's 30-point line.**
  But most of that is NQ's normal upward drift: a 3-day long held at random in 2020-26 would earn roughly 25-30 points
  (an estimate from NQ's 17.6%/yr on its average level; not computed as a control in this batch). Its alpha t against
  SPY is 0.26 (bar 3.82), its Sharpe 0.32 is half of buy and hold's 0.66, and 2020 and 2025 lost. So it is a weaker way
  to own NQ, not an edge. Costs are irrelevant to it (Sharpe halves only at 9x).
- **Gap filters and the afternoon trend kept no more than ~4 points a trade.** The "true gap" variant of gap and go did
  worse than its parent (-7.9 points against +5.0). Closed.
- **Selloff overnight** rebounds a little (+3.8 points) with a -27% worst drop; 2022 lost 13%. Closed.
- Across batches 66 and 67 (eight longer-hold rules), points per trade ranged -10 to +36; the only one over 30 is the
  one that rides NQ's drift. A 30-point rule that is also an edge needs either more trades a year at the same size or a
  control showing the points come from the entry, not the market.

Against the goals: no contribution; ledger 377. Futures exam stays sealed.

## Batch 68: NQ position trades (trend filter, VIX spikes) with a drift control (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, swing)

Batch 67's dip buy made +35.6 NQ points a trade (over Toluwani's 30-point line) but mostly from NQ's own drift; its
Sharpe (0.32) was half of buy and hold's. This batch (a) adds the check batch 67 lacked, a random-entry "drift control"
on points per trade, and (b) tests two position trades that try to own NQ better than buy and hold. Data, window
(2020-01-02 to 2026-03-31; the exam from 2026-04-01 stays sealed), costs (1 point a side, 2x/3x), tiers and the
`goal_30pts` line are batches 66/67's.

Rules, fixed first (scripts/fut_trend_batch68.py):
- fut_trend_50d: long NQ (1x) while its back-adjusted close is above its 50-session average, flat otherwise; changes
  at the next 09:30 open. A contract roll while long is a round trip (the roll night's move is not earned).
- fut_vix_spike_5d: when the VIX close (FRED VIXCLS) is 1.25x or more its previous 20-day average, buy NQ at the next
  09:30 open for 5 sessions, stop 6%, one at a time.
- Drift control (report only, 0 trials): for fut_vix_spike_5d and for batch 67's fut_dip_buy_3d (its registered rules),
  200 runs of random long entries (same count, hold and stop, seed 68): the share of runs the rule's average points per
  trade beats. 95% or more = the points come from the entry; less = mostly drift. fut_trend_50d is set beside NQ buy
  and hold (Sharpe, return, worst drop, 2022).

Two trials, ledger 380 -> 382, bar 3.8248 (unrounded 3.82478). Script dry-run end to end on synthetic data first.

Expectations written first: fut_trend_50d Sharpe 0.6 to 0.9 against buy and hold's 0.66, a smaller worst drop
(-20% to -25% against -35%) and a lower return (12-16%/yr against 17.6%), with hundreds of points a trade (few long
holds); fut_vix_spike_5d 0.2 to 0.7 with 100+ points a trade, likely under 200 days in the market; the dip buy control
will show the dip buy beating 50-80% of random 3-day longs (drift, not edge). Neither is likely to pass the alpha bar:
both are mostly long NQ.

Batch 68 fingerprint: `323cf32f0525ec7b`

### Batch 63 result (runner, Dec 7 2026 1:31 PM ET; ledger 380, row by the runner; sample to 2026-11-30; bar 3.8235)

States over all 20,074 supply events: 10,987 burning, 5,836 not, 3,251 no filing in reach. Bursts 1,857 (644 names).

| book | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly vs 1.89 | worst drop | alpha t | DSR | names/month | corr w/ parent | tier |
|---|---|---|---|---|---|---|---|---|---|
| supply6_weighted_short (reference) | 1.13 (0.49) | 15.4% | 2.75 | -25% | 3.33 | 0.72 | ~39 | | kept (reference) |
| supply6_burn_weighted_short | 0.98 (0.46) | 13.6% | 2.41 | -26% | 2.89 | 0.62 | 17 | 0.86 | not in data (variant) |
| supply6_noburn_weighted_short | 0.96 (0.46) | 13.6% | 2.56 | -19% | 2.60 | 0.43 | 21 | 0.75 | not in data (variant) |
| crowd_weighted_short (reference) | 1.25 (0.51) | 16.8% | 2.79 | -29% | 3.43 | 0.80 | ~60 | | kept (reference) |
| crowd_burn_weighted_short | 1.29 (0.52) | 17.5% | 2.80 | -30% | 3.37 | 0.84 | 38 | 0.90 | kept (variant) |

Lift over parent: crowd_burn +0.04 (SE 0.52), exam not earned; the supply6 halves fall under the 30-name median
(17 and 21 names) so both read "not in data" and their trials count. Regimes: none robust (same as the parents).

Reading: the cash-burn state does NOT sharpen the broad count books. Burning and non-burning issuers' counts read the
same (0.98 vs 0.96), and adding the state to the crowding book moves nothing. So the batch 62 finding belongs to the
event-timing shorts (20 sessions after one filing) and not to the slow count of filings per name: in the count books
the signal is persistence (how often a name issues), in the event books it is who is issuing. Expectations check: burn
count book within 0.3 of parent (0.98 vs 1.13, met), non-burning below 0.8 (0.96, NOT met: the state does not split
the count books), crowding 1.1-1.6 (1.29, met), no pass (met). Parents stand; the burn-filtered count books are closed.

## Exam of formd_burn20_short and unreg_burn20_short (registered Dec 7 2026 before any number is read; report only, 0 trials)

Toluwani, Dec 7 2026 1:48 PM ET: "give both versions the exam and report back" (both cash-burn variants of batch 62).
Script scripts/exam_burn.py, one look, nothing selected. There is no sealed window under protocol v3.4, and July 2025
to November 2026 was the parent books' one holdout look, so no step is out of sample; the forward paper record remains
the final exam. Both books rebuilt first and matched to batch 62's stored series within 1e-5 or nothing is scored.
Pass marks, each book:
1. halves: events split by ticker (sha256 even/odd); each half's 2020-on Sharpe >= 0.35 and alpha t >= 1.0.
2. costs: at 3x trading costs Sharpe >= 1.0 and excess return positive.
3. deflated Sharpe at the ledger count when the exam runs (382 or more) >= 0.95.
4. regimes: the every-regime rule (>= 75% of windows positive, >= 60% of stress windows, |down beta| <= 0.3).
5. state neighbours: filing window 300 and 500 days (instead of 400), burning read as net loss only, burning read as
   negative operating cash flow only; every neighbour keeps a 2020-on Sharpe >= 1.0 (a filter that works at one
   setting only is a fitted filter).
6. drop: 2020-on worst drop >= -20%. (unreg_burn20_short read -31% in batch 62; this step is expected to fail for it.)
7. parent: the non-burning remainder (the parent minus the burn events) reads under 0.8 since 2020, so the filter
   removes noise rather than relabelling the parent; the correlation with the parent is reported, not marked.
8. equal weight: 2020-on Sharpe above RSP's over the same days, when RSP is in data.
Informational, not a step: Sharpe before 2025-07-01 and from then on (seen for the parent, not a holdout).
Verdict per book: exam passed = every step with data passes; tiers stay what batch 62 gave (formd_burn passes
(variant), unreg_burn kept (variant)); a passed exam makes the book a candidate beside its parent, not a replacement.
Expectation written first: formd_burn passes halves, costs (10 bps on 9% gross), drop and regimes (batch 62 read them
robust), the open questions are the DSR at 382 (0.995 at 369, likely holds) and the state neighbours; unreg_burn fails
the drop step and likely regimes (batch 62 read it not robust), so its exam is expected to fail on the same grounds as
its parent.

Exam burn fingerprint: `012838d7713a0e13`

## Batch 65: the cash-burn filter on the other supply filings, and burners split by burn speed (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; variants)

Toluwani, Dec 7 2026 1:50 PM ET: "more depth strategy searching and testing with the help of this new insight". Number 64
is the futures thread's; 65 is the next free. Batch 62's state rule throughout (latest 10-K/10-Q filed on or before the
event within 400 days; burning = net loss and negative operating cash flow; research/sec_xbrl/filings_batch43.csv).
Rules, fixed first (scripts/burn_filters_batch65.py, no fetch; batch 22 engine, short 20 sessions, 2% an event, short
gross cap 50%, SPY hedge, 5% borrow, 10 bps a side):
A. The filter on the other supply filings:
- late_burn20_short: NT 10-K/10-Q late filers (batch 22 events) at burning issuers. Parent late_filer20_short (0.99).
- resale_burn20_short: S-1 / 424B3 / F-form resale registrations (batch 33 union) at burning issuers. Parent
  resale20_short (1.13, drop -29%). Note: the resale index store ends with 2025 (batch 33 fetched 2015-2025), so this
  book has no 2026 events; stated here before the run.
- shelf_burn20_short: S-3 / S-3ASR shelves (batch 30 events) at burning issuers. Parent shelf20_short (closed, below).
- svspike_burn20_short: FINRA dollar short-volume bursts (batch 42 events, store to 2026-11) at burning issuers. Parent
  sv_spike20_short (kept, exam failed).
B. Burn speed among burning Form D sellers: burn rate = operating cash flow annualised / total assets from the same
filing; fast = rate <= -0.25 (a quarter or more of the balance sheet a year), slow = the rest.
- formd_fastburn20_short and formd_slowburn20_short. Parent formd_burn20_short (1.60, batch 62). Burners without a
  usable rate (no assets or period length) are in neither.
References, 0 trials: the parents' stored series scored on the same days (hindsight: true rows). Every result is a
"(variant)"; exam rule written first: a variant earns an exam if it reaches the passes tier or reads above its parent by
more than one standard error. Under 200 events used reads "not in data" and the trial counts. Six trials, ledger
382 -> 388, bar 3.8286 (unrounded).

Expectations written first: late filers are mostly burners already, so late_burn should sit near its parent (0.8-1.2)
with fewer events; resale registrations register PIPE shares for sale and should lift most (parent 1.13 -> 1.3-1.6 if
the batch 62 reading carries, with the same -29% drop risk); shelves are filed by large profitable companies too, so
the burn filter may leave under 200 shelf events at small burners (not in data) or a book near 0.5-0.9; short bursts
are a different signal (crowding, not supply) and the filter should matter less (0.8-1.3 around the parent 1.1). Fast
versus slow: if cash hunger is the mechanism, fast burners read above slow (1.6+ vs 1.0-1.4); if both read alike, the
state is a yes/no mark and speed adds nothing.

Batch 65 fingerprint: `bca7887bf18b0576`

### Exam result: formd_burn20_short PASSED, unreg_burn20_short NOT passed (runner, Dec 7 2026 1:55 PM ET; DSR at 382 trials; RSP not in data)

Both books rebuilt to batch 62's stored series exactly (max difference 0.0 over 2,743 sessions).

| step | formd_burn20_short | unreg_burn20_short |
|---|---|---|
| halves (>= 0.35, alpha t >= 1.0) | A 1.46 (950 events, alpha t 4.60), B 1.08 (1,041, alpha t 2.90): pass | A 0.58 (3,324, alpha t 1.74), B 1.28 (3,882, alpha t 3.90): pass |
| costs (3x >= 1.0) | 1.45 / 1.41 / 1.37 at 1x/2x/3x; halves at 18.8x: pass | 1.15 / 1.08 / 1.01; halves at 9.4x: pass |
| deflated Sharpe at 382 (>= 0.95) | 0.994: pass | 0.940: FAIL |
| regimes | 7/7 windows positive, stress 3/3, down beta -0.13: pass | 5/7, stress 2/3 (covid -6.2%), down beta 0.11: FAIL |
| state neighbours (each >= 1.0) | 300 d 1.46, 500 d 1.62, loss only 1.56, cash flow only 1.65: pass | 300 d 1.10, 500 d 1.28, loss only 1.12, cash flow only 1.28: pass |
| drop (>= -20%) | -9.0%: pass | -31.2%: FAIL |
| parent | corr 0.89; non-burning remainder 0.36 (762 events, alpha t 1.19): pass | corr 0.90; remainder 0.45 (3,670 events, alpha t 1.73): pass |
| equal weight (RSP) | not in data | not in data |
| windows (informational) | before 2025-07: 1.76, 16.8%/yr, drop -9.0% | before 2025-07: 1.12, 22.4%/yr, drop -31.2% |
| **verdict** | **exam passed** (every step with data) | **not passed**: deflated Sharpe, regimes, drop |

Reading: the Form D short at cash-burning issuers holds on every test it can be given inside the sample: both halves
of the names carry it, costs barely touch it (9% gross at 10 bps), the state rule is not a knife-edge (every neighbour
setting reads 1.46 to 1.65), and the filter removes noise rather than relabelling the parent (the non-burning
remainder is 0.36). It is now a candidate beside formd20_short (tier passes (variant), exam passed), not a replacement,
and both are on paper (Toluwani, Dec 7 2:00 PM ET). The 8-K 3.02 version fails the same three tests its parent fails
(a -31% drop in 2020-21, the covid window, and a deflated Sharpe under 0.95 at 382 trials): the burn filter does not cure
the share-sale short's 2020-21 problem. No out-of-sample claim: the whole sample was in batch 62 and the parent's
holdout look covered July 2025 to Nov 2026; the paper record is the final exam for both.

### Batch 65 result (runner, Dec 7 2026 1:57 PM ET; ledger 388, row by the runner; sample to 2026-11-30; bar 3.8286)

States (events: burning / not / no filing in reach): late filers 3,648: 1,927 / 1,429 / 292; Form D 4,366: 1,991 / 762 /
1,613; shelves 10,166: 3,951 / 5,551 / 664; resale 8,989: 4,492 / 2,809 / 1,688; short bursts 1,857: 1,275 / 287 / 295.
Median burn rate of burners: Form D -0.63 of assets a year, bursts -0.50, resale -0.43, shelves -0.36, late filers -0.26.

| book | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly | PF worst year | worst drop | alpha t | DSR | regimes | corr w/ parent | parent (its sample) | lift | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| late_burn20_short | 0.84 (0.44) | 9.0% | 3.24 | 0.76 | -11.8% | 2.50 | 0.60 | not robust | 0.84 | late_filer20_short 0.99 | -0.15 | close to goal (variant) |
| resale_burn20_short | 0.57 (0.41) | 11.2% | 1.85 | 0.70 | -36.8% | 1.88 | 0.35 | not robust | 0.86 | resale20_short 1.13 | -0.56 | below (variant) |
| shelf_burn20_short | 0.34 (0.39) | 6.9% | 1.52 | 0.70 | -44.7% | 1.14 | 0.11 | not robust | 0.82 | shelf20_short 0.09 | +0.25 | below (variant) |
| svspike_burn20_short | 1.13 (0.49) | 23.5% | 2.48 | 0.72 | -40.9% | 2.37 | 0.77 | not robust | 0.76 | sv_spike20_short 1.31 | -0.18 | kept (variant) |
| formd_fastburn20_short | 1.75 (0.61) | 14.5% | 6.20 | 1.21 | -6.3% | 4.70 | 0.997 | robust 6/7, stress 3/3 | 0.89 | formd_burn20_short 1.60 | +0.16 | passes (variant), EXAM EARNED |
| formd_slowburn20_short | 0.36 (0.39) | 4.1% | 3.21 | 1.16 | -6.8% | 1.54 | 0.25 | robust | 0.58 | formd_burn20_short 1.60 | -1.24 | not in data (193 events) |

Costs: formd_fastburn 1.52 / 1.49 / 1.45 at 1x/2x/3x (halves at 22.9x). Stretch line: nothing at or above 1.8 (1.75 is the
closest any clean book has come). The parents' reference rows are on their own samples (to 2025-06 except formd_burn).

Reading. (A) The cash-burn filter does not carry to the other filings: it lowers late filers, resale registrations
and short bursts (burners are already most of those events, and what it removes was part of the edge) and leaves shelves
below. The share-supply edge is specific to the Form D notice, and the burn state sharpens only that one. (B) Within
Form D, speed matters: sellers burning a quarter or more of their balance sheet a year give 1.75 with a -6% drop and a
monthly profit factor of 6.2, slow burners 0.36. Cash hunger, measured, is the mechanism. The fast-burn book is small
(14.5%/yr on about 7% gross, so its return only just beats SPY's) and it is a subset of a subset (corr 0.89 with
formd_burn, 0.78 of burning Form D events are "fast"), so its pass is not independent evidence; it earns an exam by the
rule written first (passes tier) and gets one next. Expectations check: late_burn 0.84 (written 0.8-1.2, met, low end);
resale_burn 0.57 (written 1.3-1.6, NOT met: the filter hurt); shelf_burn 0.34 (written 0.5-0.9 or not in data, below the
range); svspike_burn 1.13 (written 0.8-1.3, met); fast above slow (written 1.6+ vs 1.0-1.4; fast 1.75 met, slow 0.36 far
under, so speed matters more than written). Closed: the burn filter on late filers, resale, shelves, bursts. Nothing
replaces a tracked book.

## Exam of formd_fastburn20_short (registered Dec 7 2026 before any number is read; report only, 0 trials)

Batch 65's fast-burner variant of the Form D short (1.75, passes (variant)) earned an exam by the rule written before
batch 65 ran. Script scripts/exam_fastburn.py, one look, nothing selected. No sealed window (protocol v3.4); July 2025
to November 2026 was formd20_short's one holdout look, so no step is out of sample; the forward paper record is the
final exam. The book is rebuilt first and must match batch 65's stored series within 1e-5 or nothing is scored.
Pass marks:
1. halves: events split by ticker (sha256 even/odd); each half's 2020-on Sharpe >= 0.35 and alpha t >= 1.0.
2. costs: at 3x trading costs Sharpe >= 1.0 and excess return positive.
3. deflated Sharpe at the ledger count when the exam runs (388 or more) >= 0.95.
4. regimes: the every-regime rule (>= 75% of windows positive, >= 60% of stress windows, |down beta| <= 0.3).
5. speed-rule neighbours: fast threshold -0.20 and -0.30 of assets a year (instead of -0.25), filing window 300 and
   500 days (instead of 400); every neighbour keeps a 2020-on Sharpe >= 1.0 (a threshold that works at one setting
   only is a fitted threshold).
6. drop: 2020-on worst drop >= -20%.
7. parent: the remainder, the slow burners (rate above -0.25), rebuilt, reads under 0.8 since 2020 (batch 65 read 0.36
   on 193 events, "not in data" as a book; here it is a diagnostic, not a trial); correlation with formd_burn20_short
   reported, not marked. Burners with no usable rate are counted, in neither book.
8. equal weight: 2020-on Sharpe above RSP's over the same days, when RSP is in data.
Informational, not a step: Sharpe before 2025-07-01 and from then on (seen for the grandparent, not a holdout).
Verdict: exam passed = every step with data passes; the tier stays passes (variant); a passed exam makes the book a
candidate beside formd_burn20_short and formd20_short, not a replacement, and a paper-track entry follows.
Expectation written first: halves, costs (1.45 at 3x in batch 65), DSR (0.997 at 388), regimes (robust 6/7) and drop
(-6%) should hold; the open question is step 5. The fast set is 0.78 of burning Form D events, so -0.20 adds few events
and should stay near 1.75; -0.30 removes more and is the real test (it may fall toward the parent's 1.60, which still
passes 1.0). The window neighbours moved little for the parent (all >= 1.0 in exam_burn) and should again. If step 5
fails at -0.30 alone, the reading is "speed matters but the cut is not sharp", and the book stays a variant, no exam.

Exam fastburn fingerprint: `b9f4b8172893934f`

### Exam of formd_fastburn20_short: result (runner, Dec 7 2026 2:10 PM ET; one look; DSR at 388; bar 3.8286; RSP not in data)

Rebuilt and matched to batch 65's stored series exactly (max difference 0.0 over 2,743 sessions). States: 4,366 Form D
events, 1,991 burning, 1,502 fast, 481 slow, 8 burning without a usable rate; median burn rate -0.63 of assets a year.

| step | reading | mark | passes |
|---|---|---|---|
| book | 2020-on 1.75 (0.61), 14.5%/yr vs SPY 14.3%, PF monthly 6.20, drop -6.3%, alpha t 4.70, DSR 0.997 | (batch 65) | - |
| 1 halves | A 1.39 (736 events, alpha t 4.30) / B 1.33 (766, alpha t 3.36) | >= 0.35 and alpha t >= 1.0 | yes |
| 2 costs | 1x 1.52 / 2x 1.49 / 3x 1.45; halves at 22.9x | 3x >= 1.0, excess > 0 | yes |
| 3 DSR | 0.997 at 388 trials | >= 0.95 | yes |
| 4 regimes | 6/7 windows positive, stress 3/3, down beta -0.13 (worst calm_2016_17 -0.6%) | robust | yes |
| 5 speed neighbours | fast <= -0.20: 1.83 (1,574 ev); fast <= -0.30: 1.86 (1,425); window 300 d: 1.60; window 500 d: 1.76 | every >= 1.0 | yes |
| 6 drop | -6.3% | >= -20% | yes |
| 7 parent | corr 0.89 with formd_burn20_short since 2020; slow-burner remainder 0.36 (481 events, 252 names, alpha t 1.54) | remainder < 0.8 | yes |
| 8 equal weight | RSP not in data | - | not in data |
| windows (info) | before 2025-07: 1.94; from 2025-07: seen for the grandparent, not a holdout | - | - |

**Verdict: exam passed, every step with data.** The threshold is not a fitted peak: both neighbours (-0.20 and -0.30)
read higher than -0.25, and the filing window barely moves it. Tier stays passes (variant). formd_fastburn20_short
is a candidate beside formd_burn20_short and formd20_short, not a replacement; it joins paper_track (labelled variant,
exam passed) from the next 22:40 ET run. Expectation check: halves, costs, DSR, regimes and drop held as written; step 5
was the open question and held at every setting (written: -0.30 "may fall toward 1.60"; it read 1.86). Still a subset
of a subset (0.75 of burning Form D events), so its pass is not independent evidence of a new edge; the forward paper
record is the exam. Lab: Candidate (variant) beside the parent.

## Batch 69: the cash-burn insight pushed further, and three new Form D and filing patterns (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue)

Toluwani, Dec 7 2026 1:50 PM ET: "more depth strategy searching and testing with the help of this new insight and still
continue to look for more patterns or Alpha strategies in the Data". Script scripts/burn_more_batch69.py, five trials,
ledger 388 -> 393, bar 3.8318. Books on the clean pool (scripts/sample26.py, to 2026-11-30), batch 22 event book
(entry at the close of the first session after the filing, 20 sessions, 2% a position, gross cap 50%, SPY hedge,
10 bps a side, 5%/yr borrow); state from research/sec_xbrl/filings_batch43.csv as in batches 62 and 65 (latest
10-K/10-Q within 400 days; burning = net loss and negative operating cash flow; rate = operating cash flow annualised /
assets). Under 200 events used reads "not in data" and the trial counts.
- takedown_burn20_short (variant): 424B5 shelf takedowns (batch 24, takedown20_short 0.36) kept only for burners. The
  last supply filing not yet tried with the filter.
- fastburn_filing20_short: the state alone, no capital raise: short after a 10-K/10-Q/20-F/40-F whose numbers show a
  fast burn (rate <= -0.25), event = filed date. Filing rows in data end 2025-06, so the book is flat after that.
- cashgen20_long: the opposite side: long after a filing with net income > 0, operating cash flow > 0 and rate >= +0.10.
- formd_repeat20_short (variant): Form D by an issuer with another Form D in the previous 365 days (serial raiser); a
  cash-hunger reading from behaviour, no financials needed. Parent formd20_short.
- formd_nostate20_short (variant): Form D events with no 10-K/10-Q within 400 days (1,613 of 4,366 in batch 65).
  Parent formd20_short.
References, 0 trials, hindsight: true: takedown20_short (batch 24), formd20_short (batch 30), formd_fastburn20_short
(batch 65) on the same days. Exam rule: a variant earns an exam if it reaches the passes tier or beats its parent by more
than one SE; the two filing books and the long earn one only by passing. No blend; nothing replaces a tracked book.
Expectations, written first: takedown_burn 0.4-0.9 (below likely: the filter lifted Form D only); fastburn_filing
0.2-0.6 (below: batch 43's burn_issue20_short read 0.32; the notice is what matters); cashgen_long -0.5 to 0.3 (below:
batch 43's filing-day longs read -0.74 and -0.99); formd_repeat 1.2-1.7 (a pass would be the first clean pattern that
needs no XBRL join); formd_nostate 0.3-1.0 (unknown; above 1.0 would mean the Form D edge is wider than the measured
burn state).

Batch 69 fingerprint: `511408a3298adb87`

### Batch 68 result (runner, Dec 7 2026 1:46 PM ET; ledger 382, bar 3.8248; NQ 1-minute 2020-01-02 to 2026-03-31; asset futures)

Nothing kept. The 50-day trend filter is the best NQ rule so far and beats holding NQ on risk, but it does not pass.

| book | Sharpe (2020 on) | before costs | return/yr | PF monthly | worst drop | 2022 | NQ pts/contract net | trades | days in market | alpha t | beta to SPY | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_trend_50d | 0.79 (±0.46) | 0.80 | 14.6% | 2.05 | -22.0% | -4.4% | **+102.0** | 95 | 1,062 | 1.40 | 0.37 | below |
| fut_vix_spike_5d | -0.32 (±0.41) | -0.31 | -1.5% | 0.89 | -30.6% | -16.1% | -50.6 | 40 | 170 | -2.02 | 0.26 | not in data (< 200 days) |
| NQ buy and hold (reference) | 0.66 | | 17.6% | 1.90 | -34.9% | -32.3% | | | | | | |

Drift control (200 random-entry runs, same count, hold and stop, long; report only):
- batch 67's fut_dip_buy_3d: +37.6 points a trade gross against a random median of +10.5 (95th percentile +68.9); it
  beats 75.5% of runs. **Correction to batch 67's reading:** the drift share is smaller than the 25-30 points
  estimated there (random 3-day longs made about 10); the dip buy's extra ~27 points look like an entry effect, but at
  75.5% it is not distinguishable from luck (bar 95%).
- fut_vix_spike_5d: -48.6 against a random median of +14.8; beats 16%. Buying VIX spikes lost (2020, 2022 kept falling).

Expectation check: trend_50d 0.79 (written 0.6-0.9, met); worst drop -22% (written -20% to -25%, met); 14.6%/yr
(written 12-16%, met); points per trade +102 (hundreds written, met); vix_spike -0.32 (written 0.2-0.7, missed low),
under 200 days (met); dip buy control 75.5% (written 50-80%, met).

Reading:
- **fut_trend_50d is a better way to hold NQ, not a new edge.** Sharpe 0.79 against 0.66, the worst drop cut from -35%
  to -22%, 2022 cut from -32% to -4%, at 3 points a year less return; costs barely matter (95 trades in six years). Its
  alpha t is 1.40 against a 3.82 bar and it fails the -20% drop guard, so the tier is "below". This is the textbook
  moving-average trend filter; on one market over six years it is one sample of a known effect. It meets the 30-point
  line (+102 a trade) because it holds for weeks.
- **VIX spikes** were the wrong signal for a long: they marked the start of 2020's and 2022's falls as often as the end.
- After three rounds aimed at 30 points (batches 66-68, ten rules): two rules clear 30 points a trade (dip buy +36,
  trend filter +102), both by holding NQ long for days to weeks. Neither shows an entry edge the protocol can accept.

Against the goals: no contribution; ledger 382. Futures exam stays sealed.

## Batch 70: is the NQ trend filter broad or lucky? (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, swing)

Batch 68's fut_trend_50d (long NQ while above its 50-session average) was the best NQ rule so far: Sharpe 0.79 against
NQ buy and hold's 0.66, worst drop -22% against -35%, +102 points a trade; below the alpha bar. One length on one market
is one sample, so this batch checks whether the effect is broad. All three are LABELLED VARIANTS of fut_trend_50d
(designed after its result) and each is a counted trial. Rules, costs (NQ 1 point a side, ES 0.5; 2x/3x), window
(2020-01-02 to 2026-03-31; exam from 2026-04-01 sealed) and report lines are batch 68's; the book logic is imported.

Rules, fixed first (scripts/fut_trend2_batch70.py):
- fut_trend_50d_es: the same 50-session rule on ES, against a roll-aware ES buy and hold.
- fut_trend_20d: NQ, 20-session average.
- fut_trend_100d: NQ, 100-session average.
Reading written first: "broad" if all three are within 0.2 Sharpe of 0.79 AND each has a smaller worst drop than its
own buy and hold; otherwise the 50-day NQ result was a lucky length. ES points are also given as dollars and NQ-point
equivalents (30 NQ points = $600 = 12 ES points).

Three trials, ledger 393 -> 396, bar 3.8336 (unrounded 3.83364). Dry-run end to end on synthetic data first.

Expectations written first: published tests of moving-average timing on US index futures find similar results across
lengths of 50-200 days and weaker ones at 20 (more whipsaw). So fut_trend_100d 0.6-0.9, fut_trend_50d_es 0.6-0.9
(ES buy and hold ~0.6), fut_trend_20d 0.3-0.7. Likely reading: broad at 50-100 days, not at 20, so "broad" as defined
above probably fails on the 20-day book; none is expected to clear the alpha bar.

Batch 70 fingerprint: `5edf6a7bad460cce`

### Batch 69 result (runner, Dec 7 2026 2:12 PM ET; ledger 393, row by the runner; sample to 2026-11-30; bar 3.8318)

States: Form D 4,366 events (1,991 burning, 762 not, 1,613 no filing in reach; 1,805 repeat raisers, 2,561 first or
lone); 424B5 takedowns 17,434 (6,432 burning, 9,396 not, 1,606 no state); pool filings with both income and cash flow
143,527 (3,802 names, 2009-04 to 2025-06; 34,078 burning, 17,215 fast, 32,135 cash generating).

| book | events used (names) | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly (SPY 1.89) | PF by year mean / worst | worst drop | alpha t (3.83) | DSR | regimes | 3x costs | corr | lift | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| takedown_burn20_short | 3,735 (879) | 0.48 (0.40) | 9.5% | 1.70 | 1.14 / 0.81 (2020) | -39.9% | 1.59 | 0.25 | not robust | 0.27 | 0.82 w/ takedown20 | +0.11 | below (variant) |
| fastburn_filing20_short | 5,911 (921) | 0.38 (0.39) | 7.0% | 1.71 | 1.19 / 0.58 (2020) | -39.0% | 0.02 | 0.01 | not robust | -0.24 | 0.17 w/ formd_fastburn | - | below |
| cashgen20_long | 20,460 (1,769) | -0.51 (0.40) | 0.5% | 1.11 | 1.02 / 0.92 | -8.3% | -1.85 | 0.00 | not robust | -1.55 | - | - | below |
| formd_repeat20_short | 490 (238) | 1.61 (0.58) | 12.7% | 5.39 | 1.56 / 1.21 (2020) | -8.1% | 4.25 | 0.993 | robust 7/7, stress 3/3 | 1.33 | 0.75 w/ formd20 | +0.10 | kept (variant) |
| formd_nostate20_short | 192 (118) | 0.37 (0.39) | 4.2% | 2.83 | 1.50 / 1.03 | -8.2% | 1.30 | 0.22 | not robust | 0.35 | 0.42 w/ formd20 | -1.14 | not in data (variant) |

References (hindsight: true, 0 trials): takedown20_short 0.36 (to 2025-06), formd20_short 1.51 (to 2025-06),
formd_fastburn20_short 1.75 (to 2026-11). Stretch line: nothing at or above 1.8.

Reading. (A) The cash-burn state is not a signal on its own: at the filing itself fast burners read 0.38 and lose money
at 1x costs over the full sample (a -36% 2019 window), so the Form D notice is what carries the edge and the burn state
only sharpens it. The opposite side fails too (cash generators long -0.51), as every filing-day long has. The 424B5
filter reads 0.48, a lift inside the noise over a parent that never worked. (B) formd_repeat20_short is the finding:
a serial raiser (a second Form D within a year) reads 1.61 with PF 5.4, a -8% drop and every regime window positive,
from behaviour alone, no financial statements needed; it misses the pass only on return (12.7% a year on 7% gross, under
SPY's 14.3%), so it is kept (variant), no exam earned (lift +0.10 over formd20_short inside one SE, corr 0.75). It is
the same cash-hunger reading as the burn filter from a second source. (C) Form D events with no financials in reach
read 0.37 on 192 used events (not in data by the 200 minimum): the edge sits with the measured burners. Expectations
check: takedown_burn 0.48 (written 0.4-0.9, met, low end); fastburn_filing 0.38 (0.2-0.6, met); cashgen -0.51 (-0.5 to
0.3, at the floor); formd_repeat 1.61 (1.2-1.7, met); formd_nostate 0.37 (0.3-1.0, met, low end). Closed: the burn
state as a standalone filing signal, filing-day cash-generation longs, the burn filter on 424B5 takedowns. Open: does
"repeat AND fast burn" add up (a both-sources book), and does the repeat rule hold on the 8-K 3.02 raise (batch 71).

### Batch 70 result (runner, Dec 7 2026 2:16 PM ET; ledger 396, bar 3.8336; NQ and ES 1-minute 2020-01-02 to 2026-03-31; asset futures)

Nothing kept. By the reading written first the trend effect is **broad**: all three variants are within 0.2 Sharpe of
0.79 and each has a smaller worst drop than its own buy and hold.

| book | Sharpe (2020 on) | buy and hold Sharpe | return/yr (hold) | PF monthly | worst drop (hold) | 2022 (hold) | points/trade net | trades | alpha t | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| fut_trend_50d (batch 68, NQ) | 0.79 | 0.66 | 14.6% (17.6%) | 2.05 | -22.0% (-34.9%) | -4.4% (-32.3%) | +102 NQ | 95 | 1.40 | below |
| fut_trend_50d_es | 0.71 (±0.45) | 0.56 | 11.0% (13.0%) | 2.03 | -16.0% (-34.2%) | -11.6% (-18.1%) | +20.4 ES = $1,020 = 51 NQ-equiv | 100 | 1.15 | below |
| fut_trend_20d (NQ) | 0.61 (±0.44) | 0.66 | 11.7% (17.6%) | 1.77 | -27.2% (-34.9%) | -20.3% (-32.3%) | +44.5 NQ | 136 | 0.90 | below |
| fut_trend_100d (NQ) | 0.69 (±0.45) | 0.66 | 12.7% (17.6%) | 2.03 | -22.1% (-34.9%) | -15.9% (-32.3%) | +99.3 NQ | 84 | 1.20 | below |

ES buy and hold (roll-aware, new reference): Sharpe 0.56, 13.0%/yr, worst drop -34.2% (correlation with SPY 0.996).
All four clear the 30-point line (report only).

Expectation check: 100d 0.69 (written 0.6-0.9, met); ES 0.71 (met); 20d 0.61 (written 0.3-0.7, met); "broad probably
fails on 20d" (missed: 20d stayed within 0.2 and cut the drop, though its Sharpe is below buy and hold's).

Reading:
- **What is broad is the drawdown cut, not the Sharpe gain.** Every length and both markets cut the worst drop by a
  quarter to a half and lose less in 2022; every one gives up 2-6 points of return a year. Sharpe is 0.05-0.15 above
  buy and hold at 50-100 days and slightly below it at 20 days; none of these gaps is significant (alpha t 0.9-1.4
  against a 3.83 bar; SE about ±0.45).
- So the trend filter is a risk-control layer for a long index position, the classic result, not an edge that can meet
  the protocol. ES 50-day is the only one under the -20% drop guard (-16%), but its Sharpe (0.71) is far from 1.2.
- Futures search so far (batches 48-70, 31 rules): nothing kept. Scalps lose to costs; longer holds lose to direction;
  the only rules that beat buy and hold on risk are long-only trend filters, which give up return.

Against the goals: no contribution; ledger 396. Futures exam stays sealed.
## Batch 71: serial raisers across raise kinds, and joined to the burn state (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue)

Follows batch 69's finding (a second Form D within 365 days reads 1.61, kept (variant)). Script
scripts/serial_raise_batch71.py, four trials, ledger 396 -> 400, bar 3.8361. Same event book, pool and costs as
batches 62-69; repeat = the issuer had a qualifying event strictly before, within 365 days; state from
research/sec_xbrl/filings_batch43.csv (fast = burning and rate <= -0.25). Under 200 events used reads "not in data"
and the trial counts.
- serial_raise20_short: raise events of any kind (Form D, 8-K 3.02, 424B5 takedown; one a day a name) shorted when the
  issuer had a raise of any kind in the previous 365 days. A union, no parent on the ledger; exam only by passing.
- unreg_repeat20_short (variant): 8-K 3.02 with another 8-K 3.02 in the previous 365 days. Parent unreg_sale20_short.
- formd_repeat_fast20_short (variant): repeat Form D by a fast burner. Parent formd_fastburn20_short.
- formd_first20_short (variant): Form D with no other Form D in the previous 365 days (the complement of batch 69's
  repeat book). Parent formd20_short.
References, 0 trials, hindsight: true: formd20_short (batch 30), unreg_sale20_short (batch 24), formd_repeat20_short
(batch 69), formd_fastburn20_short (batch 65). Variants earn an exam if they reach the passes tier or beat their parent
by more than one SE. No blend; nothing replaces a tracked book.
Expectations, written first: serial_raise 0.9-1.3 (the 424B5 part dilutes it); unreg_repeat 1.2-1.6 (the drop guard is
the risk: the parent reads -31%); formd_repeat_fast 1.6-2.0 or not in data (the two readings overlap); formd_first
1.2-1.5 (under the parent if the repeat rule adds information, level with it if not).

Batch 71 fingerprint: `823695e5aa5ab3dd`

### Batch 71 result (runner, Dec 7 2026 2:34 PM ET; ledger 400, row by the runner; sample to 2026-11-30; bar 3.8361)

States: Form D 4,366 events, 1,805 repeat, 2,561 first or lone, 756 repeat by a fast burner; 8-K 3.02 12,228 events,
7,953 repeat; raises of any kind 33,394 (424B5 16,937, 3.02 12,091, Form D 4,366), 24,980 with a raise in the previous
365 days.

| book | events used (names) | gross | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly (SPY 1.89) | PF by year mean / worst | worst drop | alpha t (3.84) | DSR | regimes | 3x costs | corr w/ parent | lift | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| serial_raise20_short | 15,084 (2,338) | 50% | 1.34 (0.52) | 19.1% | 3.52 | 1.33 / 0.96 (2021) | -26.5% | 3.65 | 0.93 | not robust (5/7) | 0.78 | 0.49 w/ formd_repeat | - | kept |
| unreg_repeat20_short | 3,461 (1,092) | 37% | 1.59 (0.57) | 31.0% | 3.93 | 1.35 / 1.06 (2020) | -25.1% | 4.58 | 0.990 | robust 6/7, stress 3/3 | 1.23 | 0.90 w/ unreg_sale | +0.49 (< 1 SE) | kept (variant) |
| formd_repeat_fast20_short | 207 (131) | 3% | 1.66 (0.59) | 10.0% | 6.65 | 1.91 / 1.22 | -4.3% | 4.12 | 0.992 | robust 7/7 | 1.35 | 0.75 w/ formd_fastburn | -0.09 | kept (variant) |
| formd_first20_short | 788 (640) | 11% | 0.82 (0.44) | 8.2% | 2.69 | 1.30 / 1.05 | -7.7% | 2.73 | 0.70 | robust 7/7 | 0.70 | 0.82 w/ formd20 | -0.70 | close to goal (variant) |

References (hindsight: true, 0 trials): formd20_short 1.51, unreg_sale20_short 1.10 (both to 2025-06), formd_repeat20_short
1.61, formd_fastburn20_short 1.75 (to 2026-11). Stretch line: nothing at or above 1.8.

Reading. (A) The repeat rule is real on both raises: a second 8-K 3.02 within a year reads 1.59 with 31% a year (the
parent 1.10 / 18%), regime robust, alpha t 4.58 over the bar and DSR 0.99; first-time Form D sellers read 0.82 against
1.61 for repeaters, so the rule adds information rather than relabelling the parent. (B) Neither 3.02 book passes: both
carry a -25% worst drop (the 2020-21 squeeze, as the parent's -31%), which the pass tier's guard refuses; the lift over
the parent (+0.49) is inside one SE, so no exam is earned by the rule written first. (C) The union across all raise
kinds is the family's first many-name book above the goal line (1.34 on 2,338 names, 19%/yr) but it is cost-fragile
(halves at 4.3x), not regime robust and 424B5 takedowns are 52% of it; kept, not a candidate. (D) Repeat AND fast burn
reads 1.66 on 207 events: the two readings overlap rather than add (lift -0.09 over fast burners alone). Expectations
check: serial_raise 1.34 (written 0.9-1.3, above); unreg_repeat 1.59 (1.2-1.6, met, top); formd_repeat_fast 1.66
(1.6-2.0, met, low end); formd_first 0.82 (1.2-1.5, NOT met: under the range, so the repeat rule matters more than
written). Nothing replaces a tracked book. Next: the drop guard is the only thing between the 3.02 repeat book and a
pass, so batch 72 tests whether a shorter hold or the burn state cuts the drop (variants), and a hindsight mix with the
repeat leg in place of unreg_sale20_short.

## Batch 72: can the repeat 8-K share-sale short lose its drop, and the repeat leg in the mix (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue)

Follows batch 71 (unreg_repeat20_short 1.59, 31%/yr, regime robust, alpha t 4.58, DSR 0.99, blocked from a pass by its
-25% worst drop). Script scripts/repeat_drop_batch72.py, three trials, ledger 400 -> 403, bar 3.8379. Same event book,
pool and costs; the repeat book is rebuilt and checked against batch 71's stored series (corr >= 0.95) before anything
is scored, as are the mix parts against theirs.
- unreg_repeat10_short (variant): the same events held 10 sessions. Parent unreg_repeat20_short.
- unreg_repeat_burn20_short (variant): the same events kept for cash burners (batch 62 state, 400-day window). Parent
  unreg_repeat20_short.
- blend_v72 (HINDSIGHT): blend_v32's parts with unreg_repeat20_short in place of unreg_sale20_short, batch 3's blend
  rule; blend_v32 rebuilt on the same sample as the reference (no trial). Hindsight: the leg was chosen after its result.
References, 0 trials, hindsight: true: unreg_repeat20_short (batch 71), unreg_sale20_short (batch 24), blend_v32.
Variants earn an exam if they reach the passes tier or beat their parent by more than one SE; the mix never passes.
Expectations, written first: unreg_repeat10 1.2-1.6 with a drop of -12% to -20% (a pass needs both the drop and the
return to hold); unreg_repeat_burn 1.3-1.7, drop -20% to -30% (the burn state did not fix the parent's drop in batch
62); blend_v72 1.9-2.2 (v32 reads 1.92 on this sample; the repeat leg carries 31%/yr against 18%).

Batch 72 fingerprint: `630276e723486341`

## Batch 74: new inputs for NQ, the release calendar and ES against NQ (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures)

Why: seven futures rounds (batches 48-70, 31 rules) used NQ/ES prices alone and nothing passed. Toluwani chose "keep
searching, new inputs" (card, Dec 7 2:40 PM ET). This round adds inputs that are not the NQ price path. Same protocol,
same cost (NQ 1 point a side, ES 0.5 point a side; 2x/3x stress), window 2020-01-02 to 2026-03-31 (exam from 2026-04-01
sealed). Both rules are new, not variants. Script `scripts/fut_inputs_batch74.py` (selftest plants each effect and finds
it; a fake-data dry run of the whole run step passed). 2 trials, 403 -> 405 (after batch 72), Bonferroni bar 3.839.

- `fut_release_day_long` (overnight hold): long 1x NQ from the 15:59 close before a high-impact US release day (any
  high-impact 08:30 release, or the 14:00 "FOMC Statement") to that day's 15:59 close; same contract both ends (roll days
  skipped). Input: news_calendar.csv in the futures root (batch 48's file and definition). Tests the announcement
  premium (published for stocks). Drift control: 200 runs of as many random close-to-close days; beating 95% means the
  release days matter, not NQ's drift.
- `fut_es_nq_revert` (swing pair): at a close, if NQ's 5-session return minus ES's is >= +3%, short 1x NQ and long 1x ES
  at the next 09:30 opens (mirror at <= -3%); hold 5 sessions marked at each 15:59 close; each market charged its own
  cost; a roll ends the trade. Points reported in NQ-point equivalents per 1x NQ notional.
- Report lines: Sharpe, %/yr vs SPY and vs NQ buy and hold (roll-aware), PF monthly, worst drop, points per trade net and
  goal_30pts, hold_style, cost stress, regimes. < 200 days in market = "not in data".
- Expectations written first: release_day Sharpe 0.2-0.5 with points per trade gross 20-40 (about 25 release days a
  year is too few for a 1x book to pass; the drift control is the real test). Pair 0.0-0.4 (batch 48's intraday pair
  found the gap keeps widening; the multi-day version could differ). Neither is expected to pass the bar.
- Rates and dollar (FRED) wait for a later round: they publish late and need a written lag rule first.

Batch 74 fingerprint: `73f797d93d9cdcf5`

### Batch 72 result (runner, Dec 7 2026 2:46 PM ET; ledger 403, row by the runner; sample to 2026-11-30; bar 3.8379)

Rebuilds matched their stored series (formd 0.999, late_filer 0.995, unreg_sale 0.997, unreg_repeat 1.000). Of the
7,953 repeat 3.02 events, 5,327 are by cash burners (3,443 fast), 1,926 not, 700 without a filing in reach.

| book | events used (names) | gross | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly (SPY 1.89) | PF by year mean / worst | worst drop | alpha t (3.84) | DSR | regimes | 3x costs | corr w/ parent | lift | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| unreg_repeat10_short | 3,461 (1,092) | 24% | 1.36 (0.53) | 24.1% | 3.96 | 1.33 / 1.01 (2020) | -21.2% | 3.99 | 0.949 | not robust (5/7, stress 2/3) | 0.95 | 0.86 | -0.22 | kept (variant) |
| unreg_repeat_burn20_short | 1,937 (619) | 25% | 1.39 (0.53) | 28.6% | 3.28 | 1.34 / 0.98 (2020) | -28.1% | 3.69 | 0.952 | not robust (5/7) | 1.10 | 0.90 | -0.20 | kept (variant) |
| blend_v72 (hindsight) | mix | - | 1.99 (0.66) | 22.9% | 5.34 | 1.54 / 1.18 (2020) | -13.0% | 5.46 | 0.99998 | robust 6/7, stress 2/3 | - | - | +0.07 vs v32 | passes (hindsight), near stretch |

References (hindsight: true, 0 trials): unreg_repeat20_short 1.59 (drop -25%), unreg_sale20_short 1.10 (to 2025-06),
blend_v32 rebuilt 1.92 (22% a year, PF 5.47, drop -14%). Stretch line: blend_v72 1.99 (hindsight).

Reading. The -25% drop is intrinsic to the repeat 3.02 book: halving the hold cuts it only to -21% (still over the
guard) and costs 0.22 of Sharpe; the burn filter makes it worse (-28%) and loses regime robustness. Neither variant beats
the parent, so the repeat 3.02 family is mapped: unreg_repeat20_short stays kept (variant), the drop stands between it and
a pass, and the only honest fix is sizing inside a mix. In the mix it adds little: blend_v72 1.99 against blend_v32's
1.92 on the same sample (+0.07, far inside one SE; the two legs are 0.93 correlated), with the same drop and a
slightly higher return. It is on the ledger as hindsight, never a pass, and does not replace blend_v32 in paper.
Expectations check: repeat10 1.36 / -21% (written 1.2-1.6 and -12% to -20%: Sharpe met, drop just outside);
repeat_burn 1.39 / -28% (1.3-1.7 and -20% to -30%, met); blend_v72 1.99 (1.9-2.2, met, low end). Closed: hold-length
and burn variants of the repeat 3.02 book. Next: a price-state join on the kept raise events (batch 73).

## Batch 73: price state before the raise (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; variants)

A third reading of issuer cash hunger that needs no filing: the stock has already fallen. Script
scripts/price_state_batch73.py, four trials, ledger 405 -> 409, bar 3.8416. For each Form D and 8-K 3.02 event the
prior return is the pool close on the event day (or the last close before it) over the close 60 sessions earlier;
thresholds fixed now: fallen = at or below -20%, risen = at or above 0%; events in between are in neither book and are
counted. Same event book, pool and costs as batches 62-72.
- formd_fallen20_short / formd_risen20_short (variants of formd20_short).
- unreg_fallen20_short / unreg_risen20_short (variants of unreg_sale20_short).
References, 0 trials, hindsight: true: formd20_short (batch 30), unreg_sale20_short (batch 24). Under 200 events used
reads "not in data". A variant earns an exam if it reaches the passes tier or beats its parent by more than one SE;
nothing replaces a tracked book.
Expectations, written first: formd_fallen 1.5-1.9 (drop may widen: fallen names squeeze harder); formd_risen 0.8-1.3
(thinner, not gone: a Form D is a supply event whatever the tape); unreg_fallen 1.2-1.6 with a drop beyond -25%;
unreg_risen 0.6-1.0. If risen reads level with fallen, the price state adds nothing.

Batch 73 fingerprint: `21a3b27915a39f15`

### Batch 74 result (runner, Dec 7 2026 2:48 PM ET; ledger 405, bar 3.839; NQ and ES 1-minute 2020-01-02 to 2026-03-31; asset futures)

Nothing kept; both rules CLOSED.

| book | Sharpe (2020 on) | NQ hold | return/yr (SPY) | PF monthly (SPY) | worst drop | points/trade net | trades | alpha t | tier |
|---|---|---|---|---|---|---|---|---|---|
| fut_release_day_long | 0.16 (±0.40) | 0.66 | 4.1% (13.6%) | 1.35 (1.81) | -21.6% | +4.3 NQ | 400 | -0.44 | below |
| fut_es_nq_revert | 0.08 | 0.66 | 3.0% | 3.38 | -5.4% | -9.3 NQ-equiv | 19 (86 days) | 0.02 | not in data |

- Release days: the news file marks 468 sessions in the window as high-impact 08:30 or FOMC days (about 75 a year, not the
  ~25 written in the expectation), so the book is long NQ on a third of sessions. Gross +6.3 points a day against a
  random-day median of +9.8 (95th percentile 31.8): it beat only 41% of random runs. No announcement premium on NQ since
  2020. Sharpe halves at 2.2x costs; 2020 -14%, 2023 +39%.
- ES against NQ: a 3% five-session gap opened only 19 times (16 time exits, 3 rolls), under the 200-day floor. A smaller gap
  would be a new trial.
- Expectation check: release 0.16 (written 0.2-0.5, under); pair 0.08 (written 0.0-0.4, met but ungradable).
- Futures search total: nine rounds (batches 48-74), 33 rules, nothing kept. Inputs still untested: rates and the dollar
  (FRED, need a written lag rule).

## Batch 75: rates and the dollar as NQ inputs (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, swing)

Why: second "new inputs" round (Toluwani's card choice, Dec 7). Batch 74's release calendar and ES/NQ gap added nothing;
rates and the dollar were the inputs left. Script `scripts/fut_macro_batch75.py` (selftest checks the lag rule and finds a
planted effect; fake-data dry run of the whole run step passed). 2 trials, 409 -> 411, Bonferroni bar 3.843.

- Lag rule (written first; both series publish late): the decision at a session's previous 15:59 close uses only FRED
  observations dated at least 4 calendar days earlier for DGS10 (10-year yield, published the next business day) and
  10 calendar days earlier for DTWEXBGS (broad dollar, published weekly on Mondays for the week before). The 50-observation
  mean is computed on the series and read with the same lag. The fetch step downloads both if stale.
- `fut_rates_calm_long`: long 1x NQ while the known 10-year yield is below its 50-observation mean; flat otherwise.
- `fut_dollar_calm_long`: the same with the broad dollar index.
- Fills, marks, rolls and costs as batch 68's trend book (changes at the next 09:30 open; NQ 1 point a side; 2x/3x).
- HINDSIGHT: 2022 (rates and dollar up, NQ -32%) was known when these were designed, so both should look good in 2022 by
  construction. Extra report lines: Sharpe without 2022 against NQ hold without 2022, time in market, and correlation with
  the 50-day price trend filter (batch 68). A rule that only wins in 2022, or only repeats the trend filter (corr >= 0.7),
  is not a new input.
- Expectations: Sharpe 0.5-0.9 each with a smaller worst drop than holding; without 2022 below NQ hold's; neither passes
  the bar.

Batch 75 fingerprint: `ac93929bb3cbec38`

### Batch 73 result (runner, Dec 7 2026 3:20 PM ET; ledger 409, row by the runner; sample to 2026-11-30; bar 3.8416)

Price states: Form D 4,366 events, 2,516 with 60 sessions of pool history (816 fallen, 1,156 risen, 544 between;
quartiles of the prior return -29% / -3% / +21%); 8-K 3.02 12,228 events, 9,909 with history (3,064 fallen, 4,757
risen, 2,088 between; quartiles -27% / -2% / +22%). The 1,850 Form D events without 60 sessions of history are mostly
new listings and are in neither book.

| book | events used (names) | gross | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly (SPY 1.89) | PF by year mean / worst | worst drop | alpha t (3.84) | DSR | regimes | 3x costs | corr w/ parent | lift | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| formd_fallen20_short | 264 (202) | 4% | 0.87 (0.45) | 7.1% | 3.01 | 1.47 / 1.01 | -9.7% | 2.63 | 0.64 | not robust (5/7) | 0.72 | 0.55 | -0.64 | close to goal (variant) |
| formd_risen20_short | 723 (472) | 11% | 1.20 (0.50) | 11.4% | 4.19 | 1.52 / 1.05 | -11.7% | 3.46 | 0.94 | robust 7/7 | 1.04 | 0.80 | -0.32 | kept (variant) |
| unreg_fallen20_short | 1,181 (608) | 17% | 0.74 (0.43) | 13.1% | 2.16 | 1.19 / 0.72 (2020) | -25.8% | 2.74 | 0.62 | not robust (4/7, stress 1/3) | 0.68 | 0.64 | -0.36 | below (variant) |
| unreg_risen20_short | 3,193 (1,331) | 36% | 1.29 (0.52) | 20.7% | 3.30 | 1.33 / 0.93 (2020) | -23.3% | 3.59 | 0.93 | not robust (5/7) | 0.92 | 0.79 | +0.19 | kept (variant) |

References (hindsight: true, 0 trials): formd20_short 1.51, unreg_sale20_short 1.10 (both to 2025-06). Stretch line:
nothing at or above 1.8.

Reading. The expectation was wrong in direction: names that had already fallen 20% or more are the WEAKER shorts on
both raises (Form D 0.87 against 1.20 for flat-or-up names; 8-K 3.02 0.74 against 1.29, with the fallen half carrying
the squeeze: stress windows 1/3, down beta +0.36). The raise edge is fresh supply landing on a stock the market has not
yet punished, not a continuation of a decline; a fallen name that raises has often already priced the raise, and it
rebounds. Neither split beats its parent (the risen halves sit under the parents because the parents also hold the
history-less new listings, which the earlier batches showed carry a full share of the edge), so the price state adds
nothing usable and the family is closed. Expectations check: formd_fallen 0.87 (written 1.5-1.9, NOT met, opposite);
formd_risen 1.20 (0.8-1.3, met, top); unreg_fallen 0.74 (1.2-1.6, NOT met); unreg_risen 1.29 (0.6-1.0, NOT met,
above). Lesson for the family: the three hunger readings are not interchangeable: cash burn and repeat raising sharpen
the shorts, a prior price fall does the opposite. Closed: price-state splits of the raise events.

## Batch 76: reverse splits from Alpaca's corporate-actions feed (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; new data family)

The Form D and 8-K 3.02 families are mapped (batches 62-73), so the search returns to new data. A reverse split is the
corporate action of a company whose price is too low to keep its listing or to raise money: the same hunger read from
a different source; the published post-reverse-split drift is negative. Batch 28 touched it only through 8-K item 3.03
(a noisy proxy, below). Script scripts/reverse_split_batch76.py, four trials, ledger 411 -> 415, bar 3.8451, steps
fetch + run. Fetch: Alpaca data API v1 corporate actions, types reverse_split and forward_split, 2016-01-01 to the
sample end, paged, yearly windows (90-day pieces if refused), pool symbols only, written to research/alpaca_ca/splits.csv.
Event day = ex-date; entry at the close of the first session after it; pool bars are split-adjusted.
- rsplit20_short: short 20 sessions after a reverse split. No parent on the ledger.
- rsplit60_short: the same events held 60 sessions.
- rsplit_burn20_short (variant of rsplit20_short): reverse splits by cash burners (batch 62 state, 400-day window).
- fsplit20_long: long 20 sessions after a forward split (control; small positive published drift).
Same event book, pool and costs as batches 62-73. Reference, 0 trials, hindsight: true: formd20_short for correlation.
Under 200 events used reads "not in data" and the trial counts; if the feed returns no rows every book reads "not in
data" and the four trials count. A book earns an exam by passing; the variant also by beating rsplit20_short by more
than one SE.
Expectations, written first: rsplit20 0.6-1.2 with a drop beyond -20% likely (hardest-to-borrow names, squeeze risk);
rsplit60 0.5-1.0 with a deeper drop; rsplit_burn 0.9-1.4 (open question: the burn filter sharpened Form D only);
fsplit_long -0.3 to 0.5 (below).

Batch 76 fingerprint: `022ce789d1473acc`

## Batch 77: TB-ICT continuation rule on QQQ and NQ (Lab request c4ddb74b2d), registered Dec 7 2026, before it runs

Source: an approved "Ask the Lab" request (TB-ICT, 6 files: a summary of a third-party ICT-style NQ continuation
signal bot, its paper log, the submitter's real fills, and a mechanical rule written for testing). The Lab cannot
build intraday rules, so this script is hand-written: `scripts/tb_ict_batch77.py`. It tests the submitter's
mechanical rule (4_rule_to_test.txt) exactly, with every unstated detail fixed in the docstring before any return is
read. Two counted trials, 415 -> 417, bar 3.846:

- tb_ict_qqq: the rule as written. QQQ 5-minute bars from the 1-minute archive, 2011-04-01 to 2025-06-30, 1 bp a side.
- tb_ict_nq: the same rule on NQ front-month 5-minute bars, 2020-01-02 to 2026-03-31, 1 NQ point a side, tick 0.25
  (asset futures, hold style intraday).

Rule in brief: bias at 09:35 from the 60- and 15-minute charts (last body close beyond a confirmed 3-bar swing), trade
only when both agree. Setup 09:35-12:00: a 5-minute body close beyond the latest unbroken swing that leaves a fair value
gap; limit at the gap's midpoint, cancelled after 4 bars; stop 1 tick beyond the latest swing on the other side, kept
only if 0.07%-0.21% of price; half at 1R then break-even, rest at 2.2R or 15:55; 3 trades a day, stop after 2 losers;
risk 0.5% of equity a trade. Limits fill on a 1-tick trade-through; a bar touching stop and target is a stop.

Not replayed: the submitter's paper log and real fills (May-Nov 2026) sit inside the sealed windows (stocks from
2025-07-01, futures exam 2026-04-01 to 2026-10-22), so they are "not in data" for this test. Their own record, scored
on their posted prices only, is context, not evidence. The owner put TB-ICT on internal paper by his own decision
(Dec 7, 3:53 PM ET), labelled untested and not a pass; this test does not change that label either way.

Context, not a trial: Cervo (KH's project) already rebuilt the full ICT continuation model on the same NQ data and
found no paying rule on its 2024-2026 development years (three frozen finalists, -0.03R to -0.08R a trade). The
noise-band momentum model in the same summary is the family tested in batches 29 and 61 and gets no new trial here.

Expectations, written first: tb_ict_qqq -0.5 to 0.5 (below; 5-minute FVG retrace fills are adverse selection);
tb_ict_nq -0.5 to 0.6 (below), average under +0.1R net a trade.

Batch 77 fingerprint: `cba694145befebdf`

### Batch 76 result (runner, Dec 7 2026 3:34 PM ET; ledger 415, row by the runner; sample to 2026-11-30; bar 3.8451)

Fetch: 12 requests, all 200, yearly windows accepted; 6,766 split rows, 1,754 for pool symbols (1,483 reverse, 271
forward), 2016-01-04 to 2026-11-30, cached at research/alpaca_ca/splits.csv. Reverse splits by year: 51, 41, 38, 58,
58, 29, 90, 178, 258, 272, 409 (2016 to 2026: the count has risen eightfold since 2021); median ratio 1-for-12; 753 by
cash burners, 238 not, 491 without a filing in reach. Only 438 of 1,482 reverse-split events pass the book's price and
liquidity filters at entry ($2, $0.5m median daily dollar volume): most reverse splitters are below $2 the day they
split, which is the point of the split.

| book | events used (names) | gross | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly (SPY 1.89) | PF by year mean / worst | worst drop | alpha t (3.85) | DSR | regimes | 3x costs | corr | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| rsplit20_short | 438 (367) | 6% | 0.23 (0.39) | 5.1% | 1.55 | 1.32 / 0.86 (2025) | -35.3% | 0.87 | 0.17 | not robust (stress 1/3) | 0.26 | 0.09 w/ formd20 | below |
| rsplit60_short | 438 (367) | 18% | 0.36 (0.39) | 8.2% | 1.63 | 1.12 / 0.90 | -39.8% | 1.42 | 0.30 | not robust (stress 0/3, down beta +0.39) | 0.43 | 0.12 | below |
| rsplit_burn20_short | 205 (173) | 3% | 0.35 (0.39) | 5.1% | 2.21 | 1.45 / 1.03 | -9.4% | 1.21 | 0.18 | not robust | 0.32 | 0.44 w/ rsplit20 | below (variant) |
| fsplit20_long | 251 (208) | 4% | -0.13 (0.38) | 2.7% | 3.33 | 1.81 / 0.91 | -3.8% | -0.75 | 0.00 | not robust | -0.31 | - | below |

Reference (hindsight: true, 0 trials): formd20_short 1.51. Stretch line: nothing.

Reading. The published post-reverse-split drift does not survive the pool's own filters and costs: the names that
remain tradeable after a reverse split read 0.23 over 20 sessions and 0.36 over 60, with -35% to -40% drops (the
family squeezes in every stress window; the 60-session book's down beta is +0.39, the wrong sign for a short). The burn
filter cuts the drop (-9%) but not the noise (0.35, 205 events). Forward splits long read -0.13 (a hedged long on
companies that have already run). The feed itself is good (clean, yearly windows, 2016 on) and stays cached for other
corporate actions. Expectations check: rsplit20 0.23 (written 0.6-1.2, NOT met, under); rsplit60 0.36 (0.5-1.0, under);
rsplit_burn 0.35 (0.9-1.4, NOT met); fsplit_long -0.13 (-0.3 to 0.5, met). Closed: reverse splits (20 and 60 sessions,
burn variant) and forward splits long. Lesson: the raise filings carry an edge that the corporate action behind them
does not: the drift the literature reports lives mostly in names under $2, where the book cannot trade.

## Batch 77 result: TB-ICT continuation rule (Lab request c4ddb74b2d), Dec 7 2026

Runner, 3:58 PM ET, ledger 415 -> 417 (bar 3.846). Both books read "not in data": the written rule fires too rarely
(protocol needs 200 trading days). The trades it took lost. Chart (project files): research/intraday/batch77-tb-ict.png.

| Book | Trades | Per year | Win | Avg R gross / net | Sharpe 2020-on (1x / 2x / 3x) | Alpha t | Tier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| tb_ict_qqq (as written, 2011-07 to 2025-06) | 83 | 5.9 | 43% | -0.10 / -0.23 | -0.96 / -1.11 / -1.22 | -2.31 | not in data |
| tb_ict_nq (2020-01 to 2026-03) | 19 | 3.8 | 42% | -0.06 / -0.13 (-1.4 / -3.4 NQ pts) | -0.19 / -0.30 / -0.40 | -0.48 | not in data |

References: SPY same days 0.74 (QQQ window) and 0.59 (NQ window); NQ buy and hold 0.66. The book's monthly profit
factors (3.9 and 8.6) are T-bill months with no trades and say nothing about the rule; per-trade PF is 0.62 (QQQ)
and 0.80 (NQ). QQQ exits: 45 stops, 15 flat at 15:55, 12 half then break-even, 11 both targets. Median stop 0.17%.

Reading: the stacked filters (two-chart bias, 5-minute gap, 0.07-0.21% stop band, a pullback fill within 4 bars)
leave a few trades a year, against about 3 signals a day from the source bot on 1-minute charts. This written rule is
therefore not the bot, and what it does trade loses. Cervo's rebuild of the full model on the same NQ data reached the
same place (no paying continuation rule in 2024-2026). A 1-minute version of the rule would be a new counted trial and
needs the owner's yes. TB-ICT stays on internal paper by the owner's decision, labelled "owner veto: untested, not a
pass"; this result does not change that label.

### Batch 75 result (runner, Dec 7 2026 3:30 PM ET; ledger 411, bar 3.843; NQ 1-minute 2020-01-02 to 2026-03-31, FRED DGS10/DTWEXBGS lagged; asset futures)

Nothing kept.

| book | Sharpe (2020 on) | NQ hold | return/yr (hold) | PF monthly (SPY) | worst drop (hold) | 2022 (hold) | Sharpe ex-2022 (hold) | points/trade net | trades | alpha t | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_rates_calm_long | 0.81 (±0.46) | 0.66 | 16.6% (17.6%) | 3.17 (1.81) | -25.4% (-34.9%) | -4.7% (-32.3%) | 0.99 (1.13) | +163 NQ | 63 | 1.44 | below |
| fut_dollar_calm_long | 0.53 (±0.43) | 0.66 | 10.3% (17.6%) | 1.86 (1.81) | -28.7% (-34.9%) | -20.1% (-32.3%) | 0.93 (1.13) | +98 NQ | 65 | 0.67 | below |

- Rates calm: the best futures Sharpe so far (0.81, just above the 50-day trend filter's 0.79), +163 points a trade, beats
  SPY's return and PF, cost-proof (2 trades a month). It fails the drop guard (-25% in the 2020 covid fall, when yields
  were already low) and the alpha bar (t 1.44 vs 3.84; DSR 0.65). As written first, the gain is 2022: without 2022 it
  trails NQ hold (0.99 vs 1.13). Correlation with the trend filter 0.40, so it is a different timing, not a copy.
- Dollar calm: below NQ hold on Sharpe and return; lost 20% in 2022 (the lagged dollar turned late).
- Expectation check: rates 0.81 (written 0.5-0.9, met), dollar 0.53 (met, low end); "without 2022 below NQ hold" met
  for both; neither passes (met).
- Futures search total: ten rounds (batches 48-75), 35 rules, nothing kept. Both "new input" rounds done. Long-only
  timing filters (trend, rates) cut the 2022 loss but do not beat holding outside it; no rule has shown an edge in its
  entries that survives costs.

## Batch 78: dividend cuts, omissions, initiations and spin-offs from Alpaca's corporate-actions feed (registered Dec 7 2026 before any number is read; protocol v3.3 rules, v3.4 sample; auto queue; new data family)

The feed proved clean in batch 76; this batch reads its cash-flow actions. Script scripts/dividend_batch78.py, four
trials, ledger 417 -> 421, bar 3.8487, steps fetch + run. Fetch: types cash_dividend and spin_off, 2016-01-01 to the
sample end, paged, yearly windows (90-day pieces if refused), pool symbols, written to research/alpaca_ca/dividends.csv
and spinoffs.csv. Event day = ex-date (the feed carries no declaration date, so every dividend event is read after its
announcement; written down now, not fixed later); entry at the close of the first session after it.
- divcut20_short: a regular (not special, not foreign) cash dividend at least 25% under the issuer's previous regular
  rate, previous ex-date within 400 days; one event per issuer per 90 days.
- divomit20_short: an issuer with at least four regular dividends in the previous 400 days whose next ex-date did not
  come within 1.5 times its median gap; event = last ex-date + 1.5 gaps, only where that day is before the sample end;
  one per issuer per 365 days.
- divinit20_long: an issuer's first regular dividend in the feed with no dividend of any kind before it, on or after
  2017-01-01.
- spinoff60_long: the spun-off child held 60 sessions from the ex-date, where the child is in the pool.
Same event book, pool and costs as batches 62-76 (shorts pay 5%/yr borrow). Reference, 0 trials, hindsight: true:
formd20_short for correlation. Under 200 events used reads "not in data" and the trial counts; an empty feed reads
"not in data" for all four. A book earns an exam by passing.
Expectations, written first: divcut 0.5-1.0 (old news by the ex-date; the documented drift after cuts is slow);
divomit 0.4-0.9 or not in data; divinit_long -0.2 to 0.5 (hedged longs on names that have run read below so far);
spinoff60_long 0.2-0.8 or not in data (a few dozen pool children in ten years).

Batch 78 fingerprint: `5d43115395c0da9d`

## Batch 80: a trained model on NQ 1-second data (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, intraday)

Why: after ten futures rounds with no pass, Toluwani wrote "also for futures train on seconds data" (Dec 7). This batch
trains a model on the NQ 1-second windows batch 52 bought (09:30-11:30 and 15:00-16:00, 2020-01-02 to 2026-03-31; the
sealed exam folder is never read) and trades its calls. Script `scripts/fut_1s_model_batch80.py` (selftest: features
never read past the decision second, a quarter's own labels never change its predictions, a planted effect is found and
beats 95% of shuffled-label models, no effect beats none; a fake-data dry run of the whole run step passed).
2 trials, 421 -> 423, Bonferroni bar 3.850.

- Model: logistic regression with an L2 penalty (numpy), refit at the start of every calendar quarter on all earlier days
  only (walk-forward, at least 250 training days, so trading starts in 2021 and 2020 is training only). Features at the
  30th minute of the window: return so far, last-5-minute return, 1-second volatility, late volume share, gap to VWAP,
  position in the range, net side of heavy-volume seconds, and how straight the move was; the afternoon model adds the
  morning's return and the day's move to 15:00. Label: up or down from the entry to the window's last close.
- `fut_1s_model_am`: decide at 10:00:00; long if p >= 0.55, short if p <= 0.45; entry at the next second's open; stop
  0.35% (one tick slip); exit by 11:29:59.
- `fut_1s_model_pm`: decide at 15:30:00, same thresholds; stop 0.25%; exit by 15:59:59.
- Batch 52's fill rules, 1x notional, cost 1 NQ point a side (2x/3x stress); points a trade against the 30-point goal.
- Control (report only): the same walk-forward fitted on shuffled labels, 200 runs; the model must beat 95% of them on
  mean points a trade to count as having learned something. Also: out-of-sample hit rate, last model's weights.
- Expectations: hit rate 50-53%, Sharpe -0.3 to 0.4 each, beats 60-90% of shuffled runs; neither passes. Batch 52-64
  showed the first minutes carry a little information (entries beat random) but not enough to pay 2 points.

Batch 80 fingerprint: `f746cf87ce8746f4`

### Batch 78 result (runner, Dec 7 2026 5:05 PM ET; ledger 421, row by the runner; sample to 2026-11-30; bar 3.8487)

Fetch: 381 requests, all 200; 373,790 dividend rows, 66,836 for pool symbols (2,302 names, 729 special), 250 spin-off
rows (156 touching the pool, 78 children in it), 2016-01-04 to 2026-11-23, cached at research/alpaca_ca/dividends.csv
and spinoffs.csv. Events: 59,695 regular payments by 2,121 names; 1,317 cuts (201 in 2020, 60-90 a year since),
950 omissions (355 in 2020), 583 initiations (107 in 2017 falling to 21 in 2026), 76 children in the pool.

| book | events used (names) | gross | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly (SPY 1.89) | PF by year mean / worst | worst drop | alpha t (3.85) | DSR | regimes | 3x costs | corr w/ formd20 | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| divcut20_short | 1,131 (618) | 16% | -0.07 (0.38) | 2.5% | 1.98 | 1.24 / 0.91 (2022) | -15.1% | 0.30 | 0.02 | not robust (3/7) | -0.21 | 0.04 | below |
| divomit20_short | 626 (517) | 8% | -0.24 (0.39) | 1.8% | 1.65 | 1.50 / 0.80 (2021) | -16.5% | -0.51 | 0.00 | not robust | -0.34 | 0.04 | below |
| divinit20_long | 463 (463) | 7% | -0.01 (0.38) | 2.9% | 3.68 | 1.64 / 0.94 | -2.9% | -0.82 | 0.00 | not robust | -0.51 | - | below |
| spinoff60_long | 24 (22) | 1% | -0.12 (0.38) | 2.7% | 4.03 | - | -4.2% | -0.46 | 0.01 | not robust | -0.13 | - | not in data |

Reference (hindsight: true, 0 trials): formd20_short 1.51. Stretch line: nothing.

Reading. Dividend actions carry nothing at the ex-date on this pool: cuts -0.07, omissions -0.24 (the 2020 wave of
355 omissions sits in the recovery window, the book's worst), initiations long -0.01, spin-off children too few (24
tradeable). The hedged books are flat with small drops: not losers, just no signal left by the time the ex-date comes
(cuts are announced weeks earlier, and the feed has no declaration date). Expectations check: divcut -0.07 (written
0.5-1.0, NOT met); divomit -0.24 (0.4-0.9 or not in data, NOT met); divinit -0.01 (-0.2 to 0.5, met); spinoff not in
data (as written). Closed: dividend cuts, omissions, initiations, spin-off children. Lesson: a corporate action read
at its effective date is stale; the SEC filing is the first public mark and the only one that has paid here. Both
feed tables stay cached for later joins (for example a dividend-paying state as a filter).

## Protocol note (futures only), Dec 7 2026, 5:08 PM ET: the sealed futures exam window is opened

Toluwani chose "Yes, open May-Oct 2026" on a decision card (Dec 7, 5:08 PM ET) so that a rule can be fitted to the
TB-ICT signal log (every posted signal is dated May to Nov 2026). From batch 79 on, DAISY's sealed futures exam
window (2026-04-01 to 2026-10-22, bars and 1-second files) counts as **spent**: no futures rule can claim a clean
exam there any more. The futures exam is now forward paper. Nothing from 2026-10-23 on is ever loaded (Cervo's
holdout is untouched). Stock windows are unchanged.

## Batch 79: rule fitted to the TB-ICT signal log (Lab request c4ddb74b2d), registered Dec 7 2026, before it runs

His ask (Dec 7, 5:07 PM ET): fit a strategy more closely to the TB-ICT trade logs, since the signals came from a
bot; use the 1-second data for fills (5:07 PM ET). Script `scripts/tb_fit_batch79.py`. HINDSIGHT by construction.
Two counted trials, 423 -> 425, bar 3.851.

- Learn where the bot signals: an L2 logistic model on 18 fixed features of every 1-minute NQ bar from 09:30 to
  11:59, once per side. Positives are the continuation-model signal bars from the uploaded log; minutes near any
  other posted signal are dropped from the negatives. Fit on May 4 to Jul 31 2026, check on Aug 1 to Oct 22
  (report only: AUC, and how many of the bot's signals it finds within 2 minutes).
  - tb_fit_all: every continuation signal is a positive.
  - tb_fit_won: only the signals the bot scored as winners (his "trade logs that won").
- Calibrate the cutoff on the fit months only, so the rule fires about as often as the bot. No return is used.
- Trade the frozen rule: entry at the next 1-second open, stop 1 point beyond the nearest 1-minute swing at least 20
  points away (skip over 60), half off at 1R then break-even, the rest at 2R or 15:58. Day rules come from the bot's
  summary. Fills use 1-second bars from 09:30 to 11:30 and from 15:00 to 16:00, and 1-minute bars elsewhere (stop
  first). Risk 0.5% a trade, 1 NQ point a side.
- Counted test: 2020-01-06 to 2026-03-31, when the bot never traded. Scored v3.3; any tier carries "(hindsight)".
- Report only: alignment of the posted entries with our bars; the bot's own continuation entries replayed through
  these exits (does the exit engine reproduce its posted R?); both rules traded on the check months; feature weights.

The source's names stay out of the repo; the log is read from the live uploads folder and never committed.

Expectations, written first: check-month AUC 0.6-0.75 (the bot's zones are partly judgment); calibration replay
well under the posted +1.1R a trade; test Sharpe -0.5 to 0.5 for both (below), tb_fit_won no better than tb_fit_all.

Batch 79 fingerprint: `428c1d8e9cf56aeb`

## Batch 81: the "hungry issuer" composites (cash burn OR / AND repeat raise), registered Dec 7 2026, before it runs

Protocol v3.3 rules on the v3.4 sample (scripts/sample26.py, to 2026-11-30); auto queue. Three trials, ledger 425 -> 428,
Bonferroni bar 3.853 at 428. Script scripts/hungry_batch81.py (no fetch; Form D and 8-K 3.02 tables and the XBRL state
table already on the server).

Why: the two readings that sharpened the raise shorts both worked alone. Cash burn (batch 62/65) took the Form D short
from 1.51 to 1.60, and the fast-burn cut to 1.75 (passes, variant, exam passed, on paper). A repeat Form D inside 365
days (batch 69) read 1.61 but earned 12.7%/yr, under SPY. Their intersection for fast burners (batch 71) read 1.66 on
207 events. Left open: the union (a wider sleeve: does the edge survive more names?) and the plain intersection (any
burner who repeats: enough events to count?).

| book | selection | parent |
|---|---|---|
| formd_hungry20_short (variant) | Form D by a cash burner OR a repeat raiser | formd20_short |
| formd_burn_repeat20_short (variant) | Form D by a cash burner AND a repeat raiser (any burn rate) | formd_burn20_short |
| unreg_hungry20_short (variant) | 8-K item 3.02 by a cash burner OR a repeat raiser | unreg_sale20_short |

Rules unchanged: entry at the close of the first session after the filing, 2% a position, gross cap 50%, SPY hedge, hold
20 sessions, 10 bps a side, 5%/yr borrow; under 200 events used reads "not in data". References (0 trials, hindsight:
true, from stored series): formd20_short, formd_burn20_short, unreg_burn20_short, formd_fastburn20_short,
formd_repeat20_short, unreg_sale20_short, unreg_repeat20_short. Variants earn an exam at the passes tier or when above
the parent by more than one SE.

Expectations, written first: formd_hungry 1.3-1.6, drop -8% to -15%, events 1.5-2x the burn book (the repeat-only names
carry a lower return, so the Sharpe should land between the parent 1.51 and the burn book 1.60; a sleeve that wide with
the edge intact is the useful result, not a higher Sharpe). formd_burn_repeat 1.5-1.9 on 300-500 events, drop under -12%.
unreg_hungry 1.2-1.5 with a drop of -25% to -31%: both 3.02 parents carry the 2020-21 squeeze, so it is expected to miss
the drop guard as every 3.02 cut has. Stretch line: nothing expected at or above 1.8.

Batch 81 fingerprint: `a2c1896814515977`

## Batch 79 result: rule fitted to the TB-ICT signal log, Dec 7 2026 (hindsight)

Runner, 5:15 PM ET, ledger 423 -> 425 (bar 3.851). Both rules are below. Chart (project files):
research/intraday/batch79-tb-fit.png.

| Book (test 2020-01-06 to 2026-03-31) | Trades | Win | Avg R gross / net | NQ pts net | Sharpe 1x / 2x / 3x | Before costs | Alpha t | Tier |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| tb_fit_all | 1,255 (179/yr) | 50% | +0.005 / -0.055 | -1.9 | -0.71 / -1.48 / -2.25 | 0.08 | -1.83 | below |
| tb_fit_won | 578 (83/yr) | 50% | +0.013 / -0.042 | -1.5 | -0.33 / -0.80 / -1.27 | 0.14 | -0.85 | below |

References: NQ buy and hold 0.66, SPY 0.59 on the same days. tb_fit_won made money in 2022-2025 (+1.7%, +1.7%,
+3.8%, +4.8%) after losing in 2020-21. That is not significant (alpha t -0.85), and the regimes check fails.

Report-only findings:
- Alignment. Our 1-minute close at the posted signal minute sits a median 19 points from the posted entry; only
  39% are within 10 points. The posted entries are mostly limit prices at the zone, not the market at that minute.
- The model learns WHERE the bot signals. Check-month AUC is 0.73 (all) and 0.74 (winners), against 0.78 and 0.82
  on the fit months. The strongest weights are early in the session, the London read, being with VWAP and against
  the open, and room to the prior day's level. Still, it lands within 2 minutes of only 9 of 50 check-month signals.
- It does not learn WHY it wins. The bot's own 194 continuation entries, replayed at market through these exits,
  give -0.13R a trade (56 taken; the rest had no 20-60 point swing stop), against its posted +1.10R. The
  submitter's real market fills were +0.28R. The posted record leans on limit entries at the zone and the bot's
  own stop placement, which bars alone do not reproduce.
- On the check months (Aug-Oct 2026, report only): tb_fit_all made 23 trades at -0.12R; tb_fit_won made 9 trades
  at +0.40R, too few to mean anything.

Reading: a rule fitted to the bot's signals earns about zero before costs on six years of NQ, so it gives no edge
after costs. Whatever the bot earns comes from parts the log does not record: entry price at the zone, stop
choice and judgment. The TB-ICT line in DAISY is closed. It stays on internal paper by the owner's decision.

## TB-ICT replay at posted prices (report only, 0 trials), registered Dec 7 2026

Toluwani (Dec 7, 5:43 PM ET): keep going until we find out WHY the TB-ICT bot works, and try to beat it. Round 1
(`scripts/tb_replay_report.py`, report only, no ledger change) replays every posted signal from May 4 to Oct 22 2026
at its own limit price, stop and posted exit, on 1-second bars where stored. It asks four things: did the limit
fill within 20 minutes, did the stop or the exit come first, what did a market-order follower get, and how far did
filled trades go against or for the bot (MAE/MFE in R). Grouped by model, month and posted result. Nothing is
fitted or selected. The futures exam window was already spent by his yes (batch 79).

TB-ICT replay report fingerprint: `4e54ff55bdf3b528`

### Batch 80 result (runner, Dec 7 2026 5:12 PM ET; ledger 423, bar 3.850; NQ 1-second windows 2020-01-02 to 2026-03-31; asset futures)

Nothing kept; both models CLOSED.

| book | Sharpe (2021 on, T-bills 2020) | return/yr (SPY) | worst drop | points/trade gross / net | trades | win rate | OOS hit rate on calls | beats shuffled | alpha t | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| fut_1s_model_am | -1.05 | -0.8% (13.6%) | -14.2% | -6.1 / -8.1 | 454 (93% long) | 39% | 52.0% | 5% | -2.94 | below |
| fut_1s_model_pm | -0.69 | 1.3% | -5.5% | -2.2 / -4.2 | 310 (31% long) | 38% | 47.7% | 8.5% | -1.75 | below |

- The models learned almost nothing: out-of-sample hit rates 50.2% (am, all days) and 48.2% (pm), and the trades did worse
  than 91-95% of models fitted to shuffled labels. The morning model mostly learned "NQ tends to rise" (const weight
  +0.14, 93% of calls long) and its 0.35% stop cut half the trades (233 of 454 stopped) before the drift paid.
- Before costs both are negative (Sharpe -0.78 and -0.36), so cost is not the reason.
- Expectation check: hit rate 50-53% (am met, pm under); Sharpe -0.3 to 0.4 (both under); beats 60-90% of shuffled runs
  (both far under). 
- Futures search total: eleven rounds (batches 48-80), 37 rules, nothing kept. The 1-second windows have now been used by
  11 hand-written scalp rules and a trained model; none found a usable signal in the first 30 minutes of a window.

## NQ legs map (report only, 0 trials; registered Dec 7 2026 before it runs)

Toluwani (Dec 7 6:00 PM ET): "there's usually a 100+pt move in a direction over each session, try timing/calculating
when it's gonna happen and in which direction and making plays from this, could be long over the day". Step 1 is a map,
not a rule: `scripts/nq_legs_map.py` finds each NQ session's biggest one-way leg (09:30-15:59, 1-minute closes, front
month, 2020-01-02 to 2026-03-31) and reports how often it is 100+ points (and its size in %), when it starts and ends
(30-minute bins), how often a 100+ point leg is still ahead at 10:00, and how often clues known beforehand match its
direction: at 09:30 the gap, the overnight move and range, the prior day's direction, release days; at 10:00 the first
half hour's direction and range. The trap written first: a leg is only known afterwards, so "matches the leg" is not
tradable; the 10:00-to-close column is what a rule could use, and ~50% means no call. Selftest checks the leg finder
against brute force. Rules that try to call the leg (step 2) are registered after this map, as counted trials.

NQ legs map fingerprint: `fa8faaaaeaf943d7`

### TB-ICT replay, round 1 result (report only), Dec 7 2026

The runner replayed 263 posted signals from May 4 to Oct 22 at their own limit, stop and posted exit, using
1-second bars where stored (fingerprint 4e54ff55bdf3b528).

- **Fills.** 80% of limits filled within 20 minutes. The 54 that never filled include **51 posted wins**. Posted
  losses filled 99% of the time; posted wins filled only 64%. The record therefore counts many wins whose entry
  price was never traded.
- **Filled trades.** With no break-even move, they average +0.02R gross (-0.04R net), against +0.50R posted for
  the same trades. Posted losses reproduce exactly (91 of 92 hit the stop). Of the filled posted wins, 70 of 90
  reached the exit first and 18 hit the stop first. Of the 27 filled break-even rows, 20 hit the full stop in this
  replay, which ignores the bot's break-even move.
- **Market follower.** Entering at the posting minute's open with the same stop and exit averages +3.2 points
  gross, against +34 points posted.
- **Paths.** The median filled trade goes the full 1R against before resolving (median MAE 1.0R, MFE 0.7R).
  It resolves within about 5 minutes.
- **Months.** May to August show about 0R on filled trades; October shows +0.47R net (17 filled).

Reading so far: most of the posted edge comes from scoring signals whose limit never filled, and those were the
trades that ran straight away. Round 1b repeats the replay with the bot's stated management (half off at 1R, stop
to the entry). That is fair to its break-even rows before any conclusion is drawn.

TB-ICT replay report fingerprint (round 1b): `51eed607c17f4763`

### TB-ICT at "signal validated" (report only, 0 trials), Dec 7 2026

Toluwani (Dec 7, 6:17 PM ET): the point is to enter when the bot posts SIGNAL VALIDATED. The uploaded log has one
time per signal, and it is not the validation time. The validation messages, with exact timestamps, zone, stop, T1
and final target, are in the reference Discord export inside the Cervo repository (data use agreed with KH). There
are 96 unique validated signals from Jul 21 to Oct 16 2026. They were replayed in the cloud on Cervo's 1-minute NQ
bars (front month, nothing from Oct 23 on), with a stop first when one minute touches both, and 1 NQ point a side.
The extraction and replay scripts and the per-signal output are kept in project files, not in this repo.

| Entry rule | Signals | Avg R gross / net | Win | Per-trade PF | t |
| --- | --- | --- | --- | --- | --- |
| Market at the next minute's open after validation, bot's exits (half at T1, break-even, final target) | 95 | +0.04 / -0.01 | 56% | 0.99 | -0.05 |
| Same entry, all out at T1 | 95 | +0.12 / +0.08 | 55% | 1.19 | 0.6 |
| Price printed in the message as "price now" (47 subscriber posts), bot's exits / all at T1 | 47 | net +0.04 / +0.09 | 57% | - | - |
| Limit at the zone's midpoint, live 20 minutes after validation (84% fill), bot's exits | 81 | -0.14 / -0.19 | 48% | 0.66 | - |

The market entry is a median 14.5 points beyond the zone's middle, which matches the submitter's 12.75-point
slippage. By month (bot's exits, net): Jul -0.11, Aug +0.09, Sep -0.09, Oct +0.11. The 90% resampling range of the
two main rows is about -0.2R to +0.2-0.3R.

Reading: at the moment the bot validates, its trades are a coin flip around break-even after costs. The posted +1R
comes from booking entries at prices that a follower at validation does not get (zone prices, and limits that never
fill on the runaway winners). The submitter's own +0.28R (market, before commission) sits inside this range's upper
end. No rule is changed and nothing is counted. Next: look for which validated signals do pay (grade, regime, time,
slippage) on this sample, and test anything found on 2020-Mar 2026 as counted hindsight trials.

### NQ legs map result (runner, Dec 7 2026 6:04 PM ET; report only, 0 trials; 1,483 NQ sessions 2020-01-03 to 2026-03-31)

- Biggest one-way leg of the session (09:30-15:59): median 208 points (1.35%); 100+ points on 92% of sessions (81-83% in
  2020-21, 94-100% since 2022); up legs 52%. 59% of legs start before 10:00 (872 in the 09:30-09:59 bin) and most end in
  the last half hour (538 in 15:30-15:59). A 100+ point leg is still ahead at 10:00 on 88% of sessions.
- Direction clues against the 10:00-to-close move: gap 50.9%, overnight move 51.8%, prior day 48.4%, first half hour
  53.4% (against the whole leg: 50.1%, 50.7%, 47.6%, 60.9%; the leg column is not tradable).
- Size clues: after a high-tercile overnight range 98% of sessions still have a 100+ point leg after 10:00 (low tercile
  75%); first half-hour range high tercile 97.8% (low 74.1%). Release days: 93.5% vs 91.7%, median 228 vs 202 points.
- Reading: the size of the day's move is predictable, its direction is close to a coin flip; the first half hour is the
  only clue with a lean. Chart research/futures/nq-legs-map.png.

## Batch 82: follow the first half hour into the big NQ move of the day (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, intraday)

Designed from the legs map above (hindsight on the clue; each rule a counted trial). Script `scripts/fut_first30_batch82.py`
(selftest: planted carry-on found, wide filter uses earlier days only and trades about a third of days; fake-data dry
run of the whole run step passed). 2 trials, 428 -> 430, Bonferroni bar 3.854.

- `fut_first30_follow`: at 10:00 trade in the direction of 09:59 close vs 09:30 open; entry at the 10:00 bar's open; stop
  at the other end of the 09:30-09:59 range, clipped to 0.3%-1.2%; exit at the 15:59 close; 2x notional; every day.
- `fut_first30_follow_wide`: the same, only when the first half hour's range (% of open) is at or above the 67th
  percentile of the previous 60 sessions.
- NQ 1 point a side (2x/3x stress); points a trade against the 30-point goal; NQ buy and hold beside SPY.
- Expectations: 53% direction with ~150 points of movement left gives roughly +5 to +15 points a trade gross before stops;
  Sharpe 0.0-0.5 for both; the wide version bigger points, fewer trades; neither passes the bar.

Batch 82 fingerprint: `3d25989c0ece74ac`

## Batch 83: TB-ICT round 3, early and tight, out at 1R (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, intraday; lab c4ddb74b2d)

HINDSIGHT: both changes come from the 96 validated signals (section "TB-ICT at signal validated"): all out at T1 beat the
bot's own exits (+0.08R vs -0.01R), and signals in the first 30 minutes with stops of 45 points or less did best (small,
noisy slices). Script `scripts/tb_fit2_batch83.py` (selftest: batch 79 settings restored after each book, no all-at-1R
trade above +1R, early/tight filter holds). 2 trials, 430 -> 432 (after batch 82, 428 -> 430), Bonferroni bar 3.855.

- Signals: batch 79's `tb_fit_all` model unchanged (18 features, L2 logistic fitted May 4 - Jul 31 2026, same cutoff),
  same fills (1-second bars where stored, else 1-minute; 1 NQ point a side; 2x/3x stress), risk 0.5% a trade, day rules.
- `tb_t1_all`: all out at 1R (no break-even runner); stop and entry as batch 79.
- `tb_t1_early_tight`: as `tb_t1_all`, only signal bars starting 09:30-09:59 and stops of 20-45 points.
- Test 2020-01-06 to 2026-03-31; tiers carry "(hindsight)". Report only: Aug-Oct 2026 check months (already used).
- Expectations: batch 79 traded about 0 before costs, so a different exit alone should not create an edge: Sharpe -0.5
  to +0.3 for both; early_tight has far fewer trades (may read "not in data"); neither passes the bar.

Batch 83 fingerprint: `c1bf5eaaab8b3ba3`

### TB-ICT replay round 1b result (runner Dec 7 2026, 6:08 PM ET; report only, 0 trials)

The bot's own management (half off at 1R, the rest to break-even) does not rescue the posted-price replay: filled trades
-0.051R net with management vs -0.038R without (263 signals, 80% filled; continuation -0.12R, reversal -0.00R). Posted
wins still fill only 64% and posted stops 99%. October was the one good month (+0.43R, 17 filled), too few to lean on.
The picture is unchanged: the posted record depends on limit fills that the tape mostly does not give on the winners.

### Batch 82 result (runner, Dec 7 2026 6:22 PM ET; ledger 430, bar 3.854; NQ 1-minute 2020-01-02 to 2026-03-31; asset futures)

Nothing kept (hindsight-designed from the legs map).

| book | Sharpe | return/yr (SPY / NQ hold) | PF monthly | worst drop | pts/trade gross / net | trades/yr | win rate | corr NQ | alpha t | 2x / 3x cost Sharpe | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_first30_follow | 0.51 (±0.43) | 13.2% (13.6% / 17.6%) | 1.67 | -33.3% | +6.1 / +4.1 | 249 | 40.5% | 0.00 | 1.45 | 0.24 / -0.04 | below |
| fut_first30_follow_wide | 0.13 (±0.40) | 3.6% | 1.29 | -42.0% | +5.0 / +3.0 | 85 | 44.0% | -0.01 | 0.36 | 0.00 / -0.13 | below |

- Every-day follow: small, real-looking lean (+6 points gross, PF per trade 1.09) with zero correlation to NQ (it made
  +33% in 2022 when NQ lost 32%) and 0.44 with Cervo-style noise_ref. Half the trades end at the stop (797 of 1,551);
  median trade -38 points, so the profit is a few big trend days. Too thin: halves at 1.9x costs, alpha t 1.45, drop -33%.
- Wide-days filter made it worse (0.13): wide first half hours have bigger moves but no better direction.
- Expectation check: +5 to +15 gross (met, low end); Sharpe 0.0-0.5 (every day 0.51, at the top; wide 0.13); wide
  bigger points (missed); neither passes (met).

## Batch 84: variations of the first-half-hour follow (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, intraday)

Toluwani (Dec 7 6:27 PM ET): "queue up other variations of this strat". All five are LABELLED VARIANTS of batch 82's
fut_first30_follow (0.51, +6.1 points gross, corr 0 with NQ), chosen after its result; each a counted trial. Script
`scripts/fut_first30v_batch84.py` (batch 82's engine; selftest checks the fixed stop, the strong-day filter, the mix's
1x sizing and that planted effects are found; fake-data dry run passed). 5 trials, 432 -> 437, Bonferroni bar 3.863.

- `fut_first15_follow`: decide at 09:45 on the first 15 minutes.
- `fut_first60_follow`: decide at 10:30 on the first hour.
- `fut_first30_wide_stop`: stop fixed at 1.2% (batch 82 stopped out half its trades).
- `fut_first30_strong`: only when the first half hour moved at least 0.4% from the open.
- `fut_first30_mix`: half the capital in batch 82's rule (1x), half in NQ held long (roll-aware buy and hold).
- Expectations: 09:45 and 10:30 within 0.3 of 0.51; wide stop 0.3-0.6; strong days fewer trades, bigger points
  (+10-25 gross), Sharpe 0.2-0.6; mix Sharpe 0.7-0.9 with a smaller drop than NQ hold (two uncorrelated parts). None
  expected to reach the alpha bar.

Batch 84 fingerprint: `da73992863d41961`

## Batch 85: first-half-hour follow aimed at a higher win rate and more points (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, intraday)

Toluwani (Dec 7 6:30 PM ET): "aim for a higher win rate and more points per trade" (batch 82: 41% winners, +6.1 points
gross). Three LABELLED VARIANTS of batch 82's fut_first30_follow, chosen after its result; each a counted trial. Script
`scripts/fut_first30x_batch85.py` (batch 82's engine plus a bar-by-bar exit with target and breakeven; selftest checks
target fills one tick through, breakeven, stop slip, planted effects; fake-data dry run passed). 3 trials, 437 -> 440
(after batch 84), Bonferroni bar 3.869.

- `fut_first30_confirm`: only when 10:00-10:29 moved the same way as 09:30-09:59; enter 10:30; stop at the other end of
  the 09:30-10:29 range (0.3%-1.2%); exit 15:59.
- `fut_first30_target`: batch 82 plus a 0.6% profit target (resting limit, one tick through).
- `fut_first30_breakeven`: batch 82, stop moved to entry once 0.4% in favour.
- Stop is checked before target inside a minute (conservative). 2x notional, NQ 1 point a side (2x/3x).
- Expectations: confirm win rate 45-50%, +8-15 points gross, fewer trades; target win rate 45-55% with points capped
  (+3-8); breakeven win rate about the same (scratches count as small losses), fewer -100+ losers; Sharpe 0.2-0.6 each;
  none reaches the bar. Win rate and points per trade pull against each other: a target lifts one and caps the other.

Batch 85 fingerprint: `4fdd4703aa05f451`

### Batch 81 result (runner, Dec 7 2026 5:18 PM ET; ledger 428, row by the runner; sample to 2026-11-30; bar 3.8527)

States: 4,366 Form D events in the pool, 1,991 burning (1,502 fast, 481 slow), 1,805 repeats, burn OR repeat 2,802,
burn AND repeat 994; 12,228 8-K 3.02 events, 7,206 burning, 7,953 repeats, burn OR repeat 9,832.

| book | events used (names) | gross | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly (SPY 1.89) | PF by year mean / worst | worst drop | alpha t (3.85) | DSR | regimes | 3x costs | corr w/ parent | lift | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **formd_hungry20_short** | 846 (432) | 12% | **1.67 (0.59)** | 17.9% | 5.22 | 1.54 / 1.20 (2025) | -10.9% | 4.71 | 0.996 | robust 7/7, stress 3/3 | 1.40 | 0.93 (formd20 1.51) | +0.16 | **passes (variant), EXAM EARNED** |
| formd_burn_repeat20_short | 283 (165) | 4% | 1.53 (0.56) | 10.6% | 6.18 | 1.65 / 1.25 | -6.3% | 4.02 | 0.989 | robust | 1.30 | 0.76 (formd_burn 1.60) | -0.07 | kept (variant): return under SPY |
| unreg_hungry20_short | 4,228 (1,287) | 41% | 1.32 (0.52) | 25.9% | 3.19 | 1.29 / 0.88 (2020) | -30.4% | 4.28 | 0.971 | not robust (4/7) | 1.07 | 0.96 (unreg_sale 1.10) | +0.22 | kept (variant): drop, regimes |

References (hindsight: true, 0 trials, stored series on this sample): formd20_short 1.51, formd_burn20_short 1.60,
formd_fastburn20_short 1.75, formd_repeat20_short 1.61 (12.7%/yr), unreg_sale20_short 1.10, unreg_burn20_short 1.23,
unreg_repeat20_short 1.59 (drop -25%). Stretch line: nothing at or above 1.8. Corr since 2020: formd_hungry with
formd_burn 0.94, formd_fastburn 0.84, formd_repeat 0.82; the Form D and 3.02 families 0.35-0.49.

Reading. formd_hungry20_short is the first Form D variant that widens the sleeve and keeps the edge: 846 events used and
12% gross against the fast-burn book's roughly 7% gross, Sharpe 1.67 between the fast-burn 1.75 and the burn 1.60, return
17.9%/yr above both (fastburn 14.5%), drop -10.9%, PF above 1.2 in every year since 2020. It is pre-registered and
hindsight-free (the two readings were each found in earlier batches, but the union was written down before this run),
so by the batch 65 rule it earns an exam (below). Expectations check: formd_hungry 1.67 (written 1.3-1.6, ABOVE the
range: the union did not dilute, the repeat-only names added return rather than noise), drop -10.9% (met), events
1.5-2x (met, 2.1x). formd_burn_repeat 1.53 (1.5-1.9, met) on 283 events (300-500, under), 10.6%/yr: the intersection
is too small to earn SPY's return; kept, no exam (lift -0.07). unreg_hungry 1.32 with -30.4% (as written: the 3.02
squeeze stays whatever the cut). The 3.02 family is now mapped end to end: every cut keeps the 2020-21 drop, so it
stays a kept sleeve, never a pass. Next on this line: the exam, then paper if it passes, then hold-length variants
(batch 86) to size the sleeve.

## Exam of formd_hungry20_short (registered Dec 7 2026 before any number is read; report only, 0 trials)

Batch 81's hungry-issuer variant of the Form D short (1.67, passes (variant), pre-registered) earned an exam by the
rule written before batch 65 ran. Script scripts/exam_hungry.py (selftest passes), one look, nothing selected. No sealed
window (protocol v3.4); July 2025 to November 2026 was formd20_short's one holdout look, so no step is out of sample;
the forward paper record is the final exam. The book is rebuilt first and must match batch 81's stored series within
1e-5 or nothing is scored.
Pass marks:
1. halves: events split by ticker (sha256 even/odd); each half's 2020-on Sharpe >= 0.35 and alpha t >= 1.0.
2. costs: at 3x trading costs Sharpe >= 1.0 and excess return positive.
3. deflated Sharpe at the ledger count when the exam runs (428 or more) >= 0.95.
4. regimes: the every-regime rule (>= 75% of windows positive, >= 60% of stress windows, |down beta| <= 0.3).
5. selection neighbours: filing window 300 and 500 days (instead of 400) at repeat window 365; repeat window 180 and
   730 days (instead of 365) at filing window 400; every neighbour keeps a 2020-on Sharpe >= 1.0.
6. drop: 2020-on worst drop >= -20%.
7. parent: the remainder, Form D filers neither burning nor repeating (no-state names included), rebuilt, reads under
   0.8 since 2020; correlation with formd20_short reported, not marked.
8. equal weight: 2020-on Sharpe above RSP's over the same days, when RSP is in data.
Informational, not a step: Sharpe before 2025-07-01 and from then on (seen for the parent, not a holdout).
Verdict: exam passed = every step with data passes; the tier stays passes (variant); a passed exam makes the book a
candidate beside formd20_short, formd_burn20_short and formd_fastburn20_short, not a replacement, and a paper-track
entry follows.
Expectation written first: halves, costs (1.40 at 3x in batch 81), DSR (0.996 at 428), regimes (7/7) and drop (-10.9%)
should hold. Step 5: the filing-window neighbours moved little in exam_burn and exam_fastburn and should again (both
>= 1.4); the repeat-window neighbours are the real test: 180 days drops repeats and should sit near the burn book
(1.5-1.7); 730 days adds older repeats and may dilute toward the parent (1.3-1.6, still over 1.0). Step 7: the
remainder (1,564 events, neither reading) should read under 0.8; batch 69's formd_nostate was "not in data" and
batch 62's noburn book read low, so a remainder near 0.5-0.9 is likely, and 0.8 is the mark. If step 7 fails, the
reading is "the union adds little over the plain Form D short", and the book stays a variant without an exam pass.

Exam hungry fingerprint: `cafa0bfbed173db5`

## Batch 86: how long to hold the hungry-issuer Form D short (registered Dec 7 2026, before it runs; protocol v3.3 rules, v3.4 sample; auto queue)

Two trials, ledger 440 -> 442, Bonferroni bar 3.861 at 442. Script scripts/hungry_hold_batch86.py (selftest passes; no
fetch; selection is batch 81's own code). Queued after the exam of formd_hungry20_short.

Why: every Form D book holds 20 sessions because batch 22 fixed that for the first event books; nothing has asked
whether the drift is spent earlier or runs on. Same events as formd_hungry20_short (Form D by a cash burner OR a repeat
raiser), same sizing (2% a position, gross cap 50%, SPY hedge, 10 bps a side, 5%/yr borrow).

| book | hold | parent |
|---|---|---|
| formd_hungry10_short (variant) | 10 sessions (half the exposure) | formd_hungry20_short |
| formd_hungry40_short (variant) | 40 sessions (twice the exposure, gross about 24%) | formd_hungry20_short |

References (0 trials, hindsight: true, stored series): formd_hungry20_short (batch 81), formd20_short (batch 30).
Variants earn an exam at the passes tier or above the parent by more than one SE; under 200 events used reads "not in
data" (not expected: the events are the parent's 846).

Expectations, written first: hold 10 Sharpe 1.3-1.7 with 10-14%/yr and a drop under -8% (if the first two weeks carry
most of the drift the Sharpe holds and the return falls); hold 40 Sharpe 1.4-1.7 with 20-26%/yr and a drop of -12% to
-18% (the second month adds a little drift and more squeeze risk). A hold-40 book at the passes tier inside the drop
guard would be the sized sleeve for paper; a hold-10 book above 1.67 would say the edge is in the first days. Stretch
line: nothing expected at or above 1.8.

Batch 86 fingerprint: `748cd81501c01c66`

### Batch 83 result (runner Dec 7 2026, 6:25 PM ET; ledger 432; hindsight)

Both below. `tb_t1_all`: 1,353 trades 2020-01 to 2026-03, 50% winners, 0.00R gross / -0.06R net a trade, recent WF Sharpe
-0.84 (SE 0.47) vs SPY 0.59, -3.6%/yr vs SPY 13.6%, monthly PF 0.72, worst drop -30%, alpha t -2.24, DSR 0.0001.
`tb_t1_early_tight`: 970 trades, +0.01R gross / -0.06R net, Sharpe -0.70, -1.8%/yr, PF 0.85, drop -24%, alpha t -1.71.
Only 2025 is positive for both (+0.03R / +0.05R). Neither near 30 points a trade (-2.0 / -1.9 net). Check months
Aug-Oct 2026 (already used): -0.10R (23 trades) / -0.23R (12). NQ buy and hold 0.66. As expected: the exit and the
early/tight filter do not create an edge on signals that are a coin flip at entry. Chart
research/intraday/batch83-tb-t1.png (project files).

### Batch 84 and 85 results (runner, Dec 7 2026 ~6:40-6:55 PM ET; ledger 437 then 440, bars 3.863 / 3.869; NQ 1-minute 2020-01-02 to 2026-03-31; asset futures)

Nothing passes; fut_first60_follow is "close to goal" (first futures rule to get there). All are labelled variants of
batch 82 (hindsight). Monthly return is at the tested size: 2x notional = 0.5 NQ contract per $100k (0.25 for the mix's
rule half plus 0.125 of NQ hold); none is near the 1.2x-a-month stretch line.

| book | Sharpe | return/yr (SPY 13.6%) | ~%/month per $100k | PF monthly (SPY 1.81) | worst drop | win rate | pts gross / net | trades/yr | alpha t | 2x / 3x cost | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_first15_follow (09:45) | 0.67 | 18.7% | 1.4% | 1.99 | -45.5% | 35.6% | +8.8 / +6.8 | 249 | 1.72 | 0.41 / 0.16 | below |
| fut_first60_follow (10:30) | 0.89 (±0.47) | 24.2% | 1.8% | 2.32 | -25.9% | 47.7% | +7.9 / +5.9 | 249 | 2.47 | 0.61 / 0.34 | close to goal |
| fut_first30_wide_stop (1.2%) | 0.29 | 7.2% | 0.6% | 1.33 | -42.8% | 50.7% | +4.6 / +2.6 | 249 | 0.75 | 0.05 / -0.18 | below |
| fut_first30_strong (>= 0.4%) | 0.52 | 11.3% | 0.9% | 1.78 | -25.8% | 48.8% | +9.6 / +7.6 | 90 | 1.37 | 0.38 / 0.24 | below |
| fut_first30_mix (rule + NQ hold) | 0.83 | 17.2% | 1.3% | 2.46 | -20.5% | 40.5% | +6.1 / +4.1 | 249 | 1.70 | 0.64 / 0.45 | below |
| fut_first30_confirm | 0.41 | 8.9% | 0.7% | 1.63 | -21.9% | 50.0% | +5.2 / +3.2 | 129 | 1.19 | 0.22 / 0.02 | below |
| fut_first30_target (0.6%) | 0.60 | 12.3% | 1.0% | 1.77 | -21.7% | 49.7% | +5.5 / +3.5 | 249 | 1.64 | 0.20 / -0.20 | below |
| fut_first30_breakeven | 0.70 | 16.2% | 1.3% | 2.05 | -20.2% | 29.5% | +6.1 / +4.1 | 249 | 2.09 | 0.37 / 0.03 | below |

- 10:30 (first hour) is the best: Sharpe 0.89 vs NQ hold 0.66, 24%/yr, PF monthly 2.32, no correlation with NQ (-0.04),
  +96% in 2022. It misses the drop guard (-25.9% vs -20%) and the alpha bar (2.47 vs 3.87), and it lost in 2025 (-2%) and
  2026 Q1 (-6%): the edge looks strongest in 2022-24.
- Win rate vs points pull apart as expected: the 1.2% stop and the 0.6% target lift win rate to ~50% but cut points and
  Sharpe; the strong-days filter lifts both (48.8%, +9.6) on fewer trades; breakeven cuts the drop to -20.2% with a 29.5%
  win rate (438 scratches). No version comes near 30 points a trade (best +9.6 gross).
- The 50/50 mix with NQ hold: 0.83, drop -20.5% vs NQ's -34.9%, 17.2%/yr (just under NQ's 17.6%).
- Expectation check: 09:45/10:30 within 0.3 of 0.51 (met; 10:30 at +0.38 just outside); wide stop 0.3-0.6 (0.29,
  under); strong +10-25 gross (+9.6, under); mix 0.7-0.9 with a smaller drop (met); confirm win rate 45-50% (50%, met);
  target 45-55% capped points (met); breakeven fewer big losers (met, drop smallest).

## Batch 87: first-hour follow + strong days + breakeven combined (registered Dec 8 2026 before any number is read; protocol v3.3; asset futures, intraday; HINDSIGHT)

Toluwani liked the 10:30 first-hour rule (batch 84 fut_first60_follow, Sharpe 0.89, "close to goal") and the
coordinator relayed "keep testing": one LABELLED HINDSIGHT VARIANT joining three pieces each chosen after its own
result (batch 84 first60_follow + first30_strong, batch 85 breakeven). Script `scripts/fut_first60_batch87.py`
(batch 85's engine; selftest and fake-data dry run passed). 1 trial, 442 -> 443, Bonferroni bar 3.861.

- `fut_first60_strong_be`: decide 10:30 on the 09:30-10:29 move, trade only if it is at least 0.4%; stop at the other
  end of the first-hour range (0.3%-1.2%), moved to entry once 0.4% in favour; exit 15:59. 2x notional
  (0.5 NQ contract per $100k), NQ 1 point a side (2x/3x).
- New report fields (no tier change): futures.avg_month_pct (geometric mean month), goal_10pct_month (Toluwani's
  realistic goal, Dec 7), stretch_1_2x_month (stretch).
- Expectations: Sharpe 0.6-1.0, about 90 trades a year, win rate 35-45% (breakeven scratches), +8-12 points gross,
  far below 10% a month at this size; does not reach the bar. Labelled hindsight whatever it shows.

Batch 87 fingerprint: `96abd3c5adf475e2`

### Batch 87 result (runner, Dec 7 2026 7:04 PM ET; ledger 443, row by the runner; bar 3.861; HINDSIGHT)

| book | Sharpe 2020-on | %/yr (SPY 13.6) | PF monthly (SPY 1.81) | worst drop | win rate | NQ pts gross / net | alpha t | tier |
|---|---|---|---|---|---|---|---|---|
| fut_first60_strong_be | 0.51 +/- 0.43 | 10.1 | 1.78 | -19.2% | 37% | +6.7 / +4.7 | 1.42 | below |

745 trades (119 a year); exits 351 time, 234 breakeven, 160 stop. Before costs 0.73; 2x costs 0.30, 3x 0.08. Regimes
robust; correlation with NQ -0.02, with noise_ref 0.41. By year: 2020 +17%, 2021 -3%, 2022 +1%, 2023 +34%, 2024 +16%,
2025 +1%, 2026 Q1 +1%. About 0.8% a month at 2x notional: goal_10pct_month and stretch_1_2x_month false; goal_30pts false.
Reading: joining the pieces made it worse than 10:30 alone (0.89). The strong-day filter dropped the many small-move
days of 2022 that carried that year's +96%, and breakeven scratches cut the win rate. Not worth more combinations of
these filters. The plain 10:30 rule (batch 84 fut_first60_follow) goes on forward internal paper from Dec 8 2026 on
Toluwani's yes (scripts/paper_fut_first60.py, tier "close to goal, not a pass"). Chart: research/futures/batch87-combined.png.

### Owner veto: fut_first60_follow shown as a pass with hindsight (Dec 7 2026, 7:32 PM ET)

Toluwani: "i veto this one and give it a pass with hindsight" (the 10:30 first-hour follow, batch 84). Like TB-ICT's
veto, this is the owner's choice, not a protocol pass. The Lab (Futures tab) and the Paper page label it
"passes (owner veto, hindsight)". Its registered verdict, numbers, ledger count (443) and the pass rules are unchanged.
The card lists the three misses by the rules: Sharpe 0.89 is under the 1.2 goal; alpha t 2.47 is under the bar
(3.86 at 443 trials); the worst drop of -25.9% is past the -20% limit. It also lost in 2025 and 2026 Q1. Its exam is
forward internal paper (scripts/paper_fut_first60.py, with the other 7 futures books that beat NQ buy and hold). On his
ask ("could it start tonight?") scoring starts with the Mon Dec 7 2026 session, which no search or batch has read.

### Exam of formd_hungry20_short: result (runner, Dec 7 2026 6:38 PM ET; one look; DSR at 440; bar 3.8606; RSP not in data)

Rebuild check: max abs diff 0.0 over 2,743 days. States: 4,366 Form D events, 1,991 burning, 1,805 repeats, 2,802 hungry
(846 used after the price and volume filters), 1,564 neither.

| step | reading | mark | passes |
|---|---|---|---|
| 1 halves | A 1.49 (1,334 events, alpha t 4.53), B 1.16 (1,468 events, alpha t 3.10) | each >= 0.35 and alpha t >= 1.0 | yes |
| 2 costs | 1x 1.50, 2x 1.45, 3x 1.40; halves at 16.3x | 3x >= 1.0, excess > 0 | yes |
| 3 DSR | 0.996 at 440 trials | >= 0.95 | yes |
| 4 regimes | 7/7 windows positive, stress 3/3, down beta -0.16 | every-regime rule | yes |
| 5 neighbours | filing window 300 d 1.66, 500 d 1.70; repeat window 180 d 1.71 (drop -9.1%), 730 d 1.67 | each >= 1.0 | yes |
| 6 drop | -10.9% | >= -20% | yes |
| 7 parent | corr 0.93 with formd20_short since 2020; remainder (neither reading, 1,564 events, 1,007 names) 0.12, 3.3%/yr, alpha t 0.84 | remainder < 0.8 | yes |
| 8 equal weight | RSP not in data | | not in data |
| windows (info) | before 2025-07: 1.85, 18.7%/yr; from 2025-07: seen for the parent, not scored as holdout | | |
| **verdict** | **exam passed, every step with data** | | |

Reading. The two windows are not fitted: all four neighbours sit within 0.05 of the book. The remainder is the clean
result of the night: Form D filers that are neither burning nor repeating read 0.12 since 2020, so the Form D edge
lives almost entirely in the hungry issuers, and the plain formd20_short (1.51) is the hungry book diluted. Expectation
check: every step as written; the repeat-window neighbours were expected to move (180 d toward the burn book, 730 d
toward the parent) and did not, which reads as "repeat raising is a stable marker, not a tuned window". Tier stays
passes (variant); formd_hungry20_short is now a candidate beside formd20_short, formd_burn20_short and
formd_fastburn20_short, not a replacement, and joins the paper track (scripts/paper_track.py, first run with it at the
next 22:40 ET cron; Toluwani's yes 6:39 PM ET). Chart: research/sharpe-search/exam-hungry.png.

### Batch 86 result (runner, Dec 7 2026 6:40 PM ET; ledger 442, row by the runner; sample to 2026-11-30; bar 3.8606)

Same 846 events (432 names) as formd_hungry20_short; gross 6% / 12% / 24% at hold 10 / 20 / 40.

| book | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly (SPY 1.89) | PF year worst | worst drop | alpha t (3.86) | DSR | regimes | 3x costs | corr w/ parent | lift | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| formd_hungry10_short | 1.28 (0.51) | 10.4% | 4.34 | 1.11 | -6.5% | 3.88 | 0.956 | robust 7/7 | 1.07 | 0.81 | -0.39 | kept (variant): return under SPY |
| formd_hungry40_short | 1.43 (0.54) | 22.7% | 3.88 | 0.93 (2020) | -23.2% | 4.08 | 0.979 | robust 6/7, stress 2/3 | 1.23 | 0.80 | -0.25 | kept (variant): drop past the guard |

References (hindsight: true, 0 trials): formd_hungry20_short 1.67 (17.9%/yr, drop -10.9%), formd20_short 1.51.
Stretch line: nothing at or above 1.8. Monthly lines (added this batch): neither book near 10% a month (hold 40 earns
about 1.7% a month on average).

Reading. The 20-session hold is the best of the three, and it was fixed in batch 22, not tuned here. Ten days keeps
the Sharpe over 1.2 but earns 10.4%/yr, under SPY: the drift runs past two weeks. Forty days doubles the exposure for
five points more return and a -23% drop (the 2020 squeeze, PF under 1 that year): past the guard. Expectations check:
hold 10 1.28 (written 1.3-1.7, just under), 10.4%/yr (10-14%, met), drop -6.5% (under -8%, met); hold 40 1.43
(1.4-1.7, met), 22.7%/yr (20-26%, met), drop -23.2% (-12% to -18%, WORSE than written). No exam earned. Closed: hold
length for this sleeve; 20 sessions stands. Chart: research/sharpe-search/batch86-hold.png.

## Batch 88: the best mix with the hungry Form D leg at 1x and 2x risk, and a leverage grid for the kept books (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks)

Two trials, ledger 443 -> 445, Bonferroni bar 3.862 at 445. Script scripts/mix_lever_batch88.py (selftest passes; no
fetch). Toluwani (Dec 7 2026, 6:46-7:01 PM ET): the realistic monthly line is 10% a month and 1.2x a month is the
stretch; lean toward return and show leverage with its drop and wipe-out risk; pass rules unchanged.

| trial | what | note |
|---|---|---|
| blend_v88 (HINDSIGHT) | blend_v32's parts with formd_hungry20_short in place of formd20_short (SPY, tlt_month_end, rebal_flow_ls, late_filer20_short, unreg_sale20_short, formd_hungry20_short), batch 3's blend rule (10% risk target, gross cap 2) | the leg was chosen after its result: never a clean pass |
| blend_v88_x2 (HINDSIGHT) | the same mix at a 20% risk target and gross cap 4; gross above 1 financed at T-bill + 2%/yr | twice the size, same trades |

Report only (0 trials, hindsight: true): blend_v32 rebuilt (reference); a leverage grid of the stored
formd_hungry20_short, formd_fastburn20_short, formd20_short and the rebuilt blend_v32 at 2x, 3x, 4x (returns scaled,
financing at T-bill + 2% on the extra exposure), each with mean and median month, worst drop, the 10%-a-month and
1.2x-a-month flags and the longest time under water. Parts rebuilt and checked against stored series (corr >= 0.95).

Expectations, written first: blend_v88 1.9-2.2 (v32 1.92; the hungry leg is 0.93 correlated with the plain leg and
reads 1.67 against 1.51), 21-25%/yr, 1.6-1.9% a month, drop -13% to -17%; blend_v88_x2 0.1-0.2 under v88 (financing),
40-50%/yr, 3-3.5% a month, drop -26% to -34% (fails the guard: kept at best). Grid: nothing reaches 10% a month under
6x; at 4x formd_hungry 5-6% a month with a drop near -45%. Neither trial can reach the 10%-a-month line; the batch
measures the distance from the best we hold. Stretch line: blend_v88 may touch 2.0 (hindsight, so it counts for
nothing but the record).

Batch 88 fingerprint: `2517b7e5b739a944`

## Batch 89: the 10:30 rule on ES, and the 10:30 rule mixed with the NQ trend filter (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures; HINDSIGHT)

Queued after the stock search thread's batch 88 (443 -> 445), so stocks and futures alternate on the runner (Toluwani,
Dec 7 7:49 PM ET). Script `scripts/fut_es_mix_batch89.py`: it imports batch 84's book_first30 and batch 68's book_trend
unchanged. The selftest checks the ES cost, the exact 50/50 sum and a planted effect, and a fake-data dry run passed.
2 trials, 445 -> 447, Bonferroni bar 3.863.

- `fut_first60_follow_es`: batch 84's 10:30 first-hour follow, unchanged, on ES. ES costs 0.5 point a side
  (2x/3x stress), 2x notional. Points are reported in ES points and in dollars a contract (the 30-point NQ goal = $600).
  A labelled variant on a second market: it asks whether the first-hour lean is broad or an NQ accident.
- `fut_first60_trend_mix`: 0.5 x fut_first60_follow (NQ, 2x) + 0.5 x fut_trend_50d (NQ, 1x), daily, at fixed weights.
  Both parts were chosen after their results and looked close to uncorrelated, so this asks whether together they
  reach 1.2.
- Expectations, written first: ES Sharpe 0.2-0.6 (ES trends less inside the day than NQ); the mix 0.9-1.2, with a
  worst drop of about -15% to -20%. Neither reaches the alpha-t bar. Every number is labelled hindsight whatever it shows.
  Monthly flags are reported as in batch 87 (both far from 10% a month at these sizes).

Batch 89 fingerprint: `88d1d783adb7a97c`

## Batch 90: the hungry-issuer reading on the late-filer short (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks turn)

Two trials, ledger 447 -> 449, Bonferroni bar 3.864 at 449. Script scripts/late_hungry_batch90.py (selftest passes; no
fetch). Queued after futures batch 89 under the alternation rule (Toluwani, Dec 7: alternate stocks and futures).

Why: the exam of formd_hungry20_short showed the Form D edge lives in hungry issuers (burners or repeat raisers 1.67,
the rest 0.12). The late-filer short (NT 10-K / NT 10-Q, batch 22; late_filer20_short 0.99 since 2020, drop -16%) has
never been cut by the issuer's cash state or its raising.

| book | selection | parent |
|---|---|---|
| late_filer_burn20_short (variant) | NT filing by a cash burner (batch 62's state, latest 10-K/10-Q within 400 days) | late_filer20_short |
| late_filer_hungry20_short (variant) | NT filing by a cash burner OR an issuer with a Form D, 8-K 3.02 or 424B5 takedown in the prior 365 days | late_filer20_short |

Rules unchanged (entry at the close after the filing, 2% a position, gross cap 50%, SPY hedge, hold 20, 10 bps a side,
5%/yr borrow; under 200 events used reads "not in data"). References (0 trials, hindsight: true, stored series):
late_filer20_short (batch 22), formd_hungry20_short (batch 81). Variants earn an exam at the passes tier or above the
parent by more than one SE. The scorer reports mean and median month with the 10%-a-month and 1.2x flags.

Expectations, written first: late_filer_burn 1.1-1.4 on 400-700 events, drop -12% to -20%; late_filer_hungry 1.1-1.4
on 600-900 events, drop -12% to -20%. The risk is the 2020-21 squeeze deepening the parent's -16% past the guard once
the set tilts to small cash burners. Neither is a route to 10% a month; both ask whether the hungry reading is a
general marker or a Form D one. Stretch line: nothing expected at 1.8.

Batch 90 fingerprint: `260aedd483bf965c`

### Batch 88 result (runner, Dec 7 2026 7:56 PM ET; ledger 445, row by the runner; sample to 2026-11-30; bar 3.8622)

Parts rebuilt and matched (corr 0.995-1.000). Monthly lines: 10% a month realistic, 1.2x (20%) stretch; neither flag
lit anywhere in the batch.

| series | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | mean / median month | PF monthly | worst drop | under water (months) | alpha t (3.86) | DSR | tier |
|---|---|---|---|---|---|---|---|---|---|
| **blend_v88** (hindsight) | **2.01 (0.66)** | 22.4% | 1.7% / 1.6% | 6.28 | -13.5% | 20.5 | 5.64 | 0.99998 | passes (hindsight): first mix at the 2.0 stretch mark |
| blend_v88_x2 (hindsight) | 1.19 (0.50) | 24.9% | 2.0% / 1.7% | 3.03 | -29.8% | 21.7 | 3.06 | 0.93 | kept (hindsight): drop, DSR |
| blend_v32 (reference) | 1.92 (0.64) | 21.9% | 1.7% / 1.5% | 5.47 | -14.1% | 20.5 | 5.45 | 0.99997 | passes (reference) |

Leverage grid (report only, financing at T-bill + 2% on the exposure above 1x, no cap or liquidity limit: the kind case):

| book | 1x | 2x | 3x | 4x |
|---|---|---|---|---|
| formd_hungry20_short: mean month / drop | 1.4% / -11% | 2.4% / -21% | 3.4% / -31% | 4.4% / -39% |
| formd_fastburn20_short | 1.1% / -6% | 1.9% / -13% | 2.6% / -19% | 3.4% / -26% |
| formd20_short | 1.3% / -14% | 2.4% / -26% | 3.4% / -37% | 4.4% / -46% |
| blend_v32 (hindsight) | 1.7% / -14% | 3.0% / -28% | 4.3% / -40% | 5.6% / -51% |

Sharpe falls slowly with leverage (financing): formd_hungry 1.67 -> 1.55 -> 1.51 -> 1.49; blend_v32 1.92 -> 1.81 ->
1.77 -> 1.75. Only formd_fastburn at 2x and 3x stays inside the drop guard (-13%, -19%, Sharpe 1.59 / 1.54, 1.9% /
2.6% a month).

Reading. (1) blend_v88 is the first mix to touch the 2.0 stretch mark, 0.09 over blend_v32, with the same drop and PF
6.3: the hungry leg is a better leg. It is hindsight (the leg was picked after batch 81), so it counts for the record,
not as a pass; it is a candidate for the paper track beside blend_v32 if Toluwani wants it there. (2) Twice the risk
inside the engine did not double the return: the 20% target with gross cap 4 earned 24.9% against 22.4% while the drop
went to -30% and the Sharpe to 1.19, because the extra gross is financed at T-bill + 2% (about 6%/yr on each extra
turn of exposure at today's rates) and the engine's risk estimate lags; a bigger mix is not a better one. (3) The grid
answers the monthly question in numbers: nothing we hold reaches 10% a month under 4x; the best mix at 4x makes 5.6%
a month with a -51% drop, and 10% a month would need about 7x with a drop near -90%. Expectations check: blend_v88
2.01 (written 1.9-2.2, met), 22.4%/yr (21-25%, met), 1.7%/month (1.6-1.9%, met), drop -13.5% (met); blend_v88_x2
1.19 (written 0.1-0.2 under v88: NOT met, far lower, the financing and lagged sizing cost more than written), 24.9%/yr
(40-50%, NOT met), drop -29.8% (met); grid as written (nothing at 10% under 6x; formd_hungry 4x 4.4% a month, drop
-39%, written 5-6% and -45%: close). Closed: leverage inside the mix engine as a route to return. Open: a 2x
formd_fastburn sleeve stays inside the guard at 1.9% a month, the only levered book that does. Chart:
research/sharpe-search/batch88-mix-lever.png.

### Batch 89 result (runner, Dec 7 2026 7:58 PM ET; ledger 447, row by the runner; bar 3.863; HINDSIGHT)

| book | Sharpe 2020-on | %/yr (SPY 13.6) | PF monthly (SPY 1.81) | worst drop | win rate | points / trade net | alpha t | DSR | tier |
|---|---|---|---|---|---|---|---|---|---|
| fut_first60_trend_mix | 1.18 +/- 0.52 | 20.5 | 3.59 | -12.1% | 48% | +11.4 NQ | 3.06 | 0.91 | kept (hindsight) |
| fut_first60_follow_es | -0.10 | -1.0 | 1.03 | -44.9% | 45% | -0.18 ES | -0.21 | 0.03 | below |

- The mix is the first futures result at tier "kept". It misses a pass on the alpha-t bar (3.06 vs 3.863) and on the
  regime rule (stress windows 1 of 2 positive; worst window covid 2020). Costs: 2x 0.93, 3x 0.69. Before costs it is
  1.42. Correlation 0.28 with NQ and 0.33 with noise_ref. By year: 2020 +16%, 2021 +5%, 2022 +39%, 2023 +46%,
  2024 +29%, 2025 +7%, 2026 Q1 -6%. About 1.6% a month: goal_10pct_month and stretch_1_2x_month are false.
  It is hindsight: both parts were chosen after their results.
- The 10:30 rule on ES fails: -0.10 after costs, 0.48 before. It lost 18-19% in each of 2020 and 2021 and made 33% in
  2022. The first-hour lean does not carry to ES, so the NQ result may be specific to NQ or partly chance. That weakens
  the case for fut_first60_follow; it stays on forward paper (owner veto) as its exam. Chart:
  research/futures/batch89-es-mix.png.

## Batch 91: is 10:30 a lucky time? The first-hour rule at 10:15 and 10:45 (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, intraday)

The 10:30 rule (batch 84 fut_first60_follow, 0.89) failed on ES in batch 89. This batch asks whether the NQ result
depends on the exact decision time. Script `scripts/fut_time_batch91.py`: batch 84's book_first30 is imported with only
the decision time changed. Its selftest checks the direction, that the borrowed setting is restored, and a planted
effect; a fake-data dry run passed. 2 trials, 449 -> 451 (it follows the stock thread's batch 90, so the runner
alternates), Bonferroni bar 3.865.

- `fut_first45_follow`: decide at 10:15 on the 09:30-10:14 move. `fut_first75_follow`: decide at 10:45 on 09:30-10:44.
  Everything else is the 10:30 rule: stop at the other end of the range so far, clipped to 0.3%-1.2%; exit 15:59; 2x;
  NQ 1 point a side (2x/3x).
- Reading, written first: if both neighbours score well under 0.89 (below about 0.5), then 10:30 is a lucky time and the
  10:30 rule should be read as chance. If both score 0.6 or more, the first-hour lean on NQ is broad across decision
  times. Expectation: 0.4-0.8 each. Both are labelled variants.

Batch 91 fingerprint: `ad69c07ce8f26e4d`

### Batch 90 result (runner, Dec 7 2026 8:00 PM ET; ledger 449, row by the runner; sample to 2026-11-30; bar 3.8644)

States: 3,648 NT 10-K/10-Q events in the pool, 1,927 by cash burners, 2,059 by issuers that raised (Form D, 3.02 or
424B5) in the prior 365 days, burn OR raised 2,594, burn AND raised 1,392.

| book | events used (names) | gross | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | PF monthly (SPY 1.89) | PF year worst | worst drop | alpha t (3.86) | DSR | regimes | 3x costs | corr w/ parent | lift | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| late_filer_burn20_short | 504 (298) | 7% | 0.84 (0.44) | 9.0% | 3.24 | 0.76 | -11.8% | 2.50 | 0.59 | not robust (5/7) | 0.66 | 0.84 | -0.15 | close to goal (variant) |
| late_filer_hungry20_short | 742 (417) | 10% | 1.07 (0.48) | 12.4% | 3.34 | 0.83 | -13.0% | 2.91 | 0.73 | robust 6/7, stress 3/3 | 0.77 | 0.91 | +0.08 | kept (variant): return under SPY, alpha t under the bar |

References (hindsight: true): late_filer20_short 0.99 (11.6%/yr, drop -14.1%), formd_hungry20_short 1.67.

Reading. The hungry reading is mostly a Form D marker. On late filers the burn state alone lowers the book (0.84 vs
0.99) and the union with recent raisers lifts it by 0.08, inside the noise, with the return still under SPY.
Expectations check: late_filer_burn 0.84 (written 1.1-1.4, NOT met), 504 events (400-700, met), drop -11.8% (met);
late_filer_hungry 1.07 (1.1-1.4, just under), 742 events (600-900, met), drop -13.0% (met). The late filer's own news
(accounting trouble) carries its weaker edge; cash hunger adds little to it. Kept as a sleeve candidate for the union
test below, not on its own.

## Batch 92: one short sleeve for every hungry issuer, plain size and 1.5x (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks turn)

Two trials, ledger 451 -> 453, Bonferroni bar 3.867 at 453. Script scripts/hungry_union_batch92.py (selftest passes; no
fetch; selection reuses batch 81's and batch 90's code). Queued after futures batch 91.

| book | events | sizing | parent |
|---|---|---|---|
| hungry_union20_short | Form D by a burner or repeat raiser (batch 81) OR NT 10-K/10-Q by a burner or recent raiser (batch 90); one event a name a day | 2% a position, gross cap 50% | formd_hungry20_short |
| hungry_union20_short_x15 | the same events | 3% a position, gross cap 75% (1.5x) | formd_hungry20_short |

Rules unchanged otherwise (entry at the close after the filing, SPY hedge, hold 20, 10 bps a side, 5%/yr borrow; under
200 events used reads "not in data"). References (0 trials, hindsight: true): formd_hungry20_short,
late_filer_hungry20_short, late_filer20_short. Both trials earn an exam at the passes tier or above the parent by more
than one SE. Monthly lines reported (mean and median month, 10%-a-month and 1.2x flags).

Why: Toluwani's monthly lines ask for return; the plain route from a working edge is more events, then more size,
each measured with its drop. Expectations, written first: hungry_union 1.5-1.7, 1,400-1,600 events used, gross 18-22%,
20-24%/yr, 1.6-1.9% a month, drop -11% to -15%; hungry_union_x15 within 0.05 of that Sharpe, 30-36%/yr, 2.3-2.7% a
month, drop -16% to -22% (the guard may bind). Neither reaches 10% a month. Stretch line: nothing expected at 1.8.

Batch 92 fingerprint: `3e9f74633f3a3553`

## Batch 93: turn of the month on NQ (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, swing)

A new input for futures (calendar), not a variant of a tested book. Queued after the stock thread's batch 92
(451 -> 453), so the runner alternates. Script `scripts/fut_tom_batch93.py`: the window comes from the session list,
and fills, marks, rolls and costs are batch 75's book_filter, imported unchanged. The selftest checks the window dates
for Jan-Mar 2024 and a planted effect; a fake-data dry run passed. 1 trial, 453 -> 454, Bonferroni bar 3.867.

- `fut_tom_long`: long NQ 1x from the 09:30 open of the month's last session to the 09:30 open of the next month's
  4th session (the last session plus the first three); flat otherwise. NQ 1 point a side (2x/3x). The 200-day minimum
  counts every held day (batch 67 rule).
- Expectation, written first: Sharpe 0.4-0.9, holding about a fifth of the days, with return well under NQ buy and hold
  (17.6%/yr). It does not reach the bar. If it scores above 0.66 with low correlation to the 10:30 rule, it is a
  candidate third leg for the mix (that would be a new trial).

Batch 93 fingerprint: `109a56c2919bdb9f`

## Batch 94: the fast-burn Form D short at 2x and 3x size inside the event engine (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks turn)

Two trials, ledger 454 -> 456, Bonferroni bar 3.868 at 456. Script scripts/fastburn_size_batch94.py (selftest passes;
no fetch). Queued after futures batch 93.

Why: batch 88's leverage grid scaled stored series by arithmetic, and formd_fastburn20_short (1.75, exam passed, on
paper) was the only levered book inside the -20% guard (2x: 1.9% a month, drop -13%; 3x: 2.6%, drop -19%). Arithmetic
ignores borrow on more shares and the gross cap on crowded days; this batch builds the sizes for real, toward the
monthly lines (10% a month realistic, 1.2x stretch).

| book | sizing | parent |
|---|---|---|
| formd_fastburn20_short_x2 | 4% a position, gross cap 100% | formd_fastburn20_short |
| formd_fastburn20_short_x3 | 6% a position, gross cap 150% | formd_fastburn20_short |

Same events (batch 65's fast burners), entry at the close after the filing, SPY hedge at the stock weight, hold 20,
10 bps a side, 5%/yr borrow. Assumption, stated: the short proceeds fund the hedge, so no financing line (a broker's
margin terms may differ). References (0 trials, hindsight: true): formd_fastburn20_short, formd_hungry20_short. Both
trials earn an exam at the passes tier. Monthly lines reported.

Expectations, written first: x2 Sharpe 1.65-1.75, 26-30%/yr, 1.9-2.2% a month, drop -12% to -15% (passes if the
guard, PF and the bar hold); x3 1.6-1.75, 38-44%/yr, 2.7-3.1% a month, drop -18% to -22% (the guard may bind).
Neither reaches 10% a month. Stretch line: nothing expected at 1.8.

Batch 94 fingerprint: `a498fd5cfe874909`

## Batch 95: the 10:30 rule on busy and quiet mornings (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, intraday)

The 10:30 first-hour follow (batch 84, 0.89) failed on ES in batch 89. This batch splits it by how busy the first hour
was, to see where its NQ result sits. Queued after the stock thread's batch 94 (454 -> 456). Script
`scripts/fut_volume_batch95.py` imports batch 84's book_first30 unchanged. Its selftest checks that the median uses no
look-ahead and that the split is exact; a fake-data dry run passed. 2 trials, 456 -> 458, Bonferroni bar 3.870.

- `fut_first60_busy`: trade only when 09:30-10:29 NQ volume is at or above the median of the previous 60 sessions'
  first hours. `fut_first60_quiet`: trade only when it is below. Prior sessions only; the first 60 sessions are
  skipped. The rule is otherwise the 10:30 rule (stop at the other end of the first-hour range clipped 0.3%-1.2%; exit
  15:59; 2x; NQ 1 point a side, 2x/3x).
- Expectation, written first: busy 0.6-1.1 and quiet 0.2-0.6 (busy mornings carry more information). If the two are
  about equal, volume adds nothing. Both are labelled variants; a better half is not a pass by itself.

Batch 95 fingerprint: `901ca9ba5ecd17d9`

## Batch 96: the hungry-issuer Form D short at 2x size inside the event engine (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks turn)

One trial, ledger 458 -> 459, Bonferroni bar 3.870 at 459. Script scripts/hungry_size_batch96.py (selftest passes; no
fetch). Queued after futures batch 95.

formd_hungry20_short_x2: batch 81's events (Form D by a cash burner OR a repeat raiser) at 4% a position, gross cap
100%; parent formd_hungry20_short (1.67, exam passed, on paper). Batch 88's arithmetic grid put it at 2.4% a month with
a -21% drop at 2x; this builds it for real beside batch 94's fast-burn sizes. Rules otherwise unchanged (SPY hedge,
hold 20, 10 bps a side, 5%/yr borrow); assumption, stated: no financing line. References (0 trials, hindsight: true):
formd_hungry20_short, formd_fastburn20_short. Earns an exam at the passes tier. Monthly lines reported.

Expectations, written first: Sharpe 1.60-1.70, 32-36%/yr, 2.3-2.6% a month, drop -19% to -23% (on the guard's edge).
Not a route to 10% a month. Stretch line: nothing expected at 1.8.

Batch 96 fingerprint: `b335b4bb85e8f4d3`

### Batch 91 result (runner, Dec 7 2026 8:14 PM ET; ledger 451, row by the runner; bar 3.865)

| book | Sharpe 2020-on | %/yr (SPY 13.6) | PF monthly (SPY 1.81) | worst drop | win rate | NQ pts net | alpha t | tier |
|---|---|---|---|---|---|---|---|---|
| fut_first45_follow (10:15) | 0.73 +/- 0.45 | 20.4 | 2.13 | -39.8% | 44% | +6.6 | 2.01 | below |
| fut_first75_follow (10:45) | 0.65 +/- 0.44 | 17.6 | 2.02 | -21.2% | 48% | +4.3 | 1.72 | below |

Reading (written first): both neighbours score 0.6 or more, so the first-hour lean on NQ is broad across decision times,
not one lucky minute. The NQ curve is 09:45 0.67, 10:00 0.51, 10:15 0.73, 10:30 0.89, 10:45 0.65. The good and bad
years move around with the time: 10:15 lost 21% in 2020 and made 39% in 2025, while 10:30 lost 2% in 2025. Neither
neighbour is near the bar, and the lean still fails on ES (batch 89), so it looks like an NQ effect of modest size.
Chart: research/futures/batch91-times.png.

### Batch 93 result (runner, Dec 7 2026 8:18 PM ET; ledger 454, row by the runner; bar 3.867)

fut_tom_long (turn of the month): Sharpe 0.36, 6.2%/yr, PF monthly 1.67 vs SPY's 1.81, worst drop -14%, 78 trades
with 60% winners, +21 NQ points net a trade, alpha t 0.33, beta 0.21, correlation 0.44 with NQ. It made 28% in 2020 and
roughly 0 in most other years. Below; CLOSED. It is mostly NQ exposure for a fifth of the days, not an extra edge.

## Batch 97: the first-hour rule spread over five decision times (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, intraday)

Batch 91 found the first-hour lean on NQ broad across decision times, with good and bad years moving around with the
time. This batch runs all five tested times at once instead of picking one. Queued after the stock thread's batch 96
(458 -> 459). Script `scripts/fut_spread_batch97.py` imports batch 84's book_first30 with only the decision time
changed. Its selftest checks that the book is exactly the average of the five slices and that the borrowed settings are
removed; a fake-data dry run passed. 1 trial, 459 -> 460, Bonferroni bar 3.871.

- `fut_first_hour_spread`: one fifth of the 2x notional each on the rule deciding at 09:45, 10:00, 10:15, 10:30 and
  10:45 (follow the move since 09:30; stop at the other end of the range so far, clipped 0.3%-1.2%; exit 15:59). NQ
  1 point a side on every slice (2x/3x), so it pays five times the trades for the same total size.
- Expectation, written first: Sharpe 0.8-1.0 with a smaller worst drop than 10:30 alone (-26%), because the slices'
  bad years differ. It is a labelled variant chosen after batches 84 and 91, and it does not reach the bar.

Batch 97 fingerprint: `003293cdd2f33067`
### Batch 92 result (runner, Dec 7 2026 8:18 PM ET; ledger 453, row by the runner; sample to 2026-11-30; bar 3.8666)

Union: 5,393 hungry events (2,802 Form D, 2,594 NT filings), 1,588 used by 738 names after the filters.

| book | gross | 2020-on Sharpe (SE) | %/yr vs SPY 14.3% | mean / median month | PF monthly (SPY 1.89) | PF year worst | worst drop | alpha t (3.87) | DSR | regimes | 3x costs | corr w/ parent | lift | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **hungry_union20_short** | 21% | **1.79 (0.61)** | 27.3% | 2.1% / 1.9% | 4.81 | 1.08 | -14.1% | 5.05 | 0.998 | robust 7/7, stress 3/3 | 1.41 | 0.78 (formd_hungry 1.67) | +0.12 | **passes, pre-registered, no hindsight; EXAM EARNED** |
| hungry_union20_short_x15 | 32% | 1.79 (0.61) | 40.7% | 3.0% / 2.8% | 4.56 | 1.08 | -20.7% | 5.05 | 0.998 | robust 7/7 | 1.41 | 0.78 | +0.12 | kept: drop 0.7 points past the guard |

References (hindsight: true): formd_hungry20_short 1.67 (1.4% a month), late_filer_hungry20_short 1.07, late_filer20_short
0.99. Monthly lines: neither flag lit (10% a month is about five times the best clean book). Stretch line: 1.79, just
under the 1.8 flag.

Reading. One sleeve for every hungry issuer is the best clean book so far: 1.79, 27.3%/yr, 2.1% a month, drop -14%,
alpha t 5.05, every regime positive, and pre-registered with no hindsight (both selection rules were fixed in batches 81
and 90 before this run). The weaker late-filer leg (1.07) lifts the union because it trades on different days (corr
0.78 with the Form D book): diversification, not a better signal. Size scales cleanly (the gross cap never binds, so
1.5x is the same Sharpe at 1.5x the return and drop), which says the drop guard, not the edge, sets the size: at 1x the
drop is -14%, at 1.5x -20.7%, so about 1.4x is the largest size inside the guard on this history. Expectations check:
hungry_union 1.79 (written 1.5-1.7, ABOVE), 1,588 events (1,400-1,600, met), gross 21% (18-22%, met), 27.3%/yr
(20-24%, above), 2.1% a month (1.6-1.9%, above), drop -14.1% (met); x15 1.79 (within 0.05, met), 40.7%/yr (30-36%,
above), 3.0% a month (2.3-2.7%, above), drop -20.7% (-16% to -22%, met: the guard binds). Exam below. Chart:
research/sharpe-search/batch92-hungry-union.png.

## Exam of hungry_union20_short (registered Dec 8 2026 before any number is read; report only, 0 trials)

Batch 92's union sleeve (1.79, passes, pre-registered) earned an exam by the rule written before batch 65 ran. Script
scripts/exam_union.py (selftest passes), one look, nothing selected. No sealed window (protocol v3.4); the forward paper
record is the final exam. The book is rebuilt first and must match batch 92's stored series within 1e-5.
Pass marks (as for formd_hungry20_short):
1. halves: events split by ticker (sha256 even/odd); each half's 2020-on Sharpe >= 0.35 and alpha t >= 1.0.
2. costs: at 3x trading costs Sharpe >= 1.0 and excess return positive.
3. deflated Sharpe at the ledger count when the exam runs (453 or more) >= 0.95.
4. regimes: the every-regime rule.
5. neighbours, applied to both legs: filing window 300 and 500 days (repeat/raise window 365); repeat/raise window 180
   and 730 days (filing window 400); each keeps a 2020-on Sharpe >= 1.0.
6. drop: 2020-on worst drop >= -20%.
7. parent: the remainder (Form D and NT filers that are not hungry, no-state names included) reads under 0.8 since 2020;
   correlation with formd_hungry20_short reported.
8. equal weight: above RSP over the same days, when RSP is in data.
Verdict: exam passed = every step with data passes; tier stays passes; a passed exam makes the book a paper-track
candidate beside formd_hungry20_short (paper needs Toluwani's yes).
Expectation written first: halves, costs (1.41 at 3x in batch 92), DSR (0.998), regimes (7/7), drop (-14%) should hold;
neighbours near the book as they were for formd_hungry (1.66-1.71); the remainder should read under 0.8 (Form D's
read 0.12; the plain late filers' non-hungry part is likely 0.6-0.9, the open step).

Exam union fingerprint: `3e1367a9f681ec51`

## Batch 98: the best mix with the all-hungry short sleeve (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks turn)

One trial, ledger 460 -> 461, Bonferroni bar 3.871 at 461. Script scripts/mix_union_batch98.py (selftest passes; no
fetch). Queued after futures batch 97 (the union exam between them is report only).

blend_v98 (HINDSIGHT: the sleeve was chosen after its result; never a clean pass): SPY, tlt_month_end, rebal_flow_ls,
unreg_sale20_short and hungry_union20_short (the union replaces both the late-filer and the Form D legs), batch 3's blend
rule (10% risk target, gross cap 2). References (0 trials, hindsight: true): blend_v32 and blend_v88 rebuilt on the
same sample. Parts rebuilt and checked against stored series (corr >= 0.95). Monthly lines reported.

Expectations, written first: 1.95-2.15, 22-26%/yr, 1.7-2.0% a month, drop -12% to -16%. Not a route to 10% a month;
may touch the 2.0 stretch mark (hindsight: record only).

Batch 98 fingerprint: `c767d0df4cf4dfa8`

### Batch 94 result (runner, Dec 7 2026 8:20 PM ET; ledger 456, row by the runner; bar 3.8682)

| book | gross | 2020-on Sharpe (SE) | %/yr | mean / median month | PF monthly | worst drop | alpha t | DSR | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| formd_fastburn20_short_x2 | 13% | 1.75 (0.61) | 26.9% | 2.1% / 1.8% | 5.20 | -12.2% | 4.70 | 0.997 | robust 6/7, down beta -0.26 | passes |
| formd_fastburn20_short_x3 | 19% | 1.75 (0.61) | 40.0% | 3.0% / 2.6% | 4.89 | -17.9% | 4.70 | 0.997 | NOT robust: down beta -0.40 | passes (tier); regime rule fails |

Reference: formd_fastburn20_short 1.75, 14.5%/yr, 1.15% a month, drop -6.3%.

### Batch 96 result (runner, Dec 7 2026 8:22 PM ET; ledger 459; bar 3.8697)

| book | gross | 2020-on Sharpe | %/yr | mean / median month | PF monthly | worst drop | regimes | tier |
|---|---|---|---|---|---|---|---|---|
| formd_hungry20_short_x2 | 25% | 1.67 (0.59) | 34.1% | 2.6% / 2.6% | 4.44 | -20.9% | NOT robust: down beta -0.32 | kept: drop 0.9 points past the guard |

Reading (94 and 96). Size scales cleanly in the event engine: the gross caps never bind, so the Sharpe is the parent's
and return and drop grow in step. The guard sets the size: fast burn fits inside -20% at 3x (40%/yr, 3.0% a month,
-17.9%), hungry Form D does not at 2x (-20.9%). Two lessons the arithmetic grid missed: (1) the SPY hedge is sized to
the stock weight, so the book's down beta grows with size and at 3x (fast burn) and 2x (hungry) it passes the |0.3|
regime limit: a bigger book needs its hedge re-fitted, not just scaled; (2) borrow costs scale but do not dent the
Sharpe at these sizes. Exam: the x2 and x3 books are their parent scaled; the scale-free steps (halves, costs, DSR,
neighbours, remainder) are the parent's passed exam (exam_fastburn), and the size-dependent steps read here: x2
passes drop and regimes, x3 fails regimes. So formd_fastburn20_short_x2 is the first size-up that passes every step; it
is a paper candidate (needs Toluwani's yes). Expectations check: x2 1.75 (written 1.65-1.75, met), 26.9%/yr (26-30%,
met), 2.1%/month (1.9-2.2%, met), drop -12.2% (met); x3 1.75 (met), 40.0%/yr (38-44%, met), 3.0%/month (2.7-3.1%,
met), drop -17.9% (met); hungry x2 1.67 (1.60-1.70, met), 34.1%/yr (32-36%, met), 2.6%/month (met), drop -20.9%
(written -19% to -23%, met: past the guard). Chart: research/sharpe-search/batch94-96-size.png.

### Exam of hungry_union20_short: result (runner, Dec 7 2026 8:24 PM ET; one look; DSR at 460; RSP not in data)

Rebuild check: max abs diff 0.0 over 2,743 days. 5,393 hungry events, 2,618 not hungry.

| step | reading | mark | passes |
|---|---|---|---|
| 1 halves | A 1.68 (2,508 events, alpha t 4.62), B 1.14 (2,885 events, alpha t 3.32, drop -18.7%) | >= 0.35, alpha t >= 1.0 | yes |
| 2 costs | 1x 1.54, 2x 1.48, 3x 1.41 (full sample) | 3x >= 1.0 | yes |
| 3 DSR | 0.998 at 460 | >= 0.95 | yes |
| 4 regimes | 7/7, stress 3/3, down beta -0.12 | rule | yes |
| 5 neighbours | filing 300 d 1.79, 500 d 1.81; repeat/raise 180 d 1.88, 730 d 1.79 | each >= 1.0 | yes |
| 6 drop | -14.1% | >= -20% | yes |
| 7 parent | corr 0.79 with formd_hungry20_short; not-hungry remainder (2,618 events, 1,367 names) 0.22, 3.9%/yr, alpha t 1.11 | < 0.8 | yes |
| 8 equal weight | RSP not in data | | not in data |
| windows (info) | before 2025-07: 1.85, 27.0%/yr | | |
| **verdict** | **exam passed, every step with data** | | |

Reading. The hungry reading holds across both legs: the not-hungry filers read 0.22, the windows do not matter (1.79 to
1.88), and both ticker halves clear with room (B is weaker, 1.14, as for formd_hungry). Expectations check: every step
as written; the remainder read 0.22, under the 0.6-0.9 written for the late-filer side. On the paper track from the
next 22:40 ET cron (Toluwani's yes, 8:27 PM ET Dec 7; scripts/paper_track.py). Chart: research/sharpe-search/exam-union.png.

### Batches 95 + 97 results (runner, Dec 7 2026 8:22 / 8:26 PM ET; ledger 458 / 460, rows by the runner)

| book | Sharpe 2020-on | %/yr (SPY 13.6) | PF monthly (SPY 1.81) | worst drop | win rate | NQ pts net | alpha t | tier |
|---|---|---|---|---|---|---|---|---|
| fut_first60_busy | 0.78 +/- 0.46 | 17.1 | 2.23 | -13.3% | 50% | +8.2 | 2.12 | below (recent t) |
| fut_first60_quiet | 0.49 +/- 0.42 | 9.2 | 1.75 | -21.3% | 46% | +3.6 | 1.29 | below |
| fut_first_hour_spread | 0.80 +/- 0.46 | 19.7 | 2.26 | -21.9% | 43% | +5.5 | 2.25 | below (pf rule: drop) |

- Batch 95 matches the written expectation: busy first hours carry the lean (0.78, +8.2 points, worst drop -13%, PF
  rule met), and quiet ones are weaker (0.49). Neither reaches the bar; both are labelled variants.
- Batch 97 (all five decision times at once) scores 0.80, inside the expected 0.8-1.0 but at its low end. It costs
  five times the trades: before costs it is 1.11, at 2x costs about half. Its recent years are steadier than 10:30
  alone (2025 +22% vs -2%, 2026 Q1 +6% vs -6%). The worst drop (-22%) did not shrink, because the covid 2020 window
  hit every slice. Chart: research/futures/batch95-97.png.

## Batch 99: the five-time first-hour spread mixed with the NQ trend filter (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, swing; HINDSIGHT)

Batch 89's 50/50 mix (10:30 rule + NQ 50-day trend filter) scored 1.18, but it picked 10:30. This batch puts batch 97's
five-time spread in place of the single time. Queued after the stock thread's batch 98 (460 -> 461). Script
`scripts/fut_spread_mix_batch99.py` imports batch 97's spread and batch 68's trend book unchanged. Its selftest checks
the exact half-and-half sum; a fake-data dry run passed. 1 trial, 461 -> 462, Bonferroni bar 3.873.

- `fut_spread_trend_mix`: 0.5 x fut_first_hour_spread (NQ, 2x in all) + 0.5 x fut_trend_50d (NQ 1x), daily, at fixed
  weights. Each part keeps its own fills and costs (NQ 1 point a side, 2x/3x).
- Expectation, written first: Sharpe 1.0-1.2, a little under batch 89's 1.18 (the spread scored 0.80 vs 10:30's 0.89),
  with steadier recent years. Labelled hindsight: both parts were chosen after their results.

Batch 99 fingerprint: `e23a75b6592afd39`

## Batch 100: re-fit the SPY hedge when a short book is sized up (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks turn)

Two trials, ledger 462 -> 464, Bonferroni bar 3.874 at 464. Script scripts/hedge_fit_batch100.py (selftest passes: no
overlay before 252 sessions, a beta-0.5 toy book is brought to beta ~0, today's return never moves today's weight; no
fetch). Queued after futures batch 99.

Why: batches 94 and 96 showed size scales cleanly but the SPY hedge is sized to the stock weight, so a bigger book's
down beta grows (fast burn at 3x: down beta -0.40, regime rule fails; hungry union at 1.5x: drop -20.7%, 0.7 points past
the guard). Rule, fixed before the run: each day add a SPY position equal to minus the book's own 252-session beta to SPY
(excess returns), measured to the day before, clipped to [-1, 1], 0.75 bps on each change in the SPY weight; no overlay
until 252 sessions of history.

| book | base | parent |
|---|---|---|
| formd_fastburn20_short_x3_bfit | batch 94's x3 book (6% a position, cap 150%) + overlay | formd_fastburn20_short_x3 |
| hungry_union20_short_x15_bfit | batch 92's x1.5 book (3% a position, cap 75%) + overlay | hungry_union20_short_x15 |

Both bases are rebuilt and must match their stored series (corr >= 0.999) or nothing is scored. References (0 trials,
hindsight: true): the two parents, formd_fastburn20_short, hungry_union20_short. Both earn an exam at the passes tier.
Monthly lines reported.

Expectations, written first: fastburn_x3_bfit 1.70-1.85, 38-42%/yr, drop -15% to -19%, down beta inside 0.3 (regimes
robust); union_x15_bfit 1.75-1.90, 39-43%/yr, drop -17% to -21% (a pass needs it inside -20%). Neither reaches 10% a
month (about 3% a month each).

Batch 100 fingerprint: `4308f54d524a65c2`

### Batch 98 result (runner, Dec 7 2026 8:30 PM ET; ledger 461, row by the runner; bar 3.871)

| book | 2020-on Sharpe (SE) | %/yr | mean / median month | PF monthly | worst drop | alpha t | DSR | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| blend_v98 (hindsight) | 1.90 (0.64) | 23.6% | 1.8% / 1.8% | 5.80 | -14.9% | 5.63 | 1.000 | robust 7/7, down beta 0.10 | passes (hindsight) |
| blend_v32 (reference) | 1.92 | 21.9% | 1.7% / 1.5% | 5.47 | -14.1% | 5.45 | 1.000 | robust | reference |
| blend_v88 (reference) | 2.01 | 22.4% | 1.7% / 1.6% | 6.28 | -13.4% | 5.64 | 1.000 | robust | reference |

Swapping the late-filer and Form D legs for the all-hungry sleeve adds return (+1.7 points a year over v32) but not
Sharpe: 1.90 is under both v32 and v88. No gain; blend_v88 stays the best mix (hindsight). Longest time under water 20.6
months. Expectations check: Sharpe 1.90 (written 1.95-2.15, missed low), 23.6%/yr (22-26%, met), 1.8% a month
(1.7-2.0%, met), drop -14.9% (-12% to -16%, met). Not a route to 10% a month.

### Batch 100 result (runner, Dec 7 2026 8:38 PM ET; ledger 464, row by the runner; bar 3.872)

| book | 2020-on Sharpe (SE) | %/yr | mean / median month | PF monthly | worst drop | alpha t | DSR | 3x costs | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| formd_fastburn20_short_x3_bfit | 1.77 (0.61) | 40.7% | 3.0% / 2.5% | 4.90 | -18.3% | 4.59 | 0.997 | 1.47 | NOT robust: down beta -0.37 | passes (tier); regime rule fails |
| hungry_union20_short_x15_bfit | 1.89 (0.64) | 42.9% | 3.2% / 2.8% | 4.96 | -20.1% | 4.95 | 0.999 | 1.50 | robust 7/7, down beta -0.08 | kept: drop 0.09 points past the guard |
| formd_fastburn20_short_x3 (ref) | 1.75 | 40.0% | 3.0% / 2.6% | 4.89 | -17.9% | 4.70 | 0.997 | | NOT robust: down beta -0.40 | reference |
| hungry_union20_short_x15 (ref) | 1.79 | 40.7% | 3.0% / 2.8% | 4.56 | -20.7% | 5.05 | 0.998 | | robust | reference |

The rolling-beta overlay lifts Sharpe (+0.02 fast burn, +0.10 all-hungry, inside one SE) but holds little SPY (mean
+0.08 and +0.18 since 2020) because these books' average beta is already near zero; their lean is in falling months
only. So it does not fix the fast burn's down beta (-0.40 -> -0.37, still past |0.3|), and the all-hungry book's drop
improves only to -20.09%, 0.09 points past the guard. Neither is a pass; no exam. hungry_union20_short_x15_bfit is the
first clean (no hindsight) book near the 1.8 stretch flag at 1.89, but kept, not passing. Expectations check: fastburn
Sharpe 1.77 (1.70-1.85, met), 40.7%/yr (38-42%, met), drop -18.3% (met), down beta inside 0.3 (MISSED); union 1.89
(1.75-1.90, met), 42.9%/yr (39-43%, met), drop -20.1% (-17% to -21%, met, but outside the guard). Lesson: an
average-beta hedge cannot remove a lean that lives in down months; batch 102 tests a down-month-beta hedge.
Neither reaches 10% a month (about 3% a month each). Chart: research/sharpe-search/batch98-100.png.

## Batch 102: hedge the down-month lean, not the average beta (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks turn)

Two trials, ledger 464 -> 466, Bonferroni bar 3.873 at 466. Script scripts/downside_fit_batch102.py (selftest passes: no
overlay before 12 down months, the weight is fixed within a month, a toy book with beta -0.4 in down months only gets
+0.4 SPY, a shock this month never moves this month's weight; no fetch). Queued on an empty queue after batch 100
(futures go next).

Why: batch 100 showed an average-beta hedge holds almost nothing on these books because their lean lives in falling
months. Rule, fixed before the run: at each month end, the book's beta to SPY on SPY-down months only (monthly sums of
excess returns, the regime test's own method), over the last 36 completed months (at least 12 down months, else no
overlay), clipped to [-1, 1]; hold minus that beta in SPY through the next month; 0.75 bps on each weight change.

| book | base | parent |
|---|---|---|
| formd_fastburn20_short_x3_dfit | batch 94's x3 book (6% a position, cap 150%) + overlay | formd_fastburn20_short_x3 (down beta -0.40) |
| formd_hungry20_short_x2_dfit | batch 96's x2 book (4% a position, cap 100%) + overlay | formd_hungry20_short_x2 (down beta -0.32, drop -20.9%) |

Both bases are rebuilt and must match their stored series (corr >= 0.999) or nothing is scored. References (0 trials,
hindsight: true): both parents, formd_fastburn20_short_x3_bfit, formd_fastburn20_short, formd_hungry20_short. Both earn
an exam at the passes tier. Monthly lines reported.

Expectations, written first: the overlay is long SPY most of the time (about +0.3), so it gives back some of the crash
cushion: fastburn_x3_dfit 1.50-1.75, 40-46%/yr, drop -16% to -22%, down beta inside 0.3 (regimes robust);
hungry_x2_dfit 1.45-1.70, 34-40%/yr, drop -17% to -23%. Neither reaches 10% a month (about 3% a month each).

Batch 102 fingerprint: `e7f51dfffd06e0a9`

### Batch 99 result (runner, Dec 7 2026 8:36 PM ET; ledger 462, row by the runner; bar 3.873; HINDSIGHT)

fut_spread_trend_mix: Sharpe 1.12 +/- 0.51, 18.2%/yr (SPY 13.6), PF monthly 3.39 (SPY 1.81), worst drop -14.3%,
alpha t 2.83, DSR 0.88, beta 0.20, correlation 0.36 with NQ; costs 2x 0.85, 3x 0.59; before costs 1.38. Tier kept
(hindsight); it misses a pass on the alpha-t bar and the regime rule (stress windows 1 of 2; worst window covid 2020).
By year: 2020 +11%, 2021 +1%, 2022 +24%, 2023 +38%, 2024 +23%, 2025 +19%, 2026 Q1 -0.4%. It is inside the written
1.0-1.2 and a little under batch 89's 1.18, but it needs no 10:30 pick and made money in every full year. About 1.4% a
month: far from the 10% goal. Chart: research/futures/batch99-mix.png.

## Batch 101: the five-time first-hour spread on busy mornings only (registered Dec 7 2026 before any number is read; protocol v3.3; asset futures, intraday)

Two findings joined, each broad on its own: the first-hour lean holds across decision times (batches 91, 97), and it
sits in busy first hours (batch 95). Queued after the stock thread's batch 102 (464 -> 466). Script
`scripts/fut_spread_busy_batch101.py`. Its selftest checks that the 09:45 slice never sees volume after 09:44 and
that every trade is on a busy session; a fake-data dry run passed. 1 trial, 466 -> 467, Bonferroni bar 3.876.

- `fut_spread_busy`: batch 97's spread (a fifth of 2x each at 09:45, 10:00, 10:15, 10:30, 10:45). Each slice trades only
  on sessions where NQ volume from 09:30 to that slice's decision time is at or above the median of the same window
  over the previous 60 sessions. There is no look-ahead: the 09:45 slice uses only 09:30-09:44 volume. NQ 1 point a
  side (2x/3x).
- Expectation, written first: Sharpe 0.8-1.0, with fewer trades and a smaller worst drop than the spread (-22%). It is
  a labelled variant; a filter stacked on a filter can overfit (batch 87 lost when pieces were joined).

Batch 101 fingerprint: `03bccdeae64c1507`

### Batch 101 result (runner, Dec 7 2026 8:46 PM ET; ledger 467, row by the runner; bar 3.876)

fut_spread_busy: Sharpe 0.53 +/- 0.43, 10.3%/yr, PF monthly 1.89, worst drop -20.6%, 996 sessions traded, win rate 44%,
+5.5 NQ points net a trade, alpha t 1.45. Below. That is under the written 0.8-1.0 and under the plain spread (0.80):
judging busy-ness on each slice's own short window (no look-ahead) throws away the information that made batch 95's
busy split work. Joining a second filter onto the spread hurt, as joining did in batch 87. CLOSED. Futures this evening:
the best results are hindsight mixes (batch 89, 1.18; batch 99, 1.12); every single rule is under 0.9.
### Batch 102 result (runner, Dec 7 2026 8:44 PM ET; ledger 466, row by the runner; bar 3.873)

| book | gross | 2020-on Sharpe (SE) | %/yr | mean / median month | PF monthly | worst drop | alpha t | DSR | 3x costs | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| formd_fastburn20_short_x3_dfit | 19% + SPY 0.29 | 1.83 (0.62) | 45.6% | 3.4% / 1.8% | 5.30 | -17.0% | 4.58 | 0.998 | 1.51 | robust 6/7, down beta -0.17 | **passes** |
| formd_hungry20_short_x2_dfit | 25% + SPY 0.33 | 1.80 (0.62) | 41.2% | 3.0% / 2.2% | 5.29 | -19.5% | 4.67 | 0.999 | 1.50 | robust 7/7, down beta -0.13 | **passes** |
| formd_fastburn20_short_x3 (ref) | 19% | 1.75 | 40.0% | 3.0% / 2.6% | 4.89 | -17.9% | 4.70 | 0.997 | | NOT robust, down beta -0.40 | reference |
| formd_hungry20_short_x2 (ref) | 25% | 1.67 | 34.1% | 2.6% / 2.6% | 4.44 | -20.9% | | | | NOT robust, down beta -0.32 | reference |

The down-month hedge holds about +0.3 SPY on average (range -0.6 to +1.0) and does what the average-beta hedge in batch
100 could not: down beta -0.40 -> -0.17 and -0.32 -> -0.13, drop inside the guard for both, and Sharpe UP (+0.07, +0.13,
inside one SE) because the long SPY leg earns the market's drift in up months. Both are pre-registered, no hindsight,
and reach the passes tier; both earn an exam (registered below). Both are at the 1.8 flag line. Expectations check:
fastburn_x3_dfit 1.83 (written 1.50-1.75: BEAT, wrong in direction on Sharpe), 45.6%/yr (40-46%, met), drop -17.0%
(met), down beta inside 0.3 (met); hungry_x2_dfit 1.80 (1.45-1.70, BEAT), 41.2%/yr (34-40%, BEAT), drop -19.5% (met).
About 3-3.4% a month; 10% a month still out of reach. Chart: research/sharpe-search/batch102-downside-hedge.png.

## Exam of the down-month-hedged books (registered Dec 8 2026 before any number is read; report only, 0 trials)

scripts/exam_dfit.py (selftest passes). Books: formd_fastburn20_short_x3_dfit and formd_hungry20_short_x2_dfit, rebuilt
first (within 1e-5 of batch 102's stored series or nothing is scored). The parents' selection steps were passed in
exam_fastburn and exam_hungry; this exam reads what size and the overlay change. Marks: halves by ticker parity (each
half gets its own overlay) Sharpe >= 0.35 and alpha t >= 1.0; 3x costs Sharpe >= 1.0 with positive excess; DSR >= 0.95 at
467+ trials; regime rule; overlay neighbours 24 and 48 months, 8 and 16 minimum down months, each 2020-on Sharpe >= 1.2
AND regime rule; drop >= -20%; RSP when in data. Exam passed = every step with data passes. Paper needs Toluwani's yes.

Exam dfit fingerprint: `aec4927cf2765c44`

## Batch 104: the down-month hedge on the all-hungry union short (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks turn)

Two trials, ledger 467 -> 469, Bonferroni bar 3.875 at 469. Script scripts/downside_union_batch104.py (selftest
passes; overlay is batch 102's, unchanged; no fetch). Queued after futures batch 101 and the report-only exam above.

| book | base | parent |
|---|---|---|
| hungry_union20_short_x15_dfit | union book at 3% a position, cap 75% + overlay | hungry_union20_short_x15 (drop -20.7%) |
| hungry_union20_short_x2_dfit | union book at 4% a position, cap 100% + overlay | hungry_union20_short (rebuilt at 2x) |

References (0 trials, hindsight: true): hungry_union20_short_x15, hungry_union20_short_x15_bfit (on paper, owner veto),
hungry_union20_short. Both earn an exam at the passes tier. Monthly lines reported.

Expectations, written first: the union's down beta is already small (-0.12 at 1x), so the overlay holds less SPY than in
batch 102: x15_dfit 1.80-1.95, 41-45%/yr, drop -17% to -21%; x2_dfit 1.80-1.95, 54-60%/yr, drop -23% to -28% (expected
past the guard: kept). About 3-4.5% a month; neither reaches 10% a month.

Batch 104 fingerprint: `52009db2a6fb18d7`

## Batch 103: other times of day and the calendar on NQ (registered Dec 8 2026 before any number is read; protocol v3.3; asset futures, intraday and swing)

Why: Toluwani asked for other timing rules (Dec 8 2026, after the first-hour lean plateaued at about 0.9 for single
rules). Three clocks or calendar windows no earlier futures batch used. Same protocol, same cost (NQ 1 point a side;
2x/3x stress), window 2020-01-02 to 2026-03-31 (the 2026-04-01 to 2026-10-22 window is spent; forward paper is the
exam). Script `scripts/fut_timing_batch103.py` (selftest plants each effect and finds it; a fake-data dry run of the
whole run step passed). 3 trials, 469 -> 472 (after the stock thread's batch 104), Bonferroni bar 3.877.

- `fut_europe_open` (intraday, overnight hours): at 04:00 ET, if NQ moved at least 0.10% from the 03:00 open to the
  03:59 close, follow that direction from the 04:00 open to the 09:29 close; no stop; 2x notional. New rule (batch 50's
  Asia breakout used the 18:00-02:59 range; this is the European open hour).
- `fut_afternoon_follow` (intraday): batch 84's first-hour rule (follow the move since 09:30, stop at the other end of
  the range so far clipped 0.3%-1.2%, exit 15:59) with the decision moved to 13:00; 2x. Labelled variant of batch 84.
- `fut_opex_week_long` (swing): long NQ 1x through the Mon-Fri week that holds the month's third Friday (monthly
  options expiry), flat otherwise; batch 75's book_filter fills (09:30 opens, 15:59 marks, a roll closes and reopens).
  Every held day counts toward the 200-day minimum (batch 67 rule).
- Report lines as batch 97: Sharpe, %/yr vs SPY and vs NQ buy and hold, PF monthly, worst drop, points per trade
  net and goal_30pts, avg_month_pct with goal_10pct_month and stretch_1_2x_month, hold_style, cost stress, regimes.
- Expectations written first: europe_open -0.3 to 0.3 (Asia breakout was -0.16 and overnight hours hold little
  direction); afternoon_follow -0.5 to 0.4 (the 15:30 version in batch 48 was -0.91, but the morning lean was 0.5-0.9);
  opex week 0.2 to 0.6, mostly NQ's own drift (it holds about a quarter of the days). None is expected to pass the bar.

Batch 103 fingerprint: `1db662bc4b9ba93a`

### Exam of the down-month-hedged books: result (runner, Dec 7 2026 8:56 PM ET; report only; DSR at 467)

| step | formd_fastburn20_short_x3_dfit | formd_hungry20_short_x2_dfit |
|---|---|---|
| rebuild | exact (0.0 diff) | exact (0.0 diff) |
| halves A / B | 1.41 / 1.40 (alpha t 4.45 / 3.04): pass | 1.56 / 1.23 (alpha t 4.64 / 2.74): pass |
| 3x costs | 1.51: pass | 1.50: pass |
| DSR | 0.998: pass | 0.999: pass |
| regimes | robust, down beta -0.17: pass | robust, down beta -0.13: pass |
| overlay 48 months | 1.96, down beta -0.19: pass | 1.94, -0.16: pass |
| overlay 8 down months | 1.89, -0.16: pass | 1.88, -0.12: pass |
| overlay 24 months | 1.79, down beta -0.40, NOT robust: FAIL | 1.73, -0.32, dd -20.9%: FAIL |
| overlay 16 down months | 1.75, down beta -0.40, NOT robust: FAIL | 1.67, -0.32: FAIL |
| drop | -17.0%: pass | -19.5%: pass |
| RSP | not in data | not in data |
| **verdict** | **exam NOT passed (overlay)** | **exam NOT passed (overlay)** |

Why: a 24-month window rarely holds 12 SPY-down months, and 16 of 36 is rarely reached, so at those settings the hedge
is almost never switched on and the books read as their unhedged parents (down beta -0.40 / -0.32). The hedge works when
it is on, but whether it is on depends on how many down months the recent market had: it goes dormant in long rising
markets. Tiers stay "passes" (batch 102), exam not passed, so neither goes on paper under the auto-paper rule
(Toluwani's yes, Dec 7 8:57 PM ET). Chart: research/sharpe-search/exam-dfit.png.

### Batch 104 result (runner, Dec 7 2026 8:58 PM ET; ledger 469, row by the runner; bar 3.875)

| book | 2020-on Sharpe (SE) | %/yr | mean / median month | PF monthly | worst drop | alpha t | DSR | 3x costs | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| hungry_union20_short_x15_dfit | 1.94 (0.65) | 45.5% | 3.3% / 2.8% | 5.41 | -19.8% | 5.00 | 0.999 | 1.53 | robust 7/7, down beta -0.06 | passes |
| hungry_union20_short_x2_dfit | 1.94 (0.65) | 62.0% | 4.3% / 3.5% | 5.24 | -25.9% | 5.00 | 0.999 | 1.53 | robust 7/7, down beta -0.08 | kept: drop past the guard |

The union at 1.5x with the down-month hedge comes inside the guard (-19.8%) and is the highest clean Sharpe so far (1.94,
flag line 1.8); at 2x it makes 62% a year (4.3% a month) but drops -25.9%. Expectations check: x15 1.94 (1.80-1.95, met),
45.5%/yr (41-45%, just above), drop -19.8% (met); x2 1.94 (met), 62.0%/yr (54-60%, above), drop -25.9% (-23 to -28%,
met, kept as expected). By the written rule x15_dfit earns an exam, but it uses the same overlay that just failed its
neighbours structurally (dormant at 24 months / 16 down months), so its exam would read the same step: DEFERRED until
batch 106 shows whether an always-measured hedge holds. Still under 10% a month (best 4.3% at 2x).

## Batch 106: a down-day beta hedge that is always measured (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks turn)

Three trials, ledger 472 -> 475, Bonferroni bar 3.878 at 475. Script scripts/downday_fit_batch106.py (selftest passes:
no overlay before a full 252-session window, a toy book with beta -0.4 on down days only gets about +0.4 SPY, today's
return never moves today's weight; no fetch). Queued after futures batch 103.

Rule, fixed before the run: each day, the book's beta to SPY on SPY-down days only (excess returns) over the last 252
sessions, measured to the day before (at least 60 down days, else no overlay), clipped to [-1, 1]; hold minus that beta
in SPY; 0.75 bps on each weight change. Unlike batch 102's monthly version it is switched on in every market after one
year.

| book | base | parent |
|---|---|---|
| formd_fastburn20_short_x3_ddfit | 6% a position, cap 150% + overlay | formd_fastburn20_short_x3 |
| formd_hungry20_short_x2_ddfit | 4% a position, cap 100% + overlay | formd_hungry20_short_x2 |
| hungry_union20_short_x15_ddfit | 3% a position, cap 75% + overlay | hungry_union20_short_x15 |

References (0 trials, hindsight: true): the three parents and the three monthly-hedged books (batches 102/104). Each
earns an exam at the passes tier; that exam will test this overlay's neighbours (126 and 504 sessions; 40 and 90 down
days). Expectations, written first: daily down-day betas are noisier and smaller than monthly ones, so the hedge holds
less SPY (about +0.1 to +0.2): fastburn 1.75-1.90, down beta -0.20 to -0.35 (regimes may still fail), drop -16% to -19%;
hungry 1.70-1.85, drop -18% to -21%; union 1.85-1.95, drop -18% to -21%. About 3-3.5% a month; none reaches 10% a month.

Batch 106 fingerprint: `e23d5ffbd6a843b4`

### Batch 103 result (runner, Dec 7 2026 9:00 PM ET; ledger 472, row by the runner; bar 3.877)

| book | trades | Sharpe 2020-on (before costs) | %/yr (SPY 13.6%, NQ hold 17.6%) | PF monthly (SPY 1.81) | worst drop | win rate | pts/trade net (gross) | alpha t | 2x / 3x costs | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| fut_europe_open | 915 | -0.58 (-0.31) | -6.7% | 0.71 | -47.0% | 47.4% | -3.7 (-1.7) | -1.30 | -0.85 / -1.12 | below |
| fut_afternoon_follow (variant) | 1,553 | 0.38 (0.71) | 9.0% | 1.58 | -20.2% | 51.6% | +2.5 (+4.5) | 0.99 | 0.05 / -0.27 | below |
| fut_opex_week_long | 79 (~400 held days) | -0.18 (-0.17) | 0.2% | 1.06 | -25.7% | 51.9% | -31.5 (median gross +30.8) | -1.15 | -0.19 / -0.21 | below |
| nq_buy_hold (reference) | - | 0.66 | 17.6% | 1.90 | -34.9% | - | - | - | - | - |

- None reaches 30 points a trade, 10% a month, or the bar. All three are CLOSED.
- Europe open: no direction from the 03:00-04:00 hour. It lost in five of six full years, and was negative even before costs.
- Afternoon follow at 13:00: the lean is still there before costs (0.71 gross), but it is weaker than at 10:30 (0.89 net). Costs
  take half of it. Its gains came almost all in 2022 (+41%) and 2025 (+35%), the same years as the morning rule
  (corr with Cervo's noise band 0.42). It is the same edge later in the day, not a new one.
- Options-expiry week: no lift. The median week gains 31 points but a few big losing weeks (2022) outweigh them. It is NQ exposure
  a quarter of the time with a worse Sharpe than holding NQ.
- Lesson: on NQ the only time-of-day lean found so far is "follow the morning move", strongest at 10:30. Other clocks
  and the calendar windows tested (turn of month, release days, expiry week) add nothing.

## Batch 105: the lunch-hour turn and the Monday effect on NQ (registered Dec 8 2026 before any number is read; protocol v3.3; asset futures, intraday and swing)

Why: second timing round on Toluwani's ask for other timing rules (Dec 8 2026). Batch 103 found no lean outside the
morning follow. Two new rules, same protocol and cost (NQ 1 point a side; 2x/3x), window 2020-01-02 to 2026-03-31.
Script `scripts/fut_lunch_dow_batch105.py` (selftest plants each effect and finds it; the skip-Monday control plants
the same drop on Tuesdays; a fake-data dry run of the whole run step passed). 2 trials, 475 -> 477 (after the stock
thread's batch 106), Bonferroni bar 3.879.

- `fut_lunch_reversal` (intraday): at 12:00 ET, if NQ moved at least 0.5% from the 09:30 open to the 11:59 close, bet
  against that move from the 12:00 open to the 13:59 close; no stop; 2x notional.
- `fut_skip_monday_long` (swing): long NQ 1x except from Monday's 09:30 open to Tuesday's 09:30 open (the weekend gap
  is still held); batch 75's book_filter fills, which change position only at 09:30 opens. Every held day counts toward
  the 200-day minimum.
- Report lines as batch 103.
- Expectations written first: lunch_reversal -0.4 to 0.2 (batches 84-103 found the morning move tends to carry on, so a
  fade should lose); skip_monday 0.5 to 0.8, close to NQ buy and hold (0.66), since it holds about 80% of the time.
  Neither is expected to pass the bar.

Batch 105 fingerprint: `2670e833fb55b995`

### Batch 106 result (runner, Dec 7 2026 ~9:05 PM ET; ledger 475, row by the runner; bar 3.878)

| book | SPY overlay (mean since 2020) | 2020-on Sharpe | %/yr | mean / median month | PF monthly | worst drop | alpha t | DSR | 3x costs | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| formd_fastburn20_short_x3_ddfit | +0.02 | 1.74 | 40.3% | 3.0% / 2.3% | 4.75 | -17.2% | 4.65 | 0.997 | 1.45 | NOT robust, down beta -0.42 | passes (tier); regime rule fails |
| formd_hungry20_short_x2_ddfit | +0.09 | 1.73 | 35.9% | 2.7% / 2.3% | 4.51 | -19.9% | 4.72 | 0.998 | 1.45 | NOT robust, down beta -0.35 | passes (tier); regime rule fails |
| hungry_union20_short_x15_ddfit | +0.12 | 1.89 | 43.4% | 3.2% / 2.8% | 4.86 | -19.3% | 5.08 | 0.999 | 1.50 | robust 7/7, down beta -0.21 | **passes** |

The down-day beta is small, so the hedge holds little SPY and does not fix the Form D books' lean (down beta -0.42 /
-0.35 vs -0.17 / -0.13 with the monthly hedge). The lean lives in falling MONTHS (squeezes build over weeks), not on
falling days. The union book, whose lean was already inside the rule, gets just enough hedge to come inside the drop
guard (-19.3% vs -20.7% unhedged) and passes: exam earned (registered below). Expectations check: fastburn 1.74 (written
1.75-1.90, just under), down beta -0.42 (expected -0.20 to -0.35: MISSED), drop met; hungry 1.73 (met), drop -19.9%
(met); union 1.89 (met), drop -19.3% (met). About 3% a month; 10% a month still out of reach. Chart:
research/sharpe-search/batch106-downday.png.

## Exam of hungry_union20_short_x15_ddfit (registered Dec 8 2026 before any number is read; report only, 0 trials)

scripts/exam_ddfit.py (selftest passes). Rebuilt first (within 1e-5 of batch 106's stored series or nothing is scored).
The parent's selection steps were passed in exam_union. Marks: halves by ticker parity (each half gets its own overlay)
Sharpe >= 0.35 and alpha t >= 1.0; 3x costs Sharpe >= 1.0 with positive excess; DSR >= 0.95 at 477+ trials; regime
rule; overlay neighbours 126 and 504 sessions, 40 and 90 minimum down days, each 2020-on Sharpe >= 1.2 AND regime rule
AND drop inside -20% (the book sits near the guard, so the guard is part of the overlay's job); drop >= -20%; RSP when
in data. Exam passed = every step with data passes; a pass puts it on paper under the auto-paper rule (Dec 7 8:57 PM ET).

Exam ddfit fingerprint: `56c028b2d53befcc`

## Batch 108: the down-month hedge measured on all history so far (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks turn)

Two trials, ledger 477 -> 479, Bonferroni bar 3.880 at 479. Script scripts/expanding_fit_batch108.py (selftest passes:
no overlay before 12 down months, weight fixed within a month, once on it stays on; no fetch). Queued after futures
batch 105 and the report-only exam above.

Rule, fixed before the run: batch 102's down-month beta, but over EVERY completed month since the book's first
(expanding window, at least 12 down months), so it cannot go dormant in a long rising market (exam_dfit's failure).
Books: formd_fastburn20_short_x3_efit (6% a position, cap 150%) and formd_hungry20_short_x2_efit (4%, cap 100%); parents
formd_fastburn20_short_x3 and formd_hungry20_short_x2; references also batch 102's 36-month versions (0 trials,
hindsight). Each earns an exam at the passes tier (min 8 and 16 down months, start delayed 12 months).

Expectations, written first: the expanding beta is steadier and close to the full-sample down beta (about -0.35), so the
hedge holds about +0.3 SPY most of the time after 2018: fastburn 1.75-1.90, down beta inside 0.3, drop -16% to -19%;
hungry 1.70-1.85, drop -18% to -21%. About 3-3.5% a month; neither reaches 10% a month.

Batch 108 fingerprint: `d7c1c017f0d99367`

## NQ timing scan: patterns by time of day, weekday, events and after big moves (registered Dec 8 2026 before any number is read; report only, 0 trials)

Why: Toluwani (Dec 8 2026): "when looking for timing strategies look for patterns in the Data". Instead of guessing
windows, map them all at once and build rules only from what stands out and holds up. Script `scripts/nq_timing_scan.py`
(selftest: a planted 10:00 drift and a planted Friday 14:00 drop stand out and confirm; on pure noise nothing stands out
and the confirm count matches chance; a fake-data dry run of the run step passed).

- Data: NQ and ES front month, 1-minute closes, globex days 2020-01-02 to 2026-03-31, cut into 46 half-hour buckets
  (18:00 to 16:59 New York). Bucket return = bucket-end price over the previous bucket-end price.
- Maps (483 cells with ES): A time of day (NQ, ES); B weekday x time of day (NQ); C follow-through, the move since 09:30
  times the move from each decision time to 15:59 (NQ, ES); D next half hour after a top-10% half hour; E release days
  minus other days; F next day's buckets after a session that moved 1.5% or more.
- Split: discovery 2020-01-02 to 2023-12-29; confirmation 2024-01-02 to 2026-03-31. A cell stands out at the
  Bonferroni bar for all cells scanned (two-sided 5%, about t 3.88); the top 10 by discovery |t| are always listed.
  A cell confirms when the confirmation mean has the same sign with t >= 2. About 2.3% of cells confirm by chance
  (~11), so only a stand-out or top-10 cell that also confirms is a candidate.
- Honest labels: map C at 09:45-10:45 repeats what batches 82-101 already found (the morning follow), so it is not a
  new finding. Rules built from candidates are new counted trials on the full window, labelled "found by scan
  (2020-23), confirmed 2024-26Q1"; forward paper is the exam. No book, no ledger row here.

Retired fingerprint (never ran; replaced by the walk-forward design below): f9c5a48de3705ef9

### NQ timing scan, walk-forward design (registered Dec 8 2026 before any number is read; replaces the single split above; report only, 0 trials)

Toluwani paused the single 2020-23 / 2024-26 split (risks: patterns change, one short check, 2022 dominates the scan)
and chose rolling checks, plus forward testing of anything that survives (Dec 8 2026). Same maps and 483 cells.

- Four folds: scan 2020-21, check 2022; scan 2020-22, check 2023; scan 2020-23, check 2024; scan 2020-24, check 2025
  to 2026-03-31. Each check year is untouched by its own scan.
- Selected in a fold: scan |t| at the Bonferroni bar for all 483 cells (two-sided 5%, about t 3.88) or among the 20
  largest |t|.
- SURVIVES only if selected in all four folds, the check-year mean has the scan's sign in all four, the four check
  years together give t >= 2 (Stouffer, signed by the latest scan), and the calendar-year means have that sign in at
  least 5 of 7 years.
- Plausible cause tag where known (globex reopen, Europe open, 08:30 releases, cash open, 10:00, FOMC 14:00, close);
  survivors without one are labelled "no known cause".
- Chance control: the whole walk-forward re-run 20 times with every half-hour return's sign flipped at random. On fake
  random data the dry run gave 1 survivor against a null mean of 0.15 (max 2), so a count near the null max is noise.
- After: each survivor becomes a counted rule trial on the full window, labelled "found by scan, walk-forward checked",
  and goes on the nightly futures paper track as the forward test (his ask). Note: the Apr-Oct 2026 window is already
  spent (TB-ICT fit, Dec 7), so forward paper is the only untouched exam for futures.

NQ timing scan fingerprint: `2edf18e31b221e02`

### Batch 105 result (runner, Dec 7 2026 ~9:15 PM ET; ledger 477, row by the runner; bar 3.879)

| book | trades | Sharpe 2020-on (before costs) | %/yr (SPY 13.6%, NQ hold 17.6%) | PF monthly | worst drop | win rate | pts/trade net (gross) | alpha t | tier |
|---|---|---|---|---|---|---|---|---|---|
| fut_lunch_reversal | 764 | -0.31 (-0.08) | -3.0% | 0.96 | -40.1% | 44.5% | -4.3 (-2.3) | -0.53 | below |
| fut_skip_monday_long | 325 (~1,250 held days) | 0.07 (0.10) | 1.8% | 1.15 | -44.0% | 55.1% | +1.9 (+3.9; median +42) | -1.83 | below |

- Both CLOSED. Lunch reversal: fading the morning move over lunch loses before costs, which agrees with the morning
  follow (the move tends to carry on). Corr with Cervo's noise band -0.41.
- Skip Monday: stepping aside for Monday's day session cut NQ's 17.6%/yr to 1.8%. So Mondays have been strong
  for NQ since 2020 (no "Monday effect"). That is an observation, not a rule; the timing scan's weekday map tests it
  properly.

### Exam of hungry_union20_short_x15_ddfit: result (runner, Dec 7 2026 ~9:15 PM ET; report only; DSR at 477)

Rebuild exact. Halves A 1.78 / B 1.19 pass; 3x costs 1.50 pass; DSR 0.999 pass; regimes robust (down beta -0.21) pass;
drop -19.3% pass; overlay neighbours: 504 sessions 1.85 / dd -19.1% pass, 40 down days 1.89 pass, 90 down days 1.89 pass,
126 sessions 1.82, down beta -0.27, drop -20.7% FAIL (drop past the guard); RSP not in data. **Exam NOT passed
(overlay: 126-session neighbour drops -20.7%)**. The book sits right at the guard, so a slightly weaker hedge tips it
over; it does not go on paper under the auto-paper rule. (The 1.5x union book with the average-beta hedge stays on paper
by owner veto.)

### Batch 108 result (runner, Dec 7 2026 ~9:17 PM ET; ledger 479, row by the runner; bar 3.880)

| book | SPY overlay (mean since 2020) | 2020-on Sharpe | %/yr | mean / median month | PF monthly | worst drop | alpha t | DSR | 3x costs | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| formd_fastburn20_short_x3_efit | +0.40 | 1.96 | 47.8% | 3.5% / 2.4% | 5.49 | -15.5% | 4.61 | 0.999 | 1.61 | robust 6/7, down beta -0.19 | **passes** |
| formd_hungry20_short_x2_efit | +0.37 | 1.93 | 41.7% | 3.1% / 2.6% | 5.60 | -18.8% | 4.74 | 0.999 | 1.60 | robust 7/7, down beta -0.16 | **passes** |

Measured over all history, the down-month beta is steady (overlay +0.37 to +0.40 SPY since 2020, never negative), so the
hedge never goes dormant. Both books pass, pre-registered, no hindsight; they are the two highest clean Sharpes so far
(stretch line 2.0 nearly reached). Both earn an exam (registered below); a pass puts them on paper under the auto-paper
rule. Expectations check: fastburn 1.96 (written 1.75-1.90: BEAT), drop -15.5% (-16% to -19%: better), down beta -0.19
(met); hungry 1.93 (1.70-1.85: BEAT), drop -18.8% (met), down beta -0.16 (met). About 3.1-3.5% a month; 10% a month still
out of reach. Chart: research/sharpe-search/batch108-allhistory.png.

## Exam of the all-history-hedged books (registered Dec 8 2026 before any number is read; report only, 0 trials)

scripts/exam_efit.py (selftest passes: with no delay the overlay equals batch 108's; the 12-month delay changes only the
first year of hedging). Books formd_fastburn20_short_x3_efit and formd_hungry20_short_x2_efit, rebuilt first (within 1e-5
of batch 108's stored series). Marks: halves by ticker parity (own overlay per half) Sharpe >= 0.35 and alpha t >= 1.0;
3x costs Sharpe >= 1.0 with positive excess; DSR >= 0.95 at 479+ trials; regime rule; overlay neighbours (written in
batch 108's registration) min 8 and 16 down months and a 12-month delayed start, each 2020-on Sharpe >= 1.2 AND regime
rule AND drop inside -20%; drop >= -20%; RSP when in data. Exam passed = every step with data passes; a pass puts the
book on paper under the auto-paper rule.

Exam efit fingerprint: `2d2b5ced9368e192`

### NQ timing scan, walk-forward result (runner, Dec 7 2026 9:22 PM ET; report only, ledger unchanged at 479)

- 483 cells x 4 folds (scan sessions 518 / 776 / 1,034 / 1,293). SURVIVORS: 0. Sign-flip null: mean 0.35, max 2
  survivors over 20 runs. Nothing found beyond luck; no rule to register, nothing new for paper.
- No cell reached the Bonferroni bar (3.88) in the last fold. The largest were Friday 14:30-14:59 up (scan t 3.8) and
  NQ 14:30 on all days (3.1). Both faded in the check years (2022 +1.4, 2023 +1.9, 2024 +0.3, 2025-26 -0.4 for all
  days), so neither survived.
- Watch list (selected in 3-4 folds, failed a later test): NQ/ES 07:30-07:59 down (scan t -2.7/-2.8, check years
  weaker, last one flat), Friday 14:30 and 14:30 all days (above), the next day's 07:00 after a 1.5% day (too few
  big days in 2023-24 to check).
- Follow-through (map C, not new: batches 82-101): the morning move carrying on to the close checks out of sample on NQ
  at 10:30 (t 2.96), 11:30 (2.4) and 12:00 (2.1), and weaker on ES (1.7 at 10:30). It agrees with the existing 10:30
  rule, which is already on paper (owner veto, hindsight).
- Chart: /mnt/project-files/research/futures/nq-timing-scan.png (private project files).
- Reading: in 2020 to March 2026, NQ and ES have no time-of-day, weekday, release-day or after-a-big-move pattern
  that survives rolling checks, apart from the morning follow-through already being traded on paper.
### Exam of the all-history-hedged books: result (runner, Dec 7 2026 ~9:30 PM ET; report only; DSR at 479)

| step | formd_fastburn20_short_x3_efit | formd_hungry20_short_x2_efit |
|---|---|---|
| rebuild | exact | exact |
| halves A / B | 1.49 / 1.55 (alpha t 4.35 / 3.25): pass | 1.55 / 1.45 (alpha t 4.58 / 3.09): pass |
| 3x costs | pass | pass |
| DSR | 0.999: pass | 0.999: pass |
| regimes | robust, down beta -0.19: pass | robust, down beta -0.16: pass |
| overlay: 8 down months | 1.93, down beta -0.16, drop -15.5%, regime rule NOT met (window shares, not down beta): FAIL | 1.92, -0.14, -18.8%: pass |
| overlay: 16 down months | 1.86, -0.20, -17.9%: pass | 1.84, -0.16, drop -20.85%: FAIL |
| overlay: start 12 months later | 1.96, -0.19, -15.5%: pass | 1.93, -0.16, -18.8%: pass |
| drop | -15.5%: pass | -18.8%: pass |
| RSP | not in data | not in data |
| **verdict** | **exam NOT passed (one overlay neighbour)** | **exam NOT passed (one overlay neighbour)** |

Both fail narrowly on one of three hedge neighbours (fast burn: the regime rule at 8 down months; hungry: drop -20.85%
at 16 down months, 0.85 points past the guard). Every neighbour keeps Sharpe 1.83-1.96. By the written rule neither
passes, so neither goes on paper automatically; owner veto is Toluwani's call.

## Batch 110: the all-history down-month hedge on the all-hungry union short (registered Dec 8 2026 before it runs; protocol v3.3 rules, v3.4 sample; auto queue; stocks turn)

Two trials, ledger 479 -> 481, Bonferroni bar 3.881 at 481. Script scripts/expanding_union_batch110.py (selftest passes;
overlay is batch 108's, unchanged; no fetch). Queued on an empty queue (futures' scans were report only).

Books: hungry_union20_short_x15_efit (3% a position, cap 75%; parent hungry_union20_short_x15) and
hungry_union20_short_x2_efit (4%, cap 100%; parent hungry_union20_short rebuilt at 2x), each plus batch 108's
all-history down-month overlay. References (0 trials, hindsight): hungry_union20_short_x15, batch 104's x15_dfit, batch
106's x15_ddfit, hungry_union20_short. Each earns an exam at the passes tier (8 and 16 down months, start delayed 12
months; drop inside -20%).

Expectations, written first: the union's down beta is small (-0.17 at 1.5x), so the overlay holds about +0.15 to +0.25
SPY: x15_efit 1.85-2.00, 43-48%/yr, drop -18% to -21%; x2_efit 1.85-2.00, 58-64%/yr, drop -24% to -28% (kept). About
3.2-4.5% a month; neither reaches 10% a month.

Batch 110 fingerprint: `dfcbd3329b6b4e49`

## Batch 109: scale into the morning move on NQ (registered Dec 8 2026 before any number is read; protocol v3.3; asset futures, intraday; found by scan)

Why: the walk-forward timing scan (above) found 0 new patterns; the one effect that held out of sample is the morning
move carrying on to the close (NQ check-year t 2.96 at 10:30, 2.4 at 11:30, 2.1 at 12:00). Toluwani asked how the
search adapts (Dec 8 2026): build on that effect instead of adding filters. One counted trial, 481 -> 482 (after the
stock thread's batch 110), Bonferroni bar 3.882. Script `scripts/fut_scale_in_batch109.py` (selftest: days without
adds equal a third of the 10:30 rule; adds only in the 10:30 direction; a planted trend is found; fake-data dry run
of the run step passed).

- `fut_morning_scale_in`: batch 84's rule as three slices of 2/3x: at 10:30, then at 11:30 and at 12:00 only if the
  move since 09:30 still points the same way as at 10:30. Each slice keeps its own stop (other end of the range so far,
  clipped 0.3%-1.2%) and exits at 15:59. A stopped 10:30 slice does not block the adds. NQ 1 point a side per slice
  (2x/3x stress).
- Label: found by scan (the scan and batches 82-101 saw this data), so it is a hindsight result whatever the number.
- Expectations written first: Sharpe 0.7-1.0 (10:30 alone 0.89; adds share its days, so the gain is mainly fewer
  bad-day losses); below the bar. If it beats 0.89 with a smaller drop, it goes to Toluwani for paper (hindsight rules
  go to him, not the auto-paper rule).

Batch 109 fingerprint: `6e93de218f45d2ca`

### Batch 109 result (runner, Dec 7 2026 ~9:38 PM ET; ledger 482, row by the runner; bar 3.882)

| book | days | Sharpe 2020-on (before costs) | %/yr (SPY 13.6%, NQ hold 17.6%) | PF monthly (SPY 1.81) | worst drop | win rate (per slice) | pts/slice net (gross) | alpha t | DSR | 2x / 3x | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_morning_scale_in (found by scan) | 1,552 (4,039 slices) | 0.92 (1.21) | 21.3% | 2.55 | -16.8% | 49.5% | +6.3 (+8.3) | 2.56 | 0.75 | 0.63 / 0.34 | close to goal (hindsight) |
| 10:30 rule alone (batch 84, reference) | - | 0.89 | 24.2% | 2.32 | -25.9% | 47.7% | +5.9 (+7.9) | 2.47 | - | - | close to goal |

- By year: 2020 -1.6%, 2021 +12.5%, 2022 +66.7%, 2023 +24.9%, 2024 +17.0%, 2025 +24.1%, 2026 Q1 -0.7%. Every full year from
  2021 on is positive; the 10:30 rule alone lost in 2025. Corr with NQ 0.01.
- Average month about 1.6%; goal_10pct_month and the 30-point goal not met. Below the evidence bar (alpha t 2.56 < 3.88).
- Taught us: adding to the morning move only while it keeps going cut the worst drop by a third at the same Sharpe,
  so sizing beats filtering on this effect. Next adapts: batch 111 tests the exit side (scale out, and in plus out).

## Batch 111: scale out of the morning move, and scale in plus out, on NQ (registered Dec 8 2026 before any number is read; protocol v3.3; asset futures, intraday; found by scan)

Why: Toluwani (Dec 8 2026): "also start thinking of a scale out rule and a mix of both". Lessons file: the morning
follow-through is the one effect that holds; sizing (batch 109) helped where filters hurt. This batch tests the exit
side. 2 trials, 482 -> 484, Bonferroni bar 3.883. Script `scripts/fut_scale_out_batch111.py` (selftest: with no
target a piece equals batch 84's rule exactly; total cost equals the 10:30 rule's and batch 109's, so only exits
differ; targets fill at the limit; planted trend found; fake-data dry run of the run step passed).

- `fut_morning_scale_out`: batch 84's 10:30 rule (2x) in thirds sharing its stop: one third out at +0.5% from entry,
  one at +1.0%, the last rides to 15:59. Targets are limits filled one tick through (batch 85's walk2).
- `fut_morning_scale_both`: batch 109's three 2/3x slices (10:30; 11:30 and 12:00 only in the 10:30 direction), each
  split in half: one half out at +0.5% from that slice's entry, the other rides to 15:59; each slice keeps its stop.
- Label: found by scan (hindsight). Report lines as batch 109.
- Expectations written first: batch 85's single 0.6% target scored 0.60 (below 0.89), so taking profit early has cut
  this edge before; scale_out 0.6-0.85, scale_both 0.7-0.9, both with a higher win rate and fewer points a trade.
  If either beats 0.92 with a smaller drop, the exit side helps too.

Batch 111 fingerprint: `431c65471ded10a0`

### Batch 110 result (runner, Dec 7 2026 ~9:37 PM ET; ledger 481, row by the runner; bar 3.881)

| book | SPY overlay (mean since 2020) | 2020-on Sharpe (SE) | %/yr | mean / median month | PF monthly | worst drop | alpha t | DSR | 3x costs | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| hungry_union20_short_x15_efit | +0.26 | **2.02** (0.66) | 46.6% | 3.4% / 3.0% | 5.77 | -17.8% | 5.17 | 1.000 | 1.59 | robust 7/7, down beta -0.06 | **passes** |
| hungry_union20_short_x2_efit | +0.35 | 2.02 | 63.8% | 4.4% / 3.9% | 5.58 | -23.1% | 5.17 | 1.000 | 1.59 | robust 7/7, down beta -0.08 | kept: drop past the guard |

FIRST clean (pre-registered, no hindsight) book at the 2.0 stretch line. The all-history hedge beats batch 104's 36-month
version (1.94, -19.8%) and batch 106's down-day version (1.89, -19.3%) on Sharpe and drop. Exam earned (registered below);
a pass puts it on paper under the auto-paper rule. Expectations check: x15 2.02 (written 1.85-2.00: just above), 46.6%/yr
(43-48%, met), drop -17.8% (-18% to -21%: better); x2 2.02 (met), 63.8%/yr (58-64%, met), drop -23.1% (-24% to -28%:
better, still past the guard). Taught: the all-history down-month hedge is the right form across all three Form D books;
next: exam it, then use the mix-ingredients list (both desks) to find parts that earn in this book's bad months. About
3.4% a month (4.4% at 2x); 10% a month still out of reach. Chart: research/sharpe-search/batch110-union-allhistory.png.

## Exam of hungry_union20_short_x15_efit (registered Dec 8 2026 before any number is read; report only, 0 trials)

scripts/exam_uefit.py (selftest passes). Marks are exam_efit's: halves (own overlay per half) Sharpe >= 0.35 and alpha t
>= 1.0; 3x costs Sharpe >= 1.0; DSR >= 0.95 at 484+ trials; regime rule; overlay neighbours 8 and 16 down months and a
12-month delayed start, each Sharpe >= 1.2 AND regime rule AND drop inside -20%; drop >= -20%; RSP when in data. Rebuilt
first within 1e-5 of batch 110's stored series. A pass puts it on paper (auto-paper rule, Dec 7 8:57 PM ET).

Exam uefit fingerprint: `1b228f148c766aec`

## Mix ingredients report (registered Dec 8 2026; report only, 0 trials)

scripts/mix_ingredients.py (selftest passes). Toluwani (Dec 7 9:38 PM ET): the search should know when to pull back an
earlier book that could help a mix. Reads every stored daily book series in research/books (stocks and futures, kept or
closed; exam halves and diagnostics left out) and reports since 2020: Sharpe, %/yr, drop, correlation with SPY and with
the anchor (hungry_union20_short_x15_efit), and the mean month during the anchor's 12 worst months. Nothing is selected
here; any mix built from it is a hindsight trial registered on its own. Output research/books/mix_ingredients.csv; the
list is copied into docs/lessons-stocks.md.

Mix ingredients fingerprint: `d38abb8714171088`

## NQ buy-and-hold series for the site (Dec 8 2026; report only, 0 trials)

Toluwani: futures charts compare to NQ, not SPY. `scripts/nq_buy_hold_series.py` (fingerprint `79e101d951e14e0c`)
writes <data>/research/books/nq_buy_hold.csv (day,ret) with batch 50's roll-aware NQ buy and hold, 15:59 to 15:59,
on SPY's trading days 2020-01-02 to 2026-03-31; sessions with no closing bar read 0 (count printed). The nightly
futures paper tracker now adds nq_ret (NQ held long, same days) to each book's csv. The pass rule still measures
alpha against SPY; switching that would be a rule change.

### Batch 111 result (runner, Dec 7 2026 ~9:44 PM ET; ledger 484, row by the runner; bar 3.883)

| book | Sharpe 2020-on (before costs) | %/yr (NQ hold 17.6%) | PF monthly | worst drop | win rate (per piece) | pts/piece net | alpha t | 2x / 3x | tier |
|---|---|---|---|---|---|---|---|---|---|
| fut_morning_scale_out | 0.88 (1.23) | 19.6% | 2.34 | -21.8% | 51.6% | +4.9 | 2.49 | 0.53 / 0.18 | close to goal (hindsight) |
| fut_morning_scale_both | 0.86 (1.25) | 15.9% | 2.58 | -13.0% | 53.6% | +4.6 | 2.40 | 0.48 / 0.09 | close to goal (hindsight) |
| fut_morning_scale_in (batch 109) | 0.92 (1.21) | 21.3% | 2.55 | -16.8% | 49.5% | +6.3 | 2.56 | 0.63 / 0.34 | close to goal (hindsight) |

- Scale out keeps the Sharpe (0.88 vs 0.89) and trims the drop (-21.8% vs -25.9%). In + out has the smallest drop of any
  futures rule (-13.0%) and the highest win rate, but gives up return. Both are more cost-sensitive at 2x-3x, because the
  targets cut the winners. Every full year from 2021 is positive for all three scaling versions; 2020 is flat.
- Taught us: on this effect the entry side (adding only while the move continues) matters more than the exit side;
  early profit-taking trades return for a smaller drop, as batch 85's target did. Next adapts: no more exit variants;
  the scale-in rule goes to Toluwani for paper (hindsight), and to the stock thread's cross-desk mix list.

## Exam uefit result (runner Dec 8 2026; report only, 0 trials)
hungry_union20_short_x15_efit: NOT passed, on one step. Rebuild exact (max diff 0.0, 2,742 days); halves A 1.76 / B 1.37
(both pass; half B worst drop -22.5%, not a halves mark); costs 1x 1.72 / 2x 1.66 / 3x 1.59 full sample (Sharpe halves at
14x costs); DSR 0.9997 at 484; regimes robust (pos 1.0, stress 1.0, down beta -0.06); drop -17.8% passes; RSP not in data.
Overlay neighbours: d8 2.00 passes, delay12 passes, d16 (16 down months before the hedge starts) 1.95 but worst drop
-20.73% vs the -20% guard -> fails. Same pattern as exam_efit: the book sits ~2 points inside the guard, so one
neighbour tips over. Expectation check: expected a narrow pass or a narrow fail on the drop; got the narrow fail.
Tier: "passes back-test, exam not passed (one neighbour drop -20.7%)". Already on paper at Toluwani's word (Dec 7 9:43 PM
ET); paper decides. No rule change (the -25% soft-limit idea stays a question for him, report only if he asks).

## Mix ingredients result (runner Dec 8 2026; report only, 0 trials)
374 stored daily series scored against the anchor hungry_union20_short_x15_efit. Its 12 worst months are sharp rising
months (2020-06, 2020-11, 2021-01, 2021-05/06/08/09, 2023-01, 2023-12, 2024-11, 2025-10, 2026-11: squeezes). Low
correlation and positive in those months: futures morning rules (first30/first60/morning families, corr with anchor and
SPY near 0), NQ trend filters (earn in them but track equities, corr SPY ~0.5), bond month-end books and rebal_flow_ls
(tiny returns). Long-equity books earn most in the bad months but are SPY in disguise (corr 0.75-0.9) with deep drops.
Output research/books/mix_ingredients.csv/.json. Used for batch 112.

## Batch 112 registration (Dec 8 2026; stocks turn; 2 trials, ledger 484 -> 486; HINDSIGHT)
scripts/cross_mix_batch112.py (selftest passes). The 2.0 short book plus the futures morning rules as a margin overlay:
mix return = anchor + w x each futures book's excess return over T-bills (futures need margin, not cash; a missing futures
day counts as flat). Stored series only, nothing re-weighted, no extra cost beyond each part's own.
- mix_v112a = hungry_union20_short_x15_efit + 0.5 x fut_morning_scale_in (b109) + 0.5 x fut_first60_follow (b84)
- mix_v112b = mix_v112a + 0.5 x fut_trend_50d (b68)
Both HINDSIGHT (parts picked from results and from the ingredients report): best tier is "kept / candidate", never a clean
pass. References (0 trials): the anchor and each part alone. Scored 2020-01-02 on; protocol v3.3 marks, monthly lines
10% (realistic) and 20% (stretch).
Expectations, written first: a 2.10-2.40, 52-60%/yr, drop -15% to -20%; b 2.00-2.35, 55-65%/yr, drop -16% to -22%;
about 3.8-4.5% a month, neither reaches 10% a month.

Batch 112 fingerprint: `fb23912690f1abc0`

## NQ VIX-regime scan, walk-forward (registered Dec 8 2026 before any number is read; report only, 0 trials)

Why (lessons file): the clock alone has no edge on NQ and the morning follow-through is the one effect that holds.
Published work finds intraday momentum stronger on high-volatility days (Gao, Han, Li and Zhou, "Market intraday
momentum", JFE 2018). New input: does the VIX regime, known the evening before, decide when that effect or any half
hour works? Script `scripts/nq_vix_scan.py` (reuses nq_timing_scan's buckets, cells and walk-forward rules unchanged;
selftest: a planted "stressed days carry on" effect survives, pure noise gives <= 1; fake-data dry run passed).

- Regimes from FRED closes before each globex day (VIXCLS, VXVCLS = VIX3M), fixed published bands, nothing fitted:
  calm VIX < 15, normal 15-25, stressed > 25, backwardation VIX >= VIX3M, spike VIX >= 1.10x the day before.
- Per regime: map A (46 half-hour buckets) and map C (follow-through at 12 decision times): 290 cells, Bonferroni bar
  about 3.76.
- Same four folds, selection, survival rule (4/4 selected, 4/4 check sign, Stouffer t >= 2, 5 of 7 years) and 20-run
  sign-flip null as the timing scan. Survivors become counted rule trials labelled "found by scan" and go to forward
  paper.
- Expected: map C stronger in stressed and spike regimes (the published effect); 0-2 survivors; anything in map A is
  likely noise.

NQ VIX scan fingerprint: `d054d819fe608e8c`

## Drop tier report (registered Dec 8 2026; report only, 0 trials): before/after for a soft -25% drop guard
Toluwani, Dec 8 2026 (via the coordinator): keep -20% for a full pass; a book whose only miss is a worst drop between -20%
and -25% would read "passes (soft drop)", may go to paper by the auto-paper rule, never to real money until paper
confirms, and runs with a brake that halves size while more than 15% under its peak. The project rule asks for a
before/after first, so this report runs before the tier is adopted. scripts/drop_tier_report.py re-derives every stored
result's pass (batch json with tier_v33, batch 28 on) under -20% (now), soft -25% and hard -25%, applying the limit to
both drop guards (2020-on worst drop and the 2008/2020/2022 crash windows); every other mark unchanged. Books that move are
replayed with the brake. Exam steps that failed with a drop inside [-25%, -20%) are listed for a hand check.
Expectations, written first: 5-15 results move, mostly hindsight mixes and the hedged short family (b100 union x15 bfit
-20.1%, b110 union x2 efit -23.1%, b104 union x2 dfit -25.9% stays out); among exams, exam_efit (hungry d16 -20.85%) and
exam_uefit (d16 -20.73%) and exam_ddfit (w126 -20.7%) show in the soft band; the brake trims drops by 2-5 points and
costs 0-0.1 Sharpe. Adoption needs this result shown to him first.

Drop tier fingerprint: `2c26ae97044544ae`

## Batch 112 result (runner Dec 7 2026 9:54 PM ET; ledger 486; HINDSIGHT)
| mix | 2020-on Sharpe (SE) | %/yr | mean month | PF monthly | worst drop | alpha t | DSR | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| mix_v112a (anchor + 0.5 morning_scale_in + 0.5 first60_follow) | 2.00 (0.66) | 72.0% | 4.9% | 5.54 | -31.8% | 5.02 | 0.9999 | down beta -0.53, not robust | kept (hindsight) |
| mix_v112b (+ 0.5 trend_50d) | 2.13 (0.69) | 81.1% | 5.4% | 6.74 | -30.2% | 5.30 | 0.99996 | down beta -0.43, not robust | kept (hindsight) |
| anchor hungry_union20_short_x15_efit (ref) | 2.02 (0.66) | 46.6% | 3.4% | 5.77 | -17.8% | 5.01 | 0.9998 | robust | passes (ref) |
Futures refs (2020-01..2026-03): morning_scale_in 0.92, first60_follow 0.88, trend_50d 0.79. Part correlations with the
anchor ~0 (0.03 / -0.01 / 0.01) as the ingredients report said, BUT the two morning rules correlate 0.84 with each other.
Expectation check: return and Sharpe in range (b slightly above), DROP WRONG (expected -15..-20%, got -30..-32%) and
regimes fail: weight 1.0 on what is really one futures bet (two 0.84-correlated rules, each -17%/-26% drops, both worst in
covid) stacks its drawdown on top of the anchor's. Neither 10%/month. Lesson: count correlated ingredients as one part;
size the futures overlay by its own drop (<= ~0.3 total) before adding it. No paper, no exam (hindsight).

## Drop tier report result (runner Dec 7 2026 9:58 PM ET; report only, 0 trials)
356 stored results re-graded. Passes (any tag) 73 -> 90 under the soft -25% guard; clean passes 22, plus 7 clean
"passes (soft drop)". Distinct tested books that move (references that repeat a parent left out):
| book | 2020-on Sharpe | worst drop | with -15% brake: Sharpe / %yr / drop |
|---|---|---|---|
| hungry_union20_short_x15_bfit (b100) | 1.89 | -20.1% | 2.02 / 39.7% / -19.1% (raw 2.05 / 42.9%) |
| hungry_union20_short_x2_efit (b110) | 2.02 | -23.1% | 2.12 / 59.7% / -19.6% (raw 2.14 / 63.8%) |
| formd_hungry20_short_x2 (b96) | 1.67 | -20.9% | 1.84 / 32.4% / -18.2% (raw 1.84 / 34.1%) |
| hungry_union20_short_x15 (b92) | 1.79 | -20.7% | 1.96 / 37.6% / -20.4% (raw 1.95 / 40.7%) |
| formd_hungry40_short (b86, variant) | 1.43 | -23.2% | 1.64 / 21.1% / -20.4% (raw 1.65 / 22.7%) |
| blend_v28 / v30 / v33 (mixes, hindsight) | 1.46 / 1.53 / 1.92 | -23.2 / -22.5 / -20.8% | drops -20.2 / -20.4 / -18.3% |
(Brake columns use the full stored series, so raw Sharpe differs from the walk-forward figure.) Exam steps failing only on
a drop inside [-25%, -20%): exam_uefit d16 (-20.7%), exam_efit hungry d16 (-20.9%), exam_ddfit w126 (-20.7%), exam_dfit
m24/d16 (-20.9%; dfit also failed regimes, so it stays failed). In every case the neighbour's drop equals the unhedged
book's own: the hedge is dormant there. Expectation check: 8 moved (5-15 expected); brake trims 0.3-3.6 points (2-5
expected) at -0.08..+0.09 Sharpe and 1.5-4 points of return a year. Tier table: research/books/drop_tier_report.csv/.json.

## Soft drop tier ADOPTED (Toluwani yes Dec 8 2026 via the coordinator, after this before/after)
Full "passes" keeps the -20% guard. A result whose only miss is a worst drop (2020-on or crash window) between -20% and
-25% reads "passes (soft drop)". It may go to paper by the auto-paper rule (pre-registered, no hindsight, exam passed with
the same soft band on drop steps), never to real money until paper confirms, and any live sizing of it carries the brake:
half size while the book is more than 15% under its peak, full again once back above. Evidence bar, DSR, 3x costs,
regimes and every other mark unchanged. Under it, exam_uefit (hungry_union20_short_x15_efit) and exam_efit's
formd_hungry20_short_x2_efit read "passed (soft drop)"; both are already on paper. No other paper change.

## Batch 114 registration (Dec 8 2026; stocks turn; 2 trials, ledger 486 -> 488; HINDSIGHT)
scripts/cross_mix_batch114.py (selftest passes): batch 112's margin overlay resized by its lesson. Correlated ingredients
count as one part (first60_follow dropped: corr 0.84 with morning_scale_in); each overlay part weighted so weight x its own
worst drop is about 5 points: mix_v114a = hungry_union20_short_x15_efit + 0.25 x fut_morning_scale_in; mix_v114b = a +
0.25 x fut_trend_50d. Same engine, references and marks as batch 112; hindsight, best tier "kept".
Expectations, written first: a 2.05-2.25, 54-60%/yr, drop -18% to -23%; b 2.05-2.30, 57-64%/yr, drop -18% to -24%; about
3.8-4.3% a month; regimes may still fail on down beta; neither reaches 10% a month.

Batch 114 fingerprint: `1fd692bee75614b6`

### NQ VIX-regime scan result (runner, Dec 7 2026 9:57 PM ET; report only, ledger unchanged)

- 290 cells x 4 folds; regime days 2020-2026Q1: calm 296, normal 966, stressed 352, backwardation 118, spike 140.
  SURVIVORS: 0 (sign-flip null mean 0.05, max 1). No cell reached the bar (3.76).
- Follow-through by regime (check-year t): stressed days carry on a little at every time from 11:00 to 13:00
  (t 1.4-1.8), normal days best at 10:30 (1.6), calm days 10:30 (1.5); after a VIX spike the move slightly reverses
  (t -0.2 to -0.9). None is strong enough, and the published "stronger on volatile days" effect is weak on NQ since 2020.
- Watch list only: normal-VIX 14:30 up (scan t 3.0-3.6, faded in 2024), the same as the plain timing scan.
- Chart: /mnt/project-files/research/futures/nq-vix-scan.png (private project files).
- Taught us: the morning follow-through does not depend on the VIX regime, so a VIX filter would be another day filter
  (lesson 5). Next adapts: no VIX rule; futures rule search on NQ prices plus daily macro inputs has run dry at this
  sample; next futures work = forward paper of the 11 books, cross-desk mixes with small futures weights, and new
  inputs only when new data exists (options positioning archive).

## Batch 114 result (runner Dec 7 2026 10:04 PM ET; ledger 488; HINDSIGHT)
| mix | 2020-on Sharpe (SE) | %/yr | mean month | PF monthly | worst drop | alpha t | DSR | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| mix_v114a (anchor + 0.25 morning_scale_in) | 2.16 (0.70) | 52.6% | 3.7% | 6.63 | -18.9% | 5.26 | 0.99996 | robust, down beta -0.13 | passes (hindsight) |
| mix_v114b (+ 0.25 trend_50d) | 2.26 (0.72) | 56.7% | 4.0% | 7.30 | -18.9% | 5.44 | 0.99999 | robust, down beta -0.08 | passes (hindsight) |
| anchor (ref) | 2.02 (0.66) | 46.6% | 3.4% | 5.77 | -17.8% | 5.01 | 0.9998 | robust | passes (ref) |
Expectation check: all inside the written ranges (a 2.05-2.25 / 54-60% -> 2.16 / 52.6%, slightly under on return; b
2.05-2.30 / 57-64% -> 2.26 / 56.7%; drops -18.9% inside -18..-24%); regimes passed (I expected they might fail).
mix_v114b is the best mix to date (blend_v88 2.01 before) and passes every mark, but HINDSIGHT (anchor, parts and size
picked from results) and the futures legs end 2026-03 (flat after), so it is a candidate for paper, never a clean pass.
The runner's ledger note for batch114 says "batch 112" (copied text; ledger append-only, noted here). Paper needs
Toluwani's word (hindsight).

## Batch 116 registration (Dec 8 2026; stocks; 2 trials, ledger 488 -> 490)
scripts/prior_union_batch116.py (selftest passes): batch 110's union books with the all-history down-month hedge, except
that until it has 12 down months the hedge holds a +0.25 SPY prior instead of nothing (never dormant).
hungry_union20_short_x15_pfit (3%/position, cap 75%) and hungry_union20_short_x2_pfit (4%, cap 100%); both "(variant)"
(prior set after batch 108 showed the 0.37-0.40 settled weight). References: batch 92 parents, batch 104/106/110 hedged
versions. Expectations, written first: 2020-on numbers match batch 110 within 0.02 (x15 ~2.02 / -17.8%; x2 ~2.02 /
-23.1% = soft drop); the difference should show only in an exam (d16 and delay12 neighbours hold the prior). Exam earned at
the passes tier (soft drop counts for x2 per the Dec 8 tier).

Batch 116 fingerprint: `c78f1dcd0e0b99bf`

## Batch 116 result (runner Dec 7 2026 ~10:15 PM ET; ledger 490)
| book | 2020-on Sharpe (SE) | %/yr | mean month | PF monthly | worst drop | regimes | tier |
|---|---|---|---|---|---|---|---|
| hungry_union20_short_x15_pfit | 1.97 (0.65) | 45.6% | 3.3% | 5.59 | -17.7% | FAIL (pos 0.71, stress 1/3, covid -7%) | kept (variant) |
| hungry_union20_short_x2_pfit | 1.99 (0.66) | 62.6% | 4.4% | 5.46 | -22.9% | FAIL (same) | kept (variant; soft drop band) |
Expectation WRONG: I expected 2020-on to match batch 110 within 0.02; instead the warm-up reaches into early 2020, so the
+0.25 SPY prior was held through the covid crash (the dormant hedge held nothing there and the short book gained). Overlay
mean since 2020 0.27. Lesson: a long-SPY prior protects against squeezes but costs in crashes; the dormant start of the
all-history hedge was helping in covid and hurting in squeezes. No exam earned (regimes). Both books ON PAPER by owner
veto (Toluwani, Dec 8 2026: every batch 116 book, to watch its paper returns), honest label "kept, regimes fail".

## Batch 118 registration (Dec 8 2026; stocks; 2 trials, ledger 490 -> 492)
scripts/hybrid_union_batch118.py (selftest passes): batch 110's union books (x1.5 / x2) with the all-history down-month
hedge, holding the book's own down-day beta (batch 106's overlay) during the warm-up instead of nothing (b110) or a fixed
+0.25 (b116, failed regimes in covid). Both "(variant)". Expectations, written first: 2020-on within 0.05 of batch 110
(x15 1.98-2.03, drop -17.5% to -19%; x2 ~2.0, drop -22% to -23.5%, soft band); regimes stay robust; exam earned at the
passes tier, where my guess is the d16 neighbour still drops about -20.3% (warm-up hedge too small).

Batch 118 fingerprint: `e6c93fb894425e04`

## Batch 118 result (runner Dec 7 2026 ~10:25 PM ET; ledger 492)
| book | 2020-on Sharpe (SE) | %/yr | mean month | PF monthly | worst drop | alpha t | DSR | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| hungry_union20_short_x15_hfit | 2.01 (0.66) | 46.5% | 3.4% | 5.76 | -18.2% | 5.14 | 0.9997 | robust (down beta -0.05) | passes (variant) |
| hungry_union20_short_x2_hfit | 2.01 (0.66) | 63.5% | 4.4% | 5.56 | -23.7% | 5.14 | 0.9997 | robust (down beta -0.06) | kept (variant) = passes (soft drop) |
3x costs 1.59 (full sample). Overlay mean since 2020 +0.26 SPY (min -0.08, max 0.44). Expectation check: inside every
written range (x15 1.98-2.03 -> 2.01, drop -17.5..-19 -> -18.2; x2 drop -22..-23.5 -> -23.7, a touch deeper; regimes
robust as expected). Lesson: a data-driven warm-up keeps covid intact (unlike b116's fixed prior). Both earn an exam.

## Exam uhfit (registered Dec 8 2026; report only, 0 trials)
scripts/exam_uhfit.py (selftest passes): exam_uefit's marks on both batch 118 books, one look, rebuild within 1e-5, drop
marks by tier: -20% for x15_hfit, -25% (soft band) for x2_hfit, on the book and every overlay neighbour. Neighbours d8, d16
(min down months) and delay12 (monthly estimate starts 12 months late, warm-up hedge held meanwhile). DSR at 492+.
Expectations, written first: halves, 3x costs, DSR, regimes pass as in exam_uefit; d16 is the risk: the warm-up hedge is
small, so my guess is x15's d16 drop lands about -20.3% (fail) and x2's about -24% (pass in the soft band). Pass -> x15
auto-paper; x2 paper with the soft-drop label and -15% brake.

Exam uhfit fingerprint: `11142e85ec9cfe34`

## Exam uhfit result (runner Dec 7 2026 ~10:40 PM ET; report only)
hungry_union20_short_x15_hfit: PASSED every step. Rebuild exact (0.0, 2,742 days); halves A 1.76 / B 1.36; 3x costs 1.59;
DSR 0.9997 at 492; regimes robust (down beta -0.05); neighbours d8 2.00 (-17.4%), d16 1.99 (-19.3%), delay12 2.01
(-18.2%), all robust and inside -20%; drop -18.2%; RSP not in data. -> AUTO-PAPER (rule of Dec 7 8:57 PM ET): added to
scripts/paper_track.py. First book at the 2.0 stretch line that was pre-registered and passed its exam (variant of the
union family: the warm-up rule was written after batch 116).
hungry_union20_short_x2_hfit: NOT passed, on one step by 0.02 points: d16 neighbour drop -25.02% vs the -25% soft mark
(all else passes; book drop -23.7%). Not on paper.
Expectation check: I guessed x15's d16 would fail at about -20.3%; it held at -19.3% (the down-day warm-up does carry the
squeeze months). x2 guess (-24%, pass) was wrong by a hair.

## Batch 120 registration (Dec 8 2026; stocks; 1 trial, ledger 492 -> 493; HINDSIGHT)
scripts/cross_mix_batch120.py (selftest passes): mix_v120b = hungry_union20_short_x15_hfit (exam passed) + 0.25 x
fut_morning_scale_in + 0.25 x fut_trend_50d, batch 114's overlay rule with the anchor swapped from x15_efit to x15_hfit.
Expectations, written first: within 0.05 of mix_v114b (2.21-2.30, 55-58%/yr, drop -18.5% to -19.5%), regimes robust,
about 4% a month. Hindsight: candidate for paper only by Toluwani's word.

Batch 120 fingerprint: `78d63df74ea7d961`

## MILESTONE (Dec 8 2026): first exam pass at the Sharpe 2.0 stretch line
hungry_union20_short_x15_hfit (batch 118; exam uhfit passed every step) is the first book that (1) was registered before
it ran, (2) cleared every back-test bar of protocol v3.3 at 2020-on Sharpe >= 2.0 (2.01 +/- 0.66, 46.5%/yr, 3.4%/month,
drop -18.2%, alpha t 5.14 vs bar 3.887, DSR 0.9997 at 492 trials, regime robust, 3x costs 1.59), and (3) then passed its
exam (halves 1.76/1.36, neighbours 2.00/1.99/2.01 inside -20%). Path: hungry union (b92, 1.79, exam passed) -> sized 1.5x
(drop -20.7%) -> SPY hedge measured in falling months over all history (b110, 2.02, exam missed by 0.7 pts) -> warm-up
hedge from the book's own down-day beta (b118). Caveats: labelled variant (warm-up rule written after b116); SE 0.66 means
the true Sharpe could be ~0.7-3.3; one sleeve of small-cap shorts; 3.4%/month is a third of the 10%/month line. Forward
paper (from Dec 8 2026, auto-paper rule) is the final exam; no real money until paper confirms.

## Batch 120 result (runner Dec 7 2026 ~10:45 PM ET; ledger 493; HINDSIGHT)
mix_v120b (exam-passed hungry_union20_short_x15_hfit + 0.25 fut_morning_scale_in + 0.25 fut_trend_50d): 2.25 (0.72),
56.5%/yr, 4.0% a month, PF monthly 7.23, drop -18.9%, alpha t 5.39, DSR 0.99999, regimes robust (down beta -0.06) =
passes (hindsight). Expectation check: inside every range (2.21-2.30, 55-58%, -18.5..-19.5%). Same as mix_v114b to 0.01;
the anchor swap costs nothing. Candidate for paper only by Toluwani's word.

## Batch 122 registration (Dec 8 2026; stocks; 2 trials, ledger 493 -> 495)
scripts/hybrid_fit_batch122.py (selftest passes): batch 118's hedge (all-history down-month beta, down-day-beta warm-up;
exam_uhfit passed), unchanged, on batch 108's Form D books: formd_fastburn20_short_x3_hfit (6%/position, cap 150%) and
formd_hungry20_short_x2_hfit (4%, cap 100%); both "(variant)". References: b94/b96 unhedged, b102 dfit, b108 efit.
Expectations, written first: within 0.05 of batch 108 (fastburn 1.93-2.00, drop -15% to -16.5%; hungry 1.90-1.96,
drop -18.5% to -19.5%), regimes robust; each earns an exam at the passes tier.

Batch 122 fingerprint: `4aafb72e702da132`

## Batch 122 result (runner Dec 7 2026 ~10:58 PM ET; ledger 495)
| book | 2020-on Sharpe (SE) | %/yr | mean month | PF monthly | worst drop | alpha t | DSR | 3x costs (full) | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| formd_fastburn20_short_x3_hfit | 1.95 (0.65) | 47.6% | 3.5% | 5.47 | -15.5% | 4.61 | 0.9994 | 1.61 | robust (down beta -0.19) | passes (variant) |
| formd_hungry20_short_x2_hfit | 1.92 (0.64) | 41.6% | 3.1% | 5.58 | -18.8% | 4.73 | 0.9995 | 1.60 | robust (down beta -0.15) | passes (variant) |
Expectation check: inside every range (fastburn 1.93-2.00 -> 1.95, drop -15..-16.5 -> -15.5; hungry 1.90-1.96 -> 1.92,
drop -18.5..-19.5 -> -18.8). Both earn an exam.

## Exam fhfit (registered Dec 8 2026; report only, 0 trials)
scripts/exam_fhfit.py (selftest passes): exam_efit's steps and marks on both batch 122 books with exam_uhfit's delayed-start
neighbour (warm-up held), DSR at 495+, drop mark -20% for both. Expectations, written first: halves, costs, DSR pass;
the risks are fastburn's d8 regime (failed in exam_efit; the warm-up should help) and hungry's d16 drop (-20.85% in
exam_efit; the warm-up held -19.3% on the union). Pass -> auto-paper.

Exam fhfit fingerprint: `7635db6a39f2c249`

## Exam fhfit result (runner Dec 7 2026 ~11:05 PM ET; report only)
Both batch 122 books PASSED every step (rebuild diff 0.0 on 2,742 days; DSR at 495 trials; RSP "not in data"):
| book | halves A / B | 3x costs (full) | DSR | regimes | d8 / d16 / delay12 drop | verdict |
|---|---|---|---|---|---|---|
| formd_fastburn20_short_x3_hfit | 1.49 / 1.54 | 1.61 | 0.9994 | robust (pos 1.0, stress 1.0, down beta -0.19) | -15.5% / -17.2% / -15.5% (all robust) | exam passed |
| formd_hungry20_short_x2_hfit | 1.55 / 1.43 | 1.60 | 0.9995 | robust (pos 1.0, stress 1.0, down beta -0.15) | -18.75% / -19.9% / -18.75% (all robust) | exam passed |
Expectation check: halves, costs, DSR passed as expected; both named risks cleared (fastburn's d8 regime now robust;
hungry's d16 drop -19.9% vs -20.85% under exam_efit). The never-dormant warm-up fixes the efit exam failures on all
three books it has been tried on. Auto-paper rule: both go on paper (paper_track, Dec 8 22:40 ET run on).

## Batch 124 registration (Dec 8 2026; stocks; 2 trials, ledger 495 -> 497; HINDSIGHT)
scripts/guard_union_batch124.py (selftest passes): batch 118's union x15 / x2 hfit books, unchanged, except no new short
is opened on an event dated on a day batch 57's ew63x marker is on (pool equal-weight 63-session return more than 15
points above SPY's; same eligibility filters; open positions run their 20 sessions). Hindsight: the marker was written
in batch 57 with the 2020-21 squeeze in view, so neither book can auto-paper. References: batch 118 hfit series, b92
parents. Expectations, written first: the marker fires on few days, Sharpe moves under 0.1 either way; if the union's
worst drop is the 2020-21 squeeze, x2's drop moves from -23.7% toward -20% and x15's from -18.2% toward -16%; if the
drop sits elsewhere nothing changes and the guard is closed for this book.

Batch 124 fingerprint: `51cb9e6fadb62fd2`

## Batch 124 result (runner Dec 7 2026 ~11:15 PM ET; ledger 497; HINDSIGHT)
Marker on 52 of 2,743 sessions (spells from 2020-06-15, 2020-12-10..2021-03-11); 84 of 5,393 union events dropped.
| book | 2020-on Sharpe (SE) | %/yr | mean month | PF monthly | worst drop | alpha t | DSR | 3x costs (full) | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| hungry_union20_short_x15_hfit_g63 | 2.10 (0.68) | 46.7% | 3.4% | 6.04 | -18.2% | 5.44 | 0.9998 | 1.66 | robust (down beta -0.05) | passes (hindsight) |
| hungry_union20_short_x2_hfit_g63 | 2.10 (0.68) | 63.9% | 4.4% | 5.83 | -23.65% | 5.44 | 0.9998 | 1.66 | robust (down beta -0.07) | kept (hindsight; soft-drop band) |
References (batch 118): x15_hfit 2.01, 46.5%/yr, -18.2%; x2_hfit 2.01, 63.5%/yr, -23.7%. Every per-year PF above x1.1.
Expectation check: Sharpe moved +0.09 (inside "under 0.1"); drops did NOT move (x15 -18.2%, x2 -23.65% vs -23.7%), the
second case written first: the union's worst drop is not the 2020-21 squeeze, so the guard is CLOSED for this book. The
Sharpe lift is the squeeze months' losses removed (hindsight marker), not a drop fix; nothing goes to paper.

## Drop anatomy (registered Dec 8 2026; report only, 0 trials)
scripts/drop_anatomy.py (selftest passes): for the union hfit books (x15, x2, x2_g63), the Form D hfit books and the
unhedged union, the three deepest drawdowns since 2020 with peak/trough/recovery dates, SPY and pool-minus-SPY over each
peak-to-trough window, and the book's months. Report only; the next drop rule is designed from it, not chosen here.
Expectation, written first: the worst drops sit in a rising, broad small-cap tape (pool beating SPY) outside Dec 2020 -
Mar 2021, most likely late 2023 / 2024 rallies; if instead they sit in falling markets, the hedge (not the squeeze) is the
gap.

Drop anatomy fingerprint: `dcde573c8fb016f3`

## Drop anatomy result (runner Dec 7 2026 ~11:42 PM ET; report only)
Three deepest drawdowns since 2020 (peak -> trough, depth, SPY and pool-minus-SPY over the window):
| book | 1st | 2nd | 3rd |
|---|---|---|---|
| union x15_hfit | 2020-03-13 -> 06-26, -18.2% (SPY +12.2%, pool +8.0) | 2020-11-10 -> 2021-02-17, -16.3% (SPY +11.3%, pool +21.7) | 2021-04-20 -> 06-25, -14.4% (SPY +3.8%, pool +4.3) |
| union x2_hfit | same window, -23.65% | same, -21.2% | same, -18.9% |
| union x2_hfit_g63 | 2020-03-13 -> 06-26, -23.65% | 2021-04-20 -> 06-25, -19.2% | 2024-09-13 -> 11-29, -14.3% (SPY +7.5%, pool +3.2) |
| fastburn x3_hfit | 2025-11-10 -> 12-09, -15.5% (SPY +0.2%) | 2020-11-16 -> 2021-02-17, -15.4% | 2024-03-04 -> 04-15, -14.9% (SPY -1.2%) |
| hungry x2_hfit | 2020-11-09 -> 2021-02-17, -18.75% | 2021-03-05 -> 03-17, -16.7% (8 sessions) | 2025-09-30 -> 10-21, -11.5% |
| union (1x, no overlay) | 2020-03-16 -> 2021-02-17, -14.1% (233 sessions) | 2021-04-20 -> 06-25, -10.3% | 2024-09-13 -> 11-29, -8.1% |
Expectation check: half right. The union's drops are rising tapes with the pool beating SPY, as written, but the worst
is the 2020 crash-rebound (late March and June 2020: -8% and -11% months at 1.5x), not 2023/24; the squeeze is second
(which is why batch 124's guard moved Sharpe but not the worst drop). The Form D books' worst drops are short and
scattered (Nov 2025, Mar-Apr 2024, Mar 2021), with no common tape. Reading: the union's limit is short pain in sharp
small-cap rallies (crash rebound, squeeze, spring 2021); each guard against one of them would be written with that
episode in view (hindsight, never auto-paper) and there are only three episodes to fit. No more drop-guard trials on
these books: x15 stays the exam-passed book, x2 stays in the soft band, and paper decides.

## Short-interest probe (registered Dec 8 2026; report only, 0 trials)
New information source for the stock search: FINRA's twice-monthly equity short interest (the outstanding short
position per name; batches 42/56 used daily short VOLUME, which is trading flow, not position). The lessons say the
union and Form D shorts lose in sharp small-cap rallies, which short squeezes drive; short interest is the direct
measure of that fuel, and a crowded short is also a known return signal on its own. Before any trial, scripts/si_probe.py
(selftest passes) asks FINRA's public API (consolidatedShortInterest; POST/GET, no key) and the CDN file pattern whether
exchange-listed history reaches 2017 or earlier, and prints fields and first rows (research/short_interest/probe.json).
Batch plan, written now and registered only if history_ok (else "not in data" on the free route, 0 trials spent):
si_crowded20_short (fresh rise to the top 2% of days-to-cover in the pool), formd_union filters by days-to-cover
(low-crowding variant of hungry_union20_short_x15_hfit; expected to cut the squeeze months), and si_cover20_long
(big drop in short interest). Expectations will be written with the registration.

Short-interest probe fingerprint: `063fa400bbee3ec6`

## Short-interest probe result (runner Dec 7 2026 ~11:54 PM ET; report only)
API: POST with a symbol filter and a sort refused (400: sorting needs settlementDate as an EQUAL filter); plain GET
works (fields include currentShortPositionQuantity, previousShortPositionQuantity, daysToCoverQuantity, settlementDate;
first rows 2020-04-15). CDN files work: shrt20240112.csv and shrt20190115.csv both 200, pipe-separated, with NYSE names
(Agilent first), so exchange-listed history reaches 2019 at least. The probe's history_ok flag read false only because
its sorted API asks failed; the CDN answers the question. Batch 126's fetch records how far back the files go; a book
with under 252 sessions or 200 events reads "not in data".

## Batch 126 registration (Dec 8 2026; stocks; 3 trials, ledger 497 -> 500; NEW SOURCE: FINRA short interest)
scripts/si_batch126.py (selftest passes; rules and expectations in its docstring, copied here in short): fetch = FINRA
CDN twice-monthly files 2016-01..2026-11 (pool rows only, research/short_interest); a row is known 8 business days
after settlement. si_crowded20_short (days-to-cover enters the pool's top 2%, short 20, SPY hedge, 1 per name per 60 d);
si_cover20_long (short interest down >= 30% from the previous file with previous days-to-cover >= 5, long 20);
hungry_union20_short_x15_hfit_lowsi (variant: union events minus names at or above the file's 90th percentile of
days-to-cover; batch 118's book and overlay). Rebuild check: unfiltered union x15 must match batch 92 (corr >= 0.999).
Expectations, written first: crowded shorts 0.3-0.8 with drops past -20%; covering longs 0-0.5; the low-crowding union
keeps Sharpe within 0.1 of 2.01 and should shrink the Nov 2020 - Feb 2021 loss; if its worst drop does not improve,
short interest adds nothing to the union book.

Batch 126 fingerprint: `01377b8e6f1d27cb`

## Batch 126 result (runner Dec 8 2026 12:08 AM ET; ledger 500)
Fetch: 214 FINRA files; pool rows from 2017-12-29 to 2026-08-31 (none before 2018 on the CDN; 2016-17 and Nov 2026
missing); 4,974 pool names.
| book | 2020-on Sharpe (SE) | %/yr | mean month | PF monthly | worst drop | alpha t | DSR | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| si_crowded20_short | -0.09 (0.38) | 1.6% | 0.2% | 1.17 | -25.4% | -0.36 | 0.00 | not robust | below |
| si_cover20_long | -0.41 (0.40) | -0.6% | 0.0% | 0.96 | -19.3% | -1.14 | 0.00 | not robust | below |
| hungry_union20_short_x15_hfit_lowsi | 2.00 (0.66) | 45.8% | 3.3% | 5.72 | -19.1% | 5.07 | 0.9996 | robust | passes (variant) |
Expectation check: crowded shorts BELOW the 0.3-0.8 range written first (no edge after costs; lost most in the 2020-21
recovery window); covering longs below 0 (expected 0-0.5); the low-crowding union variant dropped only 280 of 5,393
events (2,512 had no file row), Sharpe 2.00 vs 2.01, worst drop -19.1% vs -18.2% (WORSE). By the rule written first,
short interest adds nothing to the union book: no exam (the passes tier earns one by the general rule, but the variant
is the same book with a worse drop; recorded, not examined). Short-interest family CLOSED; files kept under
research/short_interest.

## Batch 128 registration (Dec 8 2026; stocks; 2 trials, ledger 500 -> 502; NEW EVENT FAMILY: name changes)
scripts/namechg_batch128.py (selftest passes; rules and expectations in its docstring): Alpaca corporate-actions
name_change rows (the feed that worked in batches 76/78) -> research/alpaca_ca/name_changes.csv; event = process date,
pool symbol new or old, one per company per 365 days. namechg20_short (all) and namechg_raise20_short (a Form D, 8-K
3.02 or 424B5 raise in the prior 365 days). Expectations, written first: namechg20 0.2-0.7; namechg_raise 0.5-1.2 or
"not in data". Correlation reference: hungry_union20_short.

Batch 128 fingerprint: `2b048b03eaebd5d5`

## Batch 130 registration (Dec 8 2026; stocks; 2 trials, ledger 502 -> 504, queued behind batch 128; NEW EVENT FAMILY)
scripts/rights_batch130.py (selftest passes; rules and expectations in its docstring): Alpaca corporate-actions
rights_distribution and stock_dividend rows -> research/alpaca_ca/rights_stockdiv.csv; event = ex-date, one per company
per 365 days. rights20_short (rights offering = fresh supply sold to holders) and stockdiv20_short (paid in shares, not
cash). Expectations, written first: "not in data" likely for both (rare in the pool); with enough events, rights 0.3-1.0,
stock dividends -0.2 to 0.5. Designed before batch 128's result (it does not depend on it) so the runner stays busy.

Batch 130 fingerprint: `83b51226903f9ff5`

## Batch 128 result (runner Dec 8 2026 ~12:45 AM ET; ledger 502)
Feed: 11 requests all 200; 3,755 name changes, 1,014 touching pool names, first 2019-10-28 (the feed holds none earlier);
973 pool events (one per company per 365 d), 448 with a raise in the prior year.
| book | 2020-on Sharpe (SE) | %/yr | PF monthly | worst drop | alpha t (bar 3.89) | DSR | 3x costs (full) | regimes | corr w/ union | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| namechg20_short | 1.58 (0.57) | 14.6% | 4.42 | -11.1% | 3.53 | 0.960 | 1.20 | not robust (4/7; no events before Oct 2019) | 0.19 | kept |
| namechg_raise20_short | 1.30 (0.52) | 9.8% | 4.83 | -8.5% | 3.05 | 0.857 | 0.99 | not robust | 0.17 | kept |
556 events used / 543 names, gross about 8% (namechg); per-year PF every year above x1.1 (2023-25 above x2).
Expectation check: namechg20 ABOVE the 0.2-0.7 range written first; namechg_raise inside 0.5-1.2 but BELOW the plain
book, so the raise join does not sharpen it (unlike Form D, where hunger did). Not a pass: alpha t under the bar and the
regime rule fails mostly because the feed starts in late 2019 (the 2016-19 windows hold no trades). A new family with low
correlation to the union short (0.19): a mix part, and a candidate for an exam only once a longer event history exists.

## Batch 130 result (runner Dec 8 2026 ~12:50 AM ET; ledger 504)
Feed: 437 rows (314 stock dividends, 123 rights); pool: 38 stock-dividend and 23 rights events. Both "not in data" by the
200-event minimum, as expected first (rights 0.27, stock dividends 0.21; PF 32-33 on a handful of trades = PF trap).
Family closed for the pool.

## Batch 132 registration (Dec 8 2026; stocks; 2 trials, ledger 504 -> 506; HINDSIGHT)
scripts/cross_mix_batch132.py (selftest passes): batch 120's overlay rule; mix_v132a = hungry_union20_short_x15_hfit +
1.0 x namechg20_short; mix_v132b = mix_v120b's parts + 1.0 x namechg20_short. Expectations, written first: v132a 2.1-2.3,
drop no worse than -18.5%; v132b 2.3-2.5. Hindsight: paper only by Toluwani's word.

Batch 132 fingerprint: `79d7d9997c4ab4fe`

## Batch 134 registration (Dec 8 2026; stocks; 1 trial, ledger 506 -> 507; independent test of batch 128)
scripts/namechg_edgar_batch134.py (selftest passes; rules and expectations in its docstring): EDGAR submissions
formerNames for every pool CIK (cached research/sec_names), event = the date the old name ended, 2016 on, one per company
per 365 days, short 20 (batch 128's rule). namechg_edgar20_short; prints its 2016-07..2019-09 part alone (before
Alpaca's rename feed starts) and its correlation with namechg20_short. Expectations, written first: 0.8-1.4 since 2020,
2016-19 part positive; if 2016-19 is flat or negative, batch 128's result is a 2020s effect and stays "kept" only.

Batch 134 fingerprint: `8a0ffb0746b2ae65`

## Batch 134 result (runner Dec 8 2026 ~1:02 AM ET; ledger 507; pre-registered, no hindsight)
EDGAR formerNames for all 4,306 pool CIKs (0 failed): 3,713 name changes, 2,156 since 2016 -> 1,900 events (1,593 names,
550 before Oct 2019), 1,006 used.
| book | 2020-on Sharpe (SE) | %/yr (SPY) | mean month | PF monthly (SPY) | worst drop | alpha t (bar) | DSR | 3x costs | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| namechg_edgar20_short | 1.47 (0.55) | 14.0% (14.3%) | ~1.1% | 4.68 (1.89) | -10.0% | 3.59 (3.89) | 0.961 | 1.12 | robust (all windows, stress 3/3) | kept |
2016-07..2019-09 part alone: Sharpe 0.62 (817 days). Correlation with batch 128's namechg20_short 0.60. Full-history 1.25.
Fails the PF goal only on return a year (14.0% vs SPY 14.3%); misses the evidence bar (t 3.59 < 3.89).
Expectation check: 2020-on 1.47 vs 0.8-1.4 (slightly above); 2016-19 part positive as expected (0.62). Batch 128's
effect is NOT just a 2020s artefact: it holds on a second, independent record and in the earlier years, but it is weaker
there and stays "kept" (no exam: not a pass). It now has full regime coverage (robust), which batch 128 lacked.
Lesson: name changes are a real but small, low-correlation short (0.19 with the union book); a mix part, not a book.

## Batch 132 result (runner Dec 8 2026 ~12:50 AM ET; ledger 506; HINDSIGHT)
| mix | 2020-on Sharpe (SE) | %/yr | mean month | PF monthly | worst drop | alpha t | DSR | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| mix_v132a (x15_hfit + 1.0 namechg20_short) | 2.31 (0.73) | 62.6% | 4.3% | 8.0 | -22.4% | 5.74 | 0.99999 | robust | kept (hindsight; soft-drop band) |
| mix_v132b (v120b parts + 1.0 namechg20_short) | 2.52 (0.78) | 73.8% | 4.9% | 9.9 | -23.2% | 6.13 | 0.999999 | robust | kept (hindsight; soft-drop band) |
Part correlations since 2020: namechg vs union 0.19, vs futures parts ~0. Expectation check: Sharpe at or above the
ranges (2.31 vs 2.1-2.3; 2.52 vs 2.3-2.5), but the drop MISSED (-22.4% vs "no worse than -18.5%"): adding a full-size
second short book adds its losses on the same bad days even at 0.19 correlation (the two shorts share the small-cap
rally risk). Highest Sharpe on the ledger, hindsight; needs Toluwani's word for paper and would sit in the soft band.
Lesson: size the new part to keep the drop inside -20% (e.g. 0.5), not by correlation alone.

## Batch 136 registration (Dec 8 2026; stocks; 2 trials, ledger 507 -> 509; NEW DATA: PCAOB Form AP)
scripts/auditor_batch136.py (selftest passes; rules and expectations in its docstring). New source: PCAOB Form AP
(FirmFilings.zip, every issuer audit report since 2017 with the audit firm). Small auditor = the PCAOB's own line, a firm
with 100 or fewer issuer clients (distinct issuer CIKs on Form APs filed in the 365 days before; investment-company
audits left out), read from the issuer's latest Form AP filed before the event date. Trials: hungry_union20_short_smallaud
(batch 92's union events with a small auditor) and formd20_short_smallaud (all Form D events with a small auditor); base
rule short 20, 2%, cap 50%, SPY hedge. References (no trial): both parents rebuilt, restricted to Form AP coverage, and
their big-auditor halves; the rebuilt union must match batch 92's stored series (corr >= 0.999) or nothing is scored.
Expectations, written first: 55-75% of covered union events have a small auditor; small-auditor books within +/-0.3 of
their covered parents; a lift above one SE earns an exam; below the covered parent closes the join. Fetch exits non-zero
if the file cannot be read (no trial spent).

Batch 136 fingerprint: `0a5c754e40d7b432`

## Batch 136 result (runner Dec 8 2026 ~1:09 AM ET; ledger 509; pre-registered, no hindsight; NEW DATA PCAOB Form AP)
Form AP: 156,877 filings 2017-02..2026-12, 29,388 issuers, 734 firms. Union events 5,393: 4,216 covered by an earlier
Form AP, 2,311 small-auditor (55%; median firm 76 issuer clients). Form D events 4,366: 2,688 covered, 1,497 small (56%).
| book | 2020-on Sharpe (SE) | %/yr (SPY 14.3%) | mean month | PF monthly | worst drop | alpha t (bar 3.89) | DSR | 3x costs | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| hungry_union20_short_smallaud | 1.84 (0.63) | 19.7% | 1.5% | 6.11 | -8.6% | 4.68 | 0.996 | 1.45 | robust | PASSES (exam earned) |
| formd20_short_smallaud | 1.55 (0.56) | 13.6% | 1.1% | 5.48 | -8.8% | 4.24 | 0.983 | 1.28 | robust | kept (return < SPY) |
| ref: union covered / big-auditor half | 1.72 / 0.79 | 26.1% / 9.4% | | 4.70 / 2.73 | -13.6% / -9.1% | 4.91 / 2.96 | | | | reference |
| ref: Form D covered / big-auditor half | 1.55 / 0.80 | 18.1% / 7.3% | | 4.17 / 2.79 | -12.8% / -7.3% | | | | | reference |
Union rebuilt matched batch 92's stored series. Lifts over the covered parents: union +0.12 (< 1 SE), Form D 0.00.
Expectation check: small share 55% (inside 55-75%, at the low end); small-auditor books inside +/-0.3 of their parents as
expected; NOT expected: the big-auditor halves read only 0.79-0.80, so the auditor line splits the edge (small-auditor
issuers carry it; the same events at bigger firms are half as good). The union book passes on its own merits (near the
1.8 flag) with a smaller drop than its parent but less return (fewer names, gross 8.5%). Exam earned (passes tier).

## Exam of hungry_union20_short_smallaud (registered Dec 8 2026 before any number is read; report only, 0 trials)
scripts/exam_smallaud.py (selftest passes; marks in its MARKS): rebuild must match batch136_hungry_union20_short_smallaud
within 1e-5; halves by ticker each >= 0.35 and alpha t >= 1.0; 3x costs >= 1.0 with excess > 0; DSR at >= 509 trials >=
0.95; regimes robust; auditor neighbours (<= 50 and <= 200 clients; 180- and 730-day client windows) each >= 1.2; drop >=
-20%; big-auditor remainder < 0.8 (0.794 in batch 136, known before the exam); RSP if in data. Pass = every step with
data passes -> auto-paper (pre-registered, no hindsight).

Exam smallaud fingerprint (retired: first run stopped on a name clash in the script, TypeError before any number was read): 9f84d917056d40ba

## Batch 138 registration (Dec 8 2026; stocks; 2 trials, ledger 509 -> 511; Form AP joins, data from batch 136)
scripts/auditor_more_batch138.py (selftest passes; rules + expectations in its docstring): hungry_union20_short_audchg
(union events whose issuer changed audit firm in the 365 days before; Form APs filed before the event) and
rest_smallaud20_short (the NOT-hungry Form D / late-filer remainder at small auditors). References: union covered /
no-change, remainder covered / big-auditor, batch 136's small-auditor union (stored). Expectations: audchg likely under
200 events ("not in data"), else within +/-0.4 of the union; rest_smallaud 0.3-0.8 (below): the small auditor sharpens
hunger rather than standing alone. Queued after exam_smallaud (report only, same count).

Batch 138 fingerprint: `68ae9c69b3549f87`

## Batch 138 result (runner Dec 8 2026 ~1:40 AM ET; ledger 511; pre-registered)
| book | 2020-on Sharpe (SE) | %/yr | PF monthly | worst drop | alpha t (bar 3.90) | DSR | regimes | events used | tier |
|---|---|---|---|---|---|---|---|---|---|
| hungry_union20_short_audchg | 1.41 (0.54) | 9.3% | 7.88 | -4.6% | 3.95 | 0.93 | not robust | 190 | not in data (< 200) |
| rest_smallaud20_short | 0.30 (0.39) | 3.7% | 3.43 | -3.4% | 1.67 | 0.21 | not robust | 249 | below |
States: 636 of 4,216 covered union events had an auditor change in the prior 365 days; 639 of 1,455 covered not-hungry
events had a small auditor. Expectation check: both as written (audchg under 200 used; rest_smallaud 0.3-0.8 band,
low end). Lesson: a small auditor sharpens HUNGER; it is not a signal alone. Auditor turnover adds nothing measurable.
Both CLOSED.

## Exam of hungry_union20_short_smallaud, re-registered (Dec 8 2026; same marks; fix only)
The first run stopped at the rebuild (a variable named split hid the helper of the same name); nothing was scored or
read. Helper renamed split_aud; MARKS, BOOKS and steps unchanged; SPEC notes the rerun, so the fingerprint is new.

Exam smallaud fingerprint: `46fca5787624bad5`

## Batch 140 registration (Dec 8 2026; stocks; 2 trials, ledger 511 -> 513; variants of batch 136's pass)
scripts/smallaud_size_batch140.py (selftest passes; rules + expectations in its docstring): the small-auditor union at
2x (4%, cap 100%) and 3x (6%, cap 150%) with batch 118's hedge (all-history down-month beta, down-day warm-up). Parity
with batch 136's stored 1x book (corr >= 0.999). Expectations: Sharpe within 0.15 of 1.84; x2 ~35-40%/yr, drop -14% to
-18%; x3 ~50-60%/yr, drop -20% to -26%. Variants: a pass earns an exam.

Batch 140 fingerprint: `111f9119e5bd36b0`

## Exam of hungry_union20_short_smallaud: RESULT (runner Dec 8 2026 ~1:50 AM ET) = PASSED every step
Rebuild exact (max diff 0.0). Halves A 1.93 / B 1.06 (alpha t 4.94 / 2.84); 3x costs 1.45; DSR 0.996 at 511; regimes 7/7
(stress 3/3); auditor neighbours <= 50 clients 1.56, <= 200 1.88, 180- and 730-day windows each >= 1.2; drop -8.6%;
big-auditor remainder 0.79 (< 0.8); RSP not in data. -> AUTO-PAPER (paper_track smallaud_events: union events filtered
by batch 136's rule on the PCAOB file, refreshed weekly). Half B is the weaker half (1.06): the edge is uneven by name.

## Batch 140 result (runner Dec 8 2026 ~1:50 AM ET; ledger 513; variants of batch 136's pass)
| book | 2020-on Sharpe (SE) | %/yr | mean month | PF monthly | worst drop | alpha t | DSR | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| hungry_union20_short_smallaud_x2_hfit | 2.00 (0.66) | 42.4% | 3.1% | 6.54 | -13.5% | 4.76 | 0.998 | robust | passes (variant), exam earned |
| hungry_union20_short_smallaud_x3_hfit | 2.00 (0.66) | 65.8% | 4.5% | 6.28 | -19.8% | 4.76 | 0.998 | robust | passes (variant), exam earned |
Hedge holds +0.18 / +0.28 SPY on average since 2020. Expectation check: Sharpe +0.16 (outside "within 0.15", upward: the
hedge earns in this book's bad months); x2 return 42% (above 35-40%) with a smaller drop than expected (-13.5% vs -14 to
-18%); x3 66% with -19.8% (inside the -20% guard, expected -20 to -26%). Best clean %/yr at a full-pass drop so far.

## Exam of the small-auditor sized books (registered Dec 8 2026 before any number is read; report only, 0 trials)
scripts/exam_shfit.py = exam_uhfit's steps and marks on batch 140's two books (rebuild within 1e-5; halves; 3x costs;
DSR at >= 513; regimes; overlay neighbours d8, d16, delay12 each >= 1.2 + robust + drop >= -20%; drop >= -20%; RSP).
Pass -> auto-paper; failing only on a drop inside -25% -> "passed (soft drop)", paper with the brake.

Exam shfit fingerprint: `a2ec7ce61729c708`

## Exam shfit RESULT (runner Dec 8 2026 ~2:00 AM ET)
Rebuilds exact. hungry_union20_short_smallaud_x2_hfit PASSED every step (halves A 1.89 / B passes, 3x costs 1.57, DSR
0.999 at 513, regimes 7/7, overlay neighbours d8 1.98 / d16 1.95 drop -15.8% / delay12 2.00, drop -13.5%; RSP not in
data) -> AUTO-PAPER. _x3_hfit failed ONLY the d16 neighbour's drop (-22.9% vs -20%; Sharpe 1.95, robust) -> "passed (soft
drop)" per the soft tier written in this exam's registration -> paper only, size halves at -15% from peak, no real money
until paper confirms. Both added to paper_track (first run Dec 8 22:40 ET).

## Batch 142 registration (Dec 8 2026; stocks; 2 trials, ledger 513 -> 515; Form AP split of the other kept shorts)
scripts/auditor_split_batch142.py (selftest passes; rules + expectations in its docstring): unreg_smallaud20_short (every
8-K 3.02 event at a small auditor) and late_smallaud20_short (every NT 10-K/10-Q at a small auditor), batch 136's rule.
Parents rebuilt here with the same base rule (short 20, 2%, cap 50%; batch 24's own 3.02 book had its own sizing), their
Form AP-covered and big-auditor halves as references. Expectations: lifts of 0.1-0.4 over the covered parents; the 3.02
book's drop smaller than -25%; a pass earns an exam.

Batch 142 fingerprint: `361546ac5526b9f5`

## Batch 142 result (runner Dec 8 2026 ~2:10 AM ET; ledger 515; pre-registered)
| book | 2020-on Sharpe (SE) | %/yr | PF monthly | worst drop | alpha t (bar 3.90) | DSR | regimes | tier | covered parent / big-auditor half |
|---|---|---|---|---|---|---|---|---|---|
| unreg_smallaud20_short | 1.60 (0.57) | 32.1% | 4.52 | -29.9% | 4.17 | 0.98 | not robust (down beta 0.37) | kept | 1.30 / 0.59 |
| late_smallaud20_short | 1.16 (0.49) | 9.3% | 3.77 | -8.6% | 3.02 | 0.81 | not robust | kept | 1.01 / 0.47 |
Expectation check: lifts +0.30 and +0.16 (inside 0.1-0.4); the 3.02 drop did NOT shrink (-29.9% vs -32% parent): the
3.02 book's drop is a squeeze-month problem the auditor does not touch. No exam (lifts < 1 SE, not passes). Lesson: the
small-auditor split holds in all three supply families (big-auditor halves 0.47-0.79): auditor size is a general marker
of the weak issuer; only the hungry union passes on it.

## Batch 144 registration (Dec 8 2026; stocks; 2 trials, ledger 515 -> 517; small auditor on name changes)
scripts/namechg_auditor_batch144.py (selftest passes; rules + expectations in its docstring): namechg_smallaud20_short
(batch 128 Alpaca events) and namechg_edgar_smallaud20_short (batch 134 EDGAR events) at small auditors; parents rebuilt
with their covered and big-auditor halves. Expectations: lifts 0.1-0.4; Alpaca version likely under 200 events.

Batch 144 fingerprint: `05c19d9fe7015ae8`

## Batch 144 result (runner Dec 8 2026 ~2:17 AM ET; ledger 517; pre-registered)
| book | 2020-on Sharpe (SE) | %/yr (SPY 14.3%) | PF monthly | worst drop | alpha t (bar 3.90) | DSR | regimes | tier | covered parent / big-auditor half |
|---|---|---|---|---|---|---|---|---|---|
| namechg_smallaud20_short | 2.06 (0.67) | 11.6% | 8.46 | -5.7% | 4.12 | 1.00 | not robust (2019) | not in data (160 events < 200) | 1.64 / 0.50 |
| namechg_edgar_smallaud20_short | 1.58 (0.57) | 9.6% | 8.15 | -3.3% | 3.41 | 0.98 | not robust (2019) | kept | 1.43 / 0.66 |
Costs 3x: 1.63 / 1.23. PF rule fails on return (both under SPY's 14.3%/yr: small sleeves, ~2% gross). Expectation check:
lifts +0.42 and +0.15 (Alpaca version just above the 0.1-0.4 range, on too few events, as expected). No exam (not passes;
lifts under one SE). Lesson: the small-auditor split holds in a fourth family (big-auditor halves 0.50/0.66); auditor size
marks the weak issuer everywhere, but only the hungry union has enough events to pass on it. Auditor family mapped: the
other Form AP fields (audit report lag) repeat batch 25's closed filing-lag test, so no batch 146 on this data.

## Batch 146 registration (Dec 8 2026; stocks; 3 trials, ledger 517 -> 520; Form RW withdrawals and S-8 at hungry issuers)
New data: EDGAR form.idx rows for Form RW and S-8 (never used before), pool CIKs only (fetch writes research/sec_index_rw).
scripts/sec_withdraw_batch146.py (selftest passes; rules + expectations in its docstring): rw20_short (any withdrawn
registration, 1 per company per 90 days), rw_hungry20_short (same, issuer a cash burner), s8_hungry20_short (S-8 at a cash
burner, 1 per 180 days); short 20, 2%, cap 50%, SPY hedge; hungry_union20_short rebuilt as a parity check. Expectations:
0.3-0.8 / 0.6-1.2 / 0.3-0.8; nothing expected to pass. Designed from the lessons list: the auditor family is mapped, so a new
filing type on the "hungry issuer must raise" story.

First run (fp 0dce326c8aa1f57b, retired) crashed before scoring at 8:43 AM ET Dec 8: the new index folder was passed to the
input hasher as a file. Fix: the folder is checked for existence only (its files are hashed one by one, as before). No
trial counted, rules unchanged. Fetch counts: pool RW about 10-26 a quarter (rw books may read "not in data"), S-8 about
200-700 a quarter.

Batch 146 fingerprint: `f5961bfff774a4f7`

## Batch 146 result (runner Dec 8 2026 ~8:50 AM ET; ledger 520; pre-registered)
| book | 2020-on Sharpe (SE) | %/yr (SPY 14.3%) | PF monthly | worst drop | alpha t (bar 3.90) | DSR | events used | tier |
|---|---|---|---|---|---|---|---|---|
| rw20_short | 0.61 (0.41) | 5.3% | 3.35 | -10.1% | 1.88 | 0.40 | 258 | below |
| rw_hungry20_short | 0.55 (0.41) | 4.8% | 3.84 | -10.4% | 1.56 | 0.35 | 105 | not in data |
| s8_hungry20_short | 0.21 (0.38) | 4.9% | 1.41 | -31.4% | 0.40 | 0.01 | 3,082 | below |
Reference s8_20_short (all S-8s) 0.24. Expectation check: rw and s8 inside their ranges; rw_hungry under its range and
under 200 events. Hunger does NOT sharpen a withdrawal or an S-8. Lesson: a filing that records an intent or a routine
registration is not the raise; the edge needs a filing that records money raised or needed now. Closed.

## Batch 148 registration (Dec 8 2026; stocks; 2 trials, ledger 520 -> 522; PRE 14A preliminary proxies)
New data: EDGAR form.idx rows for PRE 14A (never used before), pool CIKs only (fetch writes research/sec_index_proxy).
scripts/sec_proxy_batch148.py (selftest passes; rules + expectations in its docstring): pre14a20_short (every PRE 14A, 1 per
company per 180 days) and pre14a_hungry20_short (same, issuer a cash burner); short 20, 2%, cap 50%, SPY hedge;
hungry_union20_short parity check. Why: a PRE 14A is required when a proxy holds a non-routine item; at small burners that is
mostly a vote for more authorized shares or a reverse split before a raise, the earliest notice of supply. Expectations:
0.2-0.6 / 0.6-1.3, corr with the hungry union under 0.5. Queued behind batch 146 (needs ledger 520).

Batch 148 fingerprint: `36622c2013656835`

## Batch 148 result (runner Dec 8 2026 ~8:52 AM ET; ledger 522; pre-registered)
| book | 2020-on Sharpe (SE) | %/yr | PF monthly | worst drop | alpha t | DSR | events used | corr union | tier |
|---|---|---|---|---|---|---|---|---|---|
| pre14a20_short | 0.10 (0.38) | 3.5% | 1.42 | -20.1% | 0.42 | 0.02 | 3,474 | 0.31 | below |
| pre14a_hungry20_short | 0.30 (0.39) | 5.4% | 1.63 | -19.1% | 0.90 | 0.07 | 939 | 0.33 | below |
Expectation check: pre14a at the bottom of its range; the hungry version under its 0.6-1.3 range. Lesson: same as 146, the
proxy vote is an intent, not the raise. Closed. Next (b150): use these filings only as flags on the passing union.

## Batch 150 registration (Dec 8 2026; stocks; 2 trials, ledger 522 -> 524; new filings as flags on the hungry union)
scripts/union_flags_batch150.py (selftest passes; rules + expectations in its docstring): union_proxy20_short (union events
with a PRE 14A in the 180 days before) and union_rw20_short (Form RW in the 365 days before); complements as references;
hungry_union20_short parity check. Reads the stores batches 146/148 fetched; step run only. Expectations: 1.6-2.0 (lift 0 to
+0.3) / likely "not in data".

Batch 150 fingerprint: `42f18dfee8bc98e8`

## Batch 150 result (runner Dec 8 2026 ~9:08 AM ET; ledger 524; pre-registered)
| book | 2020-on Sharpe (SE) | %/yr (SPY 14.3%) | PF monthly | worst drop | alpha t (bar 3.90) | DSR | events used | tier | complement (no flag) |
|---|---|---|---|---|---|---|---|---|---|
| union_proxy20_short | 1.43 (0.54) | 13.2% | 6.45 | -7.7% | 3.78 | 0.95 | 339 | kept | 1.34 |
| union_rw20_short | 1.01 (0.47) | 5.8% | 5.42 | -5.0% | 2.43 | 0.57 | 84 | not in data | 1.66 |
Whole union 1.79 (parity matched). Costs 3x: 1.14 / 0.70. Expectation check: union_proxy under its 1.6-2.0 range (lift -0.36);
both halves of the proxy split sit below the whole union, so the flag does not sort good events from bad (thinner sleeves
just lose diversification); union_rw "not in data" as expected. Lesson: intent filings add nothing even as flags. Closed.

## Batch 152 registration (Dec 8 2026; stocks; 3 trials, ledger 524 -> 527; Form D amendments and Reg A offerings)
New data: EDGAR form.idx rows for D/A, 1-A and 253G2 (never used; batch 30 read only first-time Form D), pool CIKs only
(fetch writes research/sec_index_da). scripts/sec_formda_batch152.py (selftest passes; rules + expectations in its
docstring): formda20_short (D/A, 1 per company per 60 days), formda_hungry20_short (same at a cash burner), rega20_short (1-A
or 253G2, 1 per 90 days); short 20, 2%, cap 50%, SPY hedge; hungry_union20_short parity check. Expectations: 0.5-1.1 /
0.9-1.5 / likely "not in data". Designed from b146-b150: only filings that record a raise carry the edge.

Batch 152 fingerprint: `7da4890f12832668`

## Batch 152 result (runner Dec 8 2026 ~9:23 AM ET; ledger 527; pre-registered)
| book | 2020-on Sharpe (SE) | %/yr | PF monthly | worst drop | alpha t (bar 3.90) | events selected / used | tier |
|---|---|---|---|---|---|---|---|
| formda20_short | 0.37 (0.39) | 3.4% | 7.82 | -1.8% | 0.75 | 409 / 89 | not in data |
| formda_hungry20_short | 0.53 (0.41) | 3.6% | 11.5 | -1.8% | 1.26 | 118 / 23 | not in data |
| rega20_short | 0.82 (0.44) | 3.4% | 356 | -0.7% | 2.06 | 115 / 9 | not in data |
Most pool D/A and Reg A filers fail the batch 22 liquidity filters (D/A rows fall from 57 a year in 2015 to 11 in 2026):
too few tradable events. Expectation check: D/A under its range and thin; Reg A "not in data" as expected. Lesson: the free
EDGAR raise records are exhausted on this pool; new stock alpha needs a paid or new source (data-source plan).

## Batch 154 registration (Dec 8 2026; stocks; 2 trials, ledger 527 -> 529; HINDSIGHT)
scripts/cross_mix_batch154.py (selftest passes): batch 120's overlay rule (+0.25 x fut_morning_scale_in + 0.25 x
fut_trend_50d) on the exam-passed small-auditor anchors: mix_v154a (smallaud x2 hfit) and mix_v154b (x3 hfit, soft drop).
Expectations, written first: Sharpe 2.15-2.40; v154a 46-52%/yr, drop -12% to -16%; v154b 68-75%/yr, drop -18% to -22%.
Hindsight: paper only by Toluwani's word. Step run only.

Batch 154 fingerprint: `cabbeb47de441ca8`

## Batch 154 result (runner Dec 8 2026 ~9:43 AM ET; ledger 529; HINDSIGHT)
| mix | 2020-on Sharpe (SE) | %/yr (SPY 14.3%) | mean month | PF monthly | worst drop | alpha t (bar 3.90) | DSR | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| mix_v154a (smallaud x2 hfit + NQ overlay) | 2.23 (0.71) | 52.2% | 3.7% | 7.77 | -13.9% | 5.29 | 0.99997 | robust | passes (hindsight) |
| mix_v154b (smallaud x3 hfit + NQ overlay) | 2.18 (0.70) | 77.0% | 5.1% | 7.24 | -18.5% | 5.17 | 0.99995 | robust | passes (hindsight) |
Anchors alone 2.00 (42.4% / 65.8%); overlay parts correlate 0.04-0.05 with them. Expectation check: Sharpe inside 2.15-2.40;
v154a return and drop inside; v154b return above its 68-75% range (77%), drop inside. Highest %/yr at a full-pass drop so far
(v154b) and a near-stretch flag (>= 1.8). Hindsight: paper only by Toluwani's word.

## Batch 156 registration (Dec 8 2026; stocks; 2 trials, ledger 529 -> 531; HINDSIGHT; Toluwani's card: mixes only, no data bought)
scripts/cross_mix_batch156.py (selftest passes): mix_v154a + 0.5 (mix_v156a) or 0.75 (mix_v156b) x namechg20_short, sized
per batch 132's lesson (a full-size second short pushed the drop past -20%). Expectations, written first: v156a 2.35-2.50,
58-62%/yr, drop -15% to -17%; v156b 2.40-2.55, 62-66%/yr, drop -16% to -19%. Hindsight: paper only by Toluwani's word.

Batch 156 fingerprint: `a7a8a2b93db00004`

## Batch 156 result (runner Dec 8 2026 ~11:00 AM ET; ledger 531; HINDSIGHT)
| mix | 2020-on Sharpe (SE) | %/yr (SPY 14.3%) | mean month | PF monthly | worst drop | alpha t (bar 3.91) | DSR | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| mix_v156a (v154a + 0.5 namechg20_short) | 2.41 (0.75) | 60.5% | 4.2% | 10.5 | -16.1% | 5.78 | 0.999996 | robust | passes (hindsight) |
| mix_v156b (v154a + 0.75 namechg20_short) | 2.47 (0.77) | 64.7% | 4.4% | 11.2 | -17.2% | 5.93 | 0.999998 | robust | passes (hindsight) |
namechg vs anchor corr 0.18. Expectation check: every figure inside its range (v156a 2.35-2.50 / 58-62% / -15..-17%;
v156b 2.40-2.55 / 62-66% / -16..-19%). Batch 132's sizing lesson holds: half to three-quarter size keeps the drop inside -20%.
Highest Sharpe at a full-pass drop on the ledger (hindsight). Note: the SPEC's provenance key "batch156" holds batch 120's
fingerprint (a rename slip in a label; it changes no rule or number).

## Batch 158 registration (Dec 8 2026; stocks; 2 trials, ledger 531 -> 533; HINDSIGHT; mixes only)
scripts/cross_mix_batch158.py (selftest passes): mix_v156a + 1.0 (mix_v158a) or 0.5 (mix_v158b) x tlt_month_end and
rebal_flow_ls (the two ~0-correlation ETF books on the ingredients list). Expectations, written first: Sharpe 2.40-2.55,
return +1 to +4 pts a year over 60.5%, drop within 1 point of -16.1%. Hindsight: paper only by Toluwani's word.

Batch 158 fingerprint: `94f30010b9db993c`

## Batch 158 result (runner Dec 8 2026 ~11:08 AM ET; ledger 533; HINDSIGHT)
| mix | 2020-on Sharpe (SE) | %/yr | mean month | PF monthly | worst drop | alpha t (bar 3.91) | regimes | tier |
|---|---|---|---|---|---|---|---|---|
| mix_v158a (v156a + 1.0 TLT month-end + 1.0 rebal flow) | 2.44 (0.76) | 75.8% | 5.0% | 9.57 | -20.1% | 5.93 | robust | kept (hindsight; soft band) |
| mix_v158b (v156a + 0.5 + 0.5) | 2.56 (0.79) | 68.4% | 4.6% | 11.27 | -16.3% | 6.15 | robust | passes (hindsight) |
Caveat: the two ETF series end 2025-06-30 (old sample), so the overlay is flat for the last 17 months; their parts alone
0.51 / 0.73. Expectation check: v158b inside (Sharpe 2.40-2.55 by 0.006 over; +8 pts a year, above the +1..+4 range; drop
-16.3% inside); v158a's full weight pushed the drop to -20.1% (outside). Lesson: even near-zero-correlation parts add drop at
full weight; half weight is the ceiling. Highest Sharpe at a full-pass drop on the ledger (hindsight). The mix family is
now mapped: every listed low-correlation ingredient is in; more weight-tuning would be curve fitting.

## TB-ICT direction vs our first-hour NQ books (report only, 0 trials; Toluwani card "All three", Dec 8 2026)

Is the bot the same bet as our futures paper books? NQ 1-minute bars to Oct 22 2026 (nothing later loaded). Bot trades:
its journal (44 trades Aug 17 - Oct 22, posted points) and the 96 validated signals (Jul 21 - Oct 16). Same direction as:
first-15-minute book 52% / 48%, first-30 57% / 49%, first-60 57% / 56%, the 50-day trend book (long only) 35% / 36%.
The bot was short ~70% of the time while NQ trended up, so its direction is close to independent of our first-hour books
and mostly against the trend book. When it agreed with the first-60 direction its posted trades did better (56 vs 13 pts;
our replay +0.18R vs +0.04R gross), a small-sample lead, not a rule. Script and json in project files (private).

## TB-ICT forward paper: second book tb_runaway (Dec 8 2026; untested, never back-tested)

scripts/paper_tb_validated.py now also tracks the bot's runaway trade ideas (a TRADE IDEA card, not RISKY, saying price is
already past the entry): market entry the minute after the idea's post time, posted stop, all out at Target 1, 1 point a
side. 19 such ideas Oct 21 - Dec 7 in the Dec 8 export. Rule fixed Dec 8; rows from Dec 9 on are flagged after_rule_fixed.

## Batch 161: TB-ICT runaway momentum, stop-entry (registered Dec 8 2026 before any number is read; protocol v3.3; asset futures, intraday; lab c4ddb74b2d)

HINDSIGHT, 1 trial, 533 -> 534, Bonferroni bar 3.907 (his card "All three": an exception to the futures-batch pause).
Script `scripts/tb_runaway_batch161.py` (selftest: fills only beyond the signal minute's extreme, never after a cancel or
past 30 minutes, exits never beyond +1R, batch 79 settings restored).

- `tb_runaway_stop`: batch 79's model signals and day rules; a stop order 1 tick beyond the signal minute's high (long) /
  low (short), live 30 minutes, cancelled if price first returns to that minute's open; fill at trigger or gap open plus
  1 tick; batch 79 swing stop (20-60 pts); all out at 1R; flat 15:58; 1 NQ point a side; 1-second fills where stored.
- Test 2020-01-06 to 2026-03-31 (tier "(hindsight)"); report only: Aug-Oct 2026 check months (already used).
- Expectations: market entry on these signals was ~0R gross (batches 79, 83); a stop-entry adds a worse fill and keeps the
  runners, so Sharpe -0.8 to +0.3, fewer trades than batch 83; it does not pass the bar.

Batch 161 fingerprint: `76bd681837725474`

## Form AP field probe (registered Dec 8 2026; report only, 0 trials; novelty-first search)
Toluwani (Dec 8 2026): find a strategy new to the world, not a remix. First literature check: the private-placement / PIPE
short (Form D, 8-K 3.02) and name-change drift are published families; the small-auditor split (<= 100 issuer clients
from Form AP) as a sharpener of raise shorts has no published match found (not proof of novelty). Form AP's other fields
(engagement partner id, other firms doing part of the audit and their hours share, divided responsibility, report dates)
are rarely joined to returns, so they are the first novelty candidates. scripts/formap_probe.py reads the stored zip and
prints only column names, counts, non-empty shares (all and pool issuers), distinct counts and date ranges; no names or
rows. A batch on any field is registered only after this shows the field exists and covers the pool.

Form AP probe fingerprint: `e9330c053007fc7e`

Probe result (runner Dec 8 2026 1:00 PM ET): 157,816 rows, 49,678 for 4,306 pool issuers. Engagement Partner ID 100% filled
(9,370 partners); firm issuing city/country 100%; other-participant count on 30% of pool rows; dual-dated reports 4.5%;
audit report and fiscal period dates 100%. Partner id is the richest unused field.

### Batch 161 result (runner Dec 8 2026, 12:35 PM ET; ledger 534; hindsight)

Below. `tb_runaway_stop`: 1,150 trades 2020-01 to 2026-03, 49% winners, -0.03R gross / -0.08R net a trade (-2.6 points),
recent WF Sharpe -1.10 (SE 0.51) vs SPY 0.59, -4.7%/yr vs SPY 13.6%, monthly PF 0.59 vs SPY's, worst drop -30%, alpha t
-2.85, DSR 0.00, regimes not robust. Only 2025-26 slightly positive. Check months Aug-Oct 2026 (already used): -0.17R
(18 trades). NQ buy and hold 0.66. Chasing the signal's move is worse than entering at the signal (batch 83: 0.00R gross),
so on our signals "runaway" moves do not keep running. Chart research/intraday/batch161-tb-runaway.png (project files).
The tb_runaway paper book (the bot's own runaway ideas) keeps running as the forward test.

## Batch 160 registration (Dec 8 2026; stocks; 2 trials, ledger 534 -> 536; NOVELTY-FIRST: audit-partner contagion)
scripts/partner_contagion_batch160.py (selftest passes; rules + expectations in its docstring). When a pool company files an
NT 10-K/10-Q, short for 20 sessions the OTHER pool clients of the same engagement partner (partner_contagion20_short) or of
the same small audit firm (smallfirm_contagion20_short); partner/firm from the latest Form AP filed before the day (within
550 days); targets with their own NT in the prior 60 days dropped; one event per target per 60 days. Literature check: firm-
and office-level contagion after scandals/restatements is published as event studies; a partner-level trading rule from
routine late filings: no published match found (deep research running). Expectations: 0.2-0.8 / 0.4-1.0, partner book
possibly under 200 events.

Batch 160 fingerprint: `aa91fae80672836a`

## Batch 160 result (runner Dec 8 2026 ~1:09 PM ET; ledger 536; pre-registered, novelty-first)
| book | 2020-on Sharpe (SE) | full | %/yr | PF monthly | worst drop | alpha t (bar 3.91) | DSR | events used | corr union | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| partner_contagion20_short | 0.50 (0.40) | 0.45 | 7.1% | 1.95 | -15.7% | 1.59 | 0.24 | 1,275 | 0.41 | below |
| smallfirm_contagion20_short | 0.23 (0.39) | 0.08 | 4.6% | 1.53 | -17.3% | 0.28 | 0.03 | 3,598 | 0.38 | below |
Costs 3x: 0.31 / -0.19. 2,943 of 3,648 late filings linked to a partner; 796 targets dropped for their own NT. Expectation
check: both inside their ranges (0.2-0.8 / 0.4-1.0 missed low for the small-firm book). Enough events this time, so this is a
real "no": a late filing says little about the same partner's other clients, and nothing about the same small firm's. The
partner book's 0.41 correlation with the union says what little it earns is the shared weak-issuer pool. Closed.

## Batch 162 registration (Dec 8 2026; stocks; SIDE batch of PUBLISHED signals; 3 trials, ledger 536 -> 539)

Toluwani's "yes all 3" (Dec 8, 1:14 PM ET): test the three published signals from the laptop report on the years their
authors never saw, copying the published rules. These are known anomalies and are labelled "published" everywhere; a
pass here is a replication, not a new-to-the-world strategy. The main search stays on unpublished patterns.

- `opex_overnight`: buy SPY at the close before the monthly options-expiry session (third Friday, or the session before
  it on a holiday), sell at that session's open. Baltussen, Terstegge, Whelan, "The Derivative Payoff Bias", 2003-2021.
- `opex_overnight_fade`: the same plus short SPY from that open to that close.
- `rebal_threshold_xme`: Harvey, Mazzoleni, Melone (NBER w33554) threshold rebalancing signal on a 60/40 portfolio,
  weight -signal / 1.5% times the paper's quarter-month coefficients, in SPY minus IEF, zero on the month's last five
  sessions (DAISY's month-end book already trades those). The per-band signal definition is OUR READING of the paper
  (the appendix was not available): untested against the authors' series.

Confirmation rules written first: opex = mean per event > 0 with t >= 2.0 on 2022-01 onward (about 59 events);
rebalancing = positive with daily-mean t >= 2.0 on 2023-03-20 onward. Protocol v3.3 scoring applies as for any book.
Expectation: the opex books trade 12 nights a year, so even if the effect holds their Sharpe will be small (below 0.5)
and they will not pass alone; the rebalancing book overlaps the month-end family in spirit, expected 0.3 to 0.8.
The third signal (overnight-return quarterly timing, Lou, Polk, Skouras) needs first-half-hour VWAP from the minute
store and has about 9 holdout quarters: it gets its own batch as a sign check.

Batch 162 fingerprint: `cd4166ab9b7abfc3`

## Literature check of the kept stock signals (Dec 8 2026; report only, 0 trials)

A multi-source check with adversarial verification (24 claims confirmed, 1 rejected; most papers read as abstracts, so
figures are unverified against the originals). Labels to use from now on:

- Form D / 8-K 3.02 shorts: "known effect, new design". Long-run underperformance after private placements is published
  (Hertzel et al. 2002; Brophy, Ouimet, Sialm 2004; Lim, Schwert, Weisbach 2017) at 1 to 3 year horizons from deal
  databases; no verified paper uses the SEC filing date, a 20-day hold, or cash-burn / repeat-raiser filters.
- Late-filer shorts: "published" (Bartov and Konchitchki 2017, drift for about nine months after the NT filing).
- Small-auditor split (Form AP, <= 100 issuer clients): "no published match found" (not "new" until a second search
  agrees). Nearest: Abbott et al. 2023 on SEO discounts for clients of deficient small auditors.
- Other Form AP fields: disclosure reaction is a published null (Doxey et al. 2021); no return-prediction paper found.
- Name / ticker changes: "published" in episodes (Cooper, Dimitrov, Rau 2001 and later).
- Which free public datasets have no return study: not answered; needs its own search before a batch is built on it.
Unverified possible overlaps: Floros and Sapp 2012 (repeat PIPEs), Chaplinsky and Haushalter 2010.

## Batch 162 result (runner Dec 8 2026 1:20 PM ET; ledger 539; SIDE batch, published signals)

Neither published signal survives on the years after its paper. Confirmation rules (written first) fail for all three.
- Third-Friday spike: 131 expiry sessions 2016-2026. On 2016-2021 (inside the paper's own years) the night before expiry
  was +5.4 bp (t 0.76) and the Friday session -16.9 bp (t -1.67): the direction matches, the size is a fraction of the
  paper's. On the 59 events from 2022 on: night -0.6 bp (t -0.09), Friday -11.2 bp (t -0.93). Ordinary nights earn +3.2 bp.
  opex_overnight 0.19, 3.3%/yr; opex_overnight_fade 0.64, 5.8%/yr vs SPY 14.3%; alpha t 0.07 / 1.54; below.
- Rebalancing threshold (our reading of the signal): 2016 to 2023-03 Sharpe 0.67 (t 1.79), after the paper 2023-03 on
  -0.24 (t -0.46). rebal_threshold_xme recent WF 0.73 (mostly 2020-2022), 13.9%/yr, dd -9.1%, alpha t 0.98, DSR 0.22,
  regimes fail; below. With month-end days kept (reference) the same story: 0.78 before, -0.13 after.
Expectation check: I expected opex below 0.5 and rebalancing 0.3 to 0.8; both landed there, and the post-paper
confirmation failed, which I gave even odds. Lesson: published calendar and flow signals from 2021-23 papers did not
carry into the following years on ETF prices; the third report signal (overnight timing) gets at most a sign check.

## Batch 164 registration (Dec 8 2026; stocks; SIDE batch, published signal; 1 trial, ledger 539 -> 540)

Third of the "yes all 3" signals: overnight-return quarterly timing (Lou, Polk, Skouras 2026 draft). SPY open = 9:30-10:00
VWAP from the minute store; monthly log overnight returns smoothed with lambda 1/121; the quarter-end value predicts the
next quarter's SPY excess return with a negative sign in the paper (1997Q1-2023Q4). Book `lps_z_timing`: SPY weight
clip(1 + sign x z, 0, 1.5) for the next quarter, z against the expanding history, sign from the expanding regression,
4-year burn-in; the weight rule is OUR READING (Table VII not available). Confirmation written first: slope over quarter
ends from 2023-12-31 on is negative ("sign holds"); about 11 quarters, so no t bar. Expectation: sign holds at about even
odds; book Sharpe near SPY's (it is mostly long SPY), so below.

Batch 164 fingerprint: `80bcd4a75423b7e0`

## Batch 164 result (runner Dec 8 2026 1:30 PM ET; ledger 540; SIDE batch, published signal)

Sign check PASSES, the book does not. SPY minute history from 2000-01-04 (105 quarter ends). The smoothed overnight return
predicts next-quarter SPY excess return with a negative slope before the confirm window (95 quarters, -2.5% per sd,
t -3.08: the paper's effect reproduces on our data) and on the 9 quarters from 2023-12-31 on (t -3.19; the slope size is
not meaningful on 9 points). lps_z_timing (our reading of the weight rule) held 1.1-1.3x SPY nearly throughout:
recent WF 0.69 vs SPY 0.63, 19.1%/yr vs 14.3%, but beta 1.32, worst drop -40.6% (covid), alpha t 2.33 vs bar 3.91,
DSR 0.63, regimes fail; below. Expectation check: sign at even odds (held), book below (as expected).
Lesson: the predictor is real but a levered-SPY weight rule turns it into market beta; a use would be a sizing input for
an existing book (hindsight trial), not a book of its own.

## Batch 166 registration (Dec 8 2026; stocks; NOVELTY-FIRST pattern discovery; 20 trials, ledger 540 -> 560)

Toluwani asked for patterns found by combing the data, new to the world. A pre-registered scan of 20 close-and-volume
event patterns (list and definitions in scripts/pattern_scan_batch166.py) on the DISCOVERY half only: pool names with an
even sha1(symbol), events 2016-07 .. 2021-12. Outcome = 20-session return after the event close minus SPY's, gross;
t from monthly averages. Nine patterns are labelled published (volume shocks, 52-week high/low, neglect, reversal x
volume, momentum x volume, $5 threshold) and are reported but never taken forward. Every pattern counts as a trial.
Forward rule (written first): batch 168 takes up to 3 UNPUBLISHED patterns with >= 300 events and |t| >= 3.0 (best |t|
first, sign as found) and tests them as hedged books on the OTHER half of names over 2022-01 .. 2026-11 (unseen), after a
literature check of each. Expectation: most patterns |t| < 2; 0-2 unpublished ones clear 3.0 (volume_leads_flat,
vol_spike_flat and snapback_50 are my guesses); a published one (crash reversal or 52-week high) is likely the strongest.

Batch 166 fingerprint: `1432c4b2cd63c653`

## Borrow cost report registration (Dec 8 2026; REPORT ONLY, 0 trials; Toluwani's yes in the cost thread)

Do the exam-passed short anchors survive real spreads and borrow fees? Schultz (JFQA 2023) finds post-offering short
alpha only where borrow fees are >= 10%/yr; small-stock spreads run near 3% (Ardia, Guidotti, Kroencke 2024); our engine
assumes 10 bps a side and 5%/yr borrow on every name. scripts/borrow_cost_report.py rebuilds hungry_union20_short, its
small-auditor cut, formd20_short and its small-auditor cut (events as batch 136; parity checked), estimates each event's
spread from daily high/low/close (Abdi-Ranaldo 2017, EDGE's published predecessor), tiers events by the SEC fails-to-
deliver hard-to-borrow proxy (batch 41's measure; files extended to 2026) and by Alpaca's easy-to-borrow flag today (not
point in time), and re-scores six cost variants (as registered; estimated spread; tiered borrow 25%/1%; ex-HTB; HTB only;
ETB-now only). No rule, tier or book changes; the answer to "does the edge live only in the hard-to-borrow tier" is
reported in plain words. The fee assumptions (25%/1%) are placeholders until the nightly fee archive
(scripts/borrow_archive.py, IBKR public file + Alpaca flags, from Dec 8 2026) has history.
Expectation: estimated spreads put the median event near 0.5-1% a side; Sharpe falls by a third to a half; the ex-HTB
version stays positive (batch 41 found HTB names carry about a fifth of the Sharpe).

Borrow cost report fingerprint: `75505d266a1ab064`

## Batch 166 result (runner Dec 8 2026 1:38 PM ET; ledger 560; pattern discovery, report only)

Nothing goes forward: no pattern reaches |t| 3.0 on the discovery half (2,492 names, 2016-07..2021-12). Best:
vol_spike_down (published) t -2.06 (-174 bp over 20 days, 4,623 events); best unpublished snapback_50 t -1.55,
volume_erratic -1.51, up_streak_vol_rising -1.36, dv_rank_jump -1.21 (314 events). Most patterns show negative mean
20-day excess returns (small caps lagging SPY in general), so means alone mislead; clustered t is the honest read.
Batch 168 (confirmation) is not run: the forward rule took zero patterns. Expectation check: I expected 0-2 to clear;
0 did, and my three guesses (volume_leads_flat, vol_spike_flat, snapback_50) were -0.14, -0.73, -1.55.
Lesson: plain close/volume event patterns on daily bars carry no edge strong enough to survive a pre-registered scan;
the edge in this project has come from information outside prices (SEC filings, auditor data). Next novelty work goes
to untested public data, after a narrower literature search of which datasets have no return study.

## Batch 168 registration (Dec 8 2026; stocks; NOVELTY-FIRST: early audit-partner switches; 1 trial, ledger 560 -> 561)

Batch 166 sent nothing forward, so batch 168 is a new non-price idea instead of a confirmation. PCAOB Form AP is the only
public record of who signs an audit; partners rotate by rule after five years, so a partner who leaves a client after
at most three annual cycles at the same firm is an unscheduled change. Book `early_partner_switch20_short`: short 20
sessions from the Form AP filing that reveals such a switch (prior run fully observed, began at a switch we saw; issuer
audits only; one event per name per 60 days). Reference (no trial): the other same-firm switches. Literature: no paper
found that trades partner switches for returns (partner disclosure reaction is a published null, Doxey et al. 2021);
label "no match found". Expectation: 200-500 events (no early switch is visible before 2019), Sharpe 0.2-0.8.

Batch 168 fingerprint: `28d571fb7c0bc4bf`

## Borrow cost report result (runner Dec 8 2026 1:55 PM ET; report only, 0 trials; ledger stays 560)

Parity with the stored hungry union series: corr 1.0. Estimated spreads (Abdi-Ranaldo, a side): median 0.68% for the
union events (90th pct 2.4%), 0.97% for its small-auditor cut, 0.57% for Form D; the estimator returns its floor for a
quarter of events, so these are if anything low. HTB tier (SEC fails top 2%): 7% of union events, 10% of small-auditor.
Sharpe 2020-now by variant (as registered / estimated spread / + tiered borrow 25%-1% / spread, HTB dropped / spread,
easy-to-borrow today only):
- hungry_union20_short: 1.79 / 1.15 / 1.19 / 0.98 / 0.08
- hungry_union20_short_smallaud: 1.84 / 1.37 / 1.38 / 1.04 / 0.36
- formd20_short: 1.52 / 0.93 / 0.98 / 0.83 / 0.01
- formd20_short_smallaud: 1.55 / 1.05 / 1.07 / 0.83 / 0.03
Answers: (1) real spreads cut the anchors' Sharpe by about a third; (2) the edge does NOT live only in the hard-to-borrow
tier: without those events the books still run 0.83-1.04 after spreads, and a 25% fee on the HTB events changes little
because they are few; (3) WARNING: restricted to names Alpaca calls easy to borrow TODAY the edge is about zero. That
proxy is not point in time (names that collapsed or delisted are not easy to borrow now, and those are where a short
earns), so it is biased low, but it means we cannot yet rule out that the profitable names were the unborrowable ones at
the time. The nightly fee archive (IBKR + Alpaca, first day 2026-12-08: 20,487 IBKR rows, median fee 1.23%; Alpaca 5,130
easy to borrow) and the Alpaca paper desk, which refuses shorts that are not easy to borrow, will answer it forward.
No tier or rule changed. The Sharpe 2.0+ hindsight mixes built on these anchors should be read as ceilings.

## Batch 168 result (runner Dec 8 2026 1:56 PM ET; ledger 561; novelty-first)

early_partner_switch20_short: 1,402 events (981 names; 6,869 same-firm partner switches and 2,432 firm changes in 36,165
audit cycles), recent WF 0.24, 3.7%/yr, alpha t 0.92 vs bar 3.92, DSR 0.06, Sharpe halves at 1.7x costs; below, CLOSED.
Reference other switches -0.34. Expectation (0.2-0.8) met at the low end. Lesson: a partner change at the same firm
carries no price signal; the auditor channel that works is the issuer's own small auditor plus a cash need.

## Batch 170 registration (Dec 8 2026; stocks; NOVELTY-FIRST: dual-dated audit reports; 1 trial, ledger 561 -> 562)

Form AP flags audit reports the auditor had to dual-date (part of the statements reopened after the report date:
restatement, reissue for a registration, retroactive reverse split, going-concern update). Book `dual_dated20_short`:
short 20 sessions from the Form AP filing that shows the flag (issuer audits only; one event per name per 60 days).
Literature: restatement returns are published, so the label is "partly published (restatement channel)"; no paper found
that trades the Form AP flag. Flat costs as the protocol stands (the borrow report's spread pricing awaits his card).
Expectation: 500-1,500 events, Sharpe 0.3-0.9, correlated with the hungry union.

Batch 170 fingerprint: `4cbf555780b0c5fc`

## Batch 170 result (runner Dec 8 2026 2:12 PM ET; ledger 562; novelty-first)

dual_dated20_short: 2,201 dual-dated pool rows, 2,009 events (1,450 names), 993 used after the liquidity filters; recent
WF 0.75 +/- 0.43, 6.9%/yr vs SPY 14.3%, monthly PF 3.03, worst drop -10%, alpha t 1.82 vs bar 3.92, DSR 0.26, corr with
the hungry union 0.30; below (recent t fails). Expectation 0.3-0.9: met. Lesson: reopened audits carry a mild short
signal, weaker than the cash-need events; with flat costs it already misses, so with real spreads it is closed.

## Protocol change (stocks): per-stock spread pricing for short books (Toluwani's card, Dec 8 2026 5:28 PM ET)

Before/after evidence: the borrow cost report above (same events, flat 10 bps vs estimated spread; Sharpe falls about a
third). From now on every NEW stock short batch and every exam of a short book is graded with each event's own estimated
cost a side: Abdi-Ranaldo close-high-low spread over the 21 sessions to the event, halved, floored at 0.04%, via
`borrow_cost_report.cost_book` (which reproduces batch 22's event_book exactly at 10 bps, selftested). Borrow stays 5%/yr
until the fee archive has history. Old results keep their grades; where a spread-priced figure exists
(research/books/borrow_cost_report.json) it is shown beside them. Long books and ETF books keep the flat costs. Stock
batches are paused until fresh data builds up (his card, same evening), so the first batch under this rule is the
restart batch.

## Batch 172 registration (Dec 11 2026; stocks; acting on the filing time; 2 trials, ledger 562 -> 564)

Toluwani asked (Dec 11 2026, 5:54 PM ET) for the paper books to act during the day like noise_lev_long, and gave his yes
to the testing that needs; the stock-batch pause stays for the search line (this is the live-intraday line's test, the
search thread confirmed no batch of its own is registering). The daily short books enter on the close of the first
session after the filing date. This batch tests entering 5 minutes after EDGAR's acceptance time (in session), or at
09:35 ET of the next session (filed outside hours), as an early leg ADDED to the unchanged daily book, for
`hungry_union20_short_live` and `formd20_short_live`. Events exactly as batch 136 (`borrow_cost_report.events`); the
daily book graded with estimated spreads (Dec 8 rule); the early leg pays one extra estimated half-spread at entry, a
second when the daily book does not take the event, SPY 0.75 bps each way, borrow 5%/yr; filter read on the close before
the entry session; size limited to the room under the 50% cap in time order. Entry price = open of the first 1-minute
SIP bar at or after the entry instant. Full rules in `scripts/filing_time_batch172.py` (selftest covers the timing,
the leg arithmetic and the time-zone check).
Verdict fixed now: "acting at the filing time adds value" only if the early-leg daily returns have t >= 2.0 over the
scored sample and the live book's since-2020 Sharpe is above its daily book's; the live book also gets the usual tier.
Literature: post-filing drift after dilutive filings is published (seasoned-offering and private-placement
underperformance), and intraday reaction to 8-K/filing acceptance times is studied, so the label is "partly published";
no paper found that trades Form D acceptance times. Known limits, said before the run: a 1-minute bar open is not a
fill (thin names may trade little in that minute); the estimated spread is a daily-range estimate, and spreads are
wider near the open; the acceptance-time field's time zone is settled from the data, not from documentation.
Expectation: a third of filings in session; early leg small (0 to +1% a year), more likely nothing after costs.

Batch 172 fingerprint: `80a6bd346597fcec`

## Batch 172 result (runner Dec 11 2026 6:48 PM ET; ledger 564)

Fetch: 6,408 events of 1,594 issuers, all with an acceptance time (field settled as UTC by the 17:30 ET rule); entries
1,810 in session (28%), 4,598 at the next 09:35; 3,742 (58%) had a 1-minute bar within 10 minutes. No failed requests.

| Book | Daily, spread-graded (2020-on Sharpe) | Live (daily + early legs) | Early legs | Early leg a year | Early t | Adds value |
|---|---|---|---|---|---|---|
| hungry_union20_short | 1.151 | 1.046 (16.5%/yr, dd -22.2%), kept | 1,166 | -1.09% | -1.94 | no |
| formd20_short | 0.925 | 0.659 (9.2%/yr, dd -19.3%), below | 1,148 | -1.74% | -3.84 | no |

Per leg after costs: union at the open -0.38% (t -1.4, 47% win), in session -1.07% (t -1.5, 44%); Form D at the open
-0.66% (t -3.3, 44%), in session -1.15% (t -2.5, 41%). Average 1.4-1.5 sessions early. Regimes: neither live book robust.
Verdict by the rule fixed before the run: acting at the filing time does NOT add value for either book; the daily books
stay as they are. Limits as registered (bar opens are not fills; daily-range spread estimate; thin coverage).

## Batch 174 registration (Dec 11 2026; day desk; indicator entry filters on the live day rule; 3 trials, ledger 564 -> 567)

Toluwani asked (Dec 11 2026) for indicator lines and levels around the live day rule. As context they are display only
(`abg/research_bot/day_context.py`, on the Discord posts since 4449346). This batch tests three of them as entry
filters on batch 29's `noise_lev_long`; each only blocks new entries, everything else is the live rule:
`noise_lev_long_room` (no entry while yesterday's high sits less than half that check's noise width above the price),
`noise_lev_long_release` (entry only after a Bollinger-inside-Keltner squeeze was on in the 6 bars before and is off
now), `noise_lev_long_calm` (no entry more than 3 sd above the 20-bar mean). Reference = the live rule on the same
data and costs (not a trial). Costs: measured half-spreads UPRO 1.06 / TQQQ 0.83 bps a side + 0.2 fees. Window as batch
61 (2016-01-04 to 2025-06-30, scored from 2016-07-01). A filter "beats the live rule" only with since-2020 Sharpe at
least 0.20 above the reference and a higher after-cost Sharpe in both halves; it also gets the usual tier. Selftest: with
no filter the code reproduces batch 61's 30-minute rule exactly.
Evidence before the run: published tests find Bollinger rules unprofitable after costs; squeezes forecast volatility,
not direction; order clustering at published levels is the best-supported (Osler 2000, 2003, currencies). In our own
record levels as ENTRIES failed (batches 44, 46, 49, 50); as filters on an entry that pays they are untested.
Expectation: all three at or below the reference; release cuts most trades.

Batch 174 fingerprint: `d59021694818c484`

## Batch 174 result (runner Dec 11 2026 7:06 PM ET; ledger 567)

Costs used: UPRO 1.26, TQQQ 1.03 bps a side (measured half-spread + 0.2 fees). Window to 2025-06-30.

| Book | Since-2020 Sharpe | Return a year | Worst drop | Halves (after costs) | Round trips a year | Entries blocked | Tier | Beats live rule |
|---|---|---|---|---|---|---|---|---|
| noise_lev_long_ref (live rule, no trial) | 1.487 | 13.9% | -5.6% | 0.55 / 1.73 | 225 | 0 | kept | n/a |
| noise_lev_long_room | 1.474 | 13.4% | -5.7% | 0.52 / 1.72 | 217 | 223 | kept | no |
| noise_lev_long_release | 0.503 | 4.8% | -3.6% | -0.14 / 0.78 | 99 | 5,240 | below | no |
| noise_lev_long_calm | 1.498 | 14.0% | -5.6% | 0.55 / 1.75 | 225 | 13 | kept | no |

Verdict by the rule fixed before the run: no filter beats the live rule (none is 0.20 above it); the live rule is
unchanged and the indicators stay display context. The reference at batch 29's assumed costs scores 0.92; at the
measured spreads 1.49 (full sample 1.17, alpha t 3.33, DSR 0.948, regimes robust, monthly PF 5.3, return a year just
under SPY's 14.4%).

## Batch 176 registration (Dec 11 2026; ETF paper books: entry time and intraday stop; 4 trials, ledger 567 -> 571)

Toluwani chose "Run both as planned" on the decision card (Dec 11 2026, 9:17 PM ET). Books: `tlt_month_end` (batch 3)
and `rebal_flow_ls` (batch 5), both held over the last five trading days of a month and traded at the close. Variants,
one trial each: `<book>_am` moves both trades from the close to 10:00 ET of the same session (fill = open of the 10:00
5-minute bar; the side of `rebal_flow_ls` is set at the close a day earlier, so nothing is seen early); `<book>_stop`
keeps the daily book and sells at the next 5-minute open once the position's return since entry is at or below -2 x
the standard deviation of its daily return over the 63 sessions ending at the entry day, then sits in T-bills until
the next month's entry. Reference = the daily book on the same data (not a trial). Intraday price = adjusted daily
close x (5-minute price / that session's last 5-minute close). A session without all 78 bars has no intraday price:
the 10:00 trade falls back to that close, the stop is not checked that day (both counted). Costs as registered for the
daily books (SPY 0.75, TLT 2.0 bps a side; borrow 0.5% a year), 2x and 3x reported. Window 2016-01-04 to 2025-06-30,
scored from 2016-07-01. A variant "beats the daily book" only if the paired daily difference has t >= 2.0 and its
since-2020 Sharpe is above the daily book's; it also gets the usual tier. Selftest: the reference reproduces batch 3's
and batch 5's books exactly; with no intraday data both variants equal the daily book.
Expectation, written first: the books decide nothing inside the day, so the 10:00 trade is execution noise (and gives
up the closing auction the month-end flow trades in); stops on five-day holds usually cut return. Recommended skipping;
run at his choice. Limits: bar opens are not fills; TLT's spread at 10:00 is not measured (2.0 bps assumed).

Batch 176 fingerprint: `d6f632599703f564`

## Batch 176 result (runner Dec 11 2026 9:23 PM ET; ledger 571)

Window 2016-07-01 to 2025-06-30; 2,386 daily sessions, full 5-minute sessions SPY 2,365 / TLT 2,362. 114 and 113
monthly episodes. Paired = variant minus the daily book, a year, with its t.

| book | since-2020 Sharpe | full Sharpe | return/yr since 2020 | worst drop | paired vs daily | beats daily |
|---|---|---|---|---|---|---|
| tlt_month_end (daily, reference) | 0.51 | 0.61 | 6.4% | -10.0% | | |
| tlt_month_end_am (10:00 trades) | 0.57 | 0.55 | 6.7% | -9.4% | -0.45%/yr, t -0.49 | no |
| tlt_month_end_stop | 0.33 | 0.47 | 4.8% | -11.9% | -1.13%/yr, t -1.34 | no |
| rebal_flow_ls (daily, reference) | 0.73 | 0.76 | 11.3% | -15.6% | | |
| rebal_flow_ls_am (10:00 trades) | 0.80 | 0.65 | 12.3% | -13.7% | -1.03%/yr, t -0.64 | no |
| rebal_flow_ls_stop | 0.50 | 0.50 | 8.0% | -20.0% | -3.07%/yr, t -2.32 | no |

Stops fired in 25 of 114 (TLT) and 22 of 113 (flow) episodes; 11 held days had no full 5-minute session (stop not
checked); 4 of the 10:00 trades per book fell back to the close. All six tier "below" on their own (they are mix parts).
Verdict by the rule fixed before the run: no variant beats its daily book. The 10:00 trade is noise (t -0.5, -0.6;
slightly higher since 2020, lower over the full window). The stop costs return in both books and makes the worst drop
deeper, significantly so for rebal_flow_ls. The ETF books stay daily, traded at the close, without a stop.

## Batch 178 registration (Dec 12 2026; day desk; the live day rule on eight more ETFs; 2 trials, ledger 571 -> 573)

Toluwani (Dec 12 2026, 12:15 PM ET): "keep looking for something that works". Batches 172, 174 and 176 showed that
making daily books act intraday does not help; the only intraday rule that holds up is the live day leg (batch 29's
`noise_lev_long`, 1.49 since 2020 at measured spreads in batch 174). So this batch runs that rule, unchanged, on eight
more liquid ETFs fixed by liquidity and asset class before any return is read: IWM, DIA, TLT, GLD, EEM, XLF, XLE, XLK,
traded in the ETF itself at 3x the live rule's 3x-ETF weight (the same exposure, min(2% / 14-day vol, 3)). Trials:
`noise_etf8_long` (plain average of the eight sleeves) and `noise_etf8_plus_live` (half that, half the live rule, daily).
Reference `noise_lev_long_ref` = the live rule at measured spreads (not a trial). Costs for the 1x ETFs 1.0 bp a side +
0.2 fees, an ASSUMPTION (SPY measured 0.18 bp; these eight not measured); 2x/3x and the cost multiple that halves the
Sharpe reported. Alpaca SIP 5-minute bars 2016-01-04 to 2025-06-30, scored from 2016-07-01, full sessions only. Usual
tier v3.3; also each sleeve's Sharpe, correlation with the live rule, and halves. Intraday exposure can reach 3x per
sleeve (flat every close). Expectation, written first: equity sleeves positive before costs but weaker than SPY/QQQ;
TLT and GLD near zero; `noise_etf8_long` below alone; the mix possibly above the live rule. A pass is a "hindsight
variant". Selftest: a sleeve equals 3x the live rule's weight on the same ETF; the mix is the 50/50 average.

Batch 178 fingerprint: `f0a9dd105a9919a6`

## Batch 178 result (runner Dec 12 2026 12:26 PM ET; ledger 573)

| book | since-2020 Sharpe | full Sharpe | before costs | return/yr since 2020 | worst drop | tier |
|---|---|---|---|---|---|---|
| noise_lev_long_ref (live rule, not a trial) | 1.49 | 1.17 | 1.44 | 13.9% | -5.6% | kept |
| noise_etf8_long | -0.81 | -0.93 | 0.42 | -0.8% | -17.3% | below |
| noise_etf8_plus_live | 0.72 | 0.44 | 1.16 | 6.4% | -5.6% | below |

Sleeves, Sharpe after costs (before costs): IWM -0.45 (0.09), DIA -0.59 (0.18), TLT -0.52 (0.37), GLD -0.69 (0.14),
EEM -0.71 (0.06), XLF -0.72 (-0.10), XLE -0.63 (-0.17), XLK 0.53 (1.13); ~1,000-1,100 round trips each. Correlation of
the eight-ETF book with the live rule 0.63. The eight-ETF book's excess return is zero at 1.0x costs (it has none
before the assumed 1.2 bp). Verdict: below; mixing it in halves the live leg. The noise-band edge is a large-cap
index / tech effect (SPY, QQQ, and XLK, which is mostly QQQ's names); it does not spread to other markets. XLK's
sleeve is not a new book (hindsight, overlaps QQQ).

## Batch 180 registration (Dec 12 2026; day desk; the day rule's short side, priced right; 2 trials, ledger 573 -> 575)

Batch 178 showed the day rule's edge lives in SPY and QQQ only, so this batch works on how that rule is traded. Batch
29's `noise_lev_both` (live rule plus the mirror short side) had 1.60 Sharpe before costs, but its short side bought
SPXU / SQQQ, whose measured half-spreads (3.18 / 2.66 bps) are about three times UPRO's / TQQQ's (1.06 / 0.83).
Every position is flat by the close, so shorting UPRO / TQQQ pays no overnight borrow. Trials:
`noise_lev_both_short3x` (short side = sell short UPRO / TQQQ at their measured spreads + 0.2 fees + an ASSUMED 0.5 bp
locate per short entry) and `noise_lev_both_inverse` (short side = buy SPXU / SQQQ at their measured spreads + 0.2
fees). Reference = the live rule at measured spreads (not a trial). Everything else is the live rule (batch 61/174
code). Window 2016-01-04 to 2025-06-30, scored from 2016-07-01. A variant "beats the live rule" only with since-2020
Sharpe at least 0.20 above the reference and higher after-cost Sharpe in both halves; usual tier too; return a year
reported. Short-sale uptick rule not modelled. Expectation, written first: inverse-ETF shorts add return but not
Sharpe; shorting the 3x long ETFs keeps most of batch 29's before-cost gain. A pass is a "hindsight variant".
Selftest: long mode reproduces the live rule exactly; both short designs trade the same signals.

Batch 180 fingerprint: `26abc23039e866ea`

## Batch 180 result (runner Dec 12 2026 12:32 PM ET; ledger 575)

| book | since-2020 Sharpe | full Sharpe | before costs | return/yr since 2020 | worst drop | halves | alpha t | DSR | 3x costs | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| noise_lev_long_ref (live, not a trial) | 1.49 | 1.17 | 1.44 | 13.9% | -5.9% | 0.55 / 1.73 | 3.33 | 0.947 | 0.64 | kept |
| noise_lev_both_short3x | 1.53 | 1.29 | 1.61 | 23.2% | -11.1% | 1.02 / 1.58 | 4.47 | 0.979 | 0.67 | passes (hindsight variant) |
| noise_lev_both_inverse | 1.31 | 1.06 | 1.60 | 19.1% | -13.2% | 0.78 / 1.35 | 3.65 | 0.891 | -0.01 | kept |

~225 long and ~198 short round trips a year. short3x: monthly PF 4.42, beta -0.07, regimes robust (100% of windows,
3 of 3 stress). Pre-set "beats the live rule" test: NO for both (short3x gains only +0.04 since 2020 and its second
half is lower, 1.58 vs 1.73). On the usual tier short3x PASSES (alpha t 4.47 >= bar 3.92, DSR 0.979, PF rule met),
labelled "passes (hindsight variant)" (batch 29's family). The cheap short side adds ~9%/yr of return at about the
same Sharpe; buying inverse ETFs gives most of it back in spreads (Sharpe 0 at 3x costs). Untested: locate cost
(0.5 bp assumed) and the short-sale uptick rule.

## Batch 182 registration (Dec 12 2026; day desk; long-and-short day rule on the largest Nasdaq stocks; 1 trial, ledger 575 -> 576)

Toluwani's ten-batch run (Dec 12, 12:32 PM ET), batch 2 of 10. Batch 178 found the rule's edge in SPY, QQQ and XLK
only; batch 180 found a plain intraday short keeps the short side. This batch runs batch 180's
`noise_lev_both_short3x` logic, unchanged, on single stocks, each stock as its own signal and instrument at 3x the
3x-ETF weight: the eight largest Nasdaq-100 members at 2015 year-end (fixed point in time, from memory, approximate,
so later winners are not picked): AAPL, GOOGL, MSFT, AMZN, META (FB), INTC, CMCSA, CSCO. Trial `noise_mega8_both` =
plain average of the eight sleeves. Report only: each sleeve, correlation with the index short3x book, the 50/50 mix.
Costs 1.0 bp a side + 0.2 fees + 0.5 bp locate per short, ASSUMED (mid-day stock spreads not measured). Window
2016-01-04 to 2025-06-30, scored from 2016-07-01. Usual tier. Expectation, written first: positive before costs,
weaker than the index book, partly correlated. A pass is a "hindsight variant" (stocks chosen after batch 178's XLK
sleeve). Limits: META's pre-2022 history depends on Alpaca mapping the FB ticker (coverage printed by fetch); no
earnings-day exclusion; uptick rule not modelled. Selftest: a sleeve equals 3x batch 180's rule on the stock.

Batch 182 fingerprint: `8a300b15d144e8c0`

## Batch 182 result (runner Dec 12 2026 12:48 PM ET; ledger 576)

`noise_mega8_both`: since-2020 Sharpe -0.27, full -0.33, before costs 0.72, 0.3%/yr, worst drop -24.6%, alpha t -1.03,
tier below; zero excess return at 1.0x the assumed costs. Sleeves after costs (before): AMZN 0.75 (1.26), GOOGL 0.24
(0.81), META 0.23 (0.73), AAPL 0.03 (0.59), INTC -0.03 (0.46), MSFT -0.05 (0.56), CMCSA -0.94 (-0.39), CSCO -1.47
(-0.80); ~1,000 long + ~950 short round trips each. Correlation with the index short3x book 0.71; 50/50 mix 0.71 full
(0.91 since 2020) vs the index book alone 1.29 (1.53). Verdict: below. Single mega caps have the edge before costs
(6 of 8) but holding 3x notional in a 1x stock pays three times the spread per unit of exposure that a 3x ETF pays.

## Batch 184 registration (Dec 12 2026; desk mix with the long-and-short day leg; 1 trial, ledger 576 -> 577)

Batch 3 of Toluwani's ten. The goal is the whole desk's Sharpe. Trial `blend_v184` = blend_v29's parts (SPY,
tlt_month_end, rebal_flow_ls, late_filer20_short, unreg_sale20_short, the files batch 29 used) plus batch 180's
`noise_lev_both_short3x` as the day leg, same house monthly inverse-vol blend (sec_events_batch22 SPEC["blend"]).
Reference `blend_v29_ref` = the same with batch 180's long-only reference leg at measured spreads (not a trial).
Window to 2025-06-30, scored from 2016-07-01. Usual tier; also the since-2020 Sharpe difference and both halves vs the
reference; day-leg correlations with each part. Limit shared by both: the two short books carry their original flat
costs, not the per-stock spreads used since Dec 8. Expectation, written first: a small rise, not a large one. Any pass
is "passes (hindsight)" (its day leg is a hindsight variant). Selftest: mixes differ only through the leg.

Batch 184 fingerprint: `7e29015eef51b7c9`

## Batch 184 result (runner Dec 12 2026 12:56 PM ET; ledger 577)

| mix | since-2020 Sharpe | full Sharpe | return/yr since 2020 | worst drop | halves | alpha t | beta | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| blend_v29_ref (long-only leg at measured spreads; not a trial) | 2.06 | 2.03 | 22.2% | -12.1% | 1.30 / 2.58 | 5.33 | 0.15 | 86%, 2 of 3 stress | passes (hindsight) |
| blend_v184 (long-and-short leg) | 2.12 | 2.11 | 24.2% | -12.4% | 1.52 / 2.55 | 5.57 | 0.09 | 100%, 3 of 3 stress | passes (hindsight) |

Scored from 2017-01-03 (the blend needs a year of history). Day-leg correlation with SPY: -0.09 (long-and-short) vs
0.31 (long only); with every other part under 0.1. Verdict: a small rise as expected (+0.05 since 2020, +2%/yr,
first half higher, second half about equal, beta lower, robust in every regime window). Limit shared by both: the two
short books are at their original flat costs (the Dec 8 borrow-cost report cut such books' Sharpe by about a third),
so both mixes' levels are overstated; the comparison between them is fair. Side finding (report only): blend_v29 at
measured day-leg spreads scores 2.06 since 2020 (batch 29 reported 1.98 at assumed costs).

## Batch 186 registration (Dec 12 2026; day desk; long-and-short day rule on tech via 3x ETFs; 1 trial, ledger 577 -> 578)

Batch 4 of Toluwani's ten. From batches 178-182: the edge lives in SPY, QQQ and XLK; plain intraday shorts keep the
short side; survival depends on cost per unit of exposure (3x ETFs). So: batch 180's `noise_lev_both_short3x`,
unchanged, with signals on XLK and SOXX traded in TECL and SOXL (long, or sold short), flat at the close. Trial
`noise_tech3x_both` = plain average of the two sleeves. Report only: each sleeve, correlation with the index book
(re-built), the 50/50 mix. Costs 2.0 bps a side + 0.2 fees + 0.5 bp locate per short, ASSUMED (TECL / SOXL not
measured; about twice UPRO's to be cautious). Window 2016-01-04 to 2025-06-30, scored from 2016-07-01. Usual tier.
Limits: SOXL's index changed in 2021; thinner 3x ETFs in 2016-17. Expectation, written first: positive, highly
correlated with the QQQ half, little gain in the mix. A pass is a "hindsight variant" (tech picked after batch 178).

Batch 186 fingerprint: `09d0662d6cd1e3d9`

## Batch 186 result (runner Dec 12 2026 1:11 PM ET; ledger 578)

`noise_tech3x_both` (XLK -> TECL, SOXX -> SOXL, long and short, 2.0 bps assumed): since-2020 Sharpe 1.45, full 1.61,
before costs 1.88, 21.4%/yr since 2020, worst drop -7.0%, halves 1.67 / 1.57, alpha t 5.72 (bar 3.93), DSR 0.999,
beta -0.04, monthly PF 4.51, 3x costs 1.06; regimes 86% of windows, 2 of 3 stress (worst covid 2020), not robust.
Tier: PASSES (hindsight variant). Sleeves after costs (before): XLK/TECL 1.33 (1.58), SOXX/SOXL 1.50 (1.73).
Correlation with the index book 0.68; 50/50 mix 1.57 full, 1.60 since 2020, 18.2%/yr (index book alone 1.29 / 1.53).
CAVEATS: full 5-minute sessions for TECL only 1,357 of 2,386 (4-70 a year in 2016-19, i.e. thin trading then; the
sleeve is flat on missing days), SOXL 1,986; costs are assumed, not measured. Batch 188 measures them next.

## Batch 188 registration (Dec 12 2026; REPORT ONLY, 0 trials, ledger stays 578): measured spreads for TECL and SOXL

Batch 5 of Toluwani's ten. Batch 186 rests on an assumed 2.0 bps for TECL / SOXL. Fetch: Alpaca SIP quotes for TECL,
SOXL and UPRO (calibration; full-day fill median known, 1.06), 1 day a month 2020-01 to 2025-06, 09:30-10:00 and
15:30-16:00 only, into ~/minute-data/quotes_tech3x (never the repo). Run: half-spread at the rule's fill bars inside
those windows (10:00, 15:30), median / p90 by ticker and year; batch 186's book and its 50/50 mix with the index book
re-scored at (a) each ETF's own median and (b) UPRO's 1.06 x (ETF median / UPRO median in the same windows), both +0.2
fees + 0.5 bp locate per short. Report only: batch 186's grade stays; measured-cost numbers shown beside it.

Batch 188 fingerprint: `cb4396a287d46cd5`

## Batch 190 registration (Dec 12 2026; day desk; one day book on four 3x ETFs at measured costs; 1 trial, ledger 578 -> 579)

Batch 6 of Toluwani's ten. The deployable form of batches 180 and 186: `noise_day4_both` = plain average of four
sleeves, each batch 180's `noise_lev_both_short3x` rule unchanged: SPY -> UPRO, QQQ -> TQQQ, XLK -> TECL, SOXX ->
SOXL. Costs fixed now, read at run time: UPRO 1.06 / TQQQ 0.83 bps a side (measured), TECL / SOXL = batch 188's
measured direct medians (the run stops "not in data" if batch 188 has none); + 0.2 fees + 0.5 bp locate per short
(assumed). Window 2016-01-04 to 2025-06-30, scored from 2016-07-01. Usual tier; halves, sleeves, index-vs-tech
correlation reported. Expectation, written first: about batch 186's 50/50 mix (~1.6 since 2020) adjusted for the
measured costs. A pass is a "hindsight variant". Queued behind batch 188 (report only, ledger unchanged).

Batch 190 fingerprint: `115aa5003c88943c`

## Batch 192 registration (Dec 12 2026; day desk; the long-and-short day book at 2x and 3x size; 2 trials, ledger 579 -> 581)

Batch 7 of Toluwani's ten, and his return ask (Dec 12: 40-55% a year realistic, 60-70% stretch). Batch 180's
`noise_lev_both_short3x` made 23.2%/yr since 2020 at Sharpe 1.53, worst drop -11.1%, and its weight is capped at 1x the
account in UPRO / TQQQ. At the same edge, more return only comes from more size, and the worst drop grows with it; this
batch measures that. Rule, signals, ETFs and costs are batch 180's unchanged; both sizing numbers move by one multiple:
`noise_lev_both_short3x_x2` (vol target 4% a day, cap 2.0) and `noise_lev_both_short3x_x3` (6%, cap 3.0); batch 180's
1x book re-scored as reference (no trial). Flat at every close (at most 2x / 3x the account held, intraday only, inside
4x day-trading buying power). Costs scale with size: UPRO 1.06 / TQQQ 0.83 bps a side (measured) + 0.2 fees + 0.5 bp
locate per short (assumed). Window 2016-01-04 to 2025-06-30, scored from 2016-07-01. Usual tier plus the -20% guard
(-20% to -25% = "passes (soft drop)", past -25% = below). Expectation, written first: Sharpe about the same or a little
lower; return ~46% / ~70% a year; worst drop ~-22% / ~-33%, so x3 likely fails the guard and x2 sits at its edge. A pass
is a "hindsight variant". Queued behind batch 190.

Batch 192 fingerprint: `811bf2e8bd4e170b`

Batch 188 / 190 re-queue (Dec 12 2026, 4:40 PM ET). Batch 188's fetch hit the runner's 3-hour cap: fetch_quotes.py adds
its 25 core ETFs unless told `--no-etfs`, so it queued 28 tickers x 66 days instead of 3 x 66, and Alpaca connect
timeouts slowed it further. Batch 190 then stopped "not in data" (no batch188.json), as written. Neither wrote a ledger
row, so no trial was spent. Fix: `--no-etfs` on the fetch call (code only; SPECs and fingerprints unchanged). Re-queued as
batch188b and batch190b, ahead of batch 192.

## Batch 188 result (runner Dec 12 2026 5:48 PM ET as batch188b; report only, ledger stays 578)

Measured half-spreads at the 10:00 and 15:30 fill minutes, 1 day a month 2020-01 to 2025-06 (66 fills each): TECL median
2.127 bps a side (p90 4.36), SOXL 2.293 (p90 5.39), UPRO 1.046 (p90 1.54; matches the earlier 1.06). The batch-186
assumption (2.0) was close. Batch 186 re-scored: tech book since 2020 1.454 (assumed) / 1.427 (direct) / 1.423 (UPRO-
scaled); 50/50 mix with the index book 1.604 / 1.589 / 1.587, 18.2%/yr. Conclusion unchanged.

## Batch 190 result (runner Dec 12 2026 5:48 PM ET as batch190b; ledger 579)

`noise_day4_both` (UPRO, TQQQ, TECL, SOXL; measured costs): since 2020 Sharpe 1.587 +/- 0.64, 22.2%/yr (SPY 14.4%), worst
drop -6.7% (same since 2016), full 1.559, PF 4.94, alpha t 5.53, beta -0.05, DSR 0.999, before costs 1.89, halves
1.425 / 1.687, regimes 100% robust, cost stress 2x 1.23 / 3x 0.89 (halves at 3.3x). Tier **passes (hindsight
variant)**. Sleeves since 2020: SPY/UPRO 1.26, QQQ/TQQQ 1.53, XLK/TECL 1.14, SOXX/SOXL 1.40; index pair vs tech pair
correlation 0.68. Taught: four sleeves keep the edge and halve the drawdown of the index book (-11.1%).

## Batch 192 result (runner Dec 12 2026 5:50 PM ET; ledger 581)

| book | since-2020 Sharpe | return/yr | worst drop since 2020 | worst drop since 2016 | regimes | tier |
|---|---|---|---|---|---|---|
| 1x reference | 1.528 | 23.2% | -8.3% | -11.1% | robust | reference (passes) |
| x2 | 1.528 | 45.6% | -16.2% | -21.7% | not robust (71%) | passes (hindsight variant) |
| x3 | 1.528 | 69.6% | -23.8% | -31.3% | not robust (71%) | below (crash check, PF rule) |

Sharpe is identical at every size (the cap never binds differently from the scale-up on these numbers); return and
drawdown scale about linearly. Taught: size is the only lever on return at a fixed edge, and the drawdown guard decides
the size; for the index book that is about 2x. Next: batch 194 sizes the four-ETF book (half the drawdown) instead.

## Batch 194 registration (Dec 12 2026; day desk; the four-ETF day book at 2x size; 1 trial, ledger 581 -> 582)

Batch 8 of Toluwani's ten, for his 40-55%/yr ask. `noise_day4_both_x2` = batch 190's book with both sizing numbers
doubled (vol target 4% a day, cap 2.0 per sleeve); batch 190's 1x book re-scored as reference (no trial). Rule, sleeves
and costs unchanged (TECL / SOXL from batch 188's file; stops "not in data" if missing); costs scale with size. Flat at
every close. Usual tier plus the -20% guard on the since-2020 worst drop (soft to -25%); 2016-now drop reported.
Expectation, written first: Sharpe ~1.59, ~44%/yr, worst drop ~-13% since 2020. A pass is a "hindsight variant".

Batch 194 fingerprint: `d0f6a1e01a7816a4`

## Batch 196 registration (Dec 12 2026; day desk; a more responsive long-and-short day book; 5 trials, ledger 582 -> 587)

Batch 9 of Toluwani's ten, from his asks (6:44-6:45 PM ET): test checking every 15, 10 and 5 minutes, and ways to make
decisions more responsive. Base = batch 180's `noise_lev_both_short3x` (30-minute checks, 14-session band), re-scored as
reference (no trial). Trials: `short3x_15m`, `short3x_10m`, `short3x_5m` (entries and exits checked every 15 / 10 / 5
minutes, 10:00-15:30); `short3x_fastexit` (exits every 5 minutes, entries every 30); `short3x_lb7` (30-minute checks,
band from the last 7 sessions). Everything else unchanged, including measured costs (UPRO 1.06 / TQQQ 0.83 + 0.2 fees +
0.5 bp locate). "Beats the live rule" iff since-2020 Sharpe >= reference + 0.20 and both halves higher. Expectation,
written first: 15 / 10 minute about the same or a little lower, 5 minute lower (batch 61), fast exits and the 7-day band
within +-0.15. A pass is a "hindsight variant". Selftest: the reference equals batch 180's book exactly.

Batch 196 fingerprint: `0f842c69fc4e3a65`

## Batch 194 result (runner Dec 12 2026 6:42 PM ET; ledger 582)

| book | since-2020 Sharpe | return/yr | worst drop (2020+ / 2016+) | halves | regimes | tier |
|---|---|---|---|---|---|---|
| four-ETF 1x reference | 1.587 | 22.2% | -6.7% / -6.7% | 1.43 / 1.69 | robust | reference (passes) |
| `noise_day4_both_x2` | 1.587 | 43.6% | -13.5% / -13.5% | 1.43 / 1.69 | robust | **passes (hindsight variant)** |

Alpha t 5.53, DSR 0.999, PF 4.38, beta -0.11; cost stress 2x 1.23 / 3x 0.89. Taught: the four-ETF book takes 2x size
inside every guard (index-only at 2x was -21.7% since 2016 and not robust). This is the first day book inside the
40-55%/yr realistic band with a clean grade. Next: batch 198 tests 3x for his stretch band.

## Batch 198 registration (Dec 12 2026; day desk; the four-ETF day book at 3x size; 1 trial, ledger 587 -> 588)

Batch 10 of Toluwani's ten, for his 60-70%/yr stretch ("I really like the 3x numbers"). `noise_day4_both_x3` = batch
190's book with both sizing numbers tripled (vol target 6% a day, cap 3.0 per sleeve); 1x re-scored as reference (no
trial). Everything else as batch 194. Usual tier plus the -20% guard on the since-2020 worst drop (soft to -25%).
Expectation, written first: Sharpe ~1.59, ~65%/yr, worst drop ~-20%, right at the guard. A pass is a "hindsight
variant". Queued behind batch 196. After it: the ten-batch run stops for the methodology review.

Batch 198 fingerprint: `6c3fd1f58cdb016f`

## Batch 199 registration (Dec 12 2026; day desk; do the market scanner's flags predict?; 8 trials, ledger 588 -> 596)

Toluwani asked (Dec 12, 6:46 PM ET) for a bot that flags trends forming across the market during the session so he can
make informed live decisions, and for it to be tested. The scanner (`abg/research_bot/market_scan.py`, display only,
switch `ABG_MARKET_SCAN`, test site) raises four flags every 5 minutes: **breakout** (first close past yesterday's
high/low with relative volume >= 2), **volume** (relative volume >= 3 with a 1% move), **sector** (sector ETF vs SPY
since the open, |z| >= 2 against the same bar's prior 60 sessions), **breadth** (share of the pool above VWAP moves 25
points in 30 minutes). This batch scores those exact functions on the 1-minute archive (clean S&P pool, 2016-01 to
2025-06, scored from 2016-04): each flag followed in its direction from the next 5-minute close to +60 minutes and to the
close; stock and sector outcomes SPY-hedged; costs a side stocks 3.2 bps (measured), sector ETFs 1.2 (assumed), SPY 0.4.
Trials: 4 flags x 2 horizons. Verdicts written first: "predicts" = net mean > 0, day-clustered t >= the ledger bar,
above the time-of-day baseline, positive in both halves; "hint, not proven" = net > 0, t >= 2, both halves; else "no
edge after costs". Not a book: a pass changes the scanner's label only; nothing trades on it. Expectation, written
first: breakouts and volume flags near zero or negative after costs (batches 51, 182); sector and breadth a small hourly
drift at most. Selftest: the batch's events equal the live scan() output for the same day and context. Queued behind 198.

Batch 199 fingerprint: `c87a6865a0ac7d01`

## Batch 196 result (runner Dec 12 2026 6:49 PM ET; ledger 587)

| book | since-2020 Sharpe | return/yr | worst drop (2020+ / 2016+) | halves | trips/yr | vs live rule | tier |
|---|---|---|---|---|---|---|---|
| reference (30 min, 14-day band) | 1.528 | 23.2% | -8.3% / -11.1% | 1.02 / 1.58 | 420 | - | reference (passes) |
| 15 min | 1.272 | 19.8% | -11.3% / -11.8% | 0.73 / 1.29 | 541 | -0.26 | kept |
| 10 min | 1.258 | 19.9% | -8.5% / -14.3% | 0.49 / 1.31 | 631 | -0.27 | kept |
| 5 min | 0.883 | 14.3% | -11.9% / -17.0% | 0.27 / 0.89 | 858 | -0.65 | close to goal |
| fast exits (exit 5, entry 30) | 1.605 | 22.2% | -7.3% / -9.1% | 0.70 / 1.70 | 603 | +0.08 | passes (regimes not robust) |
| 7-day band | 1.586 | 25.0% | -7.5% / -11.1% | 1.13 / 1.52 | 434 | +0.06 | passes |

No variant beats the live rule (+0.20 and both halves). Faster checks lose before costs too (gross 1.40 / 1.34 / 1.18 vs
1.61): more checks = more false breakouts, not earlier real ones. Fast exits and the 7-day band are noise-level changes.
CLOSED: the day book stays on 30-minute checks with a 14-day band (batch 61's answer holds on the long-and-short book).

## Batch 198 result (runner Dec 12 2026 6:50 PM ET; ledger 588)

`noise_day4_both_x3` (four-ETF book at 3x): since-2020 Sharpe 1.587, **66.7%/yr**, worst drop **-20.2%** (same since
2016), alpha t 5.53, DSR 0.999, halves 1.43 / 1.69, cost stress 2x 1.23 / 3x 0.89; PF rule fails on the drawdown leg and
regimes are not robust, so tier **kept** (just past the -20% guard; inside the -25% soft band). Hindsight variant.
Taught: the drawdown guard caps the four-ETF book at about 3x; 2x (batch 194) is the clean pass.

Ten-batch run (180-198) complete; ledger 588. Next: methodology review, then wait for Toluwani's read.

## Batch 199 result (runner Dec 12 2026 7:00 PM ET; ledger 596)

504 of 601 pool names loaded (97 had no usable sessions in the window), 2,375 sessions, sectors SMH XLB XLE XLF XLI
XLK XLP XLU XLV XLY. **All 8 trials: no edge after costs** (pass bar t >= 3.93). Average result per flag in the
flag's direction, after costs (before costs), day-clustered t:

| Flag | Events | Next hour, bp | t | Rest of day, bp | t |
|---|---|---|---|---|---|
| Breakout (relative volume >= 2) | 15,262 | -7.02 (-0.34) | -6.05 | -7.73 (-0.64) | -4.14 |
| Unusual volume (>= 3x, 1% move) | 13,247 | -8.13 (+0.49) | -4.74 | -8.59 (-0.25) | -2.93 |
| Sector vs SPY (abs z >= 2) | 2,258 | -3.99 (-0.42) | -5.43 | -3.68 (-0.09) | -2.95 |
| Breadth shift (25 pts in 30 min) | 2,732 | -0.74 (+0.07) | -0.96 | +1.29 (+2.18) | +0.68 |

Before costs every flag is within about 2 bp of zero and none beats its time-of-day baseline by more than 2.2 bp, so the
flags carry no direction for the next hour or the rest of the day; costs make them losers. Both halves agree. As written
first, this changes only the scanner's label: it stays on the test site as context, labelled "tested 2016-25: no flag
predicted ... context only". Chart: /mnt/project-files/research/market-scan/batch199-results.png (project files).

## Methodology review adopted (Dec 12 2026, 7:13 PM ET: Toluwani "adopt all")

Review doc: https://claude.ai/artifact/LsVMrGKmCQBNHF3WcTA3YV. Order of work: (1) one-look exam of the four-ETF day book
on the sealed window; (5) short-sale restriction, locate-failure and impact report for the short side; (3) bootstrap
drawdown range beside the one-path worst drop (rule change: before-and-after shown to him first); (6) size-neutral
regime check; (8) no more noise-band variants, next batches on new data; (2) sizing as a free report, not a trial (rule
change: before-and-after first); (4) family trial count beside the ledger count; (7) runner fetch pre-flight and one
place to claim ledger counts.

## Exam of the four-ETF day book, July 2025 to November 2026 (registered Dec 12 2026 before any window day is scored; one look; report only, 0 trials)

Change 1 of the adopted review. Every day-desk batch (27 to 198) stopped at 2025-06-30, so the window is unseen by the
family. Book: batch 190's `noise_day4_both`, rules and costs unchanged. Window 2025-07-01 to 2026-11-30. Marks, written
first: Sharpe of excess return after costs >= 0.80 (about half of 1.59); worst drop no deeper than -15%; Sharpe above
SPY's on the same days; >= 120 full 5-minute sessions for all eight symbols, else "not in data". Rebuild check: the
search-window series must match batch 190's stored series (daily correlation >= 0.95) or the result is void. Reported,
not judged: 2x / 3x (same trades, k x the excess; drops against the -20% guard), each sleeve, batch 180's index book, the
live long-only rule. Power: about 17 months; a true Sharpe of 1.5 clears 0.80 about 4 times in 5, a true 0 about 1 in
5, so paper fills remain the final exam. After the run the window is spent for the day family. Script
scripts/exam_day4.py (selftest passes); queued at ledger 596 (steps fetch, run).

Exam day4 fingerprint: `c60dcb6a3563f13d`

## Short-side limits report (registered Dec 12 2026; report only, 0 trials; search window only)

Change 5 of the adopted review. For noise_day4_both and noise_lev_both_short3x, 2016-07 to 2025-06, costs as tested:
(1) SEC Rule 201 scored strictly: a short entry is skipped once the 3x ETF has traded 10% under its prior close
(earlier that day by 5-minute lows, or the day before); covers unaffected. (2) Locate failures: 10% and 25% of short
entries skipped at random, 20 seeds, mean and range. (3) Size: each fill's share of its 5-minute bar's dollar volume
for $100k / $1M / $10M accounts at 1x / 2x / 3x, and an ASSUMED impact of 1 x the bar's high-low range x sqrt(share).
Reported beside the unlimited book; no pass or fail; no rule change without his yes. Script
scripts/short_limits_report.py (selftest: SSR turns on at -10% and carries a day; unlimited equals batch 180). Queued
behind exam_day4 at ledger 596.

Short limits report fingerprint: `b9ce714e5dd85260`

### Exam of the four-ETF day book: result (runner Dec 12 2026 7:16 PM ET; one look, now spent; 0 trials; ledger 596)

**noise_day4_both FAILS the exam: July 2025 to November 2026 Sharpe 0.23 after costs against a mark of 0.80, below
SPY's 0.73 on the same days; total +8.6% (SPY +20.2%); worst drop -9.2% (mark -15%, met).** Rebuild check passed
(correlation 1.0 with batch 190's stored series); fewest full sessions 317 (TECL), above the 120 mark.

| Book (window 2025-07 to 2026-11) | Sharpe | Return/yr | Total | Worst drop | Verdict |
|---|---|---|---|---|---|
| noise_day4_both (1x) | 0.23 | 6.5% | +8.6% | -9.2% | fails the exam |
| x2 (reported) | 0.23 | 9.3% | +9.5% | -18.5% | inside the -20% guard |
| x3 (reported) | 0.23 | 12.0% | +8.4% | -27.1% | past the -20% guard |
| noise_lev_both_short3x (DAY-LS, reported) | -0.03 | 3.4% | | -9.4% | reported |
| noise_lev_long (DAY-NB live rule, reported) | -0.49 | 0.7% | | -6.1% | reported |
| SPY | 0.73 | | +20.2% | -11.5% | |

Sleeves: SPY/UPRO -0.71, QQQ/TQQQ 0.61, XLK/TECL 0.21, SOXX/SOXL 0.70. Power note (written first): a true Sharpe of 1.5
fails this mark about 1 time in 5, so one look does not prove the edge is gone, but the whole family was weak out of
sample, the live long-only rule included. Window now spent for the day family; paper fills are the remaining exam.

### Short-side limits report: result (runner Dec 12 2026 7:18 PM ET; 0 trials; search window 2016-07 to 2025-06)

| Book | Unlimited | SEC Rule 201 strict | + 10% locate misses | + 25% locate misses |
|---|---|---|---|---|
| noise_day4_both, Sharpe since 2020 (worst drop) | 1.59 (-6.7%) | 1.70 (-5.8%), 1,099 shorts skipped | 1.71 (range 1.62-1.79) | 1.72 (1.60-1.83) |
| noise_lev_both_short3x | 1.53 (-11.1%) | 1.67 (-11.1%), 287 skipped | 1.67 (1.53-1.75) | 1.69 (1.52-1.83) |

The restriction does not hurt: shorts entered after the 3x ETF had already fallen 10% were losers on average (bounce
days), so skipping them helps. Locate misses cost little. Size (fill share of its 5-minute bar's dollar volume, median /
90th percentile; ASSUMED impact = bar range x sqrt(share)): at $100k and 1x, UPRO 0.4% / 1.9%, TQQQ 0.04% / 0.6%, TECL
0.9% / 4.0%, SOXL 0.08% / 1.1%, assumed impact 1-5 bps; at $1M x 3x TECL reaches 27% / 119% of a bar (assumed ~29 bps),
UPRO 13% / 56%. TECL and UPRO are the capacity limits; above about $1M the 2x / 3x books would need TQQQ / SOXL weighting
or slower fills. The impact figure is an assumption, not a fitted model.

## Review rules report (registered Dec 12 2026; report only, 0 trials): before-and-after for changes 3 and 6

Adopted review changes 3 (drawdown range) and 6 (size-neutral regime check) are rule changes, so this report comes
first and nothing changes until Toluwani sees it and says yes. For every stored book series (research/books/
batch*_<book>.csv): (3) 500 stationary block-bootstrap paths of the 2020-on daily excess (mean block 21 sessions,
average T-bill added back); median and worst-5% drop beside the historical one. Proposed rule, written first: a full
pass also needs a bootstrap median drop no deeper than -20% and a worst-5% drop no deeper than -30% (soft band -25% /
-35%). (6) Proposed, written first: a regime window counts as positive when its mean daily excess is above zero (not
the compounded total), and the down-month test uses correlation <= 0.3 instead of |beta| <= 0.3; shares 75% / 60%
unchanged. Every book is scored old and new at 1x and 2x to show which test is size-neutral. Script
scripts/review_rules_report.py (selftest: the new test gives the same answer at 1x, 2x and 3x).

Review rules fingerprint: `3fcb15169dd75ef4`

## Review rules report result (runner Dec 12 2026 7:54 PM ET; report only, ledger stays 596)

413 back-test books scored before and after (2020 on; bootstrap 500 paths of 21-day blocks).

Change 3, bootstrap drawdown (inside = median >= -20% and worst-5% >= -30%; soft = -25%/-35%):
- 211 stay inside, 143 stay outside, 38 stay soft.
- 21 get stricter, 0 get looser: inside to soft 8, inside to outside 3, soft to outside 10.
- Median gap between the worst-5% bootstrap drop and the one historical drop: -5.6 points.
- Paper books that move: mix_v154b inside to soft (worst-5% -31.5%); smallaud x3_hfit inside to soft (median -22.8%); noise_lev_both_short3x_x3 soft to outside (median -24.2%, worst-5% -36.9%; already labelled "below").

Change 6, size-neutral regime check (sign of mean daily excess, down-month correlation <= 0.3):
- Books whose regime verdict changes between 1x and 2x: 33 before, 0 after.
- At 1x: 113 robust both ways, 264 not robust both ways, 29 become robust, 7 stop being robust (e.g. batch30 formd20_short, down-month correlation -0.35).
- Day books: short3x x2/x3 and four-ETF x3 become regime-robust; their earlier "regimes not robust" came from the size dependence.

Status: proposed rule changes, not adopted until Toluwani's yes.

## Protocol note: review changes 4, 7 and 8 (Dec 12 2026, Toluwani's "adopt all")

- Change 4, family trial count: docs/trial_families.json counts the trials each idea family has used; the Lab shows it
  beside the ledger count (display only). The noise-band day rule has used 31 trials across 14 batches.
- Change 7, fetch pre-flight: before a fetch step the runner calls the script's `preflight` step when it has one
  ({"calls": n, "per_minute": r}) and fails the batch before fetching if the estimate passes 80% of the 3-hour step
  limit. fetch_quotes.py --dry-run leaves that plan in fetch_quotes.PLAN. One place to claim ledger counts: queue
  entries carry "trials", and `python scripts/batch_runner.py next-count` prints the next free count.
- Change 8, standing: no more noise-band variants. The day-desk books keep running on dry-run paper.

## Before and after: review change 2, sizing as a free report (Dec 12 2026; proposed, not adopted)

Pure size-ups of an already-graded book (same rule, k x the weights or k x excess) would be reports, not trials.
Past trials that were pure size-ups: batch94 2, batch96 1, batch140 2, batch192 2, batch194 1, batch198 1 = 9.
Hedged or blended size variants (batches 88, 100, 102, 106-118, 154) stay trials: they change the rule.
Before: 596 trials, evidence bar t 3.933. After: 587 trials, bar t 3.929. Unchecked here (results are on the server):
whether any book's t lies between 3.929 and 3.933. Status: needs Toluwani's yes.

## Batch 200: order and exit ingredients on the four-ETF day book (registered Dec 12 2026, 9:25 PM ET)

Toluwani's card "Yes, all 3 trials" on the order-types doc (https://claude.ai/artifact/CSaEpGWQKBxTrSENmrEuAm).
Base: batch 190's noise_day4_both, rule, sleeves and costs unchanged; re-scored as day4_ref (no trial). Three trials
(ledger 596 to 599), script scripts/day4_orders_batch200.py:
- day4_mktlimit: marketable limit at the 3x ETF's signal-bar close +-2 bp; filled only if the next bar trades through
  (at the better of its open and the limit), else that entry is skipped. Expectation: within +-0.05, under 3% missed.
- day4_atrtrail: exit at 1.5 x the 14-bar 5-minute ATR of the signal ETF from its best close since entry, checked on
  every 5-minute close, in place of the band/VWAP exit. Expectation: within +-0.15.
- day4_daystop: whole book flat for the day once its day P&L, marked on 5-minute closes after costs paid, reaches -1.0%
  (scales with size). Expectation: Sharpe within +-0.10; worst drop at 3x since 2020 shallower than -20.2%.
Beats the rule = since-2020 Sharpe >= ref + 0.20 and both halves higher. 2x / 3x reported free (change 2).
Bars 2016-01-04 to 2025-06-30, scored from 2016-07-01; the later window is spent (exam_day4). Every book is a
hindsight variant. Limit fills are scored from 5-minute bars, which overstates fills.

Batch 200 fingerprint: `272bd4f0056fa102`

## Protocol note: review changes 2, 3 and 6 adopted (Toluwani's cards, Dec 12 2026 9:20 PM ET)

- Change 3, drawdown range: laptop_batch19.score adds dd_boot_median / dd_boot_p95 (500 block-bootstrap paths of the
  2020-on daily returns, 21-day blocks, seed 7) and dd_tier. The goal rule's drop leg now needs historical >= -20%,
  median >= -20% and worst 5% >= -30%; soft = -25% / -25% / -35%.
- Change 6, regimes: laptop_regimes.regime_score is size-neutral (mean daily excess per window; |down-month
  correlation| <= 0.3). The old verdict stays beside it as robust_old.
- Older books keep their old grades; the Lab shows the review report's new drop tier and regime verdict beside them.
- Change 2, size-ups: a pure size-up of a graded book (k x the weights, or rf + k x excess) is a free report. Once
  batch 200's row lands, one ledger row "size_reports_free" credits the 9 past size-up trials (batches 94, 96, 140, 192,
  194, 198). Hedged or blended size variants stay trials.

## Batch 200 result (runner Dec 12 2026 9:24 PM ET; ledger 599)

Graded just before the adopted drop-range and regime rules were wired in (5f400bb), so tiers use the old checks.

| Book | Since 2020 | Halves (16-20 / 21-25) | Return/yr | Worst drop | 3x worst drop since 2020 | Notes |
|---|---|---|---|---|---|---|
| day4_ref (no trial) | 1.587 | 1.425 / 1.687 | 22.2% | -6.7% | -20.2% | |
| day4_mktlimit | 1.506 | 1.193 / 1.613 | 20.9% | -6.6% | -19.3% | 536 of 7,162 entries missed (7.5%) |
| day4_atrtrail | 1.184 | 0.922 / 1.315 | 15.1% | -9.9% | -28.0% | trips almost double (11,974 vs 6,731) |
| day4_daystop | 1.383 | 1.184 / 1.511 | 19.1% | -7.5% | -21.1% | 75 stop days; regimes not robust |

None beats the rule (+0.20 and both halves); all three are below the base. The day stop's own target fails: its 3x
worst drop is deeper (-21.1% vs -20.2%), because cutting losing days also cuts the afternoon recoveries. The
marketable limit missed 7.5% of entries (expected under 3%), and the missed ones were winners on net; bar-scored fills
overstate limit fills, so the live miss rate would likely be worse. CLOSED: the day books keep market entries, the
band/VWAP exit and no day stop.

## Batch 202: the six-indicator handoff's morning band break on NQ and ES (registered Dec 13 2026, 1:20 PM ET)

Toluwani handed over a separate study (Dec 11 to 13 2026) of six invite-only TradingView indicators on NQ: about
6,300 rule configurations on 2011 to 2026 one-minute bars. Its own walk-forward loop over 3,848 rules lost money out
of sample (-14.4 R, t -1.19); fades, the dip-in-a-trend rule, the 10:00 side call and the squeeze rules all failed on
16 years. One rule survived, "rule P": a 15-minute close beyond the 09:30 open +/- 1 sigma band, on the CPR side, stop
0.25 x ADR20, out at the close. There: validation 2011 to 2022 profit factor 1.20 (t 2.49); sealed 2023 to mid-2026
profit factor 1.14 (t 0.94), not confirmed; the no-CPR version did better on the sealed window. From its trade lists
(Python, one contract, R = points / ADR20, flat days 0): daily Sharpe 0.70, 0.48 sealed, 0.85 for 2020 on.
His card pick (12:57 PM ET): "Gap checks plus forward paper", which lifts the futures pause for this work only.

What is already known here: rule P is the family of lessons-futures item 1 (the NQ morning move carries on; 10:30 rule
0.89). Item 5 says filters on that move have hurt every time, and item 6 says it does not carry to ES. So this batch
re-tests nothing of ours; it measures the handoff's rule on our engine and costs and fills its untested gaps.

Four counted trials (ledger 590 to 594), script scripts/fut_bandbreak_batch202.py, the rule copied from the handoff's
frozen final.py, nothing re-tuned: fut_bandbreak_cpr, fut_bandbreak (no CPR), and both on ES. Window 2020-01-02 to
2026-03-31, which overlaps the years the handoff tuned and tested on, so every book is labelled HINDSIGHT (found in
the handoff) and none can auto-paper. Free reports, selecting nothing: news-day split, correlation with the 10:30 rule
and the scale-in, 1-second fills at the entry, chi-squared (wins by news day, wins by side) and ANOVA with a shuffle
p value (net by year). His ask, Dec 13: run ANOVA and chi-squared beside the regression and t tests; they describe a
result and decide nothing.

Written first, how it will be read:
- Expectation: NQ books 0.3 to 0.9 since 2020 (the handoff's own lists give 0.85 before our costs and stop fills); ES
  books -0.2 to 0.4.
- Correlation 0.7 or more with fut_first60_follow = the same edge as the 10:30 rule: one bet, no new book.
- CPR: if fut_bandbreak_cpr is not above fut_bandbreak, the CPR filter is closed (item 5 again).
- ES: both below 0.5 = item 6 stands; the band break is NQ-specific too.
- Fills: a mean worse than 1 point at +2 seconds = the 1-minute open flatters the entry; say so on the card.
- Whatever the result, both NQ books go on nightly forward paper from Mon Dec 14 2026 as registered here (labelled
  candidates, not passes). Dec 12 2026 on is the only data neither study has seen.

Batch 202 fingerprint: `5edd213907a55581`

### Batch 202 result (runner, Dec 13 2026 1:03 PM ET; ledger 594, row by the runner; bar 3.932)

Scored 2020-03-02 to 2026-03-31, 1,614 sessions. NQ buy and hold 0.70 (18.8%/yr, drop -34.9%); SPY 0.67 (15.6%/yr).

| book | trades | Sharpe 2020-on (before costs) | %/yr | PF monthly (SPY 1.95) | worst drop | win rate | pts/trade net | alpha t | 2x / 3x cost | tier |
|---|---|---|---|---|---|---|---|---|---|---|
| fut_bandbreak_cpr (rule P) | 617 | 0.75 (0.94) | 13.3% | 2.16 | -16.0% | 45.7% | +7.65 NQ | 1.97 | 0.56 / 0.37 | below |
| fut_bandbreak (no CPR) | 801 | 0.62 (0.81) | 13.9% | 2.03 | -26.5% | 43.1% | +8.58 NQ | 1.49 | 0.44 / 0.26 | below |
| fut_bandbreak_cpr_es | 572 | -0.12 (0.27) | 1.0% | 1.13 | -21.4% | 39.5% | -0.42 ES | -0.31 | -0.51 / -0.89 | below |
| fut_bandbreak_es | 760 | -0.56 (-0.15) | -5.4% | 0.76 | -42.9% | 37.2% | -1.02 ES | -1.17 | -0.97 / -1.38 | below |

All four hindsight (found in the handoff); none kept. Read against what was written first:
- NQ books landed inside the expected 0.3 to 0.9; ES inside -0.2 to 0.4 for the CPR version and below it without.
- Same edge? Correlation with fut_first60_follow 0.50 / 0.44 and with the scale-in 0.47 / 0.59: under 0.7, so rule P
  is a relative of the 10:30 rule, not a copy. With Cervo's noise band (reference) 0.57 / 0.65.
- CPR: the filtered book is above the plain one here (0.75 vs 0.62, drop -16% vs -26%), the opposite of the handoff's
  sealed window. Almost all of the gap is 2020 (+4.7% vs -22.9%); in 2025 the plain book led (+33.6% vs -0.1%). Not
  closed, not shown to help: the two go to paper side by side.
- ES: -0.12 and -0.56, both under 0.5. Lessons item 6 stands; the band break is NQ-specific.
- Fills (NQ, entries before 11:30, 1-second bars): two seconds after the fill minute opens the price is on average
  2.16 points worse (median 1.5, n 424) for the CPR book and 1.85 (n 568) for the plain one. Over 1 point, so the
  1-minute open flatters the entry: about a quarter of the +7.65 net points a trade would go to a fill two seconds late.
- News days (free report): on high-impact release days rule P made nothing (n 151, PF 0.98, 39% wins) against PF 1.34
  and 48% wins on other days; chi-squared on wins p 0.06 (CPR) and 0.05 (plain), not corrected for trial count. On ES
  no difference (p 0.71, 0.85). Suggestive, not shown.
- ANOVA, net by year: p 0.27 and 0.40, so the years are not distinguishable from one another even though 2022 made
  most of the money (+61% and +54%; the ten best trades are 70% and 100% of the net). Chi-squared, wins by side: p
  under 0.001 on all four books; the report did not print which side won more (the handoff's sealed window: longs).
- Regimes robust for both NQ books; 2025 and 2026 Q1 flat to down for the CPR book.

Taught us: the handoff's one survivor is real on NQ at our costs but small (0.75, alpha t 1.97 against a bar of 3.93),
half-overlapping the 10:30 rule, absent on ES, and its entry is flattered by about 2 points. Next adapts: no more
rules from the six indicators; forward paper from Dec 14 2026 judges the two NQ books; batch 204 tests it only as a
mix part and tests the release-day split as one pre-registered trial.
Chart: research/futures/batch202-bandbreak.png (project files).

## Batch 204: rule P as a mix part, its release-day split, and volatility-managed NQ (registered Dec 13 2026, 1:35 PM ET)

Toluwani (Dec 13 2026, 12:58 PM ET, same thread as batch 202): "also do checks on things people have found to work and
combinations with new things as that might produce something new". Designed from lessons-futures: most published
intraday findings are closed here already (last half hour, opening range, overnight, turn of month, VIX regimes; the
noise band is Cervo's and stays a reference). Not yet tried on our futures: volatility-managed sizing (Moreira and
Muir 2017), which holds less when recent volatility is high. Batch 202 supplied the new things: rule P (0.75,
correlation 0.50 with the 10:30 rule) and its release-day split (nothing made on release days, p 0.06 uncorrected).

Five counted trials (ledger 594 to 599), script scripts/fut_combo_batch204.py, all HINDSIGHT, none can auto-paper:
- fut_bandbreak_cpr_quiet: rule P skipping high-impact release days (batch 74's definition).
- fut_band_first60_mix: half rule P, half the 10:30 rule.
- fut_band_first60_trend_mix: a third each of rule P, the 10:30 rule and the NQ 50-day trend filter.
- fut_volman_hold: long NQ at weight min(2, 20% / the last 20 sessions' annualised volatility), set at the prior close.
- fut_volman_trend: the same weight, only while NQ is above its 50-session average.
Free report: wins by side for the two batch 202 NQ books (batch 202 printed the chi-squared, not the direction).

Written first, how it will be read:
- Quiet: lessons item 5 says filters hurt. Kept as a finding only if Sharpe is at least 0.95 (0.75 + 0.20) AND both
  halves (2020-22, 2023-26) are above the unfiltered book's; otherwise the release-day split is closed as noise.
  Expectation 0.7 to 1.0.
- Two-part mix: from 0.75, 0.89 and correlation 0.50 the arithmetic gives about 0.95. Under 0.89 = rule P adds
  nothing to the 10:30 rule. Expectation 0.85 to 1.0.
- Three-part mix: batch 89's two-part mix was 1.18. Under 1.18 = rule P dilutes it; 1.2 or more would be the first
  futures mix at the goal, still hindsight and still short of the evidence bar unless alpha t reaches 3.93.
  Expectation 1.0 to 1.25.
- Volatility-managed hold: published gain is in drawdown and Sharpe against plain holding (0.70, drop -35%). Reads
  "works here" only if Sharpe is at least 0.90 and the drop is shallower; expectation 0.6 to 0.9. Trend version
  against fut_trend_50d (0.79, drop -22%): expectation 0.7 to 0.95.
- Any kept book goes to Toluwani as a hindsight candidate for paper; nothing here is evidence at the bar.

Batch 204 fingerprint: `504330416a97f4c6`

### Batch 204 result (runner, Dec 13 2026 1:14 PM ET; ledger 599, row by the runner; bar 3.934)

Scored 2020-03-16 to 2026-03-31. NQ buy and hold 0.70 (18.8%/yr, drop -34.9%); SPY 0.67 (15.6%/yr). All hindsight.

| book | Sharpe 2020-on (before costs) | %/yr | PF monthly | worst drop | alpha t | DSR | 2x / 3x cost | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|
| fut_bandbreak_cpr_quiet | 0.95 (1.11) | 14.7% | 2.55 | -10.5% | 2.34 | 0.76 | 0.78 / 0.62 | not robust | close to goal |
| fut_band_first60_mix | 0.93 (1.21) | 18.7% | 2.60 | -18.0% | 2.55 | 0.74 | 0.65 / 0.38 | not robust | close to goal |
| fut_band_first60_trend_mix | 1.20 (1.46) | 18.2% | 3.74 | -10.9% | 2.96 | 0.91 | 0.94 / 0.68 | not robust | kept |
| fut_volman_hold | 0.74 (0.74) | 18.1% | 1.91 | -27.9% | 0.52 | 0.56 | 0.74 / 0.73 | not robust | below |
| fut_volman_trend | 0.78 (0.79) | 16.0% | 2.07 | -17.6% | 1.17 | 0.59 | 0.77 / 0.76 | not robust | below |

Read against what was written first:
- Quiet (skip release days): 0.949 against a mark of 0.95, so by the written rule it is NOT kept, by one thousandth.
  The script printed yearly returns, not half Sharpes, so the "both halves" leg was not measured: by year it led the
  unfiltered book in 2021, 2025 and 2026 Q1 and trailed in 2022 (+45% vs +61%). The release-day split stays a
  finding to watch on paper (the two paper books' trade logs show the day), not a rule.
- Two-part mix 0.93: above 0.89, as the arithmetic said (0.95). Rule P adds a little to the 10:30 rule; 2025 and 2026
  Q1 were still down, the same weak years as both parts.
- Three-part mix 1.196: just above batch 89's two-part mix (1.18) and just under 1.2, with a smaller drop (-10.9% vs
  -12%). Tier kept, hindsight; alpha t 2.96 against 3.93 and DSR 0.91 against 0.95, so not evidence at the bar. It is
  batch 89's mix with a third leg: the same bet, slightly smoother.
- Volatility-managed hold 0.74 against plain holding 0.70 with the drop cut from -35% to -28%: under the 0.90 mark, so
  the published gain does not show here beyond a smaller drop. With the trend test 0.78, no better than
  fut_trend_50d's 0.79. Both CLOSED.
- Wins by side (free report on batch 202's books): longs won 54.5% of trades against 36.8% for shorts (CPR book;
  49.6% vs 36.6% plain), yet both sides made money (PF 1.32 long, 1.17 short): shorts win less often but bigger.
- The size-neutral regime check marks every book here not robust, the three rule P books included.

Taught us: nothing new came out of combining; the best book is our own batch 89 mix with rule P as a third leg
(1.20 vs 1.18). Volatility-managed sizing only trims the drop. Next adapts: stop here; no further batches from the
six-indicator handoff. Forward paper of the two rule P books from Dec 14 2026 is the remaining test, and the futures
pause is back in force.
Chart: research/futures/batch204-combos.png (project files).

## NQ states scan: do the six indicators' day states or classic day types change NQ's clock? (registered Dec 13 2026, 1:50 PM ET; report only, 0 trials)

Toluwani (Dec 13 2026, 1:29 PM ET, six-indicator handoff thread): "keep looking and go through all 3". Route 3 lifts
the futures pause for one thing: a walk-forward scan on inputs not yet scanned, in place of more rules on the same
prices (lessons-futures: new inputs go through the scan first). Batches 202 and 204 closed the handoff's rules. What
nobody asked: does the state the indicators put a day in, known before it opens, change when NQ's half hours or its
morning follow-through work? Script `scripts/nq_states_scan.py`; maps, folds, selection, survival rule and the 20-run
sign-flip null are nq_vix_scan's, imported unchanged. Selftest: states use earlier sessions only (changing a session
changes no state up to and including its own row).

- 13 yes/no states known by the 18:00 reopen: daily squeeze on / just fired; 15-minute z-score at the prior close
  >= +2 / <= -2; EMA cloud fully up / fully down; prior session settled above / below its pivot range; today's pivot
  range in the narrowest quarter of 60; prior range the smallest of 7 (NR7); inside day; prior morning closed outside
  the Sequencing band up / down.
- Per state: map A (46 half-hour buckets) and map C (follow-through at 12 decision times): 754 cells, Bonferroni bar
  about 4.0.
- Survive = selected 4/4 folds + check sign 4/4 + Stouffer forward t >= 2 + 5 of 7 years. Survivors become counted
  rule trials labelled "found by scan" and go to forward paper.
- Expected: 0 to 2 survivors against a null of about 0.1 to 0.4. The published claims are that narrow-range days
  (NR7, inside day, squeeze, narrow pivot range) come before trend days, so map C should be stronger there; the VIX
  scan found no state that changed the follow-through, which argues for 0. Anything in map A is likely noise.
- If 0 survive: the six indicators carry no day-level information for NQ's clock either, and the futures pause is
  back in force until new data (options positioning) exists.

NQ states scan fingerprint: `178ba0afbefbc4ef`

## Forward test registered: the BUY/SELL 1-minute flip on live prints (Dec 13 2026, 1:55 PM ET; no data yet, 0 trials until scored)

Route 2 of Toluwani's "go through all 3" (Dec 13 2026). The handoff could not test the invite-only BUY/SELL
indicator's prints: about 20 were visible per timeframe, the gate behind them was not recovered, and they were read
after the fact (repaint not ruled out). The only clean test is a live log. Written before any print is logged:

- Log: TradingView alerts on MNQ1! 1-minute, BUY/SELL's own alert conditions, once per bar close, emailed with the
  text `SABB {{ticker}} {{interval}} BUY|SELL bar={{time}} fired={{timenow}} close={{close}}`. A print counts only
  if `fired` is within 90 seconds after its bar's close; later or duplicate ones are dropped and counted as repaint
  suspects.
- Rule (the handoff's, unchanged): hold one NQ contract in the direction of the latest print, reverse at each
  opposite print, flat at 15:59 ET and over the weekend; prints outside 09:30 to 15:59 ET are ignored. Entry at the
  open of the minute after `fired`, from our own NQ 1-minute bars. Cost 2 NQ points a round trip, stress 2x and 3x.
- Scored once, when 100 counted prints exist (about ten weeks at the Dec 2 to 11 pace), as ONE counted trial at the
  ledger count of that day. Nothing is looked at before then except the count of prints and of repaint suspects.
- Pass mark, written now: profit factor per trade at least 1.3 after costs AND mean net points per trade positive
  with t at least 2 AND still positive at 2x cost. The handoff's 16 prints (13 won, +3,457 points, heat up to 413
  points) are the claim being tested; the same prints on 3, 5 and 15 minutes were a coin flip there.
- A pass makes it a paper candidate with a pre-registered record (so it may auto-paper after the usual bars); a
  fail closes the BUY/SELL prints.

### NQ states scan result (runner, Dec 13 2026 1:35 PM ET; report only, ledger unchanged at 599)

754 cells, bar 3.99 in each fold. State days: squeeze on 142, squeeze fired 17, z high 129, z low 119, EMA up 408,
EMA down 616, closed above pivot range 822, below 611, narrow pivot range 344, NR7 204, inside day 165, band break up
the day before 402, down 403.

- **1 survivor** against a sign-flip null of 0.25 on average and 1 at most: map A, state "band break up the day
  before", the 07:00 to 07:29 ET half hour. Scan t 3.72 / 4.52 / 5.36 / 5.83, check t 2.58 / 3.14 / 2.50 / 2.98,
  check moves +5.8 / +3.9 / +2.8 / +4.5 bps, forward t 5.6, same sign in 6 of 7 years. One survivor is more than the
  null usually gives and no more than it can give, and the expectation written first said anything in map A is likely
  noise. Its neighbour agrees in sign: "closed above the pivot range" at 07:00 has forward t 3.7 (not selected 4/4).
  The mirror (after a downside break, 07:00 down) is on the watch list only: selected 4/4, check sign 3/4, forward t 1.7.
- Map C (does the state change the morning follow-through?): 0 survivors. Best forward t by state: closed below pivot
  range 10:30 2.97 (selected 2/4), band up 12:00 2.36, EMA down 10:30 2.28, EMA up 11:00 2.06; squeeze, NR7, inside
  day and narrow pivot range 0.3 to 1.7. The published "narrow range before a trend day" claim does not show in NQ's
  follow-through here, as with the VIX scan.
- The stretched z-score states had too few days per fold to be read (no check cells).

Taught us: the six indicators' day states do not change NQ's follow-through; the one thing that held up is a small
pre-market drift the morning after an upside band break. Next adapts: register that single cell as one counted rule
(batch 206, "found by scan") and send it to forward paper, as the scan's rule says; nothing else from this scan.

## Batch 206: long NQ 07:00 to 07:29 after an upside band break the session before (registered Dec 13 2026, 2:00 PM ET)

One counted trial (ledger 599 to 600), script scripts/fut_yday_band_batch206.py: fut_yday_band_0700 = if the previous
session's morning closed a 15-minute bar above the Sequencing band (batch 202's signal, no CPR filter), buy NQ at the
07:00 ET open and sell at the 07:29 close; no stop; 4x notional; 1 point a side. Label "found by scan": the scan read
the whole 2020 to Mar 2026 sample, so this batch's score is NOT new evidence; it measures the cell as a tradable
book after costs. Free report: the mirror short.

Written first, how it will be read:
- The scan's check moves average about +4.2 bps a trade before costs. Two points a round trip is about 1.3 bps at an
  average NQ of 15,000, so about +3 bps net is expected, about 65 trades a year. Expectation: Sharpe 0.8 to 1.5 on
  about 400 trades, with a small drop (half an hour in the market).
- Under 0.8, or zero at 2x cost = the cell does not survive costs: closed, nothing to paper.
- At 0.8 or more it goes to nightly forward paper as "found by scan" (the scan's rule), and only paper can confirm it.
  It cannot pass at the evidence bar on this sample whatever its numbers, because the sample chose it.

Batch 206 fingerprint: `a39f438dfaf2e099`

### Batch 206 result (runner, Dec 13 2026 1:45 PM ET; ledger 600, row by the runner; bar 3.935)

| book | trades | Sharpe 2020-on (before costs) | %/yr at 4x (SPY 15.6%) | PF monthly (SPY 1.95) | worst drop | win rate | pts/trade net (gross) | alpha t | DSR | 2x / 3x cost | regimes | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_yday_band_0700 | 402 (66/yr) | 1.88 +/- 0.68 (2.58) | 11.9% | 6.97 | -4.4% | 60.7% | +4.99 (+6.99) | 4.24 | 0.999 | 1.14 / 0.37 | robust | kept (found by scan) |

- Above its 0.8 mark and positive at 2x cost, so it goes to nightly forward paper from Dec 14 2026 as written.
- Net of costs by year, trades only (the %/yr above includes the T-bill return on idle cash): +8.0, +10.5, +11.1,
  +7.4, +4.5, +7.5, +3.2 (2026 Q1). Every year positive; 2024 the weakest. Correlation with SPY, NQ and the noise band
  about 0.
- The numbers clear the evidence bar (alpha t 4.24 vs 3.93, DSR 0.999), but the scan chose this cell from 754 on this
  same sample, so they are in-sample by construction. The honest evidence is the scan's forward checks (t 2.5 to 3.1
  in each of four periods) against a null that produces up to one such survivor. Tier shown as kept, label "found by
  scan", not a pass; it misses the goal rule on return (11.9% vs SPY 15.6% at 4x).
- Thin after costs: 5 net points a trade, half gone at 2.3x cost. 07:00 ET is before the cash open; the 1-point-a-side
  cost is the protocol's and was not measured at that hour (untested).
- Mirror (free report): short 07:00 to 07:29 after a downside break, n 401, t 1.92, 52.6% wins. Same direction of
  effect, weaker; not a trial, not traded.

Taught us: the one cell the states scan kept is a small, steady pre-market drift that survives 2x costs in the
sample that found it. Next adapts: no variants (other half hours, sizes, the mirror) until forward paper has a few
months; measure the 07:00 spread from the 1-second or quote data before any talk of real size.
Chart: research/futures/batch206-0700.png (project files).

## Batch 208: three daily stock signals traded as option debit spreads across 57 names (registered Dec 15 2026, 5:45 PM ET)

Asked for by Toluwani on Dec 15 2026: test options across many stocks, not just 2-3 index ETFs, "archive and test
tonight, then continue running testing every day". His words lift the stock-batch pause for options work only. The
borrow-fee restart stays at about Jan 5.

Background: the report-only check scripts/options_feasibility.py showed that same-day at-the-money options on the day
rule's SPY/QQQ legs lose to time value. Profit factor was 0.85 against 1.16 for the UPRO/TQQQ trade, and the spread
was only about 2% of the premium.

Three counted trials (ledger 600 to 603), script scripts/options_wide_batch208.py, run on the 57 names that the
nightly archive now holds (options_chains.WIDE):
- **opt_brk20_spread:** a 20-day breakout or breakdown, filtered by the 50-day average, held 10 sessions.
- **opt_rsi2_spread:** Connors RSI(2) below 5 above the 200-day average (buy), or above 95 below it (sell), held 5
  sessions.
- **opt_xsmom_spread:** each Friday, buy the 5 names with the best 20-day return relative to SPY and sell the worst 5,
  held 5 sessions.

Every trade is a monthly debit spread at least 25 days out. It buys the at-the-money option and sells the strike about
5% further out. Positions exit at +50% or -50% of cost on a session close, otherwise at the end of the hold.

Prices are Alpaca daily option VWAPs of trade prints, not quotes. Each leg pays half its name's archive spread on entry
and exit, with a 2x stress run too. The book puts 1% of capital into each trade's cost.

Written first, how it will be read:
- Option history starts Feb 2024, so about 2.8 years of data. Nothing can clear the evidence bar on that, so the best
  verdict is "promising (options)".
- **The mark:** per-trade PF at least 1.3 at 1x spread and at least 1.0 at 2x; mean trade t of 2.0 or more; book
  Sharpe above SPY's on the same days; and per-trade PF above the same signal's stock trades.
- **Expected:** brk20 and xsmom near zero, the rsi2 buy side positive, and the sell sides negative.
- A signal that meets the mark goes to the nightly forward options log, never to money.
- The archive has only one day of spreads when this runs (Dec 15). Any name that was not measured pays the median,
  labelled ASSUMED.

Batch 208 fingerprint: `f7e812fb1f8aba82`

### Batch 208 result (runner, Dec 15 2026 6:25 PM ET; ledger 603, row by the runner)

56 names priced (SMH had no stock price). 4,259 signals; 82-86% found option prints. The median half-spread was 7.2% of
mid, from the only archive snapshot (Dec 15, taken after hours on the free indicative feed).

| signal | spread trades | PF 1x / 2x spread | avg trade | t | stock trade PF (same signals) | single ATM option PF | book Sharpe / worst drop | tier |
|---|---|---|---|---|---|---|---|---|
| opt_brk20_spread | 1,966 | 0.13 / 0.03 | -41.6% | -30.5 | 0.91 | 0.58 | -15.0 / -100% | fails |
| opt_rsi2_spread | 781 | 0.06 / 0.02 | -41.6% | -32.8 | 1.30 (t 2.47) | 0.51 | -11.3 / -96% | fails |
| opt_xsmom_spread | 801 | 0.07 / 0.01 | -44.0% | -32.9 | 0.95 | 0.55 | -10.5 / -97% | fails |

- All three fail. Every year (2024, 2025, 2026) and both sides lose. SPY's Sharpe on the same days was 0.91.
- **Monthly multiple** (his options goals: main 1.5x, stretch 2x): far below 1x for all three. No flags.
- **Auto-keep rule** (docs/lessons-options.md): none qualifies. Every one fails PF >= 1.10 and the -30% drop limit.
- **Drop-zone before/after** (his -25% to -30% ask, not adopted): no change, since all three are below -95%.
- **The cost assumption drives most of it.** A spread pays four half-spreads in and out: at 7% each, that's roughly
  30% of the debit. The single after-hours snapshot probably overstates real in-session spreads. A report-only re-price
  (`costs` step; same trades, verdict unchanged) runs once in-session snapshots exist.
- The stock trade on RSI(2) works (PF 1.30, t 2.47 on the priced events, 1.33 on all). The same signal as a spread
  turns it into a heavy loss.

Taught us: on the free data, buying spreads costs more in bid-ask than these daily signals earn. Next adapts: measure
in-session spreads first (3:50 PM archive from Dec 16), re-price this batch's trades as a report, then test premium
selling (credit spreads) on the RSI(2) names, where the stock trade has an edge.

## Paper record: weekly and monthly stock picks came out one session late (fixed Dec 23 2026; 0 trials)

resid_rev_weekly_x and resid_mom_monthly_x (and their _clean twins) are scored as rule-written: picks set on the period's
last close, traded at the next close. The nightly run never counted the newest bar as a period end, so the decision log
showed the new picks one session after that trade. Rebuilt from the order log for the clean reversal, Dec 1 to 22, before
costs: +6.0% traded at Monday's close (as scored), -1.1% a session later (as logged). paper_track.v6_books now takes the
exchange calendar's next session, so the picks are logged on the night they are set. Rules and scored returns are
unchanged (tested on made-up prices; first server run Dec 24). The late decision rows before that stay as logged.

## Batch 210 registration (Dec 23 2026; stocks; four versions of the weekly reversal; 4 trials, ledger 612 -> 616)

Toluwani's yes on the card (Dec 23 2026, "Yes, fix it and queue the tests"). scripts/reversal_batch210.py; the rules, the
costs and the expectations are in its docstring, written before any run. HELD: stock batches are paused until about
Jan 5 2027, and the borrow-fee test goes first. It is not in docs/batch_queue.json yet, because a held entry stops every
batch behind it and the Lab's builds; until then docs/batch_design.json shows it as waiting. If the ledger count has moved
by then, only the count and this fingerprint change. All three are variants of published ideas: a pass asks before paper.

Amended Dec 23 2026, 9:12 PM ET (his yes on the live entry card, "Yes, all three"; nothing had run): a fourth trial,
rev_open, trades the base's picks at the next session's open instead of its close. It is HINDSIGHT: the live entry report
below read 0.43 at the next open against 0.22 at the next close on the old pool at flat 5 bps. The open is charged twice
each stock's own half-spread, an assumption, because quotes at the open are not in data; references at 1x and 3x, no
trial. Expectation, written first: 0.3 to 0.5 at flat 5 bps and below the base at twice its own spread. 4 trials,
ledger 603 -> 607. First fingerprint: afc4583ca031f2af.

Registered again Dec 23 2026, about 9:25 PM ET (nothing had run): Toluwani's ask for new batches (9:09 PM ET) restarted
stock testing, so this queues behind batches 212-220. Changed: the count (612 -> 616), the price store (round212's, no
fetch of its own), the -35% drop limit, and a break-even borrow fee set against today's fees. The four rules are
unchanged. Second fingerprint: 0fbbb9ff790028e6.

Batch 210 fingerprint: `8bba235051201cf6`

### Batch 210 result (runner, Dec 23 2026 9:40 PM ET; ledger 616; log on runner-results)

All four are below, at every cost level. Sharpe since 2020 (SPY 0.63), rebuilt base matches its stored series (corr 1.0):

| book | flat 5 bps a side | own estimated spread (the grade) | worst drop since 2020, flat | tier |
|---|---|---|---|---|
| base (reference) | 0.22 | -1.66 | -44% | below |
| rev_noearn | 0.23 | -1.57 | -54% | below |
| rev_neutral | -0.01 | -2.32 | -45% | below |
| rev_2wk | -0.05 | -1.34 | -37% | below |
| rev_open (hindsight) | 0.10 | -3.28 (open at 2x) | -49% | below |

- **Real costs:** none holds. Break-even borrow fee 0% at own spreads; today's IBKR fee on these names is 0.33% median, 1.12%
  mean, so spreads decide it, not borrow. Full-period excess return is gone at about 1.5x the flat cost for the base (some
  7.5 bps a side) and 1.7x for rev_noearn (8.5 bps).
- **The own-spread column is too harsh here, by an unknown amount.** The median estimate is 2 bps a side (the floor), but the
  results imply a mean near 36 bps. On made-up liquid stocks with a true half-spread of 1 bp and 2-3% daily moves, the
  21-day Abdi-Ranaldo estimate averages 22-34 bps, because negative estimates are cut at zero and positive noise is kept.
  So the verdict rests on the flat 5 bps column, where all four also fail. The same bias touches every batch graded with
  round212.half_frame on heavily traded names. No grading rule is changed here.
- **Against the expectations:** worse. Flat reads were expected at 0.4-0.9 (0.3-0.5 for rev_open). The base's 0.55 since 2020
  (to June 2025, batch 21) is 0.22 with bars to Nov 2026. The next-open gain seen on the old pool did not repeat.
- The rule is closed: no more weekly-reversal trials. The paper book keeps running as a record only.

## Trade score report registration (Dec 23 2026; REPORT ONLY, 0 trials; Toluwani's ask)

His words: score the books "based on trade and not on the day", and "how can we be sure that these [costs] are accurate".
scripts/trade_score_report.py ranks each paper trade of six filing shorts against that book's back-test trades at the same
ages, then compares paper's return per position-day with back-test windows of the same length (trades overlap, so counting
each as independent would overstate the evidence). It measures the quoted half-spread at every paper order's close and the
borrow fee and easy-to-borrow flag on the days held, beside the assumed 10 bps a side and 5% a year, and checks the
Abdi-Ranaldo estimate against real quotes. Day-trade ETF fills are checked against the quote at that second. No rule, tier
or book changes, and nothing is retuned from paper.
Expectation, written before the run: mean rank 0.40 to 0.50; no book outside its back-test windows; quoted half-spreads
several times the assumed 10 bps; ETF fills within 2 bps of the quote.

Trade score report fingerprint: `6c5358087b1fc86d`

## Live entry report registration (Dec 23 2026; REPORT ONLY, 0 trials; Toluwani's ask)

His words: the tests "should just feel like a fully sped up version of the day where it would still make its decisions the
way it would but under a live like simulation", and "find or retest some strategies with better live data entries".
scripts/live_entry_report.py does four things, none of which changes a rule, a tier or a book:
- replay: the live watcher itself (abg/research_bot/noise_live.py, the code cron runs every minute) is fed stored 1-minute
  bars one minute at a time from Sept 1 to Dec 23 2026, seeing only bars that had finished, filled at the first price of
  the next minute (and one minute later). Its trades are set beside the nightly paper score and the live signal log.
- day: the three day books with every fill 0 to 25 minutes after the half-hour check, 2020 to Nov 2026.
- futures: four morning NQ rules with the entry 0 to 5 minutes late, and the price move in the first 60 seconds.
- daily: three filing shorts and two ETF books traded whole sessions late; the two stock-pool books at the same close,
  next open, next close (as scored), the open after and the close after.
Reading rule, written first: an edge is "robust to entry" if its since-2020 Sharpe at the slowest realistic fill (2 minutes
for day and futures rules, the next session for daily books) keeps at least 70% of its zero-delay value and stays above
zero. Every window here has been read before; a version picked from these tables is hindsight and needs its own batch.
Expectation, written before the run: the replay matches the back-test engine to within 1 bp a day outside half days; day
books lose under a fifth of their Sharpe at 2 minutes; futures entries lose 1 to 3 points a trade per minute; filing
shorts lose little from one session; the weekly reversal is far better at the next open than at the next close.
Found while building it (fixed in the same commit, tests added): on a half day the live watcher kept checking after the
1:00 PM close and logged entries nobody could trade, and on the sessions after a half day it took its prior close and its
size from the last full session, not from the half day as the tested rule does.

First run (Dec 23 2026, 7:22 PM ET, fingerprint 5be425e1b9976cad) stopped in the daily part on a wrong borrow setting after
the replay, day and futures parts had printed. Registered again with that fixed and one change: the replay now reads
unadjusted minute prices, as the live feed does (a dividend on Dec 23 had shifted every earlier adjusted price, which made
live entries look about 0.3% worse than they were). 0 trials either way.

Live entry report fingerprint: `e2bf114310bd57d3`

### Trade score report result (runner, Dec 23 2026 7:22 PM ET; report only, 0 trials; ledger 603 unchanged)

Paper Dec 8 to 23 (11 sessions in the decision files). Returns are hedged and before costs.

| book | paper trades (closed) | average trade | back-test, same ages | mean rank | z vs back-test windows | months to tell the edge from zero |
|---|---|---|---|---|---|---|
| hungry_union20_short | 17 (12) | -0.72% | +1.64% | 0.47 | -0.56 | 13 |
| hungry_union20_short_smallaud | 10 (7) | -1.57% | +2.66% | 0.45 | -0.59 | 13 |
| formd20_short | 15 (10) | -0.52% | +1.39% | 0.49 | -0.39 | 25 |
| late_filer20_short | 19 (17) | -0.88% | +0.56% | 0.43 | -0.49 | 32 |
| unreg_sale20_short | 68 (31) | +2.75% | +1.19% | 0.51 | +0.41 | 16 |
| dilution20_short | 166 (86) | +2.22% | +0.52% | 0.54 | +0.52 | 21 |

| book | quoted half-spread, median / size-weighted (assumed 10 bps) | borrow fee a year, median / mean (assumed 5%) | easy to borrow | break-even fee at the quoted spread | net a trade, assumed -> measured |
|---|---|---|---|---|---|
| hungry_union20_short | 39 / 86 bps | 9.4% / 174% | 35% | 51% | +5.1% -> -9.8% |
| hungry_union20_short_smallaud | 97 / 128 bps | 89% / 286% | 11% | 93% | +9.4% -> -15.3% |
| formd20_short | 10 / 67 bps | 0.8% / 131% | 52% | 47% | +4.5% -> -6.7% |
| late_filer20_short | 25 / 36 bps | 1.3% / 73% | 63% | 27% | +2.2% -> -3.7% |
| unreg_sale20_short | 9 / 34 bps | 0.5% / 43% | 65% | 34% | +2.8% -> -0.8% |
| dilution20_short | 5 / 19 bps | 0.4% / 25% | 79% | 14% | +0.9% -> -0.9% |

What it says: trade by trade, no book differs from its back-test (z within 0.6), and 63 sessions will not settle any of
these edges. Spreads are not the main problem: at the quoted spread and a 5% fee all six stay positive. The mean borrow fee
exceeds every break-even fee, driven by a minority of names (medians are far lower). Limits: this month's fees on this
month's names are charged to every back-test trade since the start; 12 archive days; fees are averaged a name-day each, not
by size; few hungry and Form D orders (9 to 18). The expectation written before the run held for books inside their windows,
and failed on ranks (0.43 to 0.54) and on day fills.
The Abdi-Ranaldo estimate is a poor stand-in for real quotes: mean 69 against 18 bps, median 15 against 5, rank
correlation 0.12 (1,033 pairs). The Dec 8 grading rule rests on it; changing that needs a before/after and Toluwani's yes.
Day-trade ETFs: the quote at the logged second was worse than the logged price by 2.5 (SOXL), 3.8 (TQQQ), 10.4 (TECL) and
15.1 bps (UPRO) on average over 7 to 22 fills, against about 1 to 2.5 bps charged. This mixes delay with spread and is noisy.

## Drop limit report: -25% and -35% before/after (report only, 0 trials)
Toluwani's yes to the forecaster plan (Dec 23 2026): regrade the existing books with the drop limit at -25% and at -35%
instead of -20%, show which change tier and the return, typical drop and bootstrap drop at the size each limit allows;
he decides the rule after seeing it. No rule changes from this report. scripts/drop_limit_report.py re-derives every
stored result's pass (batch json with tier_v33) at -20% (today), -25% and -35%, moving every drop guard together (2020-on
worst drop, 2008/2020/2022 crash windows, bootstrap median >= L, bootstrap worst 5% >= L - 10 points; results stored
before the bootstrap rule are graded on historical drops). Every other mark unchanged. For each result that passes at
some limit, its stored 2020-on daily series is scaled on excess return (k from 0.25 to 6 by 0.25) and the largest k inside
each limit's drop marks is reported with return a year, average and median month, Sharpe and the three drops (same 500
bootstrap draws for every k). Leverage financing above the T-bill and extra borrow are not modelled (upper bound).
Expectations, written first: -25% adds the soft-drop books (about 8, mostly hindsight mixes and hedged short size-ups) as
full passes; -35% adds a few more, chiefly 2x-3x variants; allowed size roughly 1.2-1.4x at -25% and 1.7-2x at -35% for
the clean anchors, with return a year rising about in proportion and Sharpe unchanged.

Drop limit fingerprint: `8e3509b3e2eddb38`

## Filing shorts at real costs, and easy-to-borrow copies (Dec 23 2026; Toluwani's yes on the card; 0 trials, no back-test)

scripts/short_real_costs.py runs at the end of the nightly paper run. For the eleven 1x filing shorts it replays the logged
weights at the assumed costs (10 bps a side, 5% a year), at real ones (quoted half-spread at each order's close, IBKR fee
that day), and in a copy that shorts only stocks Alpaca listed easy to borrow on the evening before the trade. Skipped
weight stays in cash; an open position is kept until the book closes it. Rules fixed before any result was seen on these
copies. Their forward record starts Dec 24 2026; Dec 8 to 23 is rebuilt and does not count. No grade, score or book changes.
Expectation, written first: real costs take more from the hungry and Form D books than from the dilution book, and the
copies keep well under half of the small-auditor book's positions. A copy needs its own test before any claim of an edge.

## Fast sleeve forward paper test: sizing by risk per trade (registered before any result, 0 trials, untested)
Toluwani's yes (Dec 23 2026, as tests only). Three things ship together and none changes a pass rule, a tier or any size
in an existing book:
1. Paper tab, "Fast books, scored by the trade": trades, average R, winners, longest losing run, t and trades still
   needed for a t of 2, for books that open and close inside a session. 1R is the posted stop (signal books), the rule's
   exit level at entry as the live watcher logs it (day rules) or, for futures rules with no stop, the average losing day
   of the book's own 2020-on back-test. Display only.
2. Signal books: each signal inside the dates of his own fill log is marked took (a fill on the same side within 6
   minutes) or skipped, and the two groups are scored apart by the same replay rule. Report only.
3. Book `fast_sleeve_r05` (scripts/paper_fast_sleeve.py), from the Dec 24 2026 session: NQ 10:30 follow
   (fut_first60_follow), the Day desk's long rule (noise_lev_long, watcher's logged R) and the bot's validated signals
   (tb_validated, replay R), each trade risking 0.5% of the account; a day's return is 0.005 x the sum of its R. The NQ
   unit is frozen on the first run. Paper only, nothing sent to a broker.

Why it is not a back-test: the three parts were chosen with hindsight, the day rule failed its sealed exam (Dec 12), and
the signal source has no clean history. So there is no trial and no ledger row; it measures one question forward: does
sizing by the trade, at this pace, earn per trade what the fill log suggested (+0.28R on 54 trades, noisy).

Reading, written first: looked at once, when the sleeve has 100 trades (about four to five months at the pace expected).
Average at least +0.10R, t at least 2 and worst drop no deeper than -10% earns a before/after back-test of a sizing
rule put to Toluwani. Anything less closes the idea. It is never a pass by itself, and no size is raised from it.
Expectation: the average lands between 0 and +0.15R and 100 trades will not reach t of 2.

### Drop limit report result (runner, Dec 23 2026 7:45 PM ET; report only, 0 trials; chart drop-limit-report.png in project files)
564 stored results. Passes at the stored size: 126 at -20% (23 clean: no hindsight/variant/reference tag), 155 at -25%
(30 clean), 167 at -35% (32 clean). New clean passes at -25%: the hedged hungry-union size-ups (b100 x15_bfit, b110
x2_efit, b92 x15 and the like); at -35%: b104 x2_dfit and b142 unreg_smallaud20_short. Size each limit allows, relative to
the stored book: about 1.25x at -25% and 1.75x at -35% for the hedged anchors (the 1x small-auditor book: 2.25x / 2.75x /
3.75x). Example, b110 hungry_union20_short_x15_efit: 46.6% / 59.4% / 87.0% a year, median month 3.0% / 3.7% / 4.7%,
bootstrap median drop -16.9% / -20.8% / -28.4%, worst 5% -24.7% / -30.4% / -40.7%. Sharpe does not move with size. Against
the expectations: sizes as expected; more new passes than the ~8 guessed (29 of all tags, 7 clean), nearly all the same
hungry-union short family at a bigger size, so no new independent edge. Upper bound: flat 10 bp costs (per-stock spreads
cut these books' Sharpe by about a third, Dec 8 borrow report), no financing spread. No rule changed; his call.

### Protocol change: drop limit -35% (Toluwani's card, Dec 23 2026 8:07 PM ET)
After the drop limit report above, he chose "Move to -35%" on the card (my recommendation was to keep -20% until the
easy-to-borrow paper copies show the shorts make money at real costs: real borrow fees of 25-286% a year and spreads of
0.19-1.28% a trade were found the same evening). From now on the scorer (scripts/laptop_batch19.py) grades every drop
guard at -35%: the 2020-on worst drop in the PF rule, the 2008/2020/2022 crash windows, and the bootstrap median; the
bootstrap worst 5% at -45%. The soft band moves with it (-40% / -40% / -50%). The Lab's default drop goal is -35%.
Unchanged: Sharpe 1.2, significance bar, DSR, PF rule, regime and cost-stress rules, the live brake (half size at -15%
from peak), and no real money for a soft-drop book until paper confirms. Old grades and registered exam scripts keep
their stored marks; nothing on paper is resized by this. Every new result also says whether it holds at real costs.

## Live entry report result (Dec 23 2026, 8:35 PM ET; report only, 0 trials, ledger stays 603)

Sharpe since 2020 unless said. Day books 2020 to Nov 2026 (so below their registered values, which stop before the failed
exam window); futures 2020 to Mar 2026 at 1 point a side; daily books at their registered flat costs.

| Part | Finding |
|---|---|
| Replay vs the back-test engine (80 sessions, Sept 1 to Dec 23) | the long-and-short and four-ETF books match on every day; the long-only book is within 0.035% on its worst day |
| Replay vs the nightly paper score (17 sessions) | the same after the T-bill line the nightly score adds (2.19% vs 2.48% on DAY-LS) |
| Replay vs the live signal log | live acts 7 seconds after the check. Entries in both: 11 of 12 (long), 13 of 14 (long and short), 21 of 26 (four ETFs); the misses are on Dec 11, 14 and 22. Live logged prices 12 to 15 bps better than the next minute's first SIP price (median, n 11 to 21) |
| Day books, fill late by 0 / 1 / 2 / 3 / 5 / 10 / 15 / 25 min | long 1.16 / 1.04 / 0.96 / 0.88 / 0.95 / 1.13 / 1.10 / 0.64; long and short 1.21 / 1.14 / 1.02 / 0.90 / 1.02 / 1.18 / 1.20 / 0.76; four ETFs 1.26 / 1.19 / 1.13 / 1.00 / 1.10 / 1.21 / 1.21 / 0.91 |
| Futures, entry late by 0 / 1 / 2 / 3 / 5 min | 10:30 follow 0.87 / 0.82 / 0.71 / 0.68 / 0.63; 09:45 follow 0.65 / 0.68 / 0.74 / 0.75 / 0.55; band break (CPR) 0.79 / 0.75 / 0.65 / 0.37 / 0.52; 07:00 scan book 1.80 / 1.54 / 1.29 / 0.97 / 0.61 |
| Futures, first seconds | the follow rules give up about 0.9 points in the first second and nothing more by 60 seconds; the band break 2.2 points in the first second (n 424) |
| Filing shorts, 0 / 1 / 2 / 3 / 5 sessions late | hungry union 1.79 / 1.70 / 1.71 / 1.72 / 1.60; small-auditor union 1.84 / 1.74 / 1.74 / 1.59 / 1.56; Form D 1.52 / 1.28 / 1.37 / 1.39 / 1.41 |
| ETF books, 0 / 1 / 2 sessions late | tlt_month_end 0.36 / 0.33 / 0.32; rebal_flow_ls 0.64 / 0.10 / -0.31 |
| Weekly reversal (old pool, flat 5 bps) | same close 0.24, next open 0.43, next close (as scored) 0.22, open after 0.13, close after -0.18. Opens missing for 16% of name-days (counted as no overnight move) |
| Monthly momentum | 0.62 / 0.62 / 0.56 / 0.55 / 0.55: timing does not matter |
| EDGAR list freshness | read at 7:35 PM ET on Dec 23, the full index ended at Dec 22 |

By the reading rule: robust to entry = the three day books (83 to 90% kept at 2 minutes), the 10:30 and 09:45 follows, the band
break (82%, but 47% at 3 minutes), the filing shorts (84 to 95% one session late), tlt_month_end and momentum. The 07:00
scan book keeps 72% at 2 minutes and a third at 5: it only exists with a fast fill. rebal_flow_ls and the weekly reversal
are not robust: a session late removes them.

Taught us: (1) the live day code makes the tested decisions; what differs live is the feed (IEX bars against SIP: about one
entry in ten lands on another check or is missed) and the logged price (the latest IEX print, which reads better than
the next SIP price, so the live log flatters fills by roughly 10 to 15 bps on 3x ETFs; n is small). (2) The day edge is
not a race: a fill 10 to 15 minutes late scores like an instant one, and the dip at 3 minutes is unexplained. (3) The
nightly paper run reads a filing list that ends the business day before, so the decision log enters filing shorts one
session after the scored record; that costs 5 to 16% of the Sharpe, and it is why past days get rewritten. (4) The weekly
reversal earns in the first overnight after the picks: next open beats next close two to one, at costs not yet measured
at the open. Next adapts: nothing is picked from these tables without a registered batch; the next-open reversal is a
hindsight variant for batch 210's restart, and the filing-list timing is a plumbing fix that needs Toluwani's yes.

## Dec 24 round: batches 212-220, five new families graded at real costs (registered first; 9 trials, 603 -> 612)
Toluwani, Dec 23 9:09 PM ET: "run about five new batches now looking for new strategies also looking across things we may
have already looked at under these new rules". This restarts new stock batches early (the Jan 5 pause is lifted by his
ask). Aim (his yes to the forecaster plan): new families with low correlation to the hungry-union shorts.
Shared rules (scripts/round212.py, fixed before any result): graded on each event's own Abdi-Ranaldo half-spread (the
Dec 8 rule, applied to long books too) from a raw Alpaca OHLC fetch of the pool; shorts at 5% borrow plus their
break-even fee and today's IBKR fee (mean and median) for their names, so each result says whether it holds at today's
fees; the flat 10 bp book beside; drop limit -35%; daily correlation with hungry_union20_short reported (aim |corr| <= 0.3).
Literature labels are in each script's header. Expectations are written in each script before the run; in short, most
likely nothing passes (several are published rules that faded), and the round is mainly a search for low correlation.
- Batch 212 (2 trials, 603 -> 605): auditor_upgrade20_long, auditor_downgrade20_short (Form AP small <-> big firm switch).
- Batch 214 (2 trials, 605 -> 607): onmom_long21, onmom_ls21 (overnight-return momentum, monthly; published).
- Batch 216 (1 trial, 607 -> 608): liqshock20_long (spread jumps 3x while the price falls 10%; liquidity provision).
- Batch 218 (2 trials, 608 -> 610): squeeze_up20_long, squeeze_down20_short (Bollinger squeeze breakouts; his Dec 11 ask).
- Batch 220 (2 trials, 610 -> 612): round_hold10_long, round_break10_short (round-number levels on raw prices; Osler).
Regrade of earlier results under the new rules: the drop limit report above already regraded all 564 stored results at
-35%; the only new passes are size-ups of the hungry short family, which lose money per trade at today's real fees
(trade score report). No new run needed for that part.

Batch 212 fingerprint: `5325e339f398e31c`
Batch 214 fingerprint: `4597db8672e318dd`
Batch 216 fingerprint: `28871caadb35d385`
Batch 218 fingerprint: `134eb0b19a619948`
Batch 220 fingerprint: `72c9355b2173bdb1`

### Live entry follow-ups (Dec 23 2026, 9:12 PM ET; his card answer "Yes, all three"; no rule change, 0 trials run)

1. Filing shorts. The tested rule trades a filing dated d at the close of the next session. The 5:15 PM run could not see
   d's filings (the SEC's full index runs through the previous business day, and each day's own list is out from about
   10 PM ET), so its logged decision was one session late. paper_track.edgar_index now adds the SEC daily lists after the
   full index's last date, and the overnight --futures pass (2:30 AM ET) runs the stock books once more with them.
   paper_orders.append_log revises a stock-list decision whose number of names or gross changed, before its trade close
   only: a chained void line, then the new line. Scores do not change (an event enters the score a session after its
   filing either way). Not checked on the server yet; the log line `edgar_index` names the daily lists it added.
   Limit: the 5:15 PM Discord post of blend_v25a, when that channel is on, still shows the list before the revision.
2. Weekly reversal at the next open: rev_open, a fourth trial of batch 210 (registration amended above). Held to Jan 5.
3. Nightly replay check: scripts/replay_check.py feeds the day's minutes through the live day watcher after the close
   and sets its entries beside the live log; one line on the Paper tab. Report only, nothing scored.

### Dec 24 round result (runner, Dec 23 2026 9:30-9:39 PM ET; ledger 612; chart dec24-round-212-220.png in project files)
Raw OHLC fetched for 4,997 pool names (0 failed batches). All nine books are below, at real costs and at the old flat
costs. Sharpe since 2020, real / flat, then the correlation with hungry_union20_short:
- 212 auditor_upgrade20_long -1.52 / -1.07 (1,891 switches, alpha t -4.37), corr -0.10; auditor_downgrade20_short -0.67 /
  -0.34, corr +0.14, break-even borrow fee 0% vs today's mean 12.4%: does not hold.
- 214 onmom_long21 -0.09 / +0.05, corr -0.40; onmom_ls21 -0.31 / -0.10, corr -0.18 (published effect gone since 2016).
- 216 liqshock20_long -2.15 / -0.55 (42,720 events; median real half-spread 72 bps a side), corr -0.44.
- 218 squeeze_up20_long -1.30 / -0.48, corr -0.29; squeeze_down20_short -1.56 / -0.70, corr +0.33.
- 220 round_hold10_long -2.19 / -0.81 (alpha t -8.16), corr -0.42; round_break10_short -1.42 / -0.31, corr +0.03.
Against the expectations: worse than guessed for every book (guesses were -0.3 to +0.9). What it taught: (1) at real
per-stock spreads, any rule that trades thousands of small names loses 0.4-1.6 Sharpe to costs; new families must trade
rarely or in cheap names. (2) Several books have strongly negative signs (upgrade long t -4.4, round-level long t -8.2):
buying an auditor upgrade or a round-number touch has lost money. Flipping them now would be hindsight: a new trial with
the sign chosen after seeing it, and only on a fresh test window. (3) Low correlation is easy to find (five books at
-0.3 to -0.44); positive edge with low correlation is the hard part.

## Dec 24 second round registration: batches 222-240 (liquid names and ETFs; 13 trials, ledger 616 -> 629)

Toluwani, Dec 23 10:12 PM ET: "try 10 more batches searching for new insights, trends that not many notice that still hold
up, and this large cheap to trade stocks as well as stocks and etfs across the market". The first round's lesson was that
real spreads sink any rule trading thousands of small names, so this round trades only the 500 most traded pool names
(re-picked each month end, close >= $5; batch 214's top 1,000 had a median real half-spread of 2 bps a side) and ETFs of
the batch 3 set. All rules, sizes and grading are in scripts/liquid_round222.py, fixed before any number is read:
50 names a side for 21 sessions, SPY hedged, decided on the close after the signal date, graded at per-event real
spreads and 5% borrow, drop limit -35%, correlation with the hungry union reported. Long-short books also report (as a
reference, not the grade) their break-even borrow fee and their Sharpe at today's median IBKR fee, because 5% overstates
what large names cost to borrow. Every signal is a PUBLISHED, lesser-traded effect, labelled so; a pass is a replication on
years after the paper, not a discovery. Checked against earlier batches: batch 166 already scanned volume-spike and
52-week-high EVENT patterns on the whole pool (nothing), so the high-volume idea was dropped for the tug-of-war signal and
batch 230 is a monthly cross-section among liquid names, not that event. Weekly reversal is left to its own thread.

- **Batch 222** (same-calendar-month seasonality; published (Heston and Sadka 2008); ledger 616 -> 618): rank by the stock's mean return in the coming calendar month over up to 10 past years (3 needed). Books: `season_long` (long), `season_ls` (ls). Expectation, written first: Sharpe 0.2-0.7; corr with union near 0.
- **Batch 224** (frog-in-the-pan momentum; published (Da, Gurun and Warachka 2014); ledger 618 -> 619): of the top fifth by 12-1 month return, the 50 whose gains came most smoothly (information discreteness). Books: `frog_long` (long). Expectation, written first: Sharpe 0.2-0.6; corr with union -0.2 to 0.
- **Batch 226** (overnight-vs-daytime tug of war; published (Akbas, Boehmer, Jiang and Koch 2022); ledger 619 -> 620): share of the past 21 sessions with an up overnight gap then a down day, minus its own prior-year share: the 50 highest. Books: `tugwar_long` (long). Expectation, written first: Sharpe 0-0.5; the least-known signal of the round, so the widest guess.
- **Batch 228** (lottery (MAX) stocks among large caps; published (Bali, Cakici and Whitelaw 2011); ledger 620 -> 622): rank by the largest one-day return of the past 21 sessions: long the 50 lowest, short the 50 highest. Books: `max_ls` (ls), `max_high_short` (short). Expectation, written first: Sharpe 0-0.5; short leg corr with union +0.1 to +0.3.
- **Batch 230** (52-week-high closeness; published (George and Hwang 2004); ledger 622 -> 623): the 50 names whose close is nearest their 252-session high. Books: `near_high_long` (long). Expectation, written first: Sharpe 0.1-0.5.
- **Batch 232** (within-industry laggards; published (Hameed and Mian 2015, industry-relative reversal); ledger 623 -> 624): in SIC-2 industries with 6+ universe names whose peers rose over 21 sessions, the 50 furthest behind their peers. Books: `ind_laggard_long` (long). Expectation, written first: Sharpe 0.2-0.6.
- **Batch 234** (residual momentum; published (Blitz, Huij and Martens 2011); ledger 624 -> 626): 12-1 month sum of returns net of SPY beta (252-session beta), divided by their volatility. Books: `resid_mom_long` (long), `resid_mom_ls` (ls). Expectation, written first: Sharpe 0.2-0.7 (ls), lower long.
- **Batch 236** (the US market leads other countries (ETF); published (Rapach, Strauss and Zhou 2013), our rule; ledger 626 -> 627): when SPY beat the equal-weight basket of 18 country funds over the past 21 sessions, long the basket and short SPY; else T-bills. Books: `us_lead_countries` (etf). Expectation, written first: Sharpe -0.2 to 0.4; corr with union near 0.
- **Batch 238** (cyclical vs defensive sectors lead the market (ETF); published idea (industries lead the market, Hong, Torous and Valkanov 2007), our rule; ledger 627 -> 628): hold SPY when XLY, XLK, XLI (mean) beat XLU, XLP (mean) over the past 20 sessions, else T-bills. Books: `cyc_def_spy` (etf). Expectation, written first: Sharpe 0.4-0.8.
- **Batch 240** (quarter-end losers rebound (window dressing); published (Lakonishok et al. 1991; Ng and Wang 2004); ledger 628 -> 629): on the third-last session of each quarter, the 50 worst 63-session performers; held 8 sessions. Books: `qend_loser_long` (long). Expectation, written first: Sharpe 0-0.5 (4 entries a year).

Overall expectation, written first: published price signals among large names have mostly faded; I expect 0 or 1 of the 13
books to reach "close to goal" (0.8) and none to pass at 1.2. The most likely survivors are the two SPY timing books
(they sit in T-bills part of the time, which helps the drop marks but rarely beats SPY's return) and residual momentum.
Limits: prices from 2016 only, so seasonality has 3-10 past years per name; SIC-2 industries are coarse; the tug-of-war
rule is our reading of the paper's abstract-level definition (untested against the authors' series).

Batch 222 fingerprint: `89c6ea4ae603179d`
Batch 224 fingerprint: `f600e038a52f5d41`
Batch 226 fingerprint: `eeb5753ea4574e44`
Batch 228 fingerprint: `2fe794ec7ebc800e`
Batch 230 fingerprint: `9104c9ebb988a723`
Batch 232 fingerprint: `594cb7d8ab6da9d0`
Batch 234 fingerprint: `104668db453d952b`
Batch 236 fingerprint: `5fafd43cc5ba0fca`
Batch 238 fingerprint: `59a13d2bf5c3a7ca`
Batch 240 fingerprint: `ee20ed37849ad592`

### Dec 24 second round result (runner, Dec 23 2026 10:27-10:45 PM ET; ledger 629; chart dec24-round-222-240.png in project files)
All 13 books are below. Sharpe since 2020 at real costs / flat costs, 2020-on return a year (SPY 14.3%, Sharpe 0.63), worst
drop, correlation with hungry_union20_short:
- 222 season_long -0.55 / -0.29, -10.5%, -70%, corr -0.34; season_ls -1.65 / -1.17 (alpha t -5.2), corr -0.06; at today's
  median borrow fee (0.32%) the long-short reads -1.44 (reference).
- 224 frog_long -0.10 / +0.04, -1.6%, -46%, corr -0.18.
- 226 tugwar_long -0.35 / -0.05, -2.0%, -44%, corr -0.25.
- 228 max_high_short -0.53 / -0.30, corr +0.43; max_ls -0.74 / -0.52, corr +0.39 (reference at median fee -0.63).
- 230 near_high_long -0.69 / -0.51, -7.6%, -50%, corr +0.02.
- 232 ind_laggard_long -0.92 / -0.60 (alpha t -3.8), -10.2%, -57%, corr -0.34.
- 234 resid_mom_long +0.15 / +0.30, +3.8%, -44%, corr -0.26; resid_mom_ls -0.09 / +0.09, drop -31%, corr -0.05 (reference
  at median fee +0.04; break-even fee 0.2%, today's mean 0.52%: does not hold).
- 236 us_lead_countries -1.03 / -0.76 (alpha t -3.1), corr -0.07.
- 238 cyc_def_spy +0.52 / +0.61, 8.4% a year, drop -18.8%, monthly PF 1.83, corr -0.11: the best of the round, but below
  SPY's own 0.63 and 14.3%. It is SPY held 56% of the time; it gives up return for a smaller drop.
- 240 qend_loser_long -0.23 / +0.01, corr -0.07.
Expectation check: I expected 0 or 1 book near 0.8 and none passing; 0 came near. My "most likely survivors" (the SPY timing
books and residual momentum) were the top three, all far short. What it taught:
(1) Published price signals among the 500 most traded names show nothing after their papers, at flat costs too. The clean
    tests are the long-short books (no SPY-vs-universe tilt): seasonality -1.17, lottery -0.52, residual momentum +0.09 flat.
(2) SPY-hedged long books of liquid names lost 5-10% a year even with no signal value, because SPY (led by a few very
    large stocks since 2020) beat the equal-weight liquid universe. A future long-only test in this universe should be
    measured against the equal-weight universe, or run long-short; that is a design note, not a rule change.
(3) The reversal thread's finding (batch 210) that the Abdi-Ranaldo estimate overstates the mean cost of heavily traded
    names applies here: read the flat column. No book's verdict depends on it: none passes at flat costs either.
(4) Two rounds, 22 books, both universes: price-and-volume signals alone, published or ours, do not carry an edge here.
    The project's edges have all come from information outside prices (SEC filings, auditor data). Next batches should
    go back to non-price data: the borrow-fee archive test (Jan 5) and untested filing fields on liquid names.

## Non-price round (Toluwani, Dec 23 2026 10:49 PM ET: "do all the first 12 in the best order")

After two price-only rounds found nothing (22 books), he asked for every free non-price data type to be tested. Order, by
what is on the server first and how long each download takes: (a) SEC filing events on liquid names (batch 242, data on the
server); (b) FINRA daily short volume, short interest and SEC failed deliveries; (c) insider trades (Form 4 data sets);
(d) earnings-release timing (8-K item 2.02); (e) XBRL financials; (f) Alpaca news headlines; (g) borrow fees on Jan 5 when
four weeks of archive exist; (h) options: the archive starts Dec 15 2026, too short for any test before spring.
Same protocol: registered first, counted, real costs, drop limit -35%, liquid universe where the data allows.

## Batch 242 registration (Dec 24 2026; stocks; SEC filing events on the 1,000 most traded names; 5 trials, ledger 629 -> 634)

The original event lists of batches 22 / 24 / 30 (Form D, 8-K 3.02, shelf takedown, late filer, 13D), unchanged rules
(short 20 sessions, 2% an event, cap 50%; 13D long, cap 100%), kept only when the name was among the 1,000 most traded
pool names at the last month end before the filing. Graded by round212 (real per-event spread, 5% borrow, break-even fee
against today's IBKR fees). Under 200 events used = "not in data", trial counted. Auditor data: a count of small-auditor
events among liquid names is reported, no trial. Expectation, written first: 1-3 books "not in data"; the rest Sharpe -0.3
to 0.5, short books correlated 0.1-0.4 with the hungry union; a pass would surprise me.

Batch 242 fingerprint: `892ba5f1c931cb4f`

## Batch 244 registration (Dec 24 2026; stocks; FINRA daily short volume on liquid names; 2 trials, ledger 634 -> 636)

Item 6 of the non-price round. FINRA Consolidated NMS daily short sale volume files (free, from 2018-08-01; off-exchange
trades only). Score = -(short share of volume over 5 sessions minus the same share over the 60 sessions before). Each
week's last session, among the 500 most traded names: `shortvol_low_long5` longs the 50 with unusually light shorting for
5 sessions; `shortvol_ls5` also shorts the 50 with unusually heavy shorting. "Published" (Diether, Lee, Werner 2009;
Boehmer, Jones, Zhang 2008). Graded by round212; decided on the close after the signal date; the long-short reports its
break-even fee and Sharpe at today's median fee as a reference. Expectation, written first: Sharpe 0-0.6 real, lower at
the flat rule (weekly turnover); correlation with the union near 0; below is the most likely result because the effect
lasts days and our entry is a session late. Short interest (twice a month) is not in this batch: the free files give
no clean history before 2021 without a per-date crawl; it follows only if this batch shows signal.

Batch 244 fingerprint: `943a218f3f7641cf`

### Batch 242 result (runner, Dec 23 2026 ~11:05 PM ET; ledger 634)
The filing edges do not carry over to liquid names. Events among the 1,000 most traded names / all pool events: Form D 191
of 4,366; 8-K 3.02 1,497 of 12,228; shelf takedown 5,823 of 17,434; late filer 151 of 3,648; 13D 701 of 5,400. Sharpe
since 2020, real / flat, correlation with the hungry union:
- liq_formd20_short 0.11 / 0.21, 3.1% a year, drop -3%, corr 0.30: "not in data" (under 200 events used). Break-even
  borrow fee 9.1% against today's mean 1.2% (median 0.33%): it would hold at today's fees, but the edge is tiny.
- liq_unreg20_short -0.09 / 0.14, corr 0.41, below. liq_takedown20_short -0.96 / -0.45 (alpha t -3.3), corr 0.26, below.
- liq_late20_short -0.28 / -0.19, "not in data" (151 events). liq_activist20_long -1.06 / -0.85 (alpha t -3.9), below.
1,333 of the liquid short events carry a small auditor (the <= 100 issuer-client rule), so an auditor split on liquid
names is possible; it would be a hindsight-labelled trial after seeing this, and the base effect it would split is ~0.
Expectation check: I expected 1-3 "not in data" (2) and Sharpe -0.3 to 0.5 for the rest (two were worse). Lesson: the
filing shorts work because small, cash-hungry issuers are slow to be repriced; in names with analysts and cheap borrow the
same filings carry nothing. The edge and the cost problem are the same thing: both come from the names being small.

## Batch 246 registration (Dec 24 2026; stocks; insider open-market purchases, SEC Form 4 data sets; 3 trials, ledger 636 -> 639)

Item 9 of the non-price round. Batch 32 counted Form 4 filings with no direction (dead: mostly option exercises). The SEC's
Insider Transactions Data Sets (free quarterly zips from 2006; 2016q1-2026q3 used) carry transaction codes, so open-market
purchases (code P, acquired) by officers and directors can be isolated. No person's name is read or stored.
`insider_buy60_long`: a filing with purchases worth $25,000+, 30-day dedupe, long 60 sessions, 2% an event, cap 100%, SPY
hedged. `insider_cluster60_long`: three or more different officers or directors buying within 30 days (event on the filing
that makes three, 90-day dedupe). `liq_insider_buy60_long`: the first book on the 1,000 most traded names only. Event date
= filing date; decided on the next session's close; graded by round212 at real spreads. "Published" (Lakonishok and Lee
2001; Jeng, Metrick, Zeckhauser 2003). Expectation, written first: buy book 0.2-0.8 flat, 0.3-0.6 lower at real spreads;
cluster 0.2-0.9 with few events; liquid near 0; correlation with the union -0.1 to -0.4. Most likely "below"; the cluster
book is the best chance of "close to goal". Limit: Q4 2026 filings are not in data (the quarter's file is not posted).

Batch 246 fingerprint: `a1cd7c442bbdc156`

### Batch 244 result (runner, Dec 23 2026 11:08 PM ET; ledger 636)
FINRA files downloaded complete (2,094 sessions from 2018-08-01, 4,993 pool symbols, none missing). Both books below.
- shortvol_low_long5: Sharpe since 2020 -2.18 real / -0.98 flat, -17.7% / -6.7% a year, corr with the union -0.27.
- shortvol_ls5: -4.09 real / -2.10 flat (alpha t -12.2), -18.5% / -7.3% a year, corr -0.06; reference at today's median
  borrow fee (0.32%) -3.67.
Reading: the weekly rule turns the whole book over 52 times a year. At the flat 10 bp rule that alone costs about 10% a
year, so the flat loss of 7% means the signal before costs is roughly flat to slightly positive (my arithmetic from the
turnover, not a measured zero-cost run), far too small to pay for weekly trading. The real-cost column is worse than flat
because the Abdi-Ranaldo estimate overstates the mean spread of heavily traded names (batch 210's finding) and that error
is paid 104 times a year here. Expectation check: I expected 0-0.6 real; it is far worse, from turnover I under-weighed.
Lesson: a signal that lives 1-5 days cannot be traded a session late on a weekly schedule; short volume is useful, if at
all, as a filter on books that already trade, not as its own book.

### Batch 246 result (runner, Dec 23 2026 11:11 PM ET; ledger 639)
All 43 quarterly data sets downloaded (167,150 Form 4 filings with an open-market purchase, 2016-01 to 2026-09). Below.
- insider_buy60_long (15,590 events used): -0.50 real / -0.25 flat, -6.4% / -2.6% a year, drop -48%, corr -0.34.
- insider_cluster60_long (3,110 used): -0.44 / -0.19, -7.2% / -2.6%, corr -0.32.
- liq_insider_buy60_long (4,806 used): -0.35 / -0.13, -2.7% / +0.3%, drop -25%, corr -0.29.
Expectation check: I expected 0.2-0.8 flat for the first two; they came in negative. Caveat that matters: these are long
books of mostly small names hedged with SPY, and since 2020 SPY (led by a few very large stocks) has beaten the average
stock by several percent a year. The second round's lesson (2) said such books should be measured against the average
stock, and this batch did not do that. So "insider buys lose against SPY" is established; "insider buys carry no stock
selection edge" is NOT. The next batch reports, as a 0-trial benchmark fact, how far the equal-weight pool and the
equal-weight 1,000 most traded names trailed SPY since 2020, so the size of that headwind is known before any retest.

## Correction to the non-price round plan (Dec 24 2026, ~11:25 PM ET Dec 23)

The plan above listed FINRA short volume, failed deliveries, XBRL financials, earnings 8-Ks and news as "not downloaded
yet". That was wrong: it came from the Dec 6 data-sources note, written before batches 40-56 ran. What this file shows:
- Failed deliveries: batch 40 (Dec 6), no edge either way. Closed. Not re-run.
- FINRA daily short volume: batches 42 / 47 / 56 (Dec 6-7). The share of volume sold short "says nothing" (closed); the
  dollar-burst short sv_spike20_short is kept at 1.31 (drop -44%, evidence bar not met). Tonight's batch 244 is a weekly
  liquid-name variant of the closed share idea: 2 trials that mostly repeated a known null. Twice-monthly short INTEREST
  is still untested.
- XBRL financials: batch 43 (at filing) and batch 53 (monthly ranks), nothing. Closed.
- Earnings 8-K item 2.02: batches 8 and 13 (S&P core), dead after 2015. Closed.
- News: batch 45 + probe: Alpaca serves this account no stories before April 2026, so news history is "not in data" on
  the free route; the forward archive can be tested from about April 2027. Parked.
- Insider trades: batch 32 (filing counts, no direction) and tonight's batch 246 (open-market purchases): below vs SPY.
So of the 12 free types, 10 are now tested and 2 wait on data (borrow fees Jan 5; options archive). No further download
batches are queued. Lesson for the process: check this file, not memory notes, before calling a source untested.

## Hedge gap report registration (Dec 24 2026; report only, 0 trials)

scripts/hedge_gap_report.py: how far the equal-weight pool, top-1,000 and top-500 trailed SPY since 2020, and an OLS
attribution of every stored series of batches 212-246 on (pool - SPY) and (top1000 - SPY). A diagnosis of stored results;
no grade, no rule change; a good-looking intercept earns only a new registered, hindsight-labelled trial. Expectation:
pool trails SPY by 5-10% a year, top-1,000 by 2-5%; most long books' intercepts move to near zero.

Hedge gap report fingerprint: `4d2db9b165c5193f`

## Batch 248: selling credit spreads on the RSI(2) dip signal (registered Dec 23 2026, 11:40 PM ET)

Toluwani's "go" (Dec 24 2026, 4:24 UTC) answered the search thread's proposal for a quick options mini test using
Sriram's Eurodesk code. Sriram wrote Eurodesk for the fund's quant team, and its Black-Scholes formulas are the ones
DAISY's abg/analysis/options.py uses. Buying options lost in every Dec 15 test, so this batch sells premium. It uses
the one signal whose stock trade made money in batch 208: RSI(2), with stock PF 1.30 and t 2.47.

One counted trial (ledger 639 to 640), script scripts/options_credit_batch248.py, rules in its docstring:
- **Buy-side signals:** sell the at-the-money put and buy the put about 5% lower.
- **Sell-side signals:** sell the at-the-money call and buy the call about 5% higher.
- **Expiry and exits:** monthly expiry at least 25 days out. Close at half the credit (target) or twice the credit
  (stop), otherwise after 5 sessions. Return is measured on the most the trade can lose.

The batch has two parts:
1. **Screen** (2016 on, report only, labelled "model prices, untested"): Black-Scholes at 20-day realized volatility,
   with 3% of each leg's value as cost (2x stress too).
2. **Real prices** (Feb 2024 on, decides): Alpaca daily option VWAPs, each leg paying half its name's in-session
   archive spread.

Written first, how it will be read:
- **The mark** (as batch 208): per-trade PF at least 1.3 at 1x spread and at least 1.0 at 2x; t of 2.0 or more; book
  Sharpe above SPY's; PF above the stock trade. Meeting it earns "promising (options)".
- **Otherwise** his auto-keep rule decides. The monthly multiple is shown against his options goals (1.5x / 2x).
- **Expected:** the screen is positive before costs, and the real-price result is near break-even after four
  half-spreads.

Batch 248 fingerprint: `bbf5914c2449500c`

### Hedge gap report result (runner, Dec 23 2026 11:20 PM ET; report only, 0 trials)
Since 2020-01-02, return a year: SPY 14.3%; equal-weight pool (median 2,904 names) 7.8%; equal-weight 1,000 most traded
11.7%; 500 most traded 12.9%. Gap to SPY: -6.4%, -2.6%, -1.4% a year (pool by year: +10.4% in 2020, then -4% to -16%
every year 2021-2026). So a SPY-hedged long book of average pool names starts about 6 points a year behind.
With that gap taken out (OLS on pool-minus-SPY and top-1,000-minus-SPY, stored real-cost series, plain t), no book of
batches 212-246 has a positive intercept worth a retest: insider_buy60_long -2.2% a year (t -1.1), cluster -1.5% (-0.4),
liquid insider -2.0% (-0.8), resid_mom_long +1.8% (0.2), frog -4.4% (-0.6), tug of war -3.5% (-0.9), quarter-end losers
-2.1% (-0.6). cyc_def_spy +6.3% (t 1.5) is SPY timing, not stock picking, and stays below SPY's own Sharpe. The strongly
negative ones stay negative (liquidity shock -18%, t -10; round-level holds -14%, t -12.6; short volume -21%, t -7.7:
costs, not the hedge). Expectation check: gap sizes as expected (5-10% and 2-5%); intercepts moved toward zero, none turned
usefully positive. Conclusion: the hedge gap explains part of the long books' losses but hides no winner; no retest is
registered. Design rule kept for future long books: hedge small-name longs with a small-cap or equal-weight proxy, or
report this attribution beside the grade.

### Batch 248 result (runner, Dec 23 2026 11:32 PM ET; ledger 640, row by the runner)

| part | trades | PF | avg trade (on risk) | t | book Sharpe (1% risk) | worst drop | monthly multiple |
|---|---|---|---|---|---|---|---|
| screen, model prices, untested, before costs (2016 on) | 3,434 | 1.10 | +1.0% | 2.18 | 0.47 | -18.8% | 1.002 |
| screen, 3% a leg | 3,432 | 0.41 | -9.9% | -20.0 | -4.06 | -96.8% | 0.974 |
| real prices, no spread (Feb 2024 on, report) | 798 | 1.42 | +4.0% | 2.28 | 1.31 | -5.9% | 1.009 |
| **real prices, archive spreads (7.1% median, decides)** | 801 | **0.11** | -25.6% | -21.6 | -8.62 | -87.3% | 0.943 |
| real prices, 2x spreads | 735 | 0.03 | -37.8% | -30.9 | -10.6 | -93.9% | 0.923 |
| stock trade, same priced events | 801 | 1.38 | +0.6% | 3.08 | | | |

- Tier: **fails** (SPY Sharpe 0.91-1.03 on the same days). The auto-keep rule doesn't apply (PF 0.11). No goal flags
  (monthly multiple 0.94 vs 1.5x / 2x).
- **Before spreads, selling premium on this signal works on real prices:** PF 1.42, t 2.28, Sharpe 1.31, worst drop
  -5.9%. The model screen agrees on direction (PF 1.10 before costs, 2016 on) but is weaker, because realized
  volatility understates the premium sellers actually collect.
- **The whole verdict turns on the spread.** The archive's in-session median half-spread is 7.1% of mid on the free
  indicative feed (64 names), which is likely far wider than real OPRA quotes on these liquid names. A report-only
  re-price at fixed half-spreads (scripts/options_breakeven_report.py, 0 trials) shows where it breaks even.

Taught us: the signal carries into sold spreads before costs (first options result with a positive edge on real
prices). The open question is the real bid-ask, which the free feed can't answer. Next adapts: break-even report, then
real quotes (OPRA, e.g. Alpaca's paid plan or a one-month vendor pull) on these names before any further options batch.

Batch 248 break-even report (runner, Dec 24 2026 12:10 AM ET; 0 trials; verdict unchanged), half-spread a leg as a share of
the leg's value: 0% PF 1.39 (Sharpe 1.25); 0.25% PF 1.16 (0.63); 0.5% PF 1.00 (0.01); 1% PF 0.75; 2% 0.46; 5% 0.16.
Break-even is about 0.5% a leg. Real OPRA spreads on near-money monthly options of these names are roughly 0.5-2% of
the premium (a $0.05-0.10 market on a $5 option; not measured), so the edge is at best thin. Measuring real quotes is
the only way to settle it.

## Price filter report registration (Dec 24 2026; REPORT ONLY, 0 trials)

docs/30 named a leak and never measured it for the filing shorts: the $2 filter reads prices restated for later reverse
splits, so a stock quoted at $0.50 that reverse-splits later is let into the past. Losers reverse-split, so this should
flatter shorts. It showed up on paper on Dec 24: reloading the price history raised past December days of the late-filer and
hungry shorts by 1.1 points. scripts/price_filter_report.py reruns six filing shorts with the filter on the price quoted
that day (batch 212's raw bars), everything else unchanged. Expectation, written before the run: every book loses some
Sharpe, 0.1 to 0.4 since 2020. No grade or rule changes from this report; a changed filter needs Toluwani's yes.

Price filter report fingerprint: `c7a6217e2d621dfd`

### Price filter report result (runner, Dec 24 2026 7:10 PM ET; report only, 0 trials; ledger 640 unchanged)

| book | Sharpe since 2020, before -> after | return a year | since mid-2016 | trades before -> after |
|---|---|---|---|---|
| hungry_union20_short | 1.79 -> 1.37 | 27.3% -> 18.2% | 1.54 -> 1.26 | 1,588 -> 1,267 |
| hungry_union20_short_smallaud | 1.84 -> 1.33 | 19.7% -> 12.1% | 1.51 -> 1.13 | 584 -> 412 |
| formd20_short | 1.52 -> 1.34 | 18.1% -> 14.4% | 1.40 -> 1.30 | 1,278 -> 1,094 |
| late_filer20_short | 1.04 -> 0.56 | 12.5% -> 7.0% | 0.79 -> 0.41 | 1,199 -> 1,044 |
| unreg_sale20_short | 1.33 -> 1.22 | 22.5% -> 20.0% | 1.26 -> 1.17 | 5,723 -> 5,159 |
| dilution20_short | 1.07 -> 0.74 | 14.1% -> 10.0% | 0.85 -> 0.55 | 18,577 -> 17,342 |

Before equals the stored grades (1.79, 1.84), so the rebuild is the same book. The leak is real in every book and larger than
expected in four of six (0.42, 0.51, 0.48, 0.33). Late filer and dilution fall under the 1.0 floor. These are still at 10 bps
and 5% borrow; real borrow fees come on top. Worst drops get smaller. Anything built on these books (hedged and sized
versions, blends, mixes) inherits it, and other price-filtered stock books read the same restated prices: not measured.
On paper, 3 held names crossed $2 when the history was reloaded on Dec 24, which is the likely cause of the 1.1-point jump.
Grades stay as they are until Toluwani decides on the filter.

### Rule change: the minimum-price filter reads the price quoted that day (Toluwani's yes, Dec 25 2026)

His card, on the before-and-after above: "Yes, fix and regrade". From now on the $2 and $5 price filters test the raw close of
the decision day, not the stored close that later reverse splits restate. `sec_events_batch22.use_quoted(data)` loads the raw
store and `event_book`, `filter_price` and `quoted_frame` read it; `round212.load` (every new stock batch), the Lab's builder
and the nightly paper run switch it on. A name with no raw bar that day keeps its stored price. Left as they are: who was let
into the pool (`clean_pool.py`, "ever eligible" at $5), finished tests that nothing depends on, and batch 26's ranker.
Paper keeps its own raw closes (research/paper/stock_close_raw.pkl); its past days can move once when that first loads.

**Price filter regrade (report only, 0 trials).** scripts/price_filter_regrade.py, fingerprint `f1ef1bea7ec215fa`. Reruns the stock
batches with their own scripts in a scratch folder, checks first that the old filter gives the stored series back, then scores
old and new series by the same rules at today's trial count. Expectation, written first: most filing shorts lose 0.1 to 0.5 of
Sharpe since 2020; mixes lose less; some "passes" become "kept" or "below". Old grades stay in place, the new ones beside them.

Regrade, first try (Dec 25 2026): stopped by its own control check. Batches on the pool to 2026-11 gave their stored series back
exactly; batches 22 to 30 were off by up to 0.33% on a day (likely SPY's bars restated since; not traced). Second try, fingerprint
`168420654b3ad317`: the check asks for a correlation of 0.999, and the rerun with the old filter is the "old" side. Nothing was graded
in the first try.

**Regrade result (runner, Dec 25 2026 11:40 AM ET; 0 trials, ledger 640).** Control: 30 batches rerun with the old filter all give
their stored series back (correlation 0.999 or more), no batch failed. 241 stored series change. Median change in Sharpe since
2020: -0.185; 49 go up. Same rules and trial count (bar 3.95) on both sides, still at the flat 10 bps and 5% borrow:

| move | series |
|---|---|
| passes -> passes | 65 |
| passes -> kept | 10 |
| kept -> close to goal / below | 9 / 12 |
| close to goal -> below | 14 |
| kept -> kept, below -> below | 35, 86 |
| kept -> passes / below -> passes | 2 / 3 |
| below -> kept / close to goal | 1 / 4 |

(The counts are series, not separate ideas: the same book is stored by several batches.)

| on paper | Sharpe since 2020 | grade |
|---|---|---|
| mix_v158b | 2.56 -> 2.12 | passes |
| mix_v156b | 2.47 -> 2.03 | passes |
| mix_v132a | 2.31 -> 1.87 | passes |
| hungry_union20_short_x15_hfit | 2.01 -> 1.59 | passes |
| blend_v29 (rebuilt as batch 184's reference) | 2.06 -> 1.89 | passes |
| blend_v58 | 2.03 -> 1.68 | passes |
| blend_v25a (sample to 2025-06) | 1.66 -> 1.48 | passes |
| hungry_union20_short | 1.79 -> 1.37 | passes |
| hungry_union20_short_smallaud, and its sized versions | 1.84 -> 1.33, 2.00 -> 1.46 | passes -> kept |
| unreg_sale20_short | 1.33 -> 1.22 | passes -> kept |
| namechg20_short | 1.58 -> 1.38 | kept |
| crowd_guard63_short | 1.49 -> 0.96 | kept -> close to goal |
| late_filer20_short | 1.04 -> 0.56 | kept -> below |

Expectation (shorts -0.1 to -0.5, mixes less, some passes lost): right on the shorts and the lost passes, wrong on the mixes, which
lose as much (0.35 to 0.45) because they hold the sized hungry books.
**The surprise is the short-volume spike family (batches 42 and 47):** sv_spike20_short 1.31 -> 2.11 (worst drop -44% -> -27%) and
its variants up to 2.78. The old filter had been letting in sub-$2 names, whose squeezes did the damage (reading, not checked).
Hindsight: the family failed its exam on Dec 6, and these names may be dear to borrow (not measured). It is a lead to check at real
borrow fees, not a pass, and nothing goes to paper from it.

## Batch 250: three NQ rules written from a signal group's stated method (registered Dec 26 2026, 10:35 AM ET)

Toluwani's ask (Dec 26): find a concrete strategy from a futures signal group's calls, or make one that copies its
method. The calls, the group's site and the private study stay in project files; nothing of theirs is in this repo.
Three counted trials (ledger 640 to 643), script scripts/fut_calls_batch250.py, NQ 1-minute bars 2020-01-02 to
2026-03-31, asset futures. The calls themselves run Sep to Dec 2026, so the test window is one their record never
touched.

What was learned before writing the rules (report only, on the group's own 238 NQ entries Sep 1 to Oct 23 2026):
- Their entries held with a fixed stop to the end of the session made +7 to +12 points a call before costs (20 to 50
  point stop) against about -2 for random entries on the same session and side (z 2.2 to 3.3). All of it came from the
  five largest calls: without them the average is negative.
- Moving the stop to breakeven (their stated habit, and batch 46's rule) took the average to about zero. That is the
  one part batches 46 and 49 did not test: a fixed stop and a runner held to the close.
- A plain model of where they enter (after a fall of the last 15 minutes, below VWAP for a long) finds their minutes
  better than chance (out-of-fold AUC 0.56 to 0.82) but its own trades lost in that window.

The rules (shared: signals 02:00 to 11:30 ET at a minute's close, in at the next open, one position at a time, up to
three entries a session, fixed stop never moved, out at the 15:59 close; 2x notional; 1 point a side):
- fut_level_stab: fade the first touches of a prior-session high or low (18:00-02:00 range, 18:00-09:30 range, prior
  09:30-16:00 range); stop 0.10%.
- fut_trap_reversal: price went 0.03%+ beyond such a level in the last 15 minutes and closes back inside; trade back
  into the range; stop one tick beyond the 15-minute extreme.
- fut_calls_model: enter where a logistic score fitted to the timing of 131 of their entries says they would; stop
  0.10%. Coefficients fixed in SPEC before the run; fitted to where they enter, not to profit.
Free report: a random-entry control for each book (200 runs).

Seen before registration, outside the test window: each rule was run once on the 39 sessions Sep 1 to Oct 23 2026
(level +3.4 points a trade before costs on 95 trades, trap -2.4 on 85, model -21 on 43, in its own fit window; about
87 to 95% of trades stopped). No parameter was changed after those runs. Nothing from 2020 to Mar 2026 was looked at.

Written first, how it will be read:
- Expectation: all three below. Up to three entries a day is 500 to 700 trades a year, so 2 points of cost a trade is
  1,000+ points a year, the same weight that sank batch 46. A book needs well over 2 points a trade before costs.
- Worth a follow-up only if a book has Sharpe 0.8 or more since 2020, is still positive at 2x cost, and beats 95% of
  its random-entry runs. Anything less is closed.
- If all three are below, rules written from this group's method are closed for good (batches 46, 49 and this one),
  and what remains is the calls themselves, which the replay thread is scoring as a follower would trade them.
- Family: a variant of the closed fade line (46, 49), so nothing here auto-papers; a kept book goes to Toluwani.

Batch 250 fingerprint: `a3946d18913b2ce5`

### Batch 250 result (runner, Dec 26 2026 10:36 AM ET; ledger 643, row by the runner; bar 3.951)

| book | trades (a year) | Sharpe 2020-on (before costs) | %/yr at 2x (SPY 15.5%) | PF monthly (SPY 1.95) | worst drop | win rate | pts/trade net (gross) | alpha t | 2x cost | beats random | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_level_stab | 4,025 (645) | -0.66 (0.14) | -12.8% | 0.70 | -72% | 9.0% | -1.03 (+0.97) | -1.35 | -1.45 | 37.5% | below |
| fut_trap_reversal | 3,520 (564) | 0.17 (0.69) | 3.7% | 1.23 | -47% | 14.0% | +1.57 (+3.57) | 0.40 | -0.34 | 98.5% | below |
| fut_calls_model | 1,515 (243) | -0.12 (0.35) | 0.3% | 1.07 | -33% | 9.6% | -0.81 (+1.19) | -0.33 | -0.59 | 0% | below |

NQ buy and hold on the same days: Sharpe 0.70, 18.8% a year, worst drop -35%.

- All three are below, as the registration expected, and none meets the follow-up line (0.8, positive at 2x cost,
  beats 95% of random). By the reading written first, rules written from this group's method are closed (46, 49, 250).
- The failed-breakout reversal is the only one whose entries carry information: +3.6 points a trade before costs,
  beats 98.5% of random-entry runs, 0.69 Sharpe before costs. Two points of cost on 564 trades a year leave 0.17, and
  it is negative at 2x cost. Its years are uneven (2020 -26%, 2023 -19%, 2025 +57%).
- Fading the touch of a prior-session level has nothing in it (+1 point before costs, worse than random entries).
- The model of where the group enters finds the timing but not the profit: +1.2 points before costs and worse than
  every random-entry run. Random entries on the sessions it picks had a median net Sharpe of +0.89, which says those
  sessions trended and a fade was the wrong side (a reading from the control, not checked further).
- 86 to 91% of trades stop out; the result is carried by the 9 to 14% that run, the same shape as the group's record.
- Average monthly return: none of the books reaches a positive 1% a month; both return goals are missed.

Taught us: the mechanical parts of the method (levels, fades, timing) hold little or nothing after costs on six years;
only the failed break has an edge before costs, and it is too thin for three entries a day -> no more rules from this
group's method. If the failed break is ever revisited it must be as one entry a day at a measured cost, as a new
hindsight trial with his yes.

## Batch 252: the failed-breakout rule with market context and a walk-forward forecast (registered Dec 26 2026, 10:55 AM ET)

Toluwani's ask after batch 250 (Dec 26): the method works for the group, so the rules are missing something; add
forecasting and context. Two counted trials (ledger 643 to 645), script scripts/fut_trap_ctx_batch252.py, both
HINDSIGHT: they are built on fut_trap_reversal after its result was seen, so neither can auto-paper.

Checked first on the group's own record (701 NQ calls, posted results, report only): the context visible in the calls
does not separate winners. Calls where another caller agreed within 30 minutes averaged +14.8 points against +19.9
without; high-impact release days +18.9 against +17.8; re-entries after a loss +11.0 against +19.5. So there is no
ready-made context rule to lift from their record; what follows uses the context they state, and a forecast.

- fut_trap_context: batch 250's failed-breakout signal unchanged, only 09:30 to 11:30 ET (the window the group's own
  notes call its best) and never on a high-impact release day.
- fut_trap_forecast: the same signal 02:00 to 11:30, taken only when a walk-forward forecast puts the setup in its
  best third. The forecast is a ridge regression of the trade's result after costs on what was known at the signal
  minute (batch 250's nine price features, New York session, prior VIX close, release day, side against the
  50-session trend, stop distance), refitted each January on all earlier ungated trades. No trade is scored by a
  model that saw its own year. 2020 is training only, so both books are scored from 2021-01-04.
Free reports: random-entry control per book, batch 250's ungated rule over the same days, each refit's coefficients.

Written first, how it will be read:
- Base rate: on this desk every filter stacked on a working rule has made it worse (lessons item 5: batches 85, 87,
  95, 101), and the one learned model on price features found nothing (batch 80). Expectation: both below; the
  forecast most likely lands between -0.3 and 0.5.
- The reference is the ungated rule on the same 2021-on days (free report). A book counts as an improvement only if
  it beats that reference by 0.3 Sharpe or more AND is positive at 2x cost.
- Worth paper (his call, hindsight) only at Sharpe 0.8 or more, positive at 2x cost, beating 95% of random entries.
- If both are below, the answer to "are we building the wrong rules" is that the group's result is not reachable
  from 1-minute prices, levels, timing, the news calendar and VIX. What is left untested is what they say they watch
  and we have no history for: the order book and tape, dealer gamma, and semiconductor stocks minute by minute.

Batch 252 fingerprint: `b21933cabc217cb8`

## Watch book on paper: cyc_def_spy (Dec 26 2026; no trial, no rule change)

Toluwani's standing direction (Dec 26, 10:51 AM ET): keep pushing for something that works, move to paper what works or
shows promising evidence, and also keep honestly labelled "watch" books that may hold something, so forward tests gather
information. Applied to the Dec 24 rounds (batches 212-246, 30 books): one book qualifies as a watch book, by this reading
written here: positive Sharpe at real costs, worst drop inside -35%, monthly PF above 1.5, and a rule cheap enough to
trade. Only cyc_def_spy (batch 238: 0.52 since 2020 vs SPY 0.63, 8.4% a year, drop -18.8%, PF 1.83; attribution +6.3% a
year, t 1.5) meets it. It is BELOW the goal and not a pass; the paper tracker labels it "watch (below the goal; not a
pass): paper only". Rule frozen as registered (scripts/liquid_round222.cyc_def_weight, 5 bps a side). Its paper record
counts from Dec 1 like the other books; the days before Dec 26 were computed after the fact, and the label says so.
Not added: resid_mom_long (0.15, drop -44%), liq_formd20_short (0.11 on 191 events; the easy-to-borrow paper copies of
the filing shorts already watch that question), everything else negative.

### Batch 252 result (runner, Dec 26 2026 10:52 AM ET; ledger 645, row by the runner; bar 3.952; scored from 2021-01-04)

| book | trades (a year) | Sharpe 2021-on (before costs) | %/yr at 2x (SPY 12.7%) | PF monthly (SPY 1.82) | worst drop | win rate | pts/trade net (gross) | alpha t | 2x cost | beats random | tier |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fut_trap_context | 1,404 (225) | 0.35 (0.66) | 8.4% | 1.54 | -27% | 24.5% | +1.51 (+3.51) | 0.89 | 0.05 | 94% | below |
| fut_trap_forecast | 2,207 (422) | -0.39 (0.10) | -7.0% | 0.84 | -57% | 16.5% | -0.86 (+1.14) | -0.81 | -0.86 | 57% | below |
| reference: batch 250's rule, same days (free report) | 2,976 | 0.38 (0.88) | | | | | (+4.22) | | | | |

- Neither is an improvement by the reading written first (0.3 above the reference and positive at 2x cost). The
  context version is level with the ungated rule (0.35 against 0.38) on half the trades and a smaller drop (-27%
  against -47% for batch 250 from 2020); it is just positive at 2x cost (0.05) and beats 94% of random entries, one
  point short of the 95% line. Years: 2021 +28%, 2022 +1%, 2023 -4%, 2024 +5%, 2025 +32%, 2026 Q1 -11%.
- The forecast made the rule worse. Its picks looked better inside each training set (top third +0.2 to +7.4 bps a
  trade against about 0 overall) and did not hold the year after: the coefficients change sign from refit to refit.
  With the price, VIX, release-day and trend inputs we have, which failed break will run cannot be forecast.
- The ungated rule read from 2021 is 0.38 after costs and 0.88 before; 2020 was its bad year (-26%).
- Paper (Toluwani's direction, Dec 26: keep on paper what shows promise or is worth watching for information): the
  failed-breakout rule and its context version go on nightly forward paper from the Dec 28 session, labelled "below
  the bar; tracked for information only". Neither is a candidate and nothing here changes a pass rule.

Taught us: stated context (New York morning, no release days) halves the trades and the drop without adding edge, and
a walk-forward forecast on the inputs we hold subtracts -> lessons item 5 again. What the group says it watches and we
cannot test is the order book and tape, dealer gamma, and semiconductors minute by minute; a next step needs one of
those data sources, not another filter on prices.

Correction (Dec 26 2026, same hour): the two notes above say semiconductors minute by minute cannot be tested. That
was too strong: the 1-minute stock archive (abg.minute, 2000 to Mar 2026) may hold NVDA and the semiconductor ETFs for
regular hours, so "semis confirm the NQ trade" is untested, not untestable. Order book and dealer gamma remain without
history here.

## Batch 254: the failed-breakout rule when semiconductor stocks agree (registered Dec 26 2026, 11:05 AM ET)

Why: Toluwani, Dec 26: keep pushing the signal-group method with context, and (10:56 AM ET) the goal is to be as
profitable as the group. The benchmark for that goal is what a follower of their calls kept in a replay on real
prices: about +9 NQ points a call after costs, profit factor about 1.8, about 700 calls in four months. Every result
from here is read against it. Pass rules are unchanged.

What: one counted trial, HINDSIGHT (built on batch 250's fut_trap_reversal after batches 250 and 252 were read).
`scripts/fut_trap_semis_batch254.py`, NQ 1-minute bars with NVDA, AMD and AVGO 1-minute regular-hours bars from the
stock archive, scored 2020-03-02 to 2026-03-31, 2x, 1 point a side, stress 2x/3x.

- `fut_trap_semis`: batch 250's failed-breakout signal, unchanged, 09:35 to 11:30 ET, taken only when at least two of
  the three stocks closed their last finished minute on the trade's side of their own VWAP since 09:30. Same stop
  (never moved), three entries a session, out 15:59.
- Free reports: the mirror (taken only when the chips disagree), the ungated rule on the same sessions and window, a
  random-entry control (200 runs).

Why these three stocks and this state: the group's notes call the chips the driver of NQ and read them against VWAP.
The three were fixed before any run as the largest chip names in the Nasdaq 100 for the whole window that the archive
should hold; the semiconductor ETFs were left out because their presence in the archive is unverified. No other
ticker set, threshold or lag was tried. The script was dry-run on synthetic bars only.

Readings, written first:
- "Chips confirm" is real if agree beats disagree by 2 points a trade before costs AND the book beats the ungated
  rule's Sharpe after costs by 0.3 AND is positive at 2x cost. Anything less: the confirmation adds nothing we can
  measure on 1-minute bars.
- Paper as a candidate only at Sharpe 0.8, positive at 2x cost, beats 95% of random. If "real" above but short of
  that, it joins the two watch books on paper, labelled below the bar (his Dec 26 direction).
- Against the benchmark: the book would need about +9 points a trade after costs and profit factor 1.8 per trade.
  Expectation: well short. The ungated rule makes about +4 before costs; a filter that doubles that would still be
  under the mark. Honest expectation is that agree and disagree differ by less than 2 points.
- If it fails: three context routes (stated context, forecast, chips) are then spent on this rule. What is left is
  either different data (order book, dealer gamma) or following the calls themselves on forward paper, which is
  already running in the calls thread.

Batch 254 fingerprint: `22bb4c2583ac5d8f`

### Batch 254 result (runner, Dec 26 2026 10:59 AM ET; ledger 646, row by the runner; bar 3.952)

| Book | Sharpe after costs (before) | Trades | Points a trade, gross / net | Win rate | PF per trade | Worst drop | 2x cost | Beats random |
|---|---|---|---|---|---|---|---|---|
| fut_trap_semis (chips agree) | 0.28 (0.49) | 789, 127 a year | +7.11 / +5.11 | 30.3% | 1.09 | -33% | 0.08 | 90.5% |
| report: chips disagree | -0.08 (0.28) | 1,487 | +0.65 / -1.35 | 20.0% | | | | |
| report: ungated, same window and sessions | 0.42 (0.76) | 1,771 | +4.46 / +2.46 | 24.1% | | | | |

Tier below; return 6.4% a year at 2x against NQ hold's Sharpe 0.67; monthly PF 1.44; DSR 0.16. Years: 2020 -22%,
2021 -2%, 2022 +23%, 2023 +6%, 2024 +4%, 2025 +42%, 2026 Q1 -1%. Sessions with all three stocks: 1,565 of 1,616.

Reading, as written first:
- The split is real per trade: when the chips agree the failed break makes +7.1 points before costs, when they
  disagree +0.65, a gap of 6.5 against the 2 written. Win rate 30% against 20%.
- The book is not better than the ungated rule: 0.28 against 0.42 after costs (the written line was +0.3 above it),
  because it takes under half the trades and its good trades are few and large (top ten trades are 2.2 times the net).
  It is just positive at 2x cost (0.08). So by the written reading the confirmation is NOT an improvement and the book
  does not go on paper as a candidate.
- Against the benchmark (a follower of the group's calls: about +9 points a call after costs, PF about 1.8): +5.1
  points a trade after costs and PF 1.09. The points are the closest any rule from this method has come; the profit
  factor is nowhere near, because 65% of trades are stopped and the result rests on a few runners.
- Not put on paper: the nightly tracker has no stock minute bars for the gate, so it would need a new data pull;
  that is a build step for his yes, not something to add quietly.

Taught us: the group's "chips first" reading carries real per-trade information on a rule built from prices alone
(first input in three rounds to do so), but as an on/off gate it removes too many trades to raise the Sharpe. The next
use is as a side or size input rather than a gate, and that is a new trial.

## Batch 256: the failed-breakout rule sized by semiconductor agreement (registered Dec 26 2026, 11:20 AM ET)

Why: batch 254 found the chip reading is worth about 6 points a trade before costs on the failed break, but switching
trades off with it removed too many. Told Toluwani the next test is the reading as a size input. Goal benchmark as in
batch 254: about +9 points a call after costs, PF about 1.8.

What: one counted trial, HINDSIGHT (built on batch 254's result). `scripts/fut_trap_chips_batch256.py`.
- `fut_trap_chips_size`: every failed-break trade from 09:35 to 11:30 ET is taken, as in batch 254's ungated report.
  Size 3x when at least two of NVDA, AMD and AVGO are on the trade's side of their VWAP at the signal (batch 254's
  reading, unchanged), 1x otherwise. 3 and 1 were chosen to average about 2x, the size of every other book in this
  family; no other pair was tried. Scored 2020-03-02 to 2026-03-31, 1 point a side, stress 2x/3x.
- Free reports: batch 254's three flat-size lines again, the size-weighted points a trade, random-entry control.

Readings, written first:
- Improvement if Sharpe after costs is 0.72 or more (0.3 above the flat rule's 0.42) AND positive at 2x cost.
- Paper as a candidate only at 0.8, positive at 2x cost, beats 95% of random; an improvement short of that would
  join the watch books if the tracker can get stock minute bars (his yes needed for that pull).
- Expectation: between 0.42 and 0.6. Sizing moves weight toward the better half but the better half is also the
  lumpier one (batch 254: 0.28 on its own). If it lands under 0.72 the chip reading stays a finding, not a book,
  and this rule gets no further variants: four hindsight tries on one signal is the limit before it is fitting.

Batch 256 fingerprint: `51f95c921bcc9b23`

### Batch 256 result (runner, Dec 26 2026 11:05 AM ET; ledger 647, row by the runner)

| Book | Sharpe after costs (before) | Return a year | Trades a year | Points a trade net (size-weighted) | PF per trade / monthly | Worst drop | 2x / 3x cost | Beats random |
|---|---|---|---|---|---|---|---|---|
| fut_trap_chips_size | 0.47 (0.74) | 11.8% | 291 | +2.4 (+4.4) | 1.11 / 1.58 | -28% | 0.21 / -0.06 | 98.5% |
| reference: flat 2x, same trades | 0.42 (0.76) | | 285 | +2.5 | | | | |

Tier below (NQ hold 0.67, 15.5% a year). Years: 2020 -21%, 2021 +18%, 2022 +43%, 2023 +7%, 2024 +3%, 2025 +49%,
2026 Q1 -10%. 29% of trades ran at the 3x size, so the mean size was 1.59x, not the 2x intended.

Reading, as written first: 0.47 is under the 0.72 line, so sizing by the chip reading is NOT an improvement over the
flat rule (+0.05). It is the best version of this rule so far and the only one clearly positive at 2x cost, and it
beats 98.5% of random entries, but it is half the keeping floor. Against the benchmark (+9 points a call after costs,
PF 1.8): +4.4 size-weighted points, PF 1.11. As written, this rule gets no further variants.

Taught us: on the failed break, the chip reading shifts points per trade (agree +7, disagree +0.65) without making the
book steadier, as a gate or as a size. The return still comes from a few long runners in trend years (2022, 2025).
Rules from prices plus stated context top out near 0.4 to 0.5 here; the remaining gap to the group's follower result
is in which breaks they choose to take, and the place to measure that is the forward paper of their calls.

## Pitch watch books: the stock desk's own pitches followed forward (registered before any result, 0 trials, untested)
Toluwani's card, Dec 29 2026 ("Build all of it"), after a read of the pitch record: 41 scored buy pitches, +3.7% against
SPY on average but 0.0% for the middle pitch, +0.6% without the best three (FTNT, PANW, CRWD), and 23 of the 41 from one
day (Nov 6). That is not evidence for or against the rules, so the pitches go on paper as watch books under his Dec 26
standing rule (keep things that might hold something, labelled honestly).

Books `pitch_trend_pullback`, `pitch_mean_reversion`, `pitch_xs_momentum`, `pitch_dual_momentum`
(scripts/paper_pitch_books.py, run by the nightly paper run). Rule, fixed here before any day was scored:
- Every BUY or ADD the rule pitches at a close on or after Dec 29 2026. Analyst pitches and exit calls are left out.
- In at the open after the signal, out at the price and day the pitch book closes it (target, stop, time, rule exit).
- 10% of the account per open pitch, at most 10 at once, earliest first, the rest in cash at 0%.
- 5 bp of the position going in and coming out (assumed, not measured).
- Read from the live site's pitch book and bars, read-only.

Why it is not a back-test: nothing is replayed, there is no trial and no ledger row. No pass mark is set because no
claim is being tested yet; the books exist so a forward record is there to read. Expectation, written first: close to
flat against SPY (the Dec 2026 alpha study, docs/26, found no rule beating SPY after costs), with mean reversion the
most likely to show anything and the momentum books nearly empty until their next monthly rebalance. A first reading
at 100 closed pitches per book or Mar 31 2027, whichever is first; until then the Paper tab's "too early" label applies.
The pitch book already stores each pitch's context (news sentiment bucket, earnings inside the hold, filing flags):
any split by context that looks interesting at that reading becomes a registered back-test, not a rule.
