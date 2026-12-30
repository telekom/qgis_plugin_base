# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 felixvons
# SPDX-License-Identifier: GPL-3.0-only
"""Behavioral tests for connected line-feature grouping."""

from typing import List

from qgis.core import QgsFeature, QgsField, QgsFields, QgsGeometry
from qgis.PyQt.QtCore import QVariant

from .fixtures import plugin_qgis_new_project
from ..qgis.dissolve_line_string_features import DissolveLineStringFeatures


def _line_features(lines: List[str], attribute: str = "group") -> List[QgsFeature]:
    """Create real QgsFeature objects with matching fields and geometries.

    :param lines: well-known text line geometries
    :param attribute: attribute value assigned to every feature

    :return: line features
    """
    fields = QgsFields()
    fields.append(QgsField("name", QVariant.String))
    features = []
    for index, wkt in enumerate(lines, start=10):
        feature = QgsFeature(fields)
        feature.setId(index)
        feature["name"] = attribute
        feature.setGeometry(QgsGeometry.fromWkt(wkt))
        features.append(feature)
    return features


def test_dissolve_groups_features_with_equal_attributes(plugin_qgis_new_project: None):
    """Merge only connected features that share the selected attribute.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    matching = _line_features(
        [
            "LINESTRING(0 0, 1 0)",
            "LINESTRING(1 0, 2 0)",
        ]
    )
    different = QgsFeature(matching[0].fields())
    different.setId(30)
    different["name"] = "other"
    different.setGeometry(QgsGeometry.fromWkt("LINESTRING(2 0, 3 0)"))

    dissolver = DissolveLineStringFeatures([matching[0], different, matching[1]])
    dissolver.init()

    groups = dissolver.run()

    assert [sorted(feature.id() for feature in group) for group in groups] == [[10, 11]]


def test_dissolve_splits_at_points_with_multiple_connections(plugin_qgis_new_project: None):
    """Split a merged chain at a point with more than two connections.

    :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    features = _line_features(
        [
            "LINESTRING(0 0, 1 0)",
            "LINESTRING(1 0, 2 0)",
            "LINESTRING(2 0, 3 0)",
            "LINESTRING(3 0, 4 0)",
            "LINESTRING(2 0, 2 1)",
        ]
    )
    features[-1]["name"] = "other"

    dissolver = DissolveLineStringFeatures(
        features,
        cut_at_multiple_connection_points=True,
    )
    dissolver.init()

    groups = dissolver.run()

    assert [[feature.id() for feature in group] for group in groups] == [[10, 11], [12, 13]]
