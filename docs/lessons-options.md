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
