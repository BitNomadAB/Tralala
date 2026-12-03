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
)
from app.core.errors import ValidationFailure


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
