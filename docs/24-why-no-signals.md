# 24. Why nothing has reached DAISY Rank 1 or 2

*Evidence as of the Dec 1 2026 close (the last session the live desk has processed), gathered Dec 2 2026 from the
live API and a read-only replay on the test copy (`scripts/why_no_signals.py`). Research, not advice.*

## The answer in one paragraph

Nothing has reached Rank 1 or 2 because, since **Nov 5**, the rules have read the market as **risk-off**:
S&P 500 swings over the last 20 days (32% annualised) are bigger than on 99.6% of days in the past year, and
DAISY's written rules switch off trend pullback, mean reversion and 12-1 momentum in that condition. Since
**Nov 19** the desk has also been in **crisis mode**. The only books still allowed to trade (ETF rotation and
crisis alpha) produced 9 buy triggers in the last month, and **every one landed at Low conviction**
(highest 42; Medium needs 45), because crisis mode and the warning flags alone can cost up to 27 conviction points.
Low conviction is Rank 3 by design. A name on the watchlist can't climb to Rank 1 or 2 on its own: it gets
there only when a rule fires at the close with Medium or High conviction. That is the system doing what it was
built to do, not a failure to find stocks. Crisis mode can clear as soon as the **Dec 4 close**, but the
risk-off reading should last until about **Dec 21–22**, even if the market goes quiet from here, because
the Nov 20 and Nov 23 swings (-3.7% and +4.6%) stay in the 20-day window until then. We also found two bugs
that affect what the desk has pitched (below). They do not explain the missing Rank 1 and 2 pitches.

## How a rank is made (`abg/stocks/rank.py`, `daisy_rank`)

- Rank 1: a rule triggers at the close, rating BUY, conviction **High** (70 or more).
- Rank 2: a trigger with **Medium** conviction (45 to 69).
- Rank 3: a trigger with Low conviction, a HOLD, or a watchlist name one condition away. Rank 4: further away.
- Conviction starts at 50. Market terms: regime (risk-off -10, crisis -15), early-warning flags (-3 each, up to
  -12), market mood risk-off (-5). Rule terms: all checks pass +10, missing fundamentals -5, and so on
  (`configs/stocks.yaml`, `pitch.conviction`).

## The six causes, tested

| # | Cause | True? | Evidence |
|---|---|---|---|
| 1 | Market filter | **Yes, the main cause** | Regime risk-off on every session from Nov 5 to Dec 1 (18 sessions); crisis from Nov 19 (8 sessions) |
| 2 | Conviction penalty | **Yes** | All 9 buy triggers since Nov 3 (28 ledger rows) were Low (range 3 to 42) |
| 3 | Whole market never reached the rules | No | `market_bar` true on all 30 sessions; 1,918 to 1,922 names had a bar each day |
| 4 | Eligibility and history | No (it narrows the field, but it isn't what's binding) | 1,892 of 5,537 names eligible; 1,891 of them have enough history |
| 5 | Rules working as designed | **Yes** | See the clocks below |
| 6 | Bugs | **Yes, but they don't cause this** | Month-end bug; live and replay disagree; stale SPY on Dec 2 |

### 1. The market filter
The regime uses SPY alone (`abg/tradebook/stocks/regime.py`). It is risk-off when SPY closes under its
200-day average **or** its 20-day volatility ranks in the top 20% of the past year. On Dec 1 SPY was 1.02%
**above** its 200-day average ($739.05 vs $731.59), so the trend test passes. The volatility test fails:
20-day volatility is 32.2% against an 80th-percentile level of 15.8% (rank 0.996). Regime by session:
bull_chop from Oct 20 to Nov 4, then risk-off from Nov 5 (SPY -4.51% that day). In risk-off and crisis, trend
pullback, mean reversion and 12-1 momentum have weight 0 (`books.*.regimes`). The weights shown on the
Strategy page (35%, 26%, 21%, 18%) are base weights before this filter, so they read as if every rule is active.

Crisis mode: stress is the share of 9 early-warning flags that are on. It reached 0.556 on Nov 19 (trend break,
volatility spike, VIX high, VIX inversion, correlation spike) and peaked at 0.778 on Nov 20. Since Nov 30 it has
been 0.222 (volatility spike and correlation spike only), below the 0.25 exit. Crisis mode has to stay on for
10 sessions after it starts, and Dec 1 was session 7, so the earliest it can clear is the **Dec 4 close**.
**Crisis mode is calibrated as written; the minimum stay is the only thing holding it.** The volatility-spike flag
is the same volatility test as the regime, so the two signals are not independent.

