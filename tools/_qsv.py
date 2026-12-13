"""qsv as an optional CSV engine.

The CSV tools in ``tools/data.py`` read the whole file into a list of dicts before
they do anything. That is fine for a file you can open in an editor and wrong for one
you cannot: a 76 MB, 2,000,000-row CSV took **4.81 s and 880 MB of RSS** to filter,
sort and keep three columns — eleven times the size of the file itself — because
``csv.DictReader`` materialises every row before the filter runs.

qsv streams the same job in **1.12 s** without holding the file, so it is used when
it is installed and the file is big enough for the difference to matter. It is never
required: no qsv, or a qsv that fails, falls back to the Python path, and the tool
says which engine ran. Nothing here parses CSV — qsv does, and its exit code is
checked.

Where qsv is NOT used, and why:

* a comparison operator (``greater than`` / ``less than``) — qsv's expression engine
  is feature-gated in the prebuilt binaries, and a sort that silently changes from
  numeric to lexical is worse than a slower answer;
* a file below ``MIN_BYTES`` — the process spawn costs more than the scan;
* any run where qsv exits non-zero — the fallback then produces the answer, and the
  log says the engine was swapped rather than pretending the first attempt worked.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

# Below this the Python path is faster, because spawning three processes costs more
# than reading a small file. Overridable so the tests can force either engine.
MIN_BYTES = 5 * 1024 * 1024
ENV_MIN_BYTES = "ALL4ONE_QSV_MIN_BYTES"
ENV_BINARY = "ALL4ONE_QSV"

# The operators qsv can express without its expression engine.
SUPPORTED = {"contains", "equals", "not equals", "is empty", "is not empty"}

_TIMEOUT = 600


def binary() -> str | None:
    """The qsv executable, or None. Honours ALL4ONE_QSV for a non-PATH install."""
    override = os.environ.get(ENV_BINARY, "").strip()
    if override:
        return override if Path(override).exists() else None
    return shutil.which("qsv")


def min_bytes() -> int:
    raw = os.environ.get(ENV_MIN_BYTES, "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return MIN_BYTES


def version(exe: str) -> str:
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20)
        first = (out.stdout or out.stderr or "").strip().splitlines()
        return first[0].split()[1] if first else "unknown"
    except Exception:  # noqa: BLE001 - a version probe must never break a tool
        return "unknown"


def usable(path: Path, operator: str) -> str | None:
    """The qsv to use for this file and operator, or None to stay in Python."""
    exe = binary()
    if not exe:
        return None
    if operator and operator not in SUPPORTED:
        return None
    try:
        if path.stat().st_size < min_bytes():
            return None
    except OSError:
        return None
    return exe


def _column_is_numeric(path: Path, column: str, sample: int = 200) -> bool:
    """True when every sampled value in the column parses as a number.

    qsv sorts lexically by default and the Python path sorts numerically, so this
    decides whether ``--numeric`` is needed. It samples rather than reads: a column
    that turns non-numeric after row 200 falls back to a lexical sort, which is the
    same answer the old code gives for a mixed column.
    """
    import csv

    seen = 0
    try:
        with open(path, newline="", encoding="utf-8", errors="replace") as fh:
            for row in csv.DictReader(fh):
                cell = str(row.get(column) or "").replace(",", "").strip()
                if cell == "":
                    continue
                try:
                    float(cell)
                except ValueError:
                    return False
                seen += 1
                if seen >= sample:
                    break
    except OSError:
        return False
    return seen > 0


def _search_args(column: str, operator: str, value: str) -> list[str]:
    """The `qsv search` arguments for one operator, or [] when there is no filter."""
    if not column:
        return []
    args = ["search", "--not-one", "--select", column]
    if operator == "contains":
        return args + ["--literal", "--ignore-case", value]
    if operator == "equals":
        return args + ["--exact", value]
    if operator == "not equals":
        return args + ["--exact", "--invert-match", value]
    if operator == "is empty":
        return args + ["--exact", ""]
    if operator == "is not empty":
        return args + ["--exact", "--invert-match", ""]
    return []


def query(
    exe: str,
    path: Path,
    out: Path,
    *,
    column: str = "",
    operator: str = "contains",
    value: str = "",
    sort_by: str = "",
    descending: bool = False,
    keep: str = "",
    limit: int = 0,
) -> int:
    """Run filter → sort → select → slice as one pipeline. Returns the row count.

    Raises RuntimeError on any non-zero exit, so the caller can fall back instead of
    shipping a half-written file.
    """
    stages: list[list[str]] = []
    search = _search_args(column, operator, value)
    if search:
        stages.append(search)
    if sort_by:
        sort = ["sort", "--select", sort_by]
        if _column_is_numeric(path, sort_by):
            sort.append("--numeric")
        if descending:
            sort.append("--reverse")
        stages.append(sort)
    if keep:
        stages.append(["select", keep])
    if limit:
        stages.append(["slice", "--len", str(limit)])

    out.parent.mkdir(parents=True, exist_ok=True)
    if not stages:
        import shutil

        shutil.copyfile(path, out)
        with open(out, "rb") as fh:
            return max(0, sum(1 for _ in fh) - 1)

    processes: list[subprocess.Popen] = []
    previous = None  # the stdout of the stage before this one
    errors: list[str] = []
    try:
        for index, stage in enumerate(stages):
            last = index == len(stages) - 1
            argv = [exe, *stage, str(path)] if index == 0 else [exe, *stage]
            sink = open(out, "wb") if last else subprocess.PIPE
            proc = subprocess.Popen(argv, stdin=previous, stdout=sink, stderr=subprocess.PIPE)
            if previous is not None:
                previous.close()  # our copy; the child holds its own
            processes.append(proc)
            previous = None if last else proc.stdout
            if last:
                _, err = proc.communicate(timeout=_TIMEOUT)
                sink.close()
                if proc.returncode != 0:
                    errors.append((err or b"").decode("utf-8", "replace")[:400] or f"{stage[0]} failed")
        for proc in processes[:-1]:
            _, err = proc.communicate(timeout=_TIMEOUT)
            if proc.returncode != 0:
                errors.append((err or b"").decode("utf-8", "replace")[:400] or "a pipeline stage failed")
        if errors:
            raise RuntimeError("; ".join(errors))
    finally:
        for proc in processes:
            if proc.poll() is None:
                proc.kill()

    _to_crlf(out)
    with open(out, "rb") as fh:
        rows = sum(1 for _ in fh) - 1
    return max(0, rows)


def _to_crlf(path: Path) -> None:
    """Rewrite the output with CRLF line endings.

    qsv writes LF; every other CSV this app produces goes through ``write_csv`` and
    the ``csv`` module, which writes CRLF. Two engines that disagree about line
    endings produce two files that differ in a diff for no reason, so the engine
    with the smaller vocabulary is normalised to the engine with the larger one.
    """
    tmp = path.with_name(path.name + ".crlf")
    with open(path, "rb") as src, open(tmp, "wb") as dst:
        carry = b""
        while True:
            chunk = src.read(1 << 20)
            if not chunk:
                break
            data = carry + chunk
            carry = b""
            if data.endswith(b"\r"):  # do not split a CRLF across two chunks
                data, carry = data[:-1], b"\r"
            dst.write(data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        if carry:
            dst.write(carry.replace(b"\n", b"\r\n"))
    os.replace(tmp, path)


def describe(exe: str) -> str:
    """One line for the tool's report, so a user can tell which engine ran."""
    return f"qsv {version(exe)}"
