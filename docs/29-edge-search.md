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

Not run yet. Results are added here after each batch, failures included.
