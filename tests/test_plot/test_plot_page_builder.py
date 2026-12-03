# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2025 Deutsche Telekom Technik GmbH <f.vonstudsinske@telekom.de>
# SPDX-License-Identifier: GPL-3.0-only

from types import SimpleNamespace

import pytest
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsLayoutItemLabel, QgsLayoutItemMap,
    QgsLayoutItemLegend, QgsLayoutItemScaleBar, QgsLayoutItemPicture,
    QgsLayoutPoint, QgsLayoutSize, QgsPrintLayout, QgsProject,
)

from ..fixtures import plugin_qgis_new_project


@pytest.fixture
def page_context(plugin_qgis_new_project):
    from ...qgis.plot_page_builder import PageBuilder

    source = QgsPrintLayout(QgsProject.instance())
    target = QgsPrintLayout(QgsProject.instance())
    source.initializeDefaults()
    target.initializeDefaults()
    target.pageCollection().clear()
    page = source.pageCollection().page(0)
    icons = {}
    template = SimpleNamespace(page=page, item_list=[page], get_icon=icons.get)
    plot_layer = SimpleNamespace(get_crs=lambda: QgsCoordinateReferenceSystem('EPSG:25832'))
    builder = PageBuilder(target, {'template': template}, plot_layer)
    return source, target, template, builder, icons


def _add_item(context, item_type, item_id):
    source, _, template, _, _ = context
    item = item_type(source)
    source.addLayoutItem(item)
    item.setId(item_id)
    item.attemptResize(QgsLayoutSize(80, 40))
    item.attemptMove(QgsLayoutPoint(20, 30), page=0)
    template.item_list.append(item)
    return item


@pytest.mark.parametrize('width, height', [(420, 297), (297, 420)])
def test_create_page_size_and_index(page_context, width, height):
    _, target, template, builder, _ = page_context
    template.page.setPageSize(QgsLayoutSize(width, height))
    for index in range(2):
        result = builder.create_page('template')
        assert result.index == index
        assert target.pageCollection().pageCount() == index + 1
        assert result.page == target.pageCollection().page(index)
        assert result.page.pageSize().width() == pytest.approx(width)
        assert result.page.pageSize().height() == pytest.approx(height)
        assert result.items == {}


def test_create_page_copies_item_geometry_and_id(page_context):
    _, target, _, builder, _ = page_context
    item = _add_item(page_context, QgsLayoutItemLabel, 'title')
    item.setText('Template title')
    item.setReferencePoint(item.Middle)
    item.attemptMove(QgsLayoutPoint(50, 60), page=0)
    item.setZValue(8)
    for index in range(2):
        result = builder.create_page('template')
        copied = result.items['title']
        assert copied is not item
        assert copied.layout() == target
        assert copied.id() == f'title_p{index}'
        assert copied.page() == index
        assert copied.referencePoint() == item.referencePoint()
        assert copied.pagePositionWithUnits().x() == pytest.approx(item.pagePositionWithUnits().x())
        assert copied.pagePositionWithUnits().y() == pytest.approx(item.pagePositionWithUnits().y())
        assert copied.sizeWithUnits().width() == pytest.approx(item.sizeWithUnits().width())
        assert copied.sizeWithUnits().height() == pytest.approx(item.sizeWithUnits().height())
        assert copied.zValue() == pytest.approx(item.zValue())
        assert copied.text() == 'Template title'
    assert item.id() == 'title'


def test_pages_are_independent(page_context):
    _, _, _, builder, _ = page_context
    item = _add_item(page_context, QgsLayoutItemLabel, 'title')
    item.setText('Original')
    first = builder.create_page('template').items['title']
    second = builder.create_page('template').items['title']
    first.setText('Changed')
    assert first is not second
    assert second.text() == 'Original'
    assert item.text() == 'Original'


@pytest.mark.parametrize('item_type', [QgsLayoutItemLegend, QgsLayoutItemScaleBar, QgsLayoutItemPicture])
def test_linked_maps_are_resolved_per_page(page_context, item_type):
    _, _, template, builder, _ = page_context
    map_item = _add_item(page_context, QgsLayoutItemMap, 'map')
    linked = _add_item(page_context, item_type, 'linked')
    linked.setLinkedMap(map_item)
    # Resolve links even when the dependent item is copied before the map.
    template.item_list = [template.page, linked, map_item]
    first = builder.create_page('template').items
    second = builder.create_page('template').items
    assert first['linked'].linkedMap() == first['map']
    assert second['linked'].linkedMap() == second['map']
    assert first['map'] is not second['map']
    assert linked.linkedMap() == map_item


def test_item_without_id_is_copied_but_not_indexed(page_context):
    _, target, _, builder, _ = page_context
    item = _add_item(page_context, QgsLayoutItemLabel, '')
    item.setText('Anonymous label')
    result = builder.create_page('template')
    assert result.items == {}
    labels = [i for i in target.items() if isinstance(i, QgsLayoutItemLabel)]
    assert len(labels) == 1
    assert labels[0].text() == 'Anonymous label'


@pytest.mark.parametrize('override_exists', [True, False])
def test_picture_icon_override(page_context, tmp_path, override_exists):
    _, _, _, builder, icons = page_context
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20"><rect width="20" height="20"/></svg>'
    original = tmp_path / 'original.svg'
    original.write_text(svg, encoding='utf-8')
    override = tmp_path / 'override.svg'
    if override_exists:
        override.write_text(svg, encoding='utf-8')
    item = _add_item(page_context, QgsLayoutItemPicture, 'icon')
    item.setPicturePath(str(original))
    icons['icon'] = str(override)
    copied = builder.create_page('template').items['icon']
    assert copied.picturePath() == str(override if override_exists else original)
    assert item.picturePath() == str(original)


def test_unknown_template_does_not_add_page(page_context):
    _, target, _, builder, _ = page_context
    with pytest.raises(KeyError):
        builder.create_page('unknown')
    assert target.pageCollection().pageCount() == 0
