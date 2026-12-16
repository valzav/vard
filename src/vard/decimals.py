"""Exact decimals (docs/language-reference.md §5.4).

A decimal is an exact number, which has no limit of size. A row carries one as text in canonical form, so equal numbers are equal texts everywhere: a value with a finite decimal expansion is written in decimal, with no trailing zeros, no "-0", and no leading zeros ("12.5", "-0.75", "3"), and any other value is a reduced fraction ("1/3").
"""

from __future__ import annotations

import re
from decimal import Decimal
from fractions import Fraction

_NUMBER = re.compile(r"(-?)([0-9]+)(?:\.([0-9]+)|/([0-9]+))?")


class DecimalError(ValueError):
    pass


def parse(text: str) -> Fraction:
    """Read "[-]digits[.digits]" or "[-]digits/digits"."""
    match = _NUMBER.fullmatch(text)
    if match is None:
        raise DecimalError(f"{text!r} is not a decimal number")
    sign, whole, places, denominator = match.groups()
    if denominator is not None:
        if _read(denominator) == 0:
            raise DecimalError(f"{text!r} has a zero denominator")
        value = Fraction(_read(whole), _read(denominator))
    else:
        value = Fraction(_read(whole + (places or "")), 10 ** len(places or ""))
    return -value if sign else value


def _read(digits: str) -> int:
    """The whole number that digits write. Python reads an `int` of at most `sys.get_int_max_str_digits()` digits from text, and a decimal has no limit of size: a `Decimal` reads one of any size."""
    return int(Decimal(digits))


def canonical(value: Fraction | int) -> str:
    """The canonical text of `value`."""
    value = Fraction(value)
    n, d = value.numerator, value.denominator
    count = places(value)
    if count is None:
        return f"{_written(n)}/{_written(d)}"
    if count == 0:
        return _written(n)
    digits = _written(abs(n) * (10**count // d)).zfill(count + 1)
    return f"{'-' if n < 0 else ''}{digits[:-count]}.{digits[-count:]}"


def _written(n: int) -> str:
    """A whole number as text, of any size, as `_read` reads one."""
    return str(Decimal(n))


def places(value: Fraction) -> int | None:
    """The number of decimal places of `value`, or None when its expansion does not end."""
    d = value.denominator
    twos = fives = 0
    while d % 2 == 0:
        d //= 2
        twos += 1
    while d % 5 == 0:
        d //= 5
        fives += 1
    return max(twos, fives) if d == 1 else None


def integer_digits(value: Fraction) -> int:
    """The number of digits before the decimal point; 0 for a value below 1."""
    whole = abs(value.numerator) // value.denominator
    return len(_written(whole)) if whole else 0
