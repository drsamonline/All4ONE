"""Coercion: a typo is a message, never a traceback.

    python tests/test_field_coercion.py

``Field.coerce`` used to raise ``ValueError`` for a number field holding
``"abc"``, and ``execute()`` coerced *before* its ``try`` — so the docstring's
"Never raises: failures come back as ``RunResult``" was false for the one input
a person actually produces: a typo in a number box. The runner now reads every
field through ``Tool.coerce_values``, which returns the value it could read and
a problem for the one it could not.

One case per field kind, so a kind added later without a reader fails here
rather than in front of a user.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.runner import execute  # noqa: E402
from core.tool import (  # noqa: E402
    BOOL,
    CHOICE,
    COLOR,
    DIR,
    FILE,
    FILES,
    FLOAT,
    INT,
    MULTI,
    MULTILINE,
    PASSWORD,
    SAVE,
    SLIDER,
    TEXT,
    F,
    Field,
    Tool,
)

# Every kind the UI and the CLI can render. A kind that grows a reader but no
# case here is a kind nobody has proven.
KINDS_UNDER_TEST = {
    TEXT, PASSWORD, MULTILINE, INT, FLOAT, CHOICE, MULTI, BOOL,
    FILE, FILES, DIR, SAVE, COLOR, SLIDER,
}

BAD = object()   # a value no field kind can read


def tool_with(field: Field, run=None) -> Tool:
    return Tool(id="probe", name="Probe", category="Test", summary="probe",
                run=run or (lambda values, ctx: values.get(field.key)),
                fields=(field,))


class EveryKindReadsWhatItCanAndSaysWhatItCannot(unittest.TestCase):
    """One case per field kind."""

    def check(self, field: Field, raw, expected) -> None:
        value, problem = field.parse(raw)
        self.assertEqual(value, expected, f"{field.kind}: {raw!r}")
        self.assertIsNone(problem, f"{field.kind} reported a problem for {raw!r}")

    def test_text(self):
        self.check(Field("k", "K", TEXT, "d"), "hello", "hello")
        self.check(Field("k", "K", TEXT, "d"), "", "")

    def test_password(self):
        self.check(Field("k", "K", PASSWORD, ""), "hunter2", "hunter2")

    def test_multiline(self):
        self.check(Field("k", "K", MULTILINE, ""), "a\nb", "a\nb")

    def test_int_reads_a_whole_number(self):
        self.check(Field("k", "K", INT, 0), "42", 42)
        self.check(Field("k", "K", INT, 0), 42, 42)
        # A spinner can hand back "3.0"; it means three, not an error.
        self.check(Field("k", "K", INT, 0), "3.0", 3)
        self.check(Field("k", "K", INT, 7), "", 7)

    def test_int_refuses_words_and_huge_numbers(self):
        for raw in ("abc", "12abc", "1e400", float("inf")):
            value, problem = Field("k", "Count", INT, 0).parse(raw)
            self.assertEqual(value, 0, raw)
            self.assertEqual(problem, "Count must be a whole number", raw)

    def test_float_reads_a_number(self):
        self.check(Field("k", "K", FLOAT, 0.0), "1.5", 1.5)
        self.check(Field("k", "K", FLOAT, 2.0), "", 2.0)

    def test_float_refuses_words(self):
        value, problem = Field("k", "Rate", FLOAT, 0.0).parse("abc")
        self.assertEqual(value, 0.0)
        self.assertEqual(problem, "Rate must be a number")

    def test_choice_keeps_the_text(self):
        self.check(Field("k", "K", CHOICE, "a", choices=("a", "b")), "b", "b")

    def test_multi_splits_and_lists(self):
        self.check(Field("k", "K", MULTI, (), choices=("a", "b")), "a, b", ["a", "b"])
        self.check(Field("k", "K", MULTI, (), choices=("a", "b")), ["x"], ["x"])

    def test_bool_reads_words(self):
        self.check(Field("k", "K", BOOL, False), "yes", True)
        self.check(Field("k", "K", BOOL, False), "off", False)
        self.check(Field("k", "K", BOOL, False), True, True)

    def test_file_and_dir_and_save_keep_the_path(self):
        self.check(Field("k", "K", FILE, ""), "/tmp/a.txt", "/tmp/a.txt")
        self.check(Field("k", "K", DIR, ""), "/tmp", "/tmp")
        self.check(Field("k", "K", SAVE, ""), "/tmp/out.txt", "/tmp/out.txt")

    def test_files_keeps_a_list_a_list_and_a_pipe_string_a_string(self):
        # A list used to be stringified into "['/tmp/a', '/tmp/b']", so a tool
        # asking for two paths was handed the text of a list.
        self.check(Field("k", "K", FILES, ()), ["/tmp/a", "/tmp/b"], ["/tmp/a", "/tmp/b"])
        self.check(Field("k", "K", FILES, ()), "/tmp/a|/tmp/b", "/tmp/a|/tmp/b")

    def test_color_keeps_the_hex(self):
        self.check(Field("k", "K", COLOR, "#000000"), "#ffffff", "#ffffff")

    def test_slider_never_complains(self):
        self.check(Field("k", "K", SLIDER, 0.5), "0.75", 0.75)
        # A slider cannot be typed into, so an unreadable value is the default
        # rather than a message nobody could act on.
        self.check(Field("k", "K", SLIDER, 0.5), BAD, 0.5)

    def test_every_kind_is_covered(self):
        covered = {TEXT, PASSWORD, MULTILINE, INT, FLOAT, CHOICE, MULTI, BOOL,
                   FILE, FILES, DIR, SAVE, COLOR, SLIDER}
        self.assertEqual(covered, KINDS_UNDER_TEST)


class ExecuteNeverRaises(unittest.TestCase):
    """The runner's contract, checked on the input that broke it."""

    def test_a_typo_in_a_number_box_is_a_message(self):
        tool = tool_with(F.integer("n", "Count"))
        result = execute(tool, {"n": "abc"})
        self.assertFalse(result.ok)
        self.assertEqual(result.error, "Count must be a whole number")

    def test_the_tool_is_not_run_on_a_value_it_could_not_read(self):
        calls = []

        def run(values, ctx):
            calls.append(values)
            return "ran"

        result = execute(tool_with(F.number("n", "Rate"), run), {"n": "abc"})
        self.assertFalse(result.ok)
        self.assertEqual(calls, [])

    def test_a_typo_and_a_missing_required_field_are_both_reported(self):
        tool = Tool(id="two", name="Two", category="Test", summary="two",
                    run=lambda values, ctx: None,
                    fields=(F.integer("n", "Count"), F.text("who", "Name", required=True)))
        result = execute(tool, {"n": "abc", "who": "  "})
        self.assertFalse(result.ok)
        self.assertIn("Count must be a whole number", result.error)
        self.assertIn("Name is required", result.error)

    def test_a_readable_value_still_runs(self):
        result = execute(tool_with(F.integer("n", "Count")), {"n": "42"})
        self.assertTrue(result.ok, result.error)
        self.assertEqual(result.text, "42")

    def test_a_field_the_tool_never_declared_is_passed_through(self):
        payload, problems = tool_with(F.text("a", "A")).coerce_values({"a": "x", "z": 1})
        self.assertEqual(payload["z"], 1)
        self.assertEqual(problems, [])

    def test_normalise_still_returns_values_alone(self):
        """The old entry point keeps working for callers that only want values."""
        tool = tool_with(F.integer("n", "Count", default=9))
        self.assertEqual(tool.normalise({"n": "abc"}), {"n": 9})

    def test_parse_never_raises_for_any_kind(self):
        for kind in sorted(KINDS_UNDER_TEST):
            field = Field("k", "K", kind, 0, choices=("a", "b"))
            for raw in (None, "", "abc", 0, [], {}, 3.5, BAD):
                try:
                    field.parse(raw)
                except Exception as exc:  # noqa: BLE001 - the whole point
                    self.fail(f"{kind} raised {type(exc).__name__} on {raw!r}: {exc}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
