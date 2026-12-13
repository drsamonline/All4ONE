"""Focused tests for the lint gate — the rule, and both directions of the ratchet.

    python tests/test_lint_gate.py

The gate is what stops `ruff` from being advisory again, so it has to be tested the way
it fails: a new finding must turn it red, and a baseline left too high must turn it red
too (otherwise the ratchet silently drifts back up to a number nobody re-measured). The
end-to-end cases run the real script against a real ruff in a throwaway tree, because a
test of `verdict()` alone would still pass if the script never called it.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import lint_gate  # noqa: E402

ok = 0
fail = 0


def check(name, condition, detail=None):
    global ok, fail
    if condition:
        ok += 1
        print(f"PASS  {name}")
    else:
        fail += 1
        print(f"FAIL  {name}" + (f"  -> {detail}" if detail is not None else ""))


# --- the rule -------------------------------------------------------------------------
code, message = lint_gate.verdict(0, 0)
check("a clean tree at a zero baseline passes", code == 0, message)
code, message = lint_gate.verdict(3, 3)
check("the count sitting exactly on the baseline passes", code == 0, message)
code, message = lint_gate.verdict(1, 0)
check("one new finding fails the gate", code == 1, message)
check("the failure names the count and the baseline", "1 finding" in message
      and "baseline of 0" in message, message)
check("the failure says the baseline is a ceiling", "ceiling" in message, message)
code, message = lint_gate.verdict(0, 1)
check("a baseline above the count fails as stale", code == 1, message)
check("the stale message says which number to write", "write 0" in message, message)
check("the stale message says why it matters", "ratchet" in message, message)

# --- the real file --------------------------------------------------------------------
check("the repository's baseline is 0", lint_gate.read_baseline() == 0, lint_gate.read_baseline())

# --- end to end, against a real ruff --------------------------------------------------
ruff = shutil.which("ruff")
if not ruff:
    print("SKIP  end-to-end cases: ruff is not installed")
else:
    def run_gate(tree: Path) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "scripts/lint_gate.py"], cwd=tree,
                              capture_output=True, text=True, timeout=300)

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        (tree / "scripts").mkdir()
        shutil.copy(ROOT / "scripts" / "lint_gate.py", tree / "scripts" / "lint_gate.py")
        # the repository's own rule set, so the throwaway tree is judged the way the repo is
        shutil.copy(ROOT / "ruff.toml", tree / "ruff.toml")
        (tree / ".ruff-baseline").write_text("0\n", encoding="utf-8")
        (tree / "clean.py").write_text("VALUE = 1\n", encoding="utf-8")

        result = run_gate(tree)
        check("end to end: a clean tree exits 0", result.returncode == 0, result.stdout + result.stderr)

        (tree / "dirty.py").write_text("import os\n", encoding="utf-8")
        result = run_gate(tree)
        check("end to end: an unused import turns the gate red", result.returncode == 1,
              result.stdout + result.stderr)
        check("end to end: the red run names the finding", "F401" in result.stdout, result.stdout)

        (tree / "dirty.py").unlink()
        (tree / ".ruff-baseline").write_text("4\n", encoding="utf-8")
        result = run_gate(tree)
        check("end to end: a stale baseline turns the gate red", result.returncode == 1,
              result.stdout + result.stderr)
        check("end to end: the stale run says the baseline is stale", "stale" in result.stdout,
              result.stdout)

        (tree / ".ruff-baseline").write_text("# no number here\n", encoding="utf-8")
        result = run_gate(tree)
        check("end to end: a baseline with no number fails the gate, never passes it",
              result.returncode == 2, result.stdout + result.stderr)

# --- the gate is wired into CI, in one place, and cannot be made advisory ---------------
ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
lint = (ROOT / ".github" / "workflows" / "python-lint.yml").read_text(encoding="utf-8")
check("python-lint.yml runs the gate", "python scripts/lint_gate.py" in lint)
check("the gate step in python-lint.yml is not continue-on-error",
      "continue-on-error: true\n        run: python scripts/lint_gate.py" not in lint)
check("the bash count parser that could not read zero is gone",
      'total="$(grep' not in lint)
check("the workflow no longer shells out to ruff itself",
      "ruff check . --config" not in lint)
check("ci.yml no longer carries a second, advisory ruff step",
      "ruff check .\n" not in ci)
check("lint has one owner: the gate appears in exactly one workflow",
      "python scripts/lint_gate.py" in lint and "python scripts/lint_gate.py" not in ci)

print(f"\n{ok} passed, {fail} failed")
sys.exit(0 if fail == 0 else 1)
