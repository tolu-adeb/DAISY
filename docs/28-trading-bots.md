# 28. Trading bots: research bot, tester bot and trackers (day and swing)

Phase 6 design (Dec 3 2026). Research, not a signal: nothing in `abg/research_bot/` posts to Discord, talks to a
broker or touches the live pitch book. It runs on the test site (`~/abg-next`, port 8001) only.
(The guide named this file docs/25; that number was already taken by the strategy audit.)

## 1. Data: can we day-trade on what we have? (6.1, probed Dec 3 11:05 ET, `scripts/intraday_probe.py`)

| Source (key in .env) | 1-min bars | Delay now | History | Limit | Use |
|---|---|---|---|---|---|
| Alpaca free (IEX feed) | yes | ~2 min (bars), snapshots live | since 2016 | 200 calls/min, 30 websocket symbols | paper tracker on a watched list |
| Alpaca free (SIP feed) | yes | latest 15 min held back | since 2016 | 200 calls/min | **back-test history** (all exchanges) |
| Tiingo IEX | yes | ~0.6 min | 2 y+ | 50/hour, 1000/day | backup for a handful of names |
| Polygon / Massive free | yes | end of day (~15 h) | 2 y | 5 calls/min | research only |
| Finnhub | candles 403 (premium) | quote ~0.3 min | - | 60/min | quotes for a short list; websocket refused |
| Twelve Data | - | - | - | 800/day, used up by 11 AM | not usable for intraday; check what burns it |
| FMP | 402 (paid only) | - | - | - | none |

- No free source gives real-time data for the whole market. IEX is one exchange (~2-3% of volume): prices can
  differ slightly from the consolidated tape and volume looks small.
- Day work is designed around what the data allows: signals on completed 5-minute bars, filled no earlier than
  the next bar (the latency rule below). Swing work runs on the daily bars already stored.
- Paid upgrades (recommend, do not buy): Alpaca Algo Trader Plus $99/month (real-time SIP, unlimited websocket,
  10k calls/min); Massive Stocks Advanced $199/month. Buy nothing until a day strategy passes paper.

## 2. Research bot (6.2)
Written hypothesis families, each a small parameterised rule with its reasoning and a short grid, so the number of
variations tried is always known. Output: a candidate edge card (hypothesis, rule in words and code, data used,
in-sample result, trial count).
- **Day, built:** opening-range breakout, long (`families/orb.py`): grid of 6 (range 3 or 6 bars; target 1.5R,
  2R or none); stop at the range low; out by the session's last bar; entries by 11:30 ET.
- **Swing, built:** the 12-1 momentum book brought into the trackers (`families/rulebook.py`), reading the desk's
  pitch table; the rule itself is unchanged.
- **Queued (one at a time, each pre-registered here first):** day: gap-and-go vs gap-fill, VWAP reversion,
  relative-volume momentum, news-shock continuation or fade, earnings-day moves, end-of-day momentum, first-hour
  sector leadership. Swing: post-earnings drift, short-term reversal after news, volatility-contraction
  breakouts, sector rotation, momentum crashes, sentiment against price, seasonality.

## 3. Tester bot (6.3, `tester.py`)
- Expanding walk-forward, 4 test folds; each fold's parameters are picked on earlier folds only.
- Every trade is the realistic paper fill: costs per side = half spread (by ADV: 1 bps above $1B a day up to
  30 bps under $5M) + impact 100 bps x sqrt(order / ADV) + 0.5 bps fees; latency: signal on bar t, fill at the
  open of bar t+1 or later; gaps through stops fill at the open.
- Random-entry baseline (same count, same stop/target distances and time rules), shuffled-bar check (bar shapes
  kept, order shuffled within each session for day, across the series for swing), deflated Sharpe over every
  variation tried, bootstrapped 10/50/90 projections, results by month, regime (SPY above or below its 200-day)
  and time of day, overnight gaps through stops, capacity for a small fund, overlap with other strategies.
- **Pass bars (fixed in code before any run; changing one is a rule change):** enough out-of-sample trades
  (day 100, swing 30); t of 2 or more; deflated Sharpe 0.95 or more; beats 95% of random entries; beats 95% of
  shuffled runs; realistic keeps half the ideal edge; positive in half the months; a $10k trade costs under a
  tenth of the edge. The report says "passed k of 8 bars" either way.
- Synthetic checks (tests): with a planted edge the tester passes; on a random walk it fails.

