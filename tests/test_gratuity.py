"""Focused tests for the Gratuity Calculator (``gratuity``).

The sweep proves the tool *runs*. These cases pin the four places the statutory
sum is commonly got wrong, each of them a way the number comes out too high:

* **15/26, not 15/30.** A month is 26 working days under the Payment of Gratuity
  Act, so half a month's wages is 15/26 of the monthly figure. 15/30 is the
  income-tax convention for establishments the Act does not cover, and the tool
  keeps the two apart instead of quietly offering one as the other;
* **six months is not "in excess of six months".** The proviso to s.4(2) rounds a
  part-year up only when it is MORE than six months, so 10 years 6 months counts
  as 10 and 10 years 7 months counts as 11 — a difference of one whole year's
  gratuity on the same wages;
* **the five-year bar is measured on service, not on the rounded count.** Four
  years and eleven months rounds to five years of *service counted* and is still
  under five years of continuous service, so nothing is payable (s.4(1));
* **the ₹20 lakh ceiling caps what is payable, not what the formula gives.** The
  formula amount is reported beside the capped one, so the shortfall is visible
  rather than lost, and the ceiling is not applied to the 15/30 convention where
  it is an exemption limit and not a payment cap.

Every expected figure below is hand-computed from s.4(2) — 15 × wages × years ÷ 26
— so a change to the arithmetic cannot pass by agreeing with itself.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import registry  # noqa: E402
from core.runner import execute  # noqa: E402
from core.tool import ToolError  # noqa: E402

TOOL = "gratuity"


def run(wages=30000.0, years=10, months=0, covered=True):
    """Returns (ok, text, error, parsed result dict or None)."""
    tool = registry.get(TOOL)
    result = execute(tool, {"wages": wages, "years": years, "months": months,
                            "covered": covered})
    data = None
    if result.ok and "{" in result.text:
        data = json.loads(result.text[result.text.index("{"):])
    return result.ok, result.text, result.error, data


class Arithmetic(unittest.TestCase):
    def test_ten_full_years_is_fifteen_over_twenty_six(self):
        # 15 x 30000 x 10 / 26 = 4500000 / 26 = 173076.923...
        ok, text, error, data = run()
        self.assertTrue(ok, error)
        self.assertEqual(data["counted_years"], 10)
        self.assertEqual(data["formula_amount"], 173076.92)
        self.assertEqual(data["payable"], 173076.92)
        self.assertFalse(data["capped"])
        self.assertTrue(data["eligible"])

    def test_rounding_is_to_paise(self):
        # 15 x 45000 x 7 / 26 = 4725000 / 26 = 181730.769...
        ok, _, error, data = run(wages=45000.0, years=7)
        self.assertTrue(ok, error)
        self.assertEqual(data["formula_amount"], 181730.77)

    def test_seven_extra_months_count_as_a_year(self):
        # 15 x 30000 x 11 / 26 = 4950000 / 26 = 190384.615...
        ok, text, error, data = run(years=10, months=7)
        self.assertTrue(ok, error)
        self.assertEqual(data["counted_years"], 11)
        self.assertEqual(data["payable"], 190384.62)

    def test_six_exactly_does_not_count_as_a_year(self):
        ok, text, error, data = run(years=10, months=6)
        self.assertTrue(ok, error)
        self.assertEqual(data["counted_years"], 10)
        self.assertEqual(data["payable"], 173076.92)
        self.assertIn("not 'in excess of six months'", text)

    def test_five_months_does_not_count_as_a_year(self):
        ok, _, error, data = run(years=10, months=5)
        self.assertTrue(ok, error)
        self.assertEqual(data["counted_years"], 10)

    def test_a_full_year_of_extra_months_is_refused_not_wrapped(self):
        # 12 months is a year and belongs in the years box; accepting it would
        # silently pay for a year that was never completed.
        ok, _, error, _ = run(years=10, months=12)
        self.assertFalse(ok)
        self.assertIn("0 to 11", error)


class Eligibility(unittest.TestCase):
    def test_four_years_eleven_months_counts_five_but_pays_nothing(self):
        # 15 x 30000 x 5 / 26 = 86538.461... accrued, but 4.92 years of service.
        ok, text, error, data = run(years=4, months=11)
        self.assertTrue(ok, error)
        self.assertEqual(data["counted_years"], 5)
        self.assertEqual(data["formula_amount"], 86538.46)
        self.assertFalse(data["eligible"])
        self.assertEqual(data["payable"], 0.0)
        self.assertIn("s.4(1)", text)

    def test_exactly_five_years_is_payable(self):
        ok, _, error, data = run(years=5, months=0)
        self.assertTrue(ok, error)
        self.assertTrue(data["eligible"])
        self.assertGreater(data["payable"], 0)

    def test_zero_service_is_refused(self):
        ok, _, error, _ = run(years=0, months=0)
        self.assertFalse(ok)
        self.assertIn("how long", error)


class Ceiling(unittest.TestCase):
    def test_the_cap_caps_the_payment_and_shows_the_shortfall(self):
        # 15 x 200000 x 30 / 26 = 90000000 / 26 = 3461538.461...
        ok, text, error, data = run(wages=200000.0, years=30)
        self.assertTrue(ok, error)
        self.assertEqual(data["formula_amount"], 3461538.46)
        self.assertTrue(data["capped"])
        self.assertEqual(data["payable"], 2000000.0)
        self.assertIn("1,461,538.46 above it", text)

    def test_just_under_the_cap_is_not_capped(self):
        # 15 x 30000 x 30 / 26 = 13500000 / 26 = 519230.769...
        ok, _, error, data = run(wages=30000.0, years=30)
        self.assertTrue(ok, error)
        self.assertFalse(data["capped"])
        self.assertEqual(data["payable"], 519230.77)


class OutsideTheAct(unittest.TestCase):
    def test_fifteen_over_thirty_is_offered_as_the_tax_convention(self):
        # 15 x 30000 x 10 / 30 = 150000 exactly
        ok, text, error, data = run(covered=False)
        self.assertTrue(ok, error)
        self.assertEqual(data["payable"], 150000.0)
        self.assertIn("s.10(10)", text)

    def test_the_ceiling_does_not_cap_the_tax_convention(self):
        # 15 x 200000 x 30 / 30 = 3000000, above the ceiling and still not capped
        ok, _, error, data = run(wages=200000.0, years=30, covered=False)
        self.assertTrue(ok, error)
        self.assertFalse(data["capped"])
        self.assertEqual(data["payable"], 3000000.0)


class BadInput(unittest.TestCase):
    def test_zero_wages_is_refused(self):
        ok, _, error, _ = run(wages=0)
        self.assertFalse(ok)
        self.assertIn("wages", error)

    def test_infinite_wages_are_refused(self):
        ok, _, error, _ = run(wages=float("inf"))
        self.assertFalse(ok)

    def test_a_string_where_a_number_belongs_is_a_tool_error(self):
        # The field is a number spinner, so the real path coerces before the
        # tool runs. This pins the guard underneath it: a value that reaches
        # the arithmetic as a string is refused, not multiplied.
        tool = registry.get(TOOL)

        class Ctx:
            def log(self, message=""):
                pass

        with self.assertRaises(ToolError):
            tool.run({"wages": "thirty thousand", "years": 10, "months": 0,
                      "covered": True}, Ctx())


class Catalogue(unittest.TestCase):
    def test_the_tool_is_in_the_catalogue(self):
        tool = registry.get(TOOL)
        self.assertEqual(tool.category, "Numbers")
        self.assertIn("Gratuity", tool.name)

    def test_the_default_run_is_well_formed(self):
        ok, _, error, data = run()
        self.assertTrue(ok, error)
        self.assertEqual(set(data), {"counted_years", "service_years", "formula_amount",
                                     "capped", "eligible", "payable"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
