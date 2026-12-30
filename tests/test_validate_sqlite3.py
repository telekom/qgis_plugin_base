"""Tests for comparing SQLite index definitions."""
# SPDX-FileCopyrightText: 2026 Deutsche Telekom Technik GmbH
# SPDX-License-Identifier: GPL-3.0-only

import sqlite3

from pathlib import Path

from ..validate_sqlite3 import (
    ColumnDifference,
    DifferenceKind,
    IndexDifference,
    TableDifference,
    ValidateSqlite3File,
)


def _database(schema: str) -> sqlite3.Connection:
    """Create an in-memory database for an index comparison.

    :param schema: SQL statements defining the database schema

    :return: open in-memory database
    """
    connection = sqlite3.connect(":memory:")
    connection.executescript(schema)
    return connection


def test_reports_all_index_differences():
    """Report missing, additional and differently defined named indexes together."""
    template = _database("""
        CREATE TABLE item (a TEXT, b TEXT);
        CREATE UNIQUE INDEX changed ON item (a, b);
        CREATE INDEX missing ON item (a);
    """)
    project = _database("""
        CREATE TABLE item (a TEXT, b TEXT);
        CREATE INDEX changed ON item (b, a);
        CREATE INDEX additional ON item (b);
    """)
    try:
        differences = ValidateSqlite3File.compare_indexes(template, project)
        assert len(differences) == 3
        assert all(isinstance(item, IndexDifference) for item in differences)
        assert {(item.kind, item.name) for item in differences} == {
            (DifferenceKind.EXTRA, "additional"),
            (DifferenceKind.MISSING, "missing"),
            (DifferenceKind.CHANGED, "changed"),
        }
        changed = next(item for item in differences if item.kind == DifferenceKind.CHANGED)
        assert changed.expected is not None
        assert changed.actual is not None
        assert changed.expected.unique
        assert not changed.actual.unique
        assert [column[0] for column in changed.expected.columns] == ["a", "b"]
        assert [column[0] for column in changed.actual.columns] == ["b", "a"]
    finally:
        template.close()
        project.close()


def test_automatic_indexes_are_compared_without_generated_names():
    """Accept equivalent autoindexes even if SQLite assigns their names differently."""
    template = _database("CREATE TABLE item (a TEXT UNIQUE, b TEXT UNIQUE);")
    project = _database("CREATE TABLE item (a TEXT, b TEXT, UNIQUE(b), UNIQUE(a));")
    try:
        assert ValidateSqlite3File.compare_indexes(template, project) == []
        project.execute("CREATE TABLE extra (a TEXT UNIQUE)")
        assert any(
            item.kind == DifferenceKind.EXTRA and item.automatic
            for item in ValidateSqlite3File.compare_indexes(template, project)
        )
    finally:
        template.close()
        project.close()


def test_expression_and_partial_index_definitions():
    """Compare expressions and predicates while ignoring SQL whitespace and keyword case."""
    template = _database("CREATE TABLE item (a TEXT); CREATE INDEX idx ON item (lower(a)) WHERE a != 'x y';")
    project = _database("CREATE TABLE item (a TEXT); create index idx on item ( LOWER ( a ) ) where a != 'x y';")
    try:
        assert ValidateSqlite3File.compare_indexes(template, project) == []
        project.execute("DROP INDEX idx")
        project.execute("CREATE INDEX idx ON item (lower(a)) WHERE a != 'xy'")
        assert any(
            item.kind == DifferenceKind.CHANGED and item.name == "idx"
            for item in ValidateSqlite3File.compare_indexes(template, project)
        )
        project.execute("DROP INDEX idx")
        project.execute("CREATE INDEX idx ON item (upper(a)) WHERE a != 'x y'")
        assert any(
            item.kind == DifferenceKind.CHANGED and item.name == "idx"
            for item in ValidateSqlite3File.compare_indexes(template, project)
        )
    finally:
        template.close()
        project.close()


