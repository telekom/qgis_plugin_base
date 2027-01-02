# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2027 felixvons <felix.vons@gmail.com>
# SPDX-License-Identifier: GPL-3.0-only
# Derived from Easy Print Menu: https://github.com/felixvons/Easy-Print-Menu
"""Forward-only page-schema migration for plot GeoPackages.

The contract and the schema version history are documented in ``docs/plot_layer_migration.md``.
Reads and writes go through the PyQGIS OGR provider only. Stored values that the provider coerces
while reading are checked with read-only SQL queries through the OGR provider connection API.
"""

import os
from typing import Callable, Dict, List, Mapping, Optional, Tuple

from qgis.core import QgsField, QgsProject, QgsProviderRegistry, QgsVectorLayer
from qgis.PyQt.QtCore import QVariant

from .plot_config import PLOT_OPTIONS, PLOT_PAGES

PAGES_TABLE = "pages"
OPTIONS_TABLE = "options"
ROTATION_FIELD = "rotation"
SCHEMA_VERSION_FIELD = "schema_version"

INTEGER_TYPES = (QVariant.Int, QVariant.LongLong)
NUMERIC_TYPES = (*INTEGER_TYPES, QVariant.Double)

# Fields that the version-0 baseline does not require.
OPTIONAL_PAGES_FIELDS = frozenset({ROTATION_FIELD})
OPTIONAL_OPTIONS_FIELDS = frozenset({ROTATION_FIELD, SCHEMA_VERSION_FIELD})


class PlotLayerMigrationError(Exception):
    """Exception for plot layers that cannot be validated or migrated; names file, operation and reason."""

    def __init__(self, path: str, operation: str, reason: str):
        """Create the error.

        :param path: affected GeoPackage file
        :param operation: failed operation
        :param reason: specific reason for the failure
        """
        super().__init__(f"{operation} failed for '{path}': {reason}.")
        self.path = path
        self.operation = operation
        self.reason = reason


def _table_source(layer: object) -> Optional[Tuple[str, str]]:
    """Return the canonical file path and table name of an OGR layer selected by layer name, or None.

    :param layer: map layer
    """
    if not isinstance(layer, QgsVectorLayer) or layer.providerType() != "ogr":
        return None
    parts = QgsProviderRegistry.instance().decodeUri("ogr", layer.source())
    if not parts.get("path") or not parts.get("layerName"):
        return None
    return os.path.normcase(os.path.realpath(parts["path"])), parts["layerName"]


def find_loaded_instances(path: str, table: str) -> List[QgsVectorLayer]:
    """Return all project layers that show the given table of the given file.

    :param path: GeoPackage path
    :param table: table name
    """
    key = (os.path.normcase(os.path.realpath(path)), table)
    return [layer for layer in QgsProject.instance().mapLayers().values() if _table_source(layer) == key]


def _open(path: str, table: str) -> QgsVectorLayer:
    """Open a table through the OGR provider.

    :param path: GeoPackage path
    :param table: table name
    """
    return QgsVectorLayer(f"{path}|layername={table}", table, "ogr")


def _query(path: str, statement: str) -> List[List[object]]:
    """Run a read-only SQL statement through the OGR provider connection and return its rows.

    Provider subset filters are not used because they open the file for update and switch it to WAL mode.

    :param path: GeoPackage path
    :param statement: SQL statement on the stored values
    """
    connection = QgsProviderRegistry.instance().providerMetadata("ogr").createConnection(path, {})
    return connection.executeSql(statement)


def _has_rows(path: str, table: str, condition: str) -> bool:
    """Return True if at least one row of the table matches the SQL condition.

    :param path: GeoPackage path
    :param table: table name
    :param condition: SQL condition on the stored values
    """
    return bool(_query(path, f'SELECT 1 FROM "{table}" WHERE {condition} LIMIT 1'))


def _schema_problem(pages: QgsVectorLayer, options: QgsVectorLayer) -> Optional[str]:
    """Return why the tables do not match the supported schema shape, or None.

    :param pages: pages table layer
    :param options: options table layer
    """
    for layer, table, attributes, optional in (
        (pages, PAGES_TABLE, PLOT_PAGES["Attributes"], OPTIONAL_PAGES_FIELDS),
        (options, OPTIONS_TABLE, PLOT_OPTIONS["Attributes"], OPTIONAL_OPTIONS_FIELDS),
    ):
        if not layer.isValid():
            return f"the table '{table}' is missing"
        missing = [name for name in attributes if name not in optional and layer.fields().indexFromName(name) < 0]
        if missing:
            return f"the table '{table}' misses required fields {', '.join(missing)}"

    for layer, table, name, types in (
        (pages, PAGES_TABLE, ROTATION_FIELD, NUMERIC_TYPES),
        (options, OPTIONS_TABLE, SCHEMA_VERSION_FIELD, INTEGER_TYPES),
    ):
        index = layer.fields().indexFromName(name)
        if index >= 0 and layer.fields()[index].type() not in types:
            return f"the field {table}.{name} has the unsupported type '{layer.fields()[index].typeName()}'"
    return None


