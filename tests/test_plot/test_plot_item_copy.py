# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2025 Deutsche Telekom IT GmbH <sandro.kerner@telekom.de>
# SPDX-License-Identifier: GPL-3.0-only

from types import SimpleNamespace

import pytest
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsLayoutItemLabel, QgsLayoutItemMap,
    QgsLayoutItemPicture, QgsLayoutItemLegend, QgsLayoutItemScaleBar,
    QgsLayoutItemPolyline, QgsLayoutSize, QgsPrintLayout, QgsProject,
)

from ..fixtures import plugin_qgis_new_project


@pytest.fixture
def copy_context(plugin_qgis_new_project):
    from ...qgis.plot_item_copy import CopyLayoutItem

    source = QgsPrintLayout(QgsProject.instance())
    target = QgsPrintLayout(QgsProject.instance())
    source.initializeDefaults()
    target.initializeDefaults()
    crs = QgsCoordinateReferenceSystem('EPSG:25832')
    builder = SimpleNamespace(plot_layer=SimpleNamespace(get_crs=lambda: crs))
    return source, target, CopyLayoutItem(builder), crs


def _item(layout, item_type):
    item = item_type(layout)
    layout.addLayoutItem(item)
    item.attemptResize(QgsLayoutSize(80, 40))
    return item


@pytest.mark.parametrize('enabled', [True, False])
def test_copy_common_properties(copy_context, enabled):
    source, target, copier, _ = copy_context
    item = _item(source, QgsLayoutItemLabel)
    item.setFrameEnabled(enabled)
    item.setFrameStrokeColor(QColor('red'))
    item.setBackgroundEnabled(enabled)
    item.setBackgroundColor(QColor('yellow'))
    item.setItemRotation(15)
    item.setLocked(True)
    item.setExcludeFromExports(True)

    result = copier.run(item, target, {})
    copied = result.new_item
    assert copied is not item
    assert copied.layout() == target
    assert copied.frameEnabled() == enabled
    assert copied.hasBackground() == enabled
    assert copied.itemRotation() == pytest.approx(15)
    assert copied.isLocked()
    assert copied.excludeFromExports()
    assert result.linked_maps == {}
    if enabled:
        assert copied.frameStrokeColor() == item.frameStrokeColor()
        assert copied.frameStrokeWidth() == item.frameStrokeWidth()
        assert copied.backgroundColor() == item.backgroundColor()


def test_copy_label(copy_context):
    source, target, copier, _ = copy_context
    item = _item(source, QgsLayoutItemLabel)
    item.setText('Original label')
    item.setHAlign(Qt.AlignRight)
    item.setVAlign(Qt.AlignBottom)
    item.setMarginX(3)
    item.setMarginY(4)
    fmt = item.textFormat()
    fmt.setSize(17)
    fmt.setColor(QColor('blue'))
    item.setTextFormat(fmt)

    copied = copier.run(item, target, {}).new_item
    assert copied.text() == 'Original label'
    assert copied.hAlign() == item.hAlign()
    assert copied.vAlign() == item.vAlign()
    assert copied.marginX() == pytest.approx(3)
    assert copied.marginY() == pytest.approx(4)
    assert copied.textFormat().size() == pytest.approx(17)
    assert copied.textFormat().color() == QColor('blue')
    copied.setText('Changed')
    assert item.text() == 'Original label'


def test_copy_map_uses_plot_crs_and_default_scale(copy_context):
    source, target, copier, crs = copy_context
    item = _item(source, QgsLayoutItemMap)
    item.setCrs(QgsCoordinateReferenceSystem('EPSG:3857'))
    item.setMapRotation(35)

    copied = copier.run(item, target, {}).new_item
    assert copied.crs() == crs
    assert copied.mapRotation() == pytest.approx(0)
    assert copied.scale() == pytest.approx(500)
    assert item.mapRotation() == pytest.approx(35)


def test_copy_picture(copy_context, tmp_path):
    source, target, copier, _ = copy_context
    path = tmp_path / 'icon.svg'
    path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><rect width="20" height="20"/></svg>', encoding='utf-8')
    item = _item(source, QgsLayoutItemPicture)
    item.setPicturePath(str(path))
    item.setPictureRotation(25)

    copied = copier.run(item, target, {}).new_item
    assert copied.picturePath() == str(path)
    assert copied.pictureRotation() == pytest.approx(25)
    assert copied.resizeMode() == item.resizeMode()
    assert copied.pictureAnchor() == item.pictureAnchor()


def test_copy_legend(copy_context):
    source, target, copier, _ = copy_context
    item = _item(source, QgsLayoutItemLegend)
    item.setTitle('Test legend')
    item.setAutoUpdateModel(False)
    item.setLegendFilterByMapEnabled(True)
    item.setSymbolWidth(9)
    item.setSymbolHeight(6)
    item.setBoxSpace(4)

    copied = copier.run(item, target, {}).new_item
    assert copied.title() == 'Test legend'
    assert not copied.autoUpdateModel()
    assert copied.legendFilterByMapEnabled()
    assert copied.symbolWidth() == pytest.approx(9)
    assert copied.symbolHeight() == pytest.approx(6)
    assert copied.boxSpace() == pytest.approx(4)


@pytest.mark.parametrize('item_type', [QgsLayoutItemLegend, QgsLayoutItemScaleBar, QgsLayoutItemPicture])
def test_copy_records_linked_map(copy_context, item_type):
    source, target, copier, _ = copy_context
    map_item = _item(source, QgsLayoutItemMap)
    item = _item(source, item_type)
    item.setLinkedMap(map_item)
    links = {}

    result = copier.run(item, target, links)
    assert result.linked_maps is links
    assert links == {result.new_item: map_item}


def test_copy_scale_bar(copy_context):
    source, target, copier, _ = copy_context
    item = _item(source, QgsLayoutItemScaleBar)
    item.setHeight(5)
    item.setUnitLabel('km')
    item.setUnitsPerSegment(2)
    copied = copier.run(item, target, {}).new_item
    assert copied.height() == pytest.approx(5)
    assert copied.unitLabel() == 'km'
    assert copied.unitsPerSegment() == pytest.approx(2)
    original_color = item.fillSymbol().color()
    copied.fillSymbol().setColor(QColor('magenta'))
    assert item.fillSymbol().color() == original_color


def test_copy_polyline_style(copy_context):
    source, target, copier, _ = copy_context
    item = _item(source, QgsLayoutItemPolyline)
    item.setArrowHeadWidth(7)
    item.setArrowHeadFillColor(QColor('red'))
    copied = copier.run(item, target, {}).new_item
    assert copied.arrowHeadWidth() == pytest.approx(7)
    assert copied.arrowHeadFillColor() == QColor('red')
    original_color = item.symbol().color()
    copied.symbol().setColor(QColor('magenta'))
    assert item.symbol().color() == original_color