def test_sort_order_and_collation_are_compared():
    """Detect differences in index order and collation."""
    template = _database("CREATE TABLE item (a TEXT); CREATE INDEX idx ON item (a COLLATE NOCASE DESC);")
    project = _database("CREATE TABLE item (a TEXT); CREATE INDEX idx ON item (a COLLATE BINARY ASC);")
    try:
        differences = ValidateSqlite3File.compare_indexes(template, project)
        assert len(differences) == 1
        difference = differences[0]
        assert difference.kind == DifferenceKind.CHANGED
        assert difference.expected is not None
        assert difference.actual is not None
        assert difference.expected.columns == (("a", True, "NOCASE", False),)
        assert difference.actual.columns == (("a", False, "BINARY", False),)
    finally:
        template.close()
        project.close()


def test_indexes_of_without_rowid_tables():
    """Compare automatic primary-key indexes without a CREATE INDEX statement."""
    template = _database("CREATE TABLE item (a TEXT, b TEXT, PRIMARY KEY (a, b)) WITHOUT ROWID;")
    project = _database("CREATE TABLE item (a TEXT, b TEXT, PRIMARY KEY (a, b)) WITHOUT ROWID;")
    try:
        assert ValidateSqlite3File.compare_indexes(template, project) == []
        project.execute("CREATE INDEX extra ON item (b)")
        assert any(
            item.kind == DifferenceKind.EXTRA and item.name == "extra"
            for item in ValidateSqlite3File.compare_indexes(template, project)
        )
    finally:
        template.close()
        project.close()


def test_temporary_schema_does_not_shadow_project_indexes():
    """Compare main database indexes when temporary objects have the same names."""
    schema = "CREATE TABLE item (a TEXT); CREATE INDEX idx ON item (a);"
    template = _database(schema)
    project = _database(schema)
    try:
        project.execute("CREATE TEMP TABLE item (other TEXT)")
        project.execute("CREATE INDEX temp.idx ON item (other)")
        assert ValidateSqlite3File.compare_indexes(template, project) == []
    finally:
        template.close()
        project.close()


def test_table_differences_are_structured(tmp_path: Path):
    """Return language-neutral missing and extra table records.

    :param tmp_path: pytest temporary directory
    """
    template = tmp_path / "template.db"
    project = tmp_path / "project.db"
    with sqlite3.connect(template) as connection:
        connection.executescript("CREATE TABLE a (id INTEGER); CREATE TABLE b (id INTEGER);")
    with sqlite3.connect(project) as connection:
        connection.executescript("CREATE TABLE a (id INTEGER); CREATE TABLE c (id INTEGER);")

    assert ValidateSqlite3File.compare_tables(str(template), str(project)) == [
        TableDifference(DifferenceKind.MISSING, "b"),
    ]
    assert ValidateSqlite3File.compare(str(template), str(project)) == [
        TableDifference(DifferenceKind.MISSING, "b"),
    ]
    with sqlite3.connect(project) as connection:
        connection.execute("CREATE TABLE b (id INTEGER)")
    assert ValidateSqlite3File.compare(str(template), str(project)) == [
        TableDifference(DifferenceKind.EXTRA, "c"),
    ]


def test_column_differences_are_structured(tmp_path: Path):
    """Return separate table, column and type fields for mismatched column definitions.

    :param tmp_path: pytest temporary directory
    """
    template = tmp_path / "template.db"
    project = tmp_path / "project.db"
    with sqlite3.connect(template) as connection:
        connection.execute('CREATE TABLE item ("key-part" TEXT, count INTEGER)')
    with sqlite3.connect(project) as connection:
        connection.execute('CREATE TABLE item ("key-part" TEXT, count TEXT)')

    expected = [ColumnDifference(DifferenceKind.MISSING, "item", "count", "INTEGER")]
    assert ValidateSqlite3File.compare_columns(str(template), str(project), "item") == expected
    assert ValidateSqlite3File.compare(str(template), str(project)) == expected
    with sqlite3.connect(project) as connection:
        connection.execute("DROP TABLE item")
        connection.execute('CREATE TABLE item ("key-part" TEXT, count INTEGER)')
    assert ValidateSqlite3File.compare(str(template), str(project)) == []
