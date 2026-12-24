import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import paper_run_check as P  # noqa: E402


def test_check_reads_the_files_and_prints_no_stock_names(tmp_path):
    (tmp_path / "namechg20_short.csv").write_text("day,ret\n2026-12-10,-0.002\n2026-12-11,0.01\n")
    (tmp_path / "short_real_costs.json").write_text(json.dumps({"rows": [{"id": "b", "real": 0.1, "daily": [1]}]}))
    log = tmp_path / "paper.log"
    log.write_text('{"stock_books": {"pool": {"rescaled": {"SECRETCO": 13.0}}}}\n{"x_step": "not updated (KeyError: SECRETCO)"}\n{"short_real_costs": {"books": {}}}\n')
    out = P.check(tmp_path, log)
    assert out["books"]["namechg20_short"]["as_of"] == "2026-12-11" and out["fault_books"]["namechg20_short"]["12-10"] == -0.002
    assert out["real_costs"] == [{"id": "b", "real": 0.1}] and out["split_rescaled"] == 1 and list(out["log_steps_failed"]) == ["x_step"]
    assert out["short_real_costs_step"] == "ran" and "SECRETCO" not in json.dumps(out)


def test_rewritten_days_against_a_snapshot(tmp_path):
    (tmp_path / "snapshots" / "2026-12-23").mkdir(parents=True)
    (tmp_path / "snapshots" / "2026-12-23" / "b.csv").write_text("day,ret\n2026-12-22,0.01\n2026-12-23,0.0\n")
    (tmp_path / "b.csv").write_text("day,ret\n2026-12-22,0.013\n2026-12-23,0.0001\n2026-12-24,0.5\n")
    assert P.rewrites(tmp_path, "2026-12-23") == {"b": {"total_pts": 0.3, "days": {"12-22": 0.3}}}
