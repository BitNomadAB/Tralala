"""The build's schema rules, held to fixed schema descriptions (no database, no migration).

Every column that names a row has a foreign key or one reasoned list entry, every foreign key
starts an index and every foreign key declares its ON DELETE rule; every table a revision creates
after the listed ones is STRICT; every column that holds a closed set of values, a flag or a count
has a CHECK that names it, or one reasoned entry. ``python -m tools.dbgen`` runs the same functions
over the migrated schema and stops on the first problem.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

import pytest

from tools.dbgen import (
    rules,
    rules_check_sql,
    rules_closed_values,
    rules_record,
    rules_references,
    rules_revisions,
    rules_sets,
    rules_strict,
    rules_tables,
)
from tools.dbgen.rules_tables import Column, Exceptions, ForeignKey, Index, Table

NO_LISTS: Mapping[str, Exceptions] = {}
NO_UNCHECKED: Exceptions = {}


def column(name: str, *, nullable: bool = True) -> Column:
    return Column(name=name, declared="VARCHAR", python="str", nullable=nullable)


def parent() -> Table:
    return Table(name="loops", columns=(column("id", nullable=False),), strict=True)


def child(
    *columns: Column,
    keys: tuple[ForeignKey, ...] = (),
    indexes: tuple[Index, ...] = (),
) -> Table:
    return Table(
        name="phases",
        columns=(column("id", nullable=False), *columns),
        foreign_keys=keys,
        indexes=(Index("sqlite_autoindex_phases_1", ("id",)), *indexes),
        strict=True,
    )


def key(*columns: str, on_delete: str = "RESTRICT") -> ForeignKey:
    return ForeignKey(
        columns=columns, parent="loops", parent_columns=("id",) * len(columns), on_delete=on_delete
    )


def references(table: Table, lists: Mapping[str, Exceptions] = NO_LISTS) -> list[str]:
    return rules_references.rule_reference_columns_have_a_foreign_key(
        {"board": [parent(), table]}, lists
    )


def indexed(table: Table) -> list[str]:
    return rules_references.rule_foreign_keys_are_indexed({"board": [parent(), table]})


def on_delete(table: Table) -> list[str]:
    return rules_references.rule_foreign_keys_declare_on_delete({"board": [parent(), table]})


# --- every reference column has a foreign key ---------------------------------------------------


@pytest.mark.parametrize("name", ["loop_id", "approved_by"])
def test_a_reference_column_without_a_foreign_key_stops_the_build(name: str) -> None:
    assert references(child(column(name))) == [
        f"board: phases.{name} names a row but has no foreign key; add one in a new revision,"
        " or list the column in tools/dbgen/rules.py with the reason it cannot have one"
    ]


def test_a_reference_column_with_a_foreign_key_passes() -> None:
    table = child(column("loop_id"), keys=(key("loop_id"),))
    assert references(table) == []


def test_a_column_that_only_contains_id_is_not_a_reference() -> None:
    assert references(child(column("identity"), column("idle_by_default"), column("bypass"))) == []


def test_a_listed_column_needs_no_foreign_key() -> None:
    lists = {"CROSS_DATABASE": {("board", "phases", "actor_id"): rules.REGISTRY}}
    assert references(child(column("actor_id")), lists) == []


def test_a_list_entry_for_a_column_that_has_a_foreign_key_now_is_stale() -> None:
    lists = {"UNENFORCED": {("board", "phases", "loop_id"): "blocked"}}
    table = child(column("loop_id"), keys=(key("loop_id"),))
    assert references(table, lists) == [
        "board: phases.loop_id has a foreign key now; remove it from UNENFORCED in"
        " tools/dbgen/rules.py"
    ]


def test_a_list_entry_for_a_column_the_schema_lacks_is_stale() -> None:
    lists = {"CROSS_DATABASE": {("board", "phases", "gone_id"): rules.REGISTRY}}
    assert references(child(), lists) == [
        "board: phases.gone_id is on CROSS_DATABASE but the schema has no such column;"
        " remove the entry"
    ]


def test_a_list_entry_for_another_chain_is_not_judged_without_that_chain() -> None:
    lists = {"UNENFORCED": {("registry", "agents", "role_template_id"): "blocked"}}
    assert references(child(), lists) == []


def test_a_list_entry_for_a_column_not_named_like_a_reference_is_stale() -> None:
    lists = {"NOT_REFERENCES": {("board", "phases", "name"): "a name"}}
    assert references(child(column("name")), lists) == [
        "board: phases.name is not named like a reference; remove it from NOT_REFERENCES in"
        " tools/dbgen/rules.py"
    ]


def test_a_column_on_two_lists_stops_the_build() -> None:
    entry: rules_tables.ColumnKey = ("board", "phases", "actor_id")
    lists: Mapping[str, Exceptions] = {
        "CROSS_DATABASE": {entry: rules.REGISTRY},
        "UNENFORCED": {entry: "blocked"},
    }
    assert references(child(column("actor_id")), lists) == [
        "board: phases.actor_id is on CROSS_DATABASE and UNENFORCED; keep it on one list"
    ]


# --- every foreign key starts an index ----------------------------------------------------------


def test_a_foreign_key_without_an_index_stops_the_build() -> None:
    assert indexed(child(column("loop_id"), keys=(key("loop_id"),))) == [
        "board: phases.loop_id references loops but no index starts with it, so SQLite scans"
        " phases for every row deleted from loops; add the index in a new revision"
    ]


def test_an_index_that_has_the_column_second_does_not_count() -> None:
    table = child(
        column("loop_id"),
        column("number"),
        keys=(key("loop_id"),),
        indexes=(Index("ix_phases_number", ("number", "loop_id")),),
    )
    assert len(indexed(table)) == 1


def test_a_partial_index_does_not_count() -> None:
    table = child(
        column("loop_id"),
        keys=(key("loop_id"),),
        indexes=(Index("ux_phases_current", ("loop_id",), partial=True),),
    )
    assert len(indexed(table)) == 1


def test_an_index_that_starts_with_the_column_counts() -> None:
    table = child(
        column("loop_id"),
        column("number"),
        keys=(key("loop_id"),),
        indexes=(Index("ix_phases_loop", ("loop_id", "number")),),
    )
    assert indexed(table) == []


def test_a_composite_key_needs_its_columns_first_in_any_order() -> None:
    composite = key("plan_id", "loop_id")
    leading = Index("ix_phases_loop_plan", ("loop_id", "plan_id", "number"))
    split = Index("ix_phases_loop_number", ("loop_id", "number", "plan_id"))
    columns = (column("loop_id"), column("plan_id"), column("number"))
    assert indexed(child(*columns, keys=(composite,), indexes=(leading,))) == []
    assert indexed(child(*columns, keys=(composite,), indexes=(split,))) == [
        "board: phases.(plan_id, loop_id) references loops but no index starts with them, so"
        " SQLite scans phases for every row deleted from loops; add the index in a new revision"
    ]


def test_the_primary_key_and_the_rowid_count_as_indexes() -> None:
    table = child(column("loop_id"), keys=(key("id"),))
    assert indexed(table) == []
    rowid = Table(
        name="counters",
        columns=(Column(name="loop_id", declared="INTEGER", python="int", nullable=False),),
        foreign_keys=(key("loop_id"),),
        indexes=(Index("rowid", ("loop_id",)),),
    )
    assert rules_references.rule_foreign_keys_are_indexed({"board": [rowid]}) == []


# --- every foreign key declares ON DELETE --------------------------------------------------------


@pytest.mark.parametrize("rule", ["RESTRICT", "CASCADE", "SET NULL"])
def test_a_declared_on_delete_rule_passes(rule: str) -> None:
    assert on_delete(child(column("loop_id"), keys=(key("loop_id", on_delete=rule),))) == []


def test_a_foreign_key_without_an_on_delete_rule_stops_the_build() -> None:
    table = child(column("loop_id"), keys=(key("loop_id", on_delete="NO ACTION"),))
    assert on_delete(table) == [
        "board: phases.loop_id -> loops declares no ON DELETE rule; declare RESTRICT (the"
        " default), or CASCADE or SET NULL with a comment in the migration that says why"
    ]


def test_set_default_is_not_one_of_the_rules() -> None:
    table = child(column("loop_id"), keys=(key("loop_id", on_delete="SET DEFAULT"),))
    assert on_delete(table) == [
        "board: phases.loop_id -> loops says ON DELETE SET DEFAULT; declare RESTRICT (the"
        " default), or CASCADE or SET NULL with a comment in the migration that says why"
    ]


def test_set_null_on_a_not_null_column_stops_the_build() -> None:
    table = child(column("loop_id", nullable=False), keys=(key("loop_id", on_delete="SET NULL"),))
    assert on_delete(table) == [
        "board: phases.loop_id -> loops says ON DELETE SET NULL on a NOT NULL column, so every"
        " delete of a referenced row would fail; use RESTRICT or CASCADE"
    ]


# --- the lists and the rule set ------------------------------------------------------------------


def test_the_reference_rules_are_part_of_the_build() -> None:
    assert {
        rules_references.rule_reference_columns_have_a_foreign_key,
        rules_references.rule_foreign_keys_are_indexed,
        rules_references.rule_foreign_keys_declare_on_delete,
    } <= set(rules_sets.SCHEMA_RULES)


def test_schema_problems_runs_every_rule_and_names_table_and_column() -> None:
    undeclared = key("loop_id", on_delete="NO ACTION")
    table = child(column("plan_id"), column("loop_id"), keys=(undeclared,))
    loose = Table(name="notes", columns=(column("id", nullable=False),), created_by="0016_notes")
    # A chain the lists do not name, so none of their entries is judged against this table.
    problems = rules_sets.schema_problems({"scratch": [parent(), table, loose]})
    assert [problem.split(" ")[1] for problem in problems] == [
        "phases.plan_id",  # no foreign key
        "phases.loop_id",  # no index
        "phases.loop_id",  # no ON DELETE rule
        "notes",  # not STRICT
    ]


def test_the_cross_database_list_holds_only_board_columns_that_reference_the_registry() -> None:
    assert rules.CROSS_DATABASE
    assert {chain for chain, _table, _column in rules.CROSS_DATABASE} == {"board"}
    assert set(rules.CROSS_DATABASE.values()) == {rules.REGISTRY}


def test_every_list_entry_is_a_reference_column_with_a_reason_on_one_list() -> None:
    seen: set[tuple[str, str, str]] = set()
    for entries in rules.EXCEPTION_LISTS.values():
        for entry, reason in entries.items():
            assert entry[0] in {"registry", "board"}
            assert rules_references.is_reference(entry[2]), entry
            assert reason.strip(), entry
            assert entry not in seen, entry
            seen.add(entry)


def test_the_lists_are_frozen() -> None:
    for entries in (rules.CROSS_DATABASE, rules.NOT_REFERENCES, rules.UNENFORCED):
        assert isinstance(entries, MappingProxyType)


# --- closed value sets carry a CHECK -------------------------------------------------------------

CARDS_SQL = (
    'CREATE TABLE "cards" (\n\tid VARCHAR NOT NULL, \n\tkind VARCHAR DEFAULT \'manual\' NOT NULL,'
    " \n\tnote VARCHAR DEFAULT 'CHECK (kind)' NOT NULL, \n\tPRIMARY KEY (id), \n\tCONSTRAINT"
    " ck_cards_priority CHECK (priority IN ('none','low')), \n\tCONSTRAINT ck_cards_kind CHECK"
    " (\"kind\" IN ('manual', 'ticket'))\n), workplace TEXT NOT NULL DEFAULT 'unknown' CHECK"
    " (workplace IN ('codebase','outside')), waiting_reason TEXT CHECK (length(waiting_reason)"
    " <= 500)"
)


def test_check_expressions_reads_every_table_and_column_check_outside_literals() -> None:
    assert rules_check_sql.check_expressions(CARDS_SQL) == (
        "priority IN ('none','low')",
        "\"kind\" IN ('manual', 'ticket')",
        "workplace IN ('codebase','outside')",
        "length(waiting_reason) <= 500",
    )


def test_a_check_names_the_columns_it_reads_and_not_its_literals() -> None:
    assert rules_check_sql.check_columns("\"kind\" IN ('manual', 'Ticket')") == frozenset(
        {"kind", "in"}
    )
    assert rules_check_sql.check_columns("length(waiting_reason) <= 500") == frozenset(
        {"length", "waiting_reason"}
    )


CLOSED: Mapping[rules_tables.ColumnKey, str] = {("board", "cards", "kind"): "read as a closed set"}


def cards(*checks: str) -> Table:
    return Table(
        name="cards",
        columns=(column("id", nullable=False), column("kind", nullable=False)),
        strict=True,
        checks=checks,
    )


def closed(table: Table) -> list[str]:
    return rules_closed_values.rule_closed_value_columns_have_a_check(
        {"board": [table]}, CLOSED, {}
    )


def test_a_closed_value_column_without_a_check_stops_the_build() -> None:
    assert closed(cards("id <> ''")) == [
        "board: cards.kind holds a closed set of values but no CHECK names it; add"
        " CHECK (kind IN (...)) in a new revision (read as a closed set)"
    ]


def test_a_closed_value_column_with_a_check_passes() -> None:
    assert closed(cards("kind IN ('manual','ticket','qa')")) == []


def test_a_closed_value_entry_for_a_column_the_schema_lacks_is_stale() -> None:
    table = Table(name="cards", columns=(column("id", nullable=False),), strict=True)
    assert closed(table) == [
        "board: cards.kind is on CLOSED_VALUE_COLUMNS but the schema has no such column;"
        " remove the entry"
    ]


def test_a_closed_value_entry_for_another_chain_is_not_judged_without_that_chain() -> None:
    assert (
        rules_closed_values.rule_closed_value_columns_have_a_check({"registry": []}, CLOSED, {})
        == []
    )


def test_the_cards_columns_that_gate_human_work_are_closed_value_columns() -> None:
    assert {
        ("board", "cards", "kind"),
        ("board", "cards", "required_actor"),
        ("board", "cards", "execution_mode"),
    } <= set(rules.CLOSED_VALUE_COLUMNS)
    assert isinstance(rules.CLOSED_VALUE_COLUMNS, MappingProxyType)
    assert all(reason.strip() for reason in rules.CLOSED_VALUE_COLUMNS.values())


def flag(name: str, default: str | None) -> Column:
    return Column(name=name, declared="INTEGER", python="int", nullable=False, default=default)


def checked(
    *columns: Column, checks: tuple[str, ...] = (), unchecked: Exceptions = NO_UNCHECKED
) -> list[str]:
    table = Table(
        name="phases",
        columns=(column("id", nullable=False), *columns),
        strict=True,
        checks=checks,
    )
    return rules_closed_values.rule_closed_value_columns_have_a_check(
        {"board": [table]}, {}, unchecked
    )


@pytest.mark.parametrize("name", ["status", "actor_type", "role", "scope"])
def test_a_column_named_like_a_closed_set_without_a_check_stops_the_build(name: str) -> None:
    assert checked(column(name)) == [
        f"board: phases.{name} is named like a closed set of values (status, *_type, role, scope)"
        f" but no CHECK names it; add CHECK ({name} IN (...)) in a new revision, or list the"
        " column on UNCHECKED in tools/dbgen/rules.py with the reason it cannot have one"
    ]


def test_a_column_that_only_contains_those_words_is_not_judged() -> None:
    assert checked(column("last_check_status"), column("typed"), column("roles")) == []


@pytest.mark.parametrize("default", ["0", "1", "'0'", "('1')"])
def test_an_integer_with_default_0_or_1_without_a_check_stops_the_build(default: str) -> None:
    assert checked(flag("is_open", default)) == [
        "board: phases.is_open is an INTEGER with default 0 or 1 but no CHECK names it; add"
        " CHECK (is_open IN (0, 1)) for a flag, or a bound such as CHECK (is_open >= 0) for a"
        " count, in a new revision, or list the column on UNCHECKED in tools/dbgen/rules.py with"
        " the reason it cannot have one"
    ]


@pytest.mark.parametrize("default", [None, "2", "-1", "'1.5'"])
def test_an_integer_with_another_default_or_none_is_not_judged(default: str | None) -> None:
    assert checked(flag("position", default)) == []


def test_a_text_column_with_default_0_is_not_a_flag() -> None:
    text = Column(name="code", declared="TEXT", python="str", nullable=False, default="'0'")
    assert checked(text) == []


def test_a_flag_a_count_and_a_status_with_a_check_pass() -> None:
    columns = (flag("is_open", "0"), flag("attempts", "0"), column("status"))
    checks = ("is_open IN (0, 1)", "attempts >= 0", "status IN ('open','closed')")
    assert checked(*columns, checks=checks) == []


def test_an_unchecked_column_needs_no_check() -> None:
    assert checked(column("status"), unchecked={("board", "phases", "status"): "older"}) == []


def test_an_unchecked_entry_for_a_column_with_a_check_now_is_stale() -> None:
    unchecked = {("board", "phases", "status"): "older"}
    assert checked(column("status"), checks=("status IN ('a')",), unchecked=unchecked) == [
        "board: phases.status has a CHECK now; remove it from UNCHECKED in tools/dbgen/rules.py"
    ]


def test_an_unchecked_entry_for_a_column_that_needs_no_check_is_stale() -> None:
    assert checked(column("name"), unchecked={("board", "phases", "name"): "older"}) == [
        "board: phases.name needs no CHECK; remove it from UNCHECKED in tools/dbgen/rules.py"
    ]


def test_an_unchecked_entry_for_a_column_the_schema_lacks_is_stale() -> None:
    assert checked(unchecked={("board", "phases", "gone"): "older"}) == [
        "board: phases.gone is on UNCHECKED but the schema has no such column; remove the entry"
    ]


def test_a_closed_value_column_may_wait_on_unchecked_until_it_has_a_check() -> None:
    entry: rules_tables.ColumnKey = ("board", "cards", "kind")
    waiting: Exceptions = {entry: "older"}
    assert (
        rules_closed_values.rule_closed_value_columns_have_a_check(
            {"board": [cards()]}, CLOSED, waiting
        )
        == []
    )
    checked_now = cards("kind IN ('manual')")
    assert rules_closed_values.rule_closed_value_columns_have_a_check(
        {"board": [checked_now]}, CLOSED, waiting
    ) == ["board: cards.kind has a CHECK now; remove it from UNCHECKED in tools/dbgen/rules.py"]


def test_the_unchecked_list_is_frozen_and_reasoned() -> None:
    assert isinstance(rules.UNCHECKED, MappingProxyType)
    assert {chain for chain, _table, _column in rules.UNCHECKED} == {"registry", "board"}
    assert all(reason.strip() for reason in rules.UNCHECKED.values())


def test_the_check_rule_is_part_of_the_build() -> None:
    assert rules_closed_values.rule_closed_value_columns_have_a_check in rules_sets.SCHEMA_RULES


# --- STRICT tables -------------------------------------------------------------------------------

# The last revision of each chain before STRICT became the rule for new tables.
LAST_BEFORE_STRICT = {"registry": "0015_registry_foreign_keys", "board": "0011_board_foreign_keys"}
OLDER: Mapping[tuple[str, str], str] = {("board", "0008_loops"): "older"}


def table(name: str, created_by: str, *, strict: bool = False) -> Table:
    return Table(
        name=name, columns=(column("id", nullable=False),), strict=strict, created_by=created_by
    )


def strict(*tables: Table, exempt: Mapping[tuple[str, str], str] = OLDER) -> list[str]:
    return rules_strict.rule_new_tables_are_strict({"board": list(tables)}, exempt)


def test_a_new_table_without_strict_stops_the_build_naming_chain_table_and_revision() -> None:
    assert strict(table("loops", "0008_loops"), table("notes", "0012_notes")) == [
        "board: notes is not STRICT, but revision 0012_notes created it after STRICT became the"
        " rule; create it with op.create_table(..., sqlite_strict=True)"
    ]


def test_a_new_strict_table_passes() -> None:
    assert strict(table("loops", "0008_loops"), table("notes", "0012_notes", strict=True)) == []


def test_a_table_without_a_creating_revision_must_be_strict() -> None:
    assert strict(table("loops", "0008_loops"), table("notes", "")) == [
        "board: notes is not STRICT, but no revision is known to have created it; create it with"
        " op.create_table(..., sqlite_strict=True)"
    ]
    assert strict(table("loops", "0008_loops"), table("notes", "", strict=True)) == []


def test_a_table_an_exempt_revision_created_may_stay_without_strict() -> None:
    assert strict(table("loops", "0008_loops"), table("phases", "0008_loops")) == []


def test_an_exemption_is_per_chain() -> None:
    schema = {"registry": [table("loops", "0008_loops")]}
    assert rules_strict.rule_new_tables_are_strict(schema, OLDER) == [
        "registry: loops is not STRICT, but revision 0008_loops created it after STRICT became the"
        " rule; create it with op.create_table(..., sqlite_strict=True)"
    ]


def test_an_older_table_converted_to_strict_passes() -> None:
    converted = table("phases", "0008_loops", strict=True)
    assert strict(table("loops", "0008_loops"), converted) == []


def test_an_exemption_with_no_table_left_without_strict_is_stale() -> None:
    stale = (
        "board: revision 0008_loops is on NON_STRICT_REVISIONS, but no table it created is left"
        " without STRICT; remove the entry from tools/dbgen/rules.py"
    )
    assert strict(table("loops", "0008_loops", strict=True)) == [stale]
    assert strict(table("notes", "0012_notes", strict=True)) == [stale]


def test_an_exemption_for_another_chain_is_not_judged_without_that_chain() -> None:
    exempt = {("registry", "0001_registry_initial"): "older"}
    assert strict(table("notes", "0012_notes", strict=True), exempt=exempt) == []


def test_the_strict_rule_is_part_of_the_build() -> None:
    assert rules_strict.rule_new_tables_are_strict in rules_sets.SCHEMA_RULES


def test_the_exempt_revisions_are_frozen_reasoned_and_older_than_the_rule() -> None:
    assert isinstance(rules.NON_STRICT_REVISIONS, MappingProxyType)
    assert {chain for chain, _revision in rules.NON_STRICT_REVISIONS} == {"registry", "board"}
    for (chain, revision), reason in rules.NON_STRICT_REVISIONS.items():
        assert reason.strip(), revision
        # A later revision may only be listed with a reason of its own.
        if reason == rules.BEFORE_STRICT:
            assert revision <= LAST_BEFORE_STRICT[chain], revision


@pytest.mark.parametrize(
    ("version", "allowed"),
    [((3, 36, 9), False), ((3, 37, 0), True), ((3, 45, 3), True), ((4, 0, 0), True)],
)
def test_the_build_needs_a_sqlite_that_knows_strict_tables(
    version: tuple[int, int, int], allowed: bool
) -> None:
    problem = rules_strict.sqlite_problem(version)
    if allowed:
        assert problem is None
    else:
        assert problem == (
            "SQLite 3.36.9 cannot create or describe STRICT tables, which need 3.37.0 or newer;"
            " build with a Python whose SQLite is newer"
        )


def test_a_type_strict_refuses_gets_the_types_it_takes() -> None:
    hint = rules_strict.migration_hint('unknown datatype for notes.title: "VARCHAR"')
    assert hint.startswith(
        "; a STRICT table takes only the types INT, INTEGER, REAL, TEXT, BLOB, ANY: use sa.Text(),"
    )


def test_a_value_strict_refuses_is_explained_and_other_errors_are_left_alone() -> None:
    assert rules_strict.migration_hint("cannot store TEXT value in INTEGER column notes.n") == (
        "; a STRICT table refuses a value that does not fit the column's type"
    )
    assert rules_strict.migration_hint("no such table: notes") == ""


@pytest.mark.parametrize(
    ("declared", "python"),
    [("INT", "int"), ("INTEGER", "int"), ("REAL", "float"), ("TEXT", "str"), ("BLOB", "bytes")],
)
def test_every_strict_type_but_any_maps_to_one_python_type(declared: str, python: str) -> None:
    # The rows' converters check exactly these types, which a STRICT column guarantees.
    assert declared in rules_strict.STRICT_TYPES
    assert rules_tables.python_type(declared) == python


def test_any_has_no_single_python_type() -> None:
    assert rules_tables.python_type("ANY") is None


# --- a revision keeps every CHECK a table had ----------------------------------------------------

CARDS_BEFORE = rules_revisions.TableChecks(
    columns=("id", "kind", "workplace"),
    checks=("kind IN ('manual','ticket')", "workplace IN ('codebase','outside')"),
)


def after(revision: str, **tables: rules_revisions.TableChecks) -> rules_revisions.RevisionCheck:
    return revision, tables


def kept(
    *steps: rules_revisions.RevisionCheck,
    exempt: Mapping[tuple[str, str], str] = MappingProxyType({}),
) -> list[str]:
    return rules_revisions.rule_revisions_keep_their_checks({"board": steps}, exempt)


def test_a_rebuild_that_drops_the_checks_of_a_column_stops_the_build() -> None:
    # The new CHECK of kind replaces the count, so only the column the rule reads tells the loss.
    rebuilt = rules_revisions.TableChecks(
        columns=("id", "kind", "workplace"),
        checks=("kind IN ('manual','ticket','qa')", "id <> ''"),
    )
    assert kept(after("0001_a", cards=CARDS_BEFORE), after("0002_b", cards=rebuilt)) == [
        "board: revision 0002_b leaves cards without a CHECK on workplace, which one held before"
        " it; a rebuild by batch_alter_table drops an unnamed CHECK, so declare it again (by name,"
        " in table_args), or list the revision on CHECKS_DROPPED_BY_DESIGN in tools/dbgen/rules.py"
        " with the reason"
    ]


def test_a_revision_that_leaves_a_table_fewer_checks_stops_the_build() -> None:
    merged = rules_revisions.TableChecks(
        columns=("id", "kind", "workplace"),
        checks=("kind IN ('manual','ticket') AND workplace IN ('codebase','outside')",),
    )
    assert kept(after("0001_a", cards=CARDS_BEFORE), after("0002_b", cards=merged)) == [
        "board: revision 0002_b leaves cards with 1 CHECK(s) where it had 2; a rebuild by"
        " batch_alter_table drops an unnamed CHECK, so declare it again (by name, in table_args),"
        " or list the revision on CHECKS_DROPPED_BY_DESIGN in tools/dbgen/rules.py with the reason"
    ]


def test_a_widened_set_a_new_check_and_an_untouched_table_pass() -> None:
    widened = rules_revisions.TableChecks(
        columns=("id", "kind", "workplace", "version"),
        checks=(
            "kind IN ('manual','ticket','qa')",
            "workplace IN ('codebase','outside','unknown')",
            "version >= 1",
        ),
    )
    steps = (after("0001_a", cards=CARDS_BEFORE), after("0002_b", cards=widened))
    assert kept(*steps, after("0003_c", cards=widened)) == []


def test_a_dropped_table_or_column_takes_its_checks_with_it() -> None:
    without_workplace = rules_revisions.TableChecks(
        columns=("id", "kind"), checks=("kind IN ('manual','ticket')",)
    )
    assert kept(after("0001_a", cards=CARDS_BEFORE), after("0002_b", cards=without_workplace)) == []
    assert kept(after("0001_a", cards=CARDS_BEFORE), after("0002_b")) == []


def test_a_revision_on_the_list_may_drop_a_check_and_a_needless_entry_is_stale() -> None:
    bare = rules_revisions.TableChecks(columns=("id", "kind", "workplace"), checks=())
    steps = (after("0001_a", cards=CARDS_BEFORE), after("0002_b", cards=bare))
    assert kept(*steps, exempt={("board", "0002_b"): "the set moved to a lookup table"}) == []
    assert kept(steps[0], exempt={("board", "0001_a"): "the set moved"}) == [
        "board: revision 0001_a is on CHECKS_DROPPED_BY_DESIGN, but it drops no CHECK; remove the"
        " entry from tools/dbgen/rules.py"
    ]


def test_an_entry_for_another_chain_is_not_judged_without_that_chain() -> None:
    assert kept(after("0001_a"), exempt={("registry", "0001_a"): "moved"}) == []


def test_the_list_of_revisions_that_drop_a_check_is_frozen_and_reasoned() -> None:
    assert isinstance(rules.CHECKS_DROPPED_BY_DESIGN, MappingProxyType)
    assert all(reason.strip() for reason in rules.CHECKS_DROPPED_BY_DESIGN.values())


def test_the_revision_rule_is_part_of_the_build() -> None:
    assert rules_revisions.rule_revisions_keep_their_checks in rules_sets.REVISION_RULES


# --- a revision keeps every trigger a table had --------------------------------------------------

HISTORY_BEFORE = rules_revisions.TableChecks(
    columns=("id", "envelope_json"),
    checks=(),
    triggers=("loop_history_never_deleted", "loop_history_never_updated"),
)


def triggers_kept(
    *steps: rules_revisions.RevisionCheck,
    exempt: Mapping[tuple[str, str], str] = MappingProxyType({}),
) -> list[str]:
    return rules_revisions.rule_revisions_keep_their_triggers({"board": steps}, exempt)


def test_a_rebuild_that_loses_a_trigger_stops_the_build() -> None:
    rebuilt = rules_revisions.TableChecks(columns=("id", "envelope_json"), checks=())
    steps = (after("0039_a", loop_history=HISTORY_BEFORE), after("0040_b", loop_history=rebuilt))
    assert triggers_kept(*steps) == [
        "board: revision 0040_b leaves loop_history without its trigger(s)"
        " loop_history_never_deleted, loop_history_never_updated; a rebuild by batch_alter_table"
        " drops a table's triggers, so create them again in the same revision, or list the"
        " revision on TRIGGERS_DROPPED_BY_DESIGN in tools/dbgen/rules.py with the reason"
    ]


ARTIFACTS_BEFORE = rules_revisions.TableChecks(
    columns=("id", "history_id", "inclusion", "data"),
    checks=("inclusion IN ('included','excluded')",),
    triggers=("loop_history_artifacts_never_deleted", "loop_history_artifacts_never_updated"),
)


def test_a_rebuild_of_the_stored_files_that_loses_their_triggers_stops_the_build() -> None:
    rebuilt = rules_revisions.TableChecks(
        columns=ARTIFACTS_BEFORE.columns, checks=ARTIFACTS_BEFORE.checks
    )
    sealed = {"loop_history": HISTORY_BEFORE, "loop_history_artifacts": ARTIFACTS_BEFORE}
    steps = (
        after("0042_a", **sealed),
        after("0043_b", loop_history=HISTORY_BEFORE, loop_history_artifacts=rebuilt),
    )
    assert triggers_kept(*steps) == [
        "board: revision 0043_b leaves loop_history_artifacts without its trigger(s)"
        " loop_history_artifacts_never_deleted, loop_history_artifacts_never_updated; a rebuild"
        " by batch_alter_table drops a table's triggers, so create them again in the same"
        " revision, or list the revision on TRIGGERS_DROPPED_BY_DESIGN in tools/dbgen/rules.py"
        " with the reason"
    ]
    assert triggers_kept(after("0042_a", **sealed), after("0043_b", **sealed)) == []


def test_a_kept_or_recreated_trigger_and_a_dropped_table_pass() -> None:
    steps = (
        after("0039_a", loop_history=HISTORY_BEFORE),
        after("0040_b", loop_history=HISTORY_BEFORE),
    )
    assert triggers_kept(*steps) == []
    assert triggers_kept(after("0039_a", loop_history=HISTORY_BEFORE), after("0040_b")) == []


def test_a_revision_on_the_trigger_list_may_drop_one_and_a_needless_entry_is_stale() -> None:
    bare = rules_revisions.TableChecks(columns=("id", "envelope_json"), checks=())
    steps = (after("0039_a", loop_history=HISTORY_BEFORE), after("0040_b", loop_history=bare))
    assert triggers_kept(*steps, exempt={("board", "0040_b"): "a person decided"}) == []
    assert triggers_kept(steps[0], exempt={("board", "0039_a"): "a person decided"}) == [
        "board: revision 0039_a is on TRIGGERS_DROPPED_BY_DESIGN, but it drops no trigger; remove"
        " the entry from tools/dbgen/rules.py"
    ]


def test_the_trigger_rule_is_part_of_the_build_and_its_list_is_frozen() -> None:
    assert rules_revisions.rule_revisions_keep_their_triggers in rules_sets.REVISION_RULES
    assert isinstance(rules.TRIGGERS_DROPPED_BY_DESIGN, MappingProxyType)


# --- a recorded revision never changes unseen ----------------------------------------------------

FIRST = "board/versions/0001_board_initial.py"
NEXT = "board/versions/0002_next.py"
RECORD_HOW = (
    " If it is a new revision, or one not yet released (its branch is not merged) that was changed"
    " on purpose, record it: run python -m tools.dbgen --record-revisions in backend/ and commit"
    " tools/dbgen/revisions.json with it. A released revision is never edited (AGENTS.md rule 9):"
    " undo the change and put it in a new revision."
)


def test_a_revision_digest_ignores_line_endings_only() -> None:
    assert rules_record.revision_digest(b"a\r\nb\n") == rules_record.revision_digest(b"a\nb\n")
    assert rules_record.revision_digest(b"a\nb\n") != rules_record.revision_digest(b"a\nc\n")


def test_revisions_as_recorded_pass() -> None:
    files = {FIRST: "1", NEXT: "2"}
    assert rules_record.rule_revisions_as_recorded(files, dict(files)) == []


def test_a_changed_recorded_revision_stops_the_build_and_says_how_to_record() -> None:
    assert rules_record.rule_revisions_as_recorded({FIRST: "1"}, {FIRST: "9"}) == [
        f"{FIRST} changed after it was recorded in tools/dbgen/revisions.json, and a database"
        f" already at that revision never runs its new text.{RECORD_HOW}"
    ]


def test_a_revision_that_is_not_recorded_stops_the_build_and_says_how_to_record() -> None:
    assert rules_record.rule_revisions_as_recorded({FIRST: "1"}, {FIRST: "1", NEXT: "2"}) == [
        f"{NEXT} is not recorded in tools/dbgen/revisions.json.{RECORD_HOW}"
    ]


def test_a_recorded_revision_that_is_gone_stops_the_build() -> None:
    assert rules_record.rule_revisions_as_recorded({FIRST: "1", NEXT: "2"}, {FIRST: "1"}) == [
        f"{NEXT} is recorded in tools/dbgen/revisions.json but no longer exists; a released"
        " revision is never removed or renamed. If it was never released, record the revisions"
        " again: run python -m tools.dbgen --record-revisions in backend/."
    ]
