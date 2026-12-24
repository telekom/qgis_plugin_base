# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2025 Deutsche Telekom Technik GmbH <f.vonstudsinske@telekom.de>
# SPDX-License-Identifier: GPL-3.0-only

""" Find routes and feature IDs on line-based network layers. """

import processing

from collections import deque
from enum import auto
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

from qgis.analysis import (
    QgsGraphAnalyzer,
    QgsGraphBuilder,
    QgsNetworkDistanceStrategy,
    QgsNetworkStrategy,
    QgsVectorLayerDirector,
)
from qgis.core import (
    QgsFeature,
    QgsFeatureRequest,
    QgsFeatureSink,
    QgsGeometry,
    QgsPointXY,
    QgsProcessingException,
    QgsSpatialIndexKDBush,
    QgsTracer,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QObject

from ..constants import EPSILON
from ..enum_ import Enum
from .geometry import get_polyline, get_transform, is_point_on_line, remove_duplicated_points


class PathFinderMethods(Enum):
    """ Available route calculation methods. """

    ProcessingDijkstra = auto()
    """ Use the processing algorithm 'native:shortestpathpointtopoint'. """

    Dijkstra = auto()
    """ Use the 'QgsGraphAnalyzer.dijkstra' method. """

    ShortestTree = auto()
    """ Use the 'QgsGraphAnalyzer.shortestTree' method. """

    Tracer = auto()
    """ Use the QgsTracer implementation through 'QgsTracer.findShortestPath()'. """


class PathFinderFidRouteModes(Enum):
    """ Coordinate comparison modes for feature ID routes. """

    STRICT = auto()
    """ Require the feature ID route to start and end at the given points. """

    CONTAINS = auto()
    """ Include features that overlap the route without being fully contained. """


class PathFinderV2(QObject):
    """ Find paths and corresponding feature IDs on a single-part line network. """

    def __init__(
        self,
        network_layer: QgsVectorLayer,
        *,
        vector_layer_director_params: Optional[Dict[str, Any]] = None,
        vector_layer_director_dijkstra_strategy: Optional[QgsNetworkStrategy] = None,
        epsilon: float = EPSILON,
        vector_layer_director_graph_points: Optional[List[QgsPointXY]] = None,
        processing_dijkstra_params: Optional[Dict[str, Any]] = None,
        parent: Optional[QObject] = None,
    ):
        """ Initialize routing strategies and graph builders for a network layer.

            The instance can be reused until the network layer's geometry changes.

            :param network_layer: Single-part LineString layer to route on.
            :param vector_layer_director_params: Keyword arguments for QgsVectorLayerDirector; ``source`` is replaced
                                                 with the network layer.
            :param vector_layer_director_dijkstra_strategy: Strategy for the director's Dijkstra method.
                                                             Defaults to QgsNetworkDistanceStrategy().
            :param epsilon: Tolerance used for point comparisons.
            :param vector_layer_director_graph_points: Points to tie into the graph. Include the query endpoints for
                                                       one route, or provide all points for repeated route queries.
            :param processing_dijkstra_params: Processing algorithm arguments, or the internal defaults.
            :param parent: Optional QObject parent.

            :raises ValueError: If the network layer is not a single-part LineString layer.
        """
        super().__init__(parent)

        # pre-check some basic data
        wkb_type = network_layer.wkbType()
        if wkb_type != QgsWkbTypes.LineString:
            raise ValueError(
                f"The given network_layer ('{network_layer.id()}') "
                f"is not from type {QgsWkbTypes.displayString(QgsWkbTypes.LineString)}, "
                f"but got {QgsWkbTypes.displayString(wkb_type)}"
            )

        # set default variables
        self.__network_layer = network_layer
        if vector_layer_director_params is None:
            vector_layer_director_params = {
                'source': self.__network_layer,  # feature source representing network
                'directionFieldId': -1,  # field containing direction value
                'directDirectionValue': "",  # value for direct one-way road
                'reverseDirectionValue': "",  # value for reversed one-way road
                'bothDirectionValue': "",  # value for two-way (bidirectional) road
                'defaultDirection': QgsVectorLayerDirector.DirectionBoth  # value for two-way (bidirectional) road
            }
        else:
            # overwrite/add the key for the layer
            vector_layer_director_params['source'] = self.__network_layer
        self.__vector_layer_director_params = vector_layer_director_params
        if vector_layer_director_dijkstra_strategy is None:
            # default strategy to use
            vector_layer_director_dijkstra_strategy = QgsNetworkDistanceStrategy()
        self.__vector_layer_director_dijkstra_strategy = vector_layer_director_dijkstra_strategy
        self.__vector_layer_director_dijkstra: Optional[QgsVectorLayerDirector] = None
        self.__vector_layer_director_shortest: Optional[QgsVectorLayerDirector] = None
        self.__vector_layer_director_graph_points: List[QgsPointXY] = vector_layer_director_graph_points or []
        self.__tracer: Optional[QgsTracer] = None
        self.__graph_builder_dijkstra = QgsGraphBuilder(self.__network_layer.sourceCrs())
        self.__graph_builder_shortest = QgsGraphBuilder(self.__network_layer.sourceCrs())
        self.__epsilon = epsilon
        if processing_dijkstra_params is None:
            # values for START_POINT and END_POINT will be set later
            self.__processing_dijkstra_params = {
                'DEFAULT_DIRECTION': QgsVectorLayerDirector.DirectionBoth,
                'DEFAULT_SPEED': 50,
                'DIRECTION_FIELD': None,
                'INPUT': self.__network_layer,
                'OUTPUT': 'TEMPORARY_OUTPUT',
                'SPEED_FIELD': None,
                # strategy from the QGIS ui: 0=shortest "Kürzester", 1=fastest "Schnellster"
                'STRATEGY': 0,
                'TOLERANCE': 0,
                'VALUE_BACKWARD': '',
                'VALUE_BOTH': '',
                'VALUE_FORWARD': ''}
        else:
            self.__processing_dijkstra_params = processing_dijkstra_params
        # layer id: spatial index
        self.__spatial_indices_fid_routes: Dict[str, QgsSpatialIndexKDBush] = {}
        # layer id: {mem fid: layer fid}
        self.__mem_feature_id_to_layer_fid_id: Dict[str, Dict[int, int]] = {}
        # layer id: {layer fid: poly line]
        self.__layer_fid_to_polyline: Dict[str, Dict[int, List[QgsPointXY]]] = {}

    def get_reachability(
        self,
        start_points: List[QgsPointXY],
        end_points: List[QgsPointXY],
        methods: List[PathFinderMethods],
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> List[bool]:
        """ Determine whether each start point can reach any destination.

            For Dijkstra-first checks, the shared graph is traversed backwards from exact destination vertices.
            Missing exact vertices use the configured fallback methods; tied or snapped coordinates are not
            substituted. Other method orders use point-to-point route calculations.

            Supply all query points through ``vector_layer_director_graph_points`` at construction and recreate the
            instance after network geometry changes. Progress receives ``(current, total)``.

            :param start_points: Points from which to search for a route.
            :param end_points: Points accepted as route destinations.
            :param methods: Ordered route calculation methods.
            :param progress: Optional callback receiving completed and total start-point counts.

            :return: Whether each start point can reach at least one destination.

            :raises ValueError: If no route calculation methods are provided.
        """
        if not methods:
            raise ValueError("no methods defined")
        reachable = [False] * len(start_points)
        if not start_points or not end_points:
            return reachable
        if progress is not None:
            progress(0, len(start_points))

        fallback_methods = methods
        if methods[0] == PathFinderMethods.Dijkstra:
            self.__get_layer_director_dijkstra()
            graph = self.__graph_builder_dijkstra.graph()
            vertex_ids: Dict[QgsPointXY, int] = {}
            for vertex_id in range(graph.vertexCount()):
                vertex_ids.setdefault(graph.vertex(vertex_id).point(), vertex_id)
            targets = {vertex_ids[point] for point in end_points if point in vertex_ids}
            labels: Dict[int, Set[int]] = {}
            pending: Deque[Tuple[int, int]] = deque()

            def visit(vertex_id: int, target: int):
                """ Record a destination label and queue newly visited vertices.

                    :param vertex_id: Graph vertex to label.
                    :param target: Destination vertex represented by the label.
                """
                origins = labels.setdefault(vertex_id, set())
                # Two distinct targets suffice to exclude a start == end route,
                # which the existing Dijkstra implementation treats as empty.
                if target not in origins and len(origins) < 2:
                    origins.add(target)
                    pending.append((vertex_id, target))

            for target in targets:
                visit(target, target)
            while pending:
                vertex_id, target = pending.popleft()
                for edge_id in graph.vertex(vertex_id).incomingEdges():
                    visit(graph.edge(edge_id).fromVertex(), target)

            for index, point in enumerate(start_points):
                vertex_id = vertex_ids.get(point, -1)
                reachable[index] = any(
                    target != vertex_id for target in labels.get(vertex_id, ())
                )
            fallback_methods = [
                method for method in methods if method != PathFinderMethods.Dijkstra
            ]

        for index, point in enumerate(start_points):
            if progress is not None:
                progress(index, len(start_points))
            if not reachable[index] and fallback_methods:
                reachable[index] = any(
                    self.get_poly_line(point, end, methods=fallback_methods)
                    for end in end_points
                )
        if progress is not None:
            progress(len(start_points), len(start_points))
        return reachable

    def __get_layer_director_dijkstra(self) -> QgsVectorLayerDirector:
        """ Return the reusable director for the Dijkstra route method.

            :return: Initialized vector layer director.
        """
        if self.__vector_layer_director_dijkstra is not None:
            # already set, return it
            return self.__vector_layer_director_dijkstra

        # create the director and parsing the vector layer params
        director = QgsVectorLayerDirector(**self.__vector_layer_director_params)
        director.addStrategy(self.__vector_layer_director_dijkstra_strategy)
        # create the graph with all points to get tied
        director.makeGraph(self.__graph_builder_dijkstra, self.__vector_layer_director_graph_points)

        # make the director reusable on self
        self.__vector_layer_director_dijkstra = director

        return self.__vector_layer_director_dijkstra

    def __get_layer_director_shortest(self) -> QgsVectorLayerDirector:
        """ Return the reusable director for the shortest-tree route method.

            :return: Initialized vector layer director.
        """
        if self.__vector_layer_director_shortest is not None:
            # already set, return it
            return self.__vector_layer_director_shortest

        # create the director and parsing the vector layer params
        director = QgsVectorLayerDirector(**self.__vector_layer_director_params)
        # create the graph with all points to get tied
        director.makeGraph(self.__graph_builder_shortest, self.__vector_layer_director_graph_points)

        # make the director reusable on self
        self.__vector_layer_director_shortest = director

        return self.__vector_layer_director_shortest

    def __get_tracer(self) -> QgsTracer:
        """ Return the reusable tracer configured for the network layer.

            :return: Initialized QGIS tracer.
        """
        if self.__tracer is not None:
            # already created the tracer, return it
            return self.__tracer

        # create the tracer
        self.__tracer = QgsTracer()
        # set the network layer to route on
        self.__tracer.setLayers([self.__network_layer])
        # set transform information
        crs = self.__network_layer.dataProvider().crs()
        transform = get_transform(crs, crs)
        self.__tracer.setDestinationCrs(crs, transform.context())
        # self.__tracer.setAddPointsOnIntersectionsEnabled(True)

        # build the graph
        self.__tracer.init()

        return self.__tracer

    def get_poly_line(self, start_point: QgsPointXY, end_point: QgsPointXY,
                      methods: Optional[List[PathFinderMethods]] = None) -> List[QgsPointXY]:
        """ Find a route as an ordered list of points.

            An empty list is returned if no route is found. The first and last points correspond to the requested
            start and end points.

            :param start_point: Start point for the route
            :param end_point: Destination point for the route
            :param methods: Ordered/Prioritized methods to calculate the poly line.
                            First match results into the found route.

            :return: Route vertices, or an empty list if no route is found.

            :raises ValueError: If an empty method list is provided.
        """
        if methods is None:
            methods = PathFinderMethods.members().values()

        elif not methods:
            raise ValueError("no methods defined")

        method_mapping: Dict[PathFinderMethods, Callable[[QgsPointXY, QgsPointXY], List[QgsPointXY]]] = {
            PathFinderMethods.Dijkstra: self.get_poly_line_director_dijkstra,
            PathFinderMethods.ProcessingDijkstra: self.get_poly_line_processing_dijkstra,
            PathFinderMethods.Tracer: self.get_poly_line_tracer,
            PathFinderMethods.ShortestTree: self.get_poly_line_shortest_tree,
        }

        # for the given order (priority) the method will be used to find the route
        for method_enum in methods:
            # get the callable method
            method = method_mapping[method_enum]
            if poly_line := method(start_point, end_point):
                # the poly line is not empty, return the result
                return poly_line  # self.__get_fixed_poly_line(start_point, end_point, poly_line)

        return []

    def __get_fixed_poly_line(self, start_point: QgsPointXY, end_point: QgsPointXY,
                              poly_line: List[QgsPointXY]) -> List[QgsPointXY]:
        """ Add missing endpoints and correct endpoint coordinate inaccuracies.

            :param start_point: Start point for the route.
            :param end_point: Destination point for the route.
            :param poly_line: Route vertices to correct.

            :return: Corrected route vertices.
        """
        poly_line = poly_line.copy()

        if poly_line[0].compare(start_point, self.__epsilon):
            # replace the first vertex, to be sure, that they are no inaccuracies with the coordinates
            poly_line[0] = start_point
            if poly_line[1].compare(start_point, self.__epsilon):
                # remove the second item in the list (prevent duplicated points)
                poly_line.pop(1)
        else:
            # missing start point (usually not the case, but just to be sure)
            poly_line.insert(0, start_point)

        if poly_line[-1].compare(end_point, self.__epsilon):
            # replace the last vertex, to be sure, that they are no inaccuracies with the coordinates
            poly_line[-1] = end_point
        else:
            # missing end point, depends on the used method from PathFinderMethods it might be the case ...
            poly_line.append(end_point)

        return poly_line

    def get_poly_line_director_dijkstra(self, start_point: QgsPointXY, end_point: QgsPointXY) -> List[QgsPointXY]:
        """ Find a route with the PyQGIS Dijkstra implementation.

            The graph is reused when it has already been created.

            :param start_point: Start point, which should be included in ``vector_layer_director_graph_points``.
            :param end_point: Destination point, which should be included in ``vector_layer_director_graph_points``.

            :return: Route vertices, or an empty list if no route is found.
        """

        # create the director and graph, if not exists
        self.__get_layer_director_dijkstra()
        graph = self.__graph_builder_dijkstra.graph()

        # get the required start and end vertex ids
        vertex_start_id = graph.findVertex(start_point)
        vertex_end_id = graph.findVertex(end_point)
        # the Dijkstra goes backwards, current id is the end vertex id
        vertex_current_id = vertex_end_id

        # pre checks, if the vertex id in the graph is -1 (not exists)
        #   EPSILON based comparison not performed in c++ QgsGraph.findVertex, uses == operator
        if vertex_start_id == -1 or vertex_end_id == -1:
            return []

        # get the tree
        (tree, costs) = QgsGraphAnalyzer.dijkstra(graph, vertex_start_id, 0)

        if tree[vertex_end_id] == -1:
            # no route found
            return []

        # the end vertex/point is not always included
        points = [graph.vertex(vertex_end_id).point()]
        while vertex_current_id != vertex_start_id:
            vertex_current_id = graph.edge(tree[vertex_current_id]).fromVertex()
            points.append(graph.vertex(vertex_current_id).point())

        # Post check, to prepare a list with only the first match between start and the end point
        new_points = []
        for point in points:
            new_points.append(point)
            # poly line ends here (starts here), all other remaining points will be ignored
            if point.compare(start_point, self.__epsilon):
                break

        # reverse the point list, because Dijkstra goes backwards, not forward here
        new_points.reverse()
        return new_points

    def get_poly_line_processing_dijkstra(
        self, start_point: QgsPointXY, end_point: QgsPointXY
    ) -> List[QgsPointXY]:
        """ Find a route using QGIS's native point-to-point shortest-path algorithm.

            The processing algorithm is ``native:shortestpathpointtopoint`` and does not reuse a graph between calls.

            :param start_point: Start point for the route.
            :param end_point: Destination point for the route.

            :return: Route vertices, or an empty list if no route is found.
        """

        # prepare the algorithm arguments
        params = self.__processing_dijkstra_params.copy()
        auth_id = self.__network_layer.dataProvider().crs().authid()
        params['START_POINT'] = f"{round(start_point.x(), 6)}, {round(start_point.y(), 6)} [{auth_id}]"
        params['END_POINT'] = f"{round(end_point.x(), 6)}, {round(end_point.y(), 6)} [{auth_id}]"

        # try&except to catch possible algorithm errors
        try:
            # run the algorithm and get the output layer
            output_layer = processing.run("native:shortestpathpointtopoint", params)['OUTPUT']

            # get the first found feature
            feature = next(output_layer.getFeatures())

        except (KeyError, StopIteration):
            # StopIteration maybe in case of an empty output_layer
            # KeyError, when OUTPUT not found
            return []

        except QgsProcessingException:
            # no route found or invalid data, from the processing algorithm itself
            return []

        else:
            # algorithm succeed
            poly_line = feature.geometry().asPolyline()

            # remove duplicated points
            poly_line = remove_duplicated_points(poly_line, epsilon=0.0)

            if poly_line[0].compare(end_point, self.__epsilon):
                # poly_line is not rotated correctly
                poly_line.reverse()

            return poly_line

    def get_poly_line_shortest_tree(self, start_point: QgsPointXY, end_point: QgsPointXY) -> List[QgsPointXY]:
        """ Find a route using the PyQGIS shortest-tree implementation.

            The graph is reused when it has already been created.

            :param start_point: Start point, which should be included in ``vector_layer_director_graph_points``.
            :param end_point: Destination point, which should be included in ``vector_layer_director_graph_points``.

            :return: Route vertices, or an empty list if no route is found.
        """

        # prepare the director and get the graph
        self.__get_layer_director_shortest()
        graph = self.__graph_builder_shortest.graph()

        # get the vertex ids in the graph
        point_idx_start = graph.findVertex(start_point)

        # no route/start point found, vertex id is -1
        # prevent crash, when it is -1
        if point_idx_start == -1:
            return []

        tree = QgsGraphAnalyzer.shortestTree(graph, point_idx_start, 0)
        point_idx_end = tree.findVertex(end_point)

        # no route found, vertex id is -1
        # prevent crash, when it is -1
        if point_idx_end == -1:
            return []

        # add the end point per default into the list
        points = [tree.vertex(point_idx_end).point()]

        # Iterate the graph
        while point_idx_end != point_idx_start:
            # get the edge ids
            edge_ids = tree.vertex(point_idx_end).incomingEdges()
            if len(edge_ids) == 0:
                # no more edge ids, break here
                break
            # get the first edge from the found edges and use it
            edge = tree.edge(edge_ids[0])
            points.insert(0, tree.vertex(edge.fromVertex()).point())
            point_idx_end = edge.fromVertex()

        return points

    def get_poly_line_tracer(self, start_point: QgsPointXY, end_point: QgsPointXY) -> List[QgsPointXY]:
        """ Find a route using QgsTracer.

            :param start_point: Start point for the route.
            :param end_point: Destination point for the route.

            :return: Route vertices returned by the tracer.
        """
        # get the tracer
        tracer = self.__get_tracer()
        # find the shortest path
        points, _ = tracer.findShortestPath(start_point, end_point)

        return points

    def get_fid_route(self, start_point: QgsPointXY, end_point: QgsPointXY,
                      origin_layer: Optional[QgsVectorLayer] = None,
                      methods: Optional[List[PathFinderMethods]] = None,
                      *,
                      mode: PathFinderFidRouteModes = PathFinderFidRouteModes.STRICT) -> List[int]:
        """ Return feature IDs along a route between the given endpoints.

            :param start_point: Start point for the route.
            :param end_point: Destination point for the route.
            :param origin_layer: Layer for feature IDs; defaults to the network layer and must use the same CRS.
            :param methods: Ordered/Prioritized methods to calculate the poly line.
                            First match results into the found route.
            :param mode: Coordinate comparison mode.

            :return: Feature IDs ordered along the route, or an empty list if no route is found.
        """
        # get the polyline path from the network layer
        if not (poly_line := self.get_poly_line(start_point, end_point, methods)):
            return []

        return self.get_fid_route_from_line(start_point, end_point, poly_line, origin_layer, mode=mode)

    def get_fid_route_from_line(
            self,
            start_point: QgsPointXY, end_point: QgsPointXY,
            poly_line: List[QgsPointXY],
            origin_layer: Optional[QgsVectorLayer] = None,
            *,
            mode: PathFinderFidRouteModes = PathFinderFidRouteModes.STRICT) -> List[int]:
        """ Return feature IDs whose geometries overlap consecutive route vertices.

            :param start_point: Start point for the route.
            :param end_point: Destination point for the route.
            :param poly_line: Polyline from start_point to end_point.
            :param origin_layer: Layer for feature IDs; defaults to the network layer and must use the same CRS.
            :param mode: Coordinate comparison mode.

            :return: Feature IDs ordered along the route.
        """

        # layer to use
        layer = origin_layer or self.__network_layer
        # get the spatial index to use
        spatial_index: QgsSpatialIndexKDBush = self.__get_fid_route_spatial_index(layer)

        fid_to_polyline = self.__layer_fid_to_polyline[layer.id()]
        mem_feature_id_to_layer_fid_id = self.__mem_feature_id_to_layer_fid_id[layer.id()]

        # sorted feature id list from start to end
        feature_ids: List[int] = []
        len_poly_line = len(poly_line)

        for index in range(len_poly_line):
            if index + 1 > len_poly_line - 1:
                # finished
                break

            current_point = poly_line[index]
            next_point = poly_line[index + 1]

            # get the layer fids from the next point
            next_feature_ids = [
                mem_feature_id_to_layer_fid_id[next_spatial_data.id]
                for next_spatial_data in spatial_index.within(next_point, self.__epsilon)]

            for current_spatial_data in spatial_index.within(current_point, self.__epsilon):
                # get the layer fid from the current iteration
                current_fid = mem_feature_id_to_layer_fid_id[current_spatial_data.id]

                if current_fid in feature_ids:
                    # fid already found
                    continue

                if current_fid not in next_feature_ids:
                    # fid not available in current and next
                    continue

                # get the source poly line from the layer and fid
                current_poly_line = fid_to_polyline[current_fid]

                # current and next point are on the current poly line, then use this feature id
                # minimum two matches
                if (is_point_on_line(current_point, current_poly_line, self.__epsilon)
                        and is_point_on_line(next_point, current_poly_line, self.__epsilon)):
                    feature_ids.append(current_fid)
                    break

        if mode == PathFinderFidRouteModes.STRICT:
            # small post check, if the start is correctly available in the first poly line
            start_poly_line = fid_to_polyline[feature_ids[0]]
            if (not start_poly_line[0].compare(start_point, self.__epsilon)
                    and not start_poly_line[-1].compare(start_point, self.__epsilon)):
                # poly line from the first fid does not start/end with the given end_point
                return []

            # small post check, if the end is correctly available in the last poly line
            end_poly_line = fid_to_polyline[feature_ids[-1]]
            if (not end_poly_line[0].compare(end_point, self.__epsilon)
                    and not end_poly_line[-1].compare(end_point, self.__epsilon)):
                # poly line from the last fid does not start/end with the given end_point
                return []

        return feature_ids

    def __get_fid_route_spatial_index(self, layer: QgsVectorLayer) -> QgsSpatialIndexKDBush:
        """ Return the cached spatial index for a layer, creating it if needed.

            :param layer: Layer whose feature vertices are indexed.

            :return: Spatial index of the layer's feature vertices.

            :raises ValueError: If the layer contains no non-empty geometries.
        """
        layer_id = layer.id()
        if layer_id in self.__spatial_indices_fid_routes:
            # spatial index for this layer already created
            return self.__spatial_indices_fid_routes[layer_id]

        # request without any attributes, use only the geometries
        request = QgsFeatureRequest().setNoAttributes()

        # create the memory layer for the spatial index
        mem_feature_id = 1
        mem_layer_uri = f"Point?crs={self.__network_layer.dataProvider().crs().authid()}"
        mem_layer = QgsVectorLayer(mem_layer_uri, "memory", "memory")
        self.__layer_fid_to_polyline[layer_id] = layer_fid_to_polyline = {}
        self.__mem_feature_id_to_layer_fid_id[layer_id] = mem_feature_id_to_layer_fid_id = {}

        for feature in layer.getFeatures(request):

            # feature id
            layer_fid = feature.id()
            # get the feature's geometry
            geometry = feature.geometry()
            if geometry.isEmpty() or geometry.isNull():
                # skip this feature
                continue

            # get the poly line
            poly_line = get_polyline(geometry)
            layer_fid_to_polyline[layer_fid] = poly_line

            # add per vertex a point feature
            for point in poly_line:
                # create the feature for the memory layer
                mem_feature = QgsFeature(mem_feature_id)
                mem_feature.setGeometry(QgsGeometry.fromPointXY(point))
                mem_feature_id_to_layer_fid_id[mem_feature_id] = layer_fid
                mem_layer.dataProvider().addFeature(mem_feature, QgsFeatureSink.FastInsert)

                mem_feature_id += 1

        if mem_layer.featureCount() < 1:
            raise ValueError(
                f"the memory layer is empty, no features available. "
                f"The source layer's id is '{layer_id}'"
            )

        # create the spatial index
        spatial = QgsSpatialIndexKDBush(mem_layer)

        # store the spatial index
        self.__spatial_indices_fid_routes[layer_id] = spatial

        return spatial