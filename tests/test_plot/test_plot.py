# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2025 Deutsche Telekom Technik GmbH <f.vonstudsinske@telekom.de>
# SPDX-License-Identifier: GPL-3.0-only

import tempfile
import pytest
from pathlib import Path

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsFeature, QgsGeometry, QgsLegendStyle, QgsProject, QgsRasterLayer,
                       QgsRectangle, QgsVectorFileWriter, QgsVectorLayer)
from qgis.PyQt.QtGui import QFont

from ..fixtures import qgis_activate_internet_proxy, plugin_qgis_new_project
from ..markers import skipif_no_qgis_app
from ...qgis.plot_layout_templates import PlotLayoutTemplates
from ...qgis.plot_layer import PlotLayer, PlotLayerMemory
from ...qgis.plot import PrintLayout
from ...qgis.plot_rectangles_from_geometries import PlotRectanglesFromGeometries

# Münster, Schlosspark, EPSG:3857
WKT_STAR = 'Polygon ((846688.23712304513901472 6793603.60052668862044811, 846953.10358861752320081 6793768.75255816336721182, 847024.77333812532015145 6793980.64573062118142843, 847236.66651058325078338 6793806.14547094982117414, 847498.41690009005833417 6793787.44901455659419298, 847445.44360697560478002 6793282.64469193667173386, 847208.621825993177481 6793320.03760472312569618, 846999.84472960082348436 6793186.04633390437811613, 846912.59459976525977254 6793419.75203882064670324, 846688.23712304513901472 6793603.60052668862044811))'

# Münster, EPSG:25832
WKT_PLOT_RECTANGLES_GEOMETRIES = [
    'Point (405300 5757300)',
    'Point (406900 5756200)',
    'LineString (404800 5757800, 405600 5757500, 406400 5757900, 407200 5757400)',
    'LineString (405000 5756000, 405400 5756600)',
    'Polygon ((405800 5756300, 406300 5756300, 406300 5756700, 405800 5756700, 405800 5756300))',
]


def test_plot_rectangles_from_geometries_pdf(plugin_qgis_new_project, qgis_activate_internet_proxy):

    crs = QgsCoordinateReferenceSystem("EPSG:25832")
    QgsProject.instance().setCrs(crs)

    templates = PlotLayoutTemplates()
    templates.plots.append(Path(__file__).parent / "public1")
    templates.load_plots()
    templates.load_layouts()
    layout = templates["public1/A3_Landscape.qpt"]

    geometries = [QgsGeometry.fromWkt(wkt) for wkt in WKT_PLOT_RECTANGLES_GEOMETRIES]
    extent = QgsRectangle()
    for geometry_type in ("Polygon", "LineString", "Point"):
        layer = QgsVectorLayer(f"{geometry_type}?crs=epsg:25832", geometry_type, "memory")
        assert layer.isValid()
        for geometry in geometries:
            if geometry.wkbType() == layer.wkbType():
                feature = QgsFeature()
                feature.setGeometry(geometry)
                layer.dataProvider().addFeature(feature)
        layer.updateExtents()
        extent.combineExtentWith(layer.extent())
        QgsProject.instance().addMapLayer(layer)

    # map extent of one page at the target scale as template rectangle
    scale = 2500
    layout.item_map.setCrs(crs)
    layout.item_map.zoomToExtent(extent)
    layout.item_map.setScale(scale)
    template_rectangle = layout.item_map.extent()

    rectangles = PlotRectanglesFromGeometries(geometries, [template_rectangle]).run()
    assert rectangles

    plot_layer = PlotLayerMemory.create_new(crs, "OSM test_plot_rectangles_from_geometries_pdf")
    plot_layer.create_overview_page = False
    plot_layer.legend_on_extra_page = False
    options = plot_layer.options
    options["item_page_text_plot_title"] = ["PlotRectanglesFromGeometries", False]
    plot_layer.options = options
    plot_layer.file = layout.path

    for rectangle in rectangles:
        plot_layer.add_page(layout, QgsGeometry.fromRect(rectangle), scale)

    QgsProject.instance().addMapLayer(plot_layer.layer_pages)

    print_ = PrintLayout(plot_layer, templates)
    print_.progressChanged.connect(print)
    print_.init()

    with tempfile.TemporaryDirectory(prefix=".test-results", dir=Path(__file__).parent, delete=False) as tempdir:
        pdf_file = Path(tempdir) / "test_plot_rectangles_from_geometries.pdf"

        result = print_.create_pdf(str(pdf_file))
        assert result == ""
        assert pdf_file.is_file()