def is_supported_pages_layer(layer: object) -> bool:
    """Return True if the layer is the pages table of a GeoPackage with a supported schema shape.

    The check is read-only. Stored values and the options row count are validated when the layer is opened.

    :param layer: map layer
    """
    source = _table_source(layer)
    if source is None or source[1] != PAGES_TABLE or layer.isTemporary() or not source[0].endswith(".gpkg"):
        return False
    return _schema_problem(_open(source[0], PAGES_TABLE), _open(source[0], OPTIONS_TABLE)) is None


def read_version(path: str, latest: int) -> int:
    """Validate the persisted schema without writing and return its version.

    A missing marker field, NULL and 0 all mean version 0.

    :param path: GeoPackage path
    :param latest: highest supported version
    :raises PlotLayerMigrationError: for unsupported schemas, markers or rotation values
    """

    def fail(reason: str) -> PlotLayerMigrationError:
        """Return a validation error for this file.

        :param reason: failure reason
        """
        return PlotLayerMigrationError(path, "Validating the print layer schema", reason)

    pages, options = _open(path, PAGES_TABLE), _open(path, OPTIONS_TABLE)
    problem = _schema_problem(pages, options)
    if problem:
        raise fail(problem)

    rows = list(options.getFeatures())
    if len(rows) != 1:
        raise fail(f"the table 'options' must contain exactly one row, found {len(rows)}")

    version = 0
    if options.fields().indexFromName(SCHEMA_VERSION_FIELD) >= 0:
        if _has_rows(path, OPTIONS_TABLE, f"typeof(\"{SCHEMA_VERSION_FIELD}\") NOT IN ('integer', 'null')"):
            raise fail("the schema version marker is not an integer")
        value = rows[0][SCHEMA_VERSION_FIELD]
        version = 0 if value is None or value == QVariant() else int(value)
        if version < 0:
            raise fail(f"the schema version marker {version} is negative")
        if version > latest:
            raise fail(f"the schema version {version} is newer than the supported version {latest}; update the plugin")

    rotation = pages.fields().indexFromName(ROTATION_FIELD)
    if rotation < 0:
        if version >= 1:
            raise fail(f"the schema version {version} requires the field pages.rotation")
        return version

    if _has_rows(path, PAGES_TABLE, f"typeof(\"{ROTATION_FIELD}\") NOT IN ('integer', 'real', 'null')"):
        raise fail("the field pages.rotation contains non-numeric values")
    fractional = f'typeof("{ROTATION_FIELD}") = \'real\' AND "{ROTATION_FIELD}" <> CAST("{ROTATION_FIELD}" AS INTEGER)'
    if pages.fields()[rotation].type() in INTEGER_TYPES and _has_rows(path, PAGES_TABLE, fractional):
        raise fail("the Integer field pages.rotation contains fractional values")
    return version


class MigrationContext:
    """Provider write operations available to migration steps."""

    def __init__(self, path: str, pages_layer: QgsVectorLayer, options_layer: QgsVectorLayer):
        """Create the context.

        :param path: GeoPackage path
        :param pages_layer: loaded pages layer that is being opened
        :param options_layer: layer on the options table used for writes
        """
        self.path = path
        self.pages_layer = pages_layer
        self.options_layer = options_layer

    def add_field(self, layer: QgsVectorLayer, new_field: QgsField):
        """Add a field through the layer's data provider.

        :param layer: pages layer or options layer of this context
        :param new_field: field to add
        :raises PlotLayerMigrationError: if the provider rejects the write
        """
        if not layer.dataProvider().addAttributes([new_field]):
            raise PlotLayerMigrationError(
                self.path,
                f"Adding the field {new_field.name()}",
                "the write was rejected, the file may be read-only or locked",
            )
        layer.updateFields()

    def set_version(self, version: int):
        """Persist the schema version marker, adding options.schema_version first if it is missing.

        :param version: schema version to persist
        :raises PlotLayerMigrationError: if the write is rejected
        """
        provider = self.options_layer.dataProvider()
        if provider.fieldNameIndex(SCHEMA_VERSION_FIELD) < 0:
            self.add_field(self.options_layer, QgsField(SCHEMA_VERSION_FIELD, QVariant.Int))

        feature = next(self.options_layer.getFeatures())
        index = provider.fieldNameIndex(SCHEMA_VERSION_FIELD)
        if not provider.changeAttributeValues({feature.id(): {index: version}}):
            raise PlotLayerMigrationError(
                self.path,
                f"Writing schema version {version}",
                "the write was rejected, the file may be read-only or locked",
            )


