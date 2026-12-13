"""Run guard for registered research batches (docs/30 change 4; Toluwani yes, Dec 4 2026 10:04 AM ET). Reporting and
bookkeeping only: it changes no pass bar and no result.

What it adds to the SPEC-only fingerprint each batch already registers in docs/29:
  provenance   git commit, whether the checkout is clean, the SHA-256 of the batch script, and a manifest (path, size,
               SHA-256) of every input file, with one combined hash. Stored in the result JSON, so a result can be
               rebuilt from the same code and the same data, or shown to differ.
  clean check  refuses to run when a tracked file under the repo has uncommitted changes, so the commit names the
               code that ran. Untracked files are fine, and so are *.log files in the repo root (the laptop writes run
               logs there).
  ledger       docs/ledger.csv, committed and append-only, one row per registered run with its trial count. A batch
               whose name or SPEC fingerprint is already in the ledger refuses to run, on any machine with this clone,
               not only on the machine that holds the result file.

Rows for docs/26 and batches 1 to 19 are seeded from docs/29 (trials 178); their provenance reads "not recorded".

Use in a batch script (from batch 20 on):

    import run_guard as RG
    RG.require_clean()
    RG.assert_not_run(name="batch20", spec_fingerprint=fingerprint())
    prov = RG.provenance(Path(__file__), RG.data_files(LD.DATA, ["closes/*.csv", "tbill.csv"]))
    ... run ...
    res["provenance"] = prov
    row = RG.record(name="batch20", script=Path(__file__), spec_fingerprint=fingerprint(), trials_added=4,
                    where="laptop", provenance=prov, result_file=res_file)
    print(json.dumps({"ledger_row": row}))      # then commit docs/ledger.csv with the result note

Research, not advice.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "docs" / "ledger.csv"
FIELDS = ["name", "script", "spec_fingerprint", "trials_added", "trials_after", "where", "provenance",
          "result_sha256", "ran_at", "note"]


class GuardError(RuntimeError):
    """A batch must not run: dirty checkout, already in the ledger, or a broken ledger."""


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def _git(*args: str, root: Path = ROOT) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


def dirty_files(root: Path = ROOT) -> list[str]:
    """Tracked files with uncommitted changes. Untracked files and root-level *.log files do not count."""
    out = []
    for line in _git("status", "--porcelain", "--untracked-files=no", root=root).splitlines():
        path = line[3:].strip().split(" -> ")[-1].strip('"')
        if "/" not in path and path.endswith(".log"):
            continue
        out.append(path)
    return out


def require_clean(root: Path = ROOT) -> None:
    d = dirty_files(root)
    if d:
        raise GuardError(f"uncommitted changes to tracked files ({', '.join(d[:5])}{' ...' if len(d) > 5 else ''}); "
                         "commit them first so the result names the code that ran")


def data_files(base: Path, patterns: list[str]) -> list[Path]:
    """Input files under ``base`` (for laptop runs, DAISY_RESEARCH_DATA), sorted, by glob patterns."""
    base = Path(base)
    return sorted({p for pat in patterns for p in base.glob(pat) if p.is_file()})


def manifest(files: list[Path], base: Path | None = None) -> list[dict]:
    rows = []
    for p in sorted(Path(f) for f in files):
        name = str(p.relative_to(base)) if base and p.is_relative_to(base) else str(p)
        rows.append({"path": name.replace("\\", "/"), "bytes": p.stat().st_size, "sha256": sha256_file(p)})
    return rows


def provenance(script: Path, inputs: list[Path], base: Path | None = None, root: Path = ROOT) -> dict:
    """Code + data identity of one run. ``combined`` changes if the commit, the script or any input byte changes."""
    commit = _git("rev-parse", "HEAD", root=root).strip()
    dirty = dirty_files(root)
    man = manifest(inputs, base)
    data_hash = hashlib.sha256(json.dumps(man, sort_keys=True).encode()).hexdigest()
    script_hash = sha256_file(Path(script))
    combined = hashlib.sha256(f"{commit}|{script_hash}|{data_hash}".encode()).hexdigest()
    return {"commit": commit, "clean": not dirty, "dirty_files": dirty, "script": str(Path(script).name),
            "script_sha256": script_hash, "inputs": man, "data_sha256": data_hash, "combined": combined[:16]}


def read_ledger(path: Path = LEDGER) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    total = 0
    for r in rows:
        total += int(r["trials_added"])
        if int(r["trials_after"]) != total:
            raise GuardError(f"ledger broken at {r['name']}: trials_after {r['trials_after']} but the running sum is {total}")
    return rows


def trials(path: Path = LEDGER) -> int:
    rows = read_ledger(path)
    return int(rows[-1]["trials_after"]) if rows else 0


def assert_not_run(name: str, spec_fingerprint: str, path: Path = LEDGER) -> None:
    for r in read_ledger(path):
        if r["name"] == name or (spec_fingerprint and r["spec_fingerprint"] == spec_fingerprint):
            raise GuardError(f"{name} ({spec_fingerprint}) is already in the ledger as {r['name']}; "
                             "a rerun would be a new trial, so register a new batch instead")


def record(name: str, script: Path, spec_fingerprint: str, trials_added: int, where: str, provenance: dict | None,
           result_file: Path | None = None, note: str = "", path: Path = LEDGER) -> dict:
    """Append one row. Refuses a name or fingerprint already present."""
    assert_not_run(name, spec_fingerprint, path)
    if trials_added < 0:
        raise GuardError("trials_added must be 0 or more")
    row = {"name": name, "script": str(Path(script).relative_to(ROOT)) if Path(script).is_relative_to(ROOT) else str(script),
           "spec_fingerprint": spec_fingerprint, "trials_added": int(trials_added),
           "trials_after": trials(path) + int(trials_added), "where": where,
           "provenance": (provenance or {}).get("combined", "not recorded"),
           "result_sha256": sha256_file(result_file) if result_file and Path(result_file).exists() else "",
           "ran_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "note": note.replace("\n", " ")}
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
    return row


def credit(name: str, trials_back: int, note: str, path: Path = LEDGER) -> dict:
    """Append one row that gives trials back (Toluwani's yes, Dec 12 2026: pure size-ups of a graded book are free
    reports, review change 2). Only for a rule change he approved, written in docs/29; the running-sum check still holds."""
    assert_not_run(name, "", path)
    if trials_back <= 0 or not note.startswith("docs/29"):
        raise GuardError("a credit gives back 1 or more trials and its note names the docs/29 entry")
    row = {"name": name, "script": "", "spec_fingerprint": "", "trials_added": -int(trials_back),
           "trials_after": trials(path) - int(trials_back), "where": "ledger credit", "provenance": "not a run",
           "result_sha256": "", "ran_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "note": note.replace("\n", " ")}
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=FIELDS).writerow(row)
    return row


if __name__ == "__main__":
    rows = read_ledger()
    print(json.dumps({"rows": len(rows), "trials": trials(), "dirty": dirty_files()}, indent=1))