def test_plot_pdf(plugin_qgis_new_project, qgis_activate_internet_proxy):

    # load the basic template from the "test_plot" folder
    templates = PlotLayoutTemplates()
    templates.plots.append(Path(__file__).parent / "public1")
    templates.load_plots()
    templates.load_layouts()

    # check, if every layout has been loaded
    layout = templates["public1/A3_Landscape.qpt"]

    # create a temporary polygon layer
    polygon_layer = QgsVectorLayer("Polygon?crs=epsg:3857", "star", "memory")
    feature = QgsFeature()
    feature.setGeometry(QgsGeometry.fromWkt(WKT_STAR))
    polygon_layer.dataProvider().addFeature(feature)
    QgsProject.instance().addMapLayer(polygon_layer)
    assert polygon_layer.isValid()

    # create plot layer for plotting
    plot_layer = PlotLayerMemory.create_new(polygon_layer.crs(), "OSM test_plot_pdf")
    plot_layer.create_overview_page = False
    plot_layer.legend_on_extra_page = False

    # sets "HAMSTER" in Export-PDF
    options = plot_layer.options
    options["item_page_text_plot_title"] = ["HAMSTER", False]
    plot_layer.options = options
    plot_layer.file = layout.path

    # get scale for overview plan for line features
    extent_ = polygon_layer.extent()
    layout.item_map.setCrs(polygon_layer.crs())
    layout.item_map.zoomToExtent(extent_)
    layout.item_map.setScale(10000)

    # add main page for overview plan
    page_geometry_1 = QgsGeometry.fromRect(layout.item_map.extent())
    page = plot_layer.add_page(layout, page_geometry_1, layout.item_map.scale())

    print_ = PrintLayout(plot_layer, templates)
    print_.progressChanged.connect(print)
    print_.init()

    with tempfile.TemporaryDirectory(prefix=".test-results", dir=Path(__file__).parent, delete=False) as tempdir:
        pdf_file = Path(tempdir) / "test_plot.pdf"
        gpkg_file = str(Path(tempdir) / "plot.gpkg")

        result = print_.create_pdf(str(pdf_file))
        assert result == ""

        # save the plot layer to a gpkg
        for layer in [plot_layer.layer_options, plot_layer.layer_pages]:
            options = QgsVectorFileWriter.SaveVectorOptions()
            options.layerName = layer.name()

            if Path(gpkg_file).is_file():
                # important, if gpkg already exists
                options.actionOnExistingFile = QgsVectorFileWriter.CreateOrOverwriteLayer

            # transform
            transform_params = QgsCoordinateTransform(
                layer.crs(),
                layer.crs(),
                QgsProject.instance())
            options.ct = transform_params

            QgsVectorFileWriter.writeAsVectorFormatV3(
                layer,
                gpkg_file,
                QgsProject.instance().transformContext(),
                options
            )


