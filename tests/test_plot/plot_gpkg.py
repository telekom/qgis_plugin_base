# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2027 felixvons <felix.vons@gmail.com>
# SPDX-License-Identifier: GPL-3.0-only
# Derived from Easy Print Menu: https://github.com/felixvons/Easy-Print-Menu
"""Real plot GeoPackages built and inspected with GDAL/OGR, independently of the code under test."""

import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest
from qgis.core import QgsProject, QgsVectorLayer

gdal = pytest.importorskip("osgeo.gdal", reason="GDAL/OGR Python bindings are not available")
ogr = pytest.importorskip("osgeo.ogr", reason="GDAL/OGR Python bindings are not available")
osr = pytest.importorskip("osgeo.osr", reason="GDAL/OGR Python bindings are not available")

CRS_EPSG = 25832
TEMPLATE_LANDSCAPE = "public1/A3_Landscape.qpt"

# fid, page, scale, rotation, polygon
LEGACY_PAGES: List[Tuple[int, int, int, Optional[float], str]] = [
    (1, 1, 500, 30, "POLYGON ((0 0,100 0,100 50,0 50,0 0))"),
    (2, 2, 1000, 0, "POLYGON ((200 0,300 0,300 50,200 50,200 0))"),
    (3, 5, 750, None, "POLYGON ((400 0,500 0,500 50,400 50,400 0))"),
]

PAGES_FIELDS = [
    ("page", "int"),
    ("show_map_tips", "bool"),
    ("show_legend_on_page", "bool"),
    ("scale", "int"),
    ("show_mini_map", "bool"),
    ("file", "str"),
    ("options", "str"),
    ("visibility", "str"),
    ("custom_note", "str"),
]

OPTIONS_FIELDS = [
    ("legend_on_extra_page", "bool"),
    ("show_legend_on_page", "bool"),
    ("show_mini_map", "bool"),
    ("create_overview_page", "bool"),
    ("show_map_tips", "bool"),
    ("dpi", "int"),
    ("scale", "int"),
    ("file", "str"),
    ("options", "str"),
    ("visibility", "str"),
]

OPTIONS_VALUES: Dict[str, Any] = {
    "legend_on_extra_page": 0,
    "show_legend_on_page": 1,
    "show_mini_map": 1,
    "create_overview_page": 0,
    "show_map_tips": 1,
    "dpi": 300,
    "scale": 2500,
    "file": TEMPLATE_LANDSCAPE,
    "options": '{"title": ["Plan", false]}',
    "visibility": "{}",
}


def _add_field(layer: Any, name: str, kind: str):
    """Add an OGR field of a simple kind.

    :param layer: OGR layer
    :param name: field name
    :param kind: one of int, bool, real, str
    """
    if kind == "str":
        definition = ogr.FieldDefn(name, ogr.OFTString)
    elif kind == "real":
        definition = ogr.FieldDefn(name, ogr.OFTReal)
    else:
        definition = ogr.FieldDefn(name, ogr.OFTInteger)
        if kind == "bool":
            definition.SetSubType(ogr.OFSTBoolean)
    layer.CreateField(definition)


def build_plot_gpkg(
    path: Path,
    pages_rotation: Optional[str] = None,
    options_rotation: bool = True,
    schema_version: Optional[int] = None,
    options_rows: int = 1,
    pages: Optional[List[Tuple[int, int, int, Optional[float], str]]] = None,
    fill_defaults: bool = True,
) -> Path:
    """Build a plot GeoPackage with real OGR calls.

    :param path: target file
    :param pages_rotation: None for no pages.rotation column, otherwise "real" or "int"
    :param options_rotation: add options.rotation
    :param schema_version: None for no marker column, otherwise the Integer marker value
    :param options_rows: number of options rows
    :param pages: page rows as (fid, page, scale, rotation, wkt), defaults to LEGACY_PAGES
    :param fill_defaults: write option values and page flags; False leaves them NULL
    :return: the file path
    """
    pages = LEGACY_PAGES if pages is None else pages
    with gdal.ExceptionMgr(useExceptions=True), ogr.ExceptionMgr(useExceptions=True):
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(CRS_EPSG)

        dataset = ogr.GetDriverByName("GPKG").CreateDataSource(str(path))
        layer = dataset.CreateLayer("pages", srs, ogr.wkbPolygon, options=["FID=fid", "GEOMETRY_NAME=geom"])
        for name, kind in PAGES_FIELDS:
            _add_field(layer, name, kind)
        if pages_rotation:
            _add_field(layer, "rotation", pages_rotation)
        for fid, page, scale, rotation, wkt in pages:
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetFID(fid)
            feature.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
            feature.SetField("page", page)
            feature.SetField("scale", scale)
            feature.SetField("file", TEMPLATE_LANDSCAPE)
            feature.SetField("custom_note", f"note {fid}")
            if fill_defaults:
                for flag in ("show_map_tips", "show_legend_on_page", "show_mini_map"):
                    feature.SetField(flag, 1)
                feature.SetField("options", "{}")
                feature.SetField("visibility", "{}")
            if pages_rotation and rotation is not None:
                feature.SetField("rotation", rotation)
            layer.CreateFeature(feature)

        options = dataset.CreateLayer("options", None, ogr.wkbNone, options=["FID=fid"])
        for name, kind in OPTIONS_FIELDS:
            _add_field(options, name, kind)
        if options_rotation:
            _add_field(options, "rotation", "real")
        if schema_version is not None:
            _add_field(options, "schema_version", "int")
        for _ in range(options_rows):
            feature = ogr.Feature(options.GetLayerDefn())
            if fill_defaults:
                for name, value in OPTIONS_VALUES.items():
                    feature.SetField(name, value)
                if options_rotation:
                    feature.SetField("rotation", 45.0)
            else:
                feature.SetField("file", TEMPLATE_LANDSCAPE)
            if schema_version is not None:
                feature.SetField("schema_version", schema_version)
            options.CreateFeature(feature)

        notes = dataset.CreateLayer("notes", None, ogr.wkbNone, options=["FID=fid"])
        _add_field(notes, "text", "str")
        feature = ogr.Feature(notes.GetLayerDefn())
        feature.SetField("text", "unrelated")
        notes.CreateFeature(feature)

        dataset = None
    return path


