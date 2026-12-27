# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 felixvons
# SPDX-License-Identifier: GPL-3.0-only
""" Behavioral tests for canvas click-tool completion and cancellation. """

from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsRectangle
from qgis.gui import QgsMapCanvas, QgsMapTool
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest

from .fixtures import plugin_qgis_new_project
from ..qgis.canvas_click_tool import MapClickTool


def test_left_click_emits_map_coordinate_and_restores_previous_tool(plugin_qgis_new_project: None):
    """ Complete a click interaction and restore the active map tool.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    project = QgsProject.instance()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
    canvas = QgsMapCanvas()
    canvas.setDestinationCrs(project.crs())
    canvas.resize(240, 160)
    canvas.setExtent(QgsRectangle(0, 0, 100, 100))
    previous_tool = QgsMapTool(canvas)
    canvas.setMapTool(previous_tool)
    canvas.show()
    QTest.qWait(50)

    click_position = canvas.viewport().rect().center()
    QTest.mouseMove(canvas.viewport(), click_position)
    QTest.qWait(10)
    expected_point = canvas.getCoordinateTransform().toMapCoordinates(click_position)
    tool = MapClickTool.start_map_tool(canvas)
    finished_points = []
    aborted = []
    tool.finished.connect(finished_points.append)
    tool.aborted.connect(lambda: aborted.append(True))

    QTest.mouseClick(canvas.viewport(), Qt.LeftButton, pos=click_position)

    assert finished_points == [expected_point]
    assert aborted == []
    assert canvas.mapTool() is previous_tool
    assert tool.disabled
    canvas.close()


def test_right_click_aborts_and_restores_previous_tool(plugin_qgis_new_project: None):
    """ Cancel a click interaction and restore the active map tool.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    canvas = QgsMapCanvas()
    canvas.resize(240, 160)
    canvas.setExtent(QgsRectangle(0, 0, 100, 100))
    previous_tool = QgsMapTool(canvas)
    canvas.setMapTool(previous_tool)
    canvas.show()
    QTest.qWait(50)

    tool = MapClickTool.start_map_tool(canvas)
    aborted = []
    tool.aborted.connect(lambda: aborted.append(True))
    click_position = canvas.viewport().rect().center()

    QTest.mouseClick(canvas.viewport(), Qt.RightButton, pos=click_position)

    assert aborted == [True]
    assert canvas.mapTool() is previous_tool
    assert tool.disabled
    canvas.close()
