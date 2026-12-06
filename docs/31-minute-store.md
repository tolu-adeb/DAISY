# 31 - Minute store (OHLCV-1m history)

A local archive of 1-minute bars for backtests and research, built from the
[`Rrishab/OHLCV-1m`](https://huggingface.co/datasets/Rrishab/OHLCV-1m) Hugging Face dataset
(Finnhub-sourced, 1992 to early 2026, ~88 GB for everything). DAISY reads it through the opt-in
`minute` provider.

## What you get

```
data/minute/
  bars/<TICKER>.parquet     cleaned bars: ts (UTC), open, high, low, close, volume, session (0 pre / 1 RTH / 2 post)
  qa_report.csv             one row per ticker: coverage, every fix by reason, split decisions
  _staging/<TICKER>/...     row-cleaned, never split-adjusted copy; bars/ is rebuilt from it
  _state.json               which source files are done (resume)
```

## Build it

```bash
pip install -e ".[parquet,yfinance]" huggingface_hub hf_transfer
export HF_HUB_ENABLE_HF_TRANSFER=1          # much faster downloads; HF_TOKEN optional

# 1. look before you pull
python scripts/fetch_ohlcv1m.py --universe sp500-history --dry-run

# 2. small test first (one year, three names)
python scripts/fetch_ohlcv1m.py --tickers AAPL,MSFT,SPY --start 2008-01 --end 2008-12

# 3. the real run: every stock that was ever in the S&P 500 since 1996, plus core ETFs, 2000 onward
python scripts/fetch_ohlcv1m.py --universe sp500-history --start 2000-01
```

Run it under `tmux`/`screen` on the VPS - the full pass downloads every monthly file once (most of the
88 GB) even though it keeps only your tickers. Raw files are deleted after use; free disk needed is
roughly one raw file plus 2x your filtered bars (staging + bars). Stop any time and re-run the same
command to resume; names staged before a stop are finalized on the next run. Adding a later date
range re-finalizes the affected tickers from staging, so splits are never applied twice. Adding
*tickers* to a store does not re-read months already done (the run warns): build extra names into a
separate `--out`. The run stops cleanly (and resumes later) when free disk drops below `--min-free-gb`
(default 10), so a full disk can't take the sites down. `--drop-staging` saves disk once you are done for good. `--rth-only` keeps 09:30-16:00 ET bars only (pre/post market
dropped at download; use one mode per store). With `--splits confirmed`, known yfinance splits drive the
adjustment: an overnight ratio within 25% of the split factor is adjusted by the exact factor (TSLA's
2020 5:1 split came with a +12% morning), a ratio near 1 means the source already adjusted it, and
anything else is noted and left alone.

Universe options: `--tickers`, `--tickers-file`, `--universe sp500-current | sp500-history | all`;
the core ETF list (SPY, QQQ, IWM, sector SPDRs, TLT, GLD...) is added unless `--no-etfs`.

## Use it in DAISY

```bash
ABG_MINUTE_DIR=data/minute
ABG_HISTORY_ORDER=minute,yahoo,polygon     # only in the env you backtest from
ABG_MINUTE_RTH_ONLY=true                   # default: 09:30-16:00 ET bars only
```

Serves `1m 5m 15m 30m 1h` (hour bars start on the half hour) and `1d 1wk 1mo` built from RTH bars.
The dump ends in early 2026, so **do not put `minute` first in the live VPS order** - the stock desk
would see stale prices. Use it from a research/backtest env, or `source="minute"` explicitly.

In Python:
```python
from abg.minute.store import read_bars, resample
bars = read_bars("data/minute", "AAPL", "2008-09-01", "2008-10-31")   # ET index, RTH
five = resample(bars, "5m")
```

## What the cleaner does (and counts in qa_report.csv)

Per file (`clean_month`):
| fix | why |
|---|---|
| `bad_price` drop | NaN/zero/negative close; a bad open/high/low falls back to close |
| `negative_volume` drop, NaN volume -> 0 | |
| `high_low_repaired` | high/low reset to the max/min of O/H/L/C |
| `off_minute_floored` | stamps like 11:00:30 floored to the minute |
| `closed_day` drop | weekends, NYSE holidays and one-off closures (9/11, Sandy, state funerals) |
| `outside_hours` drop | before 04:00 or from 20:00 ET |
| `duplicate` drop | same ticker + minute; last one wins |

Per ticker, full history (`clean_ticker`):
| fix | rule |
|---|---|
| `duplicate_across_files` | same minute in two source files |
| `spike_close_dropped` | one bar whose close jumps >= max(8%, 25x typical 1-min move) and the next bar reverts - a bad print |
| `wick_clipped` | high/low more than max(5%, 20x typical bar range) beyond the body is clipped to the body |
| splits | overnight jumps sitting on a split ratio (2, 3, 1.5, 1/10...) are detected; with `--splits confirmed` (default) only those matching a yfinance split within 5 days are back-adjusted (prices / factor, volume x factor). Others are listed in `split_jumps_unexplained` - read them. |

If the source is already split-adjusted there are no jumps and nothing changes. Prices are never
dividend-adjusted.

## Known caveats - read before trusting a backtest

- **Licence and provenance are unknown.** The dataset is a re-upload of a Finnhub dump with no stated
  licence. Fine for personal research; don't redistribute or sell anything built on it.
- **Adjustment status is undocumented.** The split check above protects you either way; spot-check a
  few known splits (AAPL 2020-08-31 4:1, TSLA 2020-08-31 5:1, NVDA 2024-06-10 10:1) in the QA report.
- **Survivorship.** `sp500-history` includes names that left the index, but only if Finnhub carried
  them; dead companies are often missing. Check `days_missing` / `longest_missing_run`.
