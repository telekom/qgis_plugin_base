# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2027 felixvons <felix.vons@gmail.com>
# SPDX-License-Identifier: GPL-3.0-only
# Derived from Easy Print Menu: https://github.com/felixvons/Easy-Print-Menu
"""Regression tests for the plot layer schema migration, see docs/plot_layer_migration.md."""

import os
import stat
import tempfile
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import pytest
from qgis.core import QgsCoordinateReferenceSystem, QgsField, QgsGeometry, QgsProject
from qgis.PyQt.QtCore import QVariant

from ...qgis.plot_layer import PlotLayer, PlotLayerMemory
from ...qgis.plot_migration import LATEST_SCHEMA_VERSION, MIGRATIONS, MigrationContext, PlotLayerMigrationError
from ..fixtures import plugin_qgis_new_project
from .plot_gpkg import TEMPLATE_LANDSCAPE, build_plot_gpkg, column_types, file_state, load_table, marker, read_rows, sql

pytestmark = pytest.mark.usefixtures(plugin_qgis_new_project.__name__)

REQUIRED_PAGES = {
    "page",
    "show_map_tips",
    "show_legend_on_page",
    "scale",
    "rotation",
    "show_mini_map",
    "file",
    "options",
    "visibility",
}
REQUIRED_OPTIONS = {
    "legend_on_extra_page",
    "show_legend_on_page",
    "show_mini_map",
    "create_overview_page",
    "show_map_tips",
    "dpi",
    "scale",
    "file",
    "options",
    "visibility",
    "schema_version",
}

Calls = List[Tuple[int, List[Tuple[str, object]]]]


def without(rows: List[Dict[str, object]], *names: str) -> List[Dict[str, object]]:
    """Return the rows without the given columns.

    :param rows: table rows
    :param names: columns to drop
    """
    return [{key: value for key, value in row.items() if key not in names} for row in rows]


@pytest.fixture
def legacy(tmp_path: Path) -> Path:
    """Return an unversioned plot GeoPackage without pages.rotation.

    :param tmp_path: pytest temporary directory
    """
    return build_plot_gpkg(tmp_path / "legacy.gpkg")


@pytest.fixture
def current(tmp_path: Path) -> Path:
    """Return a version 1 plot GeoPackage with a Real pages.rotation column.

    :param tmp_path: pytest temporary directory
    """
    return build_plot_gpkg(tmp_path / "current.gpkg", pages_rotation="real", schema_version=1)


# R1


def test_r1_loaded_legacy_layer_migrates_to_version_1(legacy: Path):
    """A loaded legacy layer gets a Real rotation column with NULL rows, version 1 and 0.0 angles."""
    layer = load_table(legacy)

    plot_layer = PlotLayer(layer)

    assert column_types(legacy, "pages")["rotation"] == "REAL"
    assert [row["rotation"] for row in read_rows(legacy, "pages")] == [None, None, None]
    assert marker(legacy) == [("integer", 1)]
    assert [page.rotation for page in plot_layer] == [0.0, 0.0, 0.0]


# R2


def test_r2_migration_preserves_data(legacy: Path):
    """Ids, page numbers, geometry, CRS, values, unknown columns and unrelated tables stay unchanged."""
    pages_before = read_rows(legacy, "pages")
    options_before = read_rows(legacy, "options")
    notes_before = read_rows(legacy, "notes")
    srs_before = sql(legacy, "SELECT srs_id FROM gpkg_geometry_columns WHERE table_name = 'pages'")
    layer = load_table(legacy)

    PlotLayer(layer)

    assert without(read_rows(legacy, "pages"), "rotation") == pages_before
    assert without(read_rows(legacy, "options"), "schema_version") == options_before
    assert read_rows(legacy, "notes") == notes_before
    assert sql(legacy, "SELECT srs_id FROM gpkg_geometry_columns WHERE table_name = 'pages'") == srs_before
    assert layer.crs().authid() == "EPSG:25832"