## 4. Report: the strategy card (`report.py`, page `#/bot/...`)
Layout borrowed from odin.trading's strategy cards: verdict line, funnel (signals -> filled -> closed), gate
rail (each bar pass or fail with its value), then 1 verdict, 2 why it might work and who is on the other side,
3 how to trade it, 4 projections, 5 pros and cons (computed from the rail), 6 trading style, 7 full statistics
with the equity curve. Sample runs say "Synthetic sample, not market data" on every layer.

## 5. Trackers (6.4) and data model (`tracker.py`, `<data>/research_bot/tracker.sqlite3`)
- `strategy(id, version, name, style, side, family, params, rules, rules_hash, status)`;
  `mix(id, version, name, members, rules, rules_hash, status)`: any change to params or rule text is a new
  version, and trackers are kept per version.
- `signal(owner_kind, owner_id, owner_version, ts, symbol, side, price, stop, target, max_bars, session_exit,
  reason)`, unique per owner, time, name and side.
- `paper_fill(signal_id, ideal_*, real_*, cost_bps, latency_bars)`: written by the bot only; a closed row is
  never rewritten; there is no route that edits it.
- `live_trade(owner, signal_id or own idea, symbol, side, entry_ts/price, size, exit_ts/price, notes)`: admins
  enter and edit (the auth middleware guards every write); viewers read.
- Mixes (`mix.py`): weights in R per member, max open positions, first signal wins a name; ties go to the larger
  weight. One combined set of signals and fills under the mix's own id and version.
- Side by side (`side.py`): sent, taken, missed, own ideas; entry and exit gaps against the ideal paper price in
  $, % and R; cumulative R curves for ideal paper, realistic paper and live.

## 6. Promotion gates (6.5)
1 Research: report exists, research page only. 2 Paper: all 8 bars passed; paper tracker runs live without
posting for 20 trading days or 100 signals (day) / 30 days or 30 signals (swing), whichever is later.
3 Signal: paper inside the projected 10-90 range and Toluwani's yes; own Discord channel behind its own `.env`
switch that starts off. 4 Demotion: below the projected range for a set period -> back to paper, with the
reason sent to Toluwani. 5 Shorts, options and futures stay written suggestions labelled untested until the
long-stock version passes and the data exists.

## 7. Load: API calls and memory
- Backfill: 20 names x 5-minute SIP bars since 2016 ~ 3.9M rows, ~400 calls at 150/min (~5-10 min, ~300 MB
  on disk). Incremental top-up: 20 calls a day.
- Back-test: one name's bars at a time from SQLite; the full ORB test on 20 names since 2020 is expected to
  peak well under 1 GB. Never run during the live pass (16:20-17:05 ET, 06:30).
- Paper tracker (later): one IEX snapshot call per 5 minutes for the watched list (~80 calls a session).

## 8. Build order
1 Scaffold, sample run, tests (done, 615a58b / ace15f8). 2 Backfill and the real ORB back-test (running).
3 12-1 momentum paper fills from the pitch table on the test site. 4 Live paper tracker on IEX snapshots (no
posting). 5 Next day family, pre-registered here. 6 Promotion only through the gates above.

## Commands (test copy only)
```
cd ~/abg-next && .venv/bin/python -m abg.research_bot.intraday backfill          # 5-minute history
cd ~/abg-next && .venv/bin/python -m abg.research_bot.run backtest --since 2020-01-01
cd ~/abg-next && .venv/bin/python -m abg.research_bot.run sample                  # synthetic, pipeline check
```

## 9. Added Dec 3: test pitch and signals log

**Test pitch** (`abg/stocks/sandbox.py`, page `#/testpitch`, linked from Pitches). You enter a ticker, a
direction, a horizon and optional levels, and get back:
- the ML shadow reading
- each rule's checks
- the analyst level checks
- the factors for and against
- the stock-specific fit
- the tested range with stress widening
- the options alternative (untested)
- a replay of the same stop and target distances on the stock's own last five years. The windows overlap, so this
  is not a back-test.

It writes nothing. "Move to pitch book" files it through the normal analyst pitch (admin), and drafts are kept in
the desk database.

**Signals log** (`abg/stocks/signals.py`, page `#/signals`). It covers tagged names (watchlist, plan or portfolio,
with trigger, stop, target, horizon and end date), today's rule pitches, and watchlist names that leave the list.
Each signal is one of:
- Buy, with the options alternative where a chain exists
- Sell (stop, target or time)
- Cut from watchlist, plan or portfolio
- Review (the name fell under its 200-day average)

