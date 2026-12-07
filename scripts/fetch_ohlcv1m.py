#!/usr/bin/env python3
"""Build DAISY's local minute store from the Rrishab/OHLCV-1m Hugging Face dataset (Finnhub 1-minute
bars, 1992-2026, ~88 GB for everything).

It downloads one source file at a time, keeps only your universe, cleans it, stages it, and deletes the
raw file, so disk use stays near (one raw file + your filtered bars) instead of 88 GB. Re-running
resumes where it stopped (state in <out>/_state.json).

Examples
    # see what would be downloaded, no data pulled
    python scripts/fetch_ohlcv1m.py --universe sp500-history --dry-run

    # every stock ever in the S&P 500 since 1996, plus core ETFs, 2000 onward
    python scripts/fetch_ohlcv1m.py --universe sp500-history --start 2000-01 --out data/minute

    # a few names, a short window (good first test)
    python scripts/fetch_ohlcv1m.py --tickers AAPL,MSFT,SPY --start 2008-01 --end 2008-12

    # files you already downloaded with `huggingface-cli download`
    python scripts/fetch_ohlcv1m.py --source-dir ~/hf/OHLCV-1m/data --tickers-file mylist.txt

Then point DAISY at it:  ABG_MINUTE_DIR=data/minute  and add "minute" to ABG_PROVIDER_ORDER (or
ABG_HISTORY_ORDER) wherever you want it used - see docs/31-minute-store.md.

Needs:  pip install -e ".[parquet]" huggingface_hub    (yfinance for --splits confirmed, the default)
Speed:  pip install hf_transfer and set HF_HUB_ENABLE_HF_TRANSFER=1; an HF_TOKEN raises rate limits.
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

from abg.minute.clean import CleanConfig, CleanStats, clean_month  # noqa: E402
from abg.minute.store import (finalize_ticker, load_state, save_state, stage_frame,  # noqa: E402
                              stale_tickers, staged_tickers, write_qa)
from abg.minute.universe import add_universe_args, build_universe  # noqa: E402

log = logging.getLogger("fetch_ohlcv1m")
REPO = "Rrishab/OHLCV-1m"
MONTH_RE = re.compile(r"(\d{4})-(\d{2})\.parquet$")


# --------------------------------------------------------------------------- source files
def list_source(args, universe: set[str] | None) -> list[tuple[str, str]]:
    """(label, path-or-repo-file) pairs to process, in date order, filtered to --start/--end."""
    if args.source_dir:
        files = sorted(str(p) for p in Path(args.source_dir).expanduser().rglob("*.parquet"))
    else:
        from huggingface_hub import HfApi
        files = sorted(f for f in HfApi(token=os.environ.get("HF_TOKEN")).list_repo_files(args.repo, repo_type="dataset")
                       if f.endswith(".parquet"))
    monthly = [(f"{m.group(1)}-{m.group(2)}", f) for f in files if (m := MONTH_RE.search(f))]
    if monthly:
        out = [(lab, f) for lab, f in monthly if args.start <= lab <= args.end]
        log.info("monthly layout: %d files, %d in %s..%s", len(monthly), len(out), args.start, args.end)
        return out
    # per-ticker layout (data/<TICKER>-*.parquet): only the universe's files
    out = []
    for f in files:
        stem = Path(f).stem
        t = stem.split("-")[0].upper()
        if universe is None or t in universe:
            out.append((stem, f))
    log.info("per-ticker layout: %d of %d files match the universe", len(out), len(files))
    if not out:
        raise SystemExit(f"no usable parquet files found (saw {len(files)}; examples: {files[:5]})")
    return out


def source_symbols(universe: set[str]) -> list[str]:
    """Every spelling of the universe's symbols the source might use (BRK-B, BRK.B, BRK/B)."""
    out = set(universe)
    for t in universe:
        if "-" in t:
            out |= {t.replace("-", "."), t.replace("-", "/")}
    return sorted(out)


def fetch(args, path: str) -> Path:
    if args.source_dir:
        return Path(path)
    from huggingface_hub import hf_hub_download
    for attempt in range(4):
        try:
            return Path(hf_hub_download(args.repo, path, repo_type="dataset", cache_dir=args.cache_dir,
                                        token=os.environ.get("HF_TOKEN")))
        except Exception as e:  # network blips are common on 200+ MB files
            if attempt == 3:
                raise
            wait = 15 * (attempt + 1)
            log.warning("download of %s failed (%s); retry in %ds", path, e, wait)
            time.sleep(wait)
    raise RuntimeError("unreachable")


