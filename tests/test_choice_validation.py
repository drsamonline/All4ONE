"""A choice outside its own list is a message, never a silent run.

    python tests/test_choice_validation.py

``Tool.validate`` only checked ``required``, so a ``choice`` field accepted any
string at all. Measured on the tree before the fix, with a tool declaring
``F.choice("fmt", "Format", ["csv", "json"])``:

    tool.coerce_values({"fmt": "banana"})   ->  ({'fmt': 'banana'}, [])
    execute(tool, {"fmt": "banana"})        ->  ok=True, the tool ran

The desktop UI can only offer the list, so the value has to arrive from
somewhere else — a stale saved state, a script, or ``--format banana`` on the
CLI — and the tool then did whatever it does with an unknown mode. The rule is
that ``validate`` reports it, and the runner therefore refuses to start.

The last group is the guard that keeps the new rule honest across the whole
catalogue: every declared choice default must itself be inside its own list, so
the rule can never fire on a tool that was already correct.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import registry  # noqa: E402
from core.runner import execute  # noqa: E402
from core.tool import CHOICE, F, Tool  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def probe(fields, run=None) -> Tool:
    return Tool(id="probe", name="Probe", category="Test", summary="probe",
                run=run or (lambda values, ctx: values.get(fields[0].key)),
                fields=tuple(fields))


FORMAT = F.choice("fmt", "Format", ["csv", "json"])


class AChoiceOutsideItsListIsReported(unittest.TestCase):
    def test_validate_names_the_value_it_expected(self):
        problems = probe([FORMAT]).validate({"fmt": "banana"})
        self.assertEqual(problems, ["Format must be one of: csv, json"])

    def test_the_value_is_kept_so_the_message_can_name_what_was_typed(self):
        payload, problems = probe([FORMAT]).coerce_values({"fmt": "banana"})
        self.assertEqual(payload["fmt"], "banana")
        self.assertEqual(problems, [])          # coercion is not the judge

    def test_the_runner_refuses_to_start_the_tool(self):
        calls = []

        def run(values, ctx):
            calls.append(values)
            return "ran"

        result = execute(probe([FORMAT], run), {"fmt": "banana"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "Format must be one of: csv, json")
        self.assertEqual(calls, [], "the tool must not run on a value it never offered")

    def test_a_value_in_the_list_still_runs(self):
        result = execute(probe([FORMAT]), {"fmt": "json"})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.text, "json")

    def test_the_default_is_valid_when_nothing_is_supplied(self):
        result = execute(probe([FORMAT]), {})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.text, "csv")

    def test_case_is_significant_because_the_list_is_exact(self):
        self.assertFalse(execute(probe([FORMAT]), {"fmt": "JSON"}).ok)

    def test_a_choice_with_no_default_is_left_to_required(self):
        """Empty means 'not set', so it is not reported twice."""
        field = F.choice("fmt", "Format", ["csv", "json"], default="")
        self.assertEqual(probe([field]).validate({"fmt": ""}), [])
        self.assertEqual(probe([replace(field, required=True)]).validate({"fmt": ""}),
                         ["Format is required"])

    def test_a_hidden_choice_is_not_validated(self):
        field = F.choice("fmt", "Format", ["csv", "json"], show_if="on")
        self.assertEqual(probe([field]).validate({"fmt": "banana", "on": False}), [])

    def test_a_bad_choice_and_a_missing_field_are_reported_together(self):
        tool = probe([FORMAT, F.text("who", "Name", required=True)])
        problems = tool.validate({"fmt": "banana", "who": " "})
        self.assertEqual(problems, ["Format must be one of: csv, json",
                                    "Name is required"])


class TheCliSaysWhatTheRunnerSaid(unittest.TestCase):
    """The frontend half: a sentence on stderr, not a silent exit 1."""

    def run_cli(self, *argv):
        return subprocess.run(
            [sys.executable, "main.py", "run", *argv],
            capture_output=True, text=True, cwd=str(ROOT),
        )

    def test_a_choice_outside_the_list_is_a_sentence_on_stderr(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
            fh.write("hello\n")
            path = fh.name
        try:
            done = self.run_cli("hash-file", "--file", path, "--algorithm", "banana")
        finally:
            os.unlink(path)
        self.assertEqual(done.returncode, 1)
        self.assertIn("Algorithm must be one of:", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def test_the_same_tool_still_runs_on_a_value_it_offered(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
            fh.write("hello\n")
            path = fh.name
        try:
            done = self.run_cli("hash-file", "--file", path, "--algorithm", "sha256")
        finally:
            os.unlink(path)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("5891b5b5", done.stdout)


class TheRuleNeverFiresOnAToolThatWasAlreadyCorrect(unittest.TestCase):
    def test_every_choice_default_in_the_catalogue_is_inside_its_own_list(self):
        tools = list(registry.all_tools())
        self.assertGreater(len(tools), 0)
        offenders = [
            (t.id, f.key, f.default_value(), f.choices)
            for t in tools
            for f in t.fields
            if f.kind == CHOICE and str(f.default_value() or "")
            and str(f.default_value()) not in f.choices
        ]
        self.assertEqual(offenders, [])

    def test_no_catalogue_tool_is_refused_by_the_new_rule(self):
        """The strongest form: fill what ``required`` asks for, then nothing is left.

        A tool whose defaults are all legitimate must validate clean, so the
        only problems the run can report are ones the person caused.
        """
        dirty = []
        for t in registry.all_tools():
            if not any(f.kind == CHOICE for f in t.fields):
                continue
            payload = t.defaults()
            for f in t.fields:
                if f.required and not str(payload.get(f.key) or "").strip():
                    payload[f.key] = f.choices[0] if f.choices else "x"
            problems = t.validate(payload)
            if problems:
                dirty.append((t.id, problems))
        self.assertEqual(dirty, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
