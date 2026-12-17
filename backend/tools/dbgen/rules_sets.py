"""The schema rules and the revision rules the build applies, in the order it applies them."""

from __future__ import annotations

from collections.abc import Callable

from .rules_closed_values import rule_closed_value_columns_have_a_check
from .rules_references import (
    rule_foreign_keys_are_indexed,
    rule_foreign_keys_declare_on_delete,
    rule_reference_columns_have_a_foreign_key,
)
from .rules_revisions import (
    CheckHistory,
    rule_revisions_keep_their_checks,
    rule_revisions_keep_their_triggers,
)
from .rules_rows import (
    rule_every_column_has_a_python_type,
    rule_names_fit_a_row,
    rule_shared_tables_match,
)
from .rules_strict import rule_new_tables_are_strict
from .rules_tables import Schema

REVISION_RULES: tuple[Callable[[CheckHistory], list[str]], ...] = (
    rule_revisions_keep_their_checks,
    rule_revisions_keep_their_triggers,
)


def revision_problems(history: CheckHistory) -> list[str]:
    return [problem for rule in REVISION_RULES for problem in rule(history)]


SCHEMA_RULES: tuple[Callable[[Schema], list[str]], ...] = (
    rule_every_column_has_a_python_type,
    rule_names_fit_a_row,
    rule_shared_tables_match,
    rule_reference_columns_have_a_foreign_key,
    rule_foreign_keys_are_indexed,
    rule_foreign_keys_declare_on_delete,
    rule_new_tables_are_strict,
    rule_closed_value_columns_have_a_check,
)


def schema_problems(schema: Schema) -> list[str]:
    return [problem for rule in SCHEMA_RULES for problem in rule(schema)]