### 2. Conviction
Every buy trigger since Nov 3 (from the candidate ledger): ETF rotation on Nov 10 at 42 (XLV, XLE, XLP),
Nov 18 at 33 (XLF), Nov 19 at 3 (SHY), Nov 30 at 34 (XLE, XLV); crisis alpha on Nov 19 at 23 (SHY), Dec 1 at
34 to 37 (SPY). The ledger repeats rows when a pass runs twice; so 28 rows cover 9 distinct triggers.
Starting from 50, crisis alone costs 15 points and two flags cost 6, so an ETF pitch with no fundamentals
(-5) starts at 24 before anything rule-specific. Medium is out of reach while crisis mode is on.

### 3. The whole-market bar
Not a cause. Every one of the last 30 sessions had the Polygon whole-market bar, and the rule panel held about
1,920 names each day, not the 460-name S&P core.

### 4. Eligibility
Of 5,537 screened names: 1,766 trade under $5, 3,118 trade under $20M a day, 119 have under 60 sessions,
578 are under a year old, and 27 aren't single stocks (a name can fail more than one). 1,892 are eligible,
which is plenty for the rules. It isn't the binding constraint.

### 5. When each rule can next act
- Trend pullback, mean reversion: when the regime leaves risk-off. Earliest about **Dec 21** (flat market) or
  **Dec 22** (normal ±0.7% days), computed by extending SPY's series forward.
- 12-1 momentum: re-ranks only at a month end, and only outside risk-off and crisis. Next month end **Dec 31**.
- ETF rotation (dual momentum): trades in any regime, but only at a month end (next **Dec 31**), ETFs only.
- Crisis alpha: active now; it stands down when crisis mode clears (earliest **Dec 4 close**).

So the first realistic Rank 2 is a trend-pullback or mean-reversion trigger after about Dec 21. At that point
conviction would be 50 + 10 (all checks) + 0 (bull_chop), which is 60, or Medium, before any other terms.
That date is a projection, labelled **untested**.

### 6. Bugs found
1. **The live pass treats every day as month end.** `last_trading_day_of_month` flags the last row of any
   panel (Dec 1 flagged, calendar month end false). In a back-test the last day is skipped, so the tested
   results are unaffected. On the live desk, ETF rotation and 12-1 momentum act every day instead of monthly. In
   risk-off, 12-1 momentum's target is empty, so it says SELL to every holding. The pitch book holds 82
   ETF-rotation and 12-1 momentum rows dated on non-month-end days (Nov 6, 9, 10, 11, 18, 19, 20). The replay
   has none of them. This is where the 37 carried-over 12-1 momentum SELL rows came from.
2. **Live and replay disagree on Nov 30, a real month end.** The replay sells 22 names (12-1 momentum out in
   crisis) and rotates ETF rotation into XLP. The pitch book recorded two ETF-rotation BUYs (XLE, XLV) and no
   sells. Cause not yet proven: the pitch book only records exits for names it pitched, and the replay's start
   date changes between passes. It counts as a bug until a fix shows otherwise.
3. **SPY was a day stale on Dec 2.** SPY was last fetched at 11:56 ET on Dec 2, so its Dec 2 bar was missing at
   16:20. The panel uses SPY's sessions as its calendar, so the Dec 2 pass ran on the Dec 1 close, even though
   1,906 names already had Dec 2. The Dec 2 close will never be a signal day. The SPY crisis-alpha pitch will be
   measured from the Dec 2 open, which happened before it was filed. The 5 earlier rule pitches with entry
   dates were all filed before their entry open, so this looks new.
4. **The watchlist ignores the regime.** It shows names as "one step from a trigger" for trend pullback and
   mean reversion while those rules stand down. Those names can't trigger until risk-off clears.

## What would change it

- **Nothing in the rules, and none is proposed.** Lowering the volatility test, shortening the crisis stay or
  cutting the conviction penalties would need a before-and-after back-test, out-of-sample results and a yes
  (Phase 3). The plain reading is that the filter is doing its job in a volatile tape.
- **Fix bug 1** (month-end flag), so the monthly books act only at a real month end. That makes live match the
  back-test. It removes the daily SELL and BUY noise, so it changes what gets pitched: it needs a yes, plus a
  replay of the last 20 sessions before and after.
- **Fix bug 3**: refresh the benchmark (and the core list) after the close, before the daily pass, and refuse to
  run if SPY lacks the session that the whole-market bar has.
- **Explain it on the pages**: show regime-adjusted weights on Strategy; mark watchlist rules that stand
  down; date when crisis mode and the risk-off volatility test can earliest clear.