# R3


@pytest.mark.parametrize(("kind", "declared"), [("real", "REAL"), ("int", "MEDIUMINT")])
def test_r3_existing_rotation_column_keeps_type_and_angles(tmp_path: Path, kind: str, declared: str):
    """An unversioned file with a rotation column only gets the version marker."""
    path = build_plot_gpkg(tmp_path / "rotation.gpkg", pages_rotation=kind)
    pages_before = read_rows(path, "pages")
    layer = load_table(path)

    PlotLayer(layer)

    assert column_types(path, "pages")["rotation"] == declared
    assert read_rows(path, "pages") == pages_before
    assert [row["rotation"] for row in pages_before] == [30, 0, None]
    assert marker(path) == [("integer", 1)]


def test_r3_null_angle_is_read_as_zero_without_write(tmp_path: Path):
    """Reading a NULL angle returns 0.0 and keeps NULL in the file."""
    path = build_plot_gpkg(tmp_path / "rotation.gpkg", pages_rotation="real")
    plot_layer = PlotLayer(load_table(path))
    before = file_state(path)

    angles = [page.rotation for page in plot_layer]

    assert angles == [30.0, 0.0, 0.0]
    assert file_state(path) == before
    assert sql(path, "SELECT typeof(rotation) FROM pages WHERE fid = 3") == [("null",)]


# R5


def test_r5_second_open_applies_no_step(legacy: Path):
    """Opening a migrated file again runs no migration step and does not write."""
    layer = load_table(legacy)
    PlotLayer(layer)
    before = file_state(legacy)

    reopened = PlotLayer(layer)

    assert reopened.applied_migration_steps == []
    assert file_state(legacy) == before


# R6


def add_rotation_then_fail(context: MigrationContext):
    """Add pages.rotation through the real provider, then fail before the marker is written.

    :param context: migration context
    """
    context.add_field(context.pages_layer, QgsField("rotation", QVariant.Double))
    raise RuntimeError("interrupted")


def test_r6a_interrupted_step_leaves_version_0(legacy: Path):
    """A step that fails after adding the column raises and leaves the file at version 0."""
    layer = load_table(legacy)

    with pytest.raises(PlotLayerMigrationError) as error:
        PlotLayer(layer, migration_registry={1: add_rotation_then_fail})

    assert "interrupted" in str(error.value)
    assert column_types(legacy, "pages")["rotation"] == "REAL"
    assert marker(legacy) == []


def test_r6a_interrupted_step_resumes_with_production_registry(legacy: Path):
    """After an interruption the next open completes migrate_to_1 like an uninterrupted run."""
    layer = load_table(legacy)
    with pytest.raises(PlotLayerMigrationError):
        PlotLayer(layer, migration_registry={1: add_rotation_then_fail})

    plot_layer = PlotLayer(layer)

    assert plot_layer.applied_migration_steps == [1]
    assert column_types(legacy, "pages")["rotation"] == "REAL"
    assert [row["rotation"] for row in read_rows(legacy, "pages")] == [None, None, None]
    assert marker(legacy) == [("integer", 1)]


ABORT_MARKER_TRIGGER = (
    "CREATE TRIGGER abort_marker BEFORE UPDATE ON options BEGIN SELECT RAISE(ABORT, 'marker update blocked'); END"
)


def test_r6b_failed_marker_write_leaves_null_marker(legacy: Path):
    """A rejected marker update keeps the added marker column with NULL and version 0."""
    sql(legacy, ABORT_MARKER_TRIGGER, write=True)
    layer = load_table(legacy)

    with pytest.raises(PlotLayerMigrationError) as error:
        PlotLayer(layer)

    assert "Writing schema version 1: the write was rejected" in str(error.value)
    assert marker(legacy) == [("null", None)]
    assert column_types(legacy, "pages")["rotation"] == "REAL"


