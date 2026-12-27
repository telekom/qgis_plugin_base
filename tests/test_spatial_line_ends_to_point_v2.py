# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 Deutsche Telekom Technik GmbH
# SPDX-License-Identifier: GPL-3.0-only
""" Tests for the spatial index's generated fields. """

from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer
from qgis.PyQt.QtCore import QVariant

from .fixtures import plugin_qgis_new_project
from ..qgis.spatial_line_ends_to_point_v2 import LineEndsToPointSpatialIndexV2


def test_debug_layer_preserves_integer_fields(plugin_qgis_new_project: None):
    """ Verify the debug layer contains an integer source ID and vertex index.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    source_layer = QgsVectorLayer("LineString?crs=EPSG:25832", "source", "memory")
    feature = QgsFeature()
    feature.setGeometry(QgsGeometry.fromWkt("LINESTRING(0 0, 10 0)"))
    assert source_layer.dataProvider().addFeature(feature)

    spatial_index = LineEndsToPointSpatialIndexV2(create_debug_layer=True)
    spatial_index.init(source_layer)

    assert [field.name() for field in spatial_index.fields] == ["fid", "vertex"]
    assert [field.type() for field in spatial_index.fields] == [QVariant.Int, QVariant.Int]
    debug_layer = spatial_index.debug_layer
    assert debug_layer is not None
    assert [field.type() for field in debug_layer.fields()] == [QVariant.Int, QVariant.Int]
    assert debug_layer.featureCount() == 2
    source_and_vertex_values = [
        (feature["fid"], feature["vertex"])
        for feature in debug_layer.getFeatures()
    ]
    assert source_and_vertex_values == [(1, 0), (1, 1)]


def test_nearest_neighbor_returns_the_correct_source_feature(plugin_qgis_new_project: None):
    """ Resolve the source feature from each real spatial-index point.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    source_layer = QgsVectorLayer("LineString?crs=EPSG:25832", "source", "memory")
    features = []
    for wkt in ("LINESTRING(0 0, 9 0)", "LINESTRING(100 0, 109 0)"):
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromWkt(wkt))
        assert source_layer.dataProvider().addFeature(feature)
        features.append(feature)

    spatial_index = LineEndsToPointSpatialIndexV2([0, -1])
    spatial_index.init(source_layer)

    first_feature_id = next(source_layer.getFeatures()).id()
    second_feature_id = list(source_layer.getFeatures())[1].id()
    assert spatial_index.get_nearest_source_fids(QgsPointXY(1, 0), 1) == [first_feature_id]
    assert spatial_index.get_nearest_source_fids(QgsPointXY(108, 0), 1) == [second_feature_id]
