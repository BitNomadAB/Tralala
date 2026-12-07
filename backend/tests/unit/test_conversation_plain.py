"""Unit tests for ``conversation_plain`` (for_you plain-language validation)."""

from __future__ import annotations

import pytest

from app.core.errors import ValidationFailure
from app.services.conversation_plain import (
    FOR_YOU_INVALID,
    FOR_YOU_MAX_CHARS,
    FOR_YOU_REQUIRED,
    check_for_you,
    require_for_you,
)


def test_accepts_clean_human_prose_and_known_names() -> None:
    text = "The login form now shows clear dates for AcmePortal and stays easy to scan."
    assert check_for_you(text, known=["AcmePortal"]) == []
    assert require_for_you(f"  {text}  ", known=["AcmePortal"]) == text


def test_refuses_missing_or_blank_for_you() -> None:
    for value in (None, "", "   "):
        with pytest.raises(ValidationFailure) as refused:
            require_for_you(value)
        assert refused.value.code == FOR_YOU_REQUIRED
        assert refused.value.details == {"field": "for_you", "rule": "required"}


def test_refuses_code_paths_uuids_and_raw_symbols_with_exact_rules() -> None:
    cases = [
        ("See ```python\nprint(1)\n``` for details.", "code_fence"),
        ("Updated `handle_request` to retry once.", "code_span"),
        ("Changed backend/app/main.py to register the route.", "file_path"),
        ("Check DiscussionView.tsx for the toggle.", "file_path"),
        ("Linked 11111111-1111-4111-8111-111111111111 directly.", "id"),
        ("Call snake_case_helper before saving.", "code_symbol"),
        ("The camelCaseHelper updates the cache.", "code_symbol"),
    ]
    for text, expected_rule in cases:
        problems = check_for_you(text)
        assert any(problem["rule"] == expected_rule for problem in problems), (
            f"Expected rule {expected_rule} for {text!r}, got {problems!r}"
        )
        with pytest.raises(ValidationFailure) as refused:
            require_for_you(text)
        assert refused.value.code == FOR_YOU_INVALID
        assert refused.value.details is not None
        assert refused.value.details["field"] == "for_you"


def test_refuses_text_exceeding_max_length() -> None:
    long_text = "a " * (FOR_YOU_MAX_CHARS // 2 + 10)
    with pytest.raises(ValidationFailure) as refused:
        require_for_you(long_text)
    assert refused.value.code == FOR_YOU_INVALID
    assert "max_length" in str(refused.value.details)
