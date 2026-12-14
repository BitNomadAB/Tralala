"""The ``Idempotency-Key`` header: absent means no key, a good one comes back trimmed, and a
malformed one is a validation failure (422), never a 401 that would sign the web client out."""

from __future__ import annotations

import pytest

from app.api.deps import idempotency_key
from app.core.errors import ValidationFailure


def test_no_header_means_no_key() -> None:
    assert idempotency_key(None) is None


def test_a_good_key_comes_back_trimmed() -> None:
    assert idempotency_key("  5f2c1b0a ") == "5f2c1b0a"


def test_a_key_of_200_characters_is_accepted() -> None:
    assert idempotency_key("k" * 200) == "k" * 200


@pytest.mark.parametrize("value", ["", "   ", "k" * 201])
def test_an_empty_or_over_long_key_is_a_validation_failure(value: str) -> None:
    with pytest.raises(ValidationFailure) as raised:
        idempotency_key(value)
    assert raised.value.status_code == 422
    assert raised.value.code == "invalid_idempotency_key"
