"""The canonical form of a decimal (vard.decimals)."""

from __future__ import annotations

import unittest
from fractions import Fraction

from vard import decimals
from vard.decimals import DecimalError, canonical, parse


class CanonicalForm(unittest.TestCase):
    def test_decimal_values_lose_trailing_zeros_and_signed_zero(self):
        cases = {
            "100.00": "100",
            "-0.0": "0",
            "007.50": "7.5",
            "0.10": "0.1",
            "-0.75": "-0.75",
            "3": "3",
        }
        for written, expected in cases.items():
            self.assertEqual(canonical(parse(written)), expected, written)

    def test_a_quotient_without_a_finite_expansion_is_a_reduced_fraction(self):
        self.assertEqual(canonical(Fraction(2, 6)), "1/3")
        self.assertEqual(canonical(Fraction(-4, 14)), "-2/7")
        self.assertEqual(canonical(parse("6/4")), "1.5")

    def test_text_that_is_not_a_number_is_rejected(self):
        for written in ["", "-", "1.", ".5", "1e3", "+1", "1/0", "1 ", "١"]:
            with self.assertRaises(DecimalError, msg=written):
                parse(written)

    def test_a_value_has_no_limit_of_size(self):
        self.assertEqual(canonical(Fraction(2**127)), str(2**127))
        self.assertEqual(canonical(Fraction(1, 2**39)), f"0.{5**39:039d}")
        self.assertEqual(canonical(Fraction(1, 3**90)), f"1/{3**90}")

    def test_a_number_of_more_digits_than_python_writes_is_written(self):
        # Python writes an `int` of at most 4,300 digits unless the environment sets another limit, and a line may compute a longer number.
        third = Fraction(10**4999 // 3, 10**4999)
        self.assertEqual(canonical(third), "0." + "3" * 4999)
        self.assertEqual(parse(canonical(third)), third)
        self.assertEqual(parse("1" + "0" * 5000 + "/3"), Fraction(10**5000, 3))
        self.assertEqual(canonical(Fraction(-(10**5000))), "-1" + "0" * 5000)
        self.assertEqual(canonical(Fraction(10**5000, 3)), "1" + "0" * 5000 + "/3")
        self.assertEqual(decimals.integer_digits(Fraction(10**5000)), 5001)

    def test_places_and_integer_digits(self):
        self.assertEqual(decimals.places(parse("12.50")), 1)
        self.assertEqual(decimals.places(Fraction(1, 3)), None)
        self.assertEqual(decimals.integer_digits(parse("-9999.5")), 4)
        self.assertEqual(decimals.integer_digits(parse("0.5")), 0)


if __name__ == "__main__":
    unittest.main()
