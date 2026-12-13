"""docs/30 changes 4 and 7: the run guard (code + data provenance, committed ledger) and the cost stress report."""
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cost_stress as CS  # noqa: E402
import run_guard as RG  # noqa: E402


def _repo(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    (tmp_path / "batch.py").write_text("SPEC = {}\n")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=tmp_path, check=True)
    return tmp_path


def test_ledger_never_drops_below_its_seed_of_178():
    rows = RG.read_ledger()
    assert RG.trials() >= 178                     # seeded at 178 on Dec 4; every batch only adds
    assert len({r["spec_fingerprint"] for r in rows if r["spec_fingerprint"]}) == len([r for r in rows if r["spec_fingerprint"]])


def test_clean_check_ignores_untracked_and_root_logs(tmp_path):
    root = _repo(tmp_path)
    (root / "run.log").write_text("log")
    (root / "new.txt").write_text("untracked")
    assert RG.dirty_files(root) == []
    (root / "batch.py").write_text("SPEC = {'changed': 1}\n")
    assert RG.dirty_files(root) == ["batch.py"]
    with pytest.raises(RG.GuardError):
        RG.require_clean(root)


def test_provenance_changes_with_data_and_code(tmp_path):
    root = _repo(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    (data / "spy.csv").write_text("a,1\n")
    p1 = RG.provenance(root / "batch.py", RG.data_files(data, ["*.csv"]), base=data, root=root)
    (data / "spy.csv").write_text("a,2\n")
    p2 = RG.provenance(root / "batch.py", RG.data_files(data, ["*.csv"]), base=data, root=root)
    assert p1["data_sha256"] != p2["data_sha256"] and p1["combined"] != p2["combined"]
    assert p1["inputs"][0]["path"] == "spy.csv" and p1["clean"]


def test_ledger_refuses_reruns_and_keeps_count(tmp_path):
    led = tmp_path / "ledger.csv"
    row = RG.record("b20", Path("x.py"), "aaaa", 4, "laptop", None, path=led)
    assert row["trials_after"] == 4
    RG.record("b21", Path("y.py"), "bbbb", 2, "laptop", None, path=led)
    assert RG.trials(led) == 6
    with pytest.raises(RG.GuardError):
        RG.record("b20", Path("x.py"), "cccc", 1, "laptop", None, path=led)
    with pytest.raises(RG.GuardError):
        RG.assert_not_run("b22", "bbbb", path=led)


def test_cost_stress_scales_costs_and_finds_break_evens():
    idx = pd.bdate_range("2010-01-01", periods=2520)
    rng = np.random.default_rng(0)
    gross = pd.Series(rng.normal(0.0004, 0.005, len(idx)), index=idx)
    cost = pd.Series(0.0001, index=idx)
    rf = pd.Series(0.0, index=idx)
    st = CS.stress(gross - cost, cost, rf)
    s = {k: v["sharpe"] for k, v in st["by_cost_multiple"].items()}
    assert s["1x"] > s["2x"] > s["3x"]
    assert st["by_cost_multiple"]["2x"]["cost_pa"] == pytest.approx(2 * 0.0001 * 252)
    ex1 = float((gross - cost).mean())
    assert st["break_even"]["zero_excess"] == pytest.approx(1 + ex1 / 0.0001)
    h = st["break_even"]["halves_sharpe"]
    half_sharpe = CS._sharpe(CS._at(gross - cost, cost, h))
    assert half_sharpe == pytest.approx(s["1x"] / 2, abs=1e-3)


def test_cost_from_rerun_and_turnover():
    idx = pd.bdate_range("2020-01-01", periods=5)
    a, b = pd.Series([0.01] * 5, index=idx), pd.Series([0.0102] * 5, index=idx)
    assert CS.cost_from_rerun(a, b).iloc[0] == pytest.approx(0.0002)
    assert CS.cost_from_turnover(pd.Series([2.0] * 5, index=idx), 5).iloc[0] == pytest.approx(0.001)


def test_short_series_reads_not_in_data():
    idx = pd.bdate_range("2020-01-01", periods=100)
    z = pd.Series(0.0, index=idx)
    assert CS.stress(z, z, z)["note"] == "not in data"


def test_credit_gives_trials_back_only_with_a_docs_note(tmp_path):
    import pytest
    import run_guard as RG
    led = tmp_path / "ledger.csv"
    RG.record(name="a", script=Path(RG.__file__), spec_fingerprint="f1", trials_added=5, where="x", provenance=None, path=led)
    with pytest.raises(RG.GuardError):
        RG.credit("c", 2, "no reason", path=led)
    with pytest.raises(RG.GuardError):
        RG.credit("c", 0, "docs/29 x", path=led)
    RG.credit("c", 2, "docs/29 size credit", path=led)
    assert RG.trials(led) == 3 and len(RG.read_ledger(led)) == 2
