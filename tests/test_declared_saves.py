"""Focused tests for a declared save field that must actually produce its file.

    python tests/test_declared_saves.py

`declared_outputs()` in `tests/sweep.py` says a tool MAY write: it is true when
the tool has a `SAVE` field. Nothing checked that it DID, so a tool whose save
path is silently dropped — a blank name, a guard that returns early, a report
that only ever reaches the console — was a no-op the sweep called green.

That is not hypothetical. Six report tools shipped a "Save result to" field and
never wrote it: word-count, text-statistics, word-frequency, keyword-density,
longest-lines and extract-numbers logged their table and returned. Measured on
2026-12-15 across the 119 runnable tools that declare a save field: 103 reported
a file and wrote it, 6 wrote nothing at all, and 10 more had nothing to save for
that input (no links in the fixture text, no duplicate files in the fixture
folder) — a different thing, and it must stay green.

So the sweep now reads the declared path, deletes it before the run so a stale
file cannot satisfy the check, and fails when a tool reports a file through
`ctx.output` that is not on disk. A tool that declares a save field and has
nothing to save is counted, not failed.

These cases are written the way the defect fails: a probe tool that reports a
file it never wrote must turn the sweep red, the same probe writing it must be
green, and each of the six repaired tools must put its report in the file.
"""
import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import sweep  # noqa: E402

from core.tool import SAVE, Field, Tool  # noqa: E402

sweep.make_fixtures()   # the fixtures are generated and gitignored; do not rely on the sweep having run first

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


def run_in_scratch(tools):
    """Run `tools` through the sweep's own loop, in a throwaway cwd."""
    directory = Path(tempfile.mkdtemp(prefix="all4one-saves-test-"))
    started = Path.cwd()
    os.chdir(directory)
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            code = sweep._run(tools)
    finally:
        os.chdir(started)
        shutil.rmtree(directory, ignore_errors=True)
    return code, out.getvalue()


def probe(writes: bool) -> Tool:
    """A tool that declares a save field and either honours it or lies about it."""

    def body(payload, ctx):
        target = Path(payload["output"])
        if writes:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("saved\n", encoding="utf-8")
        # Either way it claims the file: this is the defect in one line.
        ctx.output(str(target))
        return "done"

    return Tool(id="probe-saver", name="Probe saver", category="Data",
                summary="declares a save field and may not write it",
                run=body, fields=(Field("output", "Save as", SAVE),))


def silent_probe() -> Tool:
    """A tool that declares a save field, writes nothing and does not claim it.

    This is the quieter half of the defect: no `ctx.output`, so the "reported a
    file it did not write" check never fires, and before 2026-12-16 the sweep
    counted it as "nothing to save" and stayed green. It is a failure now.
    """

    def body(payload, ctx):
        return "nothing written"

    return Tool(id="silent-saver", name="Silent saver", category="Data",
                summary="declares a save field and writes nothing",
                run=body, fields=(Field("output", "Save as", SAVE),))


def tool_by_id(tool_id: str) -> Tool:
    from core import registry
    for tool in registry.all_tools():
        if tool.id == tool_id:
            return tool
    raise AssertionError(f"no tool {tool_id!r} in the registry")


def save_report(tool_id: str) -> tuple[bool, str]:
    """Run one report tool with a save path and say whether the file appeared."""
    tool = tool_by_id(tool_id)
    values = sweep.values_for(tool)
    paths = sweep.declared_save_paths(tool, values)
    for path in paths:
        path.unlink(missing_ok=True)
    result = sweep.execute(tool, values, sink=lambda line: None)
    if not result.ok or not paths:
        return False, f"run ok={result.ok} declared={len(paths)}"
    # read_bytes, not read_text: a filled PDF is a binary file and its first
    # bytes are not UTF-8. "did it write something" is the question here.
    body = paths[0].read_bytes() if paths[0].exists() else b""
    preview = body[:60].decode("utf-8", "replace").replace("\n", " ")
    return bool(body.strip()), (preview or "empty file")


# ---------------------------------------------------------------------------
print("a probe that reports a file it never wrote is red")
# ---------------------------------------------------------------------------
code, out = run_in_scratch([probe(writes=False)])
check("the lying probe fails the sweep", code == 1, out.strip()[-200:])
check("and the failure names the defect",
      "reported a file it did not write" in out, out.strip()[-300:])

# ---------------------------------------------------------------------------
print("\nthe same probe, writing the file, is green")
# ---------------------------------------------------------------------------
code, out = run_in_scratch([probe(writes=True)])
check("the honest probe passes the sweep", code == 0, out.strip()[-200:])
check("and the sweep counts it as saved",
      "1 tool(s) reported a file and wrote it" in out, out.strip()[-300:])