def migrate_to_1(context: MigrationContext):
    """Add pages.rotation as Real if it is missing and persist version 1.

    Existing rows keep NULL, which means 0 degrees. An existing, already validated Integer or Real
    rotation field stays unchanged.

    :param context: migration context
    """
    if context.pages_layer.dataProvider().fieldNameIndex(ROTATION_FIELD) < 0:
        context.add_field(context.pages_layer, QgsField(ROTATION_FIELD, QVariant.Double))
    context.set_version(1)


MigrationStep = Callable[[MigrationContext], None]

MIGRATIONS: Dict[int, MigrationStep] = {
    1: migrate_to_1,
}


def check_registry(registry: Mapping[int, MigrationStep]):
    """Check that the registry keys are contiguous from 1.

    :param registry: migration registry
    :raises ValueError: if a version is missing or duplicated
    """
    if sorted(registry) != list(range(1, len(registry) + 1)):
        raise ValueError(f"migration registry keys must be contiguous from 1, got {sorted(registry)}")


check_registry(MIGRATIONS)
LATEST_SCHEMA_VERSION = len(MIGRATIONS)


def read_version_status(path: str) -> Tuple[Optional[int], bool]:
    """Return the stored schema version and whether the file passes validation, without writing.

    The version is None for version 0 (missing marker, NULL or 0) and for a marker that cannot be read
    as a single stored integer.

    :param path: GeoPackage path
    """
    try:
        return read_version(path, LATEST_SCHEMA_VERSION) or None, True
    except PlotLayerMigrationError:
        pass

    if _open(path, OPTIONS_TABLE).fields().indexFromName(SCHEMA_VERSION_FIELD) < 0:
        return None, False
    rows = _query(path, f'SELECT typeof("{SCHEMA_VERSION_FIELD}"), "{SCHEMA_VERSION_FIELD}" FROM "{OPTIONS_TABLE}"')
    if len(rows) != 1 or rows[0][0] != "integer":
        return None, False
    return int(rows[0][1]) or None, False


class PlotLayerMigrator:
    """Validate a plot GeoPackage and migrate it in place to the latest schema version.

    Steps run one by one in ascending order; each step persists its own version marker as its last
    action. After a write attempt all loaded instances of the pages and options tables are reloaded.
    """

    def __init__(self, pages_layer: QgsVectorLayer, registry: Optional[Mapping[int, MigrationStep]] = None):
        """Create the runner for the pages layer that is being opened.

        :param pages_layer: loaded pages layer
        :param registry: migration registry, defaults to MIGRATIONS
        :raises PlotLayerMigrationError: if the layer is not the pages table of a GeoPackage
        """
        self.registry = MIGRATIONS if registry is None else registry
        check_registry(self.registry)
        source = _table_source(pages_layer)
        if source is None or source[1] != PAGES_TABLE:
            raise PlotLayerMigrationError(
                pages_layer.source(), "Opening the print layer", "the layer is not the 'pages' table of a GeoPackage"
            )
        self.path = source[0]
        self.pages_layer = pages_layer
        self.applied_steps: List[int] = []

    def run(self) -> int:
        """Validate the file, run all pending steps and reload loaded layers.

        :return: the schema version after a successful run
        :raises PlotLayerMigrationError: if validation or a migration step fails
        """
        latest = len(self.registry)
        version = read_version(self.path, latest)
        if version == latest:
            return version

        instances = find_loaded_instances(self.path, PAGES_TABLE) + find_loaded_instances(self.path, OPTIONS_TABLE)
        if not any(layer is self.pages_layer for layer in instances):
            instances.append(self.pages_layer)
        editable = [layer.name() for layer in instances if layer.isEditable()]
        if editable:
            raise PlotLayerMigrationError(
                self.path,
                "Migrating the print layer",
                f"the layers {', '.join(editable)} are in edit mode; save or discard the edits first",
            )

        context = MigrationContext(self.path, self.pages_layer, _open(self.path, OPTIONS_TABLE))
        try:
            for step_version in range(version + 1, latest + 1):
                step = self.registry[step_version]
                operation = f"Migration step {step_version} ({step.__name__})"
                try:
                    step(context)
                except PlotLayerMigrationError as e:
                    raise PlotLayerMigrationError(self.path, operation, f"{e.operation}: {e.reason}") from e
                except Exception as e:
                    # Any failing step must leave a resumable, reported state.
                    raise PlotLayerMigrationError(self.path, operation, str(e) or e.__class__.__name__) from e
                self.applied_steps.append(step_version)
        finally:
            context.options_layer = None
            for layer in instances:
                layer.dataProvider().reloadData()
                layer.reload()
                layer.updateFields()
                layer.triggerRepaint()
        return latest
