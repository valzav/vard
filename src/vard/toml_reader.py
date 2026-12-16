"""Read TOML whose every integer Python can write as decimal text.

Python reads and writes an integer of at most `sys.get_int_max_str_digits()` decimal
digits. tomllib applies the limit to a decimal integer and raises a plain ValueError,
the parent of TOMLDecodeError. It reads a hexadecimal, octal, or binary integer of any
length, so a later message that writes one fails with a traceback. These
readers raise the same ValueError for both, so a caller that reports a ValueError as
invalid TOML reports them too.
"""

from __future__ import annotations

import tomllib
from typing import BinaryIO


def loads(text: str) -> dict:
    data = tomllib.loads(text)
    _write_integers(data)
    return data


def load(file: BinaryIO) -> dict:
    data = tomllib.load(file)
    _write_integers(data)
    return data


def _write_integers(value: object) -> None:
    match value:
        case bool():
            pass
        case int():
            str(value)  # raises ValueError beyond the limit
        case dict():
            for item in value.values():
                _write_integers(item)
        case list():
            for item in value:
                _write_integers(item)
