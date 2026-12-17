"""Timestamps: ISO 8601 in, normalized UTC out, anything else refused at the boundary."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.core.dates import (
    is_date,
    iso_utc,
    normalize_timestamp,
    parse_due_filter,
    parse_moment,
    parse_moment_filter,
    utc_moment,
    utcnow,
)
from app.core.errors import ValidationFailure
from tests.unit.clocks import clock_at, moment


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2027-01-15", "2027-01-15T00:00:00Z"),
        (" 2027-01-15 ", "2027-01-15T00:00:00Z"),
        ("2027-01-15T10:30:00", "2027-01-15T10:30:00Z"),
        ("2027-01-15T10:30:00Z", "2027-01-15T10:30:00Z"),
        ("2027-01-15T10:30:00+02:00", "2027-01-15T08:30:00Z"),
        ("2027-01-15T00:30:00-01:00", "2027-01-15T01:30:00Z"),
        ("2027-01-15T10:30:00.987654Z", "2027-01-15T10:30:00Z"),
        (None, None),
        ("", None),
        ("   ", None),
    ],
)
def test_a_timestamp_is_normalized_to_utc(value: str | None, expected: str | None) -> None:
    assert normalize_timestamp(value) == expected
    assert normalize_timestamp(value) == expected


@pytest.mark.parametrize(
    "value", ["next tuesday", "2026-13-45", "15/01/2027", "2027-02-30", "2027-01-15T25:00:00"]
)
def test_free_text_is_not_a_timestamp(value: str) -> None:
    with pytest.raises(ValueError, match="ISO 8601"):
        normalize_timestamp(value)


def test_a_normalized_timestamp_stays_the_same() -> None:
    once = normalize_timestamp("2027-01-15T10:30:00+02:00")
    assert normalize_timestamp(once) == once


def test_a_due_filter_reports_a_structured_validation_error() -> None:
    with pytest.raises(ValidationFailure) as refused:
        parse_due_filter("soon")
    assert refused.value.status_code == 422
    assert refused.value.code == "validation_failed"
    assert refused.value.details == {"due_before": "soon"}


def test_a_valid_due_filter_passes_normalized() -> None:
    assert parse_due_filter("2027-01-15") == "2027-01-15T00:00:00Z"
    assert parse_due_filter(None) is None


def test_a_moment_is_written_in_utc_to_the_whole_second() -> None:
    moment = datetime(2027, 1, 15, 10, 30, 0, 987654, tzinfo=timezone(timedelta(hours=2)))
    assert iso_utc(moment) == "2027-01-15T08:30:00Z"


def test_a_moment_keeps_the_precision_it_was_given() -> None:
    assert parse_moment("2026-11-30T22:59:59.999Z") == datetime(
        2026, 11, 30, 22, 59, 59, 999000, tzinfo=UTC
    )
    assert parse_moment("2026-12-03") == datetime(2026, 12, 3, tzinfo=UTC)
    assert parse_moment(" ") is None
    assert is_date("2026-12-03")
    assert not is_date("2026-12-03T00:00:00Z")


def test_a_moment_filter_names_its_parameter_when_it_refuses() -> None:
    with pytest.raises(ValidationFailure) as refused:
        parse_moment_filter("from", "yesterday")
    assert refused.value.details == {"from": "yesterday"}
    assert refused.value.message == "from must be an ISO 8601 date or timestamp"


@pytest.mark.parametrize(
    ("instant", "stored"),
    [
        (datetime(2026, 11, 3, 10, 0, tzinfo=UTC), "2026-11-03T10:00:00Z"),
        (datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=UTC), "2026-12-31T23:59:59Z"),
        (datetime(2024, 2, 29, 0, 0, 0, 1, tzinfo=UTC), "2024-02-29T00:00:00Z"),
        (
            datetime(2027, 1, 1, 0, 30, 15, 500000, tzinfo=timezone(timedelta(hours=1))),
            "2026-12-31T23:30:15Z",
        ),
        (
            datetime(2026, 3, 29, 1, 0, 9, tzinfo=timezone(timedelta(hours=-5, minutes=-30))),
            "2026-03-29T06:30:09Z",
        ),
    ],
)
def test_a_clock_moment_is_stored_as_the_text_clock_wrote_it(
    instant: datetime, stored: str
) -> None:
    """A text clock wrote ``datetime.now(UTC)`` to the whole second with a ``Z``; the moment a
    clock gives, through ``iso_utc``, is that same text for the same instant."""
    assert iso_utc(instant) == stored
    assert iso_utc(instant) == instant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_the_text_clock_writes_the_moment_clock_through_iso_utc() -> None:
    before = iso_utc(utc_moment())
    written = utcnow()
    after = iso_utc(utc_moment())
    assert before <= written <= after
    assert iso_utc(moment(written)) == written


def test_a_test_clock_gives_the_moment_its_stored_text_names() -> None:
    assert clock_at("2026-11-03T10:00:00Z")() == datetime(2026, 11, 3, 10, tzinfo=UTC)
    assert iso_utc(moment("2026-12-02T09:00:00Z")) == "2026-12-02T09:00:00Z"
    for text in ("2026-11-03T10:00:00+00:00", "2026-11-03T10:00:00", "2026-11-03T10:00:00.5Z"):
        with pytest.raises(ValueError, match="stored timestamp"):
            moment(text)
