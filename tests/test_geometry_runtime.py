# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 felixvons
# SPDX-License-Identifier: GPL-3.0-only
"""Behavioral tests for geometry and polyline operations."""

import pytest

from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY

from .fixtures import plugin_qgis_new_project
from ..qgis.geometry import (
    get_multi_point,
    get_multi_polyline,
    get_point,
    get_polyline,
    get_simple_polygon,
    is_line_geometry_equal,
    is_line_geometry_equal_v3,
    is_point_on_segment,
    remove_duplicated_points,
    remove_duplicated_ranges,
    reorder_points_in_poly_lines,
    transform_geometry,
    transform_point,
)
from ..qgis.geometry_sort_line import sort_lines, sort_lines_easy
from ..qgis.poly_line_wrapper import PolylineWrapper


def test_point_and_line_conversions_preserve_geometry_parts(plugin_qgis_new_project: None):
    """Convert point and line geometries into their expected coordinate lists.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    point = QgsGeometry.fromWkt("POINT (1 2)")
    multi_point = QgsGeometry.fromWkt("MULTIPOINT ((1 2), (3 4))")
    line = QgsGeometry.fromWkt("LINESTRING (0 0, 1 1)")
    multi_line = QgsGeometry.fromWkt("MULTILINESTRING ((0 0, 1 1), (2 2, 3 3))")

    assert get_point(point) == QgsPointXY(1, 2)
    assert get_point(multi_point) == QgsPointXY(1, 2)
    assert get_multi_point(point) == [QgsPointXY(1, 2)]
    assert get_multi_point(multi_point) == [QgsPointXY(1, 2), QgsPointXY(3, 4)]
    assert get_polyline(line) == [QgsPointXY(0, 0), QgsPointXY(1, 1)]
    assert get_multi_polyline(multi_line) == [
        [QgsPointXY(0, 0), QgsPointXY(1, 1)],
        [QgsPointXY(2, 2), QgsPointXY(3, 3)],
    ]
    assert get_polyline(QgsGeometry.fromWkt("MULTILINESTRING ((0 0, 1 1), (2 2, 3 3))")) == [
        QgsPointXY(0, 0),
        QgsPointXY(1, 1),
    ]
    assert get_multi_polyline(QgsGeometry.fromWkt("LINESTRING EMPTY")) == []


def test_geometry_converters_reject_unrelated_types(plugin_qgis_new_project: None):
    """Reject geometries that do not match the requested conversion.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    line = QgsGeometry.fromWkt("LINESTRING (0 0, 1 1)")
    point = QgsGeometry.fromWkt("POINT (0 0)")

    with pytest.raises(TypeError):
        get_point(line)
    with pytest.raises(TypeError):
        get_multi_point(line)
    with pytest.raises(TypeError):
        get_polyline(point)
    with pytest.raises(TypeError):
        get_simple_polygon(line)


def test_simple_polygon_conversion_returns_only_outer_ring(plugin_qgis_new_project: None):
    """Convert a polygon with a hole to its exterior ring coordinates.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    polygon = QgsGeometry.fromWkt("POLYGON ((0 0, 4 0, 4 4, 0 4, 0 0), (1 1, 2 1, 2 2, 1 2, 1 1))")

    assert get_simple_polygon(polygon) == [
        QgsPointXY(0, 0),
        QgsPointXY(4, 0),
        QgsPointXY(4, 4),
        QgsPointXY(0, 4),
        QgsPointXY(0, 0),
    ]


def test_coordinate_transforms_return_new_geometry_in_target_crs(plugin_qgis_new_project: None):
    """Transform geometry coordinates without changing the source geometry.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    source_crs = QgsCoordinateReferenceSystem("EPSG:4326")
    target_crs = QgsCoordinateReferenceSystem("EPSG:3857")
    source_geometry = QgsGeometry.fromWkt("LINESTRING (1 1, 2 2)")
    source_wkt = source_geometry.asWkt()

    transformed_geometry = transform_geometry(source_geometry, source_crs, target_crs)
    transformed_point = transform_point(QgsPointXY(1, 1), source_crs, target_crs)

    assert source_geometry.asWkt() == source_wkt
    first_vertex = transformed_geometry.vertexAt(0)
    assert first_vertex.x() == pytest.approx(111319.4908, abs=0.1)
    assert first_vertex.y() == pytest.approx(111325.1429, abs=0.1)
    assert transformed_point.x() == pytest.approx(first_vertex.x(), abs=0.01)
    assert transformed_point.y() == pytest.approx(first_vertex.y(), abs=0.01)