def test_r6b_failed_marker_write_resumes_after_fix(legacy: Path):
    """After the blocking trigger is removed, the next open completes version 1."""
    sql(legacy, ABORT_MARKER_TRIGGER, write=True)
    layer = load_table(legacy)
    with pytest.raises(PlotLayerMigrationError):
        PlotLayer(layer)
    sql(legacy, "DROP TRIGGER abort_marker", write=True)

    plot_layer = PlotLayer(layer)

    assert plot_layer.applied_migration_steps == [1]
    assert [row["rotation"] for row in read_rows(legacy, "pages")] == [None, None, None]
    assert marker(legacy) == [("integer", 1)]


# R7


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores read-only file permissions")
def test_r7_read_only_legacy_file_is_rejected_unchanged(legacy: Path):
    """A read-only legacy file raises an error naming the file and the rejected write."""
    legacy.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    layer = load_table(legacy)
    before = file_state(legacy)

    with pytest.raises(PlotLayerMigrationError) as error:
        PlotLayer(layer)

    assert str(legacy) in str(error.value)
    assert "Adding the field rotation: the write was rejected" in str(error.value)
    assert file_state(legacy) == before
    assert "rotation" not in column_types(legacy, "pages")
    assert QgsProject.instance().mapLayer(layer.id()) is layer


# R8


def newer_marker(tmp_path: Path) -> Path:
    """Return a file with marker 2.

    :param tmp_path: target directory
    """
    return build_plot_gpkg(tmp_path / "f.gpkg", pages_rotation="real", schema_version=2)


def negative_marker(tmp_path: Path) -> Path:
    """Return a file with marker -1.

    :param tmp_path: target directory
    """
    return build_plot_gpkg(tmp_path / "f.gpkg", pages_rotation="real", schema_version=-1)


def text_marker_column(tmp_path: Path) -> Path:
    """Return a file whose marker column is declared TEXT and holds NULL.

    :param tmp_path: target directory
    """
    path = build_plot_gpkg(tmp_path / "f.gpkg")
    sql(path, "ALTER TABLE options ADD COLUMN schema_version TEXT", write=True)
    assert marker(path) == [("null", None)]
    return path


def real_in_marker(tmp_path: Path) -> Path:
    """Return a file with a raw Real value in the Integer marker column.

    :param tmp_path: target directory
    """
    path = build_plot_gpkg(tmp_path / "f.gpkg", pages_rotation="real", schema_version=1)
    sql(path, "UPDATE options SET schema_version = 1.5", write=True)
    assert sql(path, "SELECT typeof(schema_version), CAST(schema_version AS TEXT) FROM options") == [("real", "1.5")]
    return path


def text_in_marker(tmp_path: Path) -> Path:
    """Return a file with a raw Text value in the Integer marker column.

    :param tmp_path: target directory
    """
    path = build_plot_gpkg(tmp_path / "f.gpkg", pages_rotation="real", schema_version=1)
    sql(path, "UPDATE options SET schema_version = 'one'", write=True)
    assert sql(path, "SELECT typeof(schema_version), CAST(schema_version AS TEXT) FROM options") == [("text", "one")]
    return path


def text_rotation_column(tmp_path: Path) -> Path:
    """Return a file whose pages.rotation is declared TEXT.

    :param tmp_path: target directory
    """
    path = build_plot_gpkg(tmp_path / "f.gpkg")
    sql(path, "ALTER TABLE pages ADD COLUMN rotation TEXT", write=True)
    return path


def text_in_real_rotation(tmp_path: Path) -> Path:
    """Return a file with a Text value in a Real rotation column.

    :param tmp_path: target directory
    """
    path = build_plot_gpkg(tmp_path / "f.gpkg", pages_rotation="real")
    sql(path, "UPDATE pages SET rotation = 'north' WHERE fid = 1", write=True)
    assert sql(path, "SELECT typeof(rotation) FROM pages WHERE fid = 1") == [("text",)]
    return path


