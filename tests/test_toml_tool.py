"""Focused tests for Read a TOML File (``toml-inspect``).

The sweep proves the tool *runs* on a fixture. These cases pin what makes it
honest, which is what a table of "key / type / value" can get wrong:

* a table is counted as a table, not shown as a value;
* an array of tables is an array, and its length is the number of items;
* a boolean is named a boolean, not an integer (``isinstance(True, int)`` is
  True in Python, so the naive type map calls ``strict = true`` an integer);
* a TOML date is a date, and it survives the JSON save as text instead of
  crashing the writer;
* a malformed file is refused with one readable sentence, never a traceback;
* an empty file is valid TOML and says so rather than reporting a failure.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import registry  # noqa: E402
from core.runner import execute  # noqa: E402
from tools.data import _toml_kind  # noqa: E402

PYPROJECT = """\
title = "demo project"
released = 2024-01-01

[project]
name = "demo"
version = "1.0.0"
dependencies = ["pypdf>=3", "pillow"]

[tool.demo]
strict = true
ratio = 0.75

[[tool.demo.jobs]]
name = "lint"
[[tool.demo.jobs]]
name = "test"
"""


def run(text: str, save: str = ""):
    """Returns (ok, console text, error) for a TOML document written to a temp file."""
    tool = registry.get("toml-inspect")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "pyproject.toml"
        path.write_text(text, encoding="utf-8")
        payload = {"file": str(path), "output": save}
        result = execute(tool, payload)
        saved = Path(save).read_text(encoding="utf-8") if save and Path(save).exists() else ""
    return result.ok, result.text, result.error, saved


class Types(unittest.TestCase):
    def test_bool_is_not_an_integer(self):
        # isinstance(True, int) is True — the naive map calls this an integer.
        self.assertEqual(_toml_kind(True), "boolean")
        self.assertEqual(_toml_kind(0), "integer")
        self.assertEqual(_toml_kind(0.5), "float")
        self.assertEqual(_toml_kind("x"), "string")

    def test_tables_and_arrays_are_counted(self):
        self.assertEqual(_toml_kind({"a": 1, "b": 2}), "table, 2 key(s)")
        self.assertEqual(_toml_kind([1, 2, 3]), "array, 3 item(s)")
        self.assertEqual(_toml_kind([]), "array, 0 item(s)")

    def test_a_date_is_named_a_date(self):
        import datetime
        self.assertEqual(_toml_kind(datetime.date(2024, 1, 1)), "date")


class Reading(unittest.TestCase):
    def test_top_level_keys_are_named_with_their_kind(self):
        ok, text, error, _ = run(PYPROJECT)
        self.assertTrue(ok, error)
        self.assertIn("project", text)
        self.assertIn("tool", text)
        self.assertIn("table, 3 key(s)", text)
        self.assertIn("4 top-level key(s)", text)

    def test_a_nested_table_is_a_table_not_a_value(self):
        ok, text, error, _ = run(PYPROJECT)
        self.assertTrue(ok, error)
        self.assertNotIn("strict = true", text)

    def test_a_date_is_a_date(self):
        ok, text, error, _ = run(PYPROJECT)
        self.assertTrue(ok, error)
        self.assertIn("2024-01-01", text)

    def test_the_json_save_carries_the_whole_document(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "out.json"
            ok, _, error, saved = run(PYPROJECT, save=str(target))
            self.assertTrue(ok, error)
            data = json.loads(saved)
        self.assertEqual(data["project"]["name"], "demo")
        self.assertEqual(data["tool"]["demo"]["strict"], True)
        self.assertEqual(len(data["tool"]["demo"]["jobs"]), 2)
        # A TOML date has no JSON form; it is written as its text, not dropped.
        self.assertEqual(data["released"], "2024-01-01")


class Refusals(unittest.TestCase):
    def test_malformed_toml_is_one_sentence(self):
        ok, text, error, _ = run("[project\nname = 'demo'\n")
        self.assertFalse(ok)
        self.assertIn("Not valid TOML", error)
        self.assertNotIn("Traceback", error)

    def test_a_duplicate_key_is_refused_not_silently_last_wins(self):
        ok, _, error, _ = run('name = "a"\nname = "b"\n')
        self.assertFalse(ok)
        self.assertIn("Not valid TOML", error)

    def test_an_empty_file_is_valid_and_says_so(self):
        ok, _, error, _ = run("")
        self.assertTrue(ok, error)


if __name__ == "__main__":
    unittest.main(verbosity=2)
