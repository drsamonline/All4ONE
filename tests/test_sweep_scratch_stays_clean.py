"""Focused tests for the sweep's working directory — it stays EMPTY after every tool.

    python tests/test_sweep_scratch_stays_clean.py

`tests/test_sweep_clean_tree.py` proved the sweep cannot dirty the *repository*:
it runs each tool in a throwaway cwd. That is only half the guard, because the
throwaway cwd was never inspected. A tool that writes an undeclared file into
the current directory — a cache, a log, a temp it forgets to remove — passed
unnoticed, and the same behaviour with the cwd set to the repo is exactly how
the tracked `document.docx` came to be.

So the sweep now looks: after each tool it lists the working directory, and a
file there is a failure unless the tool declared a `SAVE` field (the tool saying
"this run produces a file, and here is where it goes"). The directory is emptied
between tools either way, so a file found later can only have come from the tool
that just ran.

The same defect had a second source, found by running the focused suites one at a
time after the sweep was hardened: `tests/test_hostile_input.py` hands every text
tool a hostile value, and a hostile value for a "Save as" field is the empty
string — so `text-to-docx` wrote `document.docx` into the repository root again,
from a different test. It now runs the matrix in a throwaway directory too, and
the last section here proves both suites leave the tree alone.

These cases are written the way the defect fails: a probe tool that writes an
undeclared file must turn the sweep red, and the same tool with a declared save
field must leave it green.
"""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import sweep  # noqa: E402

from core.tool import SAVE, TEXT, Field, Tool  # noqa: E402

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


def run_in_scratch(tools, values=None):
    """Run `tools` through the sweep's own loop, in a throwaway cwd."""
    directory = Path(tempfile.mkdtemp(prefix="all4one-scratch-test-"))
    started = Path.cwd()
    original = sweep.values_for
    if values is not None:
        sweep.values_for = values
    os.chdir(directory)
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = sweep._run(tools)
        left = sweep.scratch_entries(directory)
    finally:
        sweep.values_for = original
        os.chdir(started)
        shutil.rmtree(directory, ignore_errors=True)
    return code, out.getvalue(), left


def probe(writes: str = "mutant.txt", save: bool = False) -> Tool:
    """A tool that writes one file into the current directory."""

    def body(payload, ctx):
        target = Path(payload.get("output") or writes)
        target.write_text("written\n", encoding="utf-8")
        if payload.get("output"):
            # A declared save that is written is also reported. Since 2026-12-16
            # a declared save that writes nothing is a failure, so a probe that
            # stayed silent would be testing the wrong thing.
            ctx.output(str(target))
        return f"wrote {target}"

    fields = (Field("output", "Save as", SAVE, default=writes),) if save else ()
    return Tool(id="probe-writer", name="Probe writer", category="Data",
                summary="writes one file into the working directory",
                run=body, fields=fields)


# --- the rule itself ----------------------------------------------------------------
check("a tool with a SAVE field declares an output", sweep.declared_outputs(probe(save=True)))
check("a tool with no SAVE field declares nothing", not sweep.declared_outputs(probe()))
check("a plain text field is not a declared output",
      not sweep.declared_outputs(Tool(id="t", name="T", category="Data", summary="",
                                      run=lambda payload, ctx: None,
                                      fields=(Field("text", "Text", TEXT),))))

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / "nested").mkdir()
    (root / "nested" / "deep.txt").write_text("x", encoding="utf-8")
    check("scratch_entries() finds a file in a subdirectory",
          sweep.scratch_entries(root) == [str(Path("nested")), str(Path("nested") / "deep.txt")],
          str(sweep.scratch_entries(root)))
    sweep.clear_scratch(root)
    check("clear_scratch() empties the directory but keeps it",
          sweep.scratch_entries(root) == [] and root.is_dir(),
          str(sweep.scratch_entries(root)))

# --- end to end: the probe turns the sweep RED --------------------------------------
code, output, left = run_in_scratch([probe()], values=lambda tool: {})
check("a tool that writes an undeclared file fails the sweep", code == 1, f"exit={code}")
check("...and the failure names the tool and the file",
      "probe-writer" in output and "mutant.txt" in output, output[-300:])
check("...and says the save field was not declared",
      "without declaring a save field" in output, output[-300:])
check("...and the working directory is still emptied afterwards", left == [], str(left))
check("...and the run counts it as an undeclared write",
      "1 tool(s) wrote undeclared files" in output, output[-300:])

# --- and the same tool WITH a declared save field leaves it GREEN -------------------
code, output, left = run_in_scratch([probe(save=True)],
                                    values=lambda tool: {"output": "declared.txt"})
check("the same write is allowed when the tool declares a save field", code == 0,
      f"exit={code} :: {output[-300:]}")
check("...and it is reported as a declared write, not hidden",
      "1 wrote declared ones" in output and "probe-writer" in output, output[-300:])
check("...and the working directory is emptied between tools", left == [], str(left))

# --- a tool that writes nothing is neither red nor noted ----------------------------
quiet = Tool(id="quiet", name="Quiet", category="Data", summary="",
             run=lambda payload, ctx: "nothing")
code, output, left = run_in_scratch([quiet], values=lambda tool: {})
check("a tool that writes nothing passes and is not counted", code == 0
      and "0 tool(s) wrote undeclared files" in output
      and "0 wrote declared ones" in output, output[-300:])

# --- the real catalogue, end to end -------------------------------------------------
run = subprocess.run([sys.executable, str(ROOT / "tests" / "sweep.py")], cwd=ROOT,
                     capture_output=True, text=True)
check("the real sweep still passes every runnable tool", run.returncode == 0,
      (run.stdout + run.stderr)[-400:])
check("no tool in the catalogue writes an undeclared file into the working directory",
      "0 tool(s) wrote undeclared files" in run.stdout, run.stdout[-300:])
check("the sweep cleans up its scratch directory",
      not list(Path(tempfile.gettempdir()).glob("all4one-sweep-*")))

# --- the second source: the hostile-input suite may not write into the repo either ----
before = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                        capture_output=True, text=True).stdout
hostile = subprocess.run([sys.executable, str(ROOT / "tests" / "test_hostile_input.py")],
                         cwd=ROOT, capture_output=True, text=True)
after = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                       capture_output=True, text=True).stdout
check("the hostile-input suite still passes", hostile.returncode == 0,
      (hostile.stdout + hostile.stderr)[-400:])
check("the hostile-input suite leaves no document.docx at the repo root",
      not (ROOT / "document.docx").exists())
check("the hostile-input suite leaves the working tree unchanged", after == before,
      f"before={before!r} after={after!r}")
check("the hostile-input suite says so itself",
      "the hostile matrix wrote nothing into the repository" in hostile.stdout,
      hostile.stdout[-300:])
check("the hostile-input suite cleans up its scratch directory",
      not list(Path(tempfile.gettempdir()).glob("all4one-hostile-*")))

# --- and it is wired into CI, beside the test it extends ----------------------------
ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
check("ci.yml runs this test", "python tests/test_sweep_scratch_stays_clean.py" in ci)
check("ci.yml still runs the tree test it extends",
      "python tests/test_sweep_clean_tree.py" in ci)

print(f"\n{ok} passed, {fail} failed")
sys.exit(0 if fail == 0 else 1)
