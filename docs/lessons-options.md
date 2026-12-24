# Options search: what we've learned

A running list, updated after every options batch. Each new batch is designed from this list plus published evidence,
and each result in docs/29 ends with one line: what it taught us and how the next batch adapts. (Toluwani, Dec 15 2026:
"could we automate the finding of new options strategies".) Data: Alpaca option bars from Feb 2024 (free feed, trade
prints, not quotes); bid-ask spreads from our own nightly archive (from Dec 15 2026; 57 names + SPY/QQQ/IWM).
Same pass rules as every book; with about 2.8 years of history the best verdict is "promising"; forward logs and paper
are the exam.

## What doesn't
1. Buying options on the intraday day rule (SPY/QQQ legs, Feb 2024 to Dec 2026, options_feasibility, not a trial):
   the UPRO/TQQQ trade earns a profit factor of 1.17. At-the-money same-day options make 0.85, 7-day options 0.60,
   +50%/-40% exits 0.49, and a 60-minute limit 0.59. Spreads are about 2% of a same-day premium, so they aren't the
   problem. Time value is. Puts lose most (0.80, 14% winners).
2. Debit spreads on the same legs: same day $5 wide 0.81, $2 wide 0.60, 7 days $5 wide 0.14. On a 7-day spread, two
   legs pay the spread in and out, about a quarter of a $1.90 spread. CLOSED: a signal with a small edge per trade does
   not survive any option structure. Trade it with the stock or ETF.

## Design rules so far
3. Options need either a bigger move per trade than the cost of time value plus four half-spreads, or a structure that
   is paid for time (selling premium) under the -20% drop guard.
4. Measure each name's spread from the archive before trusting a structure; spreads beyond about 5% of the debit
   eat a multi-day edge.

## Auto-keep rule (Toluwani, Dec 15 2026 5:40 PM ET; written before batch 208's result)
"auto recommend (if goals not met) which ones to still keep and auto keep them and move to paper". An options book
that misses the pass mark or the monthly goals (main 1.5x a month, stretch 2x a month; report goals, not pass rules)
is still kept and moved to the forward options paper log, labelled "kept below bar (his auto-keep rule)", if ALL of
these hold on its own batch's numbers:
- per-trade profit factor >= 1.10 at 1x spread and >= 1.00 at 2x spread;
- mean trade t >= 1.0, and at least 100 priced trades;
- per-trade PF above the same signal's stock trades (otherwise trade the stock);
- book Sharpe (1% risk per trade) above 0, and worst drop no worse than -30%.
No real money for any kept book. Each keep is told to him with one line on why. Changing this rule needs his yes.

## Batch 208 (Dec 15 2026): debit spreads on daily stock signals, 57 names
5. Breakout, RSI(2) and weekly relative-strength signals as monthly debit spreads all lose heavily (PF 0.06-0.13,
   about -42% a trade). The spread assumption (7% half-spread from one after-hours indicative snapshot; four
   half-spreads a trade) explains most of it. Single ATM options lose less (0.51-0.58) but still lose.
6. RSI(2) as a stock trade works (PF 1.30). Options with daily signals need in-session spread data before any
   structure can be judged: no more debit-spread batches until the archive holds a week of 3:50 PM snapshots.

## Batch 248 (Dec 24 2026): RSI(2) as credit spreads (selling premium)
7. Selling spreads on the RSI(2) signal earns before costs on real Alpaca prices (PF 1.42, t 2.28, Sharpe 1.31,
   drop -5.9%, Feb 2024 on). It is the first options structure with a real-price edge. At the free feed's 7% half-spread
   it loses badly (PF 0.11). The model screen (Black-Scholes at realized volatility, 2016 on) is weaker (PF 1.10 before
   costs), since realized vol understates what sellers collect.
8. The free indicative feed's quotes can't settle spread costs. Every options verdict so far turned on them. Real
   quotes (OPRA) are the next data need, not more structures.