def blob_in_integer_rotation(tmp_path: Path) -> Path:
    """Return a file with a Blob value in an Integer rotation column.

    :param tmp_path: target directory
    """
    path = build_plot_gpkg(tmp_path / "f.gpkg", pages_rotation="int")
    sql(path, "UPDATE pages SET rotation = x'00' WHERE fid = 1", write=True)
    assert sql(path, "SELECT typeof(rotation) FROM pages WHERE fid = 1") == [("blob",)]
    return path


def fraction_in_integer_rotation(tmp_path: Path) -> Path:
    """Return a file with a stored fractional angle in an Integer rotation column.

    :param tmp_path: target directory
    """
    path = build_plot_gpkg(tmp_path / "f.gpkg", pages_rotation="int")
    sql(path, "UPDATE pages SET rotation = 1.5 WHERE fid = 1", write=True)
    assert sql(path, "SELECT typeof(rotation), CAST(rotation AS TEXT) FROM pages WHERE fid = 1") == [("real", "1.5")]
    return path


def marker_without_rotation(tmp_path: Path) -> Path:
    """Return a version 1 file without pages.rotation.

    :param tmp_path: target directory
    """
    return build_plot_gpkg(tmp_path / "f.gpkg", schema_version=1)


@pytest.mark.parametrize(
    ("build", "reason"),
    [
        (newer_marker, "schema version 2 is newer than the supported version 1"),
        (negative_marker, "schema version marker -1 is negative"),
        (text_marker_column, "options.schema_version has the unsupported type 'String'"),
        (real_in_marker, "schema version marker is not an integer"),
        (text_in_marker, "schema version marker is not an integer"),
        (text_rotation_column, "pages.rotation has the unsupported type 'String'"),
        (text_in_real_rotation, "pages.rotation contains non-numeric values"),
        (blob_in_integer_rotation, "pages.rotation contains non-numeric values"),
        (fraction_in_integer_rotation, "Integer field pages.rotation contains fractional values"),
        (marker_without_rotation, "schema version 1 requires the field pages.rotation"),
    ],
)
def test_r8_unsupported_state_is_rejected_without_write(tmp_path: Path, build: Callable[[Path], Path], reason: str):
    """Unsupported markers and rotation fields fail with a specific reason and no write."""
    path = build(tmp_path)
    layer = load_table(path)
    before = file_state(path)

    with pytest.raises(PlotLayerMigrationError) as error:
        PlotLayer(layer)

    assert reason in str(error.value)
    assert file_state(path) == before


# R9


@pytest.mark.parametrize("editable", ["opened pages", "duplicate pages", "options"])
def test_r9_editable_instance_blocks_migration(legacy: Path, editable: str):
    """Migration is refused before any write while a loaded instance has pending edits."""
    pages = load_table(legacy)
    other = {
        "opened pages": lambda: pages,
        "duplicate pages": lambda: load_table(legacy, "pages", "pages copy"),
        "options": lambda: load_table(legacy, "options"),
    }[editable]()
    index = other.fields().indexFromName("file")
    other.startEditing()
    other.changeAttributeValue(1, index, "edited")
    before = file_state(legacy)

    with pytest.raises(PlotLayerMigrationError) as error:
        PlotLayer(pages)

    assert "edit mode" in str(error.value)
    assert file_state(legacy) == before
    assert other.isEditable()
    assert other.editBuffer().changedAttributeValues() == {1: {index: "edited"}}


def test_r9_current_file_opens_without_touching_pending_edits(current: Path):
    """A current file opens and iterates pages without writing or reloading editable instances."""
    pages = load_table(current)
    options = load_table(current, "options")
    duplicate = load_table(current, "pages", "pages copy")
    for layer in (options, duplicate):
        layer.startEditing()
        layer.changeAttributeValue(1, layer.fields().indexFromName("file"), "edited")
    before = file_state(current)

    plot_layer = PlotLayer(pages)
    pages_read = [(page.position, page.page) for page in plot_layer]

    assert pages_read == [(1, 1), (2, 2), (3, 5)]
    assert file_state(current) == before
    for layer in (options, duplicate):
        assert layer.editBuffer().changedAttributeValues() == {1: {layer.fields().indexFromName("file"): "edited"}}