The log runs after the daily pass and on "Check now". Every Buy goes to the paper tracker (strategy
`signals_log`), filled on daily bars at the next open with costs. Discord posting is off until
ABG_STOCKS_POST_SIGNALS=true. These are rules we wrote, untested as a strategy.

## 10. Added Dec 3: portfolio mode, ML scoring for any name, the ML page

**Portfolio mode** (`abg/stocks/signals.py`, the switch on `#/signals`). When it is on (the default), every open
holding in the recorded portfolio gets a portfolio tag by itself, so it gives Sell and Review signals without anyone
tagging it. A holding linked to a pitch takes that pitch's stop and first target. One with no link has no levels and
is watched against its 200-day average only. Closing or deleting the holding removes its tag. Switching the mode off
removes the auto tags. Holdings and tags stay in the data directory; tests use made-up tickers.
`ABG_STOCKS_SIGNALS_AUTO_PORTFOLIO` sets the default; the switch on the page overrides it.

**ML scoring for any name** (`abg/stocks/ml_shadow.py`: `score_live`, `for_any`). The shadow run still scores
only the S&P core names the model learned on, and nothing about the frozen model changed. The run now also writes the
fitted model (`model.joblib`) and the scoring day's cross-section of raw inputs (`xsec.json`). When someone opens any
other name (a pitch page, a test pitch, a signal, or the box on the ML page), its 15 inputs are computed from its own
stored bars, ranked against that cross-section, and scored by the same model. The reading is:
- cached per name for the scoring day and model version;
- logged once in `live_log.jsonl`, so it can be judged 21 sessions later;
- always flagged out of sample, with the reasons (outside the trained names, under the $5 or $20M-a-day floor, short
  history), and never counted for or against a test pitch.
A name with fewer than 126 sessions of bars, or whose last bar is not the scoring day, reads "not in data".

**The ML page** (`#/ml`, `GET /api/stocks/ml`, `abg/api/static/daisy/ml.js`). One page with: what the model is and
which inputs move its scores most; the walk-forward history (`history.json`: refit each January on closed months,
one row per month end, before costs) by period, by year, rolling 12 months and by score group; the live shadow
record; today's scores with their spread; and the names scored live. Tables download as CSV. The history is labelled
a back-test and the study's after-cost figures (docs/26) stay the headline. Every number is computed in Python.

To fill it on the test server, run the shadow model once outside the live pass:
`cd ~/abg-next && .venv/bin/python scripts/ml_shadow.py --history`

## 11. Added Dec 3: the live look at tagged names

Toluwani asked for rules that read live data as well as closes. The tested rules still act on the close (a rule
change needs a before-and-after back-test and his yes), so the first step only **reports**.

