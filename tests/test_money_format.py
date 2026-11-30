"""Focused tests for rupee amounts (``inr`` and the money tools that use it).

The catalogue had two ways to write a rupee amount. ``Format Indian Currency``
grouped the Indian way (``₹12,34,567``) with a loop of its own; the GST
Calculator, the Loan EMI Calculator and Compound Interest wrote
``f"₹{value:,.2f}"``, which is western grouping — so the same amount read
``₹1,234,567.00`` in one tool and ``₹12,34,567`` in another. These cases pin the
one formatter every money row now goes through:

* the lakh and crore boundaries group the Indian way, not the western way;
* paise survive, and a fraction that rounds up carries into the rupees
  (``1.999`` is ``₹2.00``, not the ``₹1.100`` the old split produced);
* a negative amount keeps its sign, and a negative that rounds to nothing
  does not show a bare minus;
* each money tool's own output carries the grouping, read back from the
  table the tool prints — ``₹12,34,567`` included.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import registry  # noqa: E402
from core.runner import execute  # noqa: E402
from tools._util import inr  # noqa: E402

# Two or more ",ddd" groups with no two-digit head: the western grouping an
# Indian amount must never be shown in ("1,234,567" matches, "12,34,567" does
# not, because the group after "12" is two digits).
WESTERN = re.compile(r"₹\d{1,3}(?:,\d{3}){2,}")


def run(tool_id: str, **values) -> str:
    """Run a tool and return everything it printed, refusing a silent failure."""
    tool = registry.get(tool_id)
    payload = {**{f.key: f.default for f in tool.fields}, **values}
    result = execute(tool, payload)
    if not result.ok:
        raise AssertionError(f"{tool_id} refused: {result.error}\n{result.text}")
    return result.text


class Formatter(unittest.TestCase):
    def test_the_row_is_read_back_as_written(self):
        self.assertEqual(inr(1234567), "₹12,34,567.00")
        self.assertEqual(inr(1234567, 0), "₹12,34,567")

    def test_the_boundaries_group_the_indian_way(self):
        # Each of these is a number whose western grouping differs, so a
        # formatter that fell back to f"{x:,}" fails every line.
        self.assertEqual(inr(999, 0), "₹999")
        self.assertEqual(inr(1000, 0), "₹1,000")
        self.assertEqual(inr(99999, 0), "₹99,999")
        self.assertEqual(inr(100000, 0), "₹1,00,000")
        self.assertEqual(inr(10000000, 0), "₹1,00,00,000")
        self.assertEqual(inr(12345678.5), "₹1,23,45,678.50")

    def test_paise_survive_and_a_carry_reaches_the_rupees(self):
        self.assertEqual(inr(1234567.05), "₹12,34,567.05")
        self.assertEqual(inr(1234567.5), "₹12,34,567.50")
        self.assertEqual(inr(1.999), "₹2.00")
        self.assertEqual(inr(1.999, 0), "₹2")

    def test_a_negative_keeps_its_sign_and_nothing_else(self):
        self.assertEqual(inr(-1234567), "-₹12,34,567.00")
        self.assertEqual(inr(-500, 0), "-₹500")
        # A negative that rounds away must not print a bare minus.
        self.assertEqual(inr(-0.001, 0), "₹0")


class MoneyTools(unittest.TestCase):
    def test_format_indian_currency_reads_back(self):
        text = run("indian-currency", amount=1234567.0)
        self.assertIn("₹12,34,567", text)
        self.assertIsNone(WESTERN.search(text), text)

    def test_gst_breakdown_is_grouped_the_indian_way(self):
        text = run("gst-calc", amount=1234567.0)
        # taxable value, the CGST/SGST halves and the total all carry it
        self.assertIn("₹12,34,567.00", text)
        self.assertIn("₹1,11,111.03", text)  # CGST and SGST halves
        self.assertIn("₹14,56,789.06", text)
        self.assertIsNone(WESTERN.search(text), text)

    def test_the_emi_year_table_is_grouped_the_indian_way(self):
        text = run("emi-calc", principal=1234567.0, years=3)
        self.assertIn("₹", text)
        self.assertIsNone(WESTERN.search(text), text)

    def test_compound_interest_balance_is_grouped_the_indian_way(self):
        text = run("compound-interest", principal=1234567.0, years=2, rate=12.0)
        # year 1 closes at 1,234,567 x 1.12 = 1,382,715.04
        self.assertIn("₹13,82,715", text)
        self.assertIsNone(WESTERN.search(text), text)

    def test_the_lakh_boundary_is_not_western_in_any_money_tool(self):
        # ₹1,00,000 is the amount most likely to expose f"{x:,.2f}": western
        # grouping writes it ₹100,000.00, which the regex above catches.
        for tool_id, values in (
            ("gst-calc", {"amount": 100000.0}),
            ("compound-interest", {"principal": 100000.0, "years": 1, "rate": 0.0}),
        ):
            text = run(tool_id, **values)
            self.assertIn("₹1,00,000", text, tool_id)
            self.assertIsNone(WESTERN.search(text), f"{tool_id}: {text}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