# R10


def test_r10_same_table_loaded_twice_is_migrated_once(legacy: Path):
    """All loaded instances keep their ids and tree nodes and show the new fields."""
    first = load_table(legacy)
    second = load_table(legacy, "pages", "pages copy")
    options = load_table(legacy, "options")
    ids = [first.id(), second.id(), options.id()]

    opened = PlotLayer(first)
    # The migrating run alone must refresh every loaded instance.
    fields_after_migration = ("rotation" in second.fields().names(), "schema_version" in options.fields().names())
    reopened = PlotLayer(second)

    assert (opened.applied_migration_steps, reopened.applied_migration_steps) == ([1], [])
    assert fields_after_migration == (True, True)
    assert [QgsProject.instance().mapLayer(layer_id) for layer_id in ids] == [first, second, options]
    assert all(QgsProject.instance().layerTreeRoot().findLayer(layer_id) for layer_id in ids)
    assert "rotation" in first.fields().names()


def test_r10_editable_unrelated_table_does_not_block(legacy: Path):
    """An editable table of the same file that is not pages or options keeps its buffer."""
    pages = load_table(legacy)
    notes = load_table(legacy, "notes")
    index = notes.fields().indexFromName("text")
    notes.startEditing()
    notes.changeAttributeValue(1, index, "edited")

    plot_layer = PlotLayer(pages)

    assert plot_layer.applied_migration_steps == [1]
    assert notes.isEditable()
    assert notes.editBuffer().changedAttributeValues() == {1: {index: "edited"}}


# R12


def test_r12_file_without_options_rotation_migrates(tmp_path: Path):
    """A legacy file without options.rotation migrates and its pages read 0.0."""
    path = build_plot_gpkg(tmp_path / "no-options-rotation.gpkg", options_rotation=False)

    plot_layer = PlotLayer(load_table(path))

    assert marker(path) == [("integer", 1)]
    assert "rotation" not in column_types(path, "options")
    assert [page.rotation for page in plot_layer] == [0.0, 0.0, 0.0]


def test_r12_page_angles_do_not_inherit_options_rotation(legacy: Path):
    """Pages with NULL angles read 0.0 even when options.rotation is 45."""
    plot_layer = PlotLayer(load_table(legacy))

    assert read_rows(legacy, "options")[0]["rotation"] == pytest.approx(45.0)
    assert [page.rotation for page in plot_layer] == [0.0, 0.0, 0.0]


# R13


def test_r13_create_new_stamps_one_default_row(tmp_path: Path):
    """A new file has one options row with defaults and Integer marker 1 and opens without migration."""
    path = tmp_path / "new.gpkg"

    plot_layer = PlotLayer.create_new(str(path), QgsCoordinateReferenceSystem("EPSG:25832"), "new")

    options = read_rows(path, "options")
    assert len(options) == 1
    assert (options[0]["dpi"], options[0]["scale"], options[0]["schema_version"]) == (150, 500, 1)
    assert marker(path) == [("integer", 1)]
    assert column_types(path, "options")["schema_version"] in {"INTEGER", "MEDIUMINT"}
    assert plot_layer.applied_migration_steps == []


def test_r13_opening_new_file_does_not_write(tmp_path: Path):
    """Opening a newly created file again performs no migration or reset."""
    path = tmp_path / "new.gpkg"
    PlotLayer.create_new(str(path), QgsCoordinateReferenceSystem("EPSG:25832"), "new")
    before = file_state(path)

    reopened = PlotLayer(str(path))

    assert reopened.applied_migration_steps == []
    assert file_state(path) == before


