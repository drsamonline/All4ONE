"""The lint gate — ruff, held to a baseline that can only go down.

    python scripts/lint_gate.py

WHY THIS IS A SCRIPT AND NOT ONE `ruff check .` LINE IN THE WORKFLOW. The workflow
carried `ruff check .` with `continue-on-error: true` for months: 54 findings stood on
`main`, every run printed them, and every run was green, so nothing was ever fixed and
nothing could ever break. The findings were real defects (an unbound loop variable, a
`raise` inside `except` with no `from`, `zip()` of two sequences of different length),
which is exactly the class a green-but-advisory step hides.

The gate is a RATCHET, not a clean slate, because a gate that starts red is a gate that
gets disabled in a week:

  * findings > baseline  -> exit 1, "the count grew" — a new defect was added;
  * findings < baseline  -> exit 1, "the baseline is stale" — the fix must be recorded,
    so the ratchet cannot silently drift back up to a number nobody re-measured;
  * findings == baseline -> exit 0.

`.ruff-baseline` holds the number. It is 0 as of 2026-12-12: every finding was fixed
rather than frozen, and the two directions above keep it at 0.

Exit codes: 0 pass, 1 fail, 2 the gate itself could not run (ruff missing, no baseline).
A gate that cannot run is a failure, never a pass.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE_FILE = ROOT / ".ruff-baseline"
FINDING = re.compile(r"^.+:\d+:\d+: [A-Z]+\d+ ")


def read_baseline() -> int:
    text = BASELINE_FILE.read_text(encoding="utf-8")
    numbers = [line.strip() for line in text.splitlines()
               if line.strip() and not line.strip().startswith("#")]
    if len(numbers) != 1 or not numbers[0].isdigit():
        raise ValueError(f"{BASELINE_FILE.name} must hold exactly one integer, got {numbers!r}")
    return int(numbers[0])


def verdict(count: int, baseline: int) -> tuple[int, str]:
    """The whole rule, in one place, so it can be tested without running ruff."""
    if count > baseline:
        return 1, (f"LINT GATE FAILED: {count} finding(s) against a baseline of {baseline}. "
                   "Fix the new one(s) — the baseline is a ceiling, not a target to raise.")
    if count < baseline:
        return 1, (f"LINT GATE FAILED: {count} finding(s) against a baseline of {baseline}. "
                   f"The baseline is stale — write {count} into {BASELINE_FILE.name} in this "
                   "change, so the ratchet keeps the ground it gained.")
    return 0, f"Lint gate passed: {count} finding(s), baseline {baseline}."


def main() -> int:
    ruff = shutil.which("ruff") or shutil.which("ruff.exe")
    if not ruff:
        print("lint gate: ruff is not installed, so the gate cannot run. "
              "Install it (`python -m pip install ruff`) — a gate that cannot run is a failure.")
        return 2
    try:
        baseline = read_baseline()
    except (OSError, ValueError) as exc:
        print(f"lint gate: {exc}")
        return 2

    result = subprocess.run([ruff, "check", ".", "--output-format", "concise"],
                            cwd=ROOT, capture_output=True, text=True, timeout=300, check=False)
    if result.returncode not in (0, 1):
        print("lint gate: ruff could not complete:")
        print(result.stdout + result.stderr)
        return 2

    findings = [line for line in result.stdout.splitlines() if FINDING.match(line)]
    count = len(findings)

    if count:
        print("\n".join(findings))
        print(f"\n{count} finding(s).")

    code, message = verdict(count, baseline)
    print(f"\n{message}" if code else message)
    return code


if __name__ == "__main__":
    sys.exit(main())
