# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2027 felixvons <felix.vons@gmail.com>
# SPDX-License-Identifier: GPL-3.0-only
# Derived from Easy Print Menu: https://github.com/felixvons/Easy-Print-Menu
"""Tests for rotated print pages: storage, page style, print layout and map tool."""

import gc
from pathlib import Path
from typing import Any, Dict, Iterator, Tuple

import pytest
from qgis.core import (
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsExpression,
    QgsExpressionContext,
    QgsExpressionContextUtils,
    QgsGeometry,
    QgsLayoutItemMap,
    QgsLayoutItemShape,
    QgsProject,
    QgsRectangle,
    QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas, QgsMapMouseEvent, QgsMessageBar
from qgis.PyQt.QtCore import QEvent, QPoint, Qt
from qgis.PyQt.QtWidgets import QMainWindow

from ...qgis.plot import PrintLayout
from ...qgis.plot_layer import PlotLayer, PlotLayerMemory, PlotPageRotationError
from ...qgis.plot_layout_templates import PlotLayoutTemplates
from ...qgis.plot_map_tool import PlotPageMapTool
from ..fixtures import plugin_qgis_new_project
from .plot_gpkg import LEGACY_PAGES, TEMPLATE_LANDSCAPE, build_plot_gpkg, load_table, read_rows

pytestmark = pytest.mark.usefixtures(plugin_qgis_new_project.__name__)

CRS = QgsCoordinateReferenceSystem("EPSG:25832")
PAGE = "Polygon ((0 0, 100 0, 100 50, 0 50, 0 0))"


def rotated(wkt: str, angle: float) -> QgsGeometry:
    """Return the polygon rotated clockwise around its bounding box center.

    :param wkt: polygon as WKT
    :param angle: angle in degrees
    """
    geometry = QgsGeometry.fromWkt(wkt)
    geometry.rotate(angle, geometry.boundingBox().center())
    return geometry


def footprint(layer: QgsVectorLayer, fid: int) -> QgsGeometry:
    """Return the geometry drawn by the page style for one page.

    :param layer: pages layer with the page style
    :param fid: page feature id
    """
    symbol_layer = layer.renderer().symbol().symbolLayer(0)
    expression = QgsExpression(symbol_layer.geometryExpression())
    context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    context.setFeature(layer.getFeature(fid))
    return expression.evaluate(context)


@pytest.fixture
def templates() -> PlotLayoutTemplates:
    """Return the layout templates from the public1 test folder."""
    templates = PlotLayoutTemplates()
    templates.plots.append(Path(__file__).parent / "public1")
    templates.load_plots()
    templates.load_layouts()
    return templates


@pytest.fixture
def integer_rotation(tmp_path: Path) -> PlotLayer:
    """Return a version 1 print layer whose pages.rotation column is Integer.

    :param tmp_path: pytest temporary directory
    """
    return PlotLayer(load_table(build_plot_gpkg(tmp_path / "integer.gpkg", pages_rotation="int", schema_version=1)))


# R22


def test_r22_integral_angle_is_stored_in_integer_column(integer_rotation: PlotLayer):
    """A whole-number angle is written to an Integer rotation column."""
    geometry = QgsGeometry.fromWkt("Polygon ((0 100, 100 100, 100 150, 0 150, 0 100))")

    integer_rotation.add_page(TEMPLATE_LANDSCAPE, geometry, 500, 90.0)

    rows = read_rows(Path(integer_rotation.source), "pages")
    assert (rows[-1]["page"], rows[-1]["rotation"]) == (6, 90)


def test_r22_fractional_angle_is_rejected_for_integer_column(integer_rotation: PlotLayer):
    """A fractional angle raises a clear error and no page is written."""
    geometry = QgsGeometry.fromWkt("Polygon ((0 100, 100 100, 100 150, 0 150, 0 100))")

    with pytest.raises(PlotPageRotationError) as error:
        integer_rotation.add_page(TEMPLATE_LANDSCAPE, geometry, 500, 12.5)

    assert "whole-number angle" in str(error.value)
    assert len(read_rows(Path(integer_rotation.source), "pages")) == len(LEGACY_PAGES)


# Storage


def test_real_column_stores_fractional_angle(tmp_path: Path):
    """A fractional angle is stored unchanged in a Real rotation column with an unrotated geometry."""
    plot_layer = PlotLayer(load_table(build_plot_gpkg(tmp_path / "real.gpkg", pages_rotation="real", schema_version=1)))

    page = plot_layer.add_page(TEMPLATE_LANDSCAPE, QgsGeometry.fromWkt(PAGE), 500, 12.5)

    rows = read_rows(tmp_path / "real.gpkg", "pages")
    assert rows[-1]["rotation"] == pytest.approx(12.5)
    assert page.rotation == pytest.approx(12.5)
    assert plot_layer.layer_pages.getFeature(page.feature_id).geometry().isGeosEqual(QgsGeometry.fromWkt(PAGE))


def test_real_column_stores_zero_without_angle(tmp_path: Path):
    """A page added without an angle stores 0.0, not NULL."""
    plot_layer = PlotLayer(load_table(build_plot_gpkg(tmp_path / "real.gpkg", pages_rotation="real", schema_version=1)))

    plot_layer.add_page(TEMPLATE_LANDSCAPE, QgsGeometry.fromWkt(PAGE), 500)

    assert read_rows(tmp_path / "real.gpkg", "pages")[-1]["rotation"] == pytest.approx(0.0)


def test_memory_layer_stores_angle():
    """A page added to an in-memory print layer keeps the given angle."""
    plot_layer = PlotLayerMemory.create_new(CRS, TEMPLATE_LANDSCAPE)

    page = plot_layer.add_page(TEMPLATE_LANDSCAPE, QgsGeometry.fromWkt(PAGE), 500, 30.0)

    assert page.rotation == pytest.approx(30.0)


# Page style


@pytest.mark.parametrize(("angle", "expected"), [(30.0, 30.0), (None, 0.0)])
def test_page_style_draws_rotated_footprint(tmp_path: Path, angle: Any, expected: float):
    """The default page style draws the stored rectangle rotated by its angle; NULL draws it unrotated."""
    plot_layer = PlotLayer(load_table(build_plot_gpkg(tmp_path / "real.gpkg", pages_rotation="real", schema_version=1)))
    layer = plot_layer.layer_pages
    plot_layer.load_default_style_page_layer(layer)
    page = plot_layer.add_page(TEMPLATE_LANDSCAPE, QgsGeometry.fromWkt(PAGE), 500)
    layer.dataProvider().changeAttributeValues({page.feature_id: {layer.fields().indexOf("rotation"): angle}})

    drawn = footprint(layer, page.feature_id)

    assert drawn.isGeosEqual(rotated(PAGE, expected))


# Print layout


def build_print(templates: PlotLayoutTemplates, angles: Tuple[float, ...], overview: bool) -> PrintLayout:
    """Return an initialised print layout with one page per angle.

    :param templates: layout templates
    :param angles: page angles in degrees
    :param overview: create the overview page
    """
    plot_layer = PlotLayerMemory.create_new(CRS, TEMPLATE_LANDSCAPE)
    plot_layer.create_overview_page = overview
    plot_layer.legend_on_extra_page = False
    plot_layer.file = TEMPLATE_LANDSCAPE
    for index, angle in enumerate(angles):
        geometry = QgsGeometry.fromWkt(PAGE)
        geometry.translate(1000 * index, 0)
        plot_layer.add_page(TEMPLATE_LANDSCAPE, geometry, 500, angle)
    QgsProject.instance().addMapLayer(plot_layer.layer_pages)

    print_ = PrintLayout(plot_layer, templates)
    print_.init()
    return print_


def items_by_id(print_: PrintLayout) -> Dict[str, Any]:
    """Return the layout items of the print layout by their id.

    :param print_: initialised print layout
    """
    return {item.id(): item for item in print_.layout.items() if hasattr(item, "id") and item.id()}


def test_print_rotates_main_map_against_page_angle(templates: PlotLayoutTemplates):
    """The main map of each page is rotated by the negative page angle."""
    print_ = build_print(templates, (0.0, 30.0), overview=False)

    items = items_by_id(print_)

    assert isinstance(items["item_map_p0"], QgsLayoutItemMap)
    assert items["item_map_p0"].mapRotation() == pytest.approx(0.0)
    assert items["item_map_p1"].mapRotation() == pytest.approx(-30.0)


def test_print_keeps_minimap_north_up_and_rotates_page_marker(templates: PlotLayoutTemplates):
    """The mini map is not rotated; its page marker is rotated by the page angle."""
    print_ = build_print(templates, (30.0,), overview=False)

    items = items_by_id(print_)

    minimap = items["item_minimap_p0"]
    shape = items[f"minimap_shape_p{minimap.page()}"]
    assert isinstance(shape, QgsLayoutItemShape)
    assert minimap.mapRotation() == pytest.approx(0.0)
    assert shape.itemRotation() == pytest.approx(30.0)


def test_overview_map_contains_rotated_footprints(templates: PlotLayoutTemplates):
    """The overview map shows the rotated page footprints completely."""
    print_ = build_print(templates, (60.0,), overview=True)

    overview_extent: QgsRectangle = items_by_id(print_)["item_map_p0"].extent()

    assert QgsGeometry.fromRect(overview_extent).contains(rotated(PAGE, 60.0))


# Map tool


class FakeIface:
    """Minimal QGIS interface for the page map tool.

    QgisInterface is abstract and only provided by the QGIS desktop application, so it is not
    available in an offscreen test process.
    """

    def __init__(self):
        """Create a main window, a message bar and a map canvas showing EPSG:25832."""
        self._main_window = QMainWindow()
        self._message_bar = QgsMessageBar()
        self._canvas = QgsMapCanvas()
        self._canvas.resize(400, 400)
        self._canvas.setDestinationCrs(CRS)
        self._canvas.setExtent(QgsRectangle(0, 0, 1000, 1000))

    def mainWindow(self) -> QMainWindow:
        """Return the main window."""
        return self._main_window

    def messageBar(self) -> QgsMessageBar:
        """Return the message bar."""
        return self._message_bar

    def mapCanvas(self) -> QgsMapCanvas:
        """Return the map canvas."""
        return self._canvas


@pytest.fixture
def iface() -> Iterator[FakeIface]:
    """Return a fake interface and delete its widgets while the application is alive."""
    QgsProject.instance().setCrs(CRS)
    iface = FakeIface()
    yield iface

    for widget in (iface.mapCanvas(), iface.messageBar(), iface.mainWindow()):
        widget.deleteLater()
    QgsApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    del iface
    gc.collect()


def page_tool(iface: FakeIface, templates: PlotLayoutTemplates, plot_layer: PlotLayer, angle: float) -> PlotPageMapTool:
    """Return a page map tool for the landscape template at scale 500.

    :param iface: fake interface
    :param templates: layout templates
    :param plot_layer: print layer to add pages to
    :param angle: page angle in degrees
    """
    return PlotPageMapTool(iface, None, templates[TEMPLATE_LANDSCAPE], 500, plot_layer, rotation=angle)


def click(iface: FakeIface, event_type: QEvent.Type) -> QgsMapMouseEvent:
    """Return a left mouse event in the canvas center.

    :param iface: fake interface
    :param event_type: mouse event type
    """
    return QgsMapMouseEvent(iface.mapCanvas(), event_type, QPoint(200, 200), Qt.LeftButton, Qt.LeftButton)


def test_map_tool_adds_unrotated_rectangle_with_angle(iface: FakeIface, templates: PlotLayoutTemplates):
    """A click adds an axis-aligned page rectangle and stores the tool angle separately."""
    plot_layer = PlotLayerMemory.create_new(CRS, TEMPLATE_LANDSCAPE)
    tool = page_tool(iface, templates, plot_layer, 30.0)
    added = []
    tool.pageAdded.connect(added.append)

    tool.canvasReleaseEvent(click(iface, QEvent.MouseButtonRelease))

    geometry = plot_layer.layer_pages.getFeature(added[0].feature_id).geometry()
    assert added[0].rotation == pytest.approx(30.0)
    assert geometry.isGeosEqual(QgsGeometry.fromRect(geometry.boundingBox()))


def test_map_tool_preview_shows_rotated_page(iface: FakeIface, templates: PlotLayoutTemplates):
    """The preview at the mouse position equals the added page rotated by the tool angle."""
    plot_layer = PlotLayerMemory.create_new(CRS, TEMPLATE_LANDSCAPE)
    tool = page_tool(iface, templates, plot_layer, 30.0)
    added = []
    tool.pageAdded.connect(added.append)

    tool.canvasMoveEvent(click(iface, QEvent.MouseMove))
    tool.canvasReleaseEvent(click(iface, QEvent.MouseButtonRelease))

    page = plot_layer.layer_pages.getFeature(added[0].feature_id).geometry().asWkt()
    preview = tool.canvas_item.asGeometry()
    assert preview.isGeosEqual(rotated(page, 30.0))


def test_map_tool_warns_and_adds_nothing_for_fractional_angle_on_integer_column(
    iface: FakeIface, templates: PlotLayoutTemplates, integer_rotation: PlotLayer
):
    """A fractional angle on an Integer rotation column shows a warning and adds no page."""
    tool = page_tool(iface, templates, integer_rotation, 12.5)
    added = []
    tool.pageAdded.connect(added.append)

    tool.canvasReleaseEvent(click(iface, QEvent.MouseButtonRelease))

    assert added == []
    assert len(read_rows(Path(integer_rotation.source), "pages")) == len(LEGACY_PAGES)
    assert "whole-number angle" in iface.messageBar().currentItem().text()
