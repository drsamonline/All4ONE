"""Focused tests for the sweep's working directory — it may not write into the repo.

    python tests/test_sweep_clean_tree.py

A tracked `document.docx` sat at the repo root and showed up modified after a sweep.
It was not a fixture: it is the default output name of the `text-to-docx` tool
(`tools/documents.py`), and a tool whose "Save as" field is blank falls back to
`Path.cwd()` (`tools/_util.out_path`) — right for the app, wrong for a test run.
The decision taken was *accident*, so the file is gone and `tests/sweep.py` now runs
every tool with a throwaway cwd.

The cases below are the proof, and they are written the way the defect fails: the
first one is a real sweep in a subprocess and a real `git status` around it, because
a test of `scratch_dir()` alone would still pass if the sweep never used it.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import registry  # noqa: E402

SWEEP = ROOT / "tests" / "sweep.py"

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


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def tool(tool_id):
    for candidate in registry.all_tools():
        if candidate.id == tool_id:
            return candidate
    raise AssertionError(f"{tool_id} is not in the catalogue")


# --- the fallback is real, and it is the app's behaviour, not a bug --------------------
# `out_path("", name)` is how a blank "Save as" becomes a file in the current
# directory. Most tools guard it (`_result` writes only when the field is set) or
# make the field required (`text-to-docx`), so today's sweep cannot reach it — the
# scratch cwd is defence in depth for the tool that is added without either.
from tools._util import out_path  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    cwd = os.getcwd()
    os.chdir(tmp)
    try:
        resolved = out_path("", "document.docx")
    finally:
        os.chdir(cwd)
check("a blank 'Save as' resolves to the working directory",
      resolved == Path(tmp) / "document.docx", str(resolved))
check("...which is why the repo root must not be the sweep's working directory",
      resolved.parent != ROOT)

# The stray document.docx could not have come from today's sweep: text-to-docx's
# "Save as" is required, so coerce_values refuses an empty value before the tool
# body runs. It is an artefact of an earlier shape of the tool — which is why the
# file is deleted and the sweep is hardened, rather than the tool being changed.
output_field = [f for f in tool("text-to-docx").fields if f.key == "output"][0]
check("text-to-docx's 'Save as' is required, so today's sweep cannot write document.docx",
      bool(output_field.required))

# --- the sweep uses a scratch directory, and it is outside the repo -------------------
sys.path.insert(0, str(SWEEP.parent))
import sweep  # noqa: E402

scratch = sweep.scratch_dir()
try:
    check("scratch_dir() hands back a real directory", scratch.is_dir(), str(scratch))
    check("the scratch directory is not inside the repository",
          ROOT not in scratch.resolve().parents and scratch.resolve() != ROOT.resolve(),
          str(scratch))
    check("the scratch directory names the project, so a stray file is traceable",
          scratch.name.startswith("all4one-sweep-"), scratch.name)
finally:
    shutil.rmtree(scratch, ignore_errors=True)

# --- the stray file is gone, and stays gone -------------------------------------------
tracked = git("ls-files", "--", "document.docx").stdout.strip()
check("document.docx is no longer tracked at the repo root", tracked == "", tracked)
check("there is no stray document.docx on disk at the root",
      not (ROOT / "document.docx").exists())

# --- end to end: a real sweep leaves the tree exactly as it found it ------------------
before = git("status", "--porcelain").stdout
run = subprocess.run([sys.executable, str(SWEEP)], cwd=ROOT,
                     capture_output=True, text=True)
after = git("status", "--porcelain").stdout
check("the sweep still passes every runnable tool", run.returncode == 0,
      (run.stdout + run.stderr)[-400:])
check("the sweep leaves the working tree unchanged", after == before,
      f"before={before!r} after={after!r}")
check("the sweep leaves no document.docx behind", not (ROOT / "document.docx").exists())
check("the sweep cleans up its scratch directory",
      not list(Path(tempfile.gettempdir()).glob("all4one-sweep-*")))

# --- and it is wired into CI, beside the sweep it guards ------------------------------
ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
check("ci.yml runs this test", "python tests/test_sweep_clean_tree.py" in ci)
check("ci.yml still runs the sweep itself", "python tests/sweep.py" in ci)

print(f"\n{ok} passed, {fail} failed")
sys.exit(0 if fail == 0 else 1)