**What it does** (`abg/stocks/signals.py`: `check_tag_live`, `check_signals_live`, `alpaca_snapshots`). Every 15
minutes from 9:35 AM to 4:00 PM ET (`ABG_STOCKS_SIGNALS_LIVE_MINUTES`), each tagged name that has a stop, target or
trigger is compared with its live price and today's range. A level that has been touched is logged once a day per
tag as "Live: at the stop", "Live: at the target" or "Live: through the trigger". It changes no tag, makes no
trade, feeds nothing to the paper tracker and posts only to the dashboard. Prices come from Alpaca's snapshot
endpoint (read-only market data, the `iex` feed, which is real time on the free plan but is one exchange, so a
thin name's range can be narrower than the tape). Only a trade from today counts; otherwise the name reads as no
price today. Without Alpaca keys it falls back to the desk's own quote feed.

**It starts off.** The switch is on the Signals page ("Live look"), or `ABG_STOCKS_SIGNALS_LIVE=true`. "Look now"
runs one look on demand (`POST /api/stocks/signals/check-live`, admin).

**The record** (`live_vs_close`, shown under the switch). Each live line is paired with the close rule's call for
the same tag and day: agreed, not agreed (the price came back before the close), or waiting. This is a count, not
a back-test. It is the evidence for whether acting before the close would have helped; the test of that as a rule
is the registered live-price batch in docs/29.

## 12. Added Dec 3: the horizon slider on the thesis page

Toluwani asked for a second chart under the bull and bear paths, with a slider for the time period. The first chart
is unchanged (the thesis's own horizon, 21 sessions when the plan has none).

**What it shows** (`station.cone`, payload key `scenarios.cone`, drawn by `coneBlock` in `views2.js`). For every
horizon from 5 to 126 sessions, the 80th, 50th and 20th percentile of the stock's own overlapping moves of that
length over the last 504 windows, applied to the last close, with the same stress widening as the main range. The
slider (and the 1 week, 1 month, 3 months, 6 months buttons) moves a marker along those three curves and reads out
the bull, base and bear prices, how often the stock rose over that many sessions, and how many separate stretches
that rests on. Every point is computed in Python; the page only places them.

**Honest labels.** The range was calibration-tested at 5, 21 and 63 sessions only (59.9%, 58.7% and 55.3% inside,
docs/27 R8). At those horizons the readout says "tested" with its number. At any other horizon up to 63 it says
"untested at exactly N sessions" and quotes the three tested ones. Beyond 63 it says untested and how few separate
stretches it rests on (4 at 126 sessions). The same fix was applied to the first chart: a thesis with a 7- or
10-session horizon used to carry the 21-session "tested" label, and now reads untested at that horizon.

## 13. Day desk and Swing desk (Dec 3 2026)

The terminal's look and navigation do not change. The Bots page (`#/bots`) gains two tabs, `#/bots/day` and
`#/bots/swing`, fed by one read-only route, `GET /api/research-bot/desks` (`abg/research_bot/desks.py`).
Each desk shows today's paper signals and paper result, whether anything is armed, its strategies, and what has
been tested: the edge-search batches on the Day desk, the registered research books with each arm's verdict, Sharpe
and gap to the 1.2 goal on the Swing desk. Nothing is armed until a strategy passes every bar and its paper weeks,
so the loss limit and the kill switch read "not armed" and no control exists yet; an intraday chart and live bot
signals are not built. A book that has not run reads "registered, not run yet". Paper only.
Books on the Signals page: the Signals payload gains `book_signals` (the paper signals every bot strategy made in
the last 7 days, each naming its book and desk, marked untested while the strategy is research) and the page shows
them under "From the books". Read-only: it writes nothing and places no order. It is empty until a strategy runs on
live bars, which none does yet.
Signal cards (Dec 3, Toluwani's yes): every close-rule line in the Signals log gains a `card` (payload key added),
shown under "What to do": the action, entry and a do-not-chase level (half an average daily range past the close),
stop, target, reward to risk, time limit and why. Levels come from the tag; a missing stop (2 average ranges under
the entry) or target (the pitch desk's minimum reward to risk) is filled in and marked suggested. Sell, cut and
review cards show the level crossed. Live-look lines get no card. Untested as a strategy. The "From the books" table
also shows each bot signal's target and time limit.

### Kept books on the Swing desk (Dec 4 2026)

Toluwani set a Sharpe of 1.0 as the floor for keeping a book on paper (1.2 stays the goal, and is not a ceiling) and
kept the month-end flow mix. `desks()` adds `keep_floor` and `kept`: for each book in `<data>/research/paper/` its
back-test numbers as stored by its batch, the forward paper record from `scripts/paper_track.py`, the next trade
window, a growth curve and a one-year Monte Carlo fan (2,000 paths drawn in 21-session blocks from the book's own
stored back-test days, fixed seed, so the same data always draws the same fan). The section says in words that the
books failed their own pass bars and are not tested on the holdout. Paper only: nothing here places an order.


## The Lab (`#/lab`, added Dec 4 2026, test site)
One page for every strategy test whose result file is on the server (`abg/research_bot/lab.py`, route
`/api/research-bot/lab`). It is read-only towards the tests: each registered verdict is shown as its own script stored it.

- **Your goals.** Sliders for the Sharpe goal and the worst drop allowed, and a "must beat SPY" switch. They change the
  rating, the order and the colours only. They never change a pass bar or a verdict.
- **Rating, A to F** (0 to 100): 40 Sharpe against the goal, 20 steadiness across the two halves, 15 t against today's
  trial-ledger bar, 15 worst drop against the limit, 10 beating SPY over the same years. A part that is not in data
  scores 0 and is listed. A failed final exam caps the grade at D, and an A is given only to a test that meets every
  goal set on the page. The rating is a reading aid and is **untested** as a
  predictor.
- **Why it worked or did not.** Sentences built only from the stored numbers and checks, plus the holdout result where one
  exists (shown for honesty, never used to pick or reweight).
- **Projection.** A standard error on the Sharpe, rough odds of the goal (they ignore the number of trials, and say so),
  and the Monte Carlo fan and growth line where the test stored a daily series.
- **Try an idea.** A text box that adds a line to `<data>/research_bot/lab_requests.jsonl` with status "waiting for
  approval". An admin approves or denies it. Approval does not run anything: the idea is then written as a rule with
  pass bars, registered in docs/29 with a fingerprint and counted as a trial, and only then run.

## Paper order book (internal, Dec 4 2026)

Toluwani asked for the paper desk to keep paper orders now, inside DAISY, with the Alpaca paper bot left for later.
`scripts/paper_orders.py` turns the forward paper record of the three kept ETF books (tlt_month_end, rebal_flow_ls,
blend_flow_long) into a $100,000 paper account each: at every close it compares the shares the rule wants for the next
session with the shares held, and a gap over 0.5% of the account becomes an order filled at that close, the same close
the back-tests trade on, with the tested cost per side beside it. The account value follows `paper_track.py`'s own
daily return after costs, and the script refuses to write if its rebuilt mix return differs from the tracker's by more
than 1e-9. **No order is sent to Alpaca or any broker**; the script only reads the calendar and daily bars. It writes
`<data>/research/paper/orders_<book>.json`, and the Swing desk shows the accounts and the latest orders under "Kept
books" (payload key `kept[].orders`, added; None when the file is missing). The stock-pool books are left out because
they did not hold up on the holdout. These accounts are a few sessions old: they say nothing yet about the rules.
Untested as anything but bookkeeping. Research, not advice.

### Decision log and running loss test (docs/30 change 2; Toluwani's yes, Dec 4 2026)

The paper record used to be rebuilt from bars on every run, which makes it a back-test of frozen code. From Dec 4
`scripts/paper_orders.py` also appends to `<data>/research/paper/decisions.jsonl` what each kept ETF book will hold in
the session after next. Every rule fixes that from data up to the last finished close, and the trade for it happens at
the next close, so the line exists before the trade. Lines carry the time written, the code commit, the closes used
and a hash chained to the line before; none is ever rewritten. Each later run checks the rebuilt record against the
lines written at the time. A disagreement or a broken chain is a flag on the Swing desk. A line written after its trade
close is kept, marked late and not counted. Sessions before the log began (Dec 1 to the first logged session) stay
"rebuilt", and the page says how many of each. The head hash is printed on every run; note it in the weekly handoff.

The old kill band (12-month Sharpe two standard errors under the back-test) almost never fires. Added beside it: a
one-sided CUSUM on each book's daily return over T-bills, in units of its own daily volatility before tracking began.
It expects half the back-test Sharpe (HAIRCUT 0.5), with reference value half of that, and a limit set by a seeded
simulation so a book truly earning the haircut Sharpe trips about 1 time in 10 over three years. What it can and
cannot do, from the same simulation: a book with no edge at all is caught about 1 to 2% of the time in one year and
21 to 33% in three; a book losing at Sharpe -0.5 about 3 to 6% in one year and 49 to 64% in three. Daily returns
cannot separate a small edge from none in weeks; the test catches a book that is clearly broken, and the window-loss
and drawdown stops stay. A trip is a flag for Toluwani, not an automatic action. Untested as a rule.

### Live paper values and a page per paper book (Toluwani, Dec 4 2026)

`abg/research_bot/paper_live.py`, display only. `GET /api/research-bot/paper/live` marks the shares each paper account
already holds to live prices (Alpaca IEX snapshots plus today's 5-minute bars, one call per half minute): value now,
today's gain or loss and a 5-minute line. The accounts still trade only at the close by the tested rules; a held
symbol with no live trade reads "not in data". `GET /api/research-bot/paper/book/<id>` feeds the page `#/bot/paper/<id>`,
reached from the book's name on the Swing desk: the money (live line and daily closing value), the Lab rating and its
parts, the plain-English why, back-test and exam status, every paper order, the decision-log and loss-test checks,
and the one-year fan. Sharpe by window (this year, last year, 5 and 10 years) reads "not in data" until
`scripts/sharpe_windows.py` output is stored for the kept books. Neither route is on the Present-mode path.

**Correction, Dec 4 2026.** The Kept books section said the month-end flow mix and its parts had "not been tested on
the holdout". That was wrong: tlt_month_end and rebal_flow_ls were inside the one blend_v6 holdout look as parts. Each
kept row now carries `seen_in_holdout` (the parts' Sharpes in that look beside SPY's, read from holdout_v6.json), the
labels and the page say so, and the back-test Sharpe table on a book's page carries the same warning. The numbers are
shown; they are still never used to pick or size anything.

### A paper account for every tracked book (Toluwani, Dec 4 2026: "start live paper trading with the best strategies so far")

Every book `scripts/paper_track.py` follows now has a $100,000 paper account, not only the three ETF books. A book
without an order book of its own gets an account that compounds the tracker's own daily returns after costs from the
tracking start (the close before Dec 1 2026), so its value cannot disagree with the tracked record. Books the tracker
follows that are not in the kept list appear on the Swing desk as watch rows built from their record. Live marks:
the ETF books are marked from their shares; any other book is marked only when `<data>/research/paper/holdings_<book>.json`
(`{"as_of": <last tracked close>, "weights": {symbol: weight}}`) is stored for the last tracked close, as the weighted
move of each holding from its last close. Holdings with no live trade count as flat, and below 90% of gross holdings
priced the live value reads "not in data". No holdings file, or a stale one, means no live guess. Display only.
`GET /api/research-bot/paper/book/<id>` also returns `edge` (from `<id>_edge.json`) and `paper_clean`.

### Alpaca paper mirror (Toluwani's choice, Dec 4 2026: "Dry run today, send from Monday")

`scripts/paper_alpaca.py` mirrors the three kept ETF books' close orders to the Alpaca **paper** account. The paper host
is fixed in the code, the script never reads ABG_BROKER or ABG_ALPACA_LIVE, and it refuses a key id that does not start
with PK. It is a dry run unless both `--send` and `ABG_PAPER_SEND=yes` are given. Each rule fixes its holding for the
session after next from the last finished close, so the order for the next close is known the evening before and goes
in as a market-on-close order, whole shares. One paper account holds all books: `alpaca_slices.json` records each
book's shares per symbol, one net order per symbol is sent, and a fill is shared back to the books that asked for it.
A slice is the book's internal account times `--scale` (default 0.25 for a $100,000 paper account; scale 1 needs about
$400,000). Before any send: kill switch file `ALPACA_STOP`, account active, day loss above -3%, a book down more than
8% only reduces, no order above 1.25 times the most its book may hold (1x its slice; 2x for the mix), Alpaca's positions equal the slices, the buys fit the buying
power. Sent orders carry `daisy-<close>-<symbol>` ids so a rerun never sends twice. The next run looks up each sent
order, updates the slices from the fill and records Alpaca's fill price against the internal fill in
`alpaca_reconcile.json`. A dry run writes `alpaca_plan.json` and keeps `alpaca_slices_dry.json` as if each plan had
filled, with `tracking_gap` (the slice against the internal shares, as a share of the slice). Since Dec 23 2026
`paper_orders.py` makes the dry plan every night (unless `ABG_PAPER_SEND=yes`), and each plan first compares the slices with
the internal books at the close just traded (`match`, one line per close in `alpaca_match.jsonl`; a share plus 3% of the slice
is allowed). When the net position must cross from long to short, only the close to flat goes that day and the rest a day
later, so that night reads as a mismatch. Send after 7:00 PM ET: Alpaca rejects
close orders submitted between 3:50 and 7:00 PM ET, so the 5:15 PM run cannot be the sender. The limits are settings, untested as rules. Test site only; the live site and the fund's real holdings are not involved. Research, not advice.

### Voiding a decision line (Dec 4)

The decision log is never edited. A line written from an unfinished bar (a tracker run during market hours on Dec 4)
is cancelled by a later chained line `{"void": true, "voids_hash": ..., "reason": ...}`; both stay in the file and the
checks count only standing lines (`voided_lines` reports how many were cancelled).
`scripts/paper_orders.py void-partial YYYY-MM-DD` voids every standing line decided on that day and written before 16:20 ET.

### Discord posts for signals and bots (Dec 4, off by default)

Three settings, all in `.env` only: `ABG_STOCKS_SIGNALS_WEBHOOK_URL` (a channel for these posts alone; never committed),
`ABG_STOCKS_POST_SIGNALS=true` (signals-log lines after the daily pass, and new live-look lines) and
`ABG_STOCKS_POST_BOTS=true` (the bots' new paper signals, and the nightly paper accounts from `paper_orders.py`).
Each bot signal is posted once (keys kept in the desk store), at most 15 lines a message; a live-look line is new once a
day per tag and level. Every title carries `ABG_STOCKS_TAG`; untested books say so. Nothing here places an order.

### Live signal channels: stocks and NQ (Dec 7, off by default)

Toluwani's yes (Dec 7): strategies on paper post live to two Discord channels of their own, in DAISY's look:
🟡 heads-up (a setup is forming; never a trade) → 🟢/🔴 signal (entry, exit level = 1R, target or "no fixed target", size)
→ 🔵 update / closed (only what the written rules do; result in R after costs) → 📒 nightly signal log (scored in Python
from `<data>/research/live_signals/signals.jsonl`). Code: `abg/research_bot/live_signals.py` (posting, guardrails, log,
scorecard), `abg/research_bot/noise_live.py` (watcher), `scripts/live_signals.py` (tick, status, test-post, stop, start).

- **Stocks channel.** `noise_lev_long` (blend_v29's day leg) live on Alpaca IEX 5-minute bars of SPY/QQQ, traded through
  UPRO/TQQQ, exactly batch 29's rules (checks every half hour 10:00-15:30, out at the band or the close; tier "paper ·
  hindsight variant, cost-sensitive"). Note: with long only, the tested code exits only when a check closes at or below the
  upper band; the VWAP part of the stop never closes a trade, and the live watcher copies the tested code. The daily paper
  books (`scripts/paper_orders.py`, 17:15 ET weekdays since Dec 8 2026; was 22:40) post their orders after the close, with no heads-up.
  blend_v25a's single-stock picks post nightly from `scripts/paper_track.py` (after 16:20 ET): names it opens, closes or
  resizes by 0.5% or more, to trade at the NEXT close, once per decision (`posted_blend_v25a.json`).
- **NQ channel.** Posts nothing until a futures strategy passes the full protocol and goes on paper
  (`FUTURES_ON_PAPER` is empty; adding one needs his yes). Batches 46 and 48 closed. Live NQ data is still to be chosen.
- **Settings (.env only):** `ABG_LIVE_SIGNALS_STOCKS`, `ABG_LIVE_SIGNALS_STOCKS_WEBHOOK_URL`, `ABG_LIVE_SIGNALS_NQ`,
  `ABG_LIVE_SIGNALS_NQ_WEBHOOK_URL`, `ABG_LIVE_SIGNALS_STALE_SEC` (120). Both switches are off by default.
- **Guardrails:** `scripts/live_signals.py stop` (file `SIGNALS_STOP`) or the Alpaca paper kill switch mutes both
  channels; a post about a bar older than 120 s is kept in the log but never sent; every post says paper only and not
  financial advice; the script refuses the live data folder (posting from live needs a separate yes); webhook addresses
  are never printed or logged. Nothing here places an order.

**One channel per strategy (Dec 7, his yes; for trade copiers such as Alerio, which listen to one channel per route).**
`abg/research_bot/signal_bot.py`: a DAISY Discord bot (`ABG_LIVE_SIGNALS_BOT_TOKEN`, `ABG_LIVE_SIGNALS_GUILD_ID`, .env only;
permissions 93200) keeps categories 📈 Stock signals / 📉 NQ signals (made once a futures strategy is on paper) / 🗄 Signals
archive, a summary channel per desk (pinned strategy key, heads-ups, holds, nightly log) and one channel per posting
strategy (`live_signals.STRATEGIES`: DAY-NB, SWING-V25A, ETF-BOOKS). Strategy channels carry orders only, each with a plain
first line for a copier (`BUY TQQQ @ 92.46 | DAY-NB 1207-QQQ-1`, `CLOSE TQQQ @ 93.80 | DAY-NB 1207-QQQ-1`,
`BOOK CHANGES ...`), the detail in the embed. A book stopped on the paper tracker moves its channel to the archive at the
next sync (every 10 minutes from `tick`, or `scripts/live_signals.py channels`). Without the bot, posts go to the desk
webhooks as before. Copier caveats: DAY-NB has no resting stop (exit = the CLOSE order); Alerio routes futures, so stock and
ETF channels need a stock-capable copier; SWING-V25A's multi-name changes suit the Alpaca mirror better than a copier.
