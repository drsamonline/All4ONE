"""qsv as the CSV engine: the same answer as the Python path, or no qsv.

The risk in swapping an engine is not that qsv is slow — it is that it answers a
slightly different question. Its sort is lexical by default; the Python path sorts a
numeric column numerically. So these tests do not check that qsv "works", they check
that both engines produce the *same file* for the same request, and that every case
qsv cannot express falls back instead of guessing.

qsv is optional. Where it is not installed, the parity tests skip and the fallback
tests still run, so this file is useful on a machine without it.
"""

from __future__ import annotations

import csv
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import registry  # noqa: E402
from core.runner import execute  # noqa: E402
from tools import _qsv  # noqa: E402

ROWS = [
    ["id", "city", "amount", "note"],
    ["1", "Pune", "120", "first"],
    ["2", "pune", "45", "second"],
    ["3", "Mumbai", "900", "third"],
    ["4", "", "7", "fourth"],
    ["5", "Delhi", "60", ""],
]


def write_csv(path: Path) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(ROWS)
    return path


def run_query(source: Path, **values) -> tuple[str, str]:
    """Run the tool and return (report text, the CSV it wrote)."""
    out = Path(tempfile.mkdtemp()) / "out.csv"
    payload = {
        "file": str(source), "column": "", "operator": "contains", "value": "",
        "sort_by": "", "descending": False, "keep": "", "limit": 0, "output": str(out),
    }
    payload.update(values)
    result = execute(registry.get("csv-query"), payload)
    if not result.ok:
        raise AssertionError(result.error)
    return result.text or "", out.read_text(encoding="utf-8")


class EngineParity(unittest.TestCase):
    """Every request qsv can express must produce byte-identical output."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.exe = _qsv.binary()
        cls.dir = Path(tempfile.mkdtemp())
        cls.source = write_csv(cls.dir / "rows.csv")

    def both(self, **values):
        """The same request through qsv and through Python."""
        if not self.exe:
            self.skipTest("qsv is not installed here")
        os.environ[_qsv.ENV_BINARY] = self.exe
        os.environ[_qsv.ENV_MIN_BYTES] = "0"
        try:
            with_qsv = run_query(self.source, **values)
        finally:
            os.environ.pop(_qsv.ENV_BINARY, None)
            os.environ.pop(_qsv.ENV_MIN_BYTES, None)
        without = run_query(self.source, **values)
        return with_qsv, without

    def test_contains_ignore_case(self):
        (q_text, q_csv), (p_text, p_csv) = self.both(column="city", operator="contains", value="pune")
        self.assertIn("via qsv", q_text, "the report must say which engine ran")
        self.assertNotIn("via qsv", p_text)
        self.assertEqual(q_csv, p_csv, "both engines must return the same rows")

    def test_equals_is_exact_not_substring(self):
        (_, q_csv), (_, p_csv) = self.both(column="city", operator="equals", value="pune")
        self.assertEqual(q_csv, p_csv)
        self.assertIn("pune", q_csv)
        self.assertNotIn("Pune", q_csv, "equals must not match a different case")

    def test_not_equals(self):
        (_, q_csv), (_, p_csv) = self.both(column="city", operator="not equals", value="pune")
        self.assertEqual(q_csv, p_csv)

    def test_empty_and_not_empty(self):
        for operator in ("is empty", "is not empty"):
            with self.subTest(operator=operator):
                (_, q_csv), (_, p_csv) = self.both(column="city", operator=operator, value="")
                self.assertEqual(q_csv, p_csv)

    def test_numeric_sort_matches_python(self):
        """The case that made this module necessary: qsv sorts '60' before '460'."""
        (_, q_csv), (_, p_csv) = self.both(sort_by="amount", descending=True)
        self.assertEqual(q_csv, p_csv)
        first = q_csv.splitlines()[1]
        self.assertTrue(first.startswith("3,Mumbai,900"), f"expected 900 first, got {first}")

    def test_text_sort_and_keep_and_limit(self):
        (_, q_csv), (_, p_csv) = self.both(sort_by="city", keep="city,id", limit=3)
        self.assertEqual(q_csv, p_csv)
        self.assertEqual(len(q_csv.strip().splitlines()), 4, "header plus three rows")

    def test_no_filter_no_sort_is_a_copy(self):
        (_, q_csv), (_, p_csv) = self.both()
        self.assertEqual(q_csv, p_csv)
        self.assertEqual(len(q_csv.strip().splitlines()), len(ROWS))


class Fallbacks(unittest.TestCase):
    """What happens when qsv is missing, cannot express the request, or fails."""

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.source = write_csv(self.dir / "rows.csv")
        os.environ[_qsv.ENV_MIN_BYTES] = "0"

    def tearDown(self) -> None:
        os.environ.pop(_qsv.ENV_BINARY, None)
        os.environ.pop(_qsv.ENV_MIN_BYTES, None)

    def test_a_comparison_operator_stays_in_python(self):
        """qsv's expression engine is feature-gated in the prebuilt binaries."""
        self.assertIsNone(_qsv.usable(self.source, "greater than"))
        text, csv_text = run_query(self.source, column="amount", operator="greater than", value="50")
        self.assertNotIn("via qsv", text)
        self.assertEqual(len(csv_text.strip().splitlines()), 4, "120, 900 and 60 are over 50")

    def test_no_qsv_falls_back(self):
        with mock.patch.object(_qsv, "binary", return_value=None):
            text, csv_text = run_query(self.source, column="city", operator="contains", value="pune")
        self.assertNotIn("via qsv", text)
        self.assertIn("pune", csv_text)

    def test_a_broken_qsv_falls_back_and_says_so(self):
        os.environ[_qsv.ENV_BINARY] = "/bin/false"
        text, csv_text = run_query(self.source, column="city", operator="contains", value="pune")
        self.assertIn("reading the file in Python instead", text, "the swap must be visible")
        self.assertIn("pune", csv_text)

    def test_a_small_file_does_not_spawn_qsv(self):
        """Below the threshold the process spawn costs more than the scan."""
        if not _qsv.binary():
            self.skipTest("qsv is not installed here")
        os.environ.pop(_qsv.ENV_MIN_BYTES, None)
        self.assertIsNone(_qsv.usable(self.source, "contains"))
        text, _ = run_query(self.source, column="city", operator="contains", value="pune")
        self.assertNotIn("via qsv", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
