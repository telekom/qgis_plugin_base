# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 felixvons
# SPDX-License-Identifier: GPL-3.0-only
""" Behavioral tests for QGIS distance, filter, and feature-query utilities. """

import pytest
from typing import Tuple

from qgis.core import (
    NULL,
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsFeatureRequest,
    QgsGeometry,
    QgsPointXY,
    QgsUnitTypes,
    QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas

from .fixtures import plugin_qgis_new_project
from ..qgis.functions import (
    convert_meter_to_units,
    get_nearest_neighbor,
    get_points_from_meter_steps,
    get_query_condition,
    request_to_filter,
)
from ..qgis.layer_features import (
    get_feature_ids_containing,
    get_feature_ids_poly,
    get_feature_ids_spatial_poly,
    get_fids_from_poly_line,
    get_intersecting_features,
)


def _line_layer_with_segments() -> Tuple[QgsVectorLayer, Tuple[int, int]]:
    """ Create a memory layer with two connected and one unrelated segment.

        :return: line layer and feature IDs in route order
    """
    layer = QgsVectorLayer("LineString?crs=EPSG:25832", "segments", "memory")
    ids = []
    for wkt in ("LINESTRING(0 0, 5 0)", "LINESTRING(5 0, 10 0)", "LINESTRING(20 0, 21 0)"):
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromWkt(wkt))
        assert layer.dataProvider().addFeature(feature)
        ids.append(feature.id())
    return layer, (ids[0], ids[1])


def test_distance_and_route_step_outputs(plugin_qgis_new_project: None):
    """ Convert distances and return intermediate points at metric steps.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    assert convert_meter_to_units(QgsUnitTypes.DistanceMeters, QgsUnitTypes.DistanceKilometers, 1500) == 1.5

    source_crs = QgsCoordinateReferenceSystem("EPSG:25832")
    points = get_points_from_meter_steps(
        [QgsPointXY(500000, 5750000), QgsPointXY(500010, 5750000)],
        4,
        source_crs,
        calculate_crs=source_crs,
    )

    assert len(points) == 2
    assert points[0].x() == pytest.approx(500004, abs=0.01)
    assert points[1].x() == pytest.approx(500008, abs=0.01)
    assert all(point.y() == pytest.approx(5750000, abs=0.01) for point in points)


def test_query_condition_escapes_strings_skips_missing_keys_and_handles_nulls(
        plugin_qgis_new_project: None):
    """ Build a feature condition from available attributes and allowed operands.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    condition = get_query_condition(
        {"name": "O'Brien", "optional": NULL},
        ["name", "optional", "missing"],
    )
    assert condition == "name = 'O\\'Brien' AND optional IS NULL"
    assert get_query_condition({}, ["missing"]) == "1"
    assert get_query_condition({"name": "route"}, ["name"], operand=" OR ") == "name = 'route'"


def test_feature_request_expression_and_id_filters_become_a_combined_filter(
        plugin_qgis_new_project: None):
    """ Convert a QGIS feature request into its expression and feature-ID filter.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    request = QgsFeatureRequest().setFilterFid(7).setFilterExpression('"active" = 1')

    assert request_to_filter(request) == '"active" = 1 AND $id IN (7)'
    assert request_to_filter(QgsFeatureRequest()) == ""


def test_route_queries_return_feature_ids_in_route_order(plugin_qgis_new_project: None):
    """ Match a route polyline to its actual connected layer features.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    layer, expected_ids = _line_layer_with_segments()
    route = [QgsPointXY(0, 0), QgsPointXY(5, 0), QgsPointXY(10, 0)]

    assert get_feature_ids_spatial_poly(layer, route) == list(expected_ids)
    assert get_feature_ids_containing(layer, route) == list(expected_ids)
    assert get_fids_from_poly_line(layer, route) == list(expected_ids)
    assert get_feature_ids_poly(layer, route) == list(expected_ids)


def test_intersection_query_returns_only_crossed_features(plugin_qgis_new_project: None):
    """ Return only features intersecting the supplied geometry.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    layer, expected_ids = _line_layer_with_segments()
    crossing = QgsGeometry.fromWkt("LINESTRING(2 -1, 2 1)")

    assert [feature.id() for feature in get_intersecting_features(crossing, layer)] == [expected_ids[0]]


def test_nearest_neighbor_returns_point_feature_and_layer(plugin_qgis_new_project: None):
    """ Find the closest actual point feature in the selected layer.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    layer = QgsVectorLayer("Point?crs=EPSG:25832", "points", "memory")
    points = [QgsPointXY(0, 0), QgsPointXY(10, 0)]
    for point in points:
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromPointXY(point))
        assert layer.dataProvider().addFeature(feature)

    canvas = QgsMapCanvas()
    canvas.setDestinationCrs(layer.crs())
    result_point, feature_id, result_layer = get_nearest_neighbor(
        canvas,
        QgsPointXY(8, 1),
        [layer],
        return_layer=True,
    )

    assert result_point == points[1]
    assert feature_id == list(layer.getFeatures())[1].id()
    assert result_layer is layer
    canvas.close()