def process_file(local: Path, label: str, universe: set[str] | None, root: Path, stats: CleanStats,
                 rth_only: bool = False) -> set[str]:
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    dset = ds.dataset(str(local), format="parquet")
    names = dset.schema.names
    tcol = next((c for c in names if c.lower() in ("ticker", "symbol", "sym")), None)
    if tcol is None:
        raise SystemExit(f"{local.name}: no ticker column in {names}")
    # the source may write class shares as BRK.B or BRK/B; clean_month maps them all to BRK-B
    flt = None if universe is None else pc.field(tcol).isin(source_symbols(universe))
    touched: set[str] = set()
    for i, batch in enumerate(dset.to_batches(filter=flt, batch_size=2_000_000)):
        if batch.num_rows == 0:
            continue
        df = clean_month(batch.to_pandas(), stats)
        if rth_only:
            n = len(df)
            df = df[df["session"] == 1]
            stats.add("outside_rth_dropped", n - len(df))
            stats.rows_out -= n - len(df)
        stage_frame(df, root, f"{label}-{i:03d}")
        touched |= set(df["ticker"].unique())
    return touched


# --------------------------------------------------------------------------- splits
def yfinance_splits():
    try:
        import yfinance as yf
    except ImportError:
        return None

    def lookup(ticker: str) -> list[tuple[date, float]]:
        s = yf.Ticker(ticker).splits
        return [(ts.date(), float(v)) for ts, v in s.items() if v and v > 0]
    return lookup