# R15


def test_r15_registry_is_contiguous():
    """The production registry has exactly step 1."""
    assert sorted(MIGRATIONS) == [1]
    assert LATEST_SCHEMA_VERSION == 1


# R16 - R17


def recording_registry(
    calls: Calls, path: Path, failing: Optional[int] = None
) -> Dict[int, Callable[[MigrationContext], None]]:
    """Return a test registry of three steps that each add a real column and persist their version.

    :param calls: receives (step, marker before the step) per executed step
    :param path: GeoPackage
    :param failing: step that raises before it changes anything
    """

    def make(version: int) -> Callable[[MigrationContext], None]:
        """Return the step for one version.

        :param version: step version
        """

        def step(context: MigrationContext):
            """Record the call, add a column and persist the version.

            :param context: migration context
            """
            calls.append((version, marker(path)))
            if version == failing:
                raise RuntimeError(f"step {version} failed")
            context.add_field(context.pages_layer, QgsField(f"step_{version}", QVariant.Int))
            context.set_version(version)

        step.__name__ = f"test_step_{version}"
        return step

    return {version: make(version) for version in (1, 2, 3)}


@pytest.fixture
def unversioned(tmp_path: Path) -> Path:
    """Return an unversioned plot GeoPackage with a Real pages.rotation column.

    :param tmp_path: pytest temporary directory
    """
    return build_plot_gpkg(tmp_path / "unversioned.gpkg", pages_rotation="real")


def test_r16_steps_run_in_ascending_order(unversioned: Path):
    """A version 0 file runs steps 1, 2 and 3 in order, each persisting its version."""
    calls: Calls = []
    layer = load_table(unversioned)

    plot_layer = PlotLayer(layer, migration_registry=recording_registry(calls, unversioned))

    assert calls == [(1, []), (2, [("integer", 1)]), (3, [("integer", 2)])]
    assert marker(unversioned) == [("integer", 3)]
    assert plot_layer.applied_migration_steps == [1, 2, 3]


def test_r16_version_2_file_runs_only_step_3(tmp_path: Path):
    """A version 2 file runs only the last step."""
    path = build_plot_gpkg(tmp_path / "v2.gpkg", pages_rotation="real", schema_version=2)
    calls: Calls = []

    plot_layer = PlotLayer(load_table(path), migration_registry=recording_registry(calls, path))

    assert [step for step, _ in calls] == [3]
    assert plot_layer.applied_migration_steps == [3]


def test_r17_failing_middle_step_stops_at_version_1(unversioned: Path):
    """A failing step 2 raises naming version 2, keeps version 1 and skips step 3."""
    calls: Calls = []
    layer = load_table(unversioned)

    with pytest.raises(PlotLayerMigrationError) as error:
        PlotLayer(layer, migration_registry=recording_registry(calls, unversioned, failing=2))

    assert "Migration step 2" in str(error.value)
    assert [step for step, _ in calls] == [1, 2]
    assert marker(unversioned) == [("integer", 1)]


def test_r17_next_open_runs_remaining_steps(unversioned: Path):
    """After a failing step 2, a working registry runs only steps 2 and 3."""
    layer = load_table(unversioned)
    with pytest.raises(PlotLayerMigrationError):
        PlotLayer(layer, migration_registry=recording_registry([], unversioned, failing=2))
    calls: Calls = []

    plot_layer = PlotLayer(layer, migration_registry=recording_registry(calls, unversioned))

    assert [step for step, _ in calls] == [2, 3]
    assert plot_layer.applied_migration_steps == [2, 3]


# R19


