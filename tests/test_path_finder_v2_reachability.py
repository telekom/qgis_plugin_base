# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 Deutsche Telekom Technik GmbH <f.vonstudsinske@telekom.de>
# SPDX-License-Identifier: GPL-3.0-only

""" Tests for batch path reachability. """

from typing import List, Tuple

import pytest
from qgis.analysis import QgsVectorLayerDirector
from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer

from .fixtures import plugin_qgis_new_project


@pytest.fixture
def network(plugin_qgis_new_project: object) -> QgsVectorLayer:
    """ Create a memory line layer with connected and disconnected features.

        :param plugin_qgis_new_project: Fixture that initializes a QGIS project.

        :return: Memory layer used by the reachability tests.
    """
    layer = QgsVectorLayer("LineString?crs=EPSG:25832", "routes", "memory")
    features = []
    for wkt in (
        "LINESTRING(0 0, 10 0, 20 0)",
        "LINESTRING(100 0, 110 0)",
    ):
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromWkt(wkt))
        features.append(feature)
    assert layer.dataProvider().addFeatures(features)[0]
    return layer


@pytest.mark.parametrize(
    "direction",
    [
        QgsVectorLayerDirector.DirectionBoth,
        QgsVectorLayerDirector.DirectionForward,
        QgsVectorLayerDirector.DirectionBackward,
    ],
)
@pytest.mark.parametrize("target_xs", [(20,), (0, 20), (100, 100)])
def test_batch_matches_individual_routes(
    network: QgsVectorLayer, direction: int, target_xs: Tuple[int, ...]
):
    """ Compare batch reachability with individual route calculations.

        :param network: Test network layer.
        :param direction: Direction mode used to construct the network graph.
        :param target_xs: X coordinates of destination points.
    """
    from ..qgis.path_finder_v2 import PathFinderMethods, PathFinderV2

    starts = [QgsPointXY(x, 0) for x in (0, 5, 10, 20, 100, 110)]
    starts.append(QgsPointXY(5, 1))
    ends = [QgsPointXY(x, 0) for x in target_xs]
    finder = PathFinderV2(
        network,
        vector_layer_director_params={
            "directionFieldId": -1,
            "directDirectionValue": "",
            "reverseDirectionValue": "",
            "bothDirectionValue": "",
            "defaultDirection": direction,
        },
        vector_layer_director_graph_points=starts + ends,
    )
    methods = [PathFinderMethods.Dijkstra]
    expected = [
        any(finder.get_poly_line(start, end, methods) for end in ends)
        for start in starts
    ]
    progress = []
    assert finder.get_reachability(
        starts, ends, methods, progress=lambda *args: progress.append(args)
    ) == expected
    assert progress[0] == (0, len(starts))
    assert progress[-1] == (len(starts), len(starts))
    # Graph reuse must not retain reachability labels from the previous call.
    assert finder.get_reachability(starts, starts[:1], methods) == [
        bool(finder.get_poly_line(start, starts[0], methods)) for start in starts
    ]


def test_batch_fallback_only_for_unresolved_starts(
    network: QgsVectorLayer, monkeypatch: pytest.MonkeyPatch
):
    """ Verify fallback routing runs only for unresolved start points.

        :param network: Test network layer.
        :param monkeypatch: Pytest fixture for replacing the route method.
    """
    from ..qgis.path_finder_v2 import PathFinderMethods, PathFinderV2

    starts = [QgsPointXY(0, 0), QgsPointXY(100, 0), QgsPointXY(5, 1)]
    ends = [QgsPointXY(20, 0)]
    finder = PathFinderV2(network, vector_layer_director_graph_points=starts + ends)
    calls = []

    def fallback(
        start: QgsPointXY, end: QgsPointXY, methods: List[PathFinderMethods]
    ) -> List[QgsPointXY]:
        """ Return a test route only for the off-network start.

            :param start: Route start point.
            :param end: Route destination.
            :param methods: Route methods passed to the fallback.

            :return: Two-point route for the unresolved start, otherwise an empty list.
        """
        calls.append((start, end, methods))
        return [start, end] if start == starts[2] else []

    monkeypatch.setattr(finder, "get_poly_line", fallback)
    methods = [PathFinderMethods.Dijkstra, PathFinderMethods.Tracer]
    assert finder.get_reachability(starts, ends, methods) == [True, False, True]
    assert calls == [
        (start, ends[0], [PathFinderMethods.Tracer]) for start in starts[1:]
    ]


def test_batch_other_method_order_and_empty_inputs(
    network: QgsVectorLayer, monkeypatch: pytest.MonkeyPatch
):
    """ Verify other method orders and empty inputs retain expected behavior.

        :param network: Test network layer.
        :param monkeypatch: Pytest fixture for replacing the route method.
    """
    from ..qgis.path_finder_v2 import PathFinderMethods, PathFinderV2

    finder = PathFinderV2(network)
    starts, ends = [QgsPointXY(0, 0)], [QgsPointXY(20, 0)]
    calls = []
    methods = [PathFinderMethods.Tracer, PathFinderMethods.Dijkstra]
    monkeypatch.setattr(
        finder,
        "get_poly_line",
        lambda start, end, methods: calls.append(methods) or [start, end],
    )
    assert finder.get_reachability(starts, ends, methods) == [True]
    assert calls == [methods]
    assert finder.get_reachability([], ends, methods) == []
    assert finder.get_reachability(starts, [], methods) == [False]
    with pytest.raises(ValueError, match="no methods defined"):
        finder.get_reachability(starts, ends, [])