def load_table(path: Path, table: str = "pages", name: Optional[str] = None) -> QgsVectorLayer:
    """Load a table of a GeoPackage as a project layer.

    :param path: GeoPackage
    :param table: table name
    :param name: layer name, defaults to the table name
    """
    layer = QgsVectorLayer(f"{path}|layername={table}", name or table, "ogr")
    assert layer.isValid(), f"cannot load {table} from {path}"
    return QgsProject.instance().addMapLayer(layer)


def read_rows(path: Path, table: str) -> List[Dict[str, Any]]:
    """Read all rows of a table through a new OGR handle.

    :param path: GeoPackage
    :param table: table name
    :return: rows with the fid, the geometry as WKT and all field values
    """
    with ogr.ExceptionMgr(useExceptions=True):
        dataset = ogr.Open(str(path))
        layer = dataset.GetLayerByName(table)
        definition = layer.GetLayerDefn()
        rows = []
        for feature in layer:
            row: Dict[str, Any] = {"fid": feature.GetFID()}
            geometry = feature.GetGeometryRef()
            if geometry is not None:
                row["wkt"] = geometry.ExportToWkt()
            for index in range(definition.GetFieldCount()):
                name = definition.GetFieldDefn(index).GetName()
                row[name] = feature.GetField(name) if feature.IsFieldSetAndNotNull(name) else None
            rows.append(row)
        dataset = None
    return rows


def sql(path: Path, query: str, write: bool = False) -> List[Tuple[Any, ...]]:
    """Run a SQL statement through OGR's native SQLite dialect and return the result rows.

    Result values are converted to the declared type of their source column; select
    ``CAST(... AS TEXT)`` to see raw stored values.

    :param path: GeoPackage
    :param query: SQL statement
    :param write: open the file for update
    :return: fetched rows, empty for statements without a result set
    """
    with gdal.ExceptionMgr(useExceptions=True):
        dataset = gdal.OpenEx(str(path), gdal.OF_VECTOR | (gdal.OF_UPDATE if write else 0))
        result = dataset.ExecuteSQL(query)
        rows = []
        if result is not None:
            rows = [tuple(feature.GetField(i) for i in range(feature.GetFieldCount())) for feature in result]
            dataset.ReleaseResultSet(result)
        dataset = None
    return rows


def column_types(path: Path, table: str) -> Dict[str, str]:
    """Return the declared column types of a table.

    :param path: GeoPackage
    :param table: table name
    """
    return {name: declared.upper() for _, name, declared, *_ in sql(path, f'PRAGMA table_info("{table}")')}


def marker(path: Path) -> List[Tuple[str, object]]:
    """Return the raw storage class and value of every options.schema_version entry.

    :param path: GeoPackage
    """
    if "schema_version" not in column_types(path, "options"):
        return []
    return sql(path, "SELECT typeof(schema_version), schema_version FROM options")


def file_state(path: Path) -> List[Tuple[str, int, str]]:
    """Return name, modification time and SHA-256 checksum of a GeoPackage and its write sidecars.

    While another connection keeps the file open in WAL mode, committed writes only reach the
    ``-wal`` file, so the sidecars are part of the persisted state.

    :param path: GeoPackage file
    """
    candidates = [path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-journal")]
    return [
        (candidate.name, candidate.stat().st_mtime_ns, hashlib.sha256(candidate.read_bytes()).hexdigest())
        for candidate in candidates
        if candidate.exists()
    ]