def test_create_page_copies_legend_fonts_and_line_spacing(plugin_qgis_new_project: None):
    """ Verify legend formatting survives copying a real layout page.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    templates = PlotLayoutTemplates()
    templates.plots.append(Path(__file__).parent / "public1")
    templates.load_plots()
    templates.load_layouts()
    source_layout = templates["public1/A3_Landscape.qpt"]
    source_legend = source_layout.item_legend
    assert source_legend is not None

    styles = [
        QgsLegendStyle.Title,
        QgsLegendStyle.Subgroup,
        QgsLegendStyle.SymbolLabel,
        QgsLegendStyle.Symbol,
        QgsLegendStyle.Group,
    ]
    expected_fonts = {}
    expected_line_heights = {}
    source_legend.setLineSpacing(2.5)
    for index, style in enumerate(styles):
        font = QFont("Arial", 8 + index)
        expected_fonts[style] = font
        legend_style = source_legend.style(style)
        text_format = legend_style.textFormat()
        text_format.setFont(font)
        text_format.setSize(8 + index)
        text_format.setLineHeight(1.5 + index)
        expected_line_heights[style] = 1.5 + index
        legend_style.setTextFormat(text_format)
        source_legend.setStyle(style, legend_style)

    plot_layer = PlotLayerMemory.create_new(
        QgsCoordinateReferenceSystem("EPSG:25832"),
        "legend-copy-test",
    )
    plot_layer.create_overview_page = False
    plot_layer.legend_on_extra_page = False
    plot_layer.file = source_layout.path
    plot_layer.add_page(source_layout, QgsGeometry.fromRect(source_layout.item_map.extent()), 2500)

    print_layout = PrintLayout(plot_layer, templates)
    _, _, page_items = print_layout.create_page(source_layout.path)
    copied_legend = page_items[source_layout.id_item_legend]

    assert copied_legend.lineSpacing() == pytest.approx(2.5)
    for style in expected_fonts:
        source_style = source_legend.style(style)
        copied_style = copied_legend.style(style)
        source_format = source_style.textFormat()
        copied_format = copied_style.textFormat()
        source_family = source_format.font().family()
        copied_family = copied_format.font().family()
        source_size = source_format.size()
        copied_size = copied_format.size()
        assert copied_family == source_family
        assert copied_size == source_size
        source_line_height = source_format.lineHeight()
        copied_line_height = copied_format.lineHeight()
        assert source_line_height == pytest.approx(expected_line_heights[style])
        assert copied_line_height == pytest.approx(source_line_height), (
            f"{style}: expected line height {source_line_height}, got {copied_line_height}"
        )


def test_plot_page_visibility_round_trips_through_geopackage(
        plugin_qgis_new_project: None, tmp_path: Path):
    """ Persist page-specific layer visibility in a GeoPackage and reload it.

        :param plugin_qgis_new_project: initialized QGIS project fixture
        :param tmp_path: temporary directory for the plot GeoPackage
    """
    crs = QgsCoordinateReferenceSystem("EPSG:25832")
    plot_path = tmp_path / "visibility.gpkg"
    plot_layer = PlotLayer.create_new(str(plot_path), crs, "visibility")
    map_layer = QgsVectorLayer("Point?crs=EPSG:25832", "visible layer", "memory")
    QgsProject.instance().addMapLayer(map_layer)
    page = plot_layer.add_page(
        "public1/A3_Landscape.qpt",
        QgsGeometry.fromRect(QgsRectangle(0, 0, 100, 100)),
        500,
    )
    visibility = page.visibility
    visibility.set_layer_visible_on_page(map_layer, False)
    visibility.set_layer_visible_legend(map_layer, True)

    reloaded_plot_layer = PlotLayer(str(plot_path), "visibility")
    reloaded_page = reloaded_plot_layer.get_page(page.page)

    assert PlotLayer.is_plot_file(str(plot_path))
    assert visibility.get_layers() == [map_layer]
    assert reloaded_page.visibility.is_layer_visible_on_page(map_layer) is False
    assert reloaded_page.visibility.is_layer_visible_on_legend(map_layer) is True


def test_load_templates(plugin_qgis_new_project):

    # load the basic template from the "test_plot" folder
    templates = PlotLayoutTemplates()
    templates.plots.append(Path(__file__).parent / "public0")
    templates.plots.append(Path(__file__).parent / "public1")
    templates.load_plots()
    templates.load_layouts()

    # check, if every layout has been loaded
    layout = templates["public0/A3_Landscape_1.qpt"]
    layout_0_2 = templates["public0/A3_Landscape_2.qpt"]
    layout_1 = templates["public1/A3_Landscape.qpt"]
