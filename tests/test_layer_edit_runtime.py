# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 felixvons
# SPDX-License-Identifier: GPL-3.0-only
""" Behavioral tests for vector-layer geometry editing workflows. """

import pytest
from typing import Tuple

from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

from .fixtures import plugin_qgis_new_project
from ..qgis.geometry import get_polyline
from ..qgis.layer_edit import EditLayerCache, add_vertices


def _line_layer() -> Tuple[QgsVectorLayer, int]:
    """ Create a memory line layer containing one editable feature.

        :return: layer and stored feature ID
    """
    layer = QgsVectorLayer("LineString?crs=EPSG:25832", "editable", "memory")
    feature = QgsFeature()
    feature.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(0, 0), QgsPointXY(10, 0)]))
    assert layer.dataProvider().addFeature(feature)
    return layer, next(layer.getFeatures()).id()


def test_add_vertices_commits_the_geometry_edit(plugin_qgis_new_project: None):
    """ Insert a route point and commit the edit through the layer context.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    layer, feature_id = _line_layer()

    with EditLayerCache(layer) as editable_layer:
        add_vertices([(feature_id, QgsPointXY(5, 0)), (feature_id, QgsPointXY(0, 0))], editable_layer)
        assert get_polyline(editable_layer.getFeature(feature_id).geometry()) == [
            QgsPointXY(0, 0),
            QgsPointXY(5, 0),
            QgsPointXY(10, 0),
        ]

    assert not layer.isEditable()
    assert get_polyline(layer.getFeature(feature_id).geometry()) == [
        QgsPointXY(0, 0),
        QgsPointXY(5, 0),
        QgsPointXY(10, 0),
    ]


def test_layer_context_rolls_back_edits_when_workflow_fails(plugin_qgis_new_project: None):
    """ Roll back buffered geometry changes after an exception.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    layer, feature_id = _line_layer()
    original_geometry = layer.getFeature(feature_id).geometry().asWkt()

    with pytest.raises(RuntimeError, match="abort edit"):
        with EditLayerCache(layer) as editable_layer:
            add_vertices([(feature_id, QgsPointXY(5, 0))], editable_layer)
            raise RuntimeError("abort edit")

    assert not layer.isEditable()
    assert layer.getFeature(feature_id).geometry().asWkt() == original_geometry
