# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 felixvons
# SPDX-License-Identifier: GPL-3.0-only
"""Behavioral tests for connected polyline remodeling."""

from typing import List

import pytest

from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

from .fixtures import plugin_qgis_new_project
from ..exceptions import PreparationError
from ..qgis.transform_poly_line import TransformPolyline


def _line_layer(wkts: List[str]) -> QgsVectorLayer:
    """Create a memory line layer from WKT values.

    :param wkts: line geometries

    :return: real memory line layer
    """
    layer = QgsVectorLayer("LineString?crs=EPSG:25832", "main", "memory")
    for wkt in wkts:
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromWkt(wkt))
        assert layer.dataProvider().addFeature(feature)
    layer.updateExtents()
    return layer


def _point_layer(wkts: List[str]) -> QgsVectorLayer:
    """Create a memory point layer from WKT values.

    :param wkts: point geometries

    :return: real memory point layer
    """
    layer = QgsVectorLayer("Point?crs=EPSG:25832", "points", "memory")
    for wkt in wkts:
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromWkt(wkt))
        assert layer.dataProvider().addFeature(feature)
    layer.updateExtents()
    return layer


def test_transform_moves_connected_lines_and_points(plugin_qgis_new_project: None):
    """Move the main line and connected real features together.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    main = _line_layer(
        [
            "LINESTRING(0 0, 10 0)",
            "LINESTRING(10 0, 20 0)",
            "LINESTRING(10 0, 10 -10)",
        ]
    )
    points = _point_layer(
        [
            "POINT(10 0)",
            "POINT(50 50)",
        ]
    )

    TransformPolyline.from_new_poly_line(
        [QgsPointXY(0, 0), QgsPointXY(10, 5), QgsPointXY(20, 0)],
        main,
        other_layers=[points],
    )

    assert [feature.geometry().asWkt(2) for feature in main.getFeatures()] == [
        "LineString (0 0, 10 5)",
        "LineString (10 5, 20 0)",
        "LineString (10 5, 10 -10)",
    ]
    assert [feature.geometry().asWkt(2) for feature in points.getFeatures()] == [
        "Point (10 5)",
        "Point (50 50)",
    ]


def test_transform_failure_restores_real_layer_geometries(plugin_qgis_new_project: None):
    """Restore original geometries when no path can be prepared.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    main = _line_layer(
        [
            "LINESTRING(0 0, 10 0)",
            "LINESTRING(20 0, 30 0)",
        ]
    )

    with pytest.raises(PreparationError):
        TransformPolyline.from_new_poly_line(
            [QgsPointXY(0, 0), QgsPointXY(15, 5), QgsPointXY(30, 0)],
            main,
            other_layers=[],
        )

    assert not main.isEditable()
    assert [feature.geometry().asWkt(2) for feature in main.getFeatures()] == [
        "LineString (0 0, 10 0)",
        "LineString (20 0, 30 0)",
    ]


def test_transform_roll_back_restores_changed_real_geometries(plugin_qgis_new_project: None):
    """Restore provider geometries after a completed transformation is rolled back.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    main = _line_layer(
        [
            "LINESTRING(0 0, 10 0)",
            "LINESTRING(10 0, 20 0)",
        ]
    )
    transform = TransformPolyline.from_new_poly_line(
        [QgsPointXY(0, 0), QgsPointXY(10, 5), QgsPointXY(20, 0)],
        main,
        other_layers=[],
        commit=True,
    )
    assert not main.isEditable()
    assert [feature.geometry().asWkt(2) for feature in main.getFeatures()] == [
        "LineString (0 0, 10 5)",
        "LineString (10 5, 20 0)",
    ]

    transform.roll_back()

    assert [feature.geometry().asWkt(2) for feature in main.getFeatures()] == [
        "LineString (0 0, 10 0)",
        "LineString (10 0, 20 0)",
    ]
