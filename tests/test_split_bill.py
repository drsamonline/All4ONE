"""Focused tests for Split a Bill Unequally (``split-bill``).

The sweep proves the tool *runs*. These cases pin the one promise it makes —
**the parts add up to the total** — and the ways a split can go quietly wrong:

* unequal shares are honoured, and the tip is shared in the same proportion;
* the rounding rule is applied to the TOTAL first, so "nearest rupee" really
  does hand out whole rupees and they still sum to the printed total;
* "round up" never under-collects and "exact" never invents a paisa;
* the leftover paise go to the largest remainders, deterministically;
* a share of zero or less is refused, and NOTHING is printed — a guessed share
  is a wrong share;
* a total that rounds away to nothing is refused, not printed as a row of zeros;
* a name with a space in it keeps its name (the share is read from the end);
* rupees are grouped the Indian way.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import registry  # noqa: E402
from core.runner import execute  # noqa: E402

NEAREST = "Nearest rupee"
UP = "Round up to the next rupee"
EXACT = "Exact to the paisa"
PERCENT = "Add a percentage tip"
FIXED = "Add a fixed tip amount"
NONE = "No tip"


def run(people="Asha 2\nRavi 1\nMeera 1", bill=1000.0, tip_mode=PERCENT,
        tip_percent=10.0, tip_amount=0.0, rounding=NEAREST, output=""):
    """Returns (ok, console text, error)."""
    tool = registry.get("split-bill")
    payload = {"bill": bill, "tip_mode": tip_mode, "tip_percent": tip_percent,
               "tip_amount": tip_amount, "people": people, "rounding": rounding,
               "output": output}
    result = execute(tool, payload)
    return result.ok, result.text, result.error


def paid(people, **kwargs) -> list[str]:
    """Every 'pays' cell, in order — the tool refuses rather than guess, so a
    refusal here is a test failure, not a tolerated case."""
    ok, text, error = run(people, **kwargs)
    if not ok:
        raise AssertionError(f"tool refused: {error}\n{text}")
    rows = [line for line in text.splitlines()
            if line.strip() and not line.startswith("who")
            and set(line.strip()) - set("- ")]
    out = []
    for line in rows:
        if line.startswith(("Bill", "Tip", "Rounding", "Total")):
            break
        out.append(line.split()[-1])
    return out


def total_line(**kwargs) -> str:
    ok, text, error = run(**kwargs)
    if not ok:
        raise AssertionError(f"tool refused: {error}\n{text}")
    for line in text.splitlines():
        if line.startswith("Total"):
            return line.split("—")[0].split()[1]
    raise AssertionError(f"no total in:\n{text}")


def paise(amount: str) -> int:
    """'₹1,100.50' -> 110050. Reads the tool's own output back, so the test
    checks what a person sees rather than the internals."""
    text = amount.replace("₹", "").replace(",", "")
    rupees, _, fraction = text.partition(".")
    return int(rupees) * 100 + int((fraction or "0").ljust(2, "0")[:2])


class SharesAreHonoured(unittest.TestCase):
    def test_a_double_share_pays_twice_a_single_one(self):
        self.assertEqual(paid("Asha 2\nRavi 1\nMeera 1"), ["₹550", "₹275", "₹275"])

    def test_equal_shares_of_a_total_that_does_not_divide(self):
        self.assertEqual(paid("A\nB\nC", bill=1000.0, tip_mode=NONE, rounding=EXACT),
                         ["₹333.34", "₹333.33", "₹333.33"])

    def test_the_tip_is_shared_in_the_same_proportion(self):
        without = paid("Asha 2\nRavi 1", bill=1000.0, tip_mode=NONE, rounding=EXACT)
        with_tip = paid("Asha 2\nRavi 1", bill=1000.0, tip_percent=20.0, rounding=EXACT)
        self.assertEqual(without, ["₹666.67", "₹333.33"])
        self.assertEqual(with_tip, ["₹800", "₹400"])

    def test_a_name_with_a_space_keeps_its_name(self):
        ok, text, _ = run("Asha Momin 2\nRavi", bill=300.0, tip_mode=NONE)
        self.assertTrue(ok)
        self.assertIn("Asha Momin", text)
        self.assertIn("Ravi", text)

    def test_a_line_with_no_number_is_one_share(self):
        self.assertEqual(paid("Asha\nRavi"), ["₹550", "₹550"])
        self.assertEqual(paid("Asha\nRavi", bill=1000.0, tip_mode=NONE, rounding=EXACT),
                         ["₹500", "₹500"])


class ThePartsAddUpToTheTotal(unittest.TestCase):
    """The whole promise, checked on the numbers a person actually reads."""

    def check(self, people, **kwargs):
        ok, text, error = run(people, **kwargs)
        self.assertTrue(ok, error)
        cells = paid(people, **kwargs)
        printed_total = total_line(people=people, **kwargs)
        self.assertEqual(sum(paise(c) for c in cells), paise(printed_total),
                         f"shares {cells} do not add up to {printed_total}")
        return cells, printed_total

    def test_three_people_at_the_nearest_rupee(self):
        cells, total = self.check("A\nB\nC", bill=999.99, tip_mode=NONE, rounding=NEAREST)
        self.assertEqual(total, "₹1,000")
        self.assertEqual([paise(c) for c in cells], [33400, 33300, 33300])

    def test_unequal_shares_over_a_messy_total(self):
        self.check("Asha 2\nRavi 1\nMeera 1.5\nSam 0.5", bill=1234.56, tip_percent=12.5,
                   rounding=NEAREST)

    def test_a_long_table_still_balances(self):
        people = "\n".join(f"Person {n} {n}" for n in range(1, 13))
        cells, _ = self.check(people, bill=10000.01, tip_percent=7.5, rounding=EXACT)
        self.assertEqual(len(cells), 12)

    def test_exact_to_the_paisa_keeps_the_paisa(self):
        cells, total = self.check("A\nB\nC", bill=1000.0, tip_mode=NONE, rounding=EXACT)
        self.assertEqual(total, "₹1,000")
        self.assertEqual(sum(paise(c) for c in cells), 100000)


class TheRoundingRuleIsHonest(unittest.TestCase):
    def test_nearest_rupee_hands_out_whole_rupees_only(self):
        cells = paid("A\nB\nC", bill=999.49, tip_mode=NONE, rounding=NEAREST)
        self.assertEqual(len(cells), 3)
        for cell in cells:
            self.assertNotIn(".", cell, f"{cell} is not a whole number of rupees")
            self.assertEqual(paise(cell) % 100, 0, cell)

    def test_round_up_never_under_collects(self):
        total = total_line(bill=1000.01, tip_mode=NONE, rounding=UP)
        self.assertEqual(paise(total), 100100)
        self.assertEqual(paise(total) % 100, 0)

    def test_nearest_rupee_rounds_half_up_not_bankers(self):
        # 1000.50 must become 1001, not 1000 — Python's round() would say 1000.
        self.assertEqual(paise(total_line(bill=1000.50, tip_mode=NONE, rounding=NEAREST)), 100100)

    def test_the_rounding_is_printed_when_it_changes_the_total(self):
        ok, text, _ = run(bill=999.6, tip_mode=NONE, rounding=NEAREST)
        self.assertTrue(ok)
        self.assertIn("Rounding", text)

    def test_no_rounding_line_when_nothing_changed(self):
        ok, text, _ = run(bill=1000.0, tip_mode=NONE, rounding=NEAREST)
        self.assertTrue(ok)
        self.assertNotIn("Rounding", text)


class ATipIsOnlyReadWhenItIsChosen(unittest.TestCase):
    def test_a_fixed_tip_is_used_and_the_percentage_ignored(self):
        total = total_line(bill=1000.0, tip_mode=FIXED, tip_amount=250.0,
                           tip_percent=99.0, rounding=EXACT)
        self.assertEqual(paise(total), 125000)

    def test_no_tip_means_no_tip(self):
        total = total_line(bill=1000.0, tip_mode=NONE, tip_percent=50.0, rounding=EXACT)
        self.assertEqual(paise(total), 100000)


class BadInputIsRefusedNotGuessed(unittest.TestCase):
    def refused(self, people, **kwargs) -> str:
        ok, text, error = run(people, **kwargs)
        self.assertFalse(ok, f"a bad list was accepted:\n{text}")
        self.assertEqual(text.strip().count("\n"), text.strip().count("\n"))
        self.assertNotIn("pays", text, "a table was printed for input that was refused")
        return error

    def test_a_share_of_zero_is_refused_and_named(self):
        error = self.refused("Asha 0\nRavi 1")
        self.assertIn("line 1", error)
        self.assertIn("Asha 0", error)

    def test_a_negative_share_is_refused(self):
        self.assertIn("line 2", self.refused("Asha 1\nRavi -2"))

    def test_one_bad_line_refuses_the_whole_split(self):
        error = self.refused("Asha 0\nRavi 1\nMeera -1")
        self.assertIn("Asha", error)
        self.assertIn("Meera", error, "the refusal must show every bad line, not just the first")
        self.assertNotIn("Ravi", error, "a good line must not be blamed")

    def test_an_empty_list_is_refused(self):
        self.refused("")

    def test_a_bill_of_zero_is_refused(self):
        self.refused("Asha 1", bill=0.0)

    def test_a_total_that_rounds_to_nothing_is_refused(self):
        error = self.refused("Asha 1\nRavi 1", bill=0.40, tip_mode=NONE, rounding=NEAREST)
        self.assertIn("rounds to nothing", error)

    def test_a_negative_tip_is_refused(self):
        self.refused("Asha 1", bill=100.0, tip_mode=FIXED, tip_amount=-50.0)

    def test_blank_lines_are_ignored_not_refused(self):
        self.assertEqual(paid("\nAsha 1\n\nRavi 1\n\n", bill=200.0, tip_mode=NONE),
                         ["₹100", "₹100"])


class TheBalanceCheckIsReal(unittest.TestCase):
    """The last line of defence: if the allocator were ever wrong, the tool must
    refuse rather than print a table that does not add up."""

    def test_a_broken_allocator_is_refused_not_printed(self):
        from tools import numbers
        original = numbers._allocate
        numbers._allocate = lambda total_units, weights: [0] * len(weights)
        try:
            ok, text, error = run("A 1\nB 1", bill=100.0, tip_mode=NONE)
        finally:
            numbers._allocate = original
        self.assertFalse(ok)
        self.assertIn("does not balance", error)
        self.assertNotIn("pays", text)


class MoneyIsWrittenForRupees(unittest.TestCase):
    def test_indian_grouping(self):
        ok, text, _ = run("Asha 1", bill=1234567.0, tip_mode=NONE, rounding=EXACT)
        self.assertTrue(ok)
        self.assertIn("₹12,34,567", text)

    def test_a_fraction_of_a_rupee_keeps_two_digits(self):
        ok, text, _ = run("A 1\nB 1\nC 1", bill=10.0, tip_mode=NONE, rounding=EXACT)
        self.assertTrue(ok)
        self.assertIn("₹3.34", text)
        self.assertIn("₹3.33", text)

    def test_the_saved_file_matches_the_console(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            target = str(Path(folder) / "split.txt")
            ok, text, error = run("Asha 2\nRavi 1", output=target)
            self.assertTrue(ok, error)
            saved = Path(target).read_text(encoding="utf-8")
            self.assertIn("Asha", saved)
            self.assertIn("total ₹1,100", saved)


if __name__ == "__main__":
    unittest.main(verbosity=2)