# --------------------------------------------------------------------------- main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--out", type=Path, default=Path("data/minute"), help="store root (default data/minute)")
    add_universe_args(ap)
    ap.add_argument("--start", default="2000-01", help="first month YYYY-MM (default 2000-01)")
    ap.add_argument("--end", default="2099-12", help="last month YYYY-MM")
    ap.add_argument("--source-dir", help="read local parquet files instead of downloading")
    ap.add_argument("--cache-dir", default=None, help="HF download cache (default ~/.cache/huggingface)")
    ap.add_argument("--keep-raw", action="store_true", help="keep downloaded files (default: delete after use)")
    ap.add_argument("--splits", default="confirmed", choices=["confirmed", "report", "auto", "off"],
                    help="confirmed: adjust only jumps that match a yfinance split (default)")
    ap.add_argument("--dry-run", action="store_true", help="list what would be processed and stop")
    ap.add_argument("--resplit", action="store_true",
                    help="skip downloads; re-check splits on finished bars (works after --drop-staging; idempotent)")
    ap.add_argument("--finalize-only", action="store_true", help="skip downloads; rebuild every ticker from staging")
    ap.add_argument("--rth-only", action="store_true",
                    help="keep 09:30-16:00 ET bars only (drops pre/post market; roughly halves recent years on disk)")
    ap.add_argument("--min-free-gb", type=float, default=10.0,
                    help="stop cleanly (resumable) when free disk under --out drops below this (default 10)")
    ap.add_argument("--drop-staging", action="store_true",
                    help="delete the cleaned staging copy after finalizing (saves disk; later runs can't extend those tickers)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for flag in ("start", "end"):
        if not re.fullmatch(r"\d{4}-\d{2}", getattr(args, flag)):
            raise SystemExit(f"--{flag} must look like 2000-01")

    root = args.out = Path(args.out).expanduser()
    if args.resplit:
        return resplit_all(root, args)
    universe, renames = build_universe(args)

    touched: set[str] = set()
    if not args.finalize_only:
        work = list_source(args, universe)
        state = load_state(root)
        if universe is not None and state["done"]:
            new = sorted(universe - set(state.get("tickers", [])))
            if state.get("tickers") is not None and new:
                log.warning("%d tickers were not in this store's earlier runs (%s...): months already done "
                            "will NOT be re-read for them. Build them into a separate --out, or delete "
                            "_state.json to re-scan every month.", len(new), ", ".join(new[:8]))
        if universe is not None:
            state["tickers"] = sorted(universe | set(state.get("tickers", [])))
        todo = [(lab, f) for lab, f in work if f not in state["done"]]
        log.info("%d files to process (%d already done)", len(todo), len(work) - len(todo))
        if args.dry_run:
            for lab, f in todo[:20]:
                print(lab, f)
            if len(todo) > 20:
                print(f"... and {len(todo) - 20} more")
            print(f"universe: {'ALL' if universe is None else len(universe)} tickers")
            return 0
        total = CleanStats()
        for n, (lab, f) in enumerate(todo, 1):
            free_gb = _free_gb(root)
            if free_gb < args.min_free_gb:
                log.error("only %.1f GB free under %s (limit %.0f GB): stopping before %s. Nothing is lost; "
                          "free space or lower --min-free-gb, then re-run the same command.", free_gb, root,
                          args.min_free_gb, lab)
                return 3
            t0 = time.time()
            local = fetch(args, f)
            st = CleanStats()
            got = process_file(local, lab, universe, root, st, args.rth_only)
            touched |= got
            total.merge(st)
            if not args.source_dir and not args.keep_raw:
                _delete_cached(local)
            state["done"].append(f)
            save_state(root, state)
            log.info("[%d/%d] %s: %s rows in, %s kept, %d tickers (%.0fs)", n, len(todo), lab,
                     f"{st.rows_in:,}", f"{st.rows_out:,}", len(got), time.time() - t0)
        if total.reasons:
            log.info("row fixes this run: %s", dict(total.reasons))

    lookup = None
    if args.splits == "confirmed":
        lookup = yfinance_splits()
        if lookup is None:
            log.warning("yfinance not installed: splits will be reported, not adjusted (pip install yfinance)")
    # also pick up names staged by an earlier run that stopped before finalizing them
    tickers = staged_tickers(root) if args.finalize_only else sorted(touched | set(stale_tickers(root)))
    log.info("finalizing %d tickers", len(tickers))
    rows = []
    for i, t in enumerate(tickers, 1):
        rows.append(finalize_ticker(root, t, CleanConfig(), args.splits, lookup, keep_staging=not args.drop_staging))
        if i % 50 == 0:
            write_qa(root, rows)
            log.info("finalized %d/%d", i, len(tickers))
    qa = write_qa(root, rows)
    if renames and rows:
        have = {r["ticker"] for r in rows}
        both = [f"{a}->{b}" for a, b in renames if a in have and b in have]
        if both:
            log.info("renamed companies stored under both symbols (merge if you need one series): %s", ", ".join(both))
    _summary(qa)
    return 0


def resplit_all(root: Path, args) -> int:
    from abg.minute.store import resplit_ticker
    lookup = yfinance_splits()
    if lookup is None:
        raise SystemExit("--resplit needs yfinance (pip install yfinance)")
    qa_path = Path(root) / "qa_report.csv"
    qa = pd.read_csv(qa_path) if qa_path.exists() else pd.DataFrame(columns=["ticker"])
    rows = {r["ticker"]: r for r in qa.to_dict("records")}
    tickers = sorted(p.stem for p in (Path(root) / "bars").glob("*.parquet"))
    if args.tickers:
        keep = {t.strip().upper() for t in args.tickers.split(",")}
        tickers = [t for t in tickers if t in keep]
    fixed = 0
    for i, t in enumerate(tickers, 1):
        out = resplit_ticker(root, t, lookup, CleanConfig(), rows.get(t))
        fixed += out.pop("resplit_new")
        rows[t] = {**rows.get(t, {"ticker": t}), **out}
        if i % 100 == 0:
            log.info("re-checked %d/%d tickers, %d splits newly applied", i, len(tickers), fixed)
    pd.DataFrame(list(rows.values())).sort_values("ticker").to_csv(qa_path, index=False)
    log.info("re-checked %d tickers, %d splits newly applied", len(tickers), fixed)
    _summary(qa_path)
    return 0


def _free_gb(root: Path) -> float:
    import shutil
    p = Path(root)
    while not p.exists():
        p = p.parent
    return shutil.disk_usage(p).free / 1e9


def _delete_cached(local: Path) -> None:
    """Remove a downloaded file from the HF cache (the snapshot entry is a symlink to a blob)."""
    try:
        target = local.resolve()
        local.unlink(missing_ok=True)
        if target != local:
            target.unlink(missing_ok=True)
    except OSError as e:
        log.debug("could not delete %s: %s", local, e)


def _summary(qa_path: Path) -> None:
    if not qa_path.exists():
        print("nothing new to finalize")
        return
    qa = pd.read_csv(qa_path)
    if qa.empty:
        print("no tickers finalized")
        return
    print(f"\nQA report: {qa_path}  ({len(qa)} tickers)")
    print(f"  median % trading days missing: {qa['pct_days_missing'].median():.2f}")
    worst = qa.sort_values("pct_days_missing", ascending=False).head(10)
    print("  most gaps:", ", ".join(f"{r.ticker} {r.pct_days_missing:.0f}%" for r in worst.itertuples()))
    if "split_jumps_unexplained" in qa:
        odd = qa[qa["split_jumps_unexplained"].astype(object).fillna("") != ""]
        if len(odd):
            print(f"  {len(odd)} tickers have split-like jumps that were NOT adjusted - check them:",
                  ", ".join(odd["ticker"].head(15)))


if __name__ == "__main__":
    raise SystemExit(main())