- **Renamed tickers** (FB->META etc.) may be stored under both symbols; the run log lists pairs.
  Ticker *reuse* (a symbol later given to another company) is not detected - a long gap followed by a
  different price level is the tell.
- **Early years are thin.** Before ~2003 many names have sparse minutes and almost no extended-hours
  trading; prices were quoted in fractions until 2001. Judge strategies on RTH bars, and check
  `thin_days` and `rth_bars_per_day_median` before using a ticker's early history.
- **A missing minute means no trade, not a zero.** Don't forward-fill volume; if a strategy needs a
  regular grid, forward-fill close only and set volume to 0.
- **Cross-check before relying on it:** compare `resample(..., "1d")` closes with DAISY's daily
  provider for a handful of names; differences beyond a cent or two on most days point at an
  adjustment or symbol problem.

## Quote bars (bid / ask / spread)

OHLCV-1m has no quotes. `scripts/fetch_quotes.py` builds 1-minute NBBO quote bars from Alpaca or
Massive into the same store:

```
data/minute/quotes/<TICKER>.parquet   ts, bid, ask, mid, spread, spread_twa, spread_bps_twa,
                                      bid_size, ask_size, n_quotes, session
data/minute/quotes_qa.csv             days fetched, median / p90 RTH spread in bps, % minutes with no update
data/minute/_qstaging/<TICKER>/<day>.parquet   one file per fetched day (resume + rebuild)
```

| source | keys (.env) | history | cost / limits |
|---|---|---|---|
| `alpaca` | `ABG_ALPACA_KEY_ID`, `ABG_ALPACA_SECRET_KEY` | 2016-01 on | free plan is fine for history; 200 calls/min, 10k quotes per call |
| `massive` | `ABG_POLYGON_API_KEY` (+ `ABG_POLYGON_BASE_URL`) | 2003-09-10 on | Stocks Advanced ($199/mo) needed for quotes; 50k per call, no rate cap |

```bash
# small test
python scripts/fetch_quotes.py --source alpaca --tickers AAPL,SPY --start 2024-01-01 --end 2024-01-31
# spread history for the current S&P 500, 3 sampled days a month since 2016
python scripts/fetch_quotes.py --source alpaca --universe sp500-current --days-per-month 3 --workers 4
# deeper history on one month of Massive Advanced
python scripts/fetch_quotes.py --source massive --universe sp500-current --start 2004-01-01 --days-per-month 3 --workers 8
```

**Size is the constraint, not money.** A liquid name prints 100k-5M quote updates a day, so every
day of SPY is hundreds of API pages. Sample with `--days-per-month` (spreads move with regimes, not
minute to minute) and fetch full days only for the names and windows a study really needs.
`--dry-run` prints the ticker-day count first. `--hours edges` downloads only 09:30-10:00 and 15:30-16:00 (when the tradebook
fills; about a tenth of the calls) and `--hours rth` the regular session; a store keeps one hours mode
(`_quote_hours.txt`). With `edges`, `quotes_qa.csv` medians describe the open and close, which are wider
than midday: a conservative cost. Failed days are logged and retried on the next run.

**What the builder does:** drops quotes with no bid/ask, crossed quotes (ask < bid), stubs wider than
10% of mid (`--max-spread-pct`), weekend/holiday stamps and anything outside 04:00-20:00 ET; keeps
locked quotes. The prevailing quote is sampled every second and carried forward within a day only,
so `spread_twa` / `spread_bps_twa` are true time-weighted averages. `n_quotes = 0` means the quote
was carried over unchanged.

**Using it:**
```python
from abg.minute.store import read_bars
from abg.minute.quotes import read_quotes, join_bars_quotes
df = join_bars_quotes(read_bars("data/minute", "AAPL", "2024-01-02", "2024-01-31"),
                      read_quotes("data/minute", "AAPL", "2024-01-02", "2024-01-31"))
cost_bps = df["spread_bps_twa"] / 2      # half-spread paid crossing the market, per side
```
Quote prices are as quoted (unadjusted): join them to trade bars only over windows without a split,
or divide by the split factor yourself. Sampled days leave NaN quote columns on other days - fall
back to a per-ticker median spread from `quotes_qa.csv` for those.

## Measured costs in backtests (`abg/minute/costs.py`)

`SpreadCosts` turns the quote bars into a cost per side: **half the time-weighted spread**
(`spread_bps_twa / 2`). For each ticker-day it uses that day's quote bars ("measured"; by default the
first 5 regular-hours minutes, because the tradebook fills at the open), else the ticker's median from
`quotes_qa.csv` ("ticker_median", days that were not sampled), else the config's flat
`slippage_bps` ("flat", no quotes at all). `extra_bps` adds market impact on top. A spread in bps is
the same before and after a split, so unadjusted quotes are fine here.

The stock tradebook uses it only when switched on (default off, so no rule changes):

```yaml
costs:
  commission_bps: 1.0
  slippage_bps: 5.0          # still the cost for names with no quotes
  spread_model:
    enabled: true
    dir: data/minute         # or ABG_MINUTE_DIR
    at: open                 # open | close | day
    open_minutes: 5
    extra_bps: 0.0
```

The run result gains `cost_sources` ({"measured": n, "ticker_median": n, "flat": n}): report how much
of a backtest's cost was actually measured. Turning it on for a kept book or the pass rule is a rule
change: before/after back-test and Toluwani's yes first.

Other scripts (`scripts/*_batch*.py`, `alpha_study.py`...) use a flat `slippage_bps + commission_bps`;
they can call `SpreadCosts(root).frac(ticker, day)` per fill instead.
