# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2025 Deutsche Telekom Technik GmbH <f.vonstudsinske@telekom.de>
# SPDX-FileCopyrightText: 2026 Deutsche Telekom Technik GmbH
# SPDX-License-Identifier: GPL-3.0-only

import re
import sqlite3

from enum import Enum
from itertools import groupby
from operator import itemgetter
from typing import Dict, List, NamedTuple, Optional, Tuple, Union


class DifferenceKind(Enum):
    """ Identify whether an expected object is missing, extra or changed. """

    MISSING = "missing"
    EXTRA = "extra"
    CHANGED = "changed"


class TableDifference(NamedTuple):
    """ Identify a missing or extra table.

        :param kind: kind of difference
        :param name: table name
    """

    kind: DifferenceKind
    name: str


class ColumnDifference(NamedTuple):
    """ Identify a missing column definition.

        :param kind: kind of difference
        :param table: table name
        :param name: column name
        :param data_type: expected SQLite column type
    """

    kind: DifferenceKind
    table: str
    name: str
    data_type: str


class IndexDefinition(NamedTuple):
    """ Describe the SQLite properties that determine an index definition.

        :param table: table name
        :param unique: whether the index enforces uniqueness
        :param origin: SQLite index origin
        :param partial: whether the index is partial
        :param columns: ordered key names, sort directions, collations and expression flags
        :param expression: normalized SQL tokens for expressions and partial index conditions
    """

    table: str
    unique: bool
    origin: str
    partial: bool
    columns: Tuple[Tuple[Optional[str], bool, str, bool], ...]
    expression: Tuple[str, ...]


class IndexDifference(NamedTuple):
    """ Identify a missing, extra or differently defined index.

        :param kind: kind of difference
        :param name: SQLite index name
        :param expected: template definition, if present
        :param actual: checked database definition, if present
        :param automatic: whether SQLite generated the index name
    """

    kind: DifferenceKind
    name: str
    expected: Optional[IndexDefinition]
    actual: Optional[IndexDefinition]
    automatic: bool


class ValidateSqlite3File:
    """ Validates a new DB has the same tables and columns with an DB template.

        .. code-block:: python

            # tests if `validate.db` has same tables, columns defined in `file.db`
            differences = ValidateSqlite3File.compare("main/file.db", "to/validate.db")
    """

    GET_TABLES = """SELECT name FROM sqlite_master WHERE type ='table' AND name NOT LIKE 'sqlite_%';"""
    GET_COLUMNS = """PRAGMA table_info({});"""

    @classmethod
    def compare(cls, template_db_file: str, check_db_file: str) -> List[Union[TableDifference, ColumnDifference]]:
        """ Compare table and column definitions against the template.

            :param template_db_file: path to master db
            :param check_db_file: path to db to validate

            :return: differences from the first failing check, or an empty list
        """
        schema_differences: List[Union[TableDifference, ColumnDifference]] = []
        missing_tables = cls.compare_tables(template_db_file, check_db_file)
        if missing_tables:
            schema_differences.extend(missing_tables)
            return schema_differences

        extra_tables = cls.compare_tables(check_db_file, template_db_file)
        if extra_tables:
            schema_differences.extend(difference._replace(kind=DifferenceKind.EXTRA) for difference in extra_tables)
            return schema_differences

        con_template = sqlite3.connect(template_db_file)
        cur_template = con_template.cursor()
        cur_template.execute(cls.GET_TABLES)
        template_tables = cur_template.fetchall()
        con_template.close()

        for table in template_tables:

            differences = cls.compare_columns(template_db_file, check_db_file, table[0])
            if differences:
                schema_differences.extend(differences)
                return schema_differences

        return schema_differences

    @classmethod
    def compare_tables(cls, template_db_file: str, check_db_file: str) -> List[TableDifference]:
        """ Compare whether the tables of the template are also in the new database.

            :param template_db_file: path to master db
            :param check_db_file: path to db to validate

            :return: missing table definitions
        """

        template_tables_list = []
        data_tables_list = []
        table_error = []

        con_template = sqlite3.connect(template_db_file)  # DB Template connection
        cur_template = con_template.cursor()
        cur_template.execute(cls.GET_TABLES)  # gets all tables from DB Template

        con_database = sqlite3.connect(check_db_file)  # new DB connection
        cur_database = con_database.cursor()
        cur_database.execute(cls.GET_TABLES)

        for table in cur_template.fetchall():  # from all tables
            template_tables_list.append(table[0])
        for table in cur_database.fetchall():
            data_tables_list.append(table[0])

        for table in template_tables_list:
            if table not in data_tables_list:
                table_error.append(TableDifference(DifferenceKind.MISSING, table))

        con_template.close()  # closes the template connection
        con_database.close()  # closes the new DB connection

        return table_error

    @classmethod
    def compare_columns(cls, template_db_file: str, check_db_file: str, name: str) -> List[ColumnDifference]:
        """ Compare whether template column definitions are also in the checked database.

            :param template_db_file: path to master db
            :param check_db_file: path to db to validate
            :param name: table name

            :return: missing column definitions
        """

        template_columns_list = []
        data_columns_list = []
        column_error = []

        con_template = sqlite3.connect(template_db_file)
        cur_template = con_template.cursor()
        cur_template.execute(cls.GET_COLUMNS.format(name))

        con_database = sqlite3.connect(check_db_file)
        cur_database = con_database.cursor()
        cur_database.execute(cls.GET_COLUMNS.format(name))

        for column in cur_template.fetchall():
            template_columns_list.append((column[1], column[2]))
        for column in cur_database.fetchall():
            data_columns_list.append((column[1], column[2]))

        for column in template_columns_list:
            # proofs whether columns from master in new DB. if not adds column name to new list
            if column not in data_columns_list:
                column_error.append(ColumnDifference(DifferenceKind.MISSING, name, column[0], column[1]))

        con_template.close()
        con_database.close()

        return column_error

    @staticmethod
    def compare_indexes(template: sqlite3.Connection, project: sqlite3.Connection) -> List[IndexDifference]:
        """ Compare all index definitions, ignoring SQLite-generated index names.

            :param template: open template database connection
            :param project: open project database connection

            :return: detailed differences, or an empty list if the indexes match
        """
        expected, expected_auto = _get_indexes(template)
        actual, actual_auto = _get_indexes(project)
        differences = []
        for name in sorted(actual.keys() - expected.keys()):
            differences.append(IndexDifference(DifferenceKind.EXTRA, name, None, actual[name], False))
        for name in sorted(expected.keys() - actual.keys()):
            differences.append(IndexDifference(DifferenceKind.MISSING, name, expected[name], None, False))
        for name in sorted(expected.keys() & actual.keys()):
            if expected[name] != actual[name]:
                differences.append(IndexDifference(DifferenceKind.CHANGED, name, expected[name], actual[name], False))

        unmatched = actual_auto.copy()
        for name, definition in expected_auto:
            match = next((item for item in unmatched if item[1] == definition), None)
            if match is None:
                differences.append(IndexDifference(DifferenceKind.MISSING, name, definition, None, True))
            else:
                unmatched.remove(match)
        for name, definition in unmatched:
            differences.append(IndexDifference(DifferenceKind.EXTRA, name, None, definition, True))
        return differences


