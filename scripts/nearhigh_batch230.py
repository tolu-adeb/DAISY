"""Batch 230 of the Dec 24 2026 second round (liquid names and ETFs, real costs). Every rule, the expectation and the
shared grading are in scripts/liquid_round222.py (BATCHES["batch230"]); this file only names the batch for the runner.

  cd ~/abg-next && .venv/bin/python scripts/nearhigh_batch230.py fingerprint | fetch | run | selftest
Writes research/books/batch230.json and batch230_<book>.csv. Research, not advice.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import liquid_round222 as L  # noqa: E402

if __name__ == "__main__":
    L.main("batch230")