def test_r19_new_and_migrated_files_share_the_schema_contract(tmp_path: Path):
    """New and migrated files have the required fields and version 1; rotation types differ as stored."""
    new = tmp_path / "new.gpkg"
    PlotLayer.create_new(str(new), QgsCoordinateReferenceSystem("EPSG:25832"), "new")
    migrated = build_plot_gpkg(tmp_path / "migrated.gpkg", pages_rotation="int")
    PlotLayer(load_table(migrated))

    for path in (new, migrated):
        assert set(column_types(path, "pages")) >= REQUIRED_PAGES
        assert set(column_types(path, "options")) >= REQUIRED_OPTIONS
        assert marker(path) == [("integer", 1)]
    assert column_types(new, "pages")["rotation"] == "REAL"
    assert column_types(migrated, "pages")["rotation"] == "MEDIUMINT"
    assert "custom_note" in column_types(migrated, "pages")


# R20


def no_options_row(tmp_path: Path) -> Path:
    """Return a file without options rows.

    :param tmp_path: target directory
    """
    return build_plot_gpkg(tmp_path / "f.gpkg", options_rows=0)


def two_options_rows(tmp_path: Path) -> Path:
    """Return a file with two options rows.

    :param tmp_path: target directory
    """
    return build_plot_gpkg(tmp_path / "f.gpkg", options_rows=2)


def conflicting_markers(tmp_path: Path) -> Path:
    """Return a file with two options rows carrying markers 1 and 0.

    :param tmp_path: target directory
    """
    path = build_plot_gpkg(tmp_path / "f.gpkg", pages_rotation="real", schema_version=1, options_rows=2)
    sql(path, "UPDATE options SET schema_version = 0 WHERE fid = 2", write=True)
    return path


@pytest.mark.parametrize(("build", "count"), [(no_options_row, 0), (two_options_rows, 2), (conflicting_markers, 2)])
def test_r20_invalid_options_row_count_is_rejected(tmp_path: Path, build: Callable[[Path], Path], count: int):
    """Zero or several options rows are rejected without writing."""
    path = build(tmp_path)
    layer = load_table(path)
    before = file_state(path)

    with pytest.raises(PlotLayerMigrationError) as error:
        PlotLayer(layer)

    assert f"exactly one row, found {count}" in str(error.value)
    assert file_state(path) == before


# R23


def test_r23_explicit_option_change_writes_only_that_value(current: Path):
    """Setting one option persists only that value and keeps the version marker."""
    plot_layer = PlotLayer(load_table(current))
    options_before = read_rows(current, "options")

    plot_layer.dpi = 200

    options_after = read_rows(current, "options")
    assert options_after[0]["dpi"] == 200
    assert without(options_after, "dpi") == without(options_before, "dpi")
    assert marker(current) == [("integer", 1)]


# Optional fields


@pytest.mark.skipif(
    Path(__file__).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve()),
    reason="QGIS marks layers below the system temp directory as temporary and is_plot_layer rejects them",
)
def test_legacy_pages_layer_without_rotation_is_a_plot_layer():
    """A pages layer without the optional rotation field is still recognised before migration."""
    with tempfile.TemporaryDirectory(prefix=".test-results", dir=Path(__file__).parent) as directory:
        legacy = build_plot_gpkg(Path(directory) / "legacy.gpkg")
        layer = load_table(legacy)

        recognised = PlotLayer.is_plot_layer(layer)

        assert recognised
        assert "rotation" not in column_types(legacy, "pages")
        QgsProject.instance().removeMapLayer(layer)


def test_memory_plot_layer_reads_unset_angle_as_zero():
    """A page added to an in-memory print layer has the rotation field and reads 0.0."""
    plot_layer = PlotLayerMemory.create_new(QgsCoordinateReferenceSystem("EPSG:25832"), "memory")
    geometry = QgsGeometry.fromWkt("Polygon ((0 0, 100 0, 100 50, 0 50, 0 0))")

    page = plot_layer.add_page(TEMPLATE_LANDSCAPE, geometry, 500)

    assert "rotation" in plot_layer.layer_pages.fields().names()
    assert page.rotation == pytest.approx(0.0)