# ---------------------------------------------------------------------------
print("\na stale file from an earlier run cannot satisfy the check")
# ---------------------------------------------------------------------------
stale_tool = probe(writes=False)
stale_values = sweep.values_for(stale_tool)
stale_path = sweep.declared_save_paths(stale_tool, stale_values)[0]
stale_path.parent.mkdir(parents=True, exist_ok=True)
stale_path.write_text("left over from yesterday\n", encoding="utf-8")
code, out = run_in_scratch([probe(writes=False)])
check("the pre-existing file is deleted before the run", code == 1, out.strip()[-200:])
check("so the lie is still caught", "reported a file it did not write" in out)
stale_path.unlink(missing_ok=True)

# ---------------------------------------------------------------------------
print("\nthe six repaired report tools write what they said they would")
# ---------------------------------------------------------------------------
for tool_id in ("word-count", "text-statistics", "word-frequency",
                "keyword-density", "longest-lines", "extract-numbers"):
    written, detail = save_report(tool_id)
    check(f"{tool_id} saves its report", written, detail)

# ---------------------------------------------------------------------------
print("\nthe declared path is read from the SAVE field, not guessed")
# ---------------------------------------------------------------------------
tool = probe(writes=True)
values = sweep.values_for(tool)
paths = sweep.declared_save_paths(tool, values)
check("one declared path per SAVE field", len(paths) == 1, str(paths))
check("and it is the value the sweep passed to the tool",
      str(paths[0]) == str(values["output"]), f"{paths[0]} != {values['output']}")
check("a tool with no SAVE field declares nothing",
      sweep.declared_save_paths(tool_by_id("word-count") and
                                Tool(id="plain", name="plain", category="Data",
                                     summary="no save field", run=lambda v, c: "",
                                     fields=()), {}) == [])

# ---------------------------------------------------------------------------
print("\na declared save field that writes nothing is red, even when it says nothing")
# ---------------------------------------------------------------------------
code, out = run_in_scratch([silent_probe()])
check("the silent probe fails the sweep", code == 1, out.strip()[-200:])
check("and the failure names the defect",
      "declared a save field and wrote nothing" in out, out.strip()[-300:])

# ---------------------------------------------------------------------------
print("\nthe ten tools whose fixture had nothing to save now produce their file")
# ---------------------------------------------------------------------------
for tool_id in ("find-duplicates", "extract-urls", "regex-extract", "dates-in-text",
                "markdown-table-to-csv", "csv-compare", "pdf-form-fields",
                "docx-find-replace", "todo-scan", "secrets-scan"):
    written, detail = save_report(tool_id)
    check(f"{tool_id} saves its report", written, detail)

# ---------------------------------------------------------------------------
print("\nthe fixture hands prose tools a text, not a file that wins over it")
# ---------------------------------------------------------------------------
check("extract-urls gets a text with a link in it",
      "https://" in sweep.TEXT_INPUT_TOOLS["extract-urls"])
urls_tool = tool_by_id("extract-urls")
urls_values = sweep.values_for(urls_tool)
check("and no file beside it, so the text is what the tool reads",
      urls_values.get("file", "") == "", str(urls_values.get("file")))
check("markdown-table-to-csv gets a table with a divider row",
      "|---" in sweep.TEXT_INPUT_TOOLS["markdown-table-to-csv"])

# ---------------------------------------------------------------------------
print("\nthe full sweep reports both halves, and stays green")
# ---------------------------------------------------------------------------
scratch = sweep.scratch_dir()
started = Path.cwd()
sweep.make_fixtures()
os.chdir(scratch)
try:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = sweep._run()
finally:
    os.chdir(started)
    shutil.rmtree(scratch, ignore_errors=True)
text = out.getvalue()
check("every runnable tool still passes", code == 0, text.strip()[-300:])
check("the sweep counts the saves it honoured",
      "tool(s) reported a file and wrote it" in text, text.strip()[-300:])
check("and a declared save that wrote nothing is now a failure, so there are none",
      "0 declared a save field and wrote nothing" in text, text.strip()[-300:])
# The count is the POPULATION, not a snapshot. It was written as the literal
# "119 tool(s)", which was true on the machine it was written on and false on CI,
# where two tools are not runnable: the sweep ran 316 there and 318 here, so the
# same green run reported 118 and this assertion went red on a correct tree
# (All4ONE run 50420008051, 2026-12-19). A number that depends on which optional
# binaries the machine happens to have is not a contract; the contract is that
# every tool that DECLARES a save field and runs must produce its file, which is
# what `declared_outputs` identifies and what `unsaved` counts.
declaring = [t for t in sweep._runnable() if sweep.declared_outputs(t)]
honoured = re.search(r"saves: (\d+) tool\(s\) reported a file and wrote it", text)
check("every declared save produced a file",
      honoured is not None and int(honoured.group(1)) == len(declaring),
      f"{len(declaring)} tool(s) declare a save on this machine, "
      f"the sweep honoured {honoured.group(1) if honoured else 'none'}"
      f" — {text.strip()[-300:]}")

# ---------------------------------------------------------------------------
print(f"\n{ok} passed, {fail} failed")
raise SystemExit(1 if fail else 0)