# Example: "a != 'x y'" produces ["a", " ", "!", "=", " ", "'x y'"].
_SQL_TOKEN = re.compile(
    r"""'(?:''|[^'])*'|"(?:""|[^"])*"|`(?:``|[^`])*`|\[[^\]]*\]|"""
    r"""--[^\r\n]*|/\*.*?\*/|\s+|[\w$]+|[^\s]""",
    re.DOTALL,
)


def _index_expression(sql: str) -> Tuple[str, ...]:
    """ Normalize the indexed expressions and WHERE clause without changing quoted values.

        :param sql: SQLite CREATE INDEX statement

        :return: normalized SQL tokens starting with the indexed expressions
    """
    tokens = [
        token for token in _SQL_TOKEN.findall(sql)
        if not token.isspace() and not token.startswith(("--", "/*"))
    ]
    on_position = next(i for i, token in enumerate(tokens) if token.upper() == "ON")
    start = tokens.index("(", on_position + 1)
    return tuple(
        token if token[0] in "'\"`[" else re.sub(r"[A-Z]", lambda match: match.group().lower(), token)
        for token in tokens[start:]
    )


def _get_indexes(
    connection: sqlite3.Connection,
) -> Tuple[Dict[str, IndexDefinition], List[Tuple[str, IndexDefinition]]]:
    """ Read explicitly named and SQLite-generated index definitions.

        :param connection: open SQLite connection

        :return: named indexes and generated indexes with their definitions
    """
    rows = connection.execute("""
        SELECT t.name, il.name, il."unique", il.origin, il.partial, s.sql,
               x.cid, x.name, x."desc", x.coll
        FROM main.sqlite_master AS t
        JOIN pragma_index_list(t.name, 'main') AS il
        LEFT JOIN main.sqlite_master AS s ON s.type = 'index' AND s.name = il.name
        LEFT JOIN pragma_index_xinfo(il.name, 'main') AS x ON x."key" = 1
        WHERE t.type = 'table' AND lower(substr(t.name, 1, 7)) <> 'sqlite_'
        ORDER BY t.name, il.name, x.seqno
    """)
    named = {}
    automatic = []
    for (table, name), group in groupby(rows, key=itemgetter(0, 1)):
        index_rows = list(group)
        _, _, unique, origin, partial, sql, *_ = index_rows[0]
        columns = tuple(
            (column, bool(descending), re.sub(r"[a-z]", lambda match: match.group().upper(), collation), cid == -2)
            for _, _, _, _, _, _, cid, column, descending, collation in index_rows
            if cid is not None
        )
        expression = ()
        if partial or any(column[3] for column in columns):
            if not sql:
                raise sqlite3.DatabaseError(f"Missing SQL definition for index {name}")
            expression = _index_expression(sql)
        definition = IndexDefinition(table, bool(unique), origin, bool(partial), columns, expression)
        if origin == "c":
            named[name] = definition
        else:
            automatic.append((name, definition))
    return named, automatic