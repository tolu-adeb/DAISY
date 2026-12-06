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
separate `--out`. `--drop-staging` saves disk once you are done for good.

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
