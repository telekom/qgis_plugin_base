# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 felixvons
# SPDX-License-Identifier: GPL-3.0-only
""" Behavioral tests for project and vector-layer queries. """

from pathlib import Path

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsGeometry,
    QgsMapLayer,
    QgsProject,
    QgsVectorFileWriter,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QVariant

from .fixtures import plugin_qgis_new_project
from ..qgis.layer import (
    check_crs,
    check_file_type,
    clone_vector_layer_format,
    get_layer_crs,
    get_layer_source,
    get_layer_table_name,
    get_layers_by_fields,
    is_layer_local,
)
from ..qgis.project import (
    ensure_measurement_ellipsoid,
    get_layer_from_source,
    get_layers_from_source,
    get_layers_from_source_path,
    get_line_layer,
    get_point_layer,
    get_polygon_layer,
    get_project_layers,
    is_layer_source_loaded,
)


def _write_geopackage_layer(layer: QgsVectorLayer, gpkg_path: Path) -> QgsVectorLayer:
    """ Write a real vector layer to a temporary GeoPackage and reopen it.

        :param layer: source layer to persist
        :param gpkg_path: destination GeoPackage path

        :return: loaded GeoPackage layer
    """
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    options.layerName = "roads"
    result = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer,
        str(gpkg_path),
        QgsProject.instance().transformContext(),
        options,
    )
    assert result[0] == QgsVectorFileWriter.NoError, result

    loaded_layer = QgsVectorLayer(f"{gpkg_path}|layername=roads", "roads", "ogr")
    assert loaded_layer.isValid()
    return loaded_layer


def test_project_layer_queries_return_only_requested_geometry_types(plugin_qgis_new_project: None):
    """ Return project layers filtered by layer and geometry type.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    project = QgsProject.instance()
    layers = {
        "points": QgsVectorLayer("Point?crs=EPSG:25832", "points", "memory"),
        "lines": QgsVectorLayer("LineString?crs=EPSG:25832", "lines", "memory"),
        "polygons": QgsVectorLayer("Polygon?crs=EPSG:25832", "polygons", "memory"),
    }
    for layer in layers.values():
        assert layer.isValid()
        project.addMapLayer(layer)

    assert set(get_project_layers()) == set(layers.values())
    assert get_project_layers(QgsMapLayer.VectorLayer, QgsWkbTypes.LineGeometry) == [layers["lines"]]
    assert get_point_layer() == [layers["points"]]
    assert get_line_layer() == [layers["lines"]]
    assert get_polygon_layer() == [layers["polygons"]]


def test_project_source_lookup_matches_loaded_geopackage_layer(plugin_qgis_new_project: None, tmp_path: Path):
    """ Resolve a persisted layer by its source and its containing file.

        :param plugin_qgis_new_project: initialized QGIS project fixture
        :param tmp_path: temporary directory for the GeoPackage
    """
    source_layer = QgsVectorLayer("LineString?crs=EPSG:25832&field=name:string", "source", "memory")
    feature = QgsFeature(source_layer.fields())
    feature["name"] = "main"
    feature.setGeometry(QgsGeometry.fromWkt("LINESTRING(0 0, 10 0)"))
    assert source_layer.dataProvider().addFeature(feature)
    layer = _write_geopackage_layer(source_layer, tmp_path / "roads.gpkg")
    QgsProject.instance().addMapLayer(layer)

    assert get_layer_from_source(layer.source()) is layer
    assert get_layers_from_source(layer.source()) == [layer]
    assert get_layers_from_source_path(str(tmp_path / "roads.gpkg")) == [layer]
    assert is_layer_source_loaded(layer)
    assert is_layer_source_loaded(layer.source())
    assert not is_layer_source_loaded(str(tmp_path / "missing.gpkg"))
    assert get_layer_source(layer) == str(tmp_path / "roads.gpkg")
    assert get_layer_table_name(layer) == "roads"
    assert is_layer_local(layer)
    assert check_file_type(layer, ["gpkg"]) == (True, "gpkg")
    assert check_file_type(layer, ["shp"]) == (False, "gpkg")


def test_cloned_layer_preserves_schema_and_provider_crs(plugin_qgis_new_project: None):
    """ Clone a real provider layer's schema and CRS without copying its features.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    source_layer = QgsVectorLayer("Point?crs=EPSG:25832&field=name:string", "source", "memory")
    feature = QgsFeature(source_layer.fields())
    feature["name"] = "sample"
    feature.setGeometry(QgsGeometry.fromWkt("POINT(1 2)"))
    assert source_layer.dataProvider().addFeature(feature)
    source_layer.updateFields()

    clone = clone_vector_layer_format(source_layer)

    assert clone.isValid()
    assert clone.name() == "source - clone"
    assert clone.crs().authid() == "EPSG:25832"
    assert [field.name() for field in clone.fields()] == ["name"]
    assert clone.featureCount() == 0
    assert get_layer_crs(clone) == (True, QgsCoordinateReferenceSystem("EPSG:25832"))
    assert check_crs(clone, "epsg:25832") == (True, "EPSG:25832")
    assert check_crs(clone, "EPSG:4326") == (False, "EPSG:25832")
    assert get_layers_by_fields([source_layer, clone], {"name": QVariant.String}) == [source_layer, clone]
    assert get_layers_by_fields([source_layer, clone], {"missing": -1}) == []


def test_project_ellipsoid_updates_and_is_idempotent(plugin_qgis_new_project: None):
    """ Set the project ellipsoid and retain it when requested again.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))

    ensure_measurement_ellipsoid("EPSG:7030")
    assert project.ellipsoid() == "EPSG:7030"

    ensure_measurement_ellipsoid("EPSG:7030")
    assert project.ellipsoid() == "EPSG:7030"
