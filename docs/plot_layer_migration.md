<!--
SPDX-FileCopyrightText: 2027 felixvons <felix.vons@gmail.com>

SPDX-License-Identifier: GPL-3.0-only
-->

<!-- Derived from Easy Print Menu: https://github.com/felixvons/Easy-Print-Menu -->

# Print layer schema migration

This document is the authoritative contract for the forward-only schema migration of print layer
GeoPackages (`pages` and `options` tables). The implementation is in
[plot_migration.py](../qgis/plot_migration.py) and [plot_layer.py](../qgis/plot_layer.py). The executable
regression tests are in [test_plot_migration.py](../tests/test_plot/test_plot_migration.py). Test names carry
the requirement ids of the migration plan.

## Data contract

- A page is stored as an unrotated polygon plus a per-page angle `pages.rotation` in degrees. The angle is
  never inferred from the geometry or from `options.rotation`.
- `NULL` or a missing `pages.rotation` means `0°`. `PlotPage.rotation` returns `0.0` and never writes a
  value back.
- Other `NULL` or missing page and option attributes resolve to `PlotLayer.defaults` without writing.
  Only explicit setters write, and only the changed value. `PlotLayer.load_defaults()` is a destructive
  repair and is never called when a file is opened.
- The migration preserves feature ids, page order and stored page numbers, geometries, the CRS, options,
  unknown columns and unrelated tables. Stored page numbers are not renumbered; iterating a `PlotLayer`
  orders pages by their stored number and gives each `PlotPage` its 1-based `position`, which the print
  layout uses for numbering.

## Schema versions

The version marker is the Integer field `options.schema_version` in the single `options` row. A missing
column, `NULL` and `0` mean version 0.

| Version | Step | Change |
| --- | --- | --- |
| 0 | – | Baseline: all fields of `PLOT_PAGES` and `PLOT_OPTIONS` except `pages.rotation`, `options.rotation` and `options.schema_version`. |
| 1 | `migrate_to_1` | Adds `pages.rotation` as Real if it is missing. Existing rows keep `NULL`. An existing Integer or Real `rotation` column and its values stay unchanged. Writes marker `1`. |

`PlotLayer.create_new()` creates all current fields and one `options` row with the defaults and the latest
version marker, so opening the new file needs no migration. `PlotLayer.is_plot_layer()` accepts files
without the optional fields of later versions.

### Adding a version

1. Add `migrate_to_<n>` and register it as `n` in `MIGRATIONS`. The keys must be contiguous from 1.
2. The step writes only through `MigrationContext` (PyQGIS data provider). Its last action is
   `context.set_version(n)`; the runner does not re-read the marker after a step. It must be safe to run
   again after an interruption.
3. Add tests starting from version `n - 1`, from an interrupted run of step `n` and from version 0 through
   all steps.
4. Add a row to the table above.

## Opening a print layer

Creating a `PlotLayer` from a path or a loaded pages layer runs `PlotLayerMigrator`. Only PyQGIS is used:
fields and values are read through the OGR provider. Stored values that the provider converts while
reading (text, blobs or reals in numeric columns) are detected with read-only SQL queries through the OGR
provider connection (`QgsAbstractDatabaseProviderConnection.executeSql`).

1. Validate read-only: baseline tables and fields, exactly one `options` row, an Integer marker that is
   not negative and not newer than the code supports, and `pages.rotation` values that are `NULL`,
   integers or reals (no fractional values in an Integer column).
2. If the file is current, do not write and do not reload any layer.
3. Otherwise refuse while any loaded instance of `pages` or `options` is in edit mode. Then run the
   pending steps in ascending order.
4. After the write attempt, reload all loaded instances of `pages` and `options`, also on failure. Layer
   ids and layer tree nodes are kept.

Loaded instances are matched by canonical file path and table name. Only layers that select the table by
name (`|layername=`) are recognized; layers that select it by sublayer index are not.

`is_supported_pages_layer()` checks read-only whether a layer is a `pages` table of a supported schema
shape; callers use it to offer only openable layers. `read_version_status()` reads the stored version and
whether the file is supported without writing, for example to show `v1` or `unknown -> v1` next to a layer.

## Errors and retry

Every failure raises `PlotLayerMigrationError`. The error names the file, the failed operation and the
reason. It does not report the persisted schema version. Typical reasons:

- the file is read-only or locked, or the provider rejected a write;
- a loaded `pages` or `options` layer has unsaved edits;
- the file was written by a newer version;
- the schema or stored values are unsupported.

Completed steps stay persisted. Opening the layer again continues with the first unfinished step.

## Exclusive access, backup and recovery

- The migration changes the GeoPackage in place. Before opening an older file, make sure no other QGIS
  instance, plugin version or program uses it. Save or discard pending edits on its layers.
- Make a consistent backup copy of the GeoPackage (and of the project) before the first opening with this
  version.
- There is no downgrade. Do not assume that older versions handle migrated files correctly. To roll back,
  restore the backup copies; do not edit the migrated file.

## Rendering

- The default page style draws each page rotated clockwise by its angle around its center
  (`rotate($geometry, coalesce("rotation", 0))`).
- `PlotLayer.add_page(..., rotation)` stores the unrotated rectangle and the angle. If `pages.rotation` is
  Integer, a fractional angle raises `PlotPageRotationError` and no page is written; a whole angle is stored
  as an integer.
- `PlotPageMapTool(..., rotation=...)` previews the rotated page and adds the unrotated rectangle with the
  angle. Its `rotation` attribute can be changed while the tool is active. A rejected angle shows a warning
  in the message bar and adds no page.
- When printing, the main map of a page is rotated by the negative angle, so the page appears upright. The
  mini map stays north-up; its page marker is rotated by the angle. The overview page covers the rotated
  page footprints.

## Tests

The tests build real GeoPackages with GDAL/OGR and require PyQGIS. QGIS treats files below the system temp
directory as temporary, so the test for `is_plot_layer()` is skipped when the checkout itself is there.
