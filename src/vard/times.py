"""The spelling of a timestamp, which a model's text, a snapshot, and the key of a
record share."""

import datetime
import re

# Python holds the years 1 to 9999, and a time at their edge may leave them at the offset of UTC.
BEYOND = "is not within the years 0001 to 9999 at the offset of UTC"

SPELLING = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ](?:[01][0-9]|2[0-3]):[0-9]{2}"
    r"(?::[0-9]{2}(?:[.,][0-9]+)?)?"
    r"(?:Z|[+-][0-9]{2}(?::?(?P<minutes>[0-9]{2})(?::(?P<seconds>[0-9]{2}))?)?)"
)


def timestamp(text: str) -> datetime.datetime | None:
    """The time that text spells as a timestamp: ISO 8601 in its extended form, a
    date, `T` or a space, the hour and the minute, the second and its fraction after
    `.` or `,` where given, and `Z` or an offset, as `2026-01-01T12:00:00+02:00`,
    `+02`, `+0200`, or `+02:00:00`. None for another text: Python's parser reads
    `10:05.5` as half a second past 10:05 and not as 10:05:30, and an offset of
    minute 60 as an hour, so the spelling is checked first. Hour 24 is not a
    timestamp, though Python 3.14 reads it, and an offset has no fraction of a
    second: Python reads `+00:00:00.5` as no offset."""
    found = SPELLING.fullmatch(text)
    if found is None:
        return None
    for part in ("minutes", "seconds"):
        if found[part] is not None and int(found[part]) >= 60:
            return None
    try:
        return datetime.datetime.fromisoformat(text)
    except ValueError:
        return None


def utc(moment: datetime.datetime) -> datetime.datetime | None:
    """The time at the offset of UTC; None where it leaves the years 0001 to 9999
    there, as `9999-12-31T23:00:00-02:00` does."""
    try:
        return moment.astimezone(datetime.UTC)
    except OverflowError:
        return None