def test_line_comparison_handles_reversed_direction_and_tolerance(plugin_qgis_new_project: None):
    """Compare line geometry independent of direction and within point tolerance.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    forward = QgsGeometry.fromWkt("LINESTRING (0 0, 10 0)")
    reverse = QgsGeometry.fromWkt("LINESTRING (10 0, 0 0)")
    changed = QgsGeometry.fromWkt("LINESTRING (0 0, 10 0.01)")

    assert is_line_geometry_equal(forward, reverse)
    assert is_line_geometry_equal_v3(forward, reverse)
    assert not is_line_geometry_equal(forward, changed)
    assert not is_line_geometry_equal_v3(forward, changed, compare_tolerance=0.001)
    assert is_line_geometry_equal_v3(
        forward,
        QgsGeometry.fromWkt("LINESTRING (0.00001 0, 10 0)"),
        compare_tolerance=0.0001,
    )


def test_point_membership_and_duplicate_removal_use_tolerance(plugin_qgis_new_project: None):
    """Locate points on a segment and remove repeated points and ranges.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    point = QgsPointXY(5, 0)
    points = [QgsPointXY(0, 0), point, QgsPointXY(5.00001, 0), QgsPointXY(10, 0)]

    assert is_point_on_segment(point, [QgsPointXY(0, 0), QgsPointXY(10, 0)])
    assert remove_duplicated_points(points, epsilon=0.001) == [
        QgsPointXY(0, 0),
        point,
        QgsPointXY(10, 0),
    ]
    assert remove_duplicated_ranges([QgsPointXY(x, 0) for x in [1, 2, 3, 4, 10, 11, 4, 5, 6, 6, 7, 9, 7]]) == [
        QgsPointXY(x, 0) for x in [1, 2, 3, 4, 5, 6, 7]
    ]

    with pytest.raises(ValueError):
        is_point_on_segment(point, [QgsPointXY(0, 0)])


def test_sorting_connected_lines_reorients_and_returns_unmatched_input(plugin_qgis_new_project: None):
    """Sort connected lines and report unconnected lines in permissive mode.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    line_a = [QgsPointXY(0, 0), QgsPointXY(1, 0)]
    line_b_reversed = [QgsPointXY(2, 0), QgsPointXY(1, 0)]
    line_unconnected = [QgsPointXY(10, 0), QgsPointXY(11, 0)]

    sorted_lines, remaining = sort_lines_easy(
        [
            line_unconnected.copy(),
            line_b_reversed.copy(),
            line_a.copy(),
        ]
    )

    assert sorted_lines == [
        [QgsPointXY(0, 0), QgsPointXY(1, 0)],
        [QgsPointXY(1, 0), QgsPointXY(2, 0)],
    ]
    assert remaining == [line_unconnected]

    with pytest.raises(AttributeError):
        sort_lines([line_a.copy(), line_unconnected.copy()])


def test_polyline_wrapper_reports_distances_and_inserts_a_real_point(plugin_qgis_new_project: None):
    """Measure distance along a polyline and split the corresponding segment.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    wrapper = PolylineWrapper.from_point_list(
        [
            QgsPointXY(0, 0),
            QgsPointXY(3, 0),
            QgsPointXY(3, 4),
        ]
    )

    inserted = wrapper.insert_point_in_line(5)

    assert wrapper.length() == pytest.approx(7)
    assert inserted == QgsPointXY(3, 2)
    assert wrapper.get_distance_on_line(inserted) == pytest.approx(5)
    assert wrapper.as_point_list() == [
        QgsPointXY(0, 0),
        QgsPointXY(3, 0),
        QgsPointXY(3, 2),
        QgsPointXY(3, 4),
    ]
    with pytest.raises(AttributeError):
        wrapper.insert_point_in_line(8)
