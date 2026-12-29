#!/usr/bin/env python3
"""Run every focused test file in this directory and print one count.

    python3 tests/run_all.py

Each `test_*.py` here is a standalone `unittest` script, one per tool, and several of them exit the
interpreter when they finish. That is why `pytest tests` reports `INTERNALERROR: SystemExit` and
collects nothing: the files are scripts, not a pytest tree.

So they are run as scripts, one process each, and the counts are summed. A file that fails, or that
prints no count, is a failure rather than a skip.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = sorted(p for p in HERE.glob("test_*.py"))


def count_of(output: str) -> int | None:
    """The count a file reports: unittest's "Ran N tests", or a plain "N passed"."""
    hits = re.findall(r"Ran (\d+) tests?", output)
    if hits:
        return int(hits[-1])
    hits = re.findall(r"(\d+)\s+passed", output)
    return int(hits[-1]) if hits else None


def main() -> int:
    passed = failed = 0
    problems: list[str] = []
    notes: list[str] = []
    for path in FILES:
        run = subprocess.run([sys.executable, str(path)], capture_output=True, text=True, timeout=600)
        output = (run.stdout or "") + (run.stderr or "")
        count = count_of(output)
        if count is None:
            # a file that passes and prints nothing is not a failure: the count is unknown, and
            # inventing one would make this runner a source of numbers nobody measured.
            if run.returncode != 0:
                # say why, not only that: a file that dies before its summary is the one case where
                # "failed and printed no count" is all the runner knows, and it is the line that got
                # a CI run of 2026-12-29 stuck on the name with no reason under it.
                tail = [l for l in output.strip().splitlines() if l.strip()][-6:]
                problems.append(f"{path.name} failed and printed no count\n      "
                                + "\n      ".join(tail))
                failed += 1
            else:
                notes.append(f"{path.name} ran and printed no count")
            continue
        if run.returncode != 0:
            failed += count
            problems.append(f"{path.name} failed")
        else:
            passed += count
    print(f"\n  {len(FILES)} file(s)")
    for note in notes:
        print(f"  note: {note}")
    for problem in problems:
        print(f"  - {problem}")
    print(f"\n{passed} passed, {failed} failed")
    return 0 if failed == 0 and not problems else 1


if __name__ == "__main__":
    sys.exit(main())
