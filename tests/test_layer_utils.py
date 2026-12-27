# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2025 Deutsche Telekom Technik GmbH <f.vonstudsinske@telekom.de>
# SPDX-License-Identifier: GPL-3.0-only

import pytest

from qgis.core import QgsFeature, QgsField, QgsGeometry, QgsVectorLayer
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtWidgets import QProgressBar

from .fixtures import plugin_qgis_new_project
from ..qgis.layer_utils import get_orthogonal_split_layer, get_singled_line_layer


def test_get_field_errors_by_fields(plugin_qgis_new_project):

    from ..qgis.layer_utils import get_field_errors_by_fields

    test_layer = QgsVectorLayer("Point?crs=EPSG:25832", "test", "memory")
    test_layer.dataProvider().addAttributes([
        QgsField("field_a", QVariant.LongLong),
    ])

    # test, field must exists, no errors
    template = {
        "field_a": -1
    }
    assert not get_field_errors_by_fields(test_layer, template)

    # test, field must be String, errors
    template = {
        "field_a": QVariant.String
    }
    assert get_field_errors_by_fields(test_layer, template)

    # test, field must be Int, LongLong or Double, no errors
    template = {
        "field_a": [QVariant.Int, QVariant.LongLong, QVariant.Double]
    }
    assert not get_field_errors_by_fields(test_layer, template)

    # test, field must be String or Bool, errors
    template = {
        "field_a": [QVariant.String, QVariant.Bool]
    }
    assert get_field_errors_by_fields(test_layer, template)


def test_orthogonal_split_layer_keeps_integer64_provider_fields(plugin_qgis_new_project: None):
    """ Verify the split layer retains integer64 fields through processing algorithms.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    source_layer = QgsVectorLayer("LineString?crs=EPSG:25832", "source", "memory")
    feature = QgsFeature()
    feature.setGeometry(QgsGeometry.fromWkt("LINESTRING(0 0, 10 0)"))
    assert source_layer.dataProvider().addFeature(feature)
    source_feature_id = next(source_layer.getFeatures()).id()

    split_layer = get_orthogonal_split_layer(source_layer, distance=1)

    fields = split_layer.dataProvider().fields()
    assert [field.name() for field in fields] == ["ID", "REF_ID"]
    assert [field.type() for field in fields] == [QVariant.LongLong, QVariant.LongLong]
    assert split_layer.featureCount() == 2
    assert {feature["REF_ID"] for feature in split_layer.getFeatures()} == {source_feature_id}


def test_singled_line_layer_splits_parts_and_copies_attributes(plugin_qgis_new_project: None):
    """ Convert a multipart route to single lines while preserving its attributes.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    source_layer = QgsVectorLayer(
        "MultiLineString?crs=EPSG:25832&field=route:string",
        "source",
        "memory",
    )
    feature = QgsFeature(source_layer.fields())
    feature["route"] = "main"
    feature.setGeometry(QgsGeometry.fromWkt("MULTILINESTRING((0 0, 5 0), (10 0, 15 0))"))
    assert source_layer.dataProvider().addFeature(feature)

    progress = QProgressBar()
    progress.setValue(3)
    single_layer = get_singled_line_layer(source_layer, progressbar=progress)
    results = list(single_layer.getFeatures())

    assert single_layer.isValid()
    assert single_layer.name() == "source - singled"
    assert single_layer.featureCount() == 2
    assert [result.geometry().asWkt() for result in results] == [
        "LineString (0 0, 5 0)",
        "LineString (10 0, 15 0)",
    ]
    assert [result["route"] for result in results] == ["main", "main"]
    assert progress.minimum() == 0
    assert progress.maximum() == 1
    assert progress.value() == 1
